"""v4：在 v3 的三角钢琴/环绕机位/roll/硬切基础上，修正人物朝向并加入持瓶动作。

逐帧依据：
- bottle_p1/p2.png：0.0–1.2s B 手持深绿色酒瓶，约 0.6–0.8s 仰头喝，
  1.4–1.8s 把瓶子放到搭白布的椅背；A 与 B 前段面对面。
- face_mid_p1/p2.png：4.4–7.2s 两人俯身琴面、脸朝画面左上方张望。
- face_end_p1.png：7.6s 后仰拍，两人脸朝镜头上方，B 在 8.5s 再右转。
- v3 的 root 无 yaw 关键帧，脸恒定朝 -Y，相机环绕时朝向全错；且无瓶子道具。

输出：scene_v4.blend（白模）、scene_v4_stylized.blend（风格化）
相机关键帧与 v3 完全相同，不改镜头结构与硬切。
"""

import math
import os

import bpy
from mathutils import Quaternion, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
BLEND_WHITE = os.path.join(HERE, "scene_v4.blend")
BLEND_STYL = os.path.join(HERE, "scene_v4_stylized.blend")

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


WHITE = pbr("V4White", (0.85, 0.85, 0.85, 1.0), 0.8)
MARK = pbr("V4Mark", (0.45, 0.45, 0.45, 1.0), 0.8)
PIANO_BLACK = pbr("V4PianoBlack", (0.045, 0.04, 0.045, 1.0), 0.16, 0.25)
WOOD_FLOOR = pbr("V4FloorWood", (0.17, 0.10, 0.06, 1.0), 0.25)
WALL = pbr("V4Wall", (0.10, 0.08, 0.07, 1.0), 0.85)
WINDOW = pbr("V4Window", (0.28, 0.36, 0.46, 1.0), 0.3)
SKIN = pbr("V4Skin", (0.72, 0.51, 0.40, 1.0), 0.62)
TUX = pbr("V4Tux", (0.035, 0.035, 0.045, 1.0), 0.42)
SHIRT = pbr("V4Shirt", (0.55, 0.66, 0.76, 1.0), 0.72)
VEST = pbr("V4Vest", (0.14, 0.13, 0.16, 1.0), 0.55)
EYE = pbr("V4Eye", (0.06, 0.05, 0.05, 1.0), 0.4)
BOTTLE_GREEN = pbr("V4BottleGreen", (0.06, 0.20, 0.10, 1.0), 0.22, 0.15)
BOTTLE_LABEL = pbr("V4BottleLabel", (0.82, 0.80, 0.70, 1.0), 0.7)
CLOTH = pbr("V4Cloth", (0.80, 0.78, 0.72, 1.0), 0.85)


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


def cylinder(name, loc, radius, depth, parent=None, mat=WHITE):
    bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=radius, depth=depth, location=loc)
    obj = bpy.context.object
    obj.name = name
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

# ---- 黑色三角钢琴：与 v3 相同 ----
piano_verts = [
    (-1.75, 0.20, 0.72), (1.75, 0.20, 0.72), (0.0, -2.10, 0.72),
    (-1.75, 0.20, 0.98), (1.75, 0.20, 0.98), (0.0, -2.10, 0.98),
]
piano_faces = [(0, 1, 2), (5, 4, 3), (0, 3, 4, 1), (1, 4, 5, 2), (2, 5, 3, 0)]
mesh = bpy.data.meshes.new("GrandPianoMesh")
mesh.from_pydata(piano_verts, [], piano_faces)
mesh.update()
piano = bpy.data.objects.new("GrandPiano", mesh)
bpy.context.collection.objects.link(piano)
piano.data.materials.append(PIANO_BLACK)

lid_verts = [
    (-1.75, 0.20, 1.00), (1.75, 0.20, 1.00), (0.0, -2.10, 1.00),
    (-1.70, -0.05, 1.16), (1.70, -0.05, 1.16), (0.0, -1.95, 1.10),
]
lid_mesh = bpy.data.meshes.new("PianoLidMesh")
lid_mesh.from_pydata(lid_verts, [], [(0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5), (3, 4, 5)])
lid_mesh.update()
lid = bpy.data.objects.new("PianoLid", lid_mesh)
bpy.context.collection.objects.link(lid)
lid.data.materials.append(PIANO_BLACK)

