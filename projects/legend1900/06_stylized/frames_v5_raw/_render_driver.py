import bpy, sys, os
apply_white = False
out_dir = r"E:/2026-12-06-15-06-24/video-to-whitemodel/projects/legend1900/06_stylized/frames_v5_raw"
start = 1; end = 230; fps = 25; res = (960, 408)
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
bpy.ops.wm.save_mainfile(filepath=r"E:/2026-12-06-15-06-24/video-to-whitemodel/projects/legend1900/06_stylized/frames_v5_raw\scene_render.blend")
bpy.ops.render.render(animation=True)
