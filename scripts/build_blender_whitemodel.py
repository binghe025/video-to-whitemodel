#!/usr/bin/env python3
"""把逐帧深度 3D 白膜打包成可直接打开的 Blender 工程。

在 Blender 后台运行：
  blender.exe --background --python scripts/build_blender_whitemodel.py -- \
    --meshes projects/legend1900/09_depth3d/meshes \
    --meta projects/legend1900/09_depth3d/camera_intrinsics.json \
    --out projects/legend1900/10_blender_whitemodel/whitemodel_depth3d.blend \
    --samples 1,86,190

工程内容：
  - 230 个白膜网格，按帧可见性关键帧切换，打开时间轴即可播放
  - 与原片对齐的相机、中性灰白膜材质、主光/补光
  - 可直接用 Blender 渲染白膜视频
"""

import argparse
import json
import os
import re
import sys

import bpy
import numpy as np
from mathutils import Vector


def read_ply(path):
    with open(path, "rb") as f:
        header_lines = []
        while True:
            line = f.readline().decode("ascii").strip()
            header_lines.append(line)
            if line == "end_header":
                break
        header = "\n".join(header_lines) + "\n"
        nv = int(re.search(r"element vertex (\d+)", header).group(1))
        nf = int(re.search(r"element face (\d+)", header).group(1))
        vdt = np.dtype([
            ("x", "<f4"), ("y", "<f4"), ("z", "<f4"),
            ("r", "u1"), ("g", "u1"), ("b", "u1"),
        ])
        vdata = np.frombuffer(f.read(nv * vdt.itemsize), dtype=vdt, count=nv)
        fdt = np.dtype([("n", "u1"), ("i", "<i4", 3)])
        fdata = np.frombuffer(f.read(nf * fdt.itemsize), dtype=fdt, count=nf)
    return vdata, fdata["i"].astype(np.int32)


def build_mesh(name, vdata, faces, materials):
    nv = len(vdata)
    nf = len(faces)
    mesh = bpy.data.meshes.new(name)

    mesh.vertices.add(nv)
    coords = np.empty((nv, 3), dtype=np.float32)
    coords[:, 0] = vdata["x"]
    coords[:, 1] = -vdata["y"]
    coords[:, 2] = -vdata["z"]
    mesh.vertices.foreach_set("co", coords.ravel())

    mesh.loops.add(nf * 3)
    mesh.loops.foreach_set("vertex_index", faces.ravel())

    mesh.polygons.add(nf)
    mesh.polygons.foreach_set("loop_start", np.arange(nf, dtype=np.int32) * 3)
    mesh.polygons.foreach_set("loop_total", np.full(nf, 3, dtype=np.int32))
    mesh.update()

    attr = mesh.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
    colors = np.empty((nv, 4), dtype=np.float32)
    colors[:, 0] = vdata["r"].astype(np.float32) / 255.0
    colors[:, 1] = vdata["g"].astype(np.float32) / 255.0
    colors[:, 2] = vdata["b"].astype(np.float32) / 255.0
    colors[:, 3] = 1.0
    attr.data.foreach_set("color", colors.ravel())

    for mat in materials:
        mesh.materials.append(mat)
    return mesh


def set_constant_interpolation(obj):
    ad = obj.animation_data
    if not ad or not ad.action:
        return
    fcurves = []
    try:
        fcurves = list(ad.action.fcurves)
    except Exception:
        pass
    if not fcurves:
        try:
            for layer in ad.action.layers:
                for strip in layer.strips:
                    for cb in strip.channelbags:
                        fcurves.extend(cb.fcurves)
        except Exception:
            return
    for fc in fcurves:
        for kp in fc.keyframe_points:
            kp.interpolation = "CONSTANT"


def key_visibility(obj, frame, hidden):
    obj.hide_render = hidden
    obj.hide_viewport = hidden
    obj.keyframe_insert(data_path="hide_render", frame=frame)
    obj.keyframe_insert(data_path="hide_viewport", frame=frame)