for i, (x, y) in enumerate(((-1.5, 0.0), (1.5, 0.0), (0.0, -1.7))):
    cube(f"PianoLeg_{i}", (x, y, 0.36), (0.16, 0.16, 0.72), mat=PIANO_BLACK)

# 7.60s 硬切后仰拍：琴体滑出画面（原片此时琴面已不在画面）。
# 用 visibility 关键帧在 190 帧隐藏琴体，机位贴地正前方不被遮挡。
for piano_obj in (piano, lid):
    piano_obj.hide_render = False
    piano_obj.keyframe_insert(data_path="hide_render", frame=189)
    piano_obj.hide_render = True
    piano_obj.keyframe_insert(data_path="hide_render", frame=190)
for i in range(3):
    leg = bpy.data.objects[f"PianoLeg_{i}"]
    leg.hide_render = False
    leg.keyframe_insert(data_path="hide_render", frame=189)
    leg.hide_render = True
    leg.keyframe_insert(data_path="hide_render", frame=190)

# ---- 搭白布的椅背：B 把瓶子放到这里 ----
cube("ChairSeat", (2.10, 1.55, 0.52), (0.60, 0.60, 0.10), mat=WALL)
cube("ChairBack", (2.10, 1.83, 0.95), (0.58, 0.10, 0.80), mat=WALL)
cube("ClothOnBack", (2.10, 1.76, 1.08), (0.56, 0.20, 0.52), mat=CLOTH)

# ---- 人物：root(位置) → yaw_node(朝向) → 身体/头/肩 ----
def make_man(name, x, shirt_mat):
    root = empty(f"{name}_root", (x, 0.55, 0))
    yaw_node = empty(f"{name}_yaw", (0, 0, 0), root)
    torso = cube(f"{name}_torso", (0, 0, 1.18), (0.52, 0.32, 0.82), yaw_node, shirt_mat)
    head = sphere(f"{name}_head", (0, 0, 1.84), (0.22, 0.22, 0.26), yaw_node, SKIN)
    # 面部标识：双眼 + 嘴，局部 -Y 为脸的正面；yaw_node 旋转时朝向随之改变
    for side, sx in (("L", -0.09), ("R", 0.09)):
        cube(f"{name}_eye_{side}", (sx, -0.205, 1.89), (0.055, 0.035, 0.035), yaw_node, EYE)
    cube(f"{name}_mouth", (0, -0.210, 1.79), (0.10, 0.030, 0.028), yaw_node, EYE)
    shoulders = {}
    for side in ("L", "R"):
        sx = -0.34 if side == "L" else 0.34
        pivot = empty(f"{name}_shoulder_{side}", (sx, 0, 1.50), yaw_node)
        cube(f"{name}_arm_{side}", (0, 0, -0.30), (0.12, 0.12, 0.60), pivot, shirt_mat)
        shoulders[side] = pivot
    return {"root": root, "yaw": yaw_node, "torso": torso, "head": head, "shoulders": shoulders}


man_a = make_man("ManA_Tuxedo", -0.62, TUX)
man_b = make_man("ManB_Vest", 0.62, SHIRT)

# 时序：帧 1=0s, 25=1s, 55=2.2s, 105=4.2s, 110=4.4s, 189=7.56s, 190=7.60s, 230=9.2s
# ---- A：root 位置（与 v3 相同）----
for man, base_x in ((man_a, -0.62), (man_b, 0.62)):
    root = man["root"]
    key(root, 1, loc=(base_x, 0.55, 0))
    key(root, 55, loc=(base_x, 0.50, 0))
    key(root, 105, loc=(base_x, 0.28, 0))
    key(root, 189, loc=(base_x, 0.28, 0))
    key(root, 230, loc=(base_x, 0.35, 0))

