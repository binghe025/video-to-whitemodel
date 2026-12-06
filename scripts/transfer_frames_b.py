"""B 路线：逐帧逐像素结构重标定转绘。

与 A 路线（纯质感转绘）的区别：
  A 只改质感，不改任何画面结构；
  B 在原片每一帧上逐像素估计结构图（局部法线、梯度能量、边缘密度、
  画面 roll），再用这些结构图重新标定明暗/体积感，生成白膜与风格化两路。

核心约束仍然是：每一帧都从原片对应帧逐像素生成，绝不改动构图、机位、
人物位置、表情、手部动作。因此与原片天然逐帧 1:1 对齐，不再走 v1–v5
那种方块几何重建导致系统性错位的路线。

输出：
  white     结构增强白膜：灰模 + 法线体积光 + 暗色结构边缘
  stylized  结构增强风格化：保边绘画感 + 法线浮雕 + 暖色电影调色
  both      同时输出两路，并写每帧结构标定 JSON

用法：
  python transfer_frames_b.py --input <原片.mp4> --out <输出目录> \
      --mode both [--width 960] [--start 1] [--end 230]
"""
import argparse
import json
import os

import cv2
import numpy as np


def _clahe(gray, clip=1.2, grid=(8, 8)):
    c = cv2.createCLAHE(clipLimit=clip, tileGridSize=grid)
    return c.apply(gray)


def estimate_roll(gray):
    """从单帧像素估计画面 roll，方法沿用 camera_estimate.py 的垂直线加权中位数。"""
    small = cv2.resize(gray, (480, 204), interpolation=cv2.INTER_AREA)
    edges = cv2.Canny(small, 60, 160)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=28,
                            minLineLength=32, maxLineGap=6)
    angles, weights = [], []
    if lines is not None:
        for line in np.asarray(lines).reshape(-1, 4):
            x1, y1, x2, y2 = line
            length = float(np.hypot(x2 - x1, y2 - y1))
            ang = np.degrees(np.arctan2(y2 - y1, x2 - x1)) % 180
            if 60 <= ang <= 120:
                angles.append(ang - 90.0)
                weights.append(length)
    if len(angles) >= 3:
        order = np.argsort(angles)
        angles = np.asarray(angles)[order]
        weights = np.asarray(weights)[order]
        cum = np.cumsum(weights)
        roll = float(angles[np.searchsorted(cum, cum[-1] / 2)])
        conf = "medium" if len(angles) >= 5 else "low"
    else:
        roll = None
        conf = "low"
    return roll, len(angles), conf


