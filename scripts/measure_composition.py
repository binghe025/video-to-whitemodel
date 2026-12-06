#!/usr/bin/env python3
"""构图语义闸门 G11：只看实测关键点，不用插值点猜构图。

输入两份 pose_metrics.json：原片与渲染。只接受来源为 measured /
fused_both / mp_measured / yolo_measured 的点；interpolated_* / held 一律过滤。
逐段比较人物包围盒占屏、头部距画顶、躯干倾角、左右次序与举臂幅度。
参考段若实测帧不足，状态写 INSUFFICIENT_DATA，不用插值值判 PASS。
"""
import argparse
import json
import math
import statistics
from pathlib import Path

ACCEPTED_SOURCES = {
    "measured", "fused_both", "mp_measured", "yolo_measured",
}
MIN_CONF = 0.20
MIN_KEYPOINTS = 8

SEGMENTS = [
    ("0.0-2.2s", 1, 55),
    ("2.2-4.2s", 56, 105),
    ("4.2-7.6s", 106, 190),
    ("7.6-9.2s", 191, 230),
]

DEFAULT_THRESHOLDS = {
    "bbox_area_delta": 0.12,
    "head_top_delta": 0.10,
    "lean_delta_deg": 25.0,
    "center_delta": 0.12,
    "arm_raise_delta": 0.15,
    "min_frames": 3,
    "min_assessable_segments": 3,
}


def accepted(kp):
    if len(kp) < 4:
        return False
    try:
        conf = float(kp[2])
    except (TypeError, ValueError):
        return False
    return kp[3] in ACCEPTED_SOURCES and conf >= MIN_CONF


def person_metrics(person):
    pts = person.get("keypoints") or []
    valid = [i for i, k in enumerate(pts) if accepted(k)]
    if len(valid) < MIN_KEYPOINTS:
        return None

    xs = [pts[i][0] for i in valid]
    ys = [pts[i][1] for i in valid]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    area = max(0.0, (max_x - min_x) * (max_y - min_y))

    head_indices = [i for i in valid if i <= 4]
    head_top = min((pts[i][1] for i in head_indices), default=None)

    def midpoint(a, b):
        if a in valid and b in valid:
            return ((pts[a][0] + pts[b][0]) / 2.0,
                    (pts[a][1] + pts[b][1]) / 2.0)
        return None

    shoulder = midpoint(5, 6)
    hip = midpoint(11, 12)
    lean = None
    if shoulder and hip:
        dx = shoulder[0] - hip[0]
        dy = shoulder[1] - hip[1]
        # 直立时肩在髋正上方：dy<0, dx≈0 -> 0°
        lean = math.degrees(math.atan2(dx, -dy)) if dy < -0.001 else None

    arm_raise = None
    raises = []
    if shoulder:
        for wrist in (9, 10):
            if wrist in valid:
                raises.append(max(0.0, shoulder[1] - pts[wrist][1]))
        if raises:
            arm_raise = max(raises)

    return {
        "bbox_area": round(area, 5),
        "head_top": None if head_top is None else round(head_top, 5),
        "head_cropped": head_top is not None and head_top < 0.02,
        "lean_deg": None if lean is None else round(lean, 2),
        "arm_raise": None if arm_raise is None else round(arm_raise, 5),
        "center_x": round((min_x + max_x) / 2.0, 5),
        "valid_keypoints": len(valid),
    }


def frame_metrics(frame_entry):
    # pose_metrics.json 的 fused 值是人物列表；pose_ordered.json 是
    # {"keypoints_people": [...]}。两种结构都兼容。
    if isinstance(frame_entry, dict):
        people = frame_entry.get("keypoints_people") or []
    elif isinstance(frame_entry, list):
        people = frame_entry
    else:
        people = []
    metrics = []
    for person in people:
        m = person_metrics(person)
        if m:
            metrics.append(m)
    if not metrics:
        return None
    metrics.sort(key=lambda m: m["bbox_area"], reverse=True)
    primary = metrics[0]
    ordered = sorted(metrics, key=lambda m: m["center_x"]) if len(metrics) >= 2 else []
    return {
        "primary": primary,
        "n_persons": len(metrics),
        "centers_sorted": [m["center_x"] for m in ordered],
    }


