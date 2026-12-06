# 工作流能力与工具缺口清单

核对日期：2026-12-06
核对范围：本机已装连接器、本机已装技能、Python 依赖库、技能市场候选。
对应文档：`redo-checklist.md`（v5 重做七项）。

## 结论

**不需要新增连接器（插件）。** 搜索到的候选全部是视频生成类，走的是已被否定的外部生成路线，且不解决 1:1 对齐问题。

真正的缺口有两类：
1. **已装但没用起来的技能**（3 个，正好覆盖分镜与运镜的客观拆解）。
2. **姿态估计库**（本地缺失，技能市场无现成技能/专家，需 pip 安装后自写约 100 行脚本）。

---

## 一、重做七项与能力对照

| 工程项 | 需要的能力 | 现状 | 是否需新增 |
|---|---|---|---|
| 1 光照与色调校准 | 亮度/饱和度度量 | 已实现 `measure_alignment.py` | 否 |
| 2 运动模糊（2.2–4.2s） | Blender Eevee 快门模糊 + 客观帧差判定 | Blender 5.1 内置；本机有 `short-video-motion-deconstruct` 技能未用 | 否（启用已有技能） |
| 3 前段景别 | 人物占屏比例、头部裁切检测 | 无自动检测，靠目视 | 需姿态估计 |
| 4 中段俯身 | 躯干倾角、侧脸朝向量化 | 无自动检测，靠目视 | 需姿态估计 |
| 5 仰拍段入画 | 上半身入画、举臂检测 | 无自动检测，靠目视 | 需姿态估计 |
| 6 构图语义闸门 G11 | 关键点 → 包围盒 → 占屏/朝向/裁切 | 未实现 | 需姿态估计 + 自写脚本 |
| 7 重渲编码合成 | Blender + FFmpeg | 已具备 | 否 |

七项里只有 3/4/5/6 依赖同一项缺失能力：**从视频帧自动提取人体关键点**。

---

## 二、已装但未用起来的技能（建议启用）

| 技能 | 版本 | 补齐什么 |
|---|---|---|
| `short-video-motion-deconstruct` | 1.0.1 | ffmpeg 抽帧＋帧差量化，客观判定镜头运动与动作节拍。正好补项 2 的运动模糊判定，比我手写的 `estimate_camera.py` 更系统。 |
| `video-replication-breakdown` | 1.0.0 | 逐镜头拆解、风格卡、剪辑节奏表、资产清单、复刻执行脚本。比手写的 `shot-plan.md` 多一层结构化资产与节奏分析。 |
| `cinematic-shot-prompt-expert` | 1.0.0 | 50 镜电影镜头库，逐镜解析景别/机位/焦段/构图/运镜/光线。补项 3/4/5 的镜头语言量化词汇，避免"近景/远景"含糊描述。 |

另有 `blender-operation` 1.8.6（BlenderMCP 驱动），当前用的是命令行 `blender.exe -b`，够用；只有需要交互式改场景时才值得接 MCP。

---

## 三、姿态估计：已补齐（2026-12-06 17:59 完成）

**补齐前**：仅 `cv2 4.10.0`、`numpy 2.5.5`；缺 `mediapipe`、`ultralytics`、`scipy`、`skimage`。技能市场无姿态估计类技能或专家。

**已安装并验证导入**：
- `mediapipe 1.3.0`、`ultralytics 8.4.228`、`scipy 1.18.1`、`scikit-image 0.26.0`
- 连带升级 `cv2 5.1.0`（原 4.10.0），新增 `torch 2.15.0+cpu`、`torchvision 0.29.2+cpu`。8 个库导入全部通过。

**模型文件**（包内不含，已下载到 `assets/`）：
- `pose_landmarker_lite.task`（5.6MB，MediaPipe 官方）
- `yolo11n-pose.pt`（6.0MB，Ultralytics 官方）

**关键 API 变化**：mediapipe 1.3.0 已移除 `mp.solutions.pose`，改用 `mediapipe.tasks.python.vision.PoseLandmarker`，模型需显式指定 `model_asset_path`。

**端到端实测**（参考视频 7 个关键帧）：

