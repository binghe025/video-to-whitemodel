"""按订正分镜重建场景：三角钢琴 + 环绕俯视机位 + roll 倾斜 + 7.6s 硬切。

依据：
- 密集抽帧 dense_p1/p2/p3.png：0–4.2s 高位俯视环绕黑色三角钢琴；
  4.4–7.2s 低位沿琴面滑行；7.6s 切至低位仰拍。
- camera_estimate.json：roll 0–4.2s 在 -8°~+5° 摆动，4.4–5.0s 约 -5°，
  7.6s 跳至 -19°，8.4s 后约 -10°；硬切候选 4.6/6.0/6.2/7.6s。

输出：scene_v3.blend（白模）、scene_v3_stylized.blend（风格化）
"""

import math
import os

import bpy
from mathutils import Quaternion, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
BLEND_WHITE = os.path.join(HERE, "scene_v3.blend")
BLEND_STYL = os.path.join(HERE, "scene_v3_stylized.blend")

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)

scene = bpy.context.scene
scene.render.fps = 25
scene.frame_start = 1
scene.frame_end = 230
scene.render.resolution_x = 960
scene.render.resolution_y = 408
scene.render.resolution_percentage = 100
scene.render.engine = "BLENDER_EEVEE"
scene.render.film_transparent = False
scene.render.image_settings.file_format = "PNG"
try:
    scene.eevee.taa_render_samples = 16
except AttributeError:
    pass


def pbr(name, color, roughness=0.5, metallic=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        out = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None) or nodes.new("ShaderNodeOutputMaterial")
        mat.node_tree.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    mat.diffuse_color = color
    return mat


WHITE = pbr("V3White", (0.85, 0.85, 0.85, 1.0), 0.8)
MARK = pbr("V3Mark", (0.45, 0.45, 0.45, 1.0), 0.8)
PIANO_BLACK = pbr("V3PianoBlack", (0.045, 0.04, 0.045, 1.0), 0.16, 0.25)
WOOD_FLOOR = pbr("V3FloorWood", (0.17, 0.10, 0.06, 1.0), 0.25)
WALL = pbr("V3Wall", (0.10, 0.08, 0.07, 1.0), 0.85)
WINDOW = pbr("V3Window", (0.28, 0.36, 0.46, 1.0), 0.3)
SKIN = pbr("V3Skin", (0.72, 0.51, 0.40, 1.0), 0.62)
TUX = pbr("V3Tux", (0.035, 0.035, 0.045, 1.0), 0.42)
SHIRT = pbr("V3Shirt", (0.55, 0.66, 0.76, 1.0), 0.72)
VEST = pbr("V3Vest", (0.14, 0.13, 0.16, 1.0), 0.55)
EYE = pbr("V3Eye", (0.06, 0.05, 0.05, 1.0), 0.4)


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


def aim(obj, target, frame, roll_deg=0.0):
    direction = Vector(target) - obj.location
    quat = direction.to_track_quat("-Z", "Y")
    if roll_deg:
        quat = quat @ Quaternion((0, 0, 1), math.radians(roll_deg))
    obj.rotation_euler = quat.to_euler()
    obj.keyframe_insert(data_path="rotation_euler", frame=frame)


# ---- 场景：舞厅室内（立柱、窗框、反光地板）----
cube("Floor", (0, 0, -0.06), (16, 14, 0.12), mat=WOOD_FLOOR)
cube("BackWall", (0, 4.0, 2.2), (16, 0.12, 4.4), mat=WALL)
for idx, x in enumerate((-5.5, -3.3, -1.1, 1.1, 3.3, 5.5)):
    cube(f"Column_{idx}", (x, 3.8, 1.8), (0.34, 0.34, 3.6), mat=WALL)
    cube(f"Window_{idx}", (x + 1.1, 3.9, 2.4), (1.5, 0.08, 1.6), mat=WINDOW)

# ---- 黑色三角钢琴：梯形琴身 + 掀开的琴盖 ----
# 键盘直边在 y=0.2（靠近人物），琴身向镜头方向收尖至 y=-2.1
piano_verts = [
    (-1.75, 0.20, 0.72), (1.75, 0.20, 0.72), (0.0, -2.10, 0.72),
    (-1.75, 0.20, 0.98), (1.75, 0.20, 0.98), (0.0, -2.10, 0.98),
]
piano_faces = [
    (0, 1, 2), (5, 4, 3),
    (0, 3, 4, 1), (1, 4, 5, 2), (2, 5, 3, 0),
]
mesh = bpy.data.meshes.new("GrandPianoMesh")
mesh.from_pydata(piano_verts, [], piano_faces)
mesh.update()
piano = bpy.data.objects.new("GrandPiano", mesh)
bpy.context.collection.objects.link(piano)
piano.data.materials.append(PIANO_BLACK)

