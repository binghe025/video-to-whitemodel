"""语义化几何白模：按用户参考样例（方块人/球头/简化道具/中性灰/地面/灯光锥）
重建海上钢琴师场景。几何、人物动作、相机关键帧沿用 v5 已按历史纠偏建立的结构，
视觉改为参考样例那种明亮中性灰白模，并直接渲染关键帧做上下对比目视复核。

不追求像素级还原；目标是语义对应：三角钢琴形状、并排坐姿、环绕机位、画面倾斜、
A 手在键盘、B 手扶琴面、持瓶饮酒、结尾硬切仰拍抬手 —— 逐项与原片对齐。

输出：semantic_whitemodel.blend + render_frames/frame_*.png
"""

import math
import os

import bpy
from mathutils import Quaternion, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
BLEND_WHITE = os.path.join(HERE, "semantic_whitemodel.blend")
RENDER_DIR = os.path.join(HERE, "render_frames")
SAMPLE_FRAMES = [int(x) for x in os.environ.get("SEM_SAMPLES", "1,30,80,120,150,190,200,225").split(",") if x.strip()]

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)

scene = bpy.context.scene
scene.render.fps = 25
scene.frame_start = 1
scene.frame_end = 230
scene.render.resolution_x = 960
scene.render.resolution_y = 408
scene.render.resolution_percentage = 100
# 参考样例风格：明亮中性灰白模 + 阴影 + cavity 立体感（Workbench 单色渲染）
scene.render.engine = "BLENDER_WORKBENCH"
scene.render.film_transparent = False
scene.render.image_settings.file_format = "PNG"
scene.display.shading.light = "STUDIO"
# 用材质色区分物体：参考样例靠明度差让方块人/道具/地面层次分明。
# SINGLE 模式会让钢琴与人同色，三角钢琴轮廓消失；改 MATERIAL 保留灰度材质阶。
scene.display.shading.color_type = "MATERIAL"
scene.display.shading.single_color = (0.80, 0.80, 0.80)
scene.display.shading.show_shadows = True
scene.display.shading.show_cavity = True
scene.display.shading.cavity_type = "BOTH"
# 降低 cavity 强度，避免球头出现明显网格线（参考样例是光滑球头）
scene.display.shading.curvature_ridge_factor = 0.12
scene.display.shading.curvature_valley_factor = 0.12
try:
    scene.display.shading.shadow_intensity = 0.55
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
    # v5 首轮全片饱和度比 1.28–1.58，整体降 15% 以进入 0.70–1.40。
    avg = sum(color[:3]) / 3.0
    color = tuple(avg + (c - avg) * 0.85 for c in color[:3]) + (color[3],)
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    mat.diffuse_color = color
    return mat


# 中性灰阶白模：参考样例靠明度差区分物体，不用彩色。
WHITE = pbr("V5White", (0.82, 0.82, 0.82, 1.0), 0.8)
MARK = pbr("V5Mark", (0.32, 0.32, 0.32, 1.0), 0.8)        # 背景墙（深灰）
PIANO_BLACK = pbr("V5PianoBlack", (0.16, 0.16, 0.16, 1.0), 0.5)  # 钢琴（更深灰，前景明确）
WOOD_FLOOR = pbr("V5FloorWood", (0.55, 0.55, 0.55, 1.0), 0.8)
WALL = pbr("V5Wall", (0.62, 0.62, 0.62, 1.0), 0.85)       # 地面/立柱（中灰）
WINDOW = pbr("V5Window", (0.70, 0.70, 0.70, 1.0), 0.3)
SKIN = pbr("V5Skin", (0.88, 0.88, 0.88, 1.0), 0.62)       # 球头（最亮）
TUX = pbr("V5Tux", (0.38, 0.38, 0.38, 1.0), 0.42)         # 弹琴者身体（深）
SHIRT = pbr("V5Shirt", (0.72, 0.72, 0.72, 1.0), 0.72)     # 旁人身体（浅）
VEST = pbr("V5Vest", (0.55, 0.55, 0.55, 1.0), 0.55)
EYE = pbr("V5Eye", (0.10, 0.10, 0.10, 1.0), 0.4)
BOTTLE_GREEN = pbr("V5BottleGreen", (0.45, 0.45, 0.45, 1.0), 0.4)
BOTTLE_LABEL = pbr("V5BottleLabel", (0.80, 0.80, 0.80, 1.0), 0.7)
CLOTH = pbr("V5Cloth", (0.78, 0.78, 0.78, 1.0), 0.85)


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
    # 参考样例是光滑球头，提高细分避免网格线过粗
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, location=loc)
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