| 帧 | mediapipe | YOLO Pose |
|---|---|---|
| 1 | 1 人 | 2 人 |
| 18 | 1 人 | 0 人 |
| 45 | 0 人 | 2 人 |
| 110 | 0 人 | 1 人 |
| 150 | 1 人 | 2 人 |
| 190 | 1 人 | 2 人 |
| 218 | 2 人 | 1 人 |

两个引擎互有盲帧：mediapipe 在暗光段漏检，YOLO 在运动模糊帧漏检。后续 `pose_estimate.py` 应双引擎取并集，并对缺失帧做时序插值，不能单用任一引擎。

**时序插值补测（2026-12-06 18:xx 完成）**：
- `scripts/pose_estimate.py` 已实现：33 点→COCO-17 映射、双引擎融合、前后帧线性插值、跳变防护（位移 >0.15 标记为 `interpolated_jump`）、点级来源标记。用步长 2 对 121 采样帧实跑，数据见 `02_analysis/pose_metrics.json`。
- `scripts/validate_interpolation.py` 做了留一交叉验证：mediapipe 平均误差 107.8px、YOLO 53.5px，**均超过 30px 容差，判定 FAIL**。根因是 2.2–4.2s 快运动段检测跳变（帧 69/71/73 鼻尖 x 实测 0.34→0.95→0.22），不是插值算法问题。
- 结论：补测数据**有条件可用**——仅采信来源为 `fused_both`/`mp_measured`/`yolo_measured` 的点（占 98.1%），`interpolated_jump`/`held` 点（1.9%）必须过滤；帧 21、55 双引擎均缺，报 `INSUFFICIENT_DATA`。详见 `05_reports/interpolation-report.md`。

**按顺序插值补测（2026-12-06 18:xx 完成）**：
- `scripts/interpolate_ordered.py` 按帧号升序、按镜头切点 `[55,105,190]` 分段，留一验证择优 linear（cubic 过拟合误差为线性 2.7–3.8 倍）；人数取众数、坐标钳制 [0,1]。输出 `02_analysis/pose_ordered.json`：121 帧全部补齐（MP 25 缺 + YOLO 8 缺），每帧带 `measured`/`interpolated_linear` 来源。
- 留一误差 MP 0.0964（92px）、YOLO 0.0512（49px），较上一轮略降但**仍超 30px 容差**。可视化把关键点画回原帧（`06_stylized/pose_ordered_check_p1/p2.png`）证实：快运动段插值点散布在背景/地板/琴面，未贴合人物。
- 判定：序列完整但插值位置语义不可信。`measured` 点可用；`interpolated_linear` 点仅作时序占位，G11 不得采信，依赖插值点的帧报 `INSUFFICIENT_DATA`。详见 `05_reports/interpolation-ordered-report.md`。

**下一步工程**：在 `pose_ordered.json` 之上实现占屏比 / 躯干朝向 / 裁切判定 / 举臂检测，并接入 G11 构图闸门；实现时必须先按来源标记过滤，且对缺口帧输出 `INSUFFICIENT_DATA` 而非猜测值。

---

## 四、明确不推荐的连接器

搜索到 `picset-video-generation`、`kling-ai-plugin`、`mglc`、`flova`、`agent-earth` 等视频生成连接器。不推荐的理由：

1. 它们解决的是"生成一段好看的视频"，不是"1:1 对齐原片"；当前失败的根因是画面对齐，不是生成质量。
2. 你已明确要求全程 Blender，外部生成路线上一轮已否定。
3. 本流程的真缺口是客观度量，接入生成服务不会提升对齐精度。

当前唯一已绑定的连接器是腾讯文档，与本流程无关，无需改动。

---

## 五、最小补齐顺序

1. `pip install mediapipe`（一次性，本地）。
2. 写 `scripts/pose_estimate.py`（约 100 行，输出 `pose_metrics.json`）。
3. 把 `short-video-motion-deconstruct` 用于项 2 的运动模糊客观判定。
4. 用 `pose_metrics.json` 实现 G11 构图语义闸门。
5. 重做七项按 `redo-checklist.md` 执行。

第 1–4 步是工具层准备，第 5 步才是画面层重做。顺序不能颠倒——没有姿态估计，项 3/4/5/6 仍然只能靠目视，而目视已被证明会误判。
