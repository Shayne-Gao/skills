"""Build cached local segment dossiers and timestamped contact sheets."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import time
import urllib.request

from analyze import ROOT, ffmpeg, load_clip, write_json

os.environ.setdefault("YOLO_CONFIG_DIR", str(ROOT / ".models" / "ultralytics"))
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("DO_NOT_TRACK", "1")

import numpy as np
from PIL import Image, ImageDraw, ImageOps

VERSION = 1
MODULES = ["clip", "yolo", "places", "face", "nima", "laion", "clipiqa", "audio", "whisper"]
PROMPTS = {
    "scene": ["beach", "mountains", "city street", "temple", "restaurant",
              "swimming pool", "forest", "hotel room", "sunset", "night scene"],
    "content": ["people smiling", "a person jumping", "people eating food",
                "people swimming", "aerial landscape", "people walking",
                "a close-up of food", "a boat on water", "people talking"],
    "appearance": ["a sharp clear image", "a blurry image", "an overexposed image",
                   "a dark image", "a colorful image"],
}


def confined(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Path escapes configured directory")
    return path


def download(url, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        return destination
    temporary = destination.with_suffix(destination.suffix + ".part")
    try:
        with urllib.request.urlopen(url, timeout=60) as response, temporary.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def engine(name, device):
    import torch
    if name == "clip":
        model, transform, _, actual = load_clip(device)
        import open_clip
        labels = [(group, text) for group, texts in PROMPTS.items() for text in texts]
        with torch.inference_mode():
            vectors = model.encode_text(open_clip.get_tokenizer("ViT-B-32")(
                ["a photo of " + text for _, text in labels]).to(actual)).float()
            vectors /= vectors.norm(dim=-1, keepdim=True)
        return (model, transform, vectors, labels, actual), {"model": "OpenAI CLIP ViT-B/32"}
    if name == "yolo":
        from ultralytics import YOLO
        path = download("https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11n.pt",
                        ROOT / ".models" / "yolo" / "yolo11n.pt")
        return YOLO(str(path)), {"model": "YOLO11n COCO", "sha256": checksum(path)}
    if name == "places":
        from torchvision import models, transforms
        folder = ROOT / ".models" / "places365"
        labels_path = download(
            "https://raw.githubusercontent.com/CSAILVision/places365/master/categories_places365.txt",
            folder / "categories_places365.txt")
        labels = [line.split()[0][3:].replace("_", " ")
                  for line in labels_path.read_text().splitlines()]
        if len(labels) != 365:
            raise ValueError("Places365 label count mismatch")
        transform = transforms.Compose([
            transforms.Resize(256), transforms.CenterCrop(224), transforms.ToTensor(),
            transforms.Normalize([.485, .456, .406], [.229, .224, .225])])
        original_error = None
        try:
            path = download("https://places2.csail.mit.edu/models_places365/resnet18_places365.pth.tar",
                            folder / "resnet18_places365.pth.tar")
        except urllib.error.URLError as exc:
            original_error = str(exc)
        if original_error is None:
            checkpoint = torch.load(path, map_location="cpu", weights_only=True)
            model = models.resnet18(num_classes=365)
            model.load_state_dict({k.removeprefix("module."): v
                                   for k, v in checkpoint["state_dict"].items()})
            model.eval().to(device)
            return (model, transform, labels, "pytorch"), {
                "model": "Places365 ResNet18", "sha256": checksum(path), "device": device}
        # The legacy publisher serves HTTP only; retain TLS checks via a pinned HTTPS conversion.
        import onnxruntime as ort
        revision = "807a738ad0bf6c700d89c1f14f345b6e2877a940"
        url = ("https://huggingface.co/mlboydaisuke/Places365-ResNet18-OpenVINO/resolve/"
               + revision + "/places_fp16.onnx")
        path = download(url, folder / "places365_resnet18_fp16.onnx")
        expected = "c076eeab9d1cc9679ffa08f93c2e3cb5c74734577b2c7221a60f53c57567042a"
        if checksum(path) != expected:
            raise ValueError("Pinned Places365 ONNX SHA-256 mismatch")
        model = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        inputs = model.get_inputs()
        if len(inputs) != 1 or inputs[0].shape != [1, 3, 224, 224] or inputs[0].type != "tensor(float)":
            raise ValueError("Unexpected Places365 ONNX input contract")
        output = model.run(None, {inputs[0].name: np.zeros((1, 3, 224, 224), dtype=np.float32)})[0]
        if output.shape != (1, 365) or not np.isfinite(output).all():
            raise ValueError("Unexpected Places365 ONNX output contract")
        return (model, transform, labels, "onnx"), {
            "model": "Places365 ResNet18 (third-party fp16 ONNX conversion)",
            "backend": "onnxruntime", "device": "cpu", "source_url": url,
            "revision": revision, "sha256": expected, "original_download_error": original_error,
            "conversion_equivalence": "Publisher reports matching upstream outputs; not independently compared locally"}
    if name == "face":
        import mediapipe as mp
        path = download(
            "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
            ROOT / ".models" / "mediapipe" / "face_landmarker.task")
        options = mp.tasks.vision.FaceLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(path)),
            num_faces=8, output_face_blendshapes=True)
        return mp.tasks.vision.FaceLandmarker.create_from_options(options), {
            "model": "MediaPipe Face Landmarker", "identity_recognition": False,
            "sha256": checksum(path)}
    if name in {"nima", "laion", "clipiqa"}:
        import pyiqa
        model_name = {"nima": "nima", "laion": "laion_aes", "clipiqa": "clipiqa"}[name]
        return pyiqa.create_metric(model_name, device=device), {
            "model": model_name, "score_is_highlight": False}
    if name == "audio":
        import librosa
        from faster_whisper.vad import get_speech_timestamps
        # A silence-only call also materializes the bundled local VAD session.
        get_speech_timestamps(np.zeros(16000, dtype=np.float32))
        return librosa, {"model": "librosa + bundled Silero VAD (ONNX)"}
    if name == "whisper":
        from faster_whisper import WhisperModel
        return WhisperModel("small", device="cpu", compute_type="int8",
                            download_root=str(ROOT / ".models" / "whisper")), {
                                "model": "Whisper small", "device": "cpu/int8"}
    raise ValueError(name)


def contact_sheet(source, segment, folder, grid=3):
    folder.mkdir(parents=True, exist_ok=True)
    span = segment["end"] - segment["start"]
    times = [segment["start"] + span * (i + .5) / (grid * grid) for i in range(grid * grid)]
    images, frames = [], []
    sheet = Image.new("RGB", (320 * grid, 344 * grid), "#eeeeee")
    draw = ImageDraw.Draw(sheet)
    for index, at in enumerate(times):
        path = folder / f"frame-{index}.jpg"
        ffmpeg("-ss", f"{at:.6f}", "-i", source, "-frames:v", "1",
               "-vf", "scale=640:640:force_original_aspect_ratio=decrease", path)
        with Image.open(path) as image:
            image = image.convert("RGB")
            images.append(image.copy())
            thumb = ImageOps.contain(image, (320, 320))
        x, y = index % grid * 320, index // grid * 344
        sheet.paste(thumb, (x + (320 - thumb.width) // 2, y + (320 - thumb.height) // 2))
        draw.text((x + 8, y + 324), f"{index + 1} | source {at:.3f}s", fill="#111111")
        frames.append({"time": round(at, 4), "file": path.name})
    path = folder / "contact.jpg"
    sheet.save(path, quality=88)
    return images, frames, path


def infer(name, loaded, images, audio, device):
    import torch
    if name == "clip":
        model, transform, text, labels, actual = loaded
        with torch.inference_mode():
            batch = torch.stack([transform(i) for i in images]).to(actual)
            vectors = model.encode_image(batch).float()
            vectors /= vectors.norm(dim=-1, keepdim=True)
            scores = (vectors @ text.T).cpu().numpy()
        groups = {}
        for group in PROMPTS:
            indices = [i for i, (g, _) in enumerate(labels) if g == group]
            values = scores[:, indices].mean(axis=0)
            groups[group] = [{"label": labels[indices[i]][1], "similarity": round(float(values[i]), 4)}
                             for i in np.argsort(values)[::-1][:3]]
        return {"groups": groups, "score_is_probability": False}
    if name == "yolo":
        results = loaded.predict(images, verbose=False, device=device, conf=.35)
        counts = {}
        per_frame = []
        for result in results:
            current = {}
            for cls in result.boxes.cls.cpu().tolist():
                label = result.names[int(cls)]
                current[label] = current.get(label, 0) + 1
            per_frame.append(current)
            for label, count in current.items():
                counts[label] = max(counts.get(label, 0), count)
        return {"max_observed_count": counts, "per_frame": per_frame,
                "count_is_unique_people": False}
    if name == "places":
        model, transform, labels, backend = loaded
        if backend == "onnx":
            values = [model.run(None, {model.get_inputs()[0].name:
                      transform(image).unsqueeze(0).numpy()})[0][0] for image in images]
            logits = torch.from_numpy(np.stack(values))
            predictions = torch.softmax(logits, dim=1).mean(dim=0)
        else:
            with torch.inference_mode():
                predictions = torch.softmax(model(torch.stack([transform(i) for i in images]).to(device)),
                                            dim=1).mean(dim=0)
        values, indices = predictions.topk(3)
        return {"matches": [{"label": labels[i], "model_score": round(float(s), 4)}
                            for i, s in zip(indices.cpu().tolist(), values.cpu().tolist())]}
    if name == "face":
        import mediapipe as mp
        result_frames = []
        for image in images:
            result = loaded.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
                                            data=np.asarray(image)))
            smiles = []
            for face in result.face_blendshapes:
                scores = {c.category_name: c.score for c in face}
                smiles.append(round((scores.get("mouthSmileLeft", 0) +
                                     scores.get("mouthSmileRight", 0)) / 2, 4))
            result_frames.append({"faces": len(result.face_landmarks), "smile_signals": smiles})
        return {"frames": result_frames, "identity_known": False,
                "smile_is_emotion": False}
    if name in {"nima", "laion", "clipiqa"}:
        values = []
        for image in images:
            resized = ImageOps.contain(image, (512, 512))
            tensor = torch.from_numpy(np.array(resized).copy()).permute(2, 0, 1).float() / 255
            with torch.inference_mode():
                value = loaded(tensor.unsqueeze(0).to(device)).float().cpu().reshape(-1)
            values.append(float(value.mean()))
        return {"mean": round(float(np.mean(values)), 4),
                "per_frame": [round(v, 4) for v in values],
                "native_scale": True, "lower_better": bool(loaded.lower_better)}
    if name == "audio":
        if audio is None or not len(audio):
            return {"has_audio": False}
        from faster_whisper.vad import get_speech_timestamps
        regions = get_speech_timestamps(audio)
        rms = loaded.feature.rms(y=audio).flatten()
        tempo, beats = loaded.beat.beat_track(y=audio, sr=16000)
        return {"has_audio": True, "rms_mean": round(float(rms.mean()), 5),
                "peak": round(float(np.abs(audio).max()), 5),
                "tempo_candidate_bpm": round(float(np.asarray(tempo).reshape(-1)[0]), 2),
                "beat_times": np.round(loaded.frames_to_time(beats, sr=16000), 3).tolist(),
                "speech_regions": [{"start": r["start"] / 16000, "end": r["end"] / 16000}
                                   for r in regions],
                "beat_is_music_confirmed": False}
    if name == "whisper":
        if audio is None or not len(audio):
            return {"transcript": [], "reason": "no audio"}
        from faster_whisper.vad import get_speech_timestamps
        if not get_speech_timestamps(audio):
            return {"transcript": [], "reason": "VAD found no speech"}
        pieces, _ = loaded.transcribe(audio, vad_filter=True)
        transcript = [{"start": round(p.start, 3), "end": round(p.end, 3),
                       "text": p.text.strip()} for p in pieces if p.text.strip()]
        result = {"transcript": transcript, "timestamps": "relative_to_segment",
                  "may_hallucinate": True, "vad_detected_speech": True}
        if not transcript:
            result["reason"] = "Whisper returned no text after VAD detected speech"
        return result
    raise ValueError(name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / ".runtime" / "experiment")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--modules", default=",".join(MODULES))
    parser.add_argument("--device", choices=["cpu", "mps", "cuda"], default="cpu")
    parser.add_argument("--grid", type=int, choices=[2, 3], default=3)
    parser.add_argument("--download-models", action="store_true")
    args = parser.parse_args()
    names = args.modules.split(",")
    if set(names) - set(MODULES) or args.limit < 1:
        parser.error("Invalid modules or limit")
    args.out.mkdir(parents=True, exist_ok=True)
    report_path = args.out / ("model_status.json" if args.download_models else "experiment.json")
    report = {"schema": VERSION, "purpose": "local dossier experiment, not selected highlights",
              "cloud_requests": 0, "device": args.device, "modules": {}, "segments": []}
    if report_path.exists() and not args.download_models:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report.get("device") != args.device or report.get("schema") != VERSION:
            parser.error("Use a separate output directory for a different device/schema")
    entries = []
    if not args.download_models:
        if not args.workspace:
            parser.error("--workspace is required")
        workspace = args.workspace.resolve()
        manifest = json.loads((workspace / "manifest.json").read_text(encoding="utf-8"))
        source_root = Path(manifest["source_root"]).resolve()
        # One longest browsing segment per video first; not an inferred highlight ranking.
        ordered = [sorted(v["segments"], key=lambda s: s["end"] - s["start"], reverse=True)
                   for v in manifest["videos"]]
        for level in range(max(map(len, ordered), default=0)):
            entries.extend((v, segments[level]) for v, segments in zip(manifest["videos"], ordered)
                           if level < len(segments))
        entries = entries[:args.limit]
        old = {s["id"]: s for s in report["segments"]}
        report["segments"] = []
        for video, segment in entries:
            source = confined(source_root, video["path"])
            fingerprint = [source.stat().st_size, source.stat().st_mtime_ns,
                           segment["start"], segment["end"], VERSION, args.grid]
            item = old.get(segment["id"], {})
            if item.get("fingerprint") != fingerprint:
                item = {"id": segment["id"], "video": video["path"],
                        "start": segment["start"], "end": segment["end"],
                        "width": video["width"], "height": video["height"],
                        "fps": video["fps"], "fingerprint": fingerprint,
                        "quality": segment.get("quality", {}), "fields": {}}
            folder = args.out / "media" / segment["id"]
            if not item.get("contact_sheet") or not (args.out / item["contact_sheet"]).exists():
                _, frames, sheet = contact_sheet(source, segment, folder, args.grid)
                item["frames"] = frames
                item["contact_sheet"] = sheet.relative_to(args.out).as_posix()
                ffmpeg("-ss", segment["start"], "-i", source,
                       "-t", segment["end"] - segment["start"],
                       "-vf", "scale=640:640:force_original_aspect_ratio=decrease:force_divisible_by=2",
                       "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
                       "-c:a", "aac", "-movflags", "+faststart", folder / "preview.mp4")
                item["preview"] = (folder / "preview.mp4").relative_to(args.out).as_posix()
            report["segments"].append(item)
        write_json(report_path, report)
    for name in names:
        pending = [i for i, (_, _) in enumerate(entries)
                   if report["segments"][i]["fields"].get(name, {}).get("status") != "ok"
                   or (name == "whisper"
                       and not report["segments"][i]["fields"][name].get("data", {}).get("transcript")
                       and not report["segments"][i]["fields"][name].get("data", {}).get("reason"))]
        if not pending and not args.download_models:
            print(f"{name}: cached", flush=True)
            continue
        started = time.monotonic()
        print(f"{name}: loading local model", flush=True)
        try:
            loaded, metadata = engine(name, args.device)
            report["modules"][name] = {"status": "ready", **metadata}
        except Exception as exc:
            report["modules"][name] = {"status": "unavailable", "error": str(exc)[:600]}
            for index in pending:
                report["segments"][index]["fields"][name] = {
                    "status": "unavailable", "error": str(exc)[:600]}
            print(f"{name}: unavailable: {str(exc)[:200]}", flush=True)
            write_json(report_path, report)
            continue
        for index in pending:
            video, segment = entries[index]
            item = report["segments"][index]
            folder = args.out / "media" / segment["id"]
            t0 = time.monotonic()
            try:
                images = [Image.open(folder / f["file"]).convert("RGB") for f in item["frames"]]
                audio = None
                if name in {"audio", "whisper"} and video["has_audio"]:
                    raw = ffmpeg("-ss", segment["start"], "-i", confined(source_root, video["path"]),
                                 "-t", segment["end"] - segment["start"], "-vn", "-ac", "1",
                                 "-ar", "16000", "-f", "f32le", "pipe:1", binary=True)
                    audio = np.frombuffer(raw, dtype="<f4").copy()
                data = infer(name, loaded, images, audio, args.device)
                item["fields"][name] = {"status": "ok", "data": data,
                                        "seconds": round(time.monotonic() - t0, 3)}
            except Exception as exc:
                item["fields"][name] = {"status": "failed", "error": str(exc)[:600]}
            write_json(report_path, report)
            print(f"{name}: {index + 1}/{len(entries)} {item['fields'][name]['status']}", flush=True)
        if name == "face":
            loaded.close()
        del loaded
        import gc
        gc.collect()
        report["modules"][name]["seconds"] = round(time.monotonic() - started, 3)
        write_json(report_path, report)
    report["built_at"] = time.time()
    write_json(report_path, report)
    print(json.dumps({"segments": len(entries), "modules": {
        k: v["status"] for k, v in report["modules"].items()}, "cloud_requests": 0}), flush=True)


if __name__ == "__main__":
    main()
