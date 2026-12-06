#!/usr/bin/env python3
"""双引擎姿态估计 + 时序插值补测 + 点级融合。

用法:
    python pose_estimate.py --video <.mp4> --out <pose_metrics.json> \
        [--assets <dir>] [--step 5] [--focus-frames 1,18,45,110,150,190,218]

流程:
    1. 采样帧 = 历史焦点帧 ∪ 每 step 帧 ∪ 末帧。
    2. mediapipe 33 点 -> COCO-17 映射；YOLO 原生 COCO-17。两者统一为归一化坐标。
    3. 每个引擎各自建立逐帧时序，某帧某人漏检时用前后最近实测帧线性插值。
       仅前后两侧都有实测才算“插值补测”；单侧只能保持，标记为 held。
    4. 点级融合：两侧都实测按置信度加权；一侧实测取实测；都插值取插值。
    5. 输出每个关键点的来源（measured / interpolated / held / fused）与覆盖率报告。

限制（如实记录）:
    - 人 ID 按画面 x 排序配对；人物交叉或硬切换镜头时可能错配。
    - 插值是在二维关键点上做线性插值，不代表真实三维运动，仅用于度量连续性。
"""
import argparse
import json
import math
import sys
from pathlib import Path

try:
    import cv2
    import numpy as np
except ImportError as e:
    print("ERROR: 缺少 cv2/numpy: " + str(e), file=sys.stderr)
    sys.exit(2)

# COCO-17 索引: 0鼻 1左眼 2右眼 3左耳 4右耳 5左肩 6右肩 7左肘 8右肘
# 9左腕 10右腕 11左髋 12右髋 13左膝 14右膝 15左踝 16右踝
MP_TO_COCO = {
    0: 0, 2: 1, 5: 2, 7: 3, 8: 4,
    11: 5, 12: 6, 13: 7, 14: 8, 15: 9, 16: 10,
    23: 11, 24: 12, 25: 13, 26: 14, 27: 15, 28: 16,
}
COCO_NAMES = [
    "nose", "left_eye", "right_eye", "left_ear", "right_ear",
    "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
    "left_wrist", "right_wrist", "left_hip", "right_hip",
    "left_knee", "right_knee", "left_ankle", "right_ankle",
]
N_KP = len(COCO_NAMES)


def parse_args():
    p = argparse.ArgumentParser(description="双引擎姿态估计 + 时序插值补测 + 融合")
    p.add_argument("--video", required=True, help="参考视频路径")
    p.add_argument("--out", required=True, help="输出 pose_metrics.json 路径")
    p.add_argument("--assets", help="模型权重目录（含 pose_landmarker_lite.task 与 yolo11n-pose.pt）")
    p.add_argument("--step", type=int, default=5, help="密集采样步长（帧），默认 5")
    p.add_argument("--focus-frames", default="1,18,45,110,150,190,218",
                   help="历史焦点帧，逗号分隔，默认 1,18,45,110,150,190,218")
    p.add_argument("--max-persons", type=int, default=2, help="每帧最多人数，默认 2")
    return p.parse_args()


def load_engines(assets_dir):
    import mediapipe as mp
    from mediapipe.tasks.python import vision, BaseOptions
    from ultralytics import YOLO

    mp_model = assets_dir / "pose_landmarker_lite.task"
    yolo_model = assets_dir / "yolo11n-pose.pt"
    if not mp_model.is_file() or not yolo_model.is_file():
        raise FileNotFoundError("模型权重缺失: %s / %s" % (mp_model, yolo_model))

    opts = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(mp_model)),
        running_mode=vision.RunningMode.IMAGE,
        num_poses=2,
        min_pose_detection_confidence=0.3,
        min_pose_presence_confidence=0.2,
        min_tracking_confidence=0.2,
    )
    mp_landmarker = vision.PoseLandmarker.create_from_options(opts)
    yolo = YOLO(str(yolo_model))
    return mp, mp_landmarker, yolo


