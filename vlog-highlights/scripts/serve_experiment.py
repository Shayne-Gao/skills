"""Loopback-only read-only dossiers and stateless local rescoring."""
import argparse
from pathlib import Path
from flask import Flask, jsonify, request, send_file, send_from_directory
from werkzeug.exceptions import BadRequest
from analyze import ROOT
from rank_segments import attributes, rank


def create_app(workspace):
    root = Path(workspace).resolve()
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 8192

    @app.before_request
    def local_only():
        if request.host.split(":")[0] not in {"localhost", "127.0.0.1"}:
            return jsonify(error="Loopback host only"), 403
        if request.method == "POST":
            if request.headers.get("X-Vlog-Local") != "1" or not request.is_json:
                return jsonify(error="Local JSON required"), 403
            if request.headers.get("Origin", request.host_url.rstrip("/")) != request.host_url.rstrip("/"):
                return jsonify(error="Cross-origin request rejected"), 403

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/")
    def home():
        return send_file(ROOT / "assets" / "experiment.html")

    @app.get("/media/<path:filename>")
    def media(filename):
        return send_from_directory(root / "media", filename, conditional=True)

    @app.get("/api/dossiers")
    def dossiers():
        report, ledger = attributes(root)
        public = {k: v for k, v in report.items() if k != "source_root"}
        return jsonify(report=public, usage={k: v for k, v in ledger.items() if k != "requests"},
                       ranking=rank(report))

    @app.post("/api/rank")
    def score():
        try:
            payload = request.get_json()
            if not isinstance(payload, dict):
                raise ValueError("Invalid settings")
            report, _ = attributes(root)
            return jsonify(report=report, ranking=rank(
                report, payload.get("weights"), payload.get("threshold", .55),
                payload.get("duration", 4), payload.get("padding", .4)))
        except (ValueError, TypeError, BadRequest) as exc:
            return jsonify(error=str(exc)), 400

    return app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, default=ROOT / ".runtime" / "experiment")
    parser.add_argument("--port", type=int, default=8878)
    args = parser.parse_args()
    print(f"Open http://127.0.0.1:{args.port}/", flush=True)
    create_app(args.workspace).run(host="127.0.0.1", port=args.port, debug=False)


if __name__ == "__main__":
    main()
