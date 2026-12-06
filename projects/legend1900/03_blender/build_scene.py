"""依据 shot-plan.md 搭建海上钢琴师片段的灰白模场景。

运行方式（Blender 5.1）：
    blender --background --python build_scene.py

输出：同目录 scene.blend。所有尺度为估计值，支撑画面构图与动作节奏。
"""

import math
import os

import bpy
from mathutils import Vector

OUT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_BLEND = os.path.join(OUT_DIR, "scene.blend")

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)

scene = bpy.context.scene
scene.render.fps = 25
scene.frame_start = 1
scene.frame_end = 230
scene.render.resolution_x = 960
scene.render.resolution_y = 408
scene.render.resolution_percentage = 100
scene.render.engine = "BLENDER_WORKBENCH"
scene.display.shading.light = "STUDIO"
scene.display.shading.color_type = "SINGLE"
scene.display.shading.single_color = (0.84, 0.84, 0.84)
scene.display.shading.show_shadows = True
scene.display.shading.show_cavity = True


def material(name, color):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = color
    return mat


WHITE = material("WhiteModel", (0.85, 0.85, 0.85, 1.0))
MARK = material("FacingMarker", (0.45, 0.45, 0.45, 1.0))


def cube(name, loc, scale, parent=None, mat=WHITE):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    obj = bpy.context.object
    obj.name = name
    obj.scale = scale
    if parent is not None:
        obj.parent = parent
    obj.data.materials.append(mat)
    return obj


def sphere(name, loc, scale, parent=None, mat=WHITE):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, location=loc)
    obj = bpy.context.object
    obj.name = name
    obj.scale = scale
    if parent is not None:
        obj.parent = parent
    obj.data.materials.append(mat)
    return obj


def empty(name, loc, parent=None):
    obj = bpy.data.objects.new(name, None)
    bpy.context.collection.objects.link(obj)
    obj.location = loc
    obj.empty_display_size = 0.2
    if parent is not None:
        obj.parent = parent
    return obj


def key(obj, frame, loc=None, rot=None):
    if loc is not None:
        obj.location = loc
        obj.keyframe_insert(data_path="location", frame=frame)
    if rot is not None:
        obj.rotation_euler = rot
        obj.keyframe_insert(data_path="rotation_euler", frame=frame)


def aim(obj, target, frame):
    direction = Vector(target) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    obj.keyframe_insert(data_path="rotation_euler", frame=frame)


# 室内简模：地面、墙、立柱、窗框
cube("Floor", (0, 0, -0.06), (12, 10, 0.12))
cube("BackWall", (0, 3.2, 2.0), (12, 0.12, 4.0))
cube("LeftWall", (-5.5, 0, 2.0), (0.12, 8, 4.0))
cube("RightWall", (5.5, 0, 2.0), (0.12, 8, 4.0))
for idx, x in enumerate((-4.0, -2.2, 2.2, 4.0)):
    cube(f"Column_{idx}", (x, 2.9, 1.6), (0.32, 0.32, 3.2))
    cube(f"WindowFrame_{idx}", (x + 1.0, 3.12, 2.3), (1.1, 0.06, 1.4))

# 大型木质钢琴/桌面：镜头 1/3/4 的前景接触面
cube("PianoTop", (0, -0.85, 0.92), (3.4, 1.5, 0.12))
cube("PianoBody", (0, -0.85, 0.52), (3.2, 1.3, 0.68))
cube("PianoFront", (0, -1.62, 0.55), (3.4, 0.10, 0.72))
for idx, x in enumerate((-1.4, 1.4)):
    cube(f"PianoLeg_{idx}", (x, -0.85, 0.25), (0.18, 0.18, 0.5))

# 镜头 2 经过的遮挡物：快速横移时掠过画面的深色块
occluder = cube("Occluder", (1.4, -2.4, 1.1), (0.9, 0.9, 2.2))
key(occluder, 1, loc=(6.0, -2.4, 1.1))
key(occluder, 55, loc=(6.0, -2.4, 1.1))
key(occluder, 56, loc=(1.4, -2.4, 1.1))
key(occluder, 104, loc=(6.0, -2.4, 1.1))


def make_man(name, x):
    root = empty(f"{name}_root", (x, 0, 0))
    torso = cube(f"{name}_torso", (0, 0, 1.20), (0.52, 0.32, 0.82), root)
    head = sphere(f"{name}_head", (0, 0, 1.86), (0.22, 0.22, 0.26), root)
    cube(f"{name}_face_mark", (0, -0.205, 1.88), (0.13, 0.03, 0.06), root, MARK)
    cube(f"{name}_chest_mark", (0, -0.17, 1.30), (0.22, 0.02, 0.13), root, MARK)
    shoulders = {}
    for side in ("L", "R"):
        sx = -0.34 if side == "L" else 0.34
        pivot = empty(f"{name}_shoulder_{side}", (sx, 0, 1.52), root)
        cube(f"{name}_arm_{side}", (0, 0, -0.30), (0.12, 0.12, 0.60), pivot)
        shoulders[side] = pivot
    return {"root": root, "torso": torso, "head": head, "shoulders": shoulders}


