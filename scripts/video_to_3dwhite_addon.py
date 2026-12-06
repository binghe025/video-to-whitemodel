#!/usr/bin/env python3
"""Blender 原生 addon：视频 → 3D 白膜，全流程在 Blender 内完成。

安装：Blender > 编辑 > 偏好设置 > 插件 > 安装 > 选择本文件 > 启用。
用法：3D 视图侧栏(N) > "3D White" 面板 > 填视频/权重/输出路径 > 点 "Video To 3D White"。

流程（全部在 Blender 进程内）：
  1. 导入视频帧（cv2）
  2. Depth Anything V2 估深度（torch，全局 p2/p98 归一）
  3. 反投影成逐帧 3D 网格（bpy.data.meshes）
  4. 按原片内参对齐相机 + 灯光 + 材质
  5. 逐帧可见性关键帧，时间轴可播放
  6. 渲染白膜帧 + 导出白膜视频 + 上下对比视频 + 保存 .blend

也可后台一键跑（不依赖 UI）：
  blender --background --python scripts/video_to_3dwhite_addon.py -- \
    --video <mp4> --weights <pth> --out <dir> --start 1 --end 230 \
    --width 960 --stride 4 --mode baked
"""

import glob
import json
import os
import re
import sys
import time

import bpy
import numpy as np
from mathutils import Vector

ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(ADDON_DIR)


# ---------------------------------------------------------------------------
# 依赖注入（在 Blender 进程内加载系统 torch/cv2 与项目 vendor）
# ---------------------------------------------------------------------------
def setup_deps():
    pats = [
        r"C:\Users\LL\.workbuddy\binaries\python\versions\3.13.*\Lib\site-packages",
        os.path.join(PROJECT_DIR, "vendor"),
    ]
    added = []
    for pat in pats:
        for p in sorted(glob.glob(pat)):
            if os.path.isdir(p) and p not in sys.path:
                sys.path.insert(0, p)
                added.append(p)
    import cv2
    import torch
    torch.set_num_threads(max(1, min(16, os.cpu_count() or 4)))
    if hasattr(torch, "load"):
        _orig_load = torch.load

        def _load(*a, **k):
            k.setdefault("weights_only", False)
            return _orig_load(*a, **k)

        torch.load = _load
    return cv2, torch, added


