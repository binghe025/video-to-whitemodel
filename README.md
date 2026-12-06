# 视频转白膜工作流

一套可执行的本地工作流：早期版本把参考视频拆解为分镜、场景几何、相机轨迹与人物朝向/道具动作，在 Blender 中重建灰白模；v1–v5 几何重建路线因系统性错位已作废。当前有效路线改为**从原片逐帧逐像素生成**：A 只转质感，B 先逐像素估计结构图再重标定体积明暗。已对 `legend1900` 项目完成 A+B 两条路线交付；v4/v5 几何成片仅保留为历史回退与结构示意（见 `projects/legend1900/DEPRECATED-v5.md`）。

**v3 重要修订**：早期版本把三角钢琴误判为静止方桌、机位误判为正面平视、遗漏画面 roll 倾斜与 7.60s 硬切。订正后新增 `analyze-camera` 子命令与 G7/G8 两道闸门，强制要求场景几何解构与相机轨迹参数化。

**v4 重要修订**：v3 的人物脸恒定朝 −Y、相机环绕时朝向全错，且缺失持瓶动作。v4 新增 yaw 朝向层与逐段朝向关键帧、面部标记、绿色瓶子与放瓶到椅背的动作，并新增 G9 闸门强制要求 `character-action.json`（≥2 人 yaw 关键帧＋瓶子动作关键帧）。

**v4 审计与 G10（重要）**：全片 23 点密集抽帧审计发现 v4 与原片画面级全不对齐——亮度为原片 2.4–3.4 倍、清晰度 9–20 倍、饱和度仅 43–77%，且前段景别、中段俯身、仰拍段入画范围均与参考不符。此前"结构级一致即通过"的验收过宽，已撤销。新增 `measure-alignment` 子命令与 G10 闸门，逐段比对亮度/清晰度/饱和度。实测 v1/v3/v4 在 G10 上全部 FAIL，`check` 退出码 1。详见 `projects/legend1900/05_reports/audit-alignment.md`。G10 是拦截机制，不能自动修复画面。

## 目录结构

```text
video-to-whitemodel/
├── workflow.py                  编排器：init / probe / analyze-camera / render / encode / check / self-test
├── README.md                    本说明
├── scripts/                     内置脚本（探测、渲染、编码、交付校验）
│   ├── probe_video.py
│   ├── render_white_model.py
│   ├── encode_mp4.py
│   └── validate_outputs.py
├── templates/                   四份产出模板
│   ├── shot-plan.md
│   ├── prompts.md
│   ├── comparison.md
│   └── acceptance-report.md
└── projects/                    每个参考视频一个项目
    └── <项目名>/
        ├── config.json
        ├── 01_reference/        参考视频
        ├── 02_analysis/         元数据、渲染计划、关键帧、镜头表、场景几何与相机估计
        ├── 03_blender/          可编辑 scene.blend
        ├── 04_whitemodel/       PNG 序列与 white_model.mp4
        └── 05_reports/          对比、验收、提示词、闸门报告
```

## 依赖

- Python 3（标准库即可运行编排器）
- FFmpeg / ffprobe：视频探测、关键帧抽取、MP4 编码
- Blender：在 PATH 中可用；用于无界面渲染白模

依赖缺失时脚本会明确报错并以非 0 退出；不会用虚构结果填补。

## 标准操作顺序

在项目根目录执行（将 `<项目名>` 与视频路径替换为实际值）：

```bash
python workflow.py self-test
python workflow.py init --name demo
python workflow.py probe --project demo --video /path/to/reference.mp4
```

`probe` 会生成 `02_analysis/video_meta.json`、`render_plan.json` 和 5 张关键帧。随后执行相机分析：

```bash
python workflow.py analyze-camera --project demo
```

该命令生成 `02_analysis/camera_estimate.json`，包含画面 roll 角序列与硬切候选帧。**必须**同时产出 `scene-geometry.json`（主道具类别、相对布局、背景结构、相机关系），否则 G7 会拦截。接下来在 Blender 中按订正分镜搭建灰白模，相机关键帧采用 `(frame, location, target, roll_deg)` 四元组，硬切用相邻帧位置跳变实现。

```bash
python workflow.py render --project demo
python workflow.py encode --project demo
python workflow.py check --project demo
```

`check` 逐闸门输出 PASS/FAIL，并写入 `05_reports/gate-report.json`。全部通过后才进入风格化生成阶段；生成结果仍需与白模逐段对比，不把白模验收结论套用到成片。