man_a = make_man("ManA_Tuxedo", -0.62)
man_b = make_man("ManB_Vest", 0.62)

# 节奏关键帧：帧 1 对应 0s，帧 25 对应 1s，帧 55 对应 2.2s，
# 帧 105 对应 4.2s，帧 188 对应 7.5s，帧 230 对应 9.2s。
for man, base_x in ((man_a, -0.62), (man_b, 0.62)):
    root = man["root"]
    key(root, 1, loc=(base_x, 0, 0))
    key(root, 55, loc=(base_x, 0.05, 0))
    key(root, 105, loc=(base_x, -0.10, 0))
    key(root, 188, loc=(base_x, -0.12, 0))
    key(root, 230, loc=(base_x, -0.05, 0))

    torso = man["torso"]
    key(torso, 1, rot=(0, 0, 0))
    key(torso, 25, rot=(0.02, 0, 0))
    key(torso, 55, rot=(0.04, 0, 0))
    key(torso, 105, rot=(0.34, 0, 0))
    key(torso, 188, rot=(0.30, 0, 0))
    key(torso, 230, rot=(-0.18, 0, 0))

    head = man["head"]
    key(head, 1, rot=(0, 0, 0))
    key(head, 105, rot=(0.10, 0, 0))
    key(head, 188, rot=(0.12, 0, 0))
    key(head, 230, rot=(-0.35, 0, 0))

    for side in ("L", "R"):
        pivot = man["shoulders"][side]
        key(pivot, 1, rot=(0, 0, 0))
        key(pivot, 25, rot=(0, 0, 0))

# B 右臂：1s 抬起，4.2–7.5s 搭在琴面，9.2s 高举
b_right = man_b["shoulders"]["R"]
key(b_right, 25, rot=(-1.75, 0, -0.15))
key(b_right, 55, rot=(-1.60, 0, -0.15))
key(b_right, 105, rot=(-1.35, 0, -0.45))
key(b_right, 188, rot=(-1.30, 0, -0.50))
key(b_right, 230, rot=(-2.55, 0, -0.20))

# A 双臂：4.2s 起撑在琴面，结尾抬起
for side in ("L", "R"):
    pivot = man_a["shoulders"][side]
    key(pivot, 105, rot=(-1.25, 0, 0.20 if side == "L" else -0.20))
    key(pivot, 188, rot=(-1.22, 0, 0.20 if side == "L" else -0.20))
    key(pivot, 230, rot=(-2.35, 0, 0.15 if side == "L" else -0.15))

# B 左臂跟随身体前倾
key(man_b["shoulders"]["L"], 105, rot=(-1.10, 0, 0.15))
key(man_b["shoulders"]["L"], 188, rot=(-1.08, 0, 0.15))
key(man_b["shoulders"]["L"], 230, rot=(-2.20, 0, 0.10))

# 相机：镜头 1 中景，镜头 2 快速横移，镜头 3 低机位跟移，镜头 4 低位仰拍
cam_data = bpy.data.cameras.new("WhiteModelCamera")
camera = bpy.data.objects.new("WhiteModelCamera", cam_data)
bpy.context.collection.objects.link(camera)
cam_data.lens = 35
scene.camera = camera

camera_keys = [
    (1, (-0.5, -4.8, 1.30), (-0.3, 0.0, 1.25)),
    (55, (0.0, -4.6, 1.30), (-0.2, 0.0, 1.25)),
    (104, (2.0, -3.2, 1.40), (0.0, 0.0, 1.30)),
    (105, (0.2, -3.8, 1.15), (0.0, 0.0, 1.45)),
    (188, (0.3, -3.6, 1.15), (0.0, 0.0, 1.45)),
    (189, (0.0, -2.5, 0.90), (0.0, 0.0, 1.90)),
    (230, (0.0, -2.4, 0.85), (0.0, 0.0, 1.95)),
]
for frame, loc, target in camera_keys:
    key(camera, frame, loc=loc)
    aim(camera, target, frame)

# 线性插值分段：镜头 2 需要快速运动，其余保持平滑
if camera.animation_data and camera.animation_data.action:
    action = camera.animation_data.action
    try:
        fcurves = list(action.fcurves)
    except AttributeError:
        fcurves = []
        for layer in getattr(action, "layers", []):
            for strip in getattr(layer, "strips", []):
                for bag in getattr(strip, "channelbags", []):
                    fcurves.extend(getattr(bag, "fcurves", []))
    for fcurve in fcurves:
        for point in fcurve.keyframe_points:
            point.interpolation = "LINEAR"

bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
print("saved", OUT_BLEND)
