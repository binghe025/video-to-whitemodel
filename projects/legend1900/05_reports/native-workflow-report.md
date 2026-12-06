# Blender 原生视频转 3D 白膜工作流 · 执行报告

## 结论

按「Blender 内原生全流程」要求，`scripts/video_to_3dwhite_addon.py` 把视频转 3D 白膜的五个阶段——导入视频、深度估计、反投影建网格、相机对齐、渲染导出——全部收拢到 Blender 进程内完成，不再依赖外部 Python 脚本拼装。全片 230 帧已跑通，G12 逐帧保真 PASS，反转时序负向验证 FAIL，闸门有效。

## 技术路径验证

先确认 Blender 5.1 自带 Python 3.13 能否承载深度模型：

- Blender 5.1.2 / Python 3.13.9；自带 numpy 2.3.4、PIL，但无 torch / cv2 / timm。
- 系统 Python 3.13.12 的 `site-packages` 提供 torch 2.15.0+cpu、cv2 4.14.0、scipy、skimage；与 Blender 的 Python 3.13 ABI 兼容。
- 把系统 `site-packages` 与项目 `vendor/` 注入 `sys.path` 后，在 Blender 进程内成功加载 Depth Anything V2 Small 权重：模型加载 0.5s，单帧推理 1.9s（3840×1632 输入）。
- 因此无需导出 ONNX 中转，直接在 Blender 内用 PyTorch 推理。

## 工作流实现

`scripts/video_to_3dwhite_addon.py` 的模块结构与流程：

1. `setup_deps()`：注入系统 `site-packages` 与 `vendor/`，导入 torch/cv2。
2. `read_frames()`：cv2 读取视频帧，按需缩放宽度。
3. `load_depth_model()`：在 Blender 内构建 `DepthAnythingV2(vits)` 并加载权重。
4. `estimate_depths()`：逐帧 `torch.no_grad()` 推理，全片统一 p2/p98 深度归一。
5. `render_one()`：针孔相机反投影 `X=(u-cx)z/fx, Y=(v-cy)z/fy`，按 stride 抽点三角面化；顶点色为「原片亮度 × 3D 法线明暗」。
6. `build_scene()`：从空白场景重建，建 230 个网格、对齐相机、主光/补光、双材质槽，逐帧可见性常量关键帧。
7. `render_frames()` / `export_videos()`：Blender Cycles 渲染白膜帧，导出白膜视频与上原片下白膜的上下对比视频。
8. `WM_OT_VideoTo3DWhite` 操作符 + `VIEW3D_PT_video_to_3dwhite` 面板：在 Blender 界面点按钮即可运行。
9. `cli_main()`：后台 `--python` 一键命令入口。

## 交付物

目录：`projects/legend1900/11_native_workflow/`

- `video_to_3dwhite.blend`：约 210MB，压缩；230 个网格按帧切换，时间轴 1–230 可播放。
- `white3d.mp4`：960×408、25fps、230 帧白膜成片。
- `comparison_white3d.mp4`：960×816，上排原片、下排 3D 白膜，严格上下两排。
- `white3d_frames/`：230 张逐帧白膜 PNG。
- `camera_intrinsics.json`：fx/fy=864、cx=479.5、cy=203.5、深度 p2/p98、zmin/zmax、材质槽、网格步长。
- `final_native_p1..p3.png`：九点上下对比审计图。
- `run.log`：全流程日志。

## 验收

| 项目 | 结果 |
|---|---|
| 帧数 / 尺寸 / 帧率 | 230 / 960×408 / 25fps（对比片 960×816） |
| G12 低频结构相关 | 最低 **0.9700**，中位 **0.9839**，阈值 0.85 — PASS |
| 反转时序负向验证 | 最低 **−0.3170**，中位 0.0713 — FAIL（退出码 1） |
| 全闸门 G1–G12 | PASS |
| 编排器自检 | 11 项 PASS |
| 全片处理用时 | 918.3 秒（约 15 分钟） |

负向验证把白膜视频帧序反转后 G12 跌至负值并 FAIL，证明闸门确实在校验时序结构对齐，而非形式化通过。

## 与旧路线的关系

- A/B 逐帧转绘：2D 像素转换，无 3D 几何。
- 09 深度3D：外部 Python 估深度与建网格，Blender 未参与生成。
- 10 Blender 工程封装：外部 Python 算 PLY，Blender 只打包。
- **11 原生 addon**：五个阶段全部在 Blender 内，产物与 09/10 同类（逐帧 3D 网格 + 白膜视频），但生成链路不再依赖外部脚本拼装，且可直接在 Blender 界面对任意视频复用。

## 边界

- 单目深度是相对尺度，不是真实米制；`zmin/zmax` 只控制视觉体积范围。
- 逐帧独立网格，不做跨帧点云配准或连续变形；这是逐帧 2.5D/3D，不是单一可自由改机位的连续场景。
- 原片运动模糊、镜面反射会影响深度质量；倾斜、机位、人物动作按像素保留。
- addon 依赖系统 Python 3.13 的 torch/cv2 与项目 vendor；换机器需按 README 的依赖章节重装。
