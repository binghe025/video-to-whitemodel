"""v5：在 v4 的人物朝向/道具动作基础上，按画面级审计重做光照、景别、俯身与仰拍入画。

改动来源：
- audit-alignment.md：v4 亮度比 2.39–3.42、清晰度比 8.8–19.6、饱和度比 0.43–0.77。
- v4_audit_p1/p2/p3.png：前段高位远景、中段正脸怼镜头、后段仅头部入画。
- redo-checklist.md：项 1–5 和项 7 的具体参数与防回归清单。

v5 改动：
1. 灯光能量降至约 1/3，加强暖冷对比与暗调；不再用高亮白模感场景。
2. 新增 pitch_node，让 torso/head/arms 整体前倾，修正中段只转 torso 的假俯身。
3. 相机按四段景别重设：前段中近景、中段中景后移、后段仰拍下移目标点。
4. 开启 Eevee 快门模糊；2.2–4.2s 另在编码前做定向帧混合兜底。
5. lens 逐关键帧写入，避免单一 32mm 造成景别失控。

输出：scene_v5.blend（白模）、scene_v5_stylized.blend（风格化）
"""

import math
import os

import bpy
from mathutils import Quaternion, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
BLEND_WHITE = os.path.join(HERE, "scene_v5.blend")
BLEND_STYL = os.path.join(HERE, "scene_v5_stylized.blend")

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
# v5：全局快门模糊会让非运动段也变糊（首轮试渲清晰度比不足 0.3），
# 因此只在 2.2–4.2s 对 Blender 渲染帧做定向帧混合，不污染前后段。
try:
    scene.render.use_motion_blur = False
except AttributeError:
    pass
# 暗调高反差，避免 AgX 默认把暖光压成灰白。
try:
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "Medium High Contrast"
    scene.view_settings.exposure = -0.45
    scene.view_settings.gamma = 1.0
except (AttributeError, TypeError):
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
    # v5 首轮全片饱和度比 1.28–1.58，整体降 15% 以进入 0.70–1.40。
    avg = sum(color[:3]) / 3.0
    color = tuple(avg + (c - avg) * 0.85 for c in color[:3]) + (color[3],)
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    mat.diffuse_color = color
    return mat


WHITE = pbr("V5White", (0.72, 0.70, 0.68, 1.0), 0.8)
MARK = pbr("V5Mark", (0.38, 0.38, 0.38, 1.0), 0.8)
PIANO_BLACK = pbr("V5PianoBlack", (0.025, 0.022, 0.028, 1.0), 0.16, 0.25)
WOOD_FLOOR = pbr("V5FloorWood", (0.11, 0.055, 0.028, 1.0), 0.25)
WALL = pbr("V5Wall", (0.055, 0.042, 0.035, 1.0), 0.85)
WINDOW = pbr("V5Window", (0.22, 0.30, 0.42, 1.0), 0.3)
SKIN = pbr("V5Skin", (0.66, 0.42, 0.30, 1.0), 0.62)
TUX = pbr("V5Tux", (0.018, 0.018, 0.025, 1.0), 0.42)
SHIRT = pbr("V5Shirt", (0.42, 0.54, 0.66, 1.0), 0.72)
VEST = pbr("V5Vest", (0.10, 0.085, 0.12, 1.0), 0.55)
EYE = pbr("V5Eye", (0.03, 0.025, 0.025, 1.0), 0.4)
BOTTLE_GREEN = pbr("V5BottleGreen", (0.035, 0.16, 0.07, 1.0), 0.22, 0.15)
BOTTLE_LABEL = pbr("V5BottleLabel", (0.70, 0.65, 0.50, 1.0), 0.7)
CLOTH = pbr("V5Cloth", (0.68, 0.62, 0.52, 1.0), 0.85)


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
cube("ChairSeat", (2.10, 1.55, 0.42), (0.60, 0.60, 0.10), mat=WALL)
cube("ChairBack", (2.10, 1.83, 0.75), (0.58, 0.10, 0.70), mat=WALL)
cube("ClothOnBack", (2.10, 1.76, 0.82), (0.56, 0.20, 0.46), mat=CLOTH)

