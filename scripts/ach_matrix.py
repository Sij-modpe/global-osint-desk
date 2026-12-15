#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""阶段 4 ACH 竞争假设矩阵加权证伪与诊断力筛查引擎 / ACH Weighted Falsification Engine (`ach_matrix.py`).

核心方法论与算法原理 / Core Methodology & Algorithmic Principles:
1. Heuer 证伪主义原则 / Heuer's Falsification Principle:
   竞争假设分析（ACH）的核心不是找“支持证据最多”的假设（易陷证实偏差），而是找“被不一致证据证伪最少”的假设。
   因此，`C`（一致）与 `N`（中性）不计正分，仅对 `I`（不一致）与 `II`（强不一致/硬否决）累加证伪惩罚分。
   ACH selects the least-falsified hypothesis rather than the most-confirmed one: `C` and `N`
   contribute 0 penalty, whereas `I` and `II` accumulate falsification penalties.

2. 双轴评级联动加权（防“多条弱传闻淹没一条 T0 铁证”）/ Admiralty Dual-Axis Penalty Weighting:
   每条证据由 `ledger.json` 中已核定的 `(source_reliability, info_credibility)` 自动映射基础权重 `W`：
   - 例如 `A1 -> 2.00`、`B1 -> 1.50`、`A2 -> 1.40`、`B2 -> 1.00`、`C3 -> 0.40`、`C4 -> 0.15`。
   - 单元格惩罚：`I`（不一致）记 `1.0 * W`；`II`（强不一致）记 `2.0 * W`。
   表格底部同步输出**「不一致计数（原始条数）」**与**「加权证伪得分（越低越优）」**双行汇总。
   Automatically derives evidence weight `W` from validated Admiralty ratings in `ledger.json`
   and outputs both raw inconsistency counts and weighted falsification scores.

3. 零诊断力证据自动筛查 / Zero-Diagnosticity Evidence Screening:
   若某条证据对所有假设均为 `C`/`N`（无法证伪任何假设）或对所有假设取值完全相同，则其区分度（Diagnosticity）
   为零，引擎自动标记并提示分析者勿受其新闻热度干扰。
   Highlights evidence rows that fail to discriminate among competing hypotheses.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import ledger  # noqa: E402

# 单元格标准取值归一化映射 / Cell notation normalization map
CELL_NORMALIZATION = {
    "C": "C",
    "CONSISTENT": "C",
    "一致": "C",
    "I": "I",
    "INCONSISTENT": "I",
    "不一致": "I",
    "II": "II",
    "STRONGLY_INCONSISTENT": "II",
    "强不一致": "II",
    "N": "N",
    "NA": "N",
    "NEUTRAL": "N",
    "中性": "N",
}

CELL_DISPLAY = {
    "C": "一致 (C)",
    "I": "**不一致 (I)**",
    "II": "**强不一致 (II)**",
    "N": "中性 (N)",
}

RELIABILITY_FACTOR = {
    "A": 2.0,
    "B": 1.5,
    "C": 1.0,
    "D": 0.6,
    "E": 0.3,
    "F": 0.3,
}

CREDIBILITY_FACTOR = {
    "1": 1.0,
    "2": 0.67,  # 使 B2 恰好约等于 1.00 (1.5 * 0.67 = 1.005 -> 1.00)
    "3": 0.4,
    "4": 0.15,
    "5": 0.1,
}


class ACHValidationError(Exception):
    """ACH 矩阵违反结构化分析纪律时抛出的异常 / Raised when ACH inputs violate SAT rules."""

    def __init__(self, errors: List[str]) -> None:
        self.errors = errors
        super().__init__("\n".join(errors))


def compute_evidence_weight(reliability: str, credibility: str) -> float:
    """根据 Admiralty 双轴评级计算确定性证伪基础权重 W。
    Compute deterministic falsification base weight `W` from Admiralty `[A-F][1-5]` rating.
    """
    r_fac = RELIABILITY_FACTOR.get(reliability.upper(), 0.3)
    c_fac = CREDIBILITY_FACTOR.get(str(credibility), 0.1)
    # B2 特殊取整为标准基准 1.00，便于人工直观心算核对
    if reliability.upper() == "B" and str(credibility) == "2":
        return 1.00
    return round(r_fac * c_fac, 2)


