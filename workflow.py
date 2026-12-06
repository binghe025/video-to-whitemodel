#!/usr/bin/env python3
"""视频转白膜工作流的确定性编排器。

子命令:
    init      创建项目骨架与配置文件
    probe     探测参考视频并生成渲染计划
    render    用 Blender 无界面渲染白模 PNG 序列
    encode    把 PNG 序列编码为 H.264/yuv420p MP4
    check     逐闸门校验产出，写出 gate-report.json
    self-test 运行纯函数自检，不依赖外部工具

所有路径均相对本脚本所在目录或显式传入，不写死绝对路径。
"""

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRIPTS = ROOT / "scripts"
TEMPLATES = ROOT / "templates"
PROJECTS = ROOT / "projects"

DEFAULT_CONFIG = {
    "fps": 24,
    "resolution": "960x540",
    "start_frame": 1,
    "white_model": True,
    "note": "未指定参数时采用 24fps / 960x540 / 第1帧起；按实际参考视频修正。",
}

PROJECT_DIRS = [
    "01_reference",
    "02_analysis",
    "02_analysis/keyframes",
    "03_blender",
    "04_whitemodel",
    "04_whitemodel/frames",
    "05_reports",
]

TEMPLATE_MAP = {
    "shot-plan.md": "02_analysis/shot-plan.md",
    "prompts.md": "05_reports/prompts.md",
    "comparison.md": "05_reports/comparison.md",
    "acceptance-report.md": "05_reports/acceptance-report.md",
}


def frames_from_duration(duration, fps):
    """时长×帧率四舍五入为总帧数；非正数返回 0。"""
    if duration <= 0 or fps <= 0:
        return 0
    return int(duration * fps + 0.5)


def frame_count(start, end):
    """闭区间帧数；end < start 返回 0。"""
    if end < start:
        return 0
    return end - start + 1


def fps_from_ratio(numerator, denominator):
    """从 r_frame_rate 的分子/分母计算帧率；分母为 0 返回 0.0。"""
    if denominator == 0:
        return 0.0
    return round(float(numerator) / float(denominator), 3)


def parse_resolution(value):
    """解析 WxH；格式不合法返回 None。"""
    parts = str(value).lower().split("x")
    if len(parts) != 2:
        return None
    try:
        width, height = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if width <= 0 or height <= 0:
        return None
    return width, height


def meta_issues(meta):
    """返回元数据确定性校验问题列表；无问题返回空列表。"""
    issues = []
    for key, label in (("duration", "时长"), ("fps", "帧率"),
                       ("width", "宽度"), ("height", "高度")):
        try:
            value = float(meta.get(key, 0))
        except (TypeError, ValueError):
            issues.append(f"{label}不是数值")
            continue
        if value <= 0:
            issues.append(f"{label}必须大于 0")
    return issues


def resolve_project(name):
    """按名称定位项目；仅有一个项目时允许省略名称。"""
    if name:
        project = PROJECTS / name
        if not project.is_dir():
            raise SystemExit(f"ERROR: 项目不存在: {project}")
        return project
    candidates = sorted(p for p in PROJECTS.iterdir() if p.is_dir()) if PROJECTS.is_dir() else []
    if len(candidates) == 1:
        return candidates[0]
    available = ", ".join(p.name for p in candidates) or "无"
    raise SystemExit(f"ERROR: 需要 --project 指定项目；可用项目: {available}")


def run_script(script_name, args):
    """用当前解释器运行内置脚本，返回退出码。"""
    script = SCRIPTS / script_name
    if not script.is_file():
        raise SystemExit(f"ERROR: 缺少内置脚本: {script}")
    return subprocess.run([sys.executable, str(script)] + args).returncode