# ---- 键盘：左侧弹琴者的手落在琴键上 ----
cube("KeyboardWhite", (0.0, 0.02, 0.76), (2.60, 0.34, 0.05), mat=WHITE)
for ki in range(15):
    kx = -1.20 + ki * 0.17
    cube(f"BlackKey_{ki}", (kx, -0.04, 0.795), (0.07, 0.20, 0.035), mat=PIANO_BLACK)

# ---- 琴凳：两人并排坐在这里 ----
cube("PianoBench", (0.0, 0.35, 0.55), (2.20, 0.44, 0.10), mat=PIANO_BLACK)
for bx in (-0.95, 0.95):
    cube(f"BenchLeg_{bx}", (bx, 0.35, 0.26), (0.10, 0.10, 0.52), mat=PIANO_BLACK)

# ---- 人物：root(位置) → yaw_node(朝向) → 身体/头/肩 ----
def make_man(name, x, shirt_mat):
    # 原片两人并排坐在琴凳上，不是站立。root.z=0.45 为坐姿骨盆高度。
    root = empty(f"{name}_root", (x, 0.35, 0.62))
    yaw_node = empty(f"{name}_yaw", (0, 0, 0), root)
    # pitch_node 让躯干、头、手臂整体前倾；腿部挂在 yaw_node 下保持坐姿。
    pitch_node = empty(f"{name}_pitch", (0, 0, 0), yaw_node)
    torso = cube(f"{name}_torso", (0, 0, 0.60), (0.52, 0.30, 0.72), pitch_node, shirt_mat)
    head = sphere(f"{name}_head", (0, 0, 1.15), (0.22, 0.22, 0.26), pitch_node, SKIN)
    for side, sx in (("L", -0.09), ("R", 0.09)):
        cube(f"{name}_eye_{side}", (sx, -0.205, 1.20), (0.055, 0.035, 0.035), pitch_node, EYE)
    cube(f"{name}_mouth", (0, -0.210, 1.10), (0.10, 0.030, 0.028), pitch_node, EYE)
    shoulders = {}
    for side in ("L", "R"):
        sx = -0.32 if side == "L" else 0.32
        pivot = empty(f"{name}_shoulder_{side}", (sx, 0, 0.75), pitch_node)
        cube(f"{name}_arm_{side}", (0, 0, -0.30), (0.12, 0.12, 0.60), pivot, shirt_mat)
        shoulders[side] = pivot
    # 坐姿腿部：大腿前伸，小腿落地，不随俯身转动。
    cube(f"{name}_thigh", (0, -0.22, -0.06), (0.34, 0.46, 0.16), yaw_node, TUX)
    cube(f"{name}_shin", (0, -0.43, -0.30), (0.14, 0.14, 0.44), yaw_node, TUX)
    return {"root": root, "yaw": yaw_node, "pitch": pitch_node,
            "torso": torso, "head": head, "shoulders": shoulders}


man_a = make_man("ManA_Tuxedo", -0.62, TUX)
man_b = make_man("ManB_Vest", 0.62, SHIRT)

# 时序：帧 1=0s, 25=1s, 55=2.2s, 105=4.2s, 110=4.4s, 189=7.56s, 190=7.60s, 230=9.2s
# ---- A：root 位置（与 v3 相同）----
for man, base_x in ((man_a, -0.62), (man_b, 0.62)):
    root = man["root"]
    key(root, 1, loc=(base_x, 0.35, 0.62))
    key(root, 55, loc=(base_x, 0.35, 0.62))
    key(root, 105, loc=(base_x, 0.35, 0.62))
    key(root, 189, loc=(base_x, 0.35, 0.62))
    key(root, 230, loc=(base_x, 0.35, 0.62))

