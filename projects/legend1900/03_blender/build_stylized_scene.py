"""在已验收白模 scene.blend 上派生风格化场景。

原则：不改动任何物体位置、旋转关键帧、相机关键帧与帧范围，
只替换渲染引擎、材质与灯光。因此镜头结构与动态与白模 100% 一致。

运行方式（Blender 5.1）：
    blender --background --python build_stylized_scene.py
输出：同目录 scene_stylized.blend
"""

import os

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "scene.blend")
DST = os.path.join(HERE, "scene_stylized.blend")

bpy.ops.wm.open_mainfile(filepath=SRC)
scene = bpy.context.scene

# 渲染引擎：优先 Eevee，兼容旧标识
for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
    try:
        scene.render.engine = engine
        break
    except TypeError:
        continue
print("engine:", scene.render.engine)

scene.render.resolution_x = 960
scene.render.resolution_y = 408
scene.render.resolution_percentage = 100
scene.render.fps = 25
scene.frame_start = 1
scene.frame_end = 230
scene.render.image_settings.file_format = "PNG"
scene.render.film_transparent = False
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
        output = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None)
        if output is None:
            output = nodes.new("ShaderNodeOutputMaterial")
        mat.node_tree.links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    mat.diffuse_color = color
    return mat


SKIN = pbr("Skin", (0.72, 0.51, 0.40, 1.0), 0.62)
TUX = pbr("TuxedoBlack", (0.035, 0.035, 0.045, 1.0), 0.42)
SHIRT = pbr("ShirtBlueStripe", (0.55, 0.66, 0.76, 1.0), 0.72)
VEST = pbr("VestDark", (0.14, 0.13, 0.16, 1.0), 0.55)
WHITE = pbr("BowTieWhite", (0.92, 0.91, 0.86, 1.0), 0.65)
EYE = pbr("EyeDark", (0.06, 0.05, 0.05, 1.0), 0.4)
WOOD_FLOOR = pbr("FloorPolishedWood", (0.16, 0.09, 0.05, 1.0), 0.22)
WOOD_DARK = pbr("DarkWood", (0.12, 0.07, 0.04, 1.0), 0.45)
WOOD_PIANO = pbr("PianoWood", (0.22, 0.11, 0.06, 1.0), 0.28)
WALL = pbr("CabinWall", (0.10, 0.08, 0.07, 1.0), 0.85)
WINDOW = pbr("WindowGlow", (0.30, 0.38, 0.48, 1.0), 0.3)


def assign(name, mat):
    obj = bpy.data.objects.get(name)
    if obj is None:
        print("WARN missing", name)
        return
    if obj.data.materials:
        obj.data.materials.clear()
    obj.data.materials.append(mat)


assign("Floor", WOOD_FLOOR)
assign("BackWall", WALL)
assign("LeftWall", WALL)
assign("RightWall", WALL)
assign("PianoTop", WOOD_PIANO)
assign("PianoBody", WOOD_PIANO)
assign("PianoFront", WOOD_DARK)
assign("Occluder", WOOD_DARK)
for i in range(4):
    assign(f"Column_{i}", WOOD_DARK)
    assign(f"WindowFrame_{i}", WINDOW)
for i in range(2):
    assign(f"PianoLeg_{i}", WOOD_DARK)

assign("ManA_Tuxedo_torso", TUX)
assign("ManA_Tuxedo_head", SKIN)
assign("ManA_Tuxedo_face_mark", EYE)
assign("ManA_Tuxedo_chest_mark", WHITE)
for side in ("L", "R"):
    assign(f"ManA_Tuxedo_arm_{side}", TUX)

assign("ManB_Vest_torso", SHIRT)
assign("ManB_Vest_head", SKIN)
assign("ManB_Vest_face_mark", EYE)
assign("ManB_Vest_chest_mark", VEST)
for side in ("L", "R"):
    assign(f"ManB_Vest_arm_{side}", SHIRT)

# 世界环境：暗暖色，避免纯黑背景
world = scene.world or bpy.data.worlds.new("CabinWorld")
scene.world = world
world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs["Color"].default_value = (0.14, 0.10, 0.08, 1.0)
bg.inputs["Strength"].default_value = 0.35


def area_light(name, loc, energy, color, size, target):
    data = bpy.data.lights.new(name, "AREA")
    data.energy = energy
    data.color = color
    data.shape = "DISK"
    data.size = size
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.location = loc
    direction = target - obj.location  # 使用 mathutils.Vector 经导入
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    return obj


from mathutils import Vector  # noqa: E402

# 主暖光自人物前上方，模拟室内顶灯
area_light("KeyWarm", (0.0, -2.2, 3.4), 900, (1.0, 0.76, 0.52), 4.0, Vector((0, 0, 1.2)))
# 窗侧冷光自右后方，形成轮廓分离
area_light("WindowCool", (3.4, 1.8, 2.6), 420, (0.52, 0.68, 1.0), 3.0, Vector((0, 0, 1.3)))
# 低位补光，抑制仰拍段面部过暗
area_light("LowFill", (-1.2, -2.8, 0.6), 180, (1.0, 0.82, 0.66), 2.5, Vector((0, 0, 1.5)))

bpy.ops.wm.save_as_mainfile(filepath=DST)
print("saved", DST)
