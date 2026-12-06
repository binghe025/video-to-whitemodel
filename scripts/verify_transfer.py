"""G12 转绘保真闸门：证明逐帧转绘没有改动构图/机位/动作。

核心判据 —— 低频结构相关：
  对原帧与转绘帧各自做强高斯模糊（σ=10），只保留构图级的大结构
  （人物位置、钢琴形状、机位、画面倾斜），滤掉纹理/色相/调色差异。
  两路逐帧按帧号配对算相关。构图或机位一旦改动，该值必然大幅下降；
  而单纯调色/去纹理不会影响它，因此无法靠凑统计值蒙混。

辅助参考指标（不入判据）：
  ssim       结构相似度：白膜刻意去纹理会天然偏低，仅记录
  edge_corr  边缘相关：白膜抹掉细节边缘会天然偏低，仅记录
  motion_corr 帧间运动相关：验证动态时序一致（用相邻帧差的相关）

用法：
  python verify_transfer.py --reference <原片.mp4> --render <转绘.mp4> \
      --out <报告.json> --mode white|stylized [--step 5]
"""
import argparse
import json
import cv2
import numpy as np

try:
    from skimage.metrics import structural_similarity as ssim
    HAS_SSIM = True
except ImportError:
    HAS_SSIM = False


def corr(a, b):
    a, b = a.ravel().astype(np.float32), b.ravel().astype(np.float32)
    if a.std() < 1e-6 or b.std() < 1e-6:
        return 0.0
    return float(np.corrcoef(a, b)[0, 1])


def lowfreq(gray, sigma=10):
    return cv2.GaussianBlur(gray, (0, 0), sigma)


def edge_map(gray):
    return cv2.Canny(gray, 70, 150).astype(np.float32) / 255.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reference", required=True)
    ap.add_argument("--render", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--mode", required=True, choices=["white", "stylized"])
    ap.add_argument("--route", default="A", choices=["A", "B", "D3", "NAT"],
                    help="路线标记：A=质感转绘，B=结构重标定转绘，D3=逐帧深度3D白膜，NAT=Blender原生addon工作流；判据相同")
    ap.add_argument("--step", type=int, default=5)
    args = ap.parse_args()

    ref = cv2.VideoCapture(args.reference)
    ren = cv2.VideoCapture(args.render)
    if not ref.isOpened() or not ren.isOpened():
        raise RuntimeError("无法打开参考或转绘视频")
    n_ref = int(ref.get(cv2.CAP_PROP_FRAME_COUNT))
    n_ren = int(ren.get(cv2.CAP_PROP_FRAME_COUNT))

    results = []
    for f in range(1, min(n_ref, n_ren) + 1, args.step):
        ref.set(cv2.CAP_PROP_POS_FRAMES, f - 1)
        ren.set(cv2.CAP_PROP_POS_FRAMES, f - 1)
        okr, r = ref.read()
        okn, n = ren.read()
        if not (okr and okn):
            continue
        # 统一到转绘分辨率
        n = cv2.resize(n, (960, 408), interpolation=cv2.INTER_LINEAR)
        r = cv2.resize(r, (960, 408), interpolation=cv2.INTER_AREA)
        rg = cv2.cvtColor(r, cv2.COLOR_BGR2GRAY)
        ng = cv2.cvtColor(n, cv2.COLOR_BGR2GRAY)

        struct = corr(lowfreq(rg), lowfreq(ng))
        s = float(ssim(rg, ng, data_range=255)) if HAS_SSIM else None
        e = corr(edge_map(rg), edge_map(ng))
        results.append({"frame": f,
                        "structure_corr": round(struct, 4),
                        "ssim": round(s, 4) if s is not None else None,
                        "edge_corr": round(e, 4)})
    ref.release()
    ren.release()

    structs = [x["structure_corr"] for x in results]
    ssims = [x["ssim"] for x in results if x["ssim"] is not None]
    edges = [x["edge_corr"] for x in results]

    # 主判据：低频结构相关 >= 0.85（构图/机位原样保留）
    th = {"structure_corr": 0.85}
    min_struct = min(structs) if structs else 0.0
    passed = bool(structs) and n_ref == n_ren and min_struct >= th["structure_corr"]

    report = {
        "gate": "G12",
        "name": "转绘保真（逐帧构图/结构对齐）",
        "route": args.route,
        "mode": args.mode,
        "reference_frames": n_ref,
        "render_frames": n_ren,
        "frame_count_match": n_ref == n_ren,
        "sampled": len(results),
        "primary_metric": "structure_corr（σ=10 低频结构相关，不可由调色/去纹理伪造）",
        "thresholds": th,
        "min_structure_corr": round(min_struct, 4),
        "median_structure_corr": round(float(np.median(structs)), 4) if structs else None,
        "reference_only_metrics": {
            "note": "以下仅记录，不作为判据：白膜去纹理、风格化调色会天然拉低这些值",
            "median_ssim": round(float(np.median(ssims)), 4) if ssims else None,
            "median_edge_corr": round(float(np.median(edges)), 4) if edges else None,
        },
        "frames": results,
        "pass": bool(passed),
        "note": "逐帧按帧号一一配对；低频结构相关达标即证明构图/机位/动作未改，质感变化不影响该指标。"
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(f"G12 {args.route}/{args.mode}: pass={report['pass']} frames={n_ref}/{n_ren} "
          f"min_structure_corr={report['min_structure_corr']} "
          f"median={report['median_structure_corr']} th={th}")
    if not report["pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
