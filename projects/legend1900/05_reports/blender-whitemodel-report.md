# Blender 可直接使用的 3D 白膜工程报告

日期：2026-12-06  
项目：`legend1900`  
工程文件：`projects/legend1900/10_blender_whitemodel/whitemodel_depth3d.blend`（约 207 MB，已压缩）

## 目标

把 `09_depth3d/` 的逐帧 PLY 白膜打包成**打开就能用**的 Blender 工程，不再需要手动逐帧导入。

## 工程内容

- **230 个白膜网格**：`Depth3D_White_Frames` 集合内 `frame_0001` … `frame_0230`。
- **逐帧播放**：每个网格用 `hide_render` / `hide_viewport` 常量关键帧切换，任意帧只有对应网格可见。打开后时间轴 1–230，按空格即可播放。
- **相机**：`Camera_Original`，960×408、25fps，内参来自 `09_depth3d/camera_intrinsics.json`（fx=fy=864，sensor 36mm，lens 32.4mm）。坐标映射为 Blender 的 `(x, -y, -z)`，相机在原点朝 −Z。
- **两套材质**：
  - 槽 0 `WhiteClay_Baked_1to1`（默认）：Emission + 顶点色，渲染结果与 `09_depth3d/white3d.mp4` 一致，用于 1:1 对齐。
  - 槽 1 `WhiteClay_Lit_ForFreeCamera`：Principled + 顶点色 + 主光/补光，用于自由改机位或重布光。
- **灯光**：`Key_Light`、`Fill_Light` 两盏面光；世界背景为中性灰。
- **渲染设置**：Cycles CPU、16 samples、PNG；可按需改为 Eevee 加速。

## 使用方法

1. 直接打开 `whitemodel_depth3d.blend`。
2. 时间轴拖到 1–230 任一帧，视口/渲染都会显示该帧白膜。
3. 保持默认材质槽 0 即可渲染与原片对齐的白膜；若要在别的机位看体积，把材质切到槽 1 或替换槽 0 为 `WhiteClay_Lit_ForFreeCamera`。
4. 插入到别的 Blender 场景：`文件 > 附加(File > Append)` → 选择该 `.blend` → `Collection/Depth3D_White_Frames`、`Camera_Original`、`Key_Light`、`Fill_Light`、两个材质。

构建命令：

```bash
"/e/Program Files/Blender Foundation/Blender 5.1/blender.exe" --background \
  --python scripts/build_blender_whitemodel.py -- \
  --meshes projects/legend1900/09_depth3d/meshes \
  --meta projects/legend1900/09_depth3d/camera_intrinsics.json \
  --out projects/legend1900/10_blender_whitemodel/whitemodel_depth3d.blend \
  --samples 1,86,190
```

## 验证

- 构建日志确认：第 1/86/190 帧均只有 1 个可见网格，分别为 `frame_0001`、`frame_0086`、`frame_0190`。
- 三帧 Blender 直接渲染与原片的 σ=10 低频结构相关：
  - 帧 1：**0.9884**
  - 帧 86：**0.9870**
  - 帧 190：**0.9869**
- 均高于 G12 阈值 0.85；样张位于 `render_samples/blender_frame_0001.png`、`_0086.png`、`_0190.png`。
- 构建过程曾出现黑屏：原因是继承启动场景的合成器/渲染设置；脚本改为 `bpy.ops.wm.read_factory_settings(use_empty=True)` 从空白场景重建后解决。

## 边界

- 230 帧网格相互独立，通过可见性关键帧切换；不是单一连续变形的 3D 场景。
- 深度为单目相对尺度，不是真实米制。
- 默认烘焙材质把原相机下的明暗烘在顶点色里，适合 1:1 渲染；自由改机位时请切换到灯光材质，烘焙明暗会随视角保留。