## 阶段闸门

| 闸门 | 通过条件 | 失败含义 |
|---|---|---|
| G1 输入就绪 | `01_reference` 内存在参考视频 | 视频未放入项目 |
| G2 分镜拆解完成 | `shot-plan.md` 与关键帧同时存在 | 还没完成镜头与动作拆解 |
| G3 白模工程完成 | `03_blender` 内存在 `.blend` | 尚未搭建可编辑白模 |
| G4 白模渲染完整 | PNG 帧数不少于渲染计划 | 渲染中断或帧范围错误 |
| G5 视频编码完成 | 存在 `white_model.mp4` | 编码未执行或失败 |
| G6 验收记录齐全 | 对比、验收、提示词三份文档已填写且无占位符 | 不能进入生成阶段 |
| G7 场景几何解构完成 | `scene-geometry.json` 含主道具类别与相对布局 | 道具形态与布局未被解构，v1 误判即此类 |
| G8 相机轨迹参数化完成 | `camera_estimate.json` 含 ≥5 个 roll 样本与硬切候选 | 相机运动与倾斜未量化，无法复刻环绕与硬切 |
| G9 人物朝向与道具动作解构完成 | `character-action.json` 含 ≥2 人 yaw 关键帧与瓶子动作关键帧 | 脸朝向恒定、关键道具动作缺失 |
| G10 画面级对齐达标 | `alignment.json` 四段亮度/清晰度/饱和度比均在容差内 | 文件与参数齐全但画面与原片全不对齐 |
| G11 构图语义达标（已作废路线） | `composition.json` 可判定段全部通过，且缺口帧不采信插值点 | 统计达标但占屏/坐姿/朝向/举臂仍错 |
| G12 转绘逐帧保真达标（A 路线约束闸门） | 两路 `transfer_fidelity_*.json` 低频结构相关 ≥ 0.85 且帧数一一对应 | 转绘改动了构图/机位/动作，或时序错位 |

G7/G8 是 v1 误判后新增的闸门：旧版仅检查文件存在，导致三角钢琴被建成方桌、环绕俯视被建成正面平视仍能全绿通过。已做负向验证——移除 `scene-geometry.json` 后 G7 FAIL、退出码 1。

G9 是 v3 遗留缺口后新增的闸门：旧版不校验人物朝向与道具动作，导致脸恒定朝一个方向、没有瓶子也能全绿通过。已做负向验证——移除 `character-action.json` 后 G9 FAIL、退出码 1。

G10 是 v4 全片审计后新增的闸门：G1–G9 全是文件/参数形式化检查，任何一段画面全错也无法拦截。命令为 `python workflow.py measure-alignment --project <名> --render 06_stylized/stylized_v4.mp4`。已实测 v1/v3/v4 全部 FAIL、整体 `check` 退出码 1。G10 只拦截不放行，不自动修复画面。

**v5 已作废（DEPRECATED，定位 C：几何示意）**：v4 虽通过 G1–G9，但 G10 与 23 点抽帧确认系统性不对齐。v5 重做光照/色调、运动模糊、景别、俯身与仰拍入画，并按用户修正改为「两人并排坐在琴凳、不面对面握手、弹琴者手在键盘、旁边的人手扶琴面」。新增 G11 构图语义闸门：原片侧只采信实测姿态点，渲染侧用 Blender 3D 包围盒投影。命令为 `python workflow.py measure-composition --project <名> --render-projection 02_analysis/composition_render_v5.json`。

**但 40 组逐帧画面级复核（`v5_recheck_p1.png` … `p8.png`，见 `05_reports/visual-recheck-v5.md`）推翻了 v5 的 PASS 结论**：v5 与原片仍是系统性不对齐。G10 的比值是后期亮度/模糊凑进容差的，G11 的目标区间是按渲染侧当前值反推的循环论证（四段头顶距画顶全为 0.0＝被裁切，却判 PASS）。**G1–G11 全 PASS 只代表文件与参数齐全、内容统计进容差，不代表画面还原达标。**

因此 v5 现仅定位为**镜头结构与节奏的几何示意**，不得作为 1:1 还原交付；其 PASS 不得作为还原验收引用。作废声明与保留/禁用清单见 `projects/legend1900/DEPRECATED-v5.md`。v4 及更早成片保留为历史回退基线。A（真实还原）与 B（结构重标定）均已按逐帧逐像素方式完成，且不再沿用 v5 的 G10/G11 阈值，统一改用 G12 逐帧低频结构保真。