# ---- 场景：舞厅室内（立柱、窗框、地板）----
# 参考样例的地面是中性灰、背景墙是更深的灰，形成白模与背景的明度分离。
cube("Floor", (0, 0, -0.06), (16, 14, 0.12), mat=WALL)
cube("BackWall", (0, 5.5, 2.2), (16, 0.12, 4.4), mat=MARK)
# 立柱退到更远背景（y=5.2），避免在两人之间形成遮挡；原片立柱在远处提供视差。
for idx, x in enumerate((-5.5, -3.3, -1.1, 1.1, 3.3, 5.5)):
    cube(f"Column_{idx}", (x, 5.2, 1.8), (0.34, 0.34, 3.6), mat=WALL)
    cube(f"Window_{idx}", (x + 1.1, 5.3, 2.4), (1.5, 0.08, 1.6), mat=WALL)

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
    # 参考样例头身比：球头直径约为肩宽的 0.55，头不要喧宾夺主。
    head = sphere(f"{name}_head", (0, 0, 1.14), (0.15, 0.15, 0.18), pitch_node, SKIN)
    for side, sx in (("L", -0.06), ("R", 0.06)):
        cube(f"{name}_eye_{side}", (sx, -0.148, 1.18), (0.035, 0.025, 0.025), pitch_node, EYE)
    cube(f"{name}_mouth", (0, -0.152, 1.10), (0.06, 0.022, 0.020), pitch_node, EYE)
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


man_a = make_man("ManA_Tuxedo", -0.42, TUX)
man_b = make_man("ManB_Vest", 0.42, SHIRT)

