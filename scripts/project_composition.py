#!/usr/bin/env python3
"""从 Blender 场景直接投影人物包围盒，作为 G11 的渲染侧实测数据。

不依赖姿态检测：合成方块人常常检不出关键点，但 3D 几何与相机是已知的，
投影结果是确定性真值。只用于渲染侧；原片侧仍只用实测姿态点。
"""
import argparse
import glob
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

DRIVER = """import bpy, json, math, os
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

out_path = r"__OUT_PATH__"
scene = bpy.context.scene
cam = scene.camera

def project(obj_or_vec):
    if hasattr(obj_or_vec, "matrix_world"):
        p = obj_or_vec.matrix_world @ Vector((0, 0, 0))
    else:
        p = Vector(obj_or_vec)
    co = world_to_camera_view(scene, cam, p)
    return (co.x, 1.0 - co.y)

def find_obj(prefix, suffix):
    for o in bpy.data.objects:
        if o.name.startswith(prefix) and o.name.endswith(suffix):
            return o
    return None

def bbox_points(obj):
    pts = []
    for corner in obj.bound_box:
        world = obj.matrix_world @ Vector(corner)
        co = world_to_camera_view(scene, cam, world)
        if co.z <= 0:
            continue
        pts.append((min(1.0, max(0.0, co.x)), min(1.0, max(0.0, 1.0 - co.y))))
    return pts or [(0.5, 0.5)]

frames = {}
for f in range(1, 231, 2):
    scene.frame_set(f)
    bpy.context.view_layer.update()
    persons = []
    for tag in ("A", "B"):
        prefix = "ManA_" if tag == "A" else "ManB_"
        meshes = [o for o in bpy.data.objects
                  if o.type == "MESH" and o.name.startswith(prefix)]
        if not meshes:
            continue
        pts = []
        for o in meshes:
            pts.extend(bbox_points(o))
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        head = find_obj(prefix, "_head")
        head_top = min((p[1] for p in bbox_points(head)), default=min_y) if head else min_y
        pitch = find_obj(prefix, "_pitch")
        lean = math.degrees(pitch.rotation_euler.x) if pitch else None
        arm_raise = None
        arm = find_obj(prefix, "_arm_R")
        shoulder = find_obj(prefix, "_shoulder_R")
        if arm and shoulder:
            ay = project(arm)[1]
            sy = project(shoulder)[1]
            arm_raise = max(0.0, sy - ay)
        persons.append({
            "name": tag,
            "bbox_area": round(max(0.0, (max_x - min_x) * (max_y - min_y)), 5),
            "head_top": round(head_top, 5),
            "head_cropped": bool(head_top < 0.02),
            "lean_deg": None if lean is None else round(lean, 2),
            "arm_raise": None if arm_raise is None else round(arm_raise, 5),
            "center_x": round((min_x + max_x) / 2.0, 5),
        })
    persons.sort(key=lambda p: p["center_x"])
    frames[str(f)] = {"persons": persons}

json.dump({"source": "blender_projection", "frames": frames},
          open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("WROTE", out_path, len(frames))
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
    ap = argparse.ArgumentParser(description="投影 Blender 人物构图")
    ap.add_argument("blend")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    blender = find_blender()
    if not blender or not os.path.isfile(args.blend):
        print("ERROR: Blender 或 blend 文件不存在", file=sys.stderr)
        return 2
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    fd, drv = tempfile.mkstemp(suffix=".py")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(DRIVER.replace("__OUT_PATH__", out.replace("\\", "\\\\")))
    rc = subprocess.run([blender, args.blend, "--background", "--python", drv]).returncode
    os.unlink(drv)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
