"""Integration checks without writing selections or making cloud requests."""
import argparse
import json
import math
from pathlib import Path
import tempfile

from PIL import Image
from describe_cloud import validate_caption
from enrich import contact_sheet, confined
from rank_segments import DEFAULT_WEIGHTS, attributes, rank
from serve_experiment import create_app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--expected-segments", type=int, default=10)
    parser.add_argument("--require-places", action="store_true")
    args = parser.parse_args()
    root = args.workspace.resolve()
    report, ledger = attributes(root)
    assert len(report["segments"]) == args.expected_segments
    names = ["clip", "yolo", "face", "nima", "laion", "clipiqa", "audio", "whisper"]
    if args.require_places:
        names.append("places")
    for segment in report["segments"]:
        assert len(segment["frames"]) == 9
        assert all(segment["start"] <= f["time"] <= segment["end"] for f in segment["frames"])
        for name in names:
            assert segment["fields"][name]["status"] == "ok", (segment["id"], name)
        for name in ("nima", "laion", "clipiqa"):
            values = segment["fields"][name]["data"]
            assert len(values["per_frame"]) == 9 and math.isfinite(values["mean"])
            assert all(math.isfinite(v) for v in values["per_frame"])
        whisper = segment["fields"]["whisper"]["data"]
        assert whisper["transcript"] or whisper.get("reason") in (
            "no audio", "VAD found no speech", "Whisper returned no text after VAD detected speech")
        if args.require_places:
            matches = segment["fields"]["places"]["data"]["matches"]
            assert len(matches) == 3 and all(
                isinstance(m["label"], str) and math.isfinite(m["model_score"])
                and 0 <= m["model_score"] <= 1 for m in matches)
        with Image.open(root / segment["contact_sheet"]) as sheet:
            assert sheet.size == (960, 1032)
    weights = dict(DEFAULT_WEIGHTS, action=0, distinctiveness=0)
    ranked = rank(report, weights, threshold=0)
    assert all(r["coverage"] == 1 for r in ranked["rows"])
    assert any(r["candidate"] for r in ranked["rows"])
    assert all(not r["candidate"] for r in rank(report)["rows"] if r["missing"])
    by_id = {s["id"]: s for s in report["segments"]}
    for row in ranked["rows"]:
        segment = by_id[row["id"]]
        # Exports round to four decimals, while source timestamps remain fractional.
        assert segment["start"] - .0001 <= row["start"] < row["end"] <= segment["end"] + .0001
        assert row["end"] - row["start"] <= 4.001
    client = create_app(root).test_client()
    assert client.get("/", base_url="http://127.0.0.1").status_code == 200
    assert client.get("/api/dossiers", base_url="http://evil.example").status_code == 403
    assert client.post("/api/rank", json={}, base_url="http://127.0.0.1").status_code == 403
    assert client.post("/api/rank", json={"weights": weights},
                       headers={"X-Vlog-Local": "1"}, base_url="http://127.0.0.1").status_code == 200
    assert client.post("/api/rank", json={"duration": -1},
                       headers={"X-Vlog-Local": "1"}, base_url="http://127.0.0.1").status_code == 400
    path = report["segments"][0]["preview"]
    assert client.get("/" + path, headers={"Range": "bytes=0-99"},
                      base_url="http://127.0.0.1").status_code == 206
    first = report["segments"][0]
    with tempfile.TemporaryDirectory() as directory:
        _, frames, sheet = contact_sheet(confined(args.source_root.resolve(), first["video"]),
                                        first, Path(directory), grid=2)
        assert len(frames) == 4
        with Image.open(sheet) as image:
            assert image.size == (640, 688)
    caption = {"description": "fixture, not a model result", "events": [],
               "evaluation": {"action_clarity": .5, "visual_distinctiveness": .5,
                              "reason": "validation fixture"}, "uncertain": []}
    validate_caption(caption, first)
    caption["evaluation"]["action_clarity"] = 2
    try:
        validate_caption(caption, first)
    except ValueError:
        pass
    else:
        raise AssertionError("Out-of-range cloud evaluation accepted")
    print(json.dumps({"status": "PASS", "segments": len(report["segments"]),
                      "local_candidates_at_zero_threshold": sum(r["candidate"] for r in ranked["rows"]),
                      "cloud_requests": len(ledger["requests"]),
                      "local_module_count": len(names),
                      "checks": ["timestamps", "all_required_local_modules", "finite_scores",
                                 "explicit_empty_transcript_reasons", "both_grid_sizes",
                                 "ranking_bounds", "missing_signals", "host_guard", "video_range",
                                 "evaluation_schema"]}))


if __name__ == "__main__":
    main()