def cmd_init(args):
    project = PROJECTS / args.name
    if project.exists():
        raise SystemExit(f"ERROR: 项目已存在，未覆盖: {project}")
    for sub in PROJECT_DIRS:
        (project / sub).mkdir(parents=True, exist_ok=True)
    for src, dst in TEMPLATE_MAP.items():
        template = TEMPLATES / src
        if not template.is_file():
            raise SystemExit(f"ERROR: 缺少模板: {template}")
        shutil.copyfile(template, project / dst)
    config = dict(DEFAULT_CONFIG)
    config["project"] = args.name
    (project / "config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"已创建项目: {project}")
    print("下一步: 把参考视频放到 01_reference/reference.mp4，再运行 probe。")
    return 0


def cmd_probe(args):
    project = resolve_project(args.project)
    video = Path(args.video)
    if not video.is_file():
        raise SystemExit(f"ERROR: 参考视频不存在: {video}")
    target = project / "01_reference" / "reference.mp4"
    if video.resolve() != target.resolve():
        shutil.copyfile(video, target)
    out = subprocess.run(
        [sys.executable, str(SCRIPTS / "probe_video.py"), str(target), "--json"],
        capture_output=True, text=True,
    )
    if out.returncode != 0:
        print(out.stderr, file=sys.stderr)
        return out.returncode
    meta = json.loads(out.stdout)
    issues = meta_issues(meta)
    if issues:
        raise SystemExit("ERROR: 视频元数据无效: " + "; ".join(issues))
    (project / "02_analysis" / "video_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    config = json.loads((project / "config.json").read_text(encoding="utf-8"))
    fps = int(config["fps"]) if meta["fps"] <= 0 else int(round(meta["fps"]))
    total = frames_from_duration(meta["duration"], fps)
    if total <= 0:
        raise SystemExit("ERROR: 无法由时长与帧率推算总帧数")
    start = int(config["start_frame"])
    plan = {
        "source_fps": meta["fps"],
        "render_fps": fps,
        "duration": meta["duration"],
        "start_frame": start,
        "end_frame": start + total - 1,
        "total_frames": total,
        "resolution": config["resolution"],
    }
    (project / "02_analysis" / "render_plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    ffmpeg = shutil.which("ffmpeg")
    keyframe_dir = project / "02_analysis" / "keyframes"
    keyframe_dir.mkdir(parents=True, exist_ok=True)
    if not ffmpeg:
        print("WARN: 未找到 ffmpeg，跳过关键帧抽取；分镜拆解缺少图像依据。")
    else:
        ratio_points = [0.0, 0.25, 0.5, 0.75]
        times = [meta["duration"] * r for r in ratio_points]
        times.append(max(0.0, meta["duration"] - 1.0 / fps))
        for index, sec in enumerate(times):
            dst = keyframe_dir / f"key_{index:02d}_{sec:.2f}s.png"
            rc = subprocess.run([
                ffmpeg, "-y", "-v", "error", "-ss", f"{sec:.3f}",
                "-i", str(target), "-frames:v", "1", str(dst),
            ]).returncode
            if rc != 0:
                print(f"WARN: 关键帧抽取失败: {dst}")
        print(f"关键帧目录: {keyframe_dir}")
    print(f"渲染计划: {plan['start_frame']}-{plan['end_frame']} @ {plan['render_fps']}fps")
    return 0


def cmd_render(args):
    project = resolve_project(args.project)
    plan_path = project / "02_analysis" / "render_plan.json"
    if not plan_path.is_file():
        raise SystemExit("ERROR: 缺少渲染计划，请先运行 probe。")
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    blend = project / "03_blender" / "scene.blend"
    if not blend.is_file():
        raise SystemExit(f"ERROR: 缺少可编辑白模工程: {blend}；需先在 Blender 中搭建并保存。")
    if parse_resolution(plan["resolution"]) is None:
        raise SystemExit(f"ERROR: 分辨率格式无效: {plan['resolution']}")
    out_dir = project / "04_whitemodel" / "frames"
    rc = run_script("render_white_model.py", [
        str(blend), "--start", str(plan["start_frame"]),
        "--end", str(plan["end_frame"]), "--fps", str(plan["render_fps"]),
        "--res", plan["resolution"], "--white", "--out", str(out_dir),
    ])
    return rc


def cmd_encode(args):
    project = resolve_project(args.project)
    plan_path = project / "02_analysis" / "render_plan.json"
    if not plan_path.is_file():
        raise SystemExit("ERROR: 缺少渲染计划，请先运行 probe。")
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    frames_dir = project / "04_whitemodel" / "frames"
    expected = frame_count(plan["start_frame"], plan["end_frame"])
    actual = len(glob.glob(str(frames_dir / "frame_*.png")))
    if actual == 0:
        raise SystemExit(f"ERROR: 未找到 PNG 序列: {frames_dir}")
    if actual < expected:
        print(f"WARN: PNG 帧数 {actual} 少于计划 {expected}；只编码已有帧。")
    out = project / "04_whitemodel" / "white_model.mp4"
    return run_script("encode_mp4.py", [
        str(frames_dir), "--out", str(out), "--fps", str(plan["render_fps"]),
    ])


def gate_checks(project):
    """返回 (闸门列表, 是否全部通过)。每项为 (编号, 名称, 状态, 明细)。"""
    def has(*patterns):
        for pattern in patterns:
            if glob.glob(str(project / pattern)):
                return True
        return False

    plan_path = project / "02_analysis" / "render_plan.json"
    plan = {}
    if plan_path.is_file():
        try:
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            plan = {}

    gates = []
    gates.append(("G1", "输入就绪",
                  has("01_reference/reference.mp4", "01_reference/*"),
                  "参考视频已放入 01_reference"))
    gates.append(("G2", "分镜拆解完成",
                  (project / "02_analysis" / "shot-plan.md").is_file() and has("02_analysis/keyframes/*.png"),
                  "shot-plan.md 与关键帧同时存在"))
    gates.append(("G3", "白模工程完成",
                  has("03_blender/*.blend"),
                  "存在可编辑 .blend"))
    expected = 0
    actual = len(glob.glob(str(project / "04_whitemodel" / "frames" / "frame_*.png")))
    if plan:
        expected = frame_count(int(plan.get("start_frame", 1)), int(plan.get("end_frame", 0)))
    ok_render = actual > 0 and (expected == 0 or actual >= expected)
    gates.append(("G4", "白模渲染完整", ok_render,
                  f"PNG {actual} 帧 / 计划 {expected} 帧"))
    gates.append(("G5", "视频编码完成",
                  has("04_whitemodel/white_model.mp4"),
                  "存在 white_model.mp4"))

    def filled(relative_path):
        path = project / relative_path
        if not path.is_file():
            return False
        text = path.read_text(encoding="utf-8", errors="ignore")
        return "___" not in text

    report_files = (
        "05_reports/comparison.md",
        "05_reports/acceptance-report.md",
        "05_reports/prompts.md",
    )
    gates.append(("G6", "验收记录齐全",
                  all(filled(p) for p in report_files),
                  "对比、验收、提示词三份文档已填写且无占位符"))

    # G7/G8：场景几何解构与相机轨迹参数化。
    # 这两项是 v1 误判的根因：旧闸门只查文件存在，不查结构与相机是否被解构。
    scene_plan = project / "02_analysis" / "scene-geometry.json"
    has_scene = False
    if scene_plan.is_file():
        try:
            data = json.loads(scene_plan.read_text(encoding="utf-8"))
            has_scene = bool(data.get("primary_prop")) and bool(data.get("layout"))
        except (OSError, ValueError):
            has_scene = False
    gates.append(("G7", "场景几何解构完成", has_scene,
                  "scene-geometry.json 含主道具类别与相对布局"))

    cam_est = project / "02_analysis" / "camera_estimate.json"
    has_camera = False
    if cam_est.is_file():
        try:
            data = json.loads(cam_est.read_text(encoding="utf-8"))
            samples = data.get("samples") or []
            rolls = [s.get("roll_deg") for s in samples if s.get("roll_deg") is not None]
            has_camera = len(rolls) >= 5 and bool(data.get("hard_cut_candidates"))
        except (OSError, ValueError):
            has_camera = False
    gates.append(("G8", "相机轨迹参数化完成", has_camera,
                  "camera_estimate.json 含 roll 序列与硬切候选"))

    # G9：人物朝向与道具动作解构。
    # 这是 v3 遗留缺口：旧闸门不校验脸朝向与关键道具动作，导致朝向恒定、无瓶子也能全绿通过。
    anim_plan = project / "02_analysis" / "character-action.json"
    has_action = False
    if anim_plan.is_file():
        try:
            data = json.loads(anim_plan.read_text(encoding="utf-8"))
            yaw_keys = data.get("yaw_keys") or {}
            props = data.get("props") or []
            yaw_ok = all(
                isinstance(keys, list) and len(keys) >= 4
                and all(isinstance(k, list) and len(k) == 2 for k in keys)
                for keys in yaw_keys.values()
            ) and len(yaw_keys) >= 2
            prop_ok = any(
                isinstance(p, dict) and p.get("name") == "bottle"
                and len(p.get("keyframes") or []) >= 4
                for p in props
            )
            has_action = yaw_ok and prop_ok
        except (OSError, ValueError):
            has_action = False
    gates.append(("G9", "人物朝向与道具动作解构完成", has_action,
                  "character-action.json 含 ≥2 人 yaw 关键帧与瓶子动作关键帧"))

    # G10：画面级对齐。G1-G9 全部是"文件/参数是否存在"的形式化检查，
    # 没有任何一道比较"渲染画面"与"原片画面"，导致画面全不对齐仍可全绿通过。
    align_path = project / "05_reports" / "alignment.json"
    aligned = False
    align_detail = "缺少 alignment.json，未做画面级对齐度量"
    if align_path.is_file():
        try:
            data = json.loads(align_path.read_text(encoding="utf-8"))
            segs = data.get("segments") or []
            bad = [s.get("segment") for s in segs if not s.get("pass")]
            aligned = len(segs) >= 4 and bool(data.get("passed"))
            if aligned:
                align_detail = "四段亮度/清晰度/饱和度比均在容差内"
            else:
                align_detail = "未达标段落: " + ", ".join(bad) if bad else "alignment.json 数据不足"
        except (OSError, ValueError):
            align_detail = "alignment.json 无法解析"
    gates.append(("G10", "画面级对齐达标", aligned, align_detail))

    # G11：构图语义。G10 只覆盖亮度/清晰度/饱和度，无法拦截"统计达标但人物占屏、
    # 俯身、入画、左右次序仍错"。本闸门只读实测关键点，插值点不得参与判定。
    comp_path = project / "05_reports" / "composition.json"
    comp_ok = False
    comp_detail = "缺少 composition.json，未做构图语义度量"
    if comp_path.is_file():
        try:
            data = json.loads(comp_path.read_text(encoding="utf-8"))
            assessed = data.get("assessed_segments", 0)
            bad = [s.get("segment") for s in data.get("segments", [])
                   if s.get("status") == "ASSESSED" and not s.get("pass")]
            na = [s.get("segment") for s in data.get("segments", [])
                  if s.get("status") == "INSUFFICIENT_DATA"]
            comp_ok = bool(data.get("passed")) and assessed >= 3 and not bad
            if comp_ok:
                comp_detail = f"可判定 {assessed} 段全部通过" + (
                    "；数据不足段: " + ", ".join(na) if na else "")
            else:
                comp_detail = ("未达标段落: " + ", ".join(bad)) if bad else "构图语义数据不足"
        except (OSError, ValueError):
            comp_detail = "composition.json 无法解析"
    gates.append(("G11", "构图语义达标", comp_ok, comp_detail))

    # G12：逐帧保真（A 质感转绘、B 结构重标定、D3 逐帧深度3D、NAT Blender 原生
    # addon 工作流共用）。G10/G11 是针对已作废的 v5 几何重建路线；四条路线均从
    # 原片逐帧生成，验收核心是低频结构相关，证明没有改变构图/机位/动作。
    g12_ok = False
    g12_detail = "缺少转绘保真报告，未做 G12 校验"
    g12_files = sorted((project / "05_reports").glob("transfer_fidelity_*.json"))
    if g12_files:
        try:
            reports = [json.loads(p.read_text(encoding="utf-8")) for p in g12_files]
            g12_ok = len(reports) >= 2 and all(r.get("pass") for r in reports)
            bad = [f"{r.get('route', 'A')}/{r.get('mode')}"
                   for r in reports if not r.get("pass")]
            if g12_ok:
                parts = [f"{r.get('route', 'A')}/{r['mode']}:minStruct={r['min_structure_corr']}"
                         for r in reports]
                g12_detail = "转绘逐帧保真通过 (" + "; ".join(parts) + ")"
            else:
                g12_detail = "未达标转绘: " + ", ".join(bad) if bad else "转绘保真报告不足两路"
        except (OSError, ValueError):
            g12_detail = "转绘保真报告无法解析"
    gates.append(("G12", "转绘逐帧保真达标", g12_ok, g12_detail))
    return gates, all(g[2] for g in gates)


def cmd_analyze_camera(args):
    """调用 02_analysis/estimate_camera.py 生成相机参数估计。"""
    project = resolve_project(args.project)
    script = project / "02_analysis" / "estimate_camera.py"
    if not script.is_file():
        print("ERROR: 缺少 02_analysis/estimate_camera.py", file=sys.stderr)
        return 2
    result = subprocess.run([sys.executable, str(script)],
                            capture_output=True, text=True)
    if result.stdout:
        print(result.stdout, end="")
    if result.returncode != 0:
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        return result.returncode
    return 0


def cmd_measure_alignment(args):
    """调用 scripts/measure_alignment.py 生成画面级对齐报告。"""
    project = resolve_project(args.project)
    script = Path(__file__).resolve().parent / "scripts" / "measure_alignment.py"
    if not script.is_file():
        print("ERROR: 缺少 scripts/measure_alignment.py", file=sys.stderr)
        return 2
    ref = project / "01_reference" / "reference.mp4"
    render = Path(args.render)
    if not render.is_absolute():
        render = project / render
    out = project / "05_reports" / "alignment.json"
    result = subprocess.run(
        [sys.executable, str(script),
         "--reference", str(ref), "--render", str(render), "--out", str(out)],
        capture_output=True, text=True)
    if result.stdout:
        print(result.stdout, end="")
    if result.returncode not in (0, 1):
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        return result.returncode
    return result.returncode


def cmd_measure_composition(args):
    """调用 scripts/measure_composition.py 生成构图语义报告。"""
    project = resolve_project(args.project)
    script = ROOT / "scripts" / "measure_composition.py"
    if not script.is_file():
        print("ERROR: 缺少 scripts/measure_composition.py", file=sys.stderr)
        return 2
    ref_pose = Path(args.reference_pose)
    if not ref_pose.is_absolute():
        ref_pose = project / ref_pose
    out = project / "05_reports" / "composition.json"
    config = project / "02_analysis" / "composition-plan-v5.json"
    cmd = [sys.executable, str(script),
           "--reference-pose", str(ref_pose),
           "--out", str(out)]
    if args.render_projection:
        ren_proj = Path(args.render_projection)
        if not ren_proj.is_absolute():
            ren_proj = project / ren_proj
        cmd += ["--render-projection", str(ren_proj)]
    else:
        ren_pose = Path(args.render_pose)
        if not ren_pose.is_absolute():
            ren_pose = project / ren_pose
        cmd += ["--render-pose", str(ren_pose)]
    if config.is_file():
        cmd += ["--config", str(config)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.stdout:
        print(result.stdout, end="")
    if result.returncode not in (0, 1):
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        return result.returncode
    return result.returncode


def cmd_verify_transfer(args):
    """调用 scripts/verify_transfer.py 校验逐帧转绘保真（G12）。"""
    project = resolve_project(args.project)
    script = Path(__file__).resolve().parent / "scripts" / "verify_transfer.py"
    if not script.is_file():
        print("ERROR: 缺少 scripts/verify_transfer.py", file=sys.stderr)
        return 2
    ref = project / "01_reference" / "reference.mp4"
    render = Path(args.render)
    if not render.is_absolute():
        render = project / render
    out = project / "05_reports" / f"transfer_fidelity_{args.mode}.json"
    result = subprocess.run(
        [sys.executable, str(script), "--reference", str(ref), "--render", str(render),
         "--out", str(out), "--mode", args.mode, "--step", str(args.step)],
        capture_output=True, text=True)
    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    return result.returncode


def cmd_check(args):
    project = resolve_project(args.project)
    gates, passed = gate_checks(project)
    rows = []
    for code, name, ok, detail in gates:
        mark = "PASS" if ok else "FAIL"
        rows.append({"gate": code, "name": name, "status": mark, "detail": detail})
        print(f"[{mark}] {code} {name}: {detail}")
    report = project / "05_reports" / "gate-report.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    # 闸门作用域说明：G10/G11 属已作废的几何重建路线（v1–v5），其统计与构图
    # 判定被证明可凑数/循环论证；当前 A 路线（原片逐帧转绘）的还原验收以
    # G12 为准。写报告时显式声明，避免 PASS 被误读为"画面还原达标"。
    payload = {
        "project": project.name,
        "passed": passed,
        "acceptance_scope": {
            "active_route": "A-原片逐帧转绘 + B-逐帧逐像素结构重标定 + 深度3D-逐帧反投影白膜 + Blender-工程封装 + NAT-Blender原生addon全流程 + SEM-语义几何白模（参考样例风格，当前主交付）",
            "binding_gate": "G12",
            "note": "G10/G11 属已作废的几何重建路线（v1–v5），其 PASS 仅代表文件与参数齐全、内容统计进容差，不代表画面还原。A/B、深度3D、Blender 工程封装与 NAT 原生 addon 均从原片逐帧生成，还原验收以 G12 逐帧结构保真为准。NAT 路线的深度估计、网格构建、相机对齐、渲染与导出全部在 Blender 进程内完成（见 video_to_3dwhite_addon.py）。见 DEPRECATED-v5.md、transfer-report.md、transfer-b-report.md、depth3d-report.md、blender-whitemodel-report.md 与 native-workflow-guide.md。"
        },
        "gates": rows,
    }
    report.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"闸门报告: {report}")
    return 0 if passed else 1


def cmd_self_test(args):
    cases = [
        ("帧数换算", frames_from_duration(8.0, 24), 192),
        ("帧数换算-边界", frames_from_duration(8.02, 24), 192),
        ("帧数换算-非法", frames_from_duration(0, 24), 0),
        ("闭区间帧数", frame_count(1, 192), 192),
        ("闭区间帧数-倒序", frame_count(5, 3), 0),
        ("帧率换算", fps_from_ratio(30000, 1001), 29.97),
        ("帧率换算-零分母", fps_from_ratio(24, 0), 0.0),
        ("分辨率解析", parse_resolution("960X540"), (960, 540)),
        ("分辨率解析-非法", parse_resolution("960*540"), None),
        ("元数据校验", len(meta_issues({"duration": 0, "fps": 24, "width": 1920, "height": 1080})), 1),
        ("元数据校验-正常", len(meta_issues({"duration": 8, "fps": 24, "width": 1920, "height": 1080})), 0),
    ]
    failed = []
    for label, actual, expected in cases:
        if actual != expected:
            failed.append(f"{label}: 期望 {expected!r}, 实际 {actual!r}")
    if failed:
        for line in failed:
            print("FAIL " + line)
        return 1
    print(f"PASS {len(cases)} 项纯函数自检")
    return 0


def build_parser():
    ap = argparse.ArgumentParser(description="视频转白膜工作流编排器")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="创建项目骨架")
    p.add_argument("--name", required=True)
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("probe", help="探测视频并生成渲染计划")
    p.add_argument("--project")
    p.add_argument("--video", required=True)
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("render", help="渲染白模 PNG 序列")
    p.add_argument("--project")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("encode", help="编码白模 MP4")
    p.add_argument("--project")
    p.set_defaults(func=cmd_encode)

    p = sub.add_parser("analyze-camera", help="估计画面 roll 与硬切点")
    p.add_argument("--project")
    p.set_defaults(func=cmd_analyze_camera)

    p = sub.add_parser("measure-alignment", help="度量渲染画面与原片的对齐度")
    p.add_argument("--project")
    p.add_argument("--render", required=True, help="待校验成片，相对项目路径或绝对路径")
    p.set_defaults(func=cmd_measure_alignment)

    p = sub.add_parser("measure-composition", help="度量构图语义（G11）")
    p.add_argument("--project")
    p.add_argument("--reference-pose", default="02_analysis/pose_metrics.json",
                   help="原片姿态 JSON，相对项目路径或绝对路径")
    p.add_argument("--render-pose", help="渲染姿态 JSON，相对项目路径或绝对路径")
    p.add_argument("--render-projection",
                   help="Blender 投影构图 JSON；与 --render-pose 二选一，推荐用于合成场景")
    p.set_defaults(func=cmd_measure_composition)

    p = sub.add_parser("verify-transfer", help="校验逐帧转绘保真（G12）")
    p.add_argument("--project")
    p.add_argument("--mode", required=True, choices=["white", "stylized"])
    p.add_argument("--render", required=True,
                   help="转绘成片，相对项目路径或绝对路径")
    p.add_argument("--step", type=int, default=5, help="抽帧步长，默认 5")
    p.set_defaults(func=cmd_verify_transfer)

    p = sub.add_parser("check", help="逐闸门校验")
    p.add_argument("--project")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("self-test", help="纯函数自检")
    p.set_defaults(func=cmd_self_test)
    return ap


def main():
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
