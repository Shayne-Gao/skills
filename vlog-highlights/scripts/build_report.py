"""Package every analyzed scene into one offline HTML comparison report."""
import argparse
import base64
import hashlib
import json
from pathlib import Path

from analyze import ROOT, write_json
from enrich import confined
from rank_segments import attributes, rank


def data_uri(path, mime):
    return "data:" + mime + ";base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.workspace.resolve()
    report, ledger = attributes(root)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    expected = {s["id"] for v in manifest["videos"] for s in v["segments"]}
    actual = {s["id"] for s in report["segments"]}
    if expected != actual:
        raise ValueError(f"Report does not cover all source scenes: {len(actual)}/{len(expected)}")
    media = {}
    for segment in report["segments"]:
        folder = root / "media" / segment["id"]
        media[segment["id"]] = {
            "contact": data_uri(confined(root, segment["contact_sheet"]), "image/jpeg"),
            "cover": data_uri(folder / segment["frames"][len(segment["frames"]) // 2]["file"], "image/jpeg"),
            "preview": data_uri(confined(root, segment["preview"]), "video/mp4")}
    unavailable = [name for name, value in report["modules"].items()
                   if value["status"] != "ready"]
    payload = {"report": report, "media": media,
               "usage": {k: v for k, v in ledger.items() if k != "requests"},
               "module_note": "不可用模块：" + "、".join(unavailable) + "。" if unavailable else ""}
    proxy_root = args.manifest.resolve().parent
    payload["videos"] = {
        video["path"]: {
            "id": video["id"], "name": video["name"], "duration": video["duration"],
            "width": video["width"], "height": video["height"], "fps": video["fps"],
            "preview": data_uri(confined(proxy_root, video["proxy"]), "video/mp4")}
        for video in manifest["videos"]}
    estimate_path = root / "token_estimates.json"
    caption_path = root / "agent_evaluations.json"
    if estimate_path.exists() and caption_path.exists():
        estimates = json.loads(estimate_path.read_text(encoding="utf-8"))
        if estimates.get("caption_cache_sha256") == hashlib.sha256(caption_path.read_bytes()).hexdigest():
            payload["token_estimates"] = estimates
    text = (ROOT / "assets" / "report.html").read_text(encoding="utf-8")
    # Escape script-closing text in filenames, transcripts and generated captions.
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    if not args.out.parent.is_dir():
        raise ValueError("Output parent directory must already exist")
    temporary = args.out.with_suffix(".tmp")
    temporary.write_text(text.replace("__REPORT_DATA__", encoded), encoding="utf-8")
    temporary.replace(args.out)
    settings = {"action": 2, "distinctiveness": 1, "aesthetics": .5,
                "quality": .5, "smile": 0, "speech": 0}
    ranking = rank(report, settings, threshold=.65, duration=4)
    write_json(root / "report_highlights.json", ranking)
    print(json.dumps({"videos": len(manifest["videos"]), "scenes": len(actual),
                      "vision_descriptions": sum(bool(s["cloud"]) for s in report["segments"]),
                      "highlight_suggestions": sum(r["candidate"] for r in ranking["rows"]),
                      "html_megabytes": round(args.out.stat().st_size / 1024**2, 2),
                      "unavailable_modules": unavailable}))


if __name__ == "__main__":
    main()