# 琴盖改为低角度掀开，避免遮挡低位机位视线
lid_verts = [
    (-1.75, 0.20, 1.00), (1.75, 0.20, 1.00), (0.0, -2.10, 1.00),
    (-1.70, -0.05, 1.16), (1.70, -0.05, 1.16), (0.0, -1.95, 1.10),
]
lid_faces = [(0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5), (3, 4, 5)]
lid_mesh = bpy.data.meshes.new("PianoLidMesh")
lid_mesh.from_pydata(lid_verts, [], lid_faces)
lid_mesh.update()
lid = bpy.data.objects.new("PianoLid", lid_mesh)
bpy.context.collection.objects.link(lid)
lid.data.materials.append(PIANO_BLACK)

# 琴腿
for i, (x, y) in enumerate(((-1.5, 0.0), (1.5, 0.0), (0.0, -1.7))):
    cube(f"PianoLeg_{i}", (x, y, 0.36), (0.16, 0.16, 0.72), mat=PIANO_BLACK)


# ---- 人物：两人站在琴后，俯身把双臂搭在琴面 ----
def make_man(name, x, shirt_mat):
    root = empty(f"{name}_root", (x, 0.55, 0))
    torso = cube(f"{name}_torso", (0, 0, 1.18), (0.52, 0.32, 0.82), root, shirt_mat)
    head = sphere(f"{name}_head", (0, 0, 1.84), (0.22, 0.22, 0.26), root, SKIN)
    cube(f"{name}_face_mark", (0, -0.205, 1.86), (0.13, 0.03, 0.06), root, EYE)
    shoulders = {}
    for side in ("L", "R"):
        sx = -0.34 if side == "L" else 0.34
        pivot = empty(f"{name}_shoulder_{side}", (sx, 0, 1.50), root)
        cube(f"{name}_arm_{side}", (0, 0, -0.30), (0.12, 0.12, 0.60), pivot, shirt_mat)
        shoulders[side] = pivot
    return {"root": root, "torso": torso, "head": head, "shoulders": shoulders}


man_a = make_man("ManA_Tuxedo", -0.62, TUX)
man_b = make_man("ManB_Vest", 0.62, SHIRT)

# 动作时序（帧 1=0s，25=1s，55=2.2s，105=4.2s，190=7.6s，230=9.2s）
for man, base_x in ((man_a, -0.62), (man_b, 0.62)):
    root = man["root"]
    key(root, 1, loc=(base_x, 0.55, 0))
    key(root, 55, loc=(base_x, 0.50, 0))
    key(root, 105, loc=(base_x, 0.28, 0))
    key(root, 189, loc=(base_x, 0.28, 0))
    key(root, 230, loc=(base_x, 0.35, 0))

    torso = man["torso"]
    key(torso, 1, rot=(0, 0, 0))
    key(torso, 55, rot=(0.06, 0, 0))
    key(torso, 105, rot=(0.52, 0, 0))
    key(torso, 189, rot=(0.50, 0, 0))
    key(torso, 230, rot=(-0.22, 0, 0))

    head = man["head"]
    key(head, 1, rot=(0, 0, 0))
    key(head, 105, rot=(0.14, 0, 0))
    key(head, 189, rot=(0.12, 0, 0))
    key(head, 230, rot=(-0.42, 0, 0))

# B 右臂：1s 抬起，4.2s 搭琴面，结尾高举
b_right = man_b["shoulders"]["R"]
key(b_right, 1, rot=(0, 0, 0))
key(b_right, 25, rot=(-1.70, 0, -0.15))
key(b_right, 55, rot=(-1.55, 0, -0.15))
key(b_right, 105, rot=(-1.42, 0, -0.38))
key(b_right, 189, rot=(-1.40, 0, -0.40))
key(b_right, 230, rot=(-2.60, 0, -0.18))
key(man_b["shoulders"]["L"], 105, rot=(-1.15, 0, 0.15))
key(man_b["shoulders"]["L"], 189, rot=(-1.14, 0, 0.15))
key(man_b["shoulders"]["L"], 230, rot=(-2.25, 0, 0.10))

