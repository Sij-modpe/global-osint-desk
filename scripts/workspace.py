#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""情报运行工作区状态机、跨期预警回填与报告一键拼装器 / Workspace State Machine & Assembler (`workspace.py`).

核心功能与实现原理 / Core Functionality & Implementation Principles:
1. 标准化运行目录初始化（`init`）/ Standardized Run Workspace Initialization:
   创建 `runs/osint-<YYYYMMDD>-<slug>/` 隔离目录，生成 `pir.json`（阶段 0 需求卡）、`ledger.json`（空台账）、
   `gaps.json`（结构性缺口记录）及 `evidence/`（原文快照存证仓），实现磁盘接力与多任务隔离。
   Initializes isolated run directories with `pir.json`, `ledger.json`, `gaps.json`, and `evidence/`.

2. 跨周期情报复利回填（`--prev`）/ Cross-Cycle Warning Indicator Compounding Backfill:
   自动扫描上一期运行目录中的 Markdown 报告/简报（解析「预警指标 / 指标与预警」Markdown 表格）或结构化
   `indicators.json`，提取上期设定的可观测指标、阈值与触发后果，生成本期 `backfill_indicators.json`
   并挂载至本期 `pir.json`，强制引导分析链路逐项回填“已出现 / 未出现 / 无数据”。
   Parses warning-indicator tables from the previous cycle's report/briefing to generate a
   mandatory backfill checklist for the new cycle.

3. 阶段流转前置产物门禁（`validate` / `gate`）/ Stage Prerequisite Gatekeeper:
   校验 `pir.json` 必填字段（决策问题、可证伪 PIR、EEI 清单、ISO 时间窗、地理范围、行为体、置信度门槛），
   并支持按阶段（Stage 1–5）硬性检查前置磁盘产物是否齐备，防止中弱模型跳过阶段 0 或阶段 3 早停写稿。
   Enforces schema completeness on `pir.json` and blocks stage transitions if prerequisite files are missing.

4. 占位符零误差高速拼装（`assemble`）/ Zero-Error Report Table Placeholder Assembler:
   将报告草稿中的 `{{ACH_MATRIX}}`、`{{APPENDIX_A}}`、`{{APPENDIX_BC}}`、`{{STRUCTURAL_GAPS}}`
   在毫秒级直接替换为由磁盘 JSON 渲染的标准 Markdown 表格，消除大模型重复输出长表导致的耗时与抄写失真。
   Injects deterministic Markdown tables rendered from validated JSON files into report drafts.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import ledger  # noqa: E402

CST = timezone(timedelta(hours=8))
SLUG_CLEAN_RE = re.compile(r"[^a-zA-Z0-9\u4e00-\u9fff_-]+")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


class WorkspaceValidationError(Exception):
    """工作区或 PIR 需求卡校验失败时抛出的结构化异常 / Structured workspace validation error."""

    def __init__(self, errors: List[str], warnings: Optional[List[str]] = None) -> None:
        self.errors = errors
        self.warnings = warnings or []
        super().__init__("\n".join(errors))


def slugify(text: str) -> str:
    cleaned = SLUG_CLEAN_RE.sub("-", (text or "run").strip()).strip("-").lower()
    return cleaned[:40] or "run"