def mp_detect(mp, landmarker, frame_rgb):
    """返回 [{keypoints: [[x,y,conf], ...17], mean_conf: float}, ...]（归一化坐标）。"""
    img = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
    res = landmarker.detect(img)
    out = []
    for lm in (res.pose_landmarks or []):
        pts = []
        for coco_i in range(N_KP):
            mp_i = next((k for k, v in MP_TO_COCO.items() if v == coco_i), None)
            if mp_i is None:
                pts.append([0.0, 0.0, 0.0])
                continue
            landmark = lm[mp_i]
            pts.append([float(landmark.x), float(landmark.y), float(getattr(landmark, "visibility", 0.0) or 0.0)])
        out.append({"keypoints": pts,
                    "mean_conf": round(sum(p[2] for p in pts) / N_KP, 4)})
    return out


def yolo_detect(yolo, frame_bgr, w, h):
    res = yolo(frame_bgr, verbose=False, classes=[0])[0]
    if res.keypoints is None or len(res.keypoints) == 0:
        return []
    kps = res.keypoints.xy.cpu().numpy()
    confs = res.keypoints.conf.cpu().numpy()
    out = []
    for i in range(len(kps)):
        pts = []
        for j in range(N_KP):
            x = float(kps[i][j][0]) / w
            y = float(kps[i][j][1]) / h
            c = float(confs[i][j])
            pts.append([round(x, 5), round(y, 5), round(c, 4)])
        out.append({"keypoints": pts,
                    "mean_conf": round(sum(p[2] for p in pts) / N_KP, 4)})
    return out


def sort_persons(persons):
    """按髋中心 x 排序，作为稳定的临时 ID（画面左 -> 右）。"""
    def key(p):
        kp = p["keypoints"]
        return (kp[11][0] + kp[12][0]) / 2.0
    return sorted(persons, key=key)


def interpolate_series(frame_indices, detections, max_persons, jump_threshold=0.15):
    """对每个引擎构建逐帧时序；漏检帧用前后最近实测帧线性插值。

    跳变防护：若前后实测帧同一关键点位移 > jump_threshold（归一化，默认 0.15≈144px），
    认为该区间检测跳变（非真实运动），插值点标记为 interpolated_jump（不可靠），
    下游构图闸门应排除。单侧缺帧用最近实测值保持，标记 held。

    detections: {frame_no: [person, ...]}（按 x 排序）
    返回 {frame_no: [(person, source), ...]}，
    source ∈ measured / interpolated / interpolated_jump / held
    """
    result = {}
    all_frames = sorted(set(frame_indices))
    for f in all_frames:
        det = detections.get(f, [])
        if det:
            result[f] = [(p, "measured") for p in sort_persons(det)[:max_persons]]
    measured_frames = [f for f in all_frames if f in result]

    for f in all_frames:
        if f in result:
            continue
        prev_f = max((m for m in measured_frames if m < f), default=None)
        next_f = min((m for m in measured_frames if m > f), default=None)
        if prev_f is None or next_f is None:
            anchor = next_f if prev_f is None else prev_f
            result[f] = [(p, "held") for p, _ in result[anchor]]
            continue
        span = next_f - prev_f
        t = (f - prev_f) / span
        prev_people = result[prev_f]
        next_people = result[next_f]
        n = min(len(prev_people), len(next_people), max_persons)
        filled = []
        for k in range(n):
            a, _ = prev_people[k]
            b, _ = next_people[k]
            interp_kp = []
            has_jump = False
            for j in range(N_KP):
                pa, pb = a["keypoints"][j], b["keypoints"][j]
                step = ((pa[0] - pb[0]) ** 2 + (pa[1] - pb[1]) ** 2) ** 0.5
                if step > jump_threshold:
                    has_jump = True
                x = pa[0] * (1 - t) + pb[0] * t
                y = pa[1] * (1 - t) + pb[1] * t
                c = min(pa[2], pb[2]) * 0.9
                interp_kp.append([round(x, 5), round(y, 5), round(c, 4)])
            src = "interpolated_jump" if has_jump else "interpolated"
            filled.append(({"keypoints": interp_kp,
                            "mean_conf": round(sum(p[2] for p in interp_kp) / N_KP, 4)}, src))
        result[f] = filled
    return result


