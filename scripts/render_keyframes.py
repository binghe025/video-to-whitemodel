#!/usr/bin/env python3
"""用 Blender 渲染指定关键帧，避免把 230 帧全渲当作试错。"""
import argparse
import glob
import os
import shutil
import subprocess
import sys
import tempfile

DRIVER = """import bpy, os
out_dir = r"{out_dir}"
frames = {frames}
sc = bpy.context.scene
sc.render.image_settings.file_format = 'PNG'
for f in frames:
    sc.frame_set(f)
    sc.render.filepath = os.path.join(out_dir, "frame_%04d.png" % f)
    bpy.ops.render.render(write_still=True)
    print("RENDERED", f)
"""


def find_blender():
    env = os.environ.get("BLENDER_EXE")
    if env:
        return env
    found = shutil.which("blender")
    if found:
        return found
    candidates = []
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 r"C:\Program Files", r"E:\Program Files"):
        if root:
            candidates.extend(glob.glob(os.path.join(root, "Blender Foundation", "*", "blender.exe")))
    return sorted(candidates)[-1] if candidates else None


def main():
    ap = argparse.ArgumentParser(description="渲染指定 Blender 帧")
    ap.add_argument("blend")
    ap.add_argument("--frames", required=True, help="逗号分隔帧号")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    blender = find_blender()
    if not blender or not os.path.isfile(args.blend):
        print("ERROR: Blender 或 blend 文件不存在", file=sys.stderr)
        return 2
    frames = [int(x) for x in args.frames.split(",") if x.strip()]
    os.makedirs(args.out, exist_ok=True)
    fd, drv = tempfile.mkstemp(suffix=".py")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(DRIVER.format(out_dir=args.out, frames=repr(frames)))
    rc = subprocess.run([blender, args.blend, "--background", "--python", drv]).returncode
    os.unlink(drv)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