def extract_indicators_from_markdown(md_text: str) -> List[Dict[str, str]]:
    """从上期 Markdown 报告或一页简报中解析「预警指标 / 指标与预警」表格，实现跨周期复利回填。
    Parse Markdown tables under '指标与预警' or '预警指标' headings from a previous report/briefing.

    解析原理 / Parsing Principle:
    定位二级标题含 `预警指标` 或 `指标与预警` 的章节，提取紧随其后的首个 Markdown 管道表，
    将表头按语义归一化映射为 `indicator`（指标）、`prev_status`（上期状态）、`threshold`（阈值）、
    `implication`（触发含义）与 `channel`（观测渠道），并为本期追加 `current_backfill_status: "待回填"`。
    """
    lines = md_text.splitlines()
    in_indicator_sec = False
    table_lines: List[str] = []

    for raw in lines:
        stripped = raw.strip()
        if stripped.startswith("##"):
            if in_indicator_sec and table_lines:
                break
            in_indicator_sec = ("预警指标" in stripped) or ("指标与预警" in stripped)
            continue

        if in_indicator_sec:
            if stripped.startswith("|") and stripped.endswith("|"):
                table_lines.append(stripped)
            elif table_lines and not stripped:
                break

    if len(table_lines) < 3:
        return []

    def split_row(row_str: str) -> List[str]:
        cells = [c.strip() for c in row_str.strip("|").split("|")]
        return cells

    headers = split_row(table_lines[0])
    results: List[Dict[str, str]] = []

    for r_str in table_lines[2:]:
        if re.match(r"^\|?[\s\-:|]+\|?$", r_str):
            continue
        cells = split_row(r_str)
        if not any(cells):
            continue
        row_map: Dict[str, str] = {}
        for idx, h in enumerate(headers):
            val = cells[idx] if idx < len(cells) else ""
            row_map[h] = val

        # 启发式列名对齐（兼容完整报告 6 列表与一页简报 4 列表）
        # Heuristic column mapping compatible with both 6-col report and 4-col briefing tables
        indicator_name = ""
        prev_state = ""
        threshold = ""
        implication = ""
        channel = ""
        ind_id = ""

        for k, v in row_map.items():
            if "编号" in k or k.upper() == "ID":
                ind_id = v.strip("* ")
            elif "指标" in k and not indicator_name:
                indicator_name = v
            elif "当前" in k or "状态" in k:
                prev_state = v.strip("* ")
            elif "阈值" in k:
                threshold = v
            elif "触发" in k or "变化" in k or "后果" in k:
                implication = v
            elif "渠道" in k or "来源" in k:
                channel = v

        if not indicator_name and cells:
            indicator_name = cells[0]

        if indicator_name and not indicator_name.startswith("<"):
            results.append(
                {
                    "id": ind_id or f"PREV-IND-{len(results) + 1:02d}",
                    "indicator": indicator_name,
                    "previous_status": prev_state or "未注明",
                    "threshold": threshold,
                    "trigger_implication": implication,
                    "observation_channel": channel,
                    "current_backfill_status": "待回填（请核查填：已出现 / 未出现 / 无数据）",
                    "current_evidence_id": "",
                }
            )
    return results


def extract_previous_indicators(prev_dir: Path) -> Tuple[List[Dict[str, str]], Optional[str]]:
    """从上期目录自动发现并提取预警指标清单（优先读 indicators.json，其次扫报告与简报 .md）。
    Discover and extract warning indicators from a previous run directory.
    """
    if not prev_dir.is_dir():
        raise FileNotFoundError(f"指定的上期运行目录不存在 / Previous run dir not found: {prev_dir}")

    json_candidate = prev_dir / "backfill_indicators.json"
    if not json_candidate.is_file():
        json_candidate = prev_dir / "indicators.json"
    if json_candidate.is_file():
        payload = json.loads(json_candidate.read_text(encoding="utf-8"))
        items = payload.get("indicators", payload) if isinstance(payload, dict) else payload
        if isinstance(items, list) and items:
            return items, str(json_candidate)

    # 扫描 Markdown 报告（优先完整评估报告 osint-*.md / report.md，其次 briefing*.md）
    md_files = sorted(prev_dir.glob("*.md"))
    md_files.sort(key=lambda p: (0 if "osint-" in p.name or "report" in p.name else 1, p.name))
    for md_p in md_files:
        if md_p.name.startswith("appendix"):
            continue
        extracted = extract_indicators_from_markdown(md_p.read_text(encoding="utf-8"))
        if extracted:
            return extracted, str(md_p)

    return [], None