def fuse(mp_series, yolo_series, frame_indices, max_persons):
    """点级融合。返回 {frame_no: [ {keypoints: [[x,y,conf,source],...]}, ... ]}。"""
    fused = {}
    for f in frame_indices:
        mp_people = mp_series.get(f, [])
        yolo_people = yolo_series.get(f, [])
        n = min(max(len(mp_people), len(yolo_people)), max_persons)
        people = []
        for k in range(n):
            m_pair = mp_people[k] if k < len(mp_people) else None
            y_pair = yolo_people[k] if k < len(yolo_people) else None
            kp_out = []
            for j in range(N_KP):
                m_pt = m_pair[0]["keypoints"][j] if m_pair else None
                y_pt = y_pair[0]["keypoints"][j] if y_pair else None
                m_src = m_pair[1] if m_pair else None
                y_src = y_pair[1] if y_pair else None
                if m_pt and y_pt and m_src == "measured" and y_src == "measured":
                    cm, cy = m_pt[2], y_pt[2]
                    w1, w2 = cm / (cm + cy + 1e-9), cy / (cm + cy + 1e-9)
                    x = m_pt[0] * w1 + y_pt[0] * w2
                    y = m_pt[1] * w1 + y_pt[1] * w2
                    c = max(cm, cy)
                    src = "fused_both"
                elif m_pt and (not y_pt or y_src != "measured"):
                    x, y, c = m_pt
                    src = "mp_" + str(m_src)
                elif y_pt:
                    x, y, c = y_pt
                    src = "yolo_" + str(y_src)
                else:
                    x, y, c, src = 0.0, 0.0, 0.0, "none"
                kp_out.append([round(x, 5), round(y, 5), round(c, 4), src])
            people.append({"keypoints": kp_out})
        fused[f] = people
    return fused


