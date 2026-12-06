#!/usr/bin/env python3
"""用 Blender 无界面（headless）渲染灰白模动画。

用法:
    python3 scripts/render_white_model.py <blend_file>
        [--start 1] [--end 192] [--fps 24]
        [--out <dir>] [--white] [--res 960x540]

说明:
    - 默认把 <blend_file> 场景动画渲染为 PNG 序列（便于断点续跑）。
    - --white: 渲染前把所有网格材质覆盖为哑光白并补一盏主光，得到标准灰白模。
    - 依赖 blender 命令；缺失时明确报错并以非 0 退出。不写死任何本地路径。
"""
import argparse
import glob
import os
import shutil
import subprocess
import sys

DRIVER = """import bpy, sys, os
apply_white = {apply_white}
out_dir = r"{out_dir}"
start = {start}; end = {end}; fps = {fps}; res = {res}
if apply_white:
    white = bpy.data.materials.get("__wb_white__")
    if white is None:
        white = bpy.data.materials.new("__wb_white__")
    white.use_nodes = False
    white.diffuse_color = (0.8, 0.8, 0.8, 1.0)
    for obj in bpy.data.objects:
        if obj.type == "MESH":
            obj.data.materials.clear()
            obj.data.materials.append(white)
    try:
        if not any(o.type == "LIGHT" for o in bpy.data.objects):
            bpy.ops.object.light_add(type='SUN')
    except Exception as e:
        print("WARN: 添加主光失败:", e)
sc = bpy.context.scene
sc.render.fps = fps
sc.render.resolution_x, sc.render.resolution_y = res
sc.render.filepath = os.path.join(out_dir, "frame_")
sc.frame_start = start
sc.frame_end = end
sc.render.image_settings.file_format = 'PNG'
bpy.ops.wm.save_mainfile(filepath=r"{save_blend}")
bpy.ops.render.render(animation=True)
"""


def main():
    ap = argparse.ArgumentParser(description="Headless Blender white-model render")
    ap.add_argument("blend")
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--end", type=int, default=192)
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--out", default=None)
    ap.add_argument("--white", action="store_true")
    ap.add_argument("--res", default="960x540")
    args = ap.parse_args()

    blender = os.environ.get("BLENDER_EXE") or shutil.which("blender")
    if not blender:
        candidates = []
        for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                     r"C:\Program Files", r"E:\Program Files"):
            if root:
                candidates.extend(glob.glob(os.path.join(root, "Blender Foundation", "*", "blender.exe")))
        if candidates:
            blender = sorted(candidates)[-1]
    if not blender:
        print("ERROR: 未找到 blender 命令，请安装 Blender 或设置 BLENDER_EXE。", file=sys.stderr)
        return 2
    if not os.path.isfile(args.blend):
        print(f"ERROR: 找不到 blend 文件: {args.blend}", file=sys.stderr)
        return 1

    out_dir = args.out or (os.path.splitext(args.blend)[0] + "_frames")
    os.makedirs(out_dir, exist_ok=True)
    try:
        res = tuple(int(x) for x in args.res.lower().split("x"))
        if len(res) != 2:
            raise ValueError
    except Exception:
        print("ERROR: --res 需为 WxH（如 960x540）。", file=sys.stderr)
        return 1

    save_blend = os.path.join(out_dir, "scene_render.blend")
    driver = DRIVER.format(
        apply_white=str(args.white),
        out_dir=out_dir,
        start=args.start,
        end=args.end,
        fps=args.fps,
        res=res,
        save_blend=save_blend,
    )
    drv_path = os.path.join(out_dir, "_render_driver.py")
    with open(drv_path, "w", encoding="utf-8") as f:
        f.write(driver)

    cmd = [blender, args.blend, "--background", "--python", drv_path]
    print(f"渲染中 -> {out_dir} (帧 {args.start}-{args.end}, {args.fps}fps, {args.res})")
    rc = subprocess.run(cmd).returncode
    if rc != 0:
        print(f"ERROR: Blender 渲染失败，返回码 {rc}", file=sys.stderr)
        return rc
    print("完成。PNG 序列输出在:", out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