# A 双臂：4.2s 撑琴面，结尾抬起
for side in ("L", "R"):
    pivot = man_a["shoulders"][side]
    key(pivot, 105, rot=(-1.32, 0, 0.18 if side == "L" else -0.18))
    key(pivot, 189, rot=(-1.30, 0, 0.18 if side == "L" else -0.18))
    key(pivot, 230, rot=(-2.40, 0, 0.12 if side == "L" else -0.12))

# ---- 相机：高位环绕俯视 → 低位沿琴滑行 → 7.6s 硬切仰拍 ----
cam_data = bpy.data.cameras.new("V3Camera")
cam_data.lens = 32
camera = bpy.data.objects.new("V3Camera", cam_data)
bpy.context.collection.objects.link(camera)
scene.camera = camera

# (frame, location, target, roll_deg)
camera_keys = [
    (1,   (2.2, -3.0, 3.40), (0.0, 0.2, 1.10), -1.5),
    (20,  (2.9, -1.6, 3.00), (0.0, 0.2, 1.15),  4.8),
    (40,  (2.3,  0.9, 2.55), (0.0, 0.2, 1.20),  0.0),
    (55,  (0.8,  2.4, 2.10), (0.0, 0.2, 1.25), -8.1),
    (80,  (-1.4, 2.0, 1.80), (0.0, 0.2, 1.25), -6.7),
    (104, (-2.1, 0.4, 1.50), (0.0, 0.2, 1.30), -0.7),
    # 4.4s 硬切到低位沿琴滑行（机位在琴尖外侧，越过琴面看人）
    (110, (0.0, -3.10, 1.42), (0.0, 0.45, 1.45), -6.7),
    (130, (0.35, -3.00, 1.40), (0.0, 0.45, 1.45), -6.2),
    (150, (0.60, -2.90, 1.38), (0.0, 0.45, 1.45), -5.0),
    (170, (0.80, -2.80, 1.36), (0.0, 0.45, 1.45), -4.6),
    (189, (1.00, -2.70, 1.34), (0.0, 0.45, 1.45), -2.0),
    # 7.6s 硬切到低位仰拍（机位在人物右后方贴地，琴体位于镜头前方之外）
    (190, (2.85, 1.35, 0.52), (-0.1, 0.50, 1.92), -19.2),
    (210, (2.70, 1.28, 0.50), (-0.1, 0.50, 1.94), -10.2),
    (230, (2.60, 1.22, 0.48), (-0.1, 0.50, 1.95), -10.0),
]
for frame, loc, target, roll in camera_keys:
    key(camera, frame, loc=loc)
    aim(camera, target, frame, roll)

# 线性插值；硬切处相邻帧位置跳变，单帧完成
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

# ---- 灯光（风格化用；白模阶段 Workbench 忽略）----
def area_light(name, loc, energy, color, size, target):
    data = bpy.data.lights.new(name, "AREA")
    data.energy = energy
    data.color = color
    data.shape = "DISK"
    data.size = size
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.location = loc
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()
    return obj


area_light("KeyWarm", (0.0, -2.0, 3.6), 1100, (1.0, 0.76, 0.52), 4.0, (0, 0, 1.2))
area_light("WindowCool", (3.6, 2.2, 2.8), 520, (0.52, 0.68, 1.0), 3.0, (0, 0, 1.3))
area_light("LowFill", (-1.4, -2.6, 0.7), 240, (1.0, 0.82, 0.66), 2.5, (0, 0, 1.5))
world = scene.world or bpy.data.worlds.new("V3World")
scene.world = world
world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs["Color"].default_value = (0.14, 0.10, 0.08, 1.0)
bg.inputs["Strength"].default_value = 0.35

# 保存风格化版
bpy.ops.wm.save_as_mainfile(filepath=BLEND_STYL)
print("saved", BLEND_STYL)

# 白模版：切 Workbench 平光灰
scene.render.engine = "BLENDER_WORKBENCH"
scene.display.shading.light = "STUDIO"
scene.display.shading.color_type = "SINGLE"
scene.display.shading.single_color = (0.84, 0.84, 0.84)
scene.display.shading.show_shadows = True
scene.display.shading.show_cavity = True
bpy.ops.wm.save_as_mainfile(filepath=BLEND_WHITE)
print("saved", BLEND_WHITE)