## A 路线：原片逐帧转绘（当前交付）

用户选定 A 路线后，放弃方块几何重建，改为**从原片逐帧转绘**：每帧由原片对应帧逐像素生成，只改质感不改构图/机位/动作，因此与原片天然逐帧 1:1 对齐，从原理上消除 v1–v5 的系统性错位。

- 脚本：`scripts/transfer_frames.py`（`--mode white|stylized`，`--width` 可调分辨率）。
- 白膜：保边去纹理 + 弱体积光 + 中性灰映射，保留原片明暗层次。
- 风格化：保边绘画平滑 + 锐化 + 暖色调色 + 暗角。
- 命令：`python workflow.py verify-transfer --project <名> --mode white|stylized --render 07_transfer/<片>.mp4`。
- 新增 **G12 转绘保真闸门**：以 σ=10 低频结构相关为判据（阈值 0.85），只度量构图/机位是否原样保留，无法靠调色凑数；负向测试（帧序列反转）会 FAIL。
- 约束闸门由 v5 的 G10/G11 改为 **G12**；`gate-report.json` 写入 `acceptance_scope` 声明，避免 G10/G11 的 PASS 被误读为还原达标。
- 当前交付：`07_transfer/white.mp4`、`stylized.mp4` 与两路 `comparison_*.mp4`（上下两排）。完整结果见 `projects/legend1900/05_reports/transfer-report.md`。

## B 路线：逐帧逐像素结构重标定（当前交付）

B 原定义为 Blender 相机位姿/roll 重标定；用户要求 B 也按逐帧逐像素生成后，改为**每帧从原片估计局部法线、梯度、边缘和 roll，用结构图重新标定体积明暗**。它保留“结构重标定”目标，但不再走会产生系统性错位的方块几何路线。

- 脚本：`scripts/transfer_frames_b.py`（`--mode white|stylized|both`，`--width` 可调分辨率）。
- 白膜：原片亮度基底 + 逐像素伪法线浮雕（0.68/0.32）+ 暗色结构边缘，中性灰、不抬亮暗部。
- 风格化：保边平滑 + 法线浮雕调制 + LAB 暖色调色 + 暗色结构线 + 轻暗角。
- 每帧结构标定：`08_structure_b/structure_calibration.json`（230 帧 roll/edge/gradient/blur；有效 roll 180 帧，范围 −24.54°…+22.38°）。
- 当前交付：`08_structure_b/white.mp4`、`stylized.mp4` 与两路 `comparison_*.mp4`（960×816，上原片下 B 转绘，严格上下两排）；九点审计图 `final_b_white_p1..p3.png`、`final_b_stylized_p1..p3.png`。
- G12 保真：B 白膜最低 0.9761、B 风格化最低 0.9422，阈值 0.85，均 PASS；反转时序负向验证 FAIL（−0.2743，退出码 1）。
- 完整结果见 `projects/legend1900/05_reports/transfer-b-report.md`；`gate-report.json` 的 `acceptance_scope` 已更新为 A+B+深度3D。

## 深度 3D 白膜路线（当前交付）

用户明确要「3D 白膜」后新增：每帧从原片估计深度，按原相机内参反投影成三角网格，再在同一相机视角渲染中性灰白膜。它输出的是**逐帧 3D 几何**，不是单一可自由改机位的 Blender 场景。

- 脚本：`scripts/depth3d_white.py`，依赖本地 `vendor/` 中的 `depth-anything-v2` / `timm` 和 `assets/models/depth_anything_v2_vits.pth`（均不入库）。
- 模型：Depth Anything V2 Small，CPU 推理；两遍处理——先估全片深度并统一尺度，再反投影网格和渲染。
- 当前交付：`09_depth3d/white3d.mp4`、`comparison_white3d.mp4`（960×816，上原片下 3D 白膜）、`white3d_frames/`、`depths/`、`meshes/`、`camera_intrinsics.json`。
- 每帧网格：stride=4，24,480 顶点、48,278 三角面，二进制 PLY，带中性灰顶点色；深度图为 16-bit PNG。
- G12 保真：最低结构相关 **0.9972**、中位 **0.9992**，阈值 0.85，PASS；反转时序负向验证 **−0.2918**，FAIL。
- 边界：单目深度为相对尺度；每帧网格独立，不保证跨帧连续；运动模糊/镜面反射会影响深度质量，但构图、机位、动作逐帧对齐。
- 完整结果见 `projects/legend1900/05_reports/depth3d-report.md`。

