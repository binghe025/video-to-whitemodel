"""依据对比复核结果调整风格化场景相机，使景别与主体占屏接近原片。

不改动人物、钢琴、遮挡物的任何关键帧；仅重写相机关键帧。
输入：scene_stylized.blend
输出：scene_stylized_v2.blend
"""

import os

import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "scene_stylized.blend")
DST = os.path.join(HERE, "scene_stylized_v2.blend")

bpy.ops.wm.open_mainfile(filepath=SRC)
scene = bpy.context.scene
camera = bpy.data.objects["WhiteModelCamera"]


def key(obj, frame, loc=None):
    obj.location = loc
    obj.keyframe_insert(data_path="location", frame=frame)


def aim(obj, target, frame):
    direction = Vector(target) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    obj.keyframe_insert(data_path="rotation_euler", frame=frame)


# 清除原相机动画
camera.animation_data_clear()

# 0–2.2s 中景推近到近景，主体偏右；2.2–4.2s 快速横移；
# 4.2–7.5s 低机位跟移；7.5–9.2s 低位仰拍推近。
camera_keys = [
    (1, (-0.35, -3.65, 1.26), (-0.85, 0.0, 1.28)),
    (25, (-0.18, -3.25, 1.26), (-0.70, 0.0, 1.28)),
    (55, (0.05, -3.05, 1.26), (-0.55, 0.0, 1.28)),
    (104, (1.85, -2.65, 1.30), (0.0, 0.0, 1.30)),
    (105, (0.18, -2.95, 1.02), (0.0, 0.0, 1.42)),
    (188, (0.30, -2.78, 1.02), (0.0, 0.0, 1.42)),
    (189, (0.0, -1.82, 0.72), (0.0, 0.0, 1.78)),
    (218, (0.0, -1.68, 0.68), (0.0, 0.0, 1.82)),
    (230, (0.0, -1.62, 0.66), (0.0, 0.0, 1.84)),
]
for frame, loc, target in camera_keys:
    key(camera, frame, loc=loc)
    aim(camera, target, frame)

# 相机全部线性插值，避免关键帧间过冲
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

bpy.ops.wm.save_as_mainfile(filepath=DST)
print("saved", DST)