def make_materials():
    baked = bpy.data.materials.new("WhiteClay_Baked_1to1")
    baked.use_nodes = True
    nt = baked.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "Col"
    em.inputs["Strength"].default_value = 1.0
    nt.links.new(attr.outputs["Color"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])

    lit = bpy.data.materials.new("WhiteClay_Lit_ForFreeCamera")
    lit.use_nodes = True
    nt = lit.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "Col"
    bsdf.inputs["Roughness"].default_value = 0.88
    bsdf.inputs["Metallic"].default_value = 0.0
    nt.links.new(attr.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return baked, lit


def make_light(name, location, target, energy, size):
    data = bpy.data.lights.new(name, type="AREA")
    data.energy = energy
    data.shape = "DISK"
    data.size = size
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = location
    direction = Vector(target) - Vector(location)
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    return obj


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--meshes", required=True)
    parser.add_argument("--meta", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--samples", default="")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])

    args.meshes = os.path.abspath(args.meshes)
    args.meta = os.path.abspath(args.meta)
    args.out = os.path.abspath(args.out)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.use_compositing = False
    scene.render.use_sequencer = False
    scene.use_nodes = False

    meta = json.load(open(args.meta, encoding="utf-8"))
    w, h = meta["width"], meta["height"]
    fx = meta["fx"]
    start, end = meta["frame_start"], meta["frame_end"]
    n = end - start + 1

    scene.render.resolution_x = w
    scene.render.resolution_y = h
    scene.render.resolution_percentage = 100
    scene.render.fps = int(round(meta["fps"]))
    scene.frame_start = start
    scene.frame_end = end
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 16
    scene.cycles.device = "CPU"
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "Standard"

    world = bpy.data.worlds.new("World_Gray")
    world.use_nodes = True
    wnt = world.node_tree
    wnt.nodes.clear()
    bg = wnt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (0.05, 0.05, 0.05, 1.0)
    bg.inputs["Strength"].default_value = 0.75
    wout = wnt.nodes.new("ShaderNodeOutputWorld")
    wnt.links.new(bg.outputs["Background"], wout.inputs["Surface"])
    scene.world = world

    cam_data = bpy.data.cameras.new("Camera_Original")
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.sensor_width = 36.0
    cam_data.lens = 36.0 * fx / float(w)
    cam_data.clip_start = 0.05
    cam_data.clip_end = 100.0
    cam = bpy.data.objects.new("Camera_Original", cam_data)
    scene.collection.objects.link(cam)
    cam.location = (0.0, 0.0, 0.0)
    cam.rotation_euler = (0.0, 0.0, 0.0)
    scene.camera = cam

    make_light("Key_Light", (-2.2, 2.0, -3.0), (0.0, 0.0, -2.0), 650.0, 4.0)
    make_light("Fill_Light", (2.0, 0.8, -2.5), (0.0, 0.0, -2.0), 220.0, 5.0)

    frames_col = bpy.data.collections.new("Depth3D_White_Frames")
    scene.collection.children.link(frames_col)

    baked, lit = make_materials()
    print(f"构建 {n} 帧白膜网格...", flush=True)
    for i, frame in enumerate(range(start, end + 1), 1):
        ply = os.path.join(args.meshes, f"frame_{i:04d}.ply")
        vdata, faces = read_ply(ply)
        mesh = build_mesh(f"white_{i:04d}", vdata, faces, [baked, lit])
        obj = bpy.data.objects.new(f"frame_{i:04d}", mesh)
        frames_col.objects.link(obj)

        if i > 1:
            key_visibility(obj, frame - 1, True)
        key_visibility(obj, frame, False)
        if i < n:
            key_visibility(obj, frame + 1, True)
        set_constant_interpolation(obj)

        if i % 25 == 0 or i == n:
            print(f"  mesh {i}/{n}", flush=True)

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    bpy.context.preferences.filepaths.use_file_compression = True
    bpy.ops.wm.save_as_mainfile(filepath=args.out)
    print(f"已保存 Blender 工程: {args.out}", flush=True)

    if args.samples:
        sample_dir = os.path.join(os.path.dirname(args.out), "render_samples")
        os.makedirs(sample_dir, exist_ok=True)
        for frame in [int(x) for x in args.samples.split(",") if x.strip()]:
            scene.frame_set(frame)
            visible = [o.name for o in frames_col.objects if not o.hide_render]
            print(f"frame {frame} visible={visible}", flush=True)
            scene.render.filepath = os.path.join(sample_dir, f"blender_frame_{frame:04d}.png")
            bpy.ops.render.render(write_still=True)
            print(f"  已渲染 {frame}", flush=True)


if __name__ == "__main__":
    main()
