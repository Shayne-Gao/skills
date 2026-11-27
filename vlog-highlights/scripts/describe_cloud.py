"""Opt-in, bounded cloud captioning with a durable actual-usage ledger."""
import argparse
import base64
import hashlib
import json
import math
import os
from pathlib import Path
import time
import urllib.request

from analyze import write_json
from enrich import confined

PROMPT = """Describe and evaluate this timestamped video contact sheet in Chinese.
Read frames left-to-right, top-to-bottom. Local detections can be wrong.
Do not guess identities, relationships, exact locations, emotions or audio.
Return JSON only: {"description":"brief observable scene and action sequence",
"events":[{"start":SOURCE_SECONDS,"end":SOURCE_SECONDS,"description":"observable event"}],
"evaluation":{"action_clarity":0.0,"visual_distinctiveness":0.0,
"reason":"brief evidence-based explanation"},
"uncertain":["what cannot be verified"]}. Maximum 3 events.
Evaluation values must be between 0 and 1. Judge visible action clarity and
visual distinctiveness only, not final highlight value or personal importance.
Every event must be within the supplied source interval. These are approximate
candidate windows, not precise edit points. Do not invent events between samples."""


def summary(segment):
    fields = segment["fields"]
    result = {"id": segment["id"], "source_start": segment["start"],
              "source_end": segment["end"],
              "frame_times": [f["time"] for f in segment["frames"]]}
    for name in ("clip", "places", "nima", "laion", "clipiqa"):
        data = fields.get(name, {})
        if data.get("status") == "ok":
            result[name] = data["data"]
            if name in {"nima", "laion", "clipiqa"}:
                result[name] = {k: data["data"][k] for k in ("mean", "lower_better")}
    if fields.get("yolo", {}).get("status") == "ok":
        result["objects"] = fields["yolo"]["data"]["max_observed_count"]
    if fields.get("face", {}).get("status") == "ok":
        frames = fields["face"]["data"]["frames"]
        result["face_count_max"] = max((f["faces"] for f in frames), default=0)
    # No source filename, transcript, audio, embeddings or dense coordinates.
    return result


def request_json(url, payload, key):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    request = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                     headers={"Authorization": "Bearer " + key,
                                              "Content-Type": "application/json"})
    with urllib.request.build_opener(NoRedirect).open(request, timeout=120) as response:
        return json.load(response)


def validate_caption(caption, segment):
    if not isinstance(caption, dict) or not isinstance(caption.get("description"), str):
        raise ValueError("Invalid caption JSON")
    evaluation = caption.get("evaluation", {})
    if not isinstance(evaluation, dict) or not isinstance(evaluation.get("reason"), str):
        raise ValueError("Missing evaluation")
    for key in ("action_clarity", "visual_distinctiveness"):
        value = evaluation.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("Invalid evaluation score")
    if not isinstance(caption.get("uncertain"), list) or not all(
            isinstance(s, str) for s in caption["uncertain"]):
        raise ValueError("Invalid uncertainty list")
    events = caption.get("events", [])
    if not isinstance(events, list) or len(events) > 3:
        raise ValueError("Invalid event list")
    for event in events:
        start, end = event.get("start"), event.get("end")
        if any(isinstance(n, bool) or not isinstance(n, (float, int)) or not math.isfinite(n)
               for n in (start, end)):
            raise ValueError("Invalid event times")
        if not segment["start"] <= start < end <= segment["end"] + .001:
            raise ValueError("Event outside source interval")
        if not isinstance(event.get("description"), str):
            raise ValueError("Invalid event description")
    return caption