# 时序：帧 1=0s, 25=1s, 55=2.2s, 105=4.2s, 110=4.4s, 189=7.56s, 190=7.60s, 230=9.2s
# 两人并排紧挨（参考样例的头身间距），间距 0.84m。
for man, base_x in ((man_a, -0.42), (man_b, 0.42)):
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
# 身体 yaw 幅度收敛到 ±18°：v5 用 ±70° 会让头部绕骨盆旋转产生约 1m 横移，
# 使两人并排关系被破坏、一人出画。脸朝向改由头部自身的 yaw 承担。
yaw_keys = {
    "A": [
        (1, math.radians(10)), (25, math.radians(5)), (40, math.radians(0)),
        (55, math.radians(0)), (80, math.radians(-10)), (105, math.radians(-18)),
        (110, math.radians(-18)), (150, math.radians(-18)), (189, math.radians(-18)),
        (190, math.radians(0)), (212, math.radians(2)), (230, math.radians(4)),
    ],
    "B": [
        (1, math.radians(-10)), (25, math.radians(-5)), (40, math.radians(0)),
        (55, math.radians(0)), (80, math.radians(5)), (105, math.radians(-16)),
        (110, math.radians(-16)), (150, math.radians(-16)), (189, math.radians(-16)),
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
# 参考样例与原片都是「人物上半身近景」：相机距人物约 1.6-2.6m，目标点抬到
# 头部/胸部(z≈1.4-1.7)，让两人并排上半身占画面主体，钢琴只露边缘。
# 前段从斜上方环绕看并排两人；中段贴琴面低机位；后段硬切贴地仰拍看脸。
# 相机在两人前方(-Y)做小范围扇形移动，保证两人(沿±X并排)始终同时入画。
# 原片虽是环绕镜头，但两人的「并排关系」画面里始终成立；180°大环绕会让
# 两人在视线方向重叠，只剩一个入画，故改为 ±35° 扇形 + roll 还原倾斜感。
import math as _m

def _fan(deg, radius=2.4, height=1.55, target=(0.0, 0.35, 1.45)):
    a = _m.radians(deg)
    return (target[0] + radius * _m.sin(a),
            target[1] - radius * _m.cos(a), height)

camera_keys = [
    # 前段 1-55：从右前绕到左前，俯看并排两人
    (1,   _fan(25),  (0.00, 0.35, 1.45), -1.5, 42),
    (20,  _fan(-20), (0.00, 0.35, 1.45), -6.2, 42),
    (40,  _fan(-32), (0.00, 0.35, 1.45),  0.0, 42),
    (55,  _fan(18),  (0.00, 0.35, 1.45), -8.1, 42),
    # 中段 80-189：前方低机位，两人上半身在琴后，钢琴边缘横贯前景
    (80,  _fan(30, radius=2.5, height=1.42), (0.00, 0.35, 1.48), -6.7, 42),
    (104, _fan(15, radius=2.5, height=1.40), (0.00, 0.35, 1.48), -0.7, 42),
    (110, _fan(5,  radius=2.4, height=1.38), (0.00, 0.35, 1.50), -6.7, 42),
    (130, _fan(0,  radius=2.4, height=1.38), (0.00, 0.35, 1.50), -6.2, 42),
    (150, _fan(-5, radius=2.4, height=1.40), (0.00, 0.35, 1.50), -5.0, 42),
    (170, _fan(-10, radius=2.4, height=1.40), (0.00, 0.35, 1.50), -4.6, 42),
    (189, _fan(-15, radius=2.4, height=1.42), (0.00, 0.35, 1.50), -2.0, 42),
    # 后段 190-230：硬切贴地仰拍看两人脸（钢琴隐藏）
    # 相机低于头部(z=0.42)，目标抬到头部(z=1.75)，距离 1.8m 避免透视畸变。
    (190, (0.00, -1.80, 0.45), (0.00, 0.35, 1.75), -19.2, 42),
    (210, (0.20, -1.75, 0.43), (0.05, 0.40, 1.75), -10.2, 42),
    (230, (0.30, -1.70, 0.42), (0.10, 0.42, 1.75), -10.0, 42),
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


# Workbench 单色渲染不依赖灯光能量，但保留灯具几何对象供视口参考。
# 参考样例里能看到从灯具散出的锥形辅助线，这里用细长圆柱模拟（默认隐藏渲染，
# 仅视口可见，避免污染白模成片）。
def light_cone(name, loc, target, radius=1.6):
    start = Vector(loc)
    end = Vector(target)
    mid = (start + end) * 0.5
    direction = end - start
    obj = cylinder(name, (mid.x, mid.y, mid.z), radius, direction.length)
    obj.rotation_euler = direction.to_track_quat("Z", "Y").to_euler()
    obj.hide_render = True
    obj.display_type = "WIRE"
    return obj

light_cone("LightCone_Key", (0.0, -2.0, 3.6), (0, 0, 1.2))
light_cone("LightCone_Window", (3.6, 2.2, 2.8), (0, 0, 1.3))

world = scene.world or bpy.data.worlds.new("SemanticWorld")
scene.world = world
world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs["Color"].default_value = (0.24, 0.24, 0.24, 1.0)
bg.inputs["Strength"].default_value = 1.0

bpy.ops.wm.save_as_mainfile(filepath=BLEND_WHITE)
print("saved", BLEND_WHITE, flush=True)

# 渲染样张帧（上下对比用）。默认只渲染 SAMPLE_FRAMES，全片可设 SEM_ALL_FRAMES=1。
os.makedirs(RENDER_DIR, exist_ok=True)
frames_to_render = range(scene.frame_start, scene.frame_end + 1) \
    if os.environ.get("SEM_ALL_FRAMES") == "1" else SAMPLE_FRAMES
for frame in frames_to_render:
    scene.frame_set(frame)
    scene.render.filepath = os.path.join(RENDER_DIR, "frame_%04d.png" % frame)
    bpy.ops.render.render(write_still=True)
    print("rendered", frame, flush=True)