def structure_maps(frame):
    """逐像素结构估计：平滑亮度、伪法线、结构边缘与结构统计量。"""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    smooth = cv2.bilateralFilter(gray, 9, 45, 45)
    smooth = cv2.bilateralFilter(smooth, 9, 45, 45)

    h = smooth.astype(np.float32) / 255.0
    gx = cv2.Sobel(h, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(h, cv2.CV_32F, 0, 1, ksize=3)

    # 把局部亮度当高度图，放大梯度得到更明确的浮雕结构。
    nx, ny = -gx * 2.2, -gy * 2.2
    nz = np.ones_like(h)
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-6
    key = np.clip((nx * -0.45 + ny * -0.55 + nz * 0.75) / norm, 0, 1)
    fill = np.clip((nx * 0.55 + ny * -0.10 + nz * 0.85) / norm, 0, 1)
    relief = np.clip(0.70 * key + 0.30 * fill, 0, 1)

    edges = cv2.Canny(smooth, 70, 150)
    grad = np.sqrt(gx * gx + gy * gy)
    return {
        "gray": gray,
        "smooth": smooth,
        "relief": relief,
        "edges": edges,
        "grad": grad,
        "edge_density": float(np.mean(edges > 0)),
        "gradient_energy": float(np.mean(grad)),
        "blur_score": float(cv2.Laplacian(smooth, cv2.CV_64F).var()),
    }


def to_white_model(frame, maps):
    """结构增强白膜：保留原片明暗，但用逐像素法线重新标定体积感。"""
    base = _clahe(maps["smooth"], clip=0.9, grid=(8, 8)).astype(np.float32) / 255.0
    relief = maps["relief"]
    clay = np.clip(0.68 * base + 0.32 * relief, 0, 1)
    clay = clay * 220 + 12
    clay = np.clip(clay, 0, 238).astype(np.uint8)
    edges = maps["edges"] > 0
    clay = np.where(edges, clay * 0.86, clay).astype(np.uint8)
    return cv2.cvtColor(clay, cv2.COLOR_GRAY2BGR)


def to_stylized(frame, maps):
    """结构增强风格化：保边平滑 + 法线浮雕 + 暖色电影调色。"""
    smooth_color = cv2.bilateralFilter(frame, 9, 45, 45)
    smooth_color = cv2.bilateralFilter(smooth_color, 9, 45, 45)

    # 用结构法线做轻微浮雕调制，不改任何轮廓位置。
    relief = maps["relief"]
    factor = 0.86 + 0.28 * (relief - 0.5)
    factor = np.clip(factor, 0.70, 1.06).astype(np.float32)
    out = smooth_color.astype(np.float32) * factor[:, :, None]

    lab = cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8), cv2.COLOR_BGR2LAB).astype(np.float32)
    l, a, b = lab[:, :, 0], lab[:, :, 1], lab[:, :, 2]
    l = _clahe(l.astype(np.uint8), clip=1.6, grid=(8, 8)).astype(np.float32)
    a = a * 1.06 + 1.8
    b = b * 1.10 + 2.2
    out = cv2.cvtColor(np.stack([l, a, b], axis=2).astype(np.uint8), cv2.COLOR_LAB2BGR)

    # 暗色结构线：只勾大结构，不描皮肤纹理。
    edges = maps["edges"] > 0
    out = np.where(edges[:, :, None], out.astype(np.float32) * 0.92, out.astype(np.float32))

    h, w = out.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = w / 2.0, h / 2.0
    dist = np.sqrt(((xx - cx) / cx) ** 2 + ((yy - cy) / cy) ** 2)
    vign = np.clip(1.0 - 0.20 * np.clip(dist - 0.52, 0, None), 0.76, 1.0)
    out = np.clip(out * vign[:, :, None], 0, 255).astype(np.uint8)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--mode", required=True, choices=["white", "stylized", "both"])
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--end", type=int, default=230)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    cap = cv2.VideoCapture(args.input)
    if not cap.isOpened():
        raise RuntimeError("无法打开输入视频: " + args.input)
    fps = cap.get(cv2.CAP_PROP_FPS)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    width = args.width
    height = int(round(src_h * width / src_w))

    modes = ["white", "stylized"] if args.mode == "both" else [args.mode]
    dirs = {}
    for m in modes:
        d = os.path.join(args.out, m + "_frames")
        os.makedirs(d, exist_ok=True)
        dirs[m] = d

    print(f"B route input {src_w}x{src_h} fps={fps} frames={total} -> {width}x{height} modes={modes}")

    calibration = {
        "route": "B",
        "name": "逐帧逐像素结构重标定",
        "method": "每帧从原片逐像素估计局部法线/边缘/roll，用结构图重新标定明暗体积；不改构图、机位、人物位置、表情和手部动作",
        "source": args.input,
        "fps": fps,
        "total_frames": total,
        "width": width,
        "height": height,
        "start": args.start,
        "end": args.end,
        "frames": [],
    }

    count = 0
    for f in range(args.start, args.end + 1):
        cap.set(cv2.CAP_PROP_POS_FRAMES, f - 1)
        ok, frame = cap.read()
        if not ok:
            print(f"警告：第 {f} 帧读取失败，跳过")
            continue
        frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
        maps = structure_maps(frame)
        roll, lines, conf = estimate_roll(maps["gray"])

        calibration["frames"].append({
            "frame": f,
            "time": round((f - 1) / fps, 3),
            "roll_deg": None if roll is None else round(roll, 2),
            "roll_lines": lines,
            "roll_confidence": conf,
            "edge_density": round(maps["edge_density"], 5),
            "gradient_energy": round(maps["gradient_energy"], 5),
            "blur_score": round(maps["blur_score"], 2),
        })

        for m in modes:
            out = to_white_model(frame, maps) if m == "white" else to_stylized(frame, maps)
            cv2.imwrite(os.path.join(dirs[m], f"frame_{f:04d}.png"), out)

        count += 1
        if count % 40 == 0:
            print(f"  已处理 {count} 帧 (帧号 {f})")

    cap.release()
    cal_path = os.path.join(args.out, "structure_calibration.json")
    with open(cal_path, "w", encoding="utf-8") as fh:
        json.dump(calibration, fh, ensure_ascii=False, indent=2)
    print(f"完成：{count} 帧写入 {args.out}；结构标定 {cal_path}")


if __name__ == "__main__":
    main()