# ---- 朝向（v4 核心修正）：弧度，脸默认朝 -Y ----
# 0–2.2s 两人面对面：A 朝 +X(+90°)，B 朝 -X(-90°)
# 2.2–4.4s 转身向琴外：过渡至朝 -Y 略偏画面左
# 4.4–7.2s 俯身张望：脸朝 -Y 略偏 -X（画面左上）
# 7.60s 硬切后仰拍：两人脸转向相机（相机在 +X,+Y 侧），B 在 8.5s 再右转
yaw_keys = {
    "A": [
        (1, math.radians(88)), (25, math.radians(86)), (55, math.radians(60)),
        (80, math.radians(18)), (105, math.radians(-12)), (110, math.radians(-15)),
        (150, math.radians(-16)), (189, math.radians(-12)),
        (190, math.radians(-2)), (212, math.radians(2)), (230, math.radians(4)),
    ],
    "B": [
        (1, math.radians(-92)), (25, math.radians(-88)), (55, math.radians(-62)),
        (80, math.radians(-20)), (105, math.radians(-12)), (110, math.radians(-14)),
        (150, math.radians(-15)), (189, math.radians(-10)),
        (190, math.radians(3)), (212, math.radians(16)), (230, math.radians(20)),
    ],
}
for man, tag in ((man_a, "A"), (man_b, "B")):
    yaw_node = man["yaw"]
    for frame, angle in yaw_keys[tag]:
        key(yaw_node, frame, rot=(0, 0, angle))

# ---- 躯干俯仰与头部俯仰（局部坐标，与 v3 保持同一语义）----
for man, base_x in ((man_a, -0.62), (man_b, 0.62)):
    torso = man["torso"]
    key(torso, 1, rot=(0, 0, 0))
    key(torso, 55, rot=(0.06, 0, 0))
    key(torso, 105, rot=(0.52, 0, 0))
    key(torso, 189, rot=(0.50, 0, 0))
    key(torso, 230, rot=(-0.22, 0, 0))

    head = man["head"]
    # 0.6–0.8s B 仰头喝酒；A 略微仰头看对方
    if man is man_b:
        key(head, 1, rot=(0, 0, 0))
        key(head, 14, rot=(-0.05, 0, 0))
        key(head, 18, rot=(-0.62, 0, 0))
        key(head, 24, rot=(-0.10, 0, 0))
    else:
        key(head, 1, rot=(0, 0, 0))
        key(head, 18, rot=(-0.10, 0, 0))
    key(head, 105, rot=(0.14, 0, 0))
    key(head, 189, rot=(0.12, 0, 0))
    key(head, 190, rot=(-0.42, 0, 0))
    key(head, 230, rot=(-0.42, 0, 0))

# ---- B 右臂：0–1.4s 持瓶/举到嘴边，1.4–1.8s 放下，4.2s 搭琴面，结尾高举 ----
b_right = man_b["shoulders"]["R"]
key(b_right, 1, rot=(-1.15, 0, -0.10))
key(b_right, 14, rot=(-1.55, 0, -0.12))
key(b_right, 18, rot=(-2.05, 0, -0.10))
key(b_right, 24, rot=(-1.35, 0, -0.12))
key(b_right, 34, rot=(-0.85, 0, -0.20))
key(b_right, 45, rot=(-0.35, 0, -0.28))
key(b_right, 55, rot=(-1.55, 0, -0.15))
key(b_right, 105, rot=(-1.42, 0, -0.38))
key(b_right, 189, rot=(-1.40, 0, -0.40))
key(b_right, 190, rot=(-2.30, 0, -0.16))
key(b_right, 230, rot=(-2.60, 0, -0.18))
key(man_b["shoulders"]["L"], 105, rot=(-1.15, 0, 0.15))
key(man_b["shoulders"]["L"], 189, rot=(-1.14, 0, 0.15))
key(man_b["shoulders"]["L"], 190, rot=(-2.10, 0, 0.12))
key(man_b["shoulders"]["L"], 230, rot=(-2.25, 0, 0.10))

for side in ("L", "R"):
    pivot = man_a["shoulders"][side]
    key(pivot, 105, rot=(-1.32, 0, 0.18 if side == "L" else -0.18))
    key(pivot, 189, rot=(-1.30, 0, 0.18 if side == "L" else -0.18))
    key(pivot, 190, rot=(-2.20, 0, 0.12 if side == "L" else -0.12))
    key(pivot, 230, rot=(-2.40, 0, 0.12 if side == "L" else -0.12))

