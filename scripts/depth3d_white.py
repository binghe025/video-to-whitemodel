#!/usr/bin/env python3
"""逐帧深度 3D 白膜：深度估计 -> 反投影网格 -> 原相机渲染中性灰白膜。

产物：
  depths_raw/frame_%04d.npy   原始相对深度（可复用）
  depths/frame_%04d.png       16-bit 归一化深度图
  meshes/frame_%04d.ply       按原相机反投影的三角网格（中性灰顶点色）
  white3d_frames/frame_%04d.png  按原相机渲染的白膜图
  camera_intrinsics.json      反投影所用内参与深度范围

说明：这是逐帧 2.5D/3D 网格，不是单一可自由改机位的 Blender 场景。
"""

import argparse
import json
import os
import sys

import cv2
import numpy as np
import torch

from depth_anything_v2.dpt import DepthAnythingV2


def log(msg):
    print(msg, flush=True)


def read_frames(path, start, end, width):
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise RuntimeError(f"无法打开视频: {path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    frames = []
    idx = 0
    while True:
        ok, bgr = cap.read()
        if not ok:
            break
        idx += 1
        if idx < start:
            continue
        if idx > end:
            break
        h, w = bgr.shape[:2]
        if width and w != width:
            nh = int(round(h * width / w))
            bgr = cv2.resize(bgr, (width, nh), interpolation=cv2.INTER_AREA)
        frames.append(bgr)
    cap.release()
    if not frames:
        raise RuntimeError(f"帧范围 {start}-{end} 内没有读到帧")
    return frames, fps


def build_model(weights):
    torch.set_num_threads(max(1, min(16, os.cpu_count() or 4)))
    model = DepthAnythingV2(
        encoder="vits",
        features=64,
        out_channels=[48, 96, 192, 384],
        use_bn=False,
        use_clstoken=False,
    )
    state = torch.load(weights, map_location="cpu")
    if isinstance(state, dict) and "state_dict" in state:
        state = state["state_dict"]
    model.load_state_dict(state)
    model.eval()
    return model


def estimate_depth(model, frames, raw_dir, reuse):
    os.makedirs(raw_dir, exist_ok=True)
    raws = []
    total = len(frames)
    for i, rgb in enumerate(frames, 1):
        npy = os.path.join(raw_dir, f"frame_{i:04d}.npy")
        if reuse and os.path.exists(npy):
            d = np.load(npy)
        else:
            with torch.no_grad():
                d = model.infer_image(rgb, input_size=518)
            np.save(npy, d.astype(np.float16))
        raws.append(d.astype(np.float32))
        if i % 10 == 0 or i == total:
            log(f"  depth {i}/{total}")
    return raws


def write_ply_binary(path, vertices, faces, colors):
    nv = vertices.shape[0]
    nf = faces.shape[0]
    header = (
        "ply\n"
        "format binary_little_endian 1.0\n"
        "comment depth3d white membrane frame\n"
        f"element vertex {nv}\n"
        "property float x\nproperty float y\nproperty float z\n"
        "property uchar red\nproperty uchar green\nproperty uchar blue\n"
        f"element face {nf}\n"
        "property list uchar int vertex_indices\n"
        "end_header\n"
    ).encode("ascii")
    vdtype = np.dtype(
        [("x", "<f4"), ("y", "<f4"), ("z", "<f4"),
         ("r", "u1"), ("g", "u1"), ("b", "u1")]
    )
    vdata = np.empty(nv, dtype=vdtype)
    vdata["x"] = vertices[:, 0].astype(np.float32)
    vdata["y"] = vertices[:, 1].astype(np.float32)
    vdata["z"] = vertices[:, 2].astype(np.float32)
    vdata["r"] = colors[:, 0]
    vdata["g"] = colors[:, 1]
    vdata["b"] = colors[:, 2]
    fdata = np.empty(nf, dtype=np.dtype([("n", "u1"), ("i", "<i4", 3)]))
    fdata["n"] = 3
    fdata["i"] = faces.astype(np.int32)
    with open(path, "wb") as f:
        f.write(header)
        f.write(vdata.tobytes())
        f.write(fdata.tobytes())


def render_one(rgb, raw_depth, lo, hi, zmin, zmax, fx, fy, cx, cy, stride):
    h, w = raw_depth.shape
    disp = np.clip((raw_depth - lo) / max(hi - lo, 1e-6), 0.0, 1.0)
    z = zmin + (1.0 - disp) * (zmax - zmin)
    z = cv2.GaussianBlur(z.astype(np.float32), (0, 0), 1.2)

    u = np.arange(w, dtype=np.float32)
    v = np.arange(h, dtype=np.float32)
    uu, vv = np.meshgrid(u, v)

    dzdu = np.gradient(z, axis=1)
    dzdv = np.gradient(z, axis=0)
    nx = dzdu * z / fx
    ny = dzdv * z / fy
    nz = -np.ones_like(z)
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-8
    nx, ny, nz = nx / norm, ny / norm, nz / norm

    lx, ly, lz = -0.32, -0.48, -0.82
    ln = np.sqrt(lx * lx + ly * ly + lz * lz)
    lx, ly, lz = lx / ln, ly / ln, lz / ln
    lambert = np.clip(nx * lx + ny * ly + nz * lz, 0.0, 1.0)
    boost = 0.78 + 0.38 * lambert

    edge = np.clip(np.abs(dzdu) + np.abs(dzdv), 0.0, None)
    p95 = np.percentile(edge, 95) + 1e-6
    edge = np.clip(edge / p95, 0.0, 1.0)

    gray = cv2.cvtColor(rgb, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    white = np.clip(gray * boost * (1.0 - 0.12 * edge) * 0.94 + 0.04, 0.0, 1.0)
    out = (white * 255.0).astype(np.uint8)

    X = (uu - cx) * z / fx
    Y = (vv - cy) * z / fy
    Z = z

    color = np.repeat(out[:, :, None], 3, axis=2)
    depth16 = np.clip((z - zmin) / max(zmax - zmin, 1e-6) * 65535.0, 0, 65535).astype(np.uint16)

    if stride and stride > 1:
        ys = np.arange(0, h, stride)
        xs = np.arange(0, w, stride)
        gh, gw = len(ys), len(xs)
        vs = np.stack([X[np.ix_(ys, xs)], Y[np.ix_(ys, xs)], Z[np.ix_(ys, xs)]], axis=-1).reshape(-1, 3)
        cs = color[np.ix_(ys, xs)].reshape(-1, 3)
        ids = np.arange(gh * gw, dtype=np.int32).reshape(gh, gw)
        f1 = np.stack([ids[:-1, :-1], ids[1:, :-1], ids[1:, 1:]], axis=-1).reshape(-1, 3)
        f2 = np.stack([ids[:-1, :-1], ids[1:, 1:], ids[:-1, 1:]], axis=-1).reshape(-1, 3)
        faces = np.concatenate([f1, f2], axis=0)
    else:
        vs = np.stack([X, Y, Z], axis=-1).reshape(-1, 3)
        cs = color.reshape(-1, 3)
        faces = None

    return out, depth16, vs, cs, faces


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--weights", default="assets/models/depth_anything_v2_vits.pth")
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--end", type=int, default=230)
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--stride", type=int, default=4)
    ap.add_argument("--reuse-depth", action="store_true")
    ap.add_argument("--zmin", type=float, default=0.8)
    ap.add_argument("--zmax", type=float, default=3.2)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    raw_dir = os.path.join(args.out, "depths_raw")
    depth_dir = os.path.join(args.out, "depths")
    mesh_dir = os.path.join(args.out, "meshes")
    frame_dir = os.path.join(args.out, "white3d_frames")
    for d in (depth_dir, mesh_dir, frame_dir):
        os.makedirs(d, exist_ok=True)

    log("读取原片帧...")
    frames, fps = read_frames(args.input, args.start, args.end, args.width)
    h, w = frames[0].shape[:2]
    log(f"帧数={len(frames)} 尺寸={w}x{h} fps={fps:.3f}")

    if not os.path.exists(args.weights):
        raise RuntimeError(f"找不到深度权重: {args.weights}")
    log("加载 Depth Anything V2 Small...")
    model = build_model(args.weights)

    log("第一遍：逐帧估计深度")
    raws = estimate_depth(model, frames, raw_dir, args.reuse_depth)

    sample = np.concatenate([r[::8, ::8].ravel() for r in raws])
    lo, hi = np.percentile(sample, [2, 98])
    log(f"全局深度百分位 p2={lo:.4f} p98={hi:.4f}")

    fx = fy = float(w) * 0.9
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    meta = {
        "width": w,
        "height": h,
        "fps": fps,
        "frame_start": args.start,
        "frame_end": args.end,
        "fx": fx,
        "fy": fy,
        "cx": cx,
        "cy": cy,
        "depth_p2": float(lo),
        "depth_p98": float(hi),
        "zmin": args.zmin,
        "zmax": args.zmax,
        "mesh_stride": args.stride,
        "coordinate": "camera: +X right, +Y down, +Z forward; surface normal toward -Z",
        "note": "逐帧反投影网格；尺度为相对值，非真实米制",
    }
    with open(os.path.join(args.out, "camera_intrinsics.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    log("第二遍：反投影网格并渲染白膜")
    for i, (rgb, raw) in enumerate(zip(frames, raws), 1):
        out, depth16, vs, cs, faces = render_one(
            rgb, raw, lo, hi, args.zmin, args.zmax, fx, fy, cx, cy, args.stride
        )
        cv2.imwrite(os.path.join(depth_dir, f"frame_{i:04d}.png"), depth16)
        cv2.imwrite(os.path.join(frame_dir, f"frame_{i:04d}.png"), out)
        write_ply_binary(os.path.join(mesh_dir, f"frame_{i:04d}.ply"), vs, faces, cs)
        if i % 10 == 0 or i == len(frames):
            log(f"  render {i}/{len(frames)}")

    log(f"完成：{args.out}")


if __name__ == "__main__":
    main()
