# Blender 原生视频转 3D 白膜工作流

一个 Blender addon，把视频转换成 3D 白膜的**全流程都在 Blender 进程内完成**：导入视频 → 深度估计 → 反投影建 3D 网格 → 相机对齐 → 逐帧渲染 → 导出白膜视频与上下对比 → 保存可播放的 `.blend`。

## 与旧路线的区别

| 路线 | 深度/网格在哪算 | 是否依赖外部脚本拼装 | 产物 |
|---|---|---|---|
| A/B 逐帧转绘 | 无 3D，纯 2D 像素 | Python 脚本 | 白膜/风格化视频 |
| 09 深度3D | 外部 Python `depth3d_white.py` | 是，外部算完再进 Blender | PLY + 白膜视频 |
| 10 Blender 封装 | 外部 Python 算 PLY | 是，Blender 只打包 | `.blend` 工程 |
| **11 原生 addon** | **全部在 Blender 内** | **否** | `.blend` + 白膜视频 + 上下对比 |

## 依赖

addon 启动时自动把以下路径注入 Blender 的 `sys.path`：

- 系统 Python 3.13 的 `site-packages`（提供 `torch` / `cv2` / `scipy` / `skimage`）—— 因 Blender 5.1 自带 Python 3.13，ABI 兼容，可直接复用
- 项目内 `vendor/`（提供 `depth_anything_v2` / `timm`）
- 权重：`assets/models/depth_anything_v2_vits.pth`（95 MB，Depth Anything V2 Small）

这些依赖不入库；换机器需按 README 的依赖章节重装。

## 安装 addon

1. 打开 Blender → 编辑 → 偏好设置 → 插件 → 安装
2. 选择 `scripts/video_to_3dwhite_addon.py`
3. 勾选启用 `Video To 3D White`

## 在 Blender 界面里使用

1. 在 3D 视图按 `N` 打开侧栏，切到 `3D White` 标签
2. 填视频路径、深度权重路径、输出目录
3. 点 **Video To 3D White**
4. 在操作符参数面板（F9 或执行后左下角）设置帧范围、宽度、网格步长、材质模式：
   - 起始帧 / 结束帧：默认 1–230
   - 宽度：默认 960
   - 网格步长：默认 4（每 4 像素取 1 个顶点；越小越精细、越慢）
   - 最近深度 / 最远深度：默认 0.8 / 3.2（单目相对尺度）
   - 材质模式：
     - **烘焙 1:1**：顶点色烘焙原片明暗，与原片对齐，适合验收对比
     - **真 3D 黏土**：中性灰，明暗来自灯光与几何，适合展示体积
5. 等待完成，输出目录里出现 `.blend`、白膜视频、上下对比视频

## 后台一键命令（等效于界面操作）

```bash
cd E:/2026-12-06-15-06-24/video-to-whitemodel

"/e/Program Files/Blender Foundation/Blender 5.1/blender.exe" \
  --background --python-exit-code 1 \
  --python scripts/video_to_3dwhite_addon.py -- \
  --video projects/legend1900/01_reference/reference.mp4 \
  --weights assets/models/depth_anything_v2_vits.pth \
  --out projects/legend1900/11_native_workflow \
  --start 1 --end 230 --width 960 --stride 4 --mode baked
```

`--mode clay` 渲染真 3D 黏土；`--no-render` 只建场景和网格、不渲染视频。

## 产物

输出目录内：

- `video_to_3dwhite.blend`：可直接在 Blender 打开，时间轴按帧切换网格，按空格播放
- `white3d.mp4`：白膜成片
- `comparison_white3d.mp4`：960×816，上排原片、下排白膜（严格上下两排）
- `white3d_frames/`：逐帧白膜 PNG
- `camera_intrinsics.json`：内参、深度归一参数、材质槽、网格步长

## 实现要点

- 深度模型 `DepthAnythingV2(vits)` 在 Blender 进程内 `torch.no_grad()` 推理，全片统一 p2/p98 深度归一，保证跨帧尺度一致
- 反投影采用针孔相机模型 `X=(u-cx)z/fx, Y=(v-cy)z/fy`，网格按 `stride` 抽点、三角面化
- 顶点色 `Col` 来自「原片亮度 × 3D 法线明暗」，因此烘焙模式下白膜与原片逐帧对齐
- 每个网格对象按帧打 `hide_render` / `hide_viewport` 常量关键帧，时间轴任意帧只显示对应网格
- 双材质槽：槽 0 烘焙 1:1（Emission + 顶点色），槽 1 真 3D 黏土（Principled + 几何法线 + 灯光）

## 边界

- 单目深度是相对尺度，不是真实米制；`zmin/zmax` 只控制视觉体积范围
- 逐帧独立网格，不做跨帧点云配准或连续变形；这是逐帧 2.5D/3D，不是单一可自由改机位的连续场景
- 原片运动模糊、镜面反射会影响深度质量；倾斜、机位、人物动作按像素保留
