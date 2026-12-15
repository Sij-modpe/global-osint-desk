#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""`global-osint-desk` 跨宿主统一单入口 CLI 调度器 / Unified Single-Entry CLI Dispatcher (`osint.py`).

设计意图与架构原理 / Design Intent & Architectural Principle:
- 面向异构 Agent 降低工具记忆负担：Agent 只需记住唯一入口 `python scripts/osint.py <subcommand>`，
  即可调用全链路确定性工具（台账图计算、报告硬门禁、线索雷达、HTML 渲染、外部配置自检等）。
  Minimizes cognitive & prompt overhead across heterogeneous LLM agents by exposing a single
  unified CLI entry point while keeping underlying modules decoupled and unit-testable.
- 零第三方依赖：100% 基于 Python 3 标准库 `argparse` 子解析器组合（Subparser Composition），
  核心模块（`ledger`、`lint`、`config-check`）进程内直调零子进程开销，遗留独立脚本平滑透传桥接。
  100% Python 3 stdlib using `argparse` subparser composition with in-process dispatch for
  core engines and passthrough forwarding for standalone scripts.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import config_loader  # noqa: E402
import ledger  # noqa: E402
import lint_report  # noqa: E402


def _run_config_check(args: argparse.Namespace) -> int:
    """运行三级外部配置与白名单无敏自检（只报告键是否存在，绝不输出任何密钥明文）。
    Run non-secret 3-tier configuration & whitelist diagnostics.
    """
    cfg_meta = config_loader.load_osint_config(explicit_path=args.env_file or None)
    try:
        wl_data = config_loader.load_whitelist(explicit_path=args.whitelist or None)
        wl_error = None
    except Exception as exc:
        wl_data = {"sources": [], "_resolved_path": None}
        wl_error = f"{type(exc).__name__}: {exc}"

    watched_keys = (
        "OSINT_PROXY",
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "OSINT_WHITELIST_FILE",
        "OSINT_SMTP_HOST",
        "OSINT_SMTP_PORT",
        "OSINT_SMTP_SECURITY",
        "OSINT_SMTP_USER",
        "OSINT_SMTP_PASS",
        "OSINT_WEBHOOK_TYPE",
        "OSINT_WEBHOOK_URL",
    )
    key_status = {k: ("SET" if os.environ.get(k, "").strip() else "UNSET") for k in watched_keys}
    report = {
        "config_env": cfg_meta,
        "whitelist": {
            "resolved_path": wl_data.get("_resolved_path"),
            "source_count": len(wl_data.get("sources", [])),
            "error": wl_error,
        },
        "environment_keys": key_status,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if wl_error else 0


def _forward_to_script(script_name: str, extra_args: List[str]) -> int:
    """透传参数调用独立辅助脚本（兼容原版前端线索扫描与邮件渲染脚本）。
    Forward remaining CLI arguments to a standalone helper script in `scripts/`.
    """
    script_path = SCRIPT_DIR / script_name
    if not script_path.is_file():
        print(f"[错误] 脚本模块不存在：{script_path}", file=sys.stderr)
        return 2
    cmd = [sys.executable, str(script_path)] + extra_args
    proc = subprocess.run(cmd)
    return proc.returncode


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="osint.py",
        description="global-osint-desk 跨宿主确定性情报作业工具链 / Universal OSINT Deterministic CLI",
    )
    sub = ap.add_subparsers(dest="subcommand", required=True)

    # 1. M1 核心铁笼：事件与信源台账引擎 / Event & Source Citation Graph Ledger
    p_ledger = sub.add_parser(
        "ledger",
        help="管理 15 字段事件台账、引用有向图独立源归并、x1 评级校验与 PIR 缺口导航",
    )
    ledger.build_arg_parser(p_ledger)

    # 2. M1 核心铁笼：定稿硬门禁 Linter / Report & Briefing Quality Gate Linter
    p_lint = sub.add_parser(
        "lint",
        help="定稿交付前硬性质量门禁（违禁词、双轴评级覆盖率、ICD 203、反证条件与四层隔离检查）",
    )
    lint_report.build_arg_parser(p_lint)

    # 3. 跨宿主三级配置与白名单状态自检 / Config & Whitelist Diagnostics
    p_cfg = sub.add_parser(
        "config-check",
        help="检查三级外部 config.env 与 whitelist.json 解析状态（不回显密钥明文）",
    )
    p_cfg.add_argument("--env-file", default="", help="可选显式 config.env 路径")
    p_cfg.add_argument("--whitelist", default="", help="可选显式 whitelist.json 路径")

    # 4. 桥接已有前端扫描与末端构建脚本（所有附加参数原样透传）
    for alias, script_file, desc in (
        ("gdelt", "gdelt_scan.py", "运行 GDELT 多语种全景线索扫描（线索层，非证据层）"),
        ("rss", "rss_scan.py", "运行多源 RSS/Atom 线索扫描与标题去重"),
        ("render-html", "build_briefing.py", "将一页简报 Markdown 渲染为内联 CSS 邮件 HTML"),
        ("smtp-send", "send_briefing.py", "经标准 SMTP 发送简报（支持 --dry-run）"),
        ("attach-payload", "attach_payload.py", "生成内联附件 Base64 + SHA1 JSON 载荷"),
    ):
        p_bridge = sub.add_parser(alias, help=desc, add_help=False)
        p_bridge.set_defaults(_bridge_script=script_file)

    return ap


def main(argv: Optional[List[str]] = None) -> int:
    ap = build_parser()
    # 先探测是否为桥接子命令，若命中则将子命令后的全部标志原样透传（无需额外加 `--`）
    # Detect bridge subcommands early so arbitrary downstream `--flags` pass through cleanly
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    bridge_map = {
        "gdelt": "gdelt_scan.py",
        "rss": "rss_scan.py",
        "render-html": "build_briefing.py",
        "smtp-send": "send_briefing.py",
        "attach-payload": "attach_payload.py",
    }
    if raw_argv and raw_argv[0] in bridge_map:
        forwarded = raw_argv[1:]
        if forwarded and forwarded[0] == "--":
            forwarded = forwarded[1:]
        return _forward_to_script(bridge_map[raw_argv[0]], forwarded)

    args = ap.parse_args(raw_argv)

    if args.subcommand == "ledger":
        try:
            return ledger.run_cli(args)
        except (FileNotFoundError, json.JSONDecodeError, ValueError) as exc:
            print(f"[错误] {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1

    if args.subcommand == "lint":
        return lint_report.run_cli(args)

    if args.subcommand == "config-check":
        return _run_config_check(args)

    bridge_target = getattr(args, "_bridge_script", None)
    if bridge_target:
        forwarded = list(args.bridge_args or [])
        if forwarded and forwarded[0] == "--":
            forwarded = forwarded[1:]
        return _forward_to_script(bridge_target, forwarded)

    return 2


if __name__ == "__main__":
    sys.exit(main())
