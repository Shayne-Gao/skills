"""Integration checks use temporary annotation storage, never user selections."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from serve import create_app, validate_selection


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True, type=Path)
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    manifest = json.loads((workspace / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["complete"], "Analysis has not completed"
    assert manifest["videos"], "No valid videos"
    checked = 0
    for video in manifest["videos"]:
        assert (workspace / video["proxy"]).exists()
        end = 0
        for segment in video["segments"]:
            assert abs(segment["start"] - end) < .1, "Navigation coverage gap"
            assert segment["end"] > segment["start"]
            for frame in segment["frames"]:
                assert segment["start"] <= frame["time"] <= segment["end"]
                assert (workspace / frame["image"]).is_file()
                checked += 1
            end = segment["end"]
        assert abs(end - video["duration"]) < .1
    video = manifest["videos"][0]
    segment = video["segments"][0]
    item = {"id": "smoke-check", "video_id": video["id"], "segment_id": segment["id"],
            "start": 0, "end": min(1, video["duration"]), "note": "integration check",
            "priority": "required"}
    assert validate_selection([item], manifest)[0]["video"] == video["path"]
    for invalid in [{**item, "end": video["duration"] + 1}, {**item, "start": -1},
                    {**item, "end": float("nan")}, {**item, "end": True},
                    {**item, "video_id": "missing"}, {**item, "end": 0}]:
        try:
            validate_selection([invalid], manifest)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid annotation accepted")
    with tempfile.TemporaryDirectory(prefix="vlog-api-check-") as folder:
        temp = Path(folder)
        shutil.copyfile(workspace / "manifest.json", temp / "manifest.json")
        app = create_app(temp)
        client = app.test_client()
        assert client.get("/").status_code == 200
        assert client.get("/api/manifest").json.get("source_root") is None
        assert client.get("/api/selections").json["revision"] == 0
        payload = {"revision": 0, "selections": [item]}
        assert client.put("/api/selections", json=payload).status_code == 403
        assert client.put("/api/selections", json=payload,
                          headers={"X-Vlog-Local": "1", "Origin": "https://evil.example"}).status_code == 403
        saved = client.put("/api/selections", json=payload, headers={"X-Vlog-Local": "1"})
        assert saved.status_code == 200
        assert saved.json["revision"] == 1
        assert create_app(temp).test_client().get("/api/selections").json["selections"][0]["note"] == item["note"]
        assert client.put("/api/selections", json=payload,
                          headers={"X-Vlog-Local": "1"}).status_code == 409
        exported = client.get("/api/export")
        assert exported.status_code == 200
        assert exported.json["path_mode"] == "relative_to_video_folder"
        assert not Path(exported.json["selections"][0]["video"]).is_absolute()
        assert client.get("/media/../../manifest.json").status_code == 404
        assert client.get("/", headers={"Host": "evil.example"}).status_code == 403
    print(f"PASS: {len(manifest['videos'])} videos, {checked} frames; coverage, persistence,"
          " export, invalid ranges, concurrency and loopback checks.")
    if manifest["errors"]:
        print("Source failures:", len(manifest["errors"]))


if __name__ == "__main__":
    main()
