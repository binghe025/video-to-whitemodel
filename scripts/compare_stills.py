#!/usr/bin/env python3
"""纵向排列抽帧对比图：每一组先原片、后渲染，严格上下排列，禁止左右并排。

用法：
  python compare_stills.py --reference REF.mp4 --render RENDER.mp4 \
      --frames 1,25,55,80,110,150,190,218 --out OUT.png
"""
import argparse
from pathlib import Path

import cv2
import numpy as np

LABEL_H = 30
GAP_H = 14
FONT = cv2.FONT_HERSHEY_SIMPLEX


def read_frame(path, frame_no, width):
    p = Path(path)
    if p.is_dir():
        frame = cv2.imread(str(p / ("frame_%04d.png" % frame_no)))
        if frame is None:
            raise RuntimeError(f"读取失败: {p / ('frame_%04d.png' % frame_no)}")
    else:
        cap = cv2.VideoCapture(str(path))
        if not cap.isOpened():
            raise RuntimeError("无法打开视频: " + str(path))
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_no - 1)
        ok, frame = cap.read()
        cap.release()
        if not ok:
            raise RuntimeError(f"读取失败: {path} 第 {frame_no} 帧")
    h, w = frame.shape[:2]
    target_h = int(round(h * width / w))
    return cv2.resize(frame, (width, target_h), interpolation=cv2.INTER_AREA)


def labeled(img, text):
    panel = np.full((LABEL_H + img.shape[0], img.shape[1], 3), 24, dtype=np.uint8)
    panel[LABEL_H:] = img
    cv2.putText(panel, text, (10, 21), FONT, 0.62, (235, 235, 235), 1, cv2.LINE_AA)
    return panel


def main():
    ap = argparse.ArgumentParser(description="纵向抽帧对比图")
    ap.add_argument("--reference", required=True)
    ap.add_argument("--render", required=True)
    ap.add_argument("--frames", required=True, help="逗号分隔的 1-based 帧号")
    ap.add_argument("--out", required=True)
    ap.add_argument("--ref-label", default="REFERENCE")
    ap.add_argument("--render-label", default="RENDER")
    ap.add_argument("--width", type=int, default=960)
    args = ap.parse_args()

    frames = [int(x) for x in args.frames.split(",") if x.strip()]
    panels = []
    for frame_no in frames:
        ref = read_frame(args.reference, frame_no, args.width)
        ren = read_frame(args.render, frame_no, args.width)
        panels.append(labeled(ref, f"{args.ref_label}  frame {frame_no}  {(frame_no - 1) / 25:.2f}s"))
        panels.append(labeled(ren, f"{args.render_label}  frame {frame_no}  {(frame_no - 1) / 25:.2f}s"))
        panels.append(np.full((GAP_H, args.width, 3), 10, dtype=np.uint8))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), np.vstack(panels[:-1]))
    print(f"已写出纵向对比图: {out}")


if __name__ == "__main__":
    main()