# ---------------------------------------------------------------------------
# 视频 / 深度 / 反投影
# ---------------------------------------------------------------------------
def read_frames(cv2, path, start, end, width):
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise RuntimeError("无法打开视频: " + path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    frames, idx = [], 0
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
        raise RuntimeError("帧范围 %d-%d 内没有读到帧" % (start, end))
    return frames, fps


def load_depth_model(torch, weights):
    from depth_anything_v2.dpt import DepthAnythingV2

    model = DepthAnythingV2(
        encoder="vits", features=64, out_channels=[48, 96, 192, 384],
        use_bn=False, use_clstoken=False,
    )
    state = torch.load(weights, map_location="cpu")
    if isinstance(state, dict) and "state_dict" in state:
        state = state["state_dict"]
    model.load_state_dict(state)
    model.eval()
    return model


def estimate_depths(torch, cv2, model, frames, log):
    raws = []
    total = len(frames)
    for i, rgb in enumerate(frames, 1):
        with torch.no_grad():
            d = model.infer_image(rgb, input_size=518)
        raws.append(d.astype(np.float32))
        if i % 10 == 0 or i == total:
            log("  depth %d/%d" % (i, total))
    sample = np.concatenate([r[::8, ::8].ravel() for r in raws])
    lo, hi = np.percentile(sample, [2, 98])
    log("深度归一 p2=%.4f p98=%.4f" % (lo, hi))
    return raws, float(lo), float(hi)


def render_one(cv2, rgb, raw_depth, lo, hi, zmin, zmax, fx, fy, cx, cy, stride):
    """复用 depth3d_white.py 的「原片亮度 × 3D 法线明暗」算法。"""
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
    return out, vs, cs, faces


# ---------------------------------------------------------------------------
# Blender 场景构建
# ---------------------------------------------------------------------------
def make_materials():
    """槽 0 = 烘焙 1:1 顶点色；槽 1 = 真 3D 中性灰黏土。"""
    baked = bpy.data.materials.new("WhiteClay_Baked_1to1")
    baked.use_nodes = True
    nt = baked.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "Col"
    em.inputs["Strength"].default_value = 1.0
    nt.links.new(attr.outputs["Color"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])

    clay = bpy.data.materials.new("WhiteClay_3D")
    clay.use_nodes = True
    nt = clay.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (0.72, 0.72, 0.72, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.82
    bsdf.inputs["Metallic"].default_value = 0.0
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return baked, clay


def make_light(name, location, target, energy, size):
    data = bpy.data.lights.new(name, type="AREA")
    data.energy = energy
    data.shape = "DISK"
    data.size = size
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = location
    obj.rotation_euler = (Vector(target) - Vector(location)).to_track_quat("-Z", "Y").to_euler()
    return obj


def set_constant_interpolation(obj):
    ad = obj.animation_data
    if not ad or not ad.action:
        return
    fcurves = []
    try:
        fcurves = list(ad.action.fcurves)
    except Exception:
        pass
    if not fcurves:
        try:
            for layer in ad.action.layers:
                for strip in layer.strips:
                    for cb in strip.channelbags:
                        fcurves.extend(cb.fcurves)
        except Exception:
            return
    for fc in fcurves:
        for kp in fc.keyframe_points:
            kp.interpolation = "CONSTANT"


def key_visibility(obj, frame, hidden):
    obj.hide_render = hidden
    obj.hide_viewport = hidden
    obj.keyframe_insert(data_path="hide_render", frame=frame)
    obj.keyframe_insert(data_path="hide_viewport", frame=frame)


def build_mesh(name, vs, faces, cs, materials, mat_slot):
    nv = len(vs)
    nf = len(faces)
    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(nv)
    coords = np.empty((nv, 3), dtype=np.float32)
    coords[:, 0] = vs[:, 0]
    coords[:, 1] = -vs[:, 1]
    coords[:, 2] = -vs[:, 2]
    mesh.vertices.foreach_set("co", coords.ravel())
    mesh.loops.add(nf * 3)
    mesh.loops.foreach_set("vertex_index", faces.ravel())
    mesh.polygons.add(nf)
    mesh.polygons.foreach_set("loop_start", np.arange(nf, dtype=np.int32) * 3)
    mesh.polygons.foreach_set("loop_total", np.full(nf, 3, dtype=np.int32))
    mesh.polygons.foreach_set("material_index", np.full(nf, mat_slot, dtype=np.int32))
    for poly in mesh.polygons:
        poly.use_smooth = True
    mesh.update()
    attr = mesh.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
    colors = np.empty((nv, 4), dtype=np.float32)
    colors[:, 0] = cs[:, 0].astype(np.float32) / 255.0
    colors[:, 1] = cs[:, 1].astype(np.float32) / 255.0
    colors[:, 2] = cs[:, 2].astype(np.float32) / 255.0
    colors[:, 3] = 1.0
    attr.data.foreach_set("color", colors.ravel())
    for mat in materials:
        mesh.materials.append(mat)
    return mesh


def build_scene(cfg, frames, raws, lo, hi, log):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.use_compositing = False
    scene.render.use_sequencer = False
    scene.use_nodes = False

    w, h = frames[0].shape[1], frames[0].shape[0]
    fx = fy = float(w) * 0.9
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    zmin, zmax = cfg["zmin"], cfg["zmax"]
    start, end = cfg["start"], cfg["end"]
    stride = cfg["stride"]
    n = end - start + 1

    scene.render.resolution_x = w
    scene.render.resolution_y = h
    scene.render.resolution_percentage = 100
    scene.render.fps = int(round(cfg["fps"]))
    scene.frame_start = start
    scene.frame_end = end
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 16
    scene.cycles.device = "CPU"
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "Standard"

    world = bpy.data.worlds.new("World_Gray")
    world.use_nodes = True
    wnt = world.node_tree
    wnt.nodes.clear()
    bg = wnt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (0.05, 0.05, 0.05, 1.0)
    bg.inputs["Strength"].default_value = 0.40
    wout = wnt.nodes.new("ShaderNodeOutputWorld")
    wnt.links.new(bg.outputs["Background"], wout.inputs["Surface"])
    scene.world = world

    cam_data = bpy.data.cameras.new("Camera_Original")
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.sensor_width = 36.0
    cam_data.lens = 36.0 * fx / float(w)
    cam_data.clip_start = 0.05
    cam_data.clip_end = 100.0
    cam = bpy.data.objects.new("Camera_Original", cam_data)
    scene.collection.objects.link(cam)
    cam.location = (0.0, 0.0, 0.0)
    cam.rotation_euler = (0.0, 0.0, 0.0)
    scene.camera = cam

    make_light("Key_Light", (-2.2, 2.0, -3.0), (0.0, 0.0, -2.0), 120.0, 4.0)
    make_light("Fill_Light", (2.0, 0.8, -2.5), (0.0, 0.0, -2.0), 40.0, 5.0)

    frames_col = bpy.data.collections.new("Depth3D_White_Frames")
    scene.collection.children.link(frames_col)
    baked, clay = make_materials()
    mat_slot = 0 if cfg["mode"] == "baked" else 1

    cv2, _torch, _added = setup_deps()
    log("构建 %d 帧 3D 网格..." % n)
    for i, (rgb, raw) in enumerate(zip(frames, raws), 1):
        out, vs, cs, faces = render_one(
            cv2, rgb, raw, lo, hi, zmin, zmax, fx, fy, cx, cy, stride
        )
        mesh = build_mesh("white_%04d" % i, vs, faces, cs, [baked, clay], mat_slot)
        obj = bpy.data.objects.new("frame_%04d" % i, mesh)
        frames_col.objects.link(obj)
        frame = start + i - 1
        if i > 1:
            key_visibility(obj, frame - 1, True)
        key_visibility(obj, frame, False)
        if i < n:
            key_visibility(obj, frame + 1, True)
        set_constant_interpolation(obj)
        if i % 25 == 0 or i == n:
            log("  mesh %d/%d" % (i, n))

    meta = {
        "width": w, "height": h, "fps": cfg["fps"],
        "frame_start": start, "frame_end": end,
        "fx": fx, "fy": fy, "cx": cx, "cy": cy,
        "depth_p2": lo, "depth_p98": hi,
        "zmin": zmin, "zmax": zmax, "mesh_stride": stride,
        "material_slot": mat_slot,
        "mode": cfg["mode"],
        "coordinate": "camera: +X right, +Y down, +Z forward; surface normal toward -Z",
    }
    return scene, frames_col, meta


def render_frames(scene, cfg, log):
    frame_dir = os.path.join(cfg["out"], "white3d_frames")
    os.makedirs(frame_dir, exist_ok=True)
    log("渲染白膜帧...")
    for frame in range(cfg["start"], cfg["end"] + 1):
        scene.frame_set(frame)
        scene.render.filepath = os.path.join(frame_dir, "frame_%04d.png" % frame)
        bpy.ops.render.render(write_still=True)
        if (frame - cfg["start"] + 1) % 10 == 0 or frame == cfg["end"]:
            log("  render %d/%d" % (frame - cfg["start"] + 1,
                                    cfg["end"] - cfg["start"] + 1))


def export_videos(cv2, cfg, frames, log):
    out = cfg["out"]
    fps = cfg["fps"]
    w, h = frames[0].shape[1], frames[0].shape[0]
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    white_path = os.path.join(out, "white3d.mp4")
    comp_path = os.path.join(out, "comparison_white3d.mp4")
    vw = cv2.VideoWriter(white_path, fourcc, fps, (w, h))
    vc = cv2.VideoWriter(comp_path, fourcc, fps, (w, h * 2))
    frame_dir = os.path.join(out, "white3d_frames")
    log("导出白膜视频与上下对比...")
    for i, frame in enumerate(range(cfg["start"], cfg["end"] + 1), 1):
        p = os.path.join(frame_dir, "frame_%04d.png" % frame)
        white = cv2.imread(p)
        if white is None:
            raise RuntimeError("渲染帧缺失: " + p)
        vw.write(white)
        ref = frames[i - 1]
        if ref.shape[:2] != white.shape[:2]:
            ref = cv2.resize(ref, (w, h), interpolation=cv2.INTER_AREA)
        vc.write(np.vstack([ref, white]))
    vw.release()
    vc.release()
    log("导出完成: %s , %s" % (white_path, comp_path))


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def run_pipeline(cfg, log_fn=None):
    def log(msg):
        if log_fn:
            log_fn(msg)
        print("[3DWhite] " + msg, flush=True)

    t0 = time.time()
    os.makedirs(cfg["out"], exist_ok=True)
    cv2, torch, added = setup_deps()
    log("Blender %s / Python %s / torch %s" % (
        bpy.app.version_string, sys.version.split()[0], torch.__version__))
    log("依赖路径: %s" % ", ".join(added))

    log("读取视频帧...")
    frames, fps = read_frames(cv2, cfg["video"], cfg["start"], cfg["end"], cfg["width"])
    cfg["fps"] = fps
    log("帧数=%d 尺寸=%dx%d fps=%.3f" % (len(frames), frames[0].shape[1], frames[0].shape[0], fps))

    log("加载 Depth Anything V2...")
    model = load_depth_model(torch, cfg["weights"])
    log("估计深度...")
    raws, lo, hi = estimate_depths(torch, cv2, model, frames, log)

    scene, frames_col, meta = build_scene(cfg, frames, raws, lo, hi, log)
    with open(os.path.join(cfg["out"], "camera_intrinsics.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    if cfg.get("do_render", True):
        render_frames(scene, cfg, log)
        export_videos(cv2, cfg, frames, log)

    blend_path = os.path.join(cfg["out"], "video_to_3dwhite.blend")
    bpy.context.preferences.filepaths.use_file_compression = True
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    log("保存工程: %s" % blend_path)
    log("全流程完成，用时 %.1f 秒" % (time.time() - t0))
    return blend_path


# ---------------------------------------------------------------------------
# Blender UI（addon）
# ---------------------------------------------------------------------------
class WM_OT_VideoTo3DWhite(bpy.types.Operator):
    bl_idname = "wm.video_to_3dwhite"
    bl_label = "Video To 3D White"
    bl_description = "在 Blender 内把视频转成 3D 白膜（深度→网格→相机→渲染→导出）"

    video_path: bpy.props.StringProperty(name="视频路径", subtype="FILE_PATH")
    weights_path: bpy.props.StringProperty(name="深度权重", subtype="FILE_PATH")
    output_dir: bpy.props.StringProperty(name="输出目录", subtype="DIR_PATH")
    frame_start: bpy.props.IntProperty(name="起始帧", default=1, min=1)
    frame_end: bpy.props.IntProperty(name="结束帧", default=230, min=1)
    width: bpy.props.IntProperty(name="宽度", default=960, min=64)
    stride: bpy.props.IntProperty(name="网格步长", default=4, min=1)
    zmin: bpy.props.FloatProperty(name="最近深度", default=0.8)
    zmax: bpy.props.FloatProperty(name="最远深度", default=3.2)
    mode: bpy.props.EnumProperty(
        name="材质模式",
        items=[("baked", "烘焙 1:1", "顶点色烘焙原片明暗，与原片对齐"),
               ("clay", "真 3D 黏土", "中性灰，明暗来自灯光与几何")],
        default="baked",
    )
    do_render: bpy.props.BoolProperty(name="渲染并导出视频", default=True)

    def execute(self, context):
        cfg = {
            "video": bpy.path.abspath(self.video_path),
            "weights": bpy.path.abspath(self.weights_path),
            "out": bpy.path.abspath(self.output_dir),
            "start": self.frame_start, "end": self.frame_end,
            "width": self.width, "stride": self.stride,
            "zmin": self.zmin, "zmax": self.zmax,
            "mode": self.mode, "do_render": self.do_render,
        }
        if not os.path.exists(cfg["video"]):
            self.report({"ERROR"}, "视频不存在: " + cfg["video"])
            return {"CANCELLED"}
        if not os.path.exists(cfg["weights"]):
            self.report({"ERROR"}, "权重不存在: " + cfg["weights"])
            return {"CANCELLED"}
        run_pipeline(cfg)
        self.report({"INFO"}, "3D 白膜完成: " + cfg["out"])
        return {"FINISHED"}


class VIEW3D_PT_video_to_3dwhite(bpy.types.Panel):
    bl_label = "3D White"
    bl_idname = "VIEW3D_PT_video_to_3dwhite"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "3D White"

    def draw(self, context):
        layout = self.layout
        op = layout.operator("wm.video_to_3dwhite", text="Video To 3D White")
        scene = context.scene
        layout.label(text="在下方操作符参数面板设置路径与帧范围")
        layout.prop(scene, "v3w_video", text="视频")
        layout.prop(scene, "v3w_weights", text="权重")
        layout.prop(scene, "v3w_out", text="输出")


def register():
    bpy.utils.register_class(WM_OT_VideoTo3DWhite)
    bpy.utils.register_class(VIEW3D_PT_video_to_3dwhite)
    bpy.types.Scene.v3w_video = bpy.props.StringProperty(subtype="FILE_PATH")
    bpy.types.Scene.v3w_weights = bpy.props.StringProperty(subtype="FILE_PATH")
    bpy.types.Scene.v3w_out = bpy.props.StringProperty(subtype="DIR_PATH")


def unregister():
    bpy.utils.unregister_class(WM_OT_VideoTo3DWhite)
    bpy.utils.unregister_class(VIEW3D_PT_video_to_3dwhite)
    del bpy.types.Scene.v3w_video
    del bpy.types.Scene.v3w_weights
    del bpy.types.Scene.v3w_out


# ---------------------------------------------------------------------------
# 后台一键入口（可选）
# ---------------------------------------------------------------------------
def cli_main():
    argv = sys.argv
    if "--" not in argv:
        return
    args = argv[argv.index("--") + 1:]
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--weights", default=os.path.join(PROJECT_DIR, "assets/models/depth_anything_v2_vits.pth"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--end", type=int, default=230)
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--stride", type=int, default=4)
    ap.add_argument("--zmin", type=float, default=0.8)
    ap.add_argument("--zmax", type=float, default=3.2)
    ap.add_argument("--mode", default="baked", choices=["baked", "clay"])
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args(args)
    cfg = {
        "video": os.path.abspath(a.video), "weights": os.path.abspath(a.weights),
        "out": os.path.abspath(a.out), "start": a.start, "end": a.end,
        "width": a.width, "stride": a.stride, "zmin": a.zmin, "zmax": a.zmax,
        "mode": a.mode, "do_render": not a.no_render,
    }
    run_pipeline(cfg)


if __name__ == "__main__":
    # 后台 --python 直跑：Blender 不会走 addon 加载器，无需 register()
    cli_main()
