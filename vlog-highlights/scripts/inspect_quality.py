"""Local navigation hints, not semantic highlight ranking or automatic rejection."""
import argparse
import json
import math
from pathlib import Path

import cv2
import numpy as np

from analyze import write_json

VERSION = 1


def summarize(samples, motions, possible_pairs):
    brightness = float(np.median([s[0] for s in samples])) if samples else None
    sharpness = float(np.median([s[1] for s in samples])) if samples else None
    reliability = len(motions) / max(1, possible_pairs)
    jitter, reversals = None, None
    if len(motions) >= 5:
        vectors = np.array(motions, dtype=float)
        translation = vectors[:, :2]
        # Constant-speed pans have low acceleration; sudden reversals suggest instability.
        delta = np.diff(vectors, axis=0)
        jitter = float(np.percentile(np.linalg.norm(delta[:, :2], axis=1), 75))
        rotations = float(np.percentile(np.abs(delta[:, 2]), 75))
        meaningful = (np.linalg.norm(translation[:-1], axis=1) > .004) & (
            np.linalg.norm(translation[1:], axis=1) > .004)
        dots = np.sum(translation[:-1] * translation[1:], axis=1)
        reversals = float(np.mean(dots[meaningful] < 0)) if meaningful.any() else 0.0
    else:
        rotations = 0
    tags = []
    dark = brightness is not None and brightness < 40
    blur = sharpness is not None and sharpness < 35
    shake = (jitter is not None and reliability >= .5 and (
        (jitter > .014 and reversals >= .3) or rotations > .018))
    stable = jitter is not None and reliability >= .5 and jitter < .006 and rotations < .006
    if shake:
        tags.append("疑似抖动")
    elif stable:
        tags.append("画面较稳")
    if blur:
        tags.append("疑似模糊")
    if dark:
        tags.append("光线偏暗")
    detail_score = min(1, math.log1p(sharpness or 0) / math.log1p(300))
    stability_score = .5 if jitter is None or reliability < .5 else max(0, 1 - jitter / .04)
    score = .55 * detail_score + .3 * stability_score + .15 * (0 if dark else 1)
    if shake:
        score *= .6
    return {"tags": tags, "review_score": round(score, 3), "needs_review": bool(shake or blur or dark),
            "brightness": round(brightness, 1) if brightness is not None else None,
            "sharpness": round(sharpness, 1) if sharpness is not None else None,
            "jitter": round(jitter, 4) if jitter is not None else None,
            "tracking_reliability": round(reliability, 2), "sample_count": len(samples)}


def scan_video(path, segments, sample_fps):
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError("Cannot open proxy video")
    fps = capture.get(cv2.CAP_PROP_FPS) or 30
    stride = max(1, round(fps / sample_fps))
    buckets = {s["id"]: {"samples": [], "motions": [], "pairs": 0} for s in segments}
    frame_number, previous, previous_id, segment_index = 0, None, None, 0
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            at = frame_number / fps
            sample = frame_number % stride == 0
            frame_number += 1
            if not sample:
                continue
            while segment_index + 1 < len(segments) and at >= segments[segment_index]["end"]:
                segment_index += 1
            segment = segments[segment_index]
            if at >= segment["end"]:
                break
            bucket = buckets[segment["id"]]
            h, w = frame.shape[:2]
            small = cv2.resize(frame, (320, max(2, round(h * 320 / w))))
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            bucket["samples"].append((float(gray.mean()), float(cv2.Laplacian(gray, cv2.CV_64F).var())))
            if previous is not None and previous_id == segment["id"]:
                bucket["pairs"] += 1
                points = cv2.goodFeaturesToTrack(previous, maxCorners=150, qualityLevel=.01, minDistance=7)
                if points is not None and len(points) >= 20:
                    tracked, status, _ = cv2.calcOpticalFlowPyrLK(previous, gray, points, None)
                    if tracked is not None:
                        keep = status.ravel().astype(bool)
                        if keep.sum() >= 20:
                            matrix, inliers = cv2.estimateAffinePartial2D(
                                points[keep], tracked[keep], method=cv2.RANSAC, ransacReprojThreshold=2)
                            if matrix is not None and inliers is not None and inliers.mean() >= .65:
                                bucket["motions"].append((matrix[0, 2] / gray.shape[1],
                                                          matrix[1, 2] / gray.shape[0],
                                                          math.atan2(matrix[1, 0], matrix[0, 0])))
            previous, previous_id = gray, segment["id"]
    finally:
        capture.release()
    for segment in segments:
        bucket = buckets[segment["id"]]
        segment["quality"] = summarize(bucket["samples"], bucket["motions"], bucket["pairs"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--sample-fps", type=float, default=6)
    args = parser.parse_args()
    if not 1 <= args.sample_fps <= 15:
        parser.error("--sample-fps must be between 1 and 15")
    workspace = args.workspace.resolve()
    manifest_path = workspace / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not manifest["complete"]:
        parser.error("Complete the main analysis first")
    failures = []
    for video in manifest["videos"]:
        proxy = workspace / video["proxy"]
        stat = proxy.stat()
        fingerprint = [VERSION, stat.st_size, stat.st_mtime_ns, args.sample_fps]
        if video.get("quality_scan") == fingerprint and all("quality" in s for s in video["segments"]):
            print("cached quality:", video["name"], flush=True)
            continue
        print("quality:", video["name"], flush=True)
        try:
            scan_video(proxy, video["segments"], args.sample_fps)
            video["quality_scan"] = fingerprint
            index_path = proxy.parent / "index.json"
            cached = json.loads(index_path.read_text(encoding="utf-8"))
            metrics = {s["id"]: s["quality"] for s in video["segments"]}
            for segment in cached["segments"]:
                segment["quality"] = metrics[segment["id"]]
            cached["quality_scan"] = fingerprint
            write_json(index_path, cached)
        except Exception as exc:
            failures.append({"video": video["path"], "error": str(exc)})
        manifest["quality_errors"] = failures
        write_json(manifest_path, manifest)
    tags = [t for v in manifest["videos"] for s in v["segments"] for t in s.get("quality", {}).get("tags", [])]
    print("Quality hints:", {t: tags.count(t) for t in sorted(set(tags))}, "failures:", len(failures))
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
