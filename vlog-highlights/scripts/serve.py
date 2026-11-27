"""Loopback-only selection UI with ranged video streaming and atomic saves."""
import argparse
import json
import math
from pathlib import Path
import threading
import time

from flask import Flask, jsonify, request, send_file, send_from_directory
from werkzeug.exceptions import BadRequest

from analyze import ROOT, write_json


def validate_selection(items, manifest):
    if not isinstance(items, list) or len(items) > 10000:
        raise ValueError("Invalid selection list")
    videos = {v["id"]: v for v in manifest["videos"]}
    segment_ids = {s["id"]: v["id"] for v in manifest["videos"] for s in v["segments"]}
    clean, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Invalid selection")
        identity = item.get("id")
        if not isinstance(identity, str) or not identity or len(identity) > 100 or identity in seen:
            raise ValueError("Invalid or duplicate selection ID")
        seen.add(identity)
        video_id = item.get("video_id")
        video = videos.get(video_id) if isinstance(video_id, str) else None
        if not video:
            raise ValueError("Unknown video")
        start, end = item.get("start"), item.get("end")
        if any(isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n)
               for n in (start, end)):
            raise ValueError("Times must be finite numbers")
        if not 0 <= start < end <= video["duration"] + 0.001:
            raise ValueError("Selection is outside the video")
        note = item.get("note", "")
        if not isinstance(note, str) or len(note) > 4000:
            raise ValueError("Note is too long")
        priority = item.get("priority", "flexible")
        if priority not in {"required", "flexible"}:
            raise ValueError("Invalid priority")
        segment_id = item.get("segment_id")
        if segment_id is not None and (
                not isinstance(segment_id, str) or segment_ids.get(segment_id) != video["id"]):
            raise ValueError("Unknown segment or wrong source video")
        clean.append({"id": identity, "video_id": video["id"], "video": video["path"],
                      "segment_id": segment_id, "start": start, "end": min(end, video["duration"]),
                      "note": note, "priority": priority})
    return clean


def create_app(workspace):
    workspace = Path(workspace).resolve()
    manifest = json.loads((workspace / "manifest.json").read_text(encoding="utf-8"))
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
    lock = threading.Lock()
    selection_path = workspace / "selections.json"

    @app.before_request
    def local_only():
        if request.host.split(":")[0] not in {"localhost", "127.0.0.1"}:
            return jsonify(error="Loopback host only"), 403
        if request.method in {"POST", "PUT", "DELETE"}:
            if request.headers.get("X-Vlog-Local") != "1" or not request.is_json:
                return jsonify(error="Local JSON request required"), 403
            origin = request.headers.get("Origin")
            if origin and origin != request.host_url.rstrip("/"):
                return jsonify(error="Cross-origin writes rejected"), 403

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.path == "/" or request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def selections():
        if not selection_path.exists():
            return {"schema": 1, "revision": 0, "selections": []}
        return json.loads(selection_path.read_text(encoding="utf-8"))

    @app.get("/")
    def home():
        return send_file(ROOT / "assets" / "index.html", conditional=False, max_age=0)

    @app.get("/api/manifest")
    def get_manifest():
        public = {k: v for k, v in manifest.items() if k != "source_root"}
        public["tags"] = sorted({t for v in manifest["videos"] for s in v["segments"] for t in s["tags"]})
        return jsonify(public)

    @app.get("/media/<path:filename>")
    def media(filename):
        return send_from_directory(workspace / "media", filename, conditional=True)

    @app.get("/api/selections")
    def get_selections():
        with lock:
            return jsonify(selections())

    @app.put("/api/selections")
    def put_selections():
        try:
            payload = request.get_json()
            if not isinstance(payload, dict):
                raise ValueError("Invalid payload")
            clean = validate_selection(payload.get("selections"), manifest)
            with lock:
                current = selections()
                if payload.get("revision") != current["revision"]:
                    return jsonify(error="另一页面更新了标注，请刷新后再修改。"), 409
                result = {"schema": 1, "revision": current["revision"] + 1,
                          "saved_at": time.time(), "selections": clean}
                write_json(selection_path, result)
            return jsonify(result)
        except (ValueError, BadRequest) as exc:
            return jsonify(error=str(exc)), 400

    @app.get("/api/export")
    def export():
        with lock:
            current = selections()
        response = jsonify({"schema": 1, "path_mode": "relative_to_video_folder",
                            "selections": current["selections"]})
        response.headers["Content-Disposition"] = 'attachment; filename="highlights.json"'
        return response

    return app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, default=ROOT / ".runtime" / "default")
    parser.add_argument("--port", type=int, default=8877)
    args = parser.parse_args()
    app = create_app(args.workspace)
    print(f"Open http://127.0.0.1:{args.port}/", flush=True)
    app.run(host="127.0.0.1", port=args.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