def evaluate_ach(
    ach_data: Dict[str, Any],
    ledger_data: Dict[str, Any],
) -> Dict[str, Any]:
    """联合 ledger.json 强校验 ach.json 并计算各假设原始不一致条数、加权证伪分与证据诊断力。
    Cross-validate `ach.json` against `ledger.json`, compute dual falsification metrics,
    rank competing hypotheses, and identify zero-diagnosticity evidence rows.
    """
    if not isinstance(ach_data, dict):
        raise ACHValidationError(["ach.json 顶层必须为 JSON 对象 / Root must be a JSON object."])

    errors: List[str] = []
    hypotheses = ach_data.get("hypotheses")
    if not isinstance(hypotheses, list) or len(hypotheses) < 3:
        errors.append(
            "ACH 硬性门槛：必须列出至少 3 个互斥竞争假设（含兜底替代解释），当前数量不足 3 个 / "
            "ACH requires >= 3 mutually exclusive hypotheses."
        )

    matrix = ach_data.get("matrix")
    if not isinstance(matrix, dict) or len(matrix) == 0:
        errors.append("ACH `matrix` 不能为空：必须关联至少 1 条来自 ledger.json 的证据 / Empty `matrix`.")

    if errors:
        raise ACHValidationError(errors)

    hyp_ids: List[str] = []
    hyp_meta: Dict[str, Dict[str, str]] = {}
    for idx, h in enumerate(hypotheses):
        if not isinstance(h, dict) or not str(h.get("id", "")).strip():
            errors.append(f"hypotheses[{idx}] 缺少有效 `id`（如 H1）")
            continue
        hid = str(h["id"]).strip()
        if hid in hyp_meta:
            errors.append(f"假设 ID 重复：`{hid}`")
            continue
        title = str(h.get("title") or h.get("name") or hid).strip()
        hyp_ids.append(hid)
        hyp_meta[hid] = {
            "id": hid,
            "title": title,
            "description": str(h.get("description", "")).strip(),
        }

    ledger_entries = {
        str(e.get("id")).strip(): e
        for e in (ledger_data.get("entries") or [])
        if isinstance(e, dict) and e.get("id")
    }

    normalized_rows: List[Dict[str, Any]] = []
    zero_diagnostic_ids: List[str] = []

    raw_inconsistency_counts: Dict[str, int] = {hid: 0 for hid in hyp_ids}
    weighted_penalties: Dict[str, float] = {hid: 0.0 for hid in hyp_ids}

    for eid, cell_map in matrix.items():
        eid_str = str(eid).strip()
        if eid_str not in ledger_entries:
            errors.append(
                f"矩阵引用的证据 ID `{eid_str}` 不存在于当前 ledger.json 中（严禁脱离台账凭空编造判据）"
            )
            continue

        l_entry = ledger_entries[eid_str]
        rel = str(l_entry.get("source_reliability", "")).strip().upper()
        cred = str(l_entry.get("info_credibility", "")).strip()
        if cred == "6":
            errors.append(
                f"证据 `{eid_str}` 的信息评级为 `{rel}6`（无法判断）：按 doctrine 铁律，任何 x6 条目严禁进入 ACH 矩阵充当判据！"
            )
            continue

        if not isinstance(cell_map, dict):
            errors.append(f"证据 `{eid_str}` 的评估行必须为映射各假设 ID 的对象")
            continue

        weight = compute_evidence_weight(rel, cred)
        row_cells: Dict[str, str] = {}
        for hid in hyp_ids:
            raw_cell = str(cell_map.get(hid, "")).strip().upper()
            norm_cell = CELL_NORMALIZATION.get(raw_cell)
            if not norm_cell:
                errors.append(
                    f"证据 `{eid_str}` 对假设 `{hid}` 的判定值 `{cell_map.get(hid)}` 非法，"
                    "仅允许 C（一致）/ I（不一致）/ II（强不一致）/ N（中性）"
                )
                continue
            row_cells[hid] = norm_cell

            if norm_cell == "I":
                raw_inconsistency_counts[hid] += 1
                weighted_penalties[hid] = round(weighted_penalties[hid] + weight, 2)
            elif norm_cell == "II":
                raw_inconsistency_counts[hid] += 1
                weighted_penalties[hid] = round(weighted_penalties[hid] + 2.0 * weight, 2)

        if len(row_cells) == len(hyp_ids):
            distinct_vals = set(row_cells.values())
            has_falsifying = any(v in {"I", "II"} for v in distinct_vals)
            # 若一行全为 C/N（不否定任何假设），或所有假设得分完全相同，则无区分诊断力
            is_diagnostic = has_falsifying and (len(distinct_vals) > 1)
            if not is_diagnostic:
                zero_diagnostic_ids.append(eid_str)

            desc_short = str(l_entry.get("description", "")).strip()
            if len(desc_short) > 42:
                desc_short = desc_short[:42] + "…"

            normalized_rows.append(
                {
                    "evidence_id": eid_str,
                    "rating": f"{rel}{cred}",
                    "weight": weight,
                    "summary": desc_short,
                    "cells": row_cells,
                    "is_diagnostic": is_diagnostic,
                }
            )

    if errors:
        raise ACHValidationError(errors)

    # 排序：加权证伪得分最低者最优；加权分相同时按原始不一致条数少者优先
    # Rank ascending by (weighted_penalty, raw_inconsistency_count, hypothesis_id)
    ranking = sorted(
        hyp_ids,
        key=lambda h: (weighted_penalties[h], raw_inconsistency_counts[h], h),
    )
    leading_id = ranking[0]

    scores_summary = {
        hid: {
            "title": hyp_meta[hid]["title"],
            "raw_inconsistencies": raw_inconsistency_counts[hid],
            "weighted_falsification_score": round(weighted_penalties[hid], 2),
            "rank": ranking.index(hid) + 1,
        }
        for hid in hyp_ids
    }

    return {
        "question": str(ach_data.get("question", "")).strip(),
        "hypotheses": [hyp_meta[h] for h in hyp_ids],
        "rows": normalized_rows,
        "scores": scores_summary,
        "ranking": ranking,
        "leading_hypothesis": leading_id,
        "zero_diagnostic_evidence": zero_diagnostic_ids,
    }