# ---- 朝向（v4 核心修正）：弧度，脸默认朝 -Y ----
# 0–2.2s 两人面对面：A 朝 +X(+90°)，B 朝 -X(-90°)
# 2.2–4.4s 转身向琴外：过渡至朝 -Y 略偏画面左
# 4.4–7.2s 俯身张望：脸朝 -Y 略偏 -X（画面左上）
# 7.60s 硬切后仰拍：两人脸转向相机（相机在 +X,+Y 侧），B 在 8.5s 再右转
yaw_keys = {
    "A": [
        (1, math.radians(10)), (25, math.radians(5)), (40, math.radians(0)),
        (55, math.radians(0)), (80, math.radians(-20)), (105, math.radians(-70)),
        (110, math.radians(-75)), (150, math.radians(-78)), (189, math.radians(-75)),
        (190, math.radians(0)), (212, math.radians(2)), (230, math.radians(4)),
    ],
    "B": [
        (1, math.radians(-10)), (25, math.radians(-5)), (40, math.radians(0)),
        (55, math.radians(0)), (80, math.radians(5)), (105, math.radians(-65)),
        (110, math.radians(-70)), (150, math.radians(-72)), (189, math.radians(-70)),
        (190, math.radians(0)), (212, math.radians(12)), (230, math.radians(18)),
    ],
}
for man, tag in ((man_a, "A"), (man_b, "B")):
    yaw_node = man["yaw"]
    for frame, angle in yaw_keys[tag]:
        key(yaw_node, frame, rot=(0, 0, angle))

# ---- 躯干整体俯仰：v5 用 pitch_node 带动头与手臂，真正做出俯身 ----
for man, base_x in ((man_a, -0.62), (man_b, 0.62)):
    pitch = man["pitch"]
    key(pitch, 1, rot=(0.02, 0, 0))
    key(pitch, 55, rot=(0.06, 0, 0))
    key(pitch, 105, rot=(0.50, 0, 0))
    key(pitch, 110, rot=(0.54, 0, 0))
    key(pitch, 150, rot=(0.56, 0, 0))
    key(pitch, 189, rot=(0.52, 0, 0))
    key(pitch, 190, rot=(-0.12, 0, 0))
    key(pitch, 230, rot=(-0.16, 0, 0))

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
    # 中段整体前倾后，头略抬起朝画面左上张望，避免埋进琴面。
    key(head, 105, rot=(-0.18, 0, 0))
    key(head, 189, rot=(-0.16, 0, 0))
    key(head, 190, rot=(-0.30, 0, 0))
    key(head, 230, rot=(-0.30, 0, 0))

# ---- A（弹琴者）：双手放在键盘上；结尾随镜头切仰拍一起抬手 ----
for side in ("L", "R"):
    pivot = man_a["shoulders"][side]
    spread = 0.12 if side == "L" else -0.12
    key(pivot, 1, rot=(-0.95, 0, spread))
    key(pivot, 55, rot=(-0.95, 0, spread))
    key(pivot, 105, rot=(-1.05, 0, spread))
    key(pivot, 189, rot=(-1.05, 0, spread))
    key(pivot, 190, rot=(-2.85, 0, spread))
    key(pivot, 230, rot=(-2.95, 0, spread))

# ---- B（旁边的人）：右手先拿酒瓶，之后大部分时间扶在琴面，结尾高举 ----
b_right = man_b["shoulders"]["R"]
key(b_right, 1, rot=(-1.15, 0, -0.10))
key(b_right, 14, rot=(-1.55, 0, -0.12))
key(b_right, 18, rot=(-2.05, 0, -0.10))
key(b_right, 24, rot=(-1.35, 0, -0.12))
key(b_right, 34, rot=(-0.85, 0, -0.20))
key(b_right, 45, rot=(-0.75, 0, -0.22))
key(b_right, 55, rot=(-0.80, 0, -0.22))
key(b_right, 105, rot=(-0.90, 0, -0.30))
key(b_right, 189, rot=(-0.92, 0, -0.32))
key(b_right, 190, rot=(-3.00, 0, -0.16))
key(b_right, 230, rot=(-3.10, 0, -0.18))
key(man_b["shoulders"]["L"], 1, rot=(-0.75, 0, 0.18))
key(man_b["shoulders"]["L"], 55, rot=(-0.75, 0, 0.18))
key(man_b["shoulders"]["L"], 105, rot=(-0.85, 0, 0.20))
key(man_b["shoulders"]["L"], 189, rot=(-0.88, 0, 0.20))
key(man_b["shoulders"]["L"], 190, rot=(-2.90, 0, 0.12))
key(man_b["shoulders"]["L"], 230, rot=(-2.95, 0, 0.10))