## Blender 工程封装（当前交付）

把逐帧深度 3D 白膜打包成打开即用的 `.blend`，无需手动导入 PLY。

- 工程：`projects/legend1900/10_blender_whitemodel/whitemodel_depth3d.blend`（约 207MB，压缩）。
- 230 个网格放在 `Depth3D_White_Frames` 集合，按帧可见性关键帧切换；时间轴 1–230 可直接播放。
- 相机 `Camera_Original` 与原片内参对齐；默认材质槽 0 `WhiteClay_Baked_1to1` 保证 1:1 渲染，槽 1 `WhiteClay_Lit_ForFreeCamera` 供自由改机位/重布光。
- 验证帧 1/86/190 的 Blender 渲染与原片低频结构相关为 0.9884 / 0.9870 / 0.9869。
- 构建脚本：`scripts/build_blender_whitemodel.py`；完整说明见 `projects/legend1900/05_reports/blender-whitemodel-report.md`。

## Blender 原生 addon 工作流（当前交付）

用户明确要「Blender 内原生全流程」后新增：深度估计、反投影网格、相机对齐、渲染、导出**全部在 Blender 进程内完成**，不再靠外部 Python 脚本拼装。

- addon：`scripts/video_to_3dwhite_addon.py`，安装后在 3D 视图侧栏 `3D White` 标签点按钮即可；也支持后台 `--python` 一键跑。
- 依赖：Blender 5.1 自带 Python 3.13，addon 自动注入系统 `site-packages`（torch/cv2）与项目 `vendor/`（depth_anything_v2）；复用 `assets/models/depth_anything_v2_vits.pth`。
- 当前交付：`projects/legend1900/11_native_workflow/`，含 `video_to_3dwhite.blend`、`white3d.mp4`、`comparison_white3d.mp4`（960×816 上原片下 3D 白膜）、`white3d_frames/`（230 张）、`camera_intrinsics.json`。
- 工程内 230 个网格按帧可见性关键帧切换，时间轴 1–230 可播放；双材质槽（槽 0 烘焙 1:1、槽 1 真 3D 黏土）。
- G12 保真：最低结构相关 **0.97**、中位 **0.9839**，阈值 0.85，PASS；反转时序负向验证 **−0.317**，FAIL。
- 安装、界面操作、后台命令与产物说明见 `projects/legend1900/05_reports/native-workflow-guide.md`。

## 语义化几何白模工作流（当前交付，参考样例风格）

用户提供参考视频 `comparison_video_25fps.mp4` 后明确：要的是这种**语义化几何白模**——方块人（球头+方身）、简化道具、中性灰材质、地面、按原片机位摆位，而非逐帧深度浮雕或像素转绘。据此重做 `legend1900`。

- 脚本：`projects/legend1900/12_semantic/build_scene_semantic.py`，基于 v5 几何/动作结构改造。
- 当前交付：`projects/legend1900/12_semantic/`，含 `semantic_whitemodel.blend`、`whitemodel.mp4`、`comparison_semantic.mp4`（960×816 上原片下白模）、`render_frames/`（230 张）、`audit_p1..p3.png`。
- 结构：三角钢琴+掀盖+三腿、两人并排坐琴凳、A 手在键盘/B 手扶琴面、持瓶饮酒、硬切仰拍抬手；相机前方扇形移动+roll 还原环绕与倾斜。
- 视觉：Workbench 中性灰阶、明度差区分物体、地面+深灰背景墙；材质全部去色。
- 验收：逐帧目视对比（非统计闸门），经 7 轮迭代；诊断两人头部投影确认中段均入画。
- 局限：动作幅度、钢琴掀盖突出度、球头 UV 网格线仍与参考样例有差距；属语义示意，不追求像素级还原。
- 完整说明见 `projects/legend1900/05_reports/semantic-whitemodel-report.md`。

## 关键约束

- 参考视频帧数必须等于时间轴结束帧；超时长或未指定参数在 `config.json` 中写明默认值。
- 单目视频无法唯一恢复深度；遮挡区域只建支撑画面的简模，并在镜头表中标注推断。
- 白模为平光灰、无描边、无烧字、无语义配色；参考物体与骨架在交付前必须视口与渲染双隐藏。
- 未获授权或没有可用视频模型时，流程停在白模与提示词包，不声称完成最终视频。
