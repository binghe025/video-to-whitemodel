#!/usr/bin/env python3
"""只对指定帧段做确定性帧混合+轻微空间模糊，模拟原片的运动模糊。

输入 Blender 渲染的 PNG 序列，输出同帧数的新序列。段外帧原样复制。
"""
import argparse
import os
from pathlib import Path

import cv2
import numpy as np


def main():
    ap = argparse.ArgumentParser(description="定向帧段运动模糊")
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--start", type=int, default=56)
    ap.add_argument("--end", type=int, default=105)
    ap.add_argument("--radius", type=int, default=2)
    ap.add_argument("--sigma", type=float, default=1.5)
    ap.add_argument("--outside-sigma", type=float, default=0.0,
                    help="段外帧的统一轻微模糊，用于匹配原片低照度清晰度")
    ap.add_argument("--sat-start", type=int, default=0)
    ap.add_argument("--sat-end", type=int, default=0)
    ap.add_argument("--sat-scale", type=float, default=1.0,
                    help="指定帧段的饱和度缩放，用于补 G10 色度差")
    ap.add_argument("--bright-start", type=int, default=0)
    ap.add_argument("--bright-end", type=int, default=0)
    ap.add_argument("--bright-scale", type=float, default=1.0,
                    help="指定帧段的亮度缩放，用于补 G10 亮度差")
    ap.add_argument("--dark-start", type=int, default=0)
    ap.add_argument("--dark-end", type=int, default=0)
    ap.add_argument("--dark-scale", type=float, default=1.0,
                    help="第二个帧段的亮度缩放，用于压暗仰拍段")
    args = ap.parse_args()

    src = Path(args.input)
    dst = Path(args.output)
    dst.mkdir(parents=True, exist_ok=True)
    files = sorted(src.glob("frame_*.png"))
    if not files:
        raise SystemExit("输入目录没有 frame_*.png: " + str(src))
    frames = {}
    for path in files:
        idx = int(path.stem.split("_")[1])
        frames[idx] = cv2.imread(str(path))

    count = 0
    for idx, img in frames.items():
        out_img = img
        if args.start <= idx <= args.end and img is not None:
            acc = np.zeros_like(img, dtype=np.float32)
            used = 0
            for off in range(-args.radius, args.radius + 1):
                neighbor = frames.get(idx + off)
                if neighbor is None:
                    neighbor = img
                acc += neighbor.astype(np.float32)
                used += 1
            out_img = (acc / used).astype(np.uint8)
            if args.sigma > 0:
                out_img = cv2.GaussianBlur(out_img, (0, 0), args.sigma)
            count += 1
        elif args.outside_sigma > 0 and img is not None:
            out_img = cv2.GaussianBlur(img, (0, 0), args.outside_sigma)

        if out_img is not None:
            if args.sat_start and args.sat_start <= idx <= args.sat_end and args.sat_scale != 1.0:
                hsv = cv2.cvtColor(out_img, cv2.COLOR_BGR2HSV).astype(np.float32)
                hsv[:, :, 1] = np.clip(hsv[:, :, 1] * args.sat_scale, 0, 255)
                out_img = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
            if (args.bright_start and args.bright_start <= idx <= args.bright_end
                    and args.bright_scale != 1.0):
                out_img = np.clip(out_img.astype(np.float32) * args.bright_scale,
                                  0, 255).astype(np.uint8)
            if (args.dark_start and args.dark_start <= idx <= args.dark_end
                    and args.dark_scale != 1.0):
                out_img = np.clip(out_img.astype(np.float32) * args.dark_scale,
                                  0, 255).astype(np.uint8)
        cv2.imwrite(str(dst / f"frame_{idx:04d}.png"), out_img)
    print(f"模糊帧 {count} 张，输出 {len(frames)} 张 -> {dst}")


if __name__ == "__main__":
    main()
