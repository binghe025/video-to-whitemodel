#!/usr/bin/env python3
"""按帧号顺序的时序插值补测（多方法对比 + 按镜头分段）。

与 pose_estimate.py 的区别：
- 严格按帧号升序处理，不依赖检测返回顺序。
- 按镜头分段插值，避免跨硬切把不同镜头连起来。
- 对比 linear / cubic 两种插值方法，用留一交叉验证选误差更低者。
- 输出完整连续序列：每个采样帧每个关键点的坐标 + 来源标记。

用法:
    python interpolate_ordered.py --metrics <pose_metrics.json> --out <pose_ordered.json> \
        [--cuts 55,105,190] [--method auto|linear|cubic]
"""
import argparse
import json
import statistics
import sys
from pathlib import Path

try:
    import numpy as np
    from scipy.interpolate import interp1d, CubicSpline
except ImportError as e:
    print("ERROR: 缺少 numpy/scipy: " + str(e), file=sys.stderr)
    sys.exit(2)

N_KP = 17


def parse_args():
    p = argparse.ArgumentParser(description="按帧号顺序的时序插值补测")
    p.add_argument("--metrics", required=True, help="pose_metrics.json（含原始关键点）")
    p.add_argument("--out", required=True, help="输出 pose_ordered.json")
    p.add_argument("--cuts", default="55,105,190", help="镜头硬切帧（插值不跨越这些帧），逗号分隔")
    p.add_argument("--method", default="auto", choices=["auto", "linear", "cubic"],
                   help="插值方法；auto 用留一验证自动择优")
    return p.parse_args()


def segment_frames(frames, cuts):
    """按硬切帧把采样帧分段，返回 [(start,end), ...]（左闭右闭的帧号区间）。"""
    if not cuts:
        return [(min(frames), max(frames))]
    bounds = [min(frames)] + sorted(set(c for c in cuts if min(frames) <= c <= max(frames))) + [max(frames) + 1]
    segs = []
    for i in range(len(bounds) - 1):
        a, b = bounds[i], bounds[i + 1] - 1
        if a <= b:
            segs.append((a, b))
    return segs


def interpolate_sequence(frames, values, method, query_frames=None):
    """对一维序列按帧号插值。frames 为已实测帧号，values 为对应数值。

    query_frames 指定要求值的帧号；为 None 时求值于 frames 本身。
    """
    targets = sorted(query_frames) if query_frames is not None else sorted(frames)
    if len(frames) < 2:
        return {}
    xs = np.asarray(frames, dtype=float)
    ys = np.asarray(values, dtype=float)
    order = np.argsort(xs)
    xs, ys = xs[order], ys[order]
    _, idx = np.unique(xs, return_index=True)
    xs, ys = xs[idx], ys[idx]
    if len(xs) < 2:
        return {}
    if method == "cubic" and len(xs) >= 4:
        f = CubicSpline(xs, ys)
    else:
        f = interp1d(xs, ys, kind="linear", bounds_error=False, fill_value="extrapolate")
    return {int(x): float(f(float(x))) for x in targets}


def build_ordered(raw_by_frame, sampled_frames, cuts, method):
    """按帧号顺序为单个引擎构建完整关键点序列。

    返回 {frame: {"keypoints": [[x,y,conf,source],...], "n_persons": int}}
    source ∈ measured / interpolated_linear / interpolated_cubic / extrapolated
    """
    sampled_frames = sorted(sampled_frames)
    segs = segment_frames(sampled_frames, cuts)
    measured = {f: raw_by_frame.get(f, []) for f in sampled_frames}
    out = {}

    for seg_start, seg_end in segs:
        seg_frames = [f for f in sampled_frames if seg_start <= f <= seg_end]
        if not seg_frames:
            continue
        # 人数用众数而非最大值：避免把单帧噪声检测（3/4 人）当成真实人数
        counts = [len(measured[f]) for f in seg_frames if measured[f]]
        n_persons = statistics.mode(counts) if counts else 0
        if n_persons == 0:
            continue
        # 为每个人槽位、每个关键点、每个坐标分量建立插值序列
        # person_index 按髋中心 x 排序（与 pose_estimate.py 一致）
        person_frames = {}
        for k in range(n_persons):
            available = []
            for f in seg_frames:
                people = measured[f]
                if len(people) > k:
                    available.append(f)
            person_frames[k] = available

        for f in seg_frames:
            people_out = []
            for k in range(n_persons):
                avail = person_frames[k]
                if not avail:
                    continue
                # 按髋中心 x 排序后的第 k 个人
                def sorted_k(fr):
                    people = measured[fr]
                    sp = sorted(people, key=lambda p: (p["keypoints"][11][0] + p["keypoints"][12][0]) / 2)[:n_persons]
                    return sp[k] if k < len(sp) else None
                is_measured = f in avail
                kp_out = []
                for j in range(N_KP):
                    row_sources = []
                    for comp in range(3):
                        vals = [sorted_k(mf)["keypoints"][j][comp] for mf in avail]
                        if is_measured:
                            val = sorted_k(f)["keypoints"][j][comp]
                            src = "measured"
                        else:
                            series = interpolate_sequence(avail, vals, method, query_frames=[f])
                            val = series.get(f, vals[0])
                            src = "interpolated_" + method
                        # 钳制到合法范围：x,y ∈ [0,1]，conf ∈ [0,1]
                        lo, hi = (0.0, 1.0)
                        val = min(hi, max(lo, val))
                        row_sources.append((val, src))
                    kp_out.append([round(row_sources[0][0], 5), round(row_sources[1][0], 5),
                                   round(row_sources[2][0], 5), row_sources[0][1]])
                people_out.append({"keypoints": kp_out})
            out[f] = {"keypoints_people": people_out, "n_persons": len(people_out)}
    return out