def cost(input_tokens, output_tokens, config):
    return (input_tokens * config["input_usd_per_million"] +
            output_tokens * config["output_usd_per_million"]) / 1_000_000


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--config", type=Path, help="Nonsecret model and verified pricing configuration")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--budget-usd", type=float, default=3)
    parser.add_argument("--allow-cloud", action="store_true", help="Explicit image upload permission")
    args = parser.parse_args()
    if args.limit < 1 or not math.isfinite(args.budget_usd) or args.budget_usd <= 0:
        parser.error("Invalid limit or budget")
    root = args.workspace.resolve()
    report = json.loads((root / "experiment.json").read_text(encoding="utf-8"))
    ledger_path = root / "cloud_usage.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else {
        "schema": 1, "requests": [], "agent_chat_tokens": "unavailable in this API ledger"}
    ledger["budget_usd"] = args.budget_usd
    config = json.loads(args.config.read_text()) if args.config else None
    key = os.environ.get(config.get("key_env", "OPENAI_API_KEY"), "") if config else ""
    if not args.allow_cloud or not config or not key:
        ledger["status"] = "not_called"
        ledger["reason"] = "Explicit opt-in, API credentials and verified pricing are required."
        ledger["actual_tokens"] = sum(r.get("usage", {}).get("total_tokens", 0)
                                     for r in ledger["requests"])
        ledger["actual_cost_usd"] = sum(r.get("cost_usd", 0) for r in ledger["requests"])
        ledger["unresolved_reserved_usd"] = sum(r["reserved_usd"] for r in ledger["requests"]
                                               if "cost_usd" not in r)
        write_json(ledger_path, ledger)
        print(json.dumps({"status": ledger["status"], "requests": len(ledger["requests"]),
                          "actual_tokens": ledger["actual_tokens"], "reason": ledger["reason"]}))
        return
    # Restrict the initial cost guard to a non-reasoning model with known image tokenization.
    if config.get("base_url") != "https://api.openai.com/v1" or config.get("model") != "gpt-4.1-mini":
        parser.error("This first adapter only supports direct OpenAI gpt-4.1-mini.")
    for field in ("input_usd_per_million", "output_usd_per_million"):
        value = config.get(field)
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or value <= 0:
            parser.error("Explicit verified positive pricing is required")
    if not config.get("pricing_source") or not config.get("pricing_verified_at"):
        parser.error("Record official pricing source and verification date before calling")
    if not 0 <= time.time() - float(config["pricing_verified_at"]) <= 7 * 86400:
        parser.error("Pricing verification must be within the last seven days")
    lock_path = root / ".cloud.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        attempted = 0
        for segment in report["segments"][:args.limit]:
            image = confined(root, segment["contact_sheet"]).read_bytes()
            brief = json.dumps(summary(segment), ensure_ascii=False)
            fingerprint = hashlib.sha256(image + brief.encode() + PROMPT.encode() +
                                         config["model"].encode()).hexdigest()
            if any(r["fingerprint"] == fingerprint for r in ledger["requests"]):
                continue
            if len(ledger["requests"]) >= args.limit:
                ledger["status"] = "request_limit_stop"
                break
            # UTF-8 bytes conservatively bound BPE text tokens; image patches have a fixed cap.
            input_max = len((PROMPT + brief).encode("utf-8")) + 512 + math.ceil(1536 * 1.62)
            output_max = 700
            reserve = cost(input_max, output_max, config)
            committed = sum(r.get("cost_usd", r["reserved_usd"]) for r in ledger["requests"])
            if committed + reserve > args.budget_usd:
                ledger["status"] = "budget_stop"
                break
            row = {"segment_id": segment["id"], "fingerprint": fingerprint,
                   "model": config["model"], "status": "pending",
                   "reserved_usd": reserve, "estimated_input_upper_bound": input_max,
                   "pricing": {k: config[k] for k in ("input_usd_per_million",
                              "output_usd_per_million", "pricing_source", "pricing_verified_at")},
                   "started_at": time.time()}
            ledger["requests"].append(row)
            write_json(ledger_path, ledger)
            payload = {"model": config["model"], "max_tokens": output_max,
                       "response_format": {"type": "json_object"},
                       "messages": [
                           {"role": "system", "content": PROMPT},
                           {"role": "user", "content": [
                               {"type": "text", "text": brief},
                               {"type": "image_url", "image_url": {
                                   "url": "data:image/jpeg;base64," + base64.b64encode(image).decode(),
                                   "detail": "high"}}]}]}
            attempted += 1
            try:
                response = request_json(config["base_url"] + "/chat/completions", payload, key)
                usage = response.get("usage", {})
                for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    if isinstance(usage.get(field), bool) or not isinstance(usage.get(field), int) or usage[field] < 0:
                        raise ValueError("Missing or invalid actual usage")
                row["usage"] = usage
                row["cost_usd"] = cost(usage["prompt_tokens"], usage["completion_tokens"], config)
                row["response_id"] = response.get("id")
                row["caption"] = validate_caption(json.loads(
                    response["choices"][0]["message"]["content"]), segment)
                row["status"] = "ok"
                if usage["prompt_tokens"] > input_max or row["cost_usd"] > reserve:
                    row["status"] = "unexpected_usage_stop"
            except Exception as exc:
                # A timeout may still be billed: reserve the full upper bound, never silently retry.
                row["status"] = "unknown_or_invalid_response"
                row["error"] = type(exc).__name__
            row["seconds"] = round(time.time() - row["started_at"], 3)
            ledger["status"] = row["status"]
            write_json(ledger_path, ledger)
            if row["status"] != "ok":
                break
        ledger["actual_tokens"] = sum(r.get("usage", {}).get("total_tokens", 0) for r in ledger["requests"])
        ledger["actual_cost_usd"] = sum(r.get("cost_usd", 0) for r in ledger["requests"])
        ledger["unresolved_reserved_usd"] = sum(r["reserved_usd"] for r in ledger["requests"]
                                               if "cost_usd" not in r)
        ledger["status"] = ledger.get("status", "no_new_requests")
        write_json(ledger_path, ledger)
        print(json.dumps({"new_attempts": attempted, "actual_tokens": ledger["actual_tokens"],
                          "actual_cost_usd": ledger["actual_cost_usd"], "status": ledger["status"]}))
    finally:
        lock_path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
