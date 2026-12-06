#!/usr/bin/env python3
"""校验本次工作流交付物是否齐全。

用法:
    python3 scripts/validate_outputs.py <output_dir>

检查项（缺失则列明，关键项不全返回 1）:
    - shot-plan.md          镜头表
    - prompts.md            提示词包
    - acceptance-report.md  验收记录
    - *.blend               可编辑工程
    - 白模视频/序列         *.mp4 或 *.png（PNG 序列）

退出码: 0=齐全, 1=缺失关键项, 2=参数/目录错误。
"""
import glob
import os
import sys

REQUIRED = {
    "shot-plan.md": "镜头表",
    "prompts.md": "提示词包",
    "acceptance-report.md": "验收记录",
}


def main():
    if len(sys.argv) < 2:
        print("用法: validate_outputs.py <output_dir>")
        return 2
    d = sys.argv[1]
    if not os.path.isdir(d):
        print(f"ERROR: 目录不存在: {d}")
        return 2

    missing = []
    for f, label in REQUIRED.items():
        if not os.path.isfile(os.path.join(d, f)):
            missing.append(f"缺失 {label}: {f}")

    if not glob.glob(os.path.join(d, "**", "*.blend"), recursive=True):
        missing.append("缺失 可编辑 Blender 工程 (.blend)")
    has_media = (
        glob.glob(os.path.join(d, "**", "*.mp4"), recursive=True)
        or glob.glob(os.path.join(d, "**", "*.png"), recursive=True)
    )
    if not has_media:
        missing.append("缺失 白模视频/序列 (.mp4 或 PNG 序列)")

    if missing:
        print("x 交付物不完整:")
        for m in missing:
            print("  -", m)
        return 1
    print("v 交付物齐全:", d)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