def leave_one_out(raw_by_frame, sampled_frames, cuts, method):
    """留一验证：屏蔽实测帧，用同镜头段其余帧插值，与真值比对。返回平均误差（归一化）。"""
    sampled_frames = sorted(sampled_frames)
    segs = segment_frames(sampled_frames, cuts)
    errors = []
    for seg_start, seg_end in segs:
        seg_frames = [f for f in sampled_frames if seg_start <= f <= seg_end]
        measured = {f: raw_by_frame.get(f, []) for f in seg_frames}
        n_persons = max((len(measured[f]) for f in seg_frames), default=0)
        for k in range(n_persons):
            avail = [f for f in seg_frames if len(measured[f]) > k]
            if len(avail) < 3:
                continue
            for target in avail:
                train = [f for f in avail if f != target]
                if len(train) < 2:
                    continue
                def kp(fr):
                    sp = sorted(measured[fr], key=lambda p: (p["keypoints"][11][0] + p["keypoints"][12][0]) / 2)
                    return sp[k]["keypoints"] if k < len(sp) else None
                for j in range(N_KP):
                    for comp in range(2):  # 只用 x,y 计算误差
                        vals = [kp(mf)[j][comp] for mf in train]
                        series = interpolate_sequence(train, vals, method, query_frames=[target])
                        if target not in series:
                            continue
                        err = abs(series[target] - kp(target)[j][comp])
                        errors.append(err)
    if not errors:
        return None
    return sum(errors) / len(errors)


def main():
    args = parse_args()
    metrics_path = Path(args.metrics)
    if not metrics_path.is_file():
        print("ERROR: 指标文件不存在: " + str(metrics_path), file=sys.stderr)
        return 2
    data = json.loads(metrics_path.read_text(encoding="utf-8"))
    sampled = sorted(data["sampled_frames"])
    cuts = [int(c) for c in args.cuts.split(",") if c.strip()] if args.cuts.strip() else []
    print("采样帧 %d，镜头切点 %s" % (len(sampled), cuts), flush=True)

    engines = {}
    for key, name in (("mediapipe", "mediapipe"), ("yolo", "yolo")):
        block = data["engines"][key]
        raw = {int(f): people for f, people in block["raw_keypoints"].items()}
        engines[name] = raw

    # 留一验证对比 linear / cubic
    comparison = {}
    for name, raw in engines.items():
        comparison[name] = {}
        for method in ("linear", "cubic"):
            err = leave_one_out(raw, sampled, cuts, method)
            comparison[name][method] = err
            print("  %-10s %-6s 留一平均误差 %s" %
                  (name, method, ("%.5f" % err) if err is not None else "N/A"), flush=True)

    chosen = {}
    for name in engines:
        if args.method != "auto":
            chosen[name] = args.method
        else:
            lin = comparison[name]["linear"]
            cub = comparison[name]["cubic"]
            if cub is None or lin is None:
                chosen[name] = "linear"
            else:
                chosen[name] = "cubic" if cub < lin else "linear"
    print("选定方法: %s" % chosen, flush=True)

    ordered = {}
    for name, raw in engines.items():
        method = chosen[name]
        seq = build_ordered(raw, sampled, cuts, method)
        counts = {}
        for f, rec in seq.items():
            for person in rec["keypoints_people"]:
                for kp in person["keypoints"]:
                    counts[kp[3]] = counts.get(kp[3], 0) + 1
        ordered[name] = {"method": method, "frames": seq, "source_counts": counts}
        print("  %-10s 覆盖 %d 帧，来源 %s" % (name, len(seq), counts), flush=True)

    payload = {
        "source_metrics": str(metrics_path),
        "sampled_frames": sampled,
        "cuts": cuts,
        "method_selection": chosen,
        "leave_one_out_comparison": comparison,
        "coordinate": "normalized [0,1], origin top-left",
        "keypoint_names": data.get("keypoint_names", []),
        "engines": ordered,
        "note": "按帧号顺序处理；按镜头分段插值；每帧每人17点含来源标记。measuring 时仅采信 measured 来源，插值点供构图参考不进硬性容差。",
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("DONE -> %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
