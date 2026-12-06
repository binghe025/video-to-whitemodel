#!/usr/bin/env python3
"""画面级对齐度量：逐段比较参考视频与渲染成片的亮度/清晰度/饱和度。

这是 G1-G9 缺失的一层：此前闸门只检查文件存在、帧数相等、参数 JSON 齐全，
从不比较"渲染出来的画面"与"原片画面"。本脚本用确定性像素统计把对齐质量
变成可判定数据，避免"结构一致"掩盖画面全不对齐。

用法：
  python measure_alignment.py --reference REF.mp4 --render RENDER.mp4 --out OUT.json
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

# 四段来自 shot-plan-v3.md 的镜头结构，帧号为闭区间且与原片 25fps 对应。
SEGMENTS = [
    ("0.0-2.2s", 1, 55),
    ("2.2-4.2s", 56, 105),
    ("4.2-7.6s", 106, 190),
    ("7.6-9.2s", 191, 230),
]

# 比值容差：render / reference。
# 亮度与饱和度要求接近；清晰度容差较宽，但仍能拦截"运动模糊段被渲成全静态清晰"。
TOLERANCE = {
    "luma": (0.70, 1.40),
    "sharpness": (0.50, 2.00),
    "saturation": (0.70, 1.40),
}


def sample_stats(path, start, end, step=4):
    """返回该段 [亮度均值, Laplacian 方差, HSV 饱和度均值] 的采样平均。"""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError("无法打开视频: " + str(path))
    luma, sharp, sat = [], [], []
    try:
        for f in range(start, end + 1, step):
            cap.set(cv2.CAP_PROP_POS_FRAMES, f - 1)
            ok, frame = cap.read()
            if not ok:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            luma.append(float(gray.mean()))
            sharp.append(float(cv2.Laplacian(gray, cv2.CV_64F).var()))
            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
            sat.append(float(hsv[:, :, 1].mean()))
    finally:
        cap.release()
    if not luma:
        raise RuntimeError("该段无有效帧: " + str(path))
    return {
        "luma": round(float(np.mean(luma)), 3),
        "sharpness": round(float(np.mean(sharp)), 3),
        "saturation": round(float(np.mean(sat)), 3),
    }


def judge(reference, render):
    ratios, checks = {}, {}
    for key, (lo, hi) in TOLERANCE.items():
        r = reference[key]
        ratio = None if r == 0 else round(render[key] / r, 3)
        ratios[key] = ratio
        checks[key] = ratio is not None and lo <= ratio <= hi
    return ratios, checks


def main():
    ap = argparse.ArgumentParser(description="画面级对齐度量")
    ap.add_argument("--reference", required=True)
    ap.add_argument("--render", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    segments = []
    for name, a, b in SEGMENTS:
        ref = sample_stats(args.reference, a, b)
        ren = sample_stats(args.render, a, b)
        ratios, checks = judge(ref, ren)
        segments.append({
            "segment": name,
            "frames": [a, b],
            "reference": ref,
            "render": ren,
            "ratios": ratios,
            "checks": checks,
            "pass": all(checks.values()),
        })
    passed = all(s["pass"] for s in segments)
    report = {
        "reference": str(args.reference),
        "render": str(args.render),
        "tolerance": TOLERANCE,
        "segments": segments,
        "passed": passed,
        "note": "亮度/饱和度比要求 0.70-1.40；清晰度比要求 0.50-2.00。",
    }
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for s in segments:
        r = s["ratios"]
        print("{} {} 亮度比 {} 清晰度比 {} 饱和度比 {}".format(
            "PASS" if s["pass"] else "FAIL", s["segment"],
            r["luma"], r["sharpness"], r["saturation"]))
    print("总体: " + ("PASS" if passed else "FAIL"))
    print("报告: " + str(out))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
