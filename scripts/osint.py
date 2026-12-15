#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""`global-osint-desk` 跨运行环境统一单入口 CLI 调度器 / Cross-Runtime Single-Entry CLI (`osint.py`).

设计意图与架构原理 / Design Intent & Architectural Principle:
- 面向异构 Agent 运行环境降低调用复杂度：统一提供 `python scripts/osint.py <subcommand>` 单一入口，
  串联阶段 0（`workspace`）、阶段 2（`gdelt`/`rss`/`fetch`）、阶段 3（`ledger`）、阶段 4（`ach`）
  与阶段 5（`lint`/`render-html`/`smtp-send`）全链路确定性程序工具。
  Exposes a single unified CLI entry point across heterogeneous Agent Runtimes while keeping
  every underlying Python 3 stdlib module independently importable and unit-testable.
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

import ach_matrix  # noqa: E402
import config_loader  # noqa: E402
import fetch_source  # noqa: E402
import geoint  # noqa: E402
import ledger  # noqa: E402
import lint_report  # noqa: E402
import workspace  # noqa: E402


def _run_config_check(args: argparse.Namespace) -> int:
    """运行三级外部配置、抓取引擎状态与白名单无敏自检（绝不回显密钥明文）。
    Run non-secret diagnostics for 3-tier config, built-in fetch engine, proxy, and whitelist.
    """
    cfg_meta = config_loader.load_osint_config(explicit_path=args.env_file or None)
    try:
        wl_data = config_loader.load_whitelist(explicit_path=args.whitelist or None)
        wl_error = None
    except Exception as exc:
        wl_data = {"sources": [], "_resolved_path": None}
        wl_error = f"{type(exc).__name__}: {exc}"

    print(
        f"[抓取引擎] 当前模式：{fetch_source.ENGINE_DISPLAY_NAME}"
        "（已就绪 ｜ 静态清洗转 Markdown + 发布日校验 + SHA256 存证）",
        file=sys.stderr,
    )

    watched_keys = (
        "OSINT_PROXY",
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "OSINT_WHITELIST_FILE",
        "OSINT_RSS_FEEDS_FILE",
        "OSINT_SMTP_HOST",
        "OSINT_SMTP_PORT",
        "OSINT_SMTP_SECURITY",
        "OSINT_SMTP_USER",
        "OSINT_SMTP_PASS",
        "OSINT_WEBHOOK_TYPE",
        "OSINT_WEBHOOK_URL",
    )
    key_status = {k: ("SET" if os.environ.get(k, "").strip() else "UNSET") for k in watched_keys}
    proxies = config_loader.resolve_proxy_map()
    report = {
        "fetch_engine": {
            "mode": fetch_source.ENGINE_DISPLAY_NAME,
            "ready": True,
            "proxy_active": bool(proxies),
        },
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
    """透传参数调用独立脚本模块 / Forward CLI arguments to a standalone helper script."""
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
        description="global-osint-desk 跨运行环境确定性情报作业工具链 / Universal OSINT Deterministic CLI",
    )
    sub = ap.add_subparsers(dest="subcommand", required=True)

    # 阶段 0 & 5 拼装：工作区状态机与跨期指标回填 / Workspace State Machine & Assembler
    p_ws = sub.add_parser(
        "workspace",
        help="初始化运行工作区、自动回填上期预警指标、校验阶段门禁及一键拼装报告大表",
    )
    workspace.build_arg_parser(p_ws)

    # 阶段 2 中段：内置轻量原文抓取与三态分流 / Built-in Lightweight Fetcher (0 / 10 / 20)
    p_fetch = sub.add_parser(
        "fetch",
        help="内置轻量引擎抓取原文、提纯 Markdown、防旧闻校验、SHA256 存证与 0/10/20 三态路由",
    )
    fetch_source.build_arg_parser(p_fetch)

    # 阶段 2 & 3：事件与信源台账引擎 / Event & Source Citation Graph Ledger
    p_ledger = sub.add_parser(
        "ledger",
        help="管理 15 字段事件台账、引用有向图独立源归并、x1 评级校验与 PIR 缺口导航",
    )
    ledger.build_arg_parser(p_ledger)

    # 阶段 3 专项核验：地理空间与时空物理核验引擎 / Spatiotemporal & Geolocation Engine
    p_geo = sub.add_parser(
        "geoint",
        help="地理与时间物理核验（太阳阴影几何、EXIF 取证、Overpass 地物拓扑搜点、历史气象与交互复核地图）",
    )
    geoint.build_arg_parser(p_geo)

    # 阶段 4：ACH 竞争假设加权证伪矩阵 / ACH Competing Hypotheses Matrix
    p_ach = sub.add_parser(
        "ach",
        help="计算 ACH 竞争假设双行加权证伪得分、筛查零诊断力证据并渲染标准矩阵表",
    )
    ach_matrix.build_arg_parser(p_ach)

    # 阶段 5 门禁：定稿硬门禁 Linter / Report & Briefing Quality Gate Linter
    p_lint = sub.add_parser(
        "lint",
        help="定稿交付前硬性质量门禁（违禁词、双轴评级覆盖率、ICD 203、反证条件与四层隔离检查）",
    )
    lint_report.build_arg_parser(p_lint)

    # 配置与引擎无敏自检 / Config & Engine Diagnostics
    p_cfg = sub.add_parser(
        "config-check",
        help="检查内置轻量引擎、代理配置、外部 config.env 与 whitelist.json 状态",
    )
    p_cfg.add_argument("--env-file", default="", help="可选显式 config.env 路径")
    p_cfg.add_argument("--whitelist", default="", help="可选显式 whitelist.json 路径")

    # 桥接前端线索雷达与邮件渲染脚本
    for alias, script_file, desc in (
        ("gdelt", "gdelt_scan.py", "运行 GDELT 多语种全景线索扫描（支持代理，线索层非证据层）"),
        ("rss", "rss_scan.py", "运行多源 RSS/Atom 线索扫描与标题去重（支持代理与自定义源合并）"),
        ("render-html", "build_briefing.py", "将一页简报 Markdown 渲染为内联 CSS 邮件 HTML"),
        ("smtp-send", "send_briefing.py", "经标准 SMTP 发送简报（支持 --dry-run）"),
        ("attach-payload", "attach_payload.py", "生成内联附件 Base64 + SHA1 JSON 载荷"),
    ):
        p_bridge = sub.add_parser(alias, help=desc, add_help=False)
        p_bridge.set_defaults(_bridge_script=script_file)

    return ap


def main(argv: Optional[List[str]] = None) -> int:
    ap = build_parser()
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

    try:
        if args.subcommand == "workspace":
            return workspace.run_cli(args)
        if args.subcommand == "fetch":
            return fetch_source.run_cli(args)
        if args.subcommand == "ledger":
            return ledger.run_cli(args)
        if args.subcommand == "geoint":
            return geoint.run_cli(args)
        if args.subcommand == "ach":
            return ach_matrix.run_cli(args)
        if args.subcommand == "lint":
            return lint_report.run_cli(args)
        if args.subcommand == "config-check":
            return _run_config_check(args)
    except (FileNotFoundError, json.JSONDecodeError, ValueError) as exc:
        print(f"[错误] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