def render_ach_markdown(ach_data: Dict[str, Any], ledger_data: Dict[str, Any]) -> str:
    """渲染带双行证伪计分（原始条数 + 评级加权分）与零诊断力筛查提示的标准 Markdown ACH 矩阵表。
    Render standardized Markdown ACH matrix with dual-row falsification summary and diagnosticity notes.
    """
    res = evaluate_ach(ach_data, ledger_data)
    hyps = res["hypotheses"]
    hyp_ids = [h["id"] for h in hyps]
    leading = res["leading_hypothesis"]

    def esc(s: str) -> str:
        return s.replace("|", "｜").replace("\n", " ").strip()

    lines: List[str] = []
    if res["question"]:
        lines.append(f"**核心研判问题**：{esc(res['question'])}")
        lines.append("")

    header_cols = ["台账证据（双轴评级／权重） \\ 竞争假设"]
    for h in hyps:
        label = f"{h['id']}：{esc(h['title'])}" if h["title"] != h["id"] else h["id"]
        header_cols.append(label)
    header_cols.append("诊断力")

    lines.append("| " + " | ".join(header_cols) + " |")
    lines.append("|" + "|".join(["---"] * len(header_cols)) + "|")

    for row in res["rows"]:
        e_col = f"`{row['evidence_id']}` {esc(row['summary'])}（**{row['rating']}**，w={row['weight']:.2f}）"
        c_cols = [CELL_DISPLAY[row["cells"][hid]] for hid in hyp_ids]
        diag_col = "有效区分" if row["is_diagnostic"] else "⚠️ 零诊断力"
        lines.append("| " + " | ".join([e_col] + c_cols + [diag_col]) + " |")

    # 底部双行计分：第一行原始条数，第二行加权证伪分
    raw_row = ["**不一致计数（原始条数）**"]
    weighted_row = ["**加权证伪得分（越低越优）**"]
    for hid in hyp_ids:
        sc = res["scores"][hid]
        raw_row.append(f"**{sc['raw_inconsistencies']} 条**")
        w_str = f"{sc['weighted_falsification_score']:.2f} 分"
        if hid == leading:
            weighted_row.append(f"**{w_str}（最优选）**")
        else:
            weighted_row.append(f"**{w_str}**")
    raw_row.append("—")
    weighted_row.append("—")

    lines.append("| " + " | ".join(raw_row) + " |")
    lines.append("| " + " | ".join(weighted_row) + " |")

    if res["zero_diagnostic_evidence"]:
        zd = "、".join(f"`{x}`" for x in res["zero_diagnostic_evidence"])
        lines.extend([
            "",
            f"> **诊断力筛查提示**：证据 {zd} 对各竞争假设均无证伪区分力（零诊断力），虽具背景参考价值，但不得作为择定主假设的依据。",
        ])

    return "\n".join(lines) + "\n"


