"""估计原视频各时间点的画面倾斜角（roll）与镜头切换点。

方法：Canny + HoughLinesP 检测近垂直结构线（立柱、窗框），
以长度加权的角度中位数作为 roll 估计；帧差检测硬切。
运动模糊段估计不可靠，标记为 low_confidence。
"""

import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
VIDEO = ROOT / "01_reference" / "reference.mp4"
OUT = Path(__file__).parent / "camera_estimate.json"

cap = cv2.VideoCapture(str(VIDEO))
fps = cap.get(cv2.CAP_PROP_FPS)
total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
sample_every = 5  # 每 5 帧采样一次

results = []
prev_gray = None
diffs = []

for idx in range(0, total, sample_every):
    cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
    ok, frame = cap.read()
    if not ok:
        continue
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (480, 204))
    edges = cv2.Canny(small, 60, 160)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=28,
                            minLineLength=32, maxLineGap=6)
    angles, weights = [], []
    if lines is not None:
        for line in lines[:, 0]:
            x1, y1, x2, y2 = line
            length = float(np.hypot(x2 - x1, y2 - y1))
            ang = np.degrees(np.arctan2(y2 - y1, x2 - x1))
            # 近垂直线：与水平夹角 60°–120°（或 -120°–-60°）
            a = ang % 180
            if 60 <= a <= 120:
                roll = a - 90.0
                angles.append(roll)
                weights.append(length)
    if len(angles) >= 3:
        order = np.argsort(angles)
        angles = np.array(angles)[order]
        weights = np.array(weights)[order]
        cum = np.cumsum(weights)
        median = angles[np.searchsorted(cum, cum[-1] / 2)]
        confidence = "medium" if len(angles) >= 5 else "low"
    else:
        median = None
        confidence = "low"

    # 帧差用于硬切检测
    if prev_gray is not None:
        d = float(np.mean(cv2.absdiff(small, prev_gray)))
        diffs.append((idx, d))
    prev_gray = small

    results.append({
        "frame": idx + 1,
        "time": round(idx / fps, 3),
        "roll_deg": None if median is None else round(float(median), 2),
        "lines": len(angles),
        "confidence": confidence,
    })

cap.release()

# 标记帧差突变（硬切候选）
diff_vals = [d for _, d in diffs]
threshold = np.mean(diff_vals) + 2 * np.std(diff_vals) if diff_vals else 1e9
cuts = [{"frame": i, "time": round(i / fps, 3), "diff": round(d, 2)}
        for i, d in diffs if d > threshold]

payload = {
    "fps": fps,
    "total_frames": total,
    "method": "HoughLinesP near-vertical weighted median + frame diff",
    "samples": results,
    "hard_cut_candidates": cuts[:20],
}
OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

print("saved", OUT)
print("hard cut candidates:", cuts[:10])
print("roll samples (time, roll, confidence):")
for r in results:
    if r["frame"] % 25 == 1:
        print(r["time"], r["roll_deg"], r["confidence"])
