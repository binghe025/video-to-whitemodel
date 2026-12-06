"""A 路线：原片逐帧转绘。

核心约束：每一帧都从原片对应帧逐像素生成，绝不改动构图、机位、人物位置、
表情、手部动作。只改变渲染质感（白膜 / 风格化），因此与原片天然逐帧 1:1 对齐。

两种输出：
  white     白膜质感：去纹理、保留结构明暗与边缘，中性灰黏土/白模观感
  stylized  风格化质感：保边平滑的绘画感 + 电影调色，保留原片暖色调

用法：
  python transfer_frames.py --input <原片.mp4> --mode white|stylized \
      --out <输出帧目录> [--width 960] [--start 1] [--end 230]
"""
import argparse
import os
import cv2
import numpy as np


def _clahe(gray, clip=2.0, grid=(8, 8)):
    c = cv2.createCLAHE(clipLimit=clip, tileGridSize=grid)
    return c.apply(gray)


def to_white_model(frame):
    """黏土/白模质感：去掉现实纹理与色相，保留原片明暗层次与轮廓，中性灰。

    关键：不抬亮暗部。原片是暗调电影，白模必须保留这个明暗关系，
    否则人脸和钢琴会被冲成一片灰。只做保边去纹理 + 轻微体积光。"""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    # 两遍保边平滑：抹掉皮肤/布料/木纹等高频纹理，保留物体边缘
    s = cv2.bilateralFilter(gray, 9, 45, 45)
    s = cv2.bilateralFilter(s, 9, 45, 45)

    # 结构基底：保留原片亮度层次，只做轻度局部对比（不提亮暗部）
    base = _clahe(s, clip=1.1, grid=(8, 8)).astype(np.float32) / 255.0

    # 伪法线光照：把平滑亮度当高度图，左上打光，轻微叠加体积感
    h = s.astype(np.float32) / 255.0
    gx = cv2.Sobel(h, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(h, cv2.CV_32F, 0, 1, ksize=3)
    nx, ny, nz = -gx, -gy, np.ones_like(h) * 0.9
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-6
    diff = np.clip((nx * -0.40 + ny * -0.46 + nz * 0.80) / norm, 0, 1)

    # 以原片亮度为主(0.82)，体积光为辅(0.18)，保持暗调
    clay = np.clip(0.82 * base + 0.18 * diff, 0, 1)
    clay = clay * 215 + 14  # 中性灰映射，暗部压低，亮部保留
    clay = np.clip(clay, 0, 235).astype(np.uint8)

    # 暗色细轮廓线，低强度勾勒几何边界
    edges = cv2.Canny(s, 70, 150)
    clay = np.where(edges > 0, clay * 0.88, clay).astype(np.uint8)

    out = cv2.cvtColor(clay, cv2.COLOR_GRAY2BGR)
    return out


def to_stylized(frame):
    """电影绘画质感：保边平滑出笔触感，增强结构，保留并强化暖色调。"""
    # 保边平滑：让画面像绘制而非实拍，但保留人物与钢琴边缘
    s = cv2.bilateralFilter(frame, 9, 45, 45)
    s = cv2.bilateralFilter(s, 9, 45, 45)

    # 细节增强：轻锐化找回五官/琴键细节
    blur = cv2.GaussianBlur(s, (0, 0), 1.0)
    sharp = cv2.addWeighted(s, 1.35, blur, -0.35, 0)

    # 电影调色：提对比、略提饱和、暖色偏移
    hsv = cv2.cvtColor(sharp, cv2.COLOR_BGR2HSV).astype(np.float32)
    hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 1.12, 0, 255)
    sharp = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
    lab = cv2.cvtColor(sharp, cv2.COLOR_BGR2LAB).astype(np.float32)
    l, a, b = lab[:, :, 0], lab[:, :, 1], lab[:, :, 2]
    l = _clahe(l.astype(np.uint8), clip=1.8, grid=(8, 8)).astype(np.float32)
    a = a * 1.04 + 1.5   # 偏暖
    b = b * 1.08 + 2.0
    out = cv2.cvtColor(np.stack([l, a, b], axis=2).astype(np.uint8), cv2.COLOR_LAB2BGR)

    # 轻微暗角，强化电影氛围
    h, w = out.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = w / 2.0, h / 2.0
    dist = np.sqrt(((xx - cx) / cx) ** 2 + ((yy - cy) / cy) ** 2)
    vign = np.clip(1.0 - 0.18 * np.clip(dist - 0.55, 0, None), 0.78, 1.0)
    out = (out.astype(np.float32) * vign[:, :, None]).astype(np.uint8)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--mode", required=True, choices=["white", "stylized"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--end", type=int, default=230)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    cap = cv2.VideoCapture(args.input)
    if not cap.isOpened():
        raise RuntimeError("无法打开输入视频: " + args.input)
    fps = cap.get(cv2.CAP_PROP_FPS)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    width = args.width
    height = int(round(src_h * width / src_w))
    print(f"input {src_w}x{src_h} fps={fps} frames={total} -> {width}x{height} mode={args.mode}")

    fn = to_white_model if args.mode == "white" else to_stylized
    count = 0
    for f in range(args.start, args.end + 1):
        cap.set(cv2.CAP_PROP_POS_FRAMES, f - 1)
        ok, frame = cap.read()
        if not ok:
            print(f"警告：第 {f} 帧读取失败，跳过")
            continue
        frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
        out = fn(frame)
        cv2.imwrite(os.path.join(args.out, f"frame_{f:04d}.png"), out)
        count += 1
        if count % 40 == 0:
            print(f"  已处理 {count} 帧 (帧号 {f})")
    cap.release()
    print(f"完成：{count} 帧写入 {args.out}")


if __name__ == "__main__":
    main()