def main():
    args = parse_args()
    video = Path(args.video)
    out = Path(args.out)
    if not video.is_file():
        print("ERROR: 视频不存在: " + str(video), file=sys.stderr)
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    assets = Path(args.assets) if args.assets else Path(__file__).resolve().parent.parent / "assets"

    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        print("ERROR: 无法打开视频", file=sys.stderr)
        return 2
    n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = float(cap.get(cv2.CAP_PROP_FPS))
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    step = max(1, args.step)
    focus = [int(x) for x in args.focus_frames.split(",") if x.strip()]
    frames = sorted(set([1, n_frames] + [f for f in range(1, n_frames + 1, step)] +
                        [f for f in focus if 1 <= f <= n_frames]))
    frame_set = set(frames)

    mp, landmarker, yolo = load_engines(assets)
    mp_raw, yolo_raw = {}, {}
    mp_counts, yolo_counts = {}, {}
    print("采样 %d 帧 / 全片 %d 帧，双引擎推理中..." % (len(frames), n_frames), flush=True)
    for i, f in enumerate(frames, 1):
        cap.set(cv2.CAP_PROP_POS_FRAMES, f - 1)
        ok, bgr = cap.read()
        if not ok:
            continue
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        m_det = mp_detect(mp, landmarker, rgb)
        y_det = yolo_detect(yolo, bgr, w, h)
        mp_raw[f], yolo_raw[f] = m_det, y_det
        mp_counts[f], yolo_counts[f] = len(m_det), len(y_det)
        if i % 10 == 0 or i == len(frames):
            print("  %d/%d 帧完成" % (i, len(frames)), flush=True)
    cap.release()

    mp_series = interpolate_series(frames, mp_raw, args.max_persons)
    yolo_series = interpolate_series(frames, yolo_raw, args.max_persons)
    fused = fuse(mp_series, yolo_series, frames, args.max_persons)

    # 统计
    def coverage(counts):
        return sum(1 for f in frames if counts.get(f, 0) > 0)

    def source_counts():
        c = {}
        for f in frames:
            for person in fused.get(f, []):
                for pt in person["keypoints"]:
                    c[pt[3]] = c.get(pt[3], 0) + 1
        return c

    mp_cov, yolo_cov = coverage(mp_counts), coverage(yolo_counts)
    union_cov = sum(1 for f in frames
                    if mp_counts.get(f, 0) > 0 or yolo_counts.get(f, 0) > 0)
    def interp_frames(series):
        return sum(1 for f in frames
                   if any(src in ("interpolated", "interpolated_jump")
                          for _, src in series.get(f, [])))

    interp_count = interp_frames(mp_series)
    interp_count_y = interp_frames(yolo_series)
    def jump_frames(series):
        return sum(1 for f in frames
                   if any(src == "interpolated_jump" for _, src in series.get(f, [])))
    mp_jump, yolo_jump = jump_frames(mp_series), jump_frames(yolo_series)

    focus_report = []
    for f in focus:
        if f not in frame_set:
            continue
        focus_report.append({
            "frame": f,
            "time_s": round((f - 1) / fps, 3),
            "mp_detected": mp_counts.get(f, 0),
            "yolo_detected": yolo_counts.get(f, 0),
            "mp_source": [s for _, s in mp_series.get(f, [])],
            "yolo_source": [s for _, s in yolo_series.get(f, [])],
            "fused_persons": len(fused.get(f, [])),
        })

    payload = {
        "video": str(video),
        "width": w,
        "height": h,
        "fps": fps,
        "frame_count": n_frames,
        "sample_step": step,
        "sampled_frames": frames,
        "keypoint_names": COCO_NAMES,
        "coordinate": "normalized [0,1], origin top-left",
        "engines": {
            "mediapipe": {"model": "pose_landmarker_lite.task",
                          "raw_detections": mp_counts, "coverage": mp_cov,
                          "interpolated_frames": interp_count,
                          "jump_marked_frames": mp_jump,
                          "raw_keypoints": {str(f): mp_raw.get(f, []) for f in frames}},
            "yolo": {"model": "yolo11n-pose.pt",
                     "raw_detections": yolo_counts, "coverage": yolo_cov,
                     "interpolated_frames": interp_count_y,
                     "jump_marked_frames": yolo_jump,
                     "raw_keypoints": {str(f): yolo_raw.get(f, []) for f in frames}},
        },
        "union_coverage": union_cov,
        "focus_frames": focus_report,
        "fused_keypoint_sources": source_counts(),
        "fused": {str(f): fused.get(f, []) for f in frames},
        "limitations": [
            "人物 ID 按髋中心 x 排序配对；人物交叉或硬切镜头时可能错配。",
            "插值仅在二维关键点上线性插值，不代表真实三维运动。",
            "单侧无实测时使用最近实测值（held），不计为插值补测。",
        ],
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("DONE -> %s" % out)
    print("采样帧 %d: mediapipe 覆盖 %d, YOLO 覆盖 %d, 并集 %d" %
          (len(frames), mp_cov, yolo_cov, union_cov))
    print("插值补测帧: mediapipe %d (跳变不可靠 %d), YOLO %d (跳变不可靠 %d)" %
          (interp_count, mp_jump, interp_count_y, yolo_jump))
    print("融合关键点来源: %s" % source_counts())
    src = source_counts()
    unsafe = sum(v for k, v in src.items() if "jump" in k)
    print("其中不可靠插值点(跳变): %d / %d (%.1f%%)" %
          (unsafe, sum(src.values()), 100.0 * unsafe / max(1, sum(src.values()))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