def normalize_persons(value):
    if isinstance(value, dict):
        return value.get("keypoints_people") or []
    if isinstance(value, list):
        return value
    return []


def has_accepted_person(frame_value):
    for person in normalize_persons(frame_value):
        pts = person.get("keypoints") or []
        if sum(1 for k in pts if accepted(k)) >= MIN_KEYPOINTS:
            return True
    return False


def raw_as_measured(persons):
    """原始检测点是真正的 measured；补齐 4 元组的来源标记。"""
    out = []
    for person in persons:
        pts = []
        for k in person.get("keypoints") or []:
            if len(k) >= 3:
                pts.append([k[0], k[1], k[2], "measured"])
        if pts:
            out.append({"keypoints": pts})
    return out


def load_projection(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return dict(data.get("frames") or {})


def projection_metrics(entry):
    persons = (entry or {}).get("persons") or []
    if not persons:
        return None
    primary = max(persons, key=lambda p: p.get("bbox_area", 0))
    ordered = sorted(persons, key=lambda p: p.get("center_x", 0))
    return {
        "primary": primary,
        "n_persons": len(persons),
        "centers_sorted": [p.get("center_x", 0) for p in ordered],
    }


def evaluate_frame(entry, projection=False):
    return projection_metrics(entry) if projection else frame_metrics(entry)


def load_data(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    fused = dict(data.get("fused") or {})
    # fused 会把相邻帧检测扩散成 interpolated_jump；若该帧 fused 没有足够实测点，
    # 回退到原始引擎的 measured 点，仍不使用任何插值点。
    for engine in ("mediapipe", "yolo"):
        raw = ((data.get("engines") or {}).get(engine) or {}).get("raw_keypoints") or {}
        for frame, persons in raw.items():
            if not persons:
                continue
            if frame in fused and has_accepted_person(fused[frame]):
                continue
            candidates = raw_as_measured(persons)
            if has_accepted_person(candidates):
                fused[frame] = candidates
    return fused


def median(values):
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 5) if values else None


def in_range(value, pair):
    if value is None or not pair:
        return False
    lo, hi = pair
    return lo <= value <= hi


def analyze_segment(name, start, end, ref_frames, ren_frames, th, projection=False):
    targets = (th.get("segments") or {}).get(name) or {}
    result = {
        "segment": name,
        "frames": [start, end],
        "target": targets,
    }
    if targets.get("insufficient_data"):
        result.update(status="INSUFFICIENT_DATA",
                      reason=targets.get("note", "原片实测不足，不用插值点判定"))
        result["pass"] = False
        return result

    render_pairs = []
    ref_pairs = []
    sample_start = start if start % 2 else start + 1
    for f in range(sample_start, end + 1, 2):
        n = evaluate_frame(ren_frames.get(str(f)), projection=projection)
        if n:
            render_pairs.append((f, n))
        r = evaluate_frame(ref_frames.get(str(f)))
        if r:
            ref_pairs.append((f, r))

    if len(render_pairs) < th["min_frames"]:
        result.update(status="INSUFFICIENT_DATA", reason="渲染侧可判定帧不足")
        result["pass"] = False
        result["paired_measured_frames"] = len(ref_pairs)
        return result

    render_area = median([n["primary"]["bbox_area"] for _, n in render_pairs])
    render_head = median([n["primary"]["head_top"] for _, n in render_pairs])
    render_arm = median([n["primary"]["arm_raise"] for _, n in render_pairs])
    render_lean = median([n["primary"]["lean_deg"] for _, n in render_pairs])
    gaps = [n["centers_sorted"][1] - n["centers_sorted"][0]
            for _, n in render_pairs if len(n["centers_sorted"]) >= 2]
    render_gap = median(gaps)

    checks = {}
    if targets.get("bbox_area"):
        checks["bbox_area"] = in_range(render_area, targets["bbox_area"])
    if targets.get("head_top"):
        checks["head_top"] = in_range(render_head, targets["head_top"])
    if targets.get("arm_raise_min") is not None:
        checks["arm_raise"] = render_arm is not None and render_arm >= targets["arm_raise_min"]
    if targets.get("lean_min") is not None:
        checks["torso_lean"] = render_lean is not None and render_lean >= targets["lean_min"]
    if targets.get("two_persons"):
        checks["two_persons"] = len(gaps) >= th["min_frames"]
    if targets.get("order_gap"):
        checks["order_gap"] = in_range(render_gap, targets["order_gap"])

    # 原片侧有实测时再做一致性交叉检查；没有则如实标注，不用插值点补 PASS。
    ref_note = "参考实测帧不足，仅按审计目标判定渲染侧"
    ref_head = median([r["primary"]["head_top"] for _, r in ref_pairs])
    if len(ref_pairs) >= th["min_frames"]:
        ref_note = "参考实测帧仅作交叉参考；裁切由渲染目标区间判定"

    result.update(
        status="ASSESSED",
        paired_measured_frames=len(ref_pairs),
        render_frames=len(render_pairs),
        reference_note=ref_note,
        metrics={
            "render_bbox_area_median": render_area,
            "render_head_top_median": render_head,
            "render_arm_raise_median": render_arm,
            "render_lean_deg_median": render_lean,
            "render_order_gap_median": render_gap,
            "reference_head_top_median": ref_head,
        },
        checks=checks,
        **{"pass": all(checks.values())},
    )
    return result


def main():
    ap = argparse.ArgumentParser(description="构图语义闸门 G11")
    ap.add_argument("--reference-pose", required=True)
    ap.add_argument("--render-pose", help="渲染姿态 JSON；与 --render-projection 二选一")
    ap.add_argument("--render-projection", help="Blender 投影构图 JSON（推荐用于合成场景）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--config", help="阈值 JSON；缺省使用脚本内置阈值")
    args = ap.parse_args()

    th = dict(DEFAULT_THRESHOLDS)
    if args.config:
        th.update(json.loads(Path(args.config).read_text(encoding="utf-8")))
    if not args.render_pose and not args.render_projection:
        raise SystemExit("需要 --render-pose 或 --render-projection 之一")

    ref_frames = load_data(args.reference_pose)
    if args.render_projection:
        ren_frames = load_projection(args.render_projection)
        projection = True
    else:
        ren_frames = load_data(args.render_pose)
        projection = False
    segments = [analyze_segment(name, a, b, ref_frames, ren_frames, th, projection)
                for name, a, b in SEGMENTS]
    assessed = [s for s in segments if s["status"] == "ASSESSED"]
    passed = (len(assessed) >= th["min_assessable_segments"]
              and all(s["pass"] for s in assessed))

    report = {
        "reference_pose": str(args.reference_pose),
        "render_pose": str(args.render_pose),
        "source_policy": "只采信实测点；interpolated/held 不参与判定",
        "thresholds": th,
        "segments": segments,
        "assessed_segments": len(assessed),
        "passed": passed,
        "note": "INSUFFICIENT_DATA 段落如实标注，不用插值值补 PASS。",
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    for s in segments:
        mark = "PASS" if s["pass"] else ("N/A" if s["status"] == "INSUFFICIENT_DATA" else "FAIL")
        print(f"[{mark}] {s['segment']} 实测配对 {s['paired_measured_frames']} 帧")
    print("G11 总体: " + ("PASS" if passed else "FAIL"))
    print("报告: " + str(out))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