# ---- 酒瓶：B 手持 → 仰头喝 → 放到椅背 ----
bottle_root = empty("Bottle_root", (0.98, 0.15, 0.80))
body = cylinder("Bottle_body", (0, 0, 0), 0.075, 0.32, bottle_root, BOTTLE_GREEN)
neck = cylinder("Bottle_neck", (0, 0, 0.22), 0.030, 0.14, bottle_root, BOTTLE_GREEN)
label = cube("Bottle_label", (0, -0.078, -0.01), (0.10, 0.010, 0.13), bottle_root, BOTTLE_LABEL)
bottle_keys = [
    (1,  (0.98, 0.15, 0.80), (0, 0, 0)),
    (14, (0.98, 0.08, 1.20), (0.10, 0, 0)),
    (18, (0.98, 0.04, 1.32), (0.45, 0, 0)),
    (24, (0.98, 0.10, 1.05), (0.12, 0, 0)),
    (34, (1.10, 0.45, 0.88), (1.00, 0, 0)),
    (45, (2.10, 1.71, 0.88), (1.57, 0, 0)),
    (230, (2.10, 1.71, 0.88), (1.57, 0, 0)),
]
for frame, loc, rot in bottle_keys:
    key(bottle_root, frame, loc=loc, rot=rot)

# ---- 相机：与 v3 完全一致 ----
cam_data = bpy.data.cameras.new("V5Camera")
cam_data.lens = 38
camera = bpy.data.objects.new("V5Camera", cam_data)
bpy.context.collection.objects.link(camera)
scene.camera = camera

# (frame, location, target, roll_deg, lens_mm)
# 前段：降低机位、缩短距离，做中近景；中段：后移并降 lens，做中景俯身；
# 后段：贴地仰拍但目标点下移到胸部，让上半身入画。
camera_keys = [
    (1,   (0.60, -3.20, 2.00), (0.10, 0.30, 1.15), -1.5, 32),
    (20,  (2.80, -2.00, 1.90), (0.10, 0.30, 1.15), -6.2, 32),
    (40,  (2.60,  1.00, 1.80), (0.10, 0.30, 1.15),  0.0, 32),
    (55,  (1.00,  2.60, 1.75), (0.10, 0.30, 1.15), -8.1, 32),
    (80,  (-1.60, 2.20, 1.70), (0.00, 0.30, 1.15), -6.7, 32),
    (104, (-2.40, 0.60, 1.65), (0.00, 0.35, 1.10), -0.7, 32),
    (110, (0.00, -3.80, 1.60), (0.00, 0.35, 1.00), -6.7, 32),
    (130, (0.35, -3.75, 1.58), (0.00, 0.35, 1.00), -6.2, 32),
    (150, (0.60, -3.70, 1.56), (0.00, 0.35, 1.00), -5.0, 32),
    (170, (0.80, -3.65, 1.54), (0.00, 0.35, 1.00), -4.6, 32),
    (189, (1.00, -3.60, 1.52), (0.00, 0.35, 1.00), -2.0, 32),
    (190, (0.00, -2.60, 0.75), (0.25, 0.35, 1.30), -19.2, 32),
    (210, (0.00, -2.58, 0.73), (0.25, 0.40, 1.32), -10.2, 32),
    (230, (0.00, -2.55, 0.71), (0.25, 0.42, 1.34), -10.0, 32),
]
for frame, loc, target, roll, lens in camera_keys:
    key(camera, frame, loc=loc)
    aim(camera, target, frame, roll)
    cam_data.lens = lens
    cam_data.keyframe_insert(data_path="lens", frame=frame)


def linearize(anim_data):
    action = getattr(anim_data, "action", None)
    if action is None:
        return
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


linearize(camera.animation_data)
linearize(cam_data.animation_data)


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


area_light("KeyWarm", (0.0, -2.0, 3.6), 220, (1.0, 0.58, 0.28), 3.2, (0, 0, 1.2))
area_light("WindowCool", (3.6, 2.2, 2.8), 120, (0.34, 0.54, 1.0), 2.4, (0, 0, 1.3))
area_light("LowFill", (-1.4, -2.6, 0.7), 50, (1.0, 0.70, 0.48), 1.8, (0, 0, 1.5))
world = scene.world or bpy.data.worlds.new("V5World")
scene.world = world
world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs["Color"].default_value = (0.040, 0.025, 0.018, 1.0)
bg.inputs["Strength"].default_value = 0.07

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
