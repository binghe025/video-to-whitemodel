#!/usr/bin/env python3
"""探测视频文件的时长、帧率与尺寸。

用法:
    python3 scripts/probe_video.py <video_path> [--json]

依赖: ffprobe（FFmpeg 工具集）。缺失或不可读时给出明确错误并以非 0 退出。
输出: 默认人类可读；--json 时输出 JSON {duration,fps,width,height,codec,path}。
"""
import argparse
import json
import shutil
import subprocess
import sys


def main():
    ap = argparse.ArgumentParser(description="Probe video metadata via ffprobe")
    ap.add_argument("video")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        cmd = [
            ffprobe, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate,codec_name",
            "-show_entries", "format=duration", "-of", "json", args.video,
        ]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            print("ERROR: ffprobe 执行超时。", file=sys.stderr)
            return 3
        if out.returncode != 0:
            print("ERROR: ffprobe 执行失败:\n" + out.stderr, file=sys.stderr)
            return 1
        data = json.loads(out.stdout)
        stream = (data.get("streams") or [{}])[0]
        fmt = data.get("format") or {}
        num, den = (stream.get("r_frame_rate") or "0/1").split("/")
        fps = round(float(num) / float(den), 3) if den not in (0, "0") else 0.0
        dur = float(fmt.get("duration") or 0)
        w = int(stream.get("width") or 0)
        h = int(stream.get("height") or 0)
        codec = stream.get("codec_name")
    else:
        try:
            import cv2
        except ImportError:
            print("ERROR: 未找到 ffprobe，且 OpenCV 不可用；无法探测视频。", file=sys.stderr)
            return 2
        capture = cv2.VideoCapture(args.video)
        if not capture.isOpened():
            print(f"ERROR: 无法打开视频: {args.video}", file=sys.stderr)
            return 1
        fps = round(float(capture.get(cv2.CAP_PROP_FPS)), 3)
        frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        w = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        capture.release()
        dur = round(frames / fps, 3) if fps > 0 else 0.0
        codec = "unknown"
        print("WARN: 未找到 ffprobe，已用 OpenCV 探测元数据。", file=sys.stderr)

    info = {
        "path": args.video,
        "duration": dur,
        "fps": fps,
        "width": w,
        "height": h,
        "codec": codec,
    }
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        print(f"文件:   {args.video}")
        print(f"时长:   {dur:.3f}s")
        print(f"帧率:   {fps} fps")
        print(f"尺寸:   {w}x{h}")
        print(f"编码:   {info['codec']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
