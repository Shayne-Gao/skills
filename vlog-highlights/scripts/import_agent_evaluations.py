"""Validate and cache evaluations made by the current conversation's vision model."""
import argparse
import hashlib
import json
from pathlib import Path
import time

from analyze import write_json
from describe_cloud import validate_caption
from enrich import confined


def image_fingerprint(root, segment):
    binding = {k: segment[k] for k in ("id", "start", "end", "fingerprint", "frames")}
    return hashlib.sha256(confined(root, segment["contact_sheet"]).read_bytes() +
                          json.dumps(binding, sort_keys=True).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    args = parser.parse_args()
    root = args.workspace.resolve()
    report = json.loads((root / "experiment.json").read_text(encoding="utf-8"))
    raw = json.loads(args.results.read_text(encoding="utf-8"))
    segments = {s["id"]: s for s in report["segments"]}
    rows, seen = [], set()
    for result in raw["results"]:
        identity = result["segment_id"]
        if identity not in segments or identity in seen:
            raise ValueError("Unknown or duplicate segment")
        seen.add(identity)
        if result["status"] not in {"ok", "image_reader_blocked"}:
            raise ValueError("Unsupported result status")
        row = {**result, "image_fingerprint": image_fingerprint(root, segments[identity])}
        if row["status"] == "ok":
            row["caption"] = validate_caption(row["caption"], segments[identity])
        rows.append(row)
    if raw.get("source") != "current_conversation_visual_model":
        raise ValueError("Unsupported provenance")
    usage = raw["usage"]
    if any(usage.get(k) is not None for k in ("input_tokens", "output_tokens", "total_tokens", "cost_usd")):
        raise ValueError("This adapter has no actual provider usage; do not invent numbers")
    result = {"schema": 1, "source": raw["source"], "evaluated_at": time.time(),
              "usage": usage, "results": rows}
    cache_path = root / "agent_evaluations.json"
    if cache_path.exists():
        previous = json.loads(cache_path.read_text(encoding="utf-8"))
        retained = [r for r in previous["results"]
                    if r["segment_id"] not in seen and r["segment_id"] in segments
                    and r["image_fingerprint"] == image_fingerprint(root, segments[r["segment_id"]])]
        result["results"] = retained + rows
    result["usage"]["contact_sheets_requested"] = len(result["results"])
    result["usage"]["images_visible"] = sum(r["status"] == "ok" for r in result["results"])
    result["usage"]["images_blocked_by_reader"] = sum(
        r["status"] == "image_reader_blocked" for r in result["results"])
    result["usage"]["expected_sheets"] = len(segments)
    result["usage"]["unevaluated_sheets"] = len(segments) - len(result["results"])
    result["usage"]["status"] = ("complete_agent_analysis"
                                if result["usage"]["images_blocked_by_reader"] == 0
                                and result["usage"]["unevaluated_sheets"] == 0
                                else "partial_agent_analysis")
    write_json(root / "agent_evaluations.json", result)
    print(json.dumps({"saved": len(result["results"]),
                      "described": result["usage"]["images_visible"],
                      "actual_tokens": None, "cost_usd": None}))


if __name__ == "__main__":
    main()