def build_pir_skeleton(
    run_id: str,
    topic: str,
    hours: int = 168,
    inferred: bool = True,
    backfill_items: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """构建标准阶段 0 需求卡（pir.json）骨架 / Build Stage-0 PIR card JSON skeleton."""
    now = datetime.now(CST)
    start_dt = now - timedelta(hours=max(1, hours))
    return {
        "schema_version": "2.0",
        "run_id": run_id,
        "topic": topic,
        "inferred_notice": (
            "需求由委托方指令推断得出，请校正" if inferred else "需求经委托方明确确认"
        ),
        "decision_problem": f"围绕「{topic}」识别影响决策的关键态势变化、风险阈值与不确定性",
        "time_window": {
            "start": start_dt.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
            "end": now.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        },
        "geo_scope": {
            "included": ["待填写：明确纳入的地区/法域"],
            "excluded": ["待填写：明确排除的周边噪音议题"],
        },
        "pirs": [
            {
                "id": "PIR-1",
                "question": f"核查时间窗内「{topic}」是否发生经多源确认的核心事实变动",
                "eeis": [
                    "官方/多边机构一手公报或原始记录（T0）",
                    "至少两家独立专业媒体或智库的交叉核实（T1）",
                    "关键量化指标与上一基期的对比变化",
                ],
            }
        ],
        "actors": {
            "primary": ["待填写：核心当事行为体"],
            "secondary": ["待填写：次要相关方/监管与多边机构"],
            "excluded_noise": ["匿名无出处截图", "纯情绪化自媒体评论"],
        },
        "confidence_threshold": {
            "key_judgments": "核心判断须达到『可能（55–80%）』及以上并附显式反证条件；单源信息封顶 x2 归入待核栏"
        },
        "delivery": {
            "tier": "完整评估报告 + 一页简报 + HTML 渲染版 + 结构化台账",
            "channel": "本地交付包归档（未经用户确认严禁自动外发）",
        },
        "previous_indicators_backfill": backfill_items or [],
    }


def validate_pir_data(pir_data: Dict[str, Any]) -> List[str]:
    """强校验 pir.json 是否满足阶段 0 需求定义纪律（无 PIR 或含未拆解占位符则拦截）。
    Validate Stage-0 `pir.json` completeness and falsifiability rules.
    """
    errors: List[str] = []
    warnings: List[str] = []

    if not isinstance(pir_data, dict):
        raise WorkspaceValidationError(["pir.json 顶层必须为 JSON 对象 / Root must be a JSON object."])

    for top_key in (
        "run_id",
        "topic",
        "decision_problem",
        "time_window",
        "geo_scope",
        "pirs",
        "actors",
        "confidence_threshold",
        "delivery",
    ):
        val = pir_data.get(top_key)
        if val is None or (isinstance(val, str) and not val.strip()):
            errors.append(f"pir.json 缺少必填顶层字段 `{top_key}` / Missing required key `{top_key}`.")

    tw = pir_data.get("time_window") or {}
    start_s = str(tw.get("start", "")).strip()
    end_s = str(tw.get("end", "")).strip()
    if not ISO_DATE_RE.match(start_s) or not ISO_DATE_RE.match(end_s):
        errors.append(
            f"`time_window.start` ({start_s}) 与 `time_window.end` ({end_s}) 必须以 YYYY-MM-DD 开头"
        )
    elif start_s[:10] > end_s[:10]:
        errors.append(f"`time_window.start` ({start_s}) 不得晚于 `time_window.end` ({end_s})")

    geo = pir_data.get("geo_scope") or {}
    inc = geo.get("included") or []
    if not isinstance(inc, list) or not inc or any("待填写" in str(x) for x in inc):
        errors.append("`geo_scope.included` 未完成实质填写（不得保留“待填写”骨架占位符）")

    actors = pir_data.get("actors") or {}
    prim = actors.get("primary") or []
    if not isinstance(prim, list) or not prim or any("待填写" in str(x) for x in prim):
        errors.append("`actors.primary` 主要行为体清单未完成实质填写（不得保留“待填写”骨架占位符）")

    pirs = pir_data.get("pirs")
    if not isinstance(pirs, list) or len(pirs) == 0:
        errors.append("`pirs` 列表不能为空：必须定义至少 1 条（建议 3–5 条）可证伪的优先情报需求")
    else:
        seen_pids = set()
        for idx, item in enumerate(pirs):
            if not isinstance(item, dict):
                errors.append(f"pirs[{idx}] 必须为对象")
                continue
            pid = str(item.get("id", "")).strip()
            q = str(item.get("question", "")).strip()
            eeis = item.get("eeis") or []
            if not pid:
                errors.append(f"pirs[{idx}] 缺少 `id`（如 PIR-1）")
            elif pid in seen_pids:
                errors.append(f"PIR ID 重复：`{pid}`")
            seen_pids.add(pid)

            if not q or "待填写" in q:
                errors.append(f"[{pid or idx}] PIR `question` 为空或未替换模板占位词")
            elif q in ("评估局势走向", "分析最新情况"):
                errors.append(f"[{pid}] PIR 表述不可证伪（「{q}」），须改写为指向具体决策点的可检验命题")

            if not isinstance(eeis, list) or len(eeis) < 2:
                errors.append(f"[{pid or idx}] 每条 PIR 必须拆解出至少 2 个（建议 3–5 个）具体可查的 `eeis`")

    # 若存在跨期回填清单，提示尚未回填的条目
    backfill = pir_data.get("previous_indicators_backfill") or []
    pending_bf = [
        b.get("id", "?")
        for b in backfill
        if "待回填" in str(b.get("current_backfill_status", ""))
    ]
    if pending_bf:
        warnings.append(
            f"[BACKFILL_PENDING] 尚有 {len(pending_bf)} 项上期预警指标处于「待回填」状态：{', '.join(pending_bf)}"
        )

    if errors:
        raise WorkspaceValidationError(errors, warnings)
    return warnings


def check_stage_gate(run_dir: Path, target_stage: int) -> Tuple[bool, List[str]]:
    """检查进入指定阶段（1–5）前必须落盘并通过校验的前置磁盘产物。
    Enforce prerequisite disk-artifact gates before entering `target_stage` (1..5).
    """
    issues: List[str] = []
    pir_path = run_dir / "pir.json"
    ledger_path = run_dir / "ledger.json"
    ach_path = run_dir / "ach.json"

    if target_stage >= 1:
        if not pir_path.is_file():
            issues.append(f"[阻断] 进入阶段 {target_stage} 前必须先完成阶段 0 `pir.json`：{pir_path}")
        else:
            try:
                validate_pir_data(json.loads(pir_path.read_text(encoding="utf-8")))
            except WorkspaceValidationError as exc:
                issues.extend([f"[pir.json 违规] {e}" for e in exc.errors])

    if target_stage >= 3:
        if not ledger_path.is_file():
            issues.append(f"[阻断] 进入阶段 {target_stage} 前必须存在 `ledger.json`：{ledger_path}")
        else:
            ldata = json.loads(ledger_path.read_text(encoding="utf-8"))
            if not ldata.get("entries"):
                issues.append(f"[阻断] `ledger.json` 当前为空（0 条记录），不得跳过原文入账直接进入阶段 {target_stage}")
            else:
                try:
                    ledger.validate_and_enrich_ledger(ldata)
                except ledger.LedgerValidationError as exc:
                    issues.extend([f"[ledger.json 违规] {e}" for e in exc.errors])

    if target_stage >= 5:
        if not ach_path.is_file():
            issues.append(
                f"[阻断] 进入阶段 5 定稿前必须先完成阶段 4 竞争假设矩阵文件 `ach.json`：{ach_path}"
            )
        else:
            import ach_matrix  # 延迟导入保持模块松耦合 / Lazy import

            try:
                ach_data = json.loads(ach_path.read_text(encoding="utf-8"))
                ldata = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.is_file() else {"entries": []}
                ach_matrix.evaluate_ach(ach_data, ldata)
            except Exception as exc:
                issues.append(f"[ach.json 违规] {exc}")

    return len(issues) == 0, issues


def render_appendix_a_markdown(pir_data: Dict[str, Any]) -> str:
    """将 pir.json 渲染为标准附录 A（需求卡 + 跨期预警指标回填表）Markdown。
    Render `pir.json` into standardized Appendix A Markdown table.
    """
    def esc(v: Any) -> str:
        return str(v if v is not None else "").replace("|", "｜").replace("\n", " ").strip()

    tw = pir_data.get("time_window") or {}
    geo = pir_data.get("geo_scope") or {}
    actors = pir_data.get("actors") or {}
    conf = pir_data.get("confidence_threshold") or {}
    deliv = pir_data.get("delivery") or {}

    lines: List[str] = [
        "## 附录 A · 需求卡",
        "",
        "| 字段 | 内容 |",
        "|---|---|",
        f"| **运行编号** | `{esc(pir_data.get('run_id'))}`（{esc(pir_data.get('inferred_notice'))}） |",
        f"| **议题主题** | {esc(pir_data.get('topic'))} |",
        f"| **决策问题** | {esc(pir_data.get('decision_problem'))} |",
        f"| **时间窗口** | `{esc(tw.get('start'))}` 至 `{esc(tw.get('end'))}` |",
        f"| **地理边界** | **含**：{esc('；'.join(geo.get('included', [])))} ｜ **不含**：{esc('；'.join(geo.get('excluded', [])))} |",
        f"| **行为体清单** | **主要**：{esc('、'.join(actors.get('primary', [])))} ｜ **次要**：{esc('、'.join(actors.get('secondary', [])))} ｜ **排除噪声**：{esc('、'.join(actors.get('excluded_noise', [])))} |",
    ]

    for p in pir_data.get("pirs", []):
        pid = esc(p.get("id"))
        q = esc(p.get("question"))
        eeis = "；".join(esc(x) for x in p.get("eeis", []))
        lines.append(f"| **{pid}** | {q}<br>· **EEI**：{eeis} |")

    lines.append(f"| **置信度门槛** | {esc(conf.get('key_judgments', conf))} |")
    lines.append(f"| **交付形态** | {esc(deliv.get('tier', ''))}（通道：{esc(deliv.get('channel', ''))}） |")

    backfill = pir_data.get("previous_indicators_backfill") or []
    if backfill:
        lines.extend([
            "",
            "### 上期预警指标本期回填核查表",
            "",
            "| 指标编号 | 上期预警指标 | 触发阈值 | 上期状态 | 本期回填状态 | 支撑台账 ID |",
            "|---|---|---|---|---|---|",
        ])
        for b in backfill:
            lines.append(
                f"| {esc(b.get('id'))} | {esc(b.get('indicator'))} | {esc(b.get('threshold'))} | "
                f"{esc(b.get('previous_status'))} | **{esc(b.get('current_backfill_status'))}** | "
                f"{esc(b.get('current_evidence_id') or '—')} |"
            )

    return "\n".join(lines) + "\n"


def render_structural_gaps_markdown(gaps_data: Dict[str, Any]) -> str:
    """将 fetch_source.py 合规熔断记录的 gaps.json 渲染为结构性情报缺口清单。
    Render `gaps.json` recorded by `EXIT 20` compliance circuit-breakers into Markdown bullets.
    """
    items = gaps_data.get("blocked_sources", []) if isinstance(gaps_data, dict) else []
    if not items:
        return "- **受限站点熔断记录**：本期采集未触发付费墙或验证码熔断缺口。\n"
    lines = []
    for it in items:
        url = it.get("url", "")
        reason = it.get("reason", "访问控制限制")
        ts = it.get("recorded_at", "")
        pivot = it.get("pivot_suggestion", "已转向检索公开官方公报或通讯社通稿")
        lines.append(f"- **访问受限缺口**（{reason}，记录于 `{ts}`）：`{url}` —— 处置：{pivot}。")
    return "\n".join(lines) + "\n"


def assemble_report(
    draft_text: str,
    run_dir: Path,
) -> str:
    """将报告草稿中的标准占位符一键替换为由 pir.json / ach.json / ledger.json / gaps.json 渲染的精确表格。
    Replace `{{ACH_MATRIX}}`, `{{APPENDIX_A}}`, `{{APPENDIX_BC}}`, and `{{STRUCTURAL_GAPS}}`
    in `draft_text` using validated JSON artifacts in `run_dir`.
    """
    import ach_matrix  # 延迟导入 / Lazy import
    import config_loader

    output = draft_text
    pir_path = run_dir / "pir.json"
    ledger_path = run_dir / "ledger.json"
    ach_path = run_dir / "ach.json"
    gaps_path = run_dir / "gaps.json"

    ledger_data: Optional[Dict[str, Any]] = None
    if ("{{APPENDIX_BC}}" in output or "{{ACH_MATRIX}}" in output) and ledger_path.is_file():
        raw_ledger = ledger.load_ledger_file(ledger_path)
        wl = config_loader.load_whitelist()
        ledger_data, _ = ledger.validate_and_enrich_ledger(raw_ledger, whitelist_data=wl)

    if "{{ACH_MATRIX}}" in output:
        if not ach_path.is_file() or ledger_data is None:
            raise FileNotFoundError(
                f"草稿包含 {{{{ACH_MATRIX}}}} 占位符，但缺少 {ach_path} 或 {ledger_path}"
            )
        ach_data = json.loads(ach_path.read_text(encoding="utf-8"))
        ach_md = ach_matrix.render_ach_markdown(ach_data, ledger_data)
        output = output.replace("{{ACH_MATRIX}}", ach_md.strip())

    if "{{APPENDIX_A}}" in output:
        if not pir_path.is_file():
            raise FileNotFoundError(f"草稿包含 {{{{APPENDIX_A}}}} 占位符，但缺少 {pir_path}")
        pir_data = json.loads(pir_path.read_text(encoding="utf-8"))
        validate_pir_data(pir_data)
        app_a_md = render_appendix_a_markdown(pir_data)
        output = output.replace("{{APPENDIX_A}}", app_a_md.strip())

    if "{{APPENDIX_BC}}" in output:
        if ledger_data is None:
            raise FileNotFoundError(f"草稿包含 {{{{APPENDIX_BC}}}} 占位符，但缺少 {ledger_path}")
        app_bc_md = ledger.export_markdown_tables(ledger_data)
        output = output.replace("{{APPENDIX_BC}}", app_bc_md.strip())

    if "{{STRUCTURAL_GAPS}}" in output:
        gaps_data = (
            json.loads(gaps_path.read_text(encoding="utf-8"))
            if gaps_path.is_file()
            else {"blocked_sources": []}
        )
        output = output.replace(
            "{{STRUCTURAL_GAPS}}", render_structural_gaps_markdown(gaps_data).strip()
        )

    return output


def build_arg_parser(subparser: Optional[argparse.ArgumentParser] = None) -> argparse.ArgumentParser:
    ap = subparser or argparse.ArgumentParser(
        description="OSINT 工作区状态机、跨期预警回填与报告拼装器 / Workspace State Machine"
    )
    sub = ap.add_subparsers(dest="workspace_action", required=True)

    p_init = sub.add_parser("init", help="初始化新运行目录与 pir.json/ledger.json（支持 --prev 跨期预警回填）")
    p_init.add_argument("--topic", required=True, help="本期情报作业主题")
    p_init.add_argument("--slug", default="", help="目录英文缩写（默认由主题自动生成）")
    p_init.add_argument("--base-dir", default="runs", help="运行根目录（默认 runs/）")
    p_init.add_argument("--hours", type=int, default=168, help="默认回溯时间窗小时数（默认 168h 即 7 天）")
    p_init.add_argument("--prev", default="", help="上一期运行目录路径，用于自动抽取预警指标生成本期回填清单")
    p_init.add_argument("--confirmed", action="store_true", help="标记 PIR 已获委托方明确确认（非推断）")
    p_init.add_argument("--force", action="store_true", help="允许覆盖已存在的同名运行目录骨架")

    p_val = sub.add_parser("validate", help="校验 pir.json 需求卡必填项与阶段前置产物门禁")
    p_val.add_argument("--dir", required=True, help="运行目录路径")
    p_val.add_argument("--stage", type=int, choices=[0, 1, 2, 3, 4, 5], default=0, help="检查进入指定阶段的前置门禁")

    p_asm = sub.add_parser("assemble", help="将报告草稿中的占位符一键替换为 ACH 矩阵与附录 A/B/C 标准大表")
    p_asm.add_argument("draft", help="含占位符的报告草稿 Markdown 文件路径")
    p_asm.add_argument("--dir", default="", help="运行目录路径（默认取草稿所在目录）")
    p_asm.add_argument("-o", "--output", required=True, help="拼装后的正式报告输出路径")

    return ap


def run_cli(args: argparse.Namespace) -> int:
    action = args.workspace_action

    if action == "init":
        today = datetime.now(CST).strftime("%Y%m%d")
        slug = slugify(args.slug or args.topic)
        run_dir = Path(args.base_dir) / f"osint-{today}-{slug}"
        pir_path = run_dir / "pir.json"
        ledger_path = run_dir / "ledger.json"
        gaps_path = run_dir / "gaps.json"
        evidence_dir = run_dir / "evidence"

        if pir_path.exists() and not args.force:
            print(f"[错误] 运行目录已存在 pir.json（加 --force 可覆盖）：{pir_path}", file=sys.stderr)
            return 1

        backfill_items: List[Dict[str, str]] = []
        prev_source: Optional[str] = None
        if args.prev:
            backfill_items, prev_source = extract_previous_indicators(Path(args.prev))

        evidence_dir.mkdir(parents=True, exist_ok=True)
        run_id = f"OSINT-{today}-01"
        pir_payload = build_pir_skeleton(
            run_id=run_id,
            topic=args.topic,
            hours=args.hours,
            inferred=not args.confirmed,
            backfill_items=backfill_items,
        )
        pir_path.write_text(json.dumps(pir_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        if not ledger_path.exists() or args.force:
            ledger.save_ledger_file(
                ledger_path,
                {
                    "schema_version": "2.0",
                    "created_at": datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00"),
                    "entries": [],
                },
            )

        if not gaps_path.exists() or args.force:
            gaps_path.write_text(
                json.dumps({"schema_version": "1.0", "blocked_sources": []}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

        if backfill_items:
            bf_path = run_dir / "backfill_indicators.json"
            bf_path.write_text(
                json.dumps(
                    {"source": prev_source, "count": len(backfill_items), "indicators": backfill_items},
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

        summary = {
            "run_dir": str(run_dir),
            "pir_file": str(pir_path),
            "ledger_file": str(ledger_path),
            "gaps_file": str(gaps_path),
            "evidence_dir": str(evidence_dir),
            "backfilled_indicators_count": len(backfill_items),
            "backfilled_from": prev_source,
            "next_step": "请先完善 pir.json 中的地理边界、主要行为体及 3–5 条具体 PIR/EEI，然后运行 `osint.py workspace validate` 解锁采集阶段。",
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if action == "validate":
        run_dir = Path(args.dir)
        pir_path = run_dir / "pir.json"
        if not pir_path.is_file():
            print(f"[拦截] 缺少阶段 0 需求卡：{pir_path}", file=sys.stderr)
            return 1
        try:
            warnings = validate_pir_data(json.loads(pir_path.read_text(encoding="utf-8")))
        except WorkspaceValidationError as exc:
            for w in exc.warnings:
                print(f"[警告] {w}", file=sys.stderr)
            for err in exc.errors:
                print(f"[拦截] {err}", file=sys.stderr)
            return 1

        for w in warnings:
            print(f"[警告] {w}", file=sys.stderr)

        if args.stage > 0:
            passed, gate_issues = check_stage_gate(run_dir, args.stage)
            if not passed:
                for gi in gate_issues:
                    print(gi, file=sys.stderr)
                return 1

        print(f"[通过] 工作区与阶段 {args.stage} 前置产物校验合格：{run_dir}")
        return 0

    if action == "assemble":
        draft_path = Path(args.draft)
        if not draft_path.is_file():
            print(f"[错误] 草稿文件不存在：{draft_path}", file=sys.stderr)
            return 2
        run_dir = Path(args.dir) if args.dir else draft_path.parent
        try:
            assembled = assemble_report(draft_path.read_text(encoding="utf-8"), run_dir=run_dir)
        except (FileNotFoundError, WorkspaceValidationError, ledger.LedgerValidationError, ValueError) as exc:
            print(f"[拦截] 报告拼装失败：{exc}", file=sys.stderr)
            return 1

        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(assembled, encoding="utf-8")
        print(f"[完成] 已自动注入矩阵与附录表格生成定稿：{out_path}（{len(assembled)} 字符）")
        return 0

    return 2


def main(argv: Optional[List[str]] = None) -> int:
    ap = build_arg_parser()
    args = ap.parse_args(argv)
    return run_cli(args)


if __name__ == "__main__":
    sys.exit(main())
