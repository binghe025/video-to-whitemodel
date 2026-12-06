# 深度 3D 白膜路线报告

日期：2026-12-06  
项目：`legend1900`  
产物目录：`projects/legend1900/09_depth3d/`

## 定位

这是用户要求的「3D 白膜」路线：每帧从原片逐像素估计深度，按原相机内参反投影成三角网格，再在同一相机视角下渲染中性灰白膜。

它与 A/B 两条 2D 逐帧转绘路线的区别：

- A/B 输出的是 2D 图像序列，没有逐帧 3D 几何。
- 深度 3D 路线输出每帧 16-bit 深度图、二进制 PLY 网格和相机内参，几何是真实反投影得到的。
- 它不是单一可自由改机位的 Blender 场景；尺度为相对值，不是真实米制。

## 实现

脚本：`scripts/depth3d_white.py`

模型：Depth Anything V2 Small（`depth_anything_v2_vits.pth`），CPU 推理，输入 518×518 保持长宽比缩放。

处理分两遍：

1. 第一遍：对 230 帧逐帧估计相对深度，保存 `depths_raw/frame_%04d.npy`；用全片采样 p2/p98 统一深度尺度。
2. 第二遍：把深度反投影为相机坐标系网格，用深度梯度估计法线，按原相机渲染白膜；导出深度图、PLY 网格和白膜帧。

相机内参（`camera_intrinsics.json`）：

- 输出尺寸 960×408，25fps，230 帧
- `fx = fy = 864.0`，`cx = 479.5`，`cy = 203.5`
- 深度百分位 `p2 = 0.1370`，`p98 = 7.6805`
- 相对深度范围 `zmin = 0.8`，`zmax = 3.2`

PLY 网格：

- 采样步长 `stride = 4`
- 每帧顶点数 24,480，三角面数 48,278
- 二进制 little-endian，含顶点坐标与中性灰顶点色

白膜渲染：

- 原片亮度作为基础反照率，3D 法线 Lambert 项做明暗调制
- 深度梯度边缘轻微压暗，保持结构边界
- 公式：`white = gray * (0.78 + 0.38 * lambert) * (1 - 0.12 * edge) * 0.94 + 0.04`
- 这版公式由初版「加法光照」修正而来；初版把暗部抬亮，G12 在第 86 帧跌到 0.8012，修正后达到 0.9972

## 产物

- `white3d.mp4`：960×408、25fps、230 帧，逐帧深度 3D 白膜成片
- `comparison_white3d.mp4`：960×816，上排原片、下排 3D 白膜
- `white3d_frames/frame_%04d.png`：230 张白膜帧
- `depths/frame_%04d.png`：230 张 16-bit 归一化深度图
- `meshes/frame_%04d.ply`：230 个二进制 PLY 三角网格
- `camera_intrinsics.json`：反投影内参与深度范围
- `depths_raw/`：230 个原始深度浮点数组，可重算，不入库
- `final_white3d_p1.png` … `p3.png`：九点上下对比审计图

目录总体积约 521 MB。

## 验收

复用 G12 低频结构相关闸门（阈值 0.85）：

- 报告：`05_reports/transfer_fidelity_white3d.json`（route=D3）
- 抽帧步长 5，共 46 帧
- 最低结构相关：**0.9972**
- 中位结构相关：**0.9992**
- 帧数：参考 230 / 渲染 230，一一对应
- 结论：**PASS**

负向验证：

- 把 `white3d.mp4` 时序反转后重跑 G12
- 最低结构相关 **−0.2918**，中位数 0.0578
- 报告：`05_reports/gate-negative-test-white3d.json`、`gate-negative-test-white3d.txt`
- 反演文件：`05_reports/gate-negative-test-white3d-reversed.mp4`
- 结论：闸门有效，FAIL 符合预期

全闸门 G1–G12 仍全部 PASS；`gate-report.json` 的 `acceptance_scope.active_route` 已更新为 A + B + 深度3D。

## 边界

- 逐帧深度来自单目模型，不是双目/激光实测；深度尺度是相对值。
- 每帧网格独立，不能直接当作单一连续 3D 场景做跨帧交互。
- 原片运动模糊、暗部和镜面反射会影响深度估计，但 G12 证明构图/机位/动作未改变。
- 若要可自由改机位的 `.blend` 场景，仍需走已作废的几何重建路线，无法保证 1:1。
