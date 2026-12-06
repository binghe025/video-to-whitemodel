#!/usr/bin/env python3
"""时序插值留一交叉验证（leave-one-out）。

对每个原本实测的帧，临时屏蔽它，用前后最近实测帧按同一线性插值规则补测，
再与该帧的真实实测关键点比对，输出平均/中位/最大误差与分引擎结果。

用法:
    python validate_interpolation.py --metrics <pose_metrics.json> --out <interpolation-validation.json>
"""
import argparse
import json
import statistics
import sys
from pathlib import Path


def parse_args():
    p = argparse.ArgumentParser(description="时序插值留一交叉验证")
    p.add_argument("--metrics", required=True, help="pose_metrics.json 路径")
    p.add_argument("--out", required=True, help="输出验证报告 JSON 路径")
    return p.parse_args()


def linear_interp(a, b, t):
    return [a[0] * (1 - t) + b[0] * t, a[1] * (1 - t) + b[1] * t]


def validate_engine(raw_by_frame, name, jump_threshold=0.15):
    """raw_by_frame: {frame_no(int): [person,...]}，person['keypoints'] = [[x,y,conf],...]

    跳变过滤：若相邻采样帧同一关键点位移 > jump_threshold（归一化，默认 0.15≈144px），
    判定为检测跳变（非真实运动），该样本不用于评估插值精度，单独统计。
    """
    frames = sorted(f for f, v in raw_by_frame.items() if v)
    errors = []
    detail = []
    jump_frames = []
    for f in frames:
        prev_f = max((m for m in frames if m < f), default=None)
        next_f = min((m for m in frames if m > f), default=None)
        if prev_f is None or next_f is None:
            continue
        t = (f - prev_f) / (next_f - prev_f)
        a_people = raw_by_frame[prev_f]
        b_people = raw_by_frame[next_f]
        truth_people = raw_by_frame[f]
        n = min(len(a_people), len(b_people), len(truth_people))
        if n == 0:
            continue
        frame_errs = []
        jump = False
        max_step = 0.0
        for k in range(n):
            for j in range(17):
                pa = a_people[k]["keypoints"][j]
                pb = b_people[k]["keypoints"][j]
                gt = truth_people[k]["keypoints"][j]
                if min(pa[2], pb[2], gt[2]) < 0.1:
                    continue
                step = ((pa[0] - gt[0]) ** 2 + (pa[1] - gt[1]) ** 2) ** 0.5
                max_step = max(max_step, step)
                if step > jump_threshold:
                    jump = True
                pred = linear_interp(pa, pb, t)
                err = ((pred[0] - gt[0]) ** 2 + (pred[1] - gt[1]) ** 2) ** 0.5
                frame_errs.append(err)
                errors.append(err)
        if jump:
            jump_frames.append({"frame": f, "max_step_norm": round(max_step, 5)})
        if frame_errs:
            detail.append({"frame": f,
                           "mean_error_norm": round(sum(frame_errs) / len(frame_errs), 5),
                           "max_error_norm": round(max(frame_errs), 5),
                           "points": len(frame_errs),
                           "detection_jump": jump})
    if not errors:
        return {"engine": name, "validated_frames": 0, "note": "无足够连续实测帧可做留一验证"}
    errors_sorted = sorted(errors)
    stable = [p["mean_error_norm"] for p in detail if not p["detection_jump"]]
    return {
        "engine": name,
        "validated_frames": len(detail),
        "jump_frames_count": len(jump_frames),
        "jump_frame_ratio": round(len(jump_frames) / max(1, len(detail)), 4),
        "jump_frames": jump_frames,
        "points_compared": len(errors),
        "mean_error_norm": round(sum(errors) / len(errors), 5),
        "median_error_norm": round(statistics.median(errors), 5),
        "p90_error_norm": round(errors_sorted[int(len(errors_sorted) * 0.9)], 5),
        "max_error_norm": round(max(errors), 5),
        "mean_error_px_960x408": round(sum(errors) / len(errors) * 960, 2),
        "stable_frames": len(stable),
        "stable_mean_error_norm": round(sum(stable) / len(stable), 5) if stable else None,
        "stable_mean_error_px_960x408": round(sum(stable) / len(stable) * 960, 2) if stable else None,
        "per_frame": detail,
    }


def main():
    args = parse_args()
    metrics_path = Path(args.metrics)
    if not metrics_path.is_file():
        print("ERROR: 指标文件不存在: " + str(metrics_path), file=sys.stderr)
        return 2
    data = json.loads(metrics_path.read_text(encoding="utf-8"))
    results = []
    for engine_key, engine_name in (("mediapipe", "mediapipe"), ("yolo", "yolo")):
        block = data["engines"][engine_key]
        raw = {int(f): people for f, people in block["raw_keypoints"].items()}
        results.append(validate_engine(raw, engine_name))

    # 判定：以画面宽 960 计，平均误差 < 30px（归一化 0.03125）视为可用于构图度量
    verdict = {}
    for r in results:
        if r.get("validated_frames", 0) == 0:
            verdict[r["engine"]] = "INSUFFICIENT"
        else:
            verdict[r["engine"]] = "PASS" if r["mean_error_norm"] < 0.03125 else "FAIL"
    payload = {
        "source_metrics": str(metrics_path),
        "method": "屏蔽单个实测帧，用前后最近实测帧线性插值，与真实实测逐点比对（归一化坐标）",
        "threshold_mean_error_norm": 0.03125,
        "threshold_note": "960px 宽下约 30px；用于构图度量（占屏比、朝向、裁切）的容差",
        "results": results,
        "verdict": verdict,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("DONE -> %s" % out)
    for r in results:
        if r.get("validated_frames", 0):
            print("%-10s 帧 %d  跳变帧 %d (%.0f%%)  全样本平均 %.1fpx  稳定段平均 %s  %s" % (
                r["engine"], r["validated_frames"], r["jump_frames_count"],
                r["jump_frame_ratio"] * 100, r["mean_error_px_960x408"],
                ("%.1fpx" % r["stable_mean_error_px_960x408"]) if r["stable_mean_error_px_960x408"] is not None else "-",
                verdict[r["engine"]]))
        else:
            print("%-10s 无足够连续实测帧" % r["engine"])
    return 0 if all(v != "FAIL" for v in verdict.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
