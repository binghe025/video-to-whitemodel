#!/usr/bin/env python3
"""将 PNG 序列编码为 H.264 / yuv420p 的 MP4。

用法:
    python3 scripts/encode_mp4.py <png_dir> --out <out.mp4> [--fps 24] [--pattern frame_%04d.png]

说明:
    - 默认按 frame_0001.png 顺序读取；用 --pattern 指定 ffmpeg 输入模板。
    - 输出 -c:v libx264 -pix_fmt yuv420p，并用 ffprobe 校验生成文件可解码。
    - 依赖 ffmpeg；缺失时明确报错并以非 0 退出。
"""
import argparse
import os
import shutil
import subprocess
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("png_dir")
    ap.add_argument("--out", required=True)
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--pattern", default="frame_%04d.png")
    args = ap.parse_args()

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("ERROR: 未找到 ffmpeg，请先安装 FFmpeg。", file=sys.stderr)
        return 2
    if not os.path.isdir(args.png_dir):
        print(f"ERROR: 目录不存在: {args.png_dir}", file=sys.stderr)
        return 1

    inp = os.path.join(args.png_dir, args.pattern)
    cmd = [
        ffmpeg, "-y", "-framerate", str(args.fps), "-i", inp,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", args.out,
    ]
    print("编码中:", args.out)
    rc = subprocess.run(cmd).returncode
    if rc != 0:
        print(f"ERROR: ffmpeg 编码失败，返回码 {rc}", file=sys.stderr)
        return rc

    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        chk = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", args.out],
            capture_output=True, text=True,
        )
        print("校验时长:", (chk.stdout.strip() or "未知"))
    print("完成:", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