# ---- 酒瓶：B 手持 → 仰头喝 → 放到椅背 ----
bottle_root = empty("Bottle_root", (0.98, 0.15, 1.14))
body = cylinder("Bottle_body", (0, 0, 0), 0.075, 0.32, bottle_root, BOTTLE_GREEN)
neck = cylinder("Bottle_neck", (0, 0, 0.22), 0.030, 0.14, bottle_root, BOTTLE_GREEN)
label = cube("Bottle_label", (0, -0.078, -0.01), (0.10, 0.010, 0.13), bottle_root, BOTTLE_LABEL)
bottle_keys = [
    (1,  (0.98, 0.15, 1.14), (0, 0, 0)),
    (14, (0.98, 0.08, 1.58), (0.10, 0, 0)),
    (18, (0.98, 0.04, 1.70), (0.45, 0, 0)),
    (24, (0.98, 0.10, 1.42), (0.12, 0, 0)),
    (34, (1.10, 0.45, 1.18), (1.00, 0, 0)),
    (45, (2.10, 1.71, 1.18), (1.57, 0, 0)),
    (230, (2.10, 1.71, 1.18), (1.57, 0, 0)),
]
for frame, loc, rot in bottle_keys:
    key(bottle_root, frame, loc=loc, rot=rot)

# ---- 相机：与 v3 完全一致 ----
cam_data = bpy.data.cameras.new("V4Camera")
cam_data.lens = 32
camera = bpy.data.objects.new("V4Camera", cam_data)
bpy.context.collection.objects.link(camera)
scene.camera = camera

camera_keys = [
    (1,   (0.3, -3.2, 3.40), (0.0, 0.2, 1.10), -1.5),
    (20,  (2.9, -1.6, 3.00), (0.0, 0.2, 1.15),  4.8),
    (40,  (2.3,  0.9, 2.55), (0.0, 0.2, 1.20),  0.0),
    (55,  (0.8,  2.4, 2.10), (0.0, 0.2, 1.25), -8.1),
    (80,  (-1.4, 2.0, 1.80), (0.0, 0.2, 1.25), -6.7),
    (104, (-2.1, 0.4, 1.50), (0.0, 0.2, 1.30), -0.7),
    (110, (0.0, -3.10, 1.42), (0.0, 0.45, 1.45), -6.7),
    (130, (0.35, -3.00, 1.40), (0.0, 0.45, 1.45), -6.2),
    (150, (0.60, -2.90, 1.38), (0.0, 0.45, 1.45), -5.0),
    (170, (0.80, -2.80, 1.36), (0.0, 0.45, 1.45), -4.6),
    (189, (1.00, -2.70, 1.34), (0.0, 0.45, 1.45), -2.0),
    (190, (0.0, -2.05, 0.52), (0.0, 0.55, 1.86), -19.2),
    (210, (0.0, -2.00, 0.50), (0.0, 0.55, 1.88), -10.2),
    (230, (0.0, -1.95, 0.48), (0.0, 0.55, 1.90), -10.0),
]
for frame, loc, target, roll in camera_keys:
    key(camera, frame, loc=loc)
    aim(camera, target, frame, roll)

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
world = scene.world or bpy.data.worlds.new("V4World")
scene.world = world
world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs["Color"].default_value = (0.14, 0.10, 0.08, 1.0)
bg.inputs["Strength"].default_value = 0.35

bpy.ops.wm.save_as_mainfile(filepath=BLEND_STYL)
print("saved", BLEND_STYL)

scene.render.engine = "BLENDER_WORKBENCH"
scene.display.shading.light = "STUDIO"
scene.display.shading.color_type = "SINGLE"
scene.display.shading.single_color = (0.84, 0.84, 0.84)
scene.display.shading.show_shadows = True
scene.display.shading.show_cavity = True
bpy.ops.wm.save_as_mainfile(filepath=BLEND_WHITE)
print("saved", BLEND_WHITE)
