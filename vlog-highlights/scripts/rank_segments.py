"""Local, explainable candidate scoring; no model calls and no media changes."""
import argparse
import json
import math
from pathlib import Path

from analyze import write_json
from describe_cloud import PROMPT, summary
import hashlib
from enrich import confined
from import_agent_evaluations import image_fingerprint

DEFAULT_WEIGHTS = {"aesthetics": 1, "quality": 1, "action": 1, "distinctiveness": 1,
                   "smile": 0, "speech": 0}


def data(segment, name):
    field = segment["fields"].get(name, {})
    return field.get("data", {}) if field.get("status") == "ok" else {}


def clamp(value):
    return max(0.0, min(1.0, value))


def attributes(root):
    report = json.loads((root / "experiment.json").read_text(encoding="utf-8"))
    ledger_path = root / "cloud_usage.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else {
        "status": "not_called", "requests": [], "actual_tokens": 0}
    captions = {r["fingerprint"]: r for r in ledger["requests"] if r["status"] == "ok"}
    agent_path = root / "agent_evaluations.json"
    agent = json.loads(agent_path.read_text(encoding="utf-8")) if agent_path.exists() else None
    agent_rows = {r["segment_id"]: r for r in agent["results"]} if agent else {}
    if agent:
        ledger["agent_analysis"] = agent["usage"]
    for segment in report["segments"]:
        # Match current media + prompt + local summary, not only a reusable segment ID.
        image = confined(root, segment["contact_sheet"]).read_bytes()
        brief = json.dumps(summary(segment), ensure_ascii=False)
        caption = None
        segment["cloud_status"] = "not_analyzed"
        segment["cloud_source"] = None
        for row in captions.values():
            fingerprint = hashlib.sha256(image + brief.encode() + PROMPT.encode() +
                                         row["model"].encode()).hexdigest()
            if fingerprint == row["fingerprint"]:
                caption = row["caption"]
                segment["cloud_status"] = "ok"
                segment["cloud_source"] = "direct_api"
                break
        row = agent_rows.get(segment["id"])
        if caption is None and row and row["image_fingerprint"] == image_fingerprint(root, segment):
            segment["cloud_status"] = row["status"]
            segment["cloud_source"] = "current_conversation_visual_model"
            if row["status"] == "ok":
                caption = row["caption"]
        segment["cloud"] = caption
        values = [clamp((data(segment, n)["mean"] - 1) / 9)
                  for n in ("nima", "laion") if "mean" in data(segment, n)]
        signals = {}
        if values:
            signals["aesthetics"] = sum(values) / len(values)
        if "mean" in data(segment, "clipiqa"):
            signals["quality"] = clamp(data(segment, "clipiqa")["mean"])
        if caption:
            signals["action"] = caption["evaluation"]["action_clarity"]
            signals["distinctiveness"] = caption["evaluation"]["visual_distinctiveness"]
        faces = data(segment, "face").get("frames", [])
        if faces:
            signals["smile"] = max((s for f in faces for s in f["smile_signals"]), default=0)
        audio = data(segment, "audio")
        if audio.get("has_audio"):
            length = segment["end"] - segment["start"]
            signals["speech"] = clamp(sum(r["end"] - r["start"]
                                         for r in audio["speech_regions"]) / length)
        segment["signals"] = signals
    return report, ledger


def rank(report, weights=None, threshold=.55, duration=4, padding=.4):
    weights = DEFAULT_WEIGHTS if weights is None else weights
    if set(weights) != set(DEFAULT_WEIGHTS):
        raise ValueError("Invalid weight names")
    numbers = list(weights.values()) + [threshold, duration, padding]
    if any(isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n)
           for n in numbers):
        raise ValueError("Values must be finite numbers")
    if any(not 0 <= w <= 10 for w in weights.values()) or sum(weights.values()) <= 0:
        raise ValueError("Weights must be 0..10 with a positive total")
    if not 0 <= threshold <= 1 or not .5 <= duration <= 30 or not 0 <= padding <= 5:
        raise ValueError("Invalid threshold, duration or padding")
    rows = []
    for segment in report["segments"]:
        signals = segment["signals"]
        observed = sum(w for k, w in weights.items() if k in signals)
        total = sum(weights.values())
        score = sum(weights[k] * v for k, v in signals.items()) / observed if observed else None
        coverage = observed / total
        missing = [k for k, w in weights.items() if w and k not in signals]
        if missing:
            score = None
        start, end = segment["start"], segment["end"]
        method = "center_window_unverified"
        cloud = segment.get("cloud")
        if cloud and cloud.get("events"):
            event = max(cloud["events"], key=lambda e: e["end"] - e["start"])
            start = max(start, event["start"] - padding)
            end = min(end, event["end"] + padding)
            method = "sampled_event_window_approximate"
        if end - start > duration:
            center = (start + end) / 2
            start, end = center - duration / 2, center + duration / 2
        rows.append({"id": segment["id"], "video": segment["video"],
                     "score": round(score, 4) if score is not None else None,
                     "coverage": round(coverage, 4),
                     "missing": missing,
                     "candidate": score is not None and score >= threshold and coverage == 1,
                     "start": round(start, 4), "end": round(end, 4), "method": method,
                     "contributions": {k: round(weights[k] * v / observed, 4)
                                       for k, v in signals.items()} if observed and not missing else {}})
    rows.sort(key=lambda r: r["score"] if r["score"] is not None else -1, reverse=True)
    accepted = []
    for row in rows:
        if row["candidate"] and any(p["video"] == row["video"] and
                                    row["start"] < p["end"] and p["start"] < row["end"]
                                    for p in accepted):
            row["candidate"] = False
            row["suppressed_overlap"] = True
        if row["candidate"]:
            accepted.append(row)
    return {"weights": weights, "threshold": threshold, "duration": duration,
            "padding": padding, "rows": rows,
            "warning": "Heuristic scores, not calibrated highlight probabilities. Missing active signals block selection."}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--weights", type=Path)
    parser.add_argument("--threshold", type=float, default=.55)
    parser.add_argument("--duration", type=float, default=4)
    args = parser.parse_args()
    report, _ = attributes(args.workspace.resolve())
    weights = json.loads(args.weights.read_text()) if args.weights else None
    result = rank(report, weights, args.threshold, args.duration)
    write_json(args.workspace / "candidates.json", result)
    print(json.dumps({"segments": len(result["rows"]),
                      "candidates": sum(r["candidate"] for r in result["rows"])}))


if __name__ == "__main__":
    main()