def build_arg_parser(subparser: Optional[argparse.ArgumentParser] = None) -> argparse.ArgumentParser:
    ap = subparser or argparse.ArgumentParser(
        description="阶段 4 ACH 竞争假设矩阵加权证伪与诊断力筛查引擎 / ACH Matrix Engine"
    )
    sub = ap.add_subparsers(dest="ach_action", required=True)

    p_init = sub.add_parser("init", help="生成 ach.json 标准模板骨架")
    p_init.add_argument("--file", default="ach.json", help="输出 ach.json 路径")
    p_init.add_argument("--force", action="store_true", help="允许覆盖已有文件")

    p_eval = sub.add_parser("evaluate", help="联合 ledger.json 校验并计算 ACH 排名与零诊断力证据")
    p_eval.add_argument("--file", default="ach.json", help="ach.json 路径")
    p_eval.add_argument("--ledger", default="ledger.json", help="关联 ledger.json 路径")

    p_ren = sub.add_parser("render", help="渲染双行加权计分的标准 Markdown ACH 矩阵表")
    p_ren.add_argument("--file", default="ach.json", help="ach.json 路径")
    p_ren.add_argument("--ledger", default="ledger.json", help="关联 ledger.json 路径")
    p_ren.add_argument("-o", "--output", default="", help="输出 Markdown 文件路径（省略则打到 stdout）")

    return ap


def run_cli(args: argparse.Namespace) -> int:
    action = args.ach_action
    ach_path = Path(args.file)

    if action == "init":
        if ach_path.exists() and not args.force:
            print(f"[错误] ach.json 已存在（加 --force 可覆盖）：{ach_path}", file=sys.stderr)
            return 1
        skeleton = {
            "schema_version": "1.0",
            "question": "围绕核心决策问题的竞争假设研判命题",
            "hypotheses": [
                {"id": "H1", "title": "假设一", "description": "互斥解释路径一"},
                {"id": "H2", "title": "假设二", "description": "互斥解释路径二"},
                {"id": "H3", "title": "其他/替代解释（兜底项）", "description": "上述假设均不成立的替代机制"},
            ],
            "matrix": {
                "E-001": {"H1": "C", "H2": "I", "H3": "N"}
            },
        }
        ach_path.parent.mkdir(parents=True, exist_ok=True)
        ach_path.write_text(json.dumps(skeleton, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[完成] 已生成 ACH 矩阵模板：{ach_path}")
        return 0

    if not ach_path.is_file():
        print(f"[错误] ACH 文件不存在：{ach_path}", file=sys.stderr)
        return 2
    ledger_path = Path(args.ledger)
    if not ledger_path.is_file():
        print(f"[错误] 关联台账文件不存在：{ledger_path}", file=sys.stderr)
        return 2

    ach_data = json.loads(ach_path.read_text(encoding="utf-8"))
    ledger_data = ledger.load_ledger_file(ledger_path)

    if action == "evaluate":
        try:
            res = evaluate_ach(ach_data, ledger_data)
        except ACHValidationError as exc:
            for err in exc.errors:
                print(f"[拦截] {err}", file=sys.stderr)
            return 1
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if action == "render":
        try:
            md = render_ach_markdown(ach_data, ledger_data)
        except ACHValidationError as exc:
            for err in exc.errors:
                print(f"[拦截] {err}", file=sys.stderr)
            return 1
        if args.output:
            out_p = Path(args.output)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(md, encoding="utf-8")
            print(f"[完成] 已导出 ACH 矩阵 Markdown：{out_p}")
        else:
            sys.stdout.write(md)
        return 0

    return 2


def main(argv: Optional[List[str]] = None) -> int:
    ap = build_arg_parser()
    args = ap.parse_args(argv)
    return run_cli(args)


if __name__ == "__main__":
    sys.exit(main())
