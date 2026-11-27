"""Build a resumable local video index. No cloud inference or source writes."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("HF_HOME", str(ROOT / ".models" / "huggingface"))
os.environ.setdefault("TORCH_HOME", str(ROOT / ".models" / "torch"))
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

import av
import imageio_ffmpeg
import numpy as np
from PIL import Image
import truststore

truststore.inject_into_ssl()

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".m4v", ".webm", ".mts", ".m2ts"}
SCHEMA = 2
TAGS = [
    ("海边", "a photo of a beach, ocean, waves and coastline"),
    ("航拍", "an aerial drone photograph of landscape from above"),
    ("山林", "a photo of mountains, forest and green trees"),
    ("城市", "a photo of city streets, buildings and architecture"),
    ("美食", "a photo of food, a meal, drinks or a restaurant"),
    ("人物", "a photo of people, friends or a family"),
    ("水上活动", "a photo of swimming, diving, snorkeling or boating"),
    ("日落", "a photo of a sunset or sunrise sky"),
    ("室内", "a photo of a room, hotel or indoor interior"),
    ("交通", "a photo of a vehicle, train, airplane or road"),
]


def write_json(path, value):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def ffmpeg(*args, binary=False):
    result = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin",
                             "-y", *map(str, args)], capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace")[-2000:])
    return result.stdout if binary else None


def probe(path):
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        # Container duration may include audio padding after the final video frame.
        duration = (float(stream.duration * stream.time_base) if stream.duration
                    else float(container.duration / av.time_base) if container.duration else 0)
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("Cannot determine video duration")
        return {"duration": duration, "width": stream.width, "height": stream.height,
                "fps": float(stream.average_rate or 0), "has_audio": bool(container.streams.audio)}


def scenes(path, duration, max_segment):
    """Scene boundaries aid navigation; long takes are subdivided, never discarded."""
    warning = None
    try:
        from scenedetect import open_video, SceneManager, ContentDetector
        video = open_video(str(path))
        try:
            manager = SceneManager()
            manager.add_detector(ContentDetector(threshold=27))
            manager.detect_scenes(video, show_progress=False)
            ranges = [(s.get_seconds(), e.get_seconds()) for s, e in manager.get_scene_list()]
        finally:
            if hasattr(video, "close"):
                video.close()
    except Exception as exc:
        warning = f"Scene detection fallback: {exc}"
        ranges = []
    # Include endpoints explicitly so detection cannot hide the beginning or tail.
    boundaries = sorted({0.0, duration, *[min(duration, max(0, t)) for r in ranges for t in r]})
    result = []
    for start, end in zip(boundaries, boundaries[1:]):
        if end <= start:
            continue
        count = max(1, math.ceil((end - start) / max_segment))
        result.extend((start + (end - start) * i / count,
                       start + (end - start) * (i + 1) / count) for i in range(count))
    return result, warning


def load_clip(requested_device="auto"):
    import open_clip
    import torch
    device = requested_device if requested_device != "auto" else (
        "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu")
    cache = ROOT / ".models" / "clip"
    cache.mkdir(parents=True, exist_ok=True)
    # Use the publisher's original weights URL, not a cloud inference API.
    cfg = open_clip.get_pretrained_cfg("ViT-B-32", "openai")
    weights = open_clip.download_pretrained(cfg, prefer_hf_hub=False, cache_dir=str(cache))
    # Publisher SHA-256 is embedded in this official URL; verify before loading TorchScript.
    expected = cfg["url"].split("/")[-2]
    with open(weights, "rb") as checkpoint:
        digest = hashlib.sha256(checkpoint.read()).hexdigest()
    if len(expected) != 64 or digest != expected:
        raise RuntimeError("CLIP publisher checksum mismatch")
    model, _, transform = open_clip.create_model_and_transforms(
        "ViT-B-32", pretrained=weights, device=device, force_quick_gelu=True,
        weights_only=False)
    model.eval()
    tokenizer = open_clip.get_tokenizer("ViT-B-32")
    with torch.inference_mode():
        text = model.encode_text(tokenizer([t[1] for t in TAGS]).to(device)).float()
        text /= text.norm(dim=-1, keepdim=True)
    print(f"CLIP ready ({device}); labels are references, not highlight scores", flush=True)
    return model, transform, text, device


def enrich_clip(workspace, segments, engine):
    import torch
    model, transform, text, device = engine
    embeddings = []
    for segment in segments:
        frames = segment["frames"]
        batch = torch.stack([transform(Image.open(workspace / f["image"]).convert("RGB"))
                             for f in frames]).to(device)
        with torch.inference_mode():
            vectors = model.encode_image(batch).float()
            vectors /= vectors.norm(dim=-1, keepdim=True)
            vector = vectors.mean(dim=0)
            vector /= vector.norm()
            sims = (vector @ text.T).cpu().numpy()
        best = np.argsort(sims)[::-1][:2]
        segment["tags"] = [TAGS[i][0] for i in best]
        segment["tag_matches"] = [{"tag": TAGS[i][0], "similarity": round(float(sims[i]), 3)}
                                  for i in best]
        embeddings.append(vector.cpu().numpy())
    return np.array(embeddings, dtype=np.float32)


def analyze_video(source, relative, workspace, args, clip_engine, whisper):
    stat = source.stat()
    identity = hashlib.sha256(relative.encode("utf-8")).hexdigest()[:16]
    fingerprint = [SCHEMA, stat.st_size, stat.st_mtime_ns, args.interval,
                   args.max_segment, args.clip, args.speech]
    folder = workspace / "media" / identity
    folder.mkdir(parents=True, exist_ok=True)
    cached = folder / "index.json"
    if cached.exists():
        old = json.loads(cached.read_text(encoding="utf-8"))
        expected = [workspace / old["proxy"], *[workspace / f["image"]
                    for s in old["segments"] for f in s["frames"]]]
        if old.get("fingerprint") == fingerprint and all(p.exists() for p in expected):
            if not args.clip or (folder / "embeddings.npy").exists():
                print("  cached", flush=True)
                return old
    info = probe(source)
    proxy = folder / "preview.mp4"
    temporary = folder / "preview.tmp.mp4"
    ffmpeg("-i", source, "-map", "0:v:0", "-map", "0:a:0?",
           "-vf", "scale=960:960:force_original_aspect_ratio=decrease:force_divisible_by=2",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", temporary)
    os.replace(temporary, proxy)
    ranges, warning = scenes(proxy, info["duration"], args.max_segment)
    segments = []
    for number, (start, end) in enumerate(ranges):
        count = max(1, math.ceil((end - start) / args.interval))
        times = [start + (end - start) * (i + 0.5) / count for i in range(count)]
        frames, quality, changes = [], [], []
        previous = None
        for index, at in enumerate(times):
            image = folder / f"s{number:04d}_{index:03d}.png"
            ffmpeg("-ss", f"{at:.6f}", "-i", proxy, "-frames:v", "1",
                   "-vf", "scale=320:-2,format=rgb24", image)
            frames.append({"time": round(at, 4), "image": image.relative_to(workspace).as_posix()})
            import cv2
            gray = np.array(Image.open(image).convert("L").resize((160, 90)))
            quality.append(float(cv2.Laplacian(gray, cv2.CV_64F).var()))
            if previous is not None:
                changes.append(float(np.abs(gray.astype(float) - previous).mean() / 255))
            previous = gray.astype(float)
        representative = frames[int(np.argmax(quality))]
        segments.append({"id": f"{identity}-{number:04d}", "video_id": identity,
                         "start": start, "end": end, "frames": frames,
                         "cover": representative["image"], "tags": [],
                         "motion": round(float(np.mean(changes)), 3) if changes else None,
                         "similar": []})
    waveform = []
    if info["has_audio"]:
        raw = ffmpeg("-i", proxy, "-vn", "-ac", "1", "-ar", "8000",
                     "-f", "f32le", "pipe:1", binary=True)
        audio = np.frombuffer(raw, dtype="<f4")
        # Preserve absolute amplitude, rather than turning quiet clips into loud-looking ones.
        for chunk in np.array_split(audio, min(400, max(1, len(audio) // 800))):
            waveform.append(round(float(np.max(np.abs(chunk))), 4) if len(chunk) else 0)
    transcript = []
    if whisper is not None and info["has_audio"]:
        pieces, _ = whisper.transcribe(str(proxy), vad_filter=True)
        transcript = [{"start": float(s.start), "end": float(s.end), "text": s.text.strip()}
                      for s in pieces if s.text.strip()]
    if clip_engine:
        np.save(folder / "embeddings.npy", enrich_clip(workspace, segments, clip_engine))
    result = {"id": identity, "path": relative, "name": source.name, **info,
              "proxy": proxy.relative_to(workspace).as_posix(), "segments": segments,
              "waveform": waveform, "transcript": transcript, "fingerprint": fingerprint,
              "warning": warning}
    write_json(cached, result)
    return result


def add_similar(workspace, videos):
    segments, vectors = [], []
    for video in videos:
        path = workspace / "media" / video["id"] / "embeddings.npy"
        if not path.exists():
            continue
        matrix = np.load(path)
        if len(matrix) != len(video["segments"]):
            continue
        segments.extend(video["segments"])
        vectors.extend(matrix)
    if not vectors:
        return
    matrix = np.asarray(vectors)
    # Row-at-a-time avoids an N x N matrix in Windows batch jobs.
    for i, segment in enumerate(segments):
        scores = matrix @ matrix[i]
        scores[i] = -1
        best = np.argsort(scores)[::-1][:6]
        segment["similar"] = [{"id": segments[j]["id"], "similarity": round(float(scores[j]), 3)}
                              for j in best if scores[j] >= 0.85][:3]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--videos", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / ".runtime" / "default")
    parser.add_argument("--interval", type=float, default=2)
    parser.add_argument("--max-segment", type=float, default=8)
    parser.add_argument("--clip", action="store_true")
    parser.add_argument("--device", choices=["auto", "cpu", "mps", "cuda"], default="auto")
    parser.add_argument("--speech", action="store_true")
    parser.add_argument("--download-clip", action="store_true")
    args = parser.parse_args()
    if args.download_clip:
        load_clip(args.device)
        return
    if not args.videos or not args.videos.is_dir():
        parser.error("--videos must be an existing directory")
    if args.interval <= 0 or args.max_segment <= 0:
        parser.error("Sampling intervals must be positive")
    source_root = args.videos.resolve()
    workspace = args.out.resolve()
    if workspace == source_root:
        parser.error("Output must not be the source directory")
    workspace.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in source_root.rglob("*")
                   if p.suffix.lower() in EXTENSIONS and p.is_file()
                   and workspace not in p.resolve().parents)
    if not files:
        parser.error("No videos found")
    clip_engine = load_clip(args.device) if args.clip else None
    whisper = None
    if args.speech:
        from faster_whisper import WhisperModel
        whisper = WhisperModel("small", device="cpu", compute_type="int8",
                               download_root=str(ROOT / ".models" / "huggingface" / "whisper"))
    videos, errors = [], []
    manifest_file = workspace / "manifest.json"
    for i, source in enumerate(files):
        relative = source.relative_to(source_root).as_posix()
        print(f"[{i + 1}/{len(files)}] {relative}", flush=True)
        try:
            videos.append(analyze_video(source, relative, workspace, args, clip_engine, whisper))
        except Exception as exc:
            print(f"  FAILED: {exc}", flush=True)
            errors.append({"path": relative, "error": str(exc)})
        write_json(manifest_file, {"schema": SCHEMA, "source_root": str(source_root),
                   "videos": videos, "errors": errors, "complete": False,
                   "options": {"clip": args.clip, "speech": args.speech, "interval": args.interval}})
    add_similar(workspace, videos)
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    manifest.update({"videos": videos, "complete": True, "built_at": time.time()})
    write_json(manifest_file, manifest)
    print(f"Ready: {len(videos)} videos, {sum(len(v['segments']) for v in videos)} segments,"
          f" {len(errors)} errors. Workspace: {workspace}", flush=True)
    if not videos:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
