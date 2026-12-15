#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""开源情报报告与简报定稿硬门禁 Linter / Hard Quality-Gate Linter (`lint_report.py`).

核心门禁职责与原理 / Core Quality-Gate Responsibilities & Principles:
本模块将 `osint-doctrine.md` 与 `report-templates.md` 中的逆 RLHF 硬纪律转化为零容忍静态检查（非 0 退出码禁止投递）：
Converts anti-RLHF OSINT tradecraft rules into deterministic static checks (non-zero exit blocks delivery):

1. 违禁模糊词与无基准副词正则扫描（精确到行号）/ Banned Vague Phrase & Unbenchmarked Degree Scanner:
   - 拦截无主体借用（`据悉`/`有消息称`/`分析人士认为`/`普遍认为`/`众所周知`）、虚假多源（`综合多家媒体`）、
     不可证伪套话（`局势持续紧张`/`前景不明`）与免责模糊词（`不排除`/`有可能`/`或将`/`似乎`）。
   - 对程度副词（`大幅`/`显著`/`严重`）执行同句量化基准校验：同行未出现数字或对比基期词即告警/拦截。

2. 事实层双轴评级挂载覆盖率校验 / Admiralty Dual-Axis Rating ([A-F][1-6]) Coverage Gate:
   - 检查所有 `【事实】`、`【存疑】`、`事实基础`（2.1/2.2）及简报 `三条要闻` 条目是否 100% 挂载 `[A-F][1-6]` 评级。
   - 拦截将 `x6`（无法判断）混入已确证事实或要闻的违规引用，拦截正文自相矛盾的“A1 + 单源/独立源 1”表述。

3. 关键判断可证伪性三要素完备检查 / Key Judgment Falsifiability Triad Gate:
   - 校验关键判断与 `【评估】` 条目是否同时具备：① ICD 203 标准七级概率词；② 三分级分析置信度（高/中/低）；
     ③ 显式反证条件（完整报告的每条关键判断附 `反证条件`，一页简报必含 `可能错在哪` / `反证条件` 章节）。

4. 四层认知隔离检查 / Four-Layer Epistemic Separation Gate:
   - 检测 `【事实】`、`【推断】`、`【评估】`、`【预测】` 是否在同一自然段或同一列表项内混写。
   - 检测 `【预测】` 条目是否附带触发条件词与时间窗。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ICD 203 成文七级概率词（按长度降序排列以优先匹配长词，如先匹配“几乎不可能”再匹配“不可能”）
# Official ICD 203 7-tier probability terms (ordered longest-first to avoid substring shadowing)
ICD203_PROBABILITY_TERMS = (
    "几乎不可能",
    "极不可能",
    "大致对半",
    "几乎确定",
    "极可能",
    "不可能",
    "可能",
)
ICD203_RE = re.compile("|".join(re.escape(t) for t in ICD203_PROBABILITY_TERMS))

# 三分级置信度正则：兼容“高置信度”、“置信度**高**”、“置信度：中”、“（中等置信度）”等规范写法
# 3-tier confidence regex supporting markdown bolding and parenthetical forms
CONFIDENCE_RE = re.compile(
    r"(?:(?:高|中等?|低)\s*置信度|置信度\s*[：:为]?\s*\*{0,2}(?:高|中等?|低)\*{0,2})"
)

# Admiralty 双轴评级正则：匹配括号、斜杠或空白边界内的 [A-F][1-6]，排除英文单词如 F16 / B2轰炸机 误判
# Admiralty rating token regex bounded by brackets/punctuation to avoid matching 'F16' or 'B2 Spirit'
ADMIRALTY_TOKEN_RE = re.compile(
    r"(?:[（(\[【/／,，;；\s]|^)\*{0,2}([A-F])([1-6])\*{0,2}(?=[）)\]】/／,，;；\s]|$)"
)

# 四层隔离标签 / Four-layer epistemic tags
LAYER_TAGS = ("【事实】", "【推断】", "【评估】", "【预测】")

# 违禁模糊词规则库：(规则代号, 编译正则, 整改提示)
# Banned vague phrases table: (rule_code, compiled_regex, remediation_hint)
BANNED_PHRASE_RULES: List[Tuple[str, re.Pattern[str], str]] = [
    (
        "BANNED_UNATTRIBUTED",
        re.compile(r"据悉|有消息称|消息人士(?:称|透露|表示|指出)?|知情人士(?:称|透露|表示)?"),
        "无主体信源表述：请替换为「具名发布机构 + 双轴评级（如 A1/B2）」，或移入待核栏/删除",
    ),
    (
        "BANNED_VAGUE_AUTHORITY",
        re.compile(r"分析人士认为|业内人士(?:认为|称|透露|表示)?|情报界普遍认为|普遍认为|众所周知|显而易见|显然"),
        "无主体权威借用：请替换为具名智库/学者报告及评级，或直接给出客观证据",
    ),
    (
        "BANNED_FAKE_MULTISOURCE",
        re.compile(r"综合多家(?:媒体|外媒)(?:报道)?|多家(?:媒体|外媒)报道|多方消息证实"),
        "虚假多源背书：请逐一列出 2–3 家具名一手/二手来源并标注经引用图归并后的真实独立源数",
    ),
    (
        "BANNED_UNFALSIFIABLE_CLICHE",
        re.compile(r"局势(?:将)?持续紧张|前景(?:尚)?不明(?:朗)?|有待进一步观察|拭目以待"),
        "不可证伪套话：请改为「若可观测指标 X 突破阈值，则时间窗 N 内事件 Y 概率上升/下降」",
    ),
    (
        "BANNED_WEASEL_PROBABILITY",
        re.compile(r"不排除|有可能|或将|似乎|可能大概|大概也许|也许会"),
        "非标免责模糊词：请统一替换为 ICD 203 七级标准概率词（几乎不可能/极不可能/不可能/大致对半/可能/极可能/几乎确定）+ 三级置信度",
    ),
]

DEGREE_WORDS_RE = re.compile(r"大幅|显著|严重")
BENCHMARK_HINT_RE = re.compile(r"\d|%|％|同比|环比|基期|基线|较.{1,10}(?:上升|下降|增长|减少|高|低)")

PREDICTION_CONDITION_RE = re.compile(r"若|如果|一旦|当|取决于|前提|条件|触发")
PREDICTION_TIMEFRAME_RE = re.compile(
    r"\d+\s*(?:小时|天|日|周|个月|月|季度|年)|Q[1-4]|20\d{2}\s*年|本周|本月|本季|下周|下月|下季度|年内|短期（\d+"
)

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)、])\s+")
TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
SINGLE_SOURCE_HINT_RE = re.compile(r"单源|独立源\s*[：:=]?\s*1(?:\D|$)")
FALSIFICATION_MARKER_RE = re.compile(r"反证条件|推翻条件|作废条件|可能错在哪")


def _make_issue(
    severity: str,
    code: str,
    line: int,
    message: str,
    excerpt: str = "",
) -> Dict[str, Any]:
    return {
        "severity": severity,  # "ERROR" | "WARNING"
        "code": code,
        "line": line,
        "message": message,
        "excerpt": excerpt.strip()[:120],
    }


def detect_document_mode(lines: List[str], requested_mode: str = "auto") -> str:
    """自动判别文档类型：完整评估报告 (`report`) vs. 一页简报 (`brief`)。
    Auto-detect document type (`report` vs `brief`) from Markdown headings.
    """
    if requested_mode in {"report", "brief"}:
        return requested_mode
    text = "\n".join(lines[:80])
    if "三条要闻" in text or "情报简报" in text or "本期的判断可能错在哪" in "\n".join(lines):
        if "竞争假设分析" not in "\n".join(lines) and "事实基础" not in "\n".join(lines):
            return "brief"
    return "report"


def strip_fenced_code_blocks(lines: List[str]) -> List[Tuple[int, str]]:
    """剥离三反引号代码块内容，保留原始 1-based 行号，确保报错行号与源文件严格对齐。
    Filter out fenced code blocks while preserving exact 1-based source line numbers.
    """
    active: List[Tuple[int, str]] = []
    in_fence = False
    for idx, raw in enumerate(lines, start=1):
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            active.append((idx, raw))
    return active


def _check_banned_phrases(
    active_lines: List[Tuple[int, str]],
    strict_degree_benchmark: bool = True,
) -> List[Dict[str, Any]]:
    """检查 1：扫描全表禁用模糊词与无基准程度词 / Scan banned vague phrases & unbenchmarked degree words."""
    issues: List[Dict[str, Any]] = []
    for line_no, raw in active_lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        # 跳过 Markdown 表格分隔行 / Skip markdown table alignment rows
        if re.match(r"^\|[\s\-:|]+\|$", stripped):
            continue

        for code, pattern, hint in BANNED_PHRASE_RULES:
            for m in pattern.finditer(raw):
                issues.append(
                    _make_issue(
                        "ERROR",
                        code,
                        line_no,
                        f"命中禁用模糊表述「{m.group(0)}」——{hint}",
                        stripped,
                    )
                )

        # 无基准程度副词检查：出现“大幅/显著/严重”但同行无任何数字或对比基期
        # Unbenchmarked degree word check: '大幅/显著/严重' without numbers or baseline comparisons
        deg_m = DEGREE_WORDS_RE.search(raw)
        if deg_m and not BENCHMARK_HINT_RE.search(raw):
            sev = "ERROR" if strict_degree_benchmark else "WARNING"
            issues.append(
                _make_issue(
                    sev,
                    "UNBENCHMARKED_DEGREE_WORD",
                    line_no,
                    f"使用了无量化基准的程度词「{deg_m.group(0)}」：请补充具体数字、百分比或对比基期",
                    stripped,
                )
            )
    return issues


def _check_four_layer_isolation(active_lines: List[Tuple[int, str]]) -> List[Dict[str, Any]]:
    """检查 4：四层认知隔离（【事实】【推断】【评估】【预测】不得同段或同列表项混写）及【预测】要件校验。
    Check four-layer epistemic isolation (no co-mingling within a single paragraph or list item)
    and validate that `【预测】` items carry both trigger conditions and timeframes.

    分段原理 / Paragraph Segmentation Principle:
    - 空行、标题行（`#`）、表格行（`|`）、水平分割线（`---`）切断自然段；
    - 每一个新列表项起始行（`- ` / `1. `）开启独立逻辑单元（允许上下相邻两个 bullet 分别为 `【事实】` 和 `【推断】`，
      但绝不允许在同一个 bullet 或同一个连续正文自然段内混入两种及以上标签！）。
    """
    issues: List[Dict[str, Any]] = []
    blocks: List[Tuple[int, List[str]]] = []
    curr_start: Optional[int] = None
    curr_lines: List[str] = []

    def flush_block() -> None:
        nonlocal curr_start, curr_lines
        if curr_start is not None and curr_lines:
            blocks.append((curr_start, curr_lines))
        curr_start = None
        curr_lines = []

    for line_no, raw in active_lines:
        stripped = raw.strip()
        if (
            not stripped
            or HEADING_RE.match(stripped)
            or TABLE_ROW_RE.match(stripped)
            or re.match(r"^-{3,}\s*$", stripped)
        ):
            flush_block()
            continue

        if LIST_ITEM_RE.match(raw) or stripped.startswith(">"):
            # 新列表项或独立引用行开启新逻辑块 / Start a fresh logical unit on new list item / blockquote
            flush_block()
            curr_start = line_no
            curr_lines = [stripped]
        else:
            if curr_start is None:
                curr_start = line_no
            curr_lines.append(stripped)

    flush_block()

    for start_line, b_lines in blocks:
        joined = " ".join(b_lines)
        present_tags = [tag for tag in LAYER_TAGS if tag in joined]
        if len(present_tags) > 1:
            issues.append(
                _make_issue(
                    "ERROR",
                    "FOUR_LAYER_MIXING",
                    start_line,
                    f"四层隔离违规：同一段落/同一条目内混写了 {', '.join(present_tags)}，必须拆段分层排布",
                    joined,
                )
            )

        if "【预测】" in joined:
            if not PREDICTION_CONDITION_RE.search(joined):
                issues.append(
                    _make_issue(
                        "ERROR",
                        "PREDICTION_MISSING_CONDITION",
                        start_line,
                        "【预测】条目缺少触发条件（如“若/一旦/当 X 指标出现…”），预测不得写成无条件断言",
                        joined,
                    )
                )
            if not PREDICTION_TIMEFRAME_RE.search(joined):
                issues.append(
                    _make_issue(
                        "ERROR",
                        "PREDICTION_MISSING_TIMEFRAME",
                        start_line,
                        "【预测】条目缺少明确时间窗（如“30 天内 / Q4 / 下月”），无法在后续周期验证",
                        joined,
                    )
                )

    return issues


def _check_fact_ratings_and_judgments(
    active_lines: List[Tuple[int, str]],
    doc_mode: str,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """检查 2 & 3：事实条目双轴评级覆盖率 + 关键判断 ICD 203 / 置信度 / 反证条件完备性。
    Check Admiralty dual-axis rating attachment on factual items & ICD 203 + confidence +
    falsification conditions on key judgments.
    """
    issues: List[Dict[str, Any]] = []

    current_h2 = ""
    current_h3 = ""

    fact_items_total = 0
    fact_items_rated = 0

    # 收集关键判断章节的条目以做多行块级核查（因为“反证条件”常写在判断下一行引用块中）
    # Collect key judgment blocks across multi-line entries (since falsification often sits on next line)
    key_judgment_blocks: List[Tuple[int, List[str]]] = []
    active_kj_start: Optional[int] = None
    active_kj_lines: List[str] = []
    section_level_falsification_lines: List[str] = []

    bluf_lines: List[Tuple[int, str]] = []
    brief_falsification_lines: List[Tuple[int, str]] = []

    def flush_kj() -> None:
        nonlocal active_kj_start, active_kj_lines
        if active_kj_start is not None and active_kj_lines:
            key_judgment_blocks.append((active_kj_start, active_kj_lines))
        active_kj_start = None
        active_kj_lines = []

    for line_no, raw in active_lines:
        stripped = raw.strip()
        h_match = HEADING_RE.match(stripped)
        if h_match:
            flush_kj()
            level = len(h_match.group(1))
            title = h_match.group(2).strip()
            if level == 2:
                current_h2 = title
                current_h3 = ""
            elif level >= 3:
                current_h3 = title
            continue

        if not stripped:
            continue

        # --- A. 识别并校验一页简报的核心章节 ---
        if "核心判断" in current_h2 or "BLUF" in current_h2.upper() or "摘要" in current_h2:
            if not stripped.startswith("---"):
                bluf_lines.append((line_no, stripped))

        if "可能错在哪" in current_h2 or "反证" in current_h2:
            if not stripped.startswith("---"):
                brief_falsification_lines.append((line_no, stripped))

        # --- B. 识别并收集完整报告“关键判断”章节条目 ---
        in_key_judgments = ("关键判断" in current_h2)
        if in_key_judgments:
            if re.match(r"^\s*\d+[.)、]\s+", raw) or re.match(r"^\s*[-*+]\s+(?!反证条件)", raw):
                flush_kj()
                active_kj_start = line_no
                active_kj_lines = [stripped]
            elif active_kj_start is not None:
                active_kj_lines.append(stripped)
            elif FALSIFICATION_MARKER_RE.search(stripped):
                section_level_falsification_lines.append(stripped)

        # --- C. 识别所有需要强制挂载双轴评级的事实条目 ---
        # 注意：若某行已显式声明为【推断】【评估】【预测】（且不含【事实】/【存疑】），属于分析层而非原始事实层，不强制挂信源双轴评级
        is_explicit_fact_tag = ("【事实】" in stripped) or ("【存疑】" in stripped)
        is_pure_analysis_tag = (
            any(t in stripped for t in ("【推断】", "【评估】", "【预测】"))
            and not is_explicit_fact_tag
        )
        in_confirmed_facts_sec = (
            ("事实基础" in current_h2 and ("2.3" not in current_h3 and "证伪" not in current_h3))
            and bool(LIST_ITEM_RE.match(raw))
            and not is_pure_analysis_tag
        )
        in_brief_top_news = (
            ("三条要闻" in current_h2 or "要闻" in current_h2)
            and bool(re.match(r"^\s*\d+[.)、]\s+", raw))
        )
        in_pending_verify = (
            ("待核清单" in current_h2) and bool(LIST_ITEM_RE.match(raw))
        )

        if is_explicit_fact_tag or in_confirmed_facts_sec or in_brief_top_news or in_pending_verify:
            fact_items_total += 1
            ratings = ADMIRALTY_TOKEN_RE.findall(stripped)
            if not ratings:
                issues.append(
                    _make_issue(
                        "ERROR",
                        "MISSING_DUAL_AXIS_RATING",
                        line_no,
                        "事实/要闻/待核条目未挂载合规的 Admiralty 双轴评级（格式须为 A1–F6，如 `（A1）` 或 `（B2／独立源 1）`）",
                        stripped,
                    )
                )
            else:
                fact_items_rated += 1
                # 按分号/句号切分子句后再核对“x1 与单源同现”，避免前半句（A1／独立源 2）被后半句（B2／独立源 1）误伤
                # Check x1 vs single-source within the same clause to avoid cross-clause false positives
                clauses = re.split(r"[；;。]", stripped)
                for clause in clauses:
                    for rel, cred in ADMIRALTY_TOKEN_RE.findall(clause):
                        # 1. 严禁引用 x6 进入事实基础或三条要闻
                        if cred == "6" and (
                            "【事实】" in stripped
                            or ("事实基础" in current_h2 and "2.1" in current_h3)
                            or in_brief_top_news
                        ):
                            issues.append(
                                _make_issue(
                                    "ERROR",
                                    "CITED_X6_UNASSESSABLE",
                                    line_no,
                                    f"禁止引用 `{rel}6` 进入已确证事实或要闻（doctrine 规定任何 x6 均不得作为事实依据引用）",
                                    stripped,
                                )
                            )
                        # 2. 正文自相矛盾拦截：同一子句内标了 x1 却同时写“单源 / 独立源 1”
                        if cred == "1" and SINGLE_SOURCE_HINT_RE.search(clause):
                            issues.append(
                                _make_issue(
                                    "ERROR",
                                    "CONTRADICTORY_X1_SINGLE_SOURCE",
                                    line_no,
                                    f"评级自相矛盾：标注了 `{rel}1`（已由独立源确认），但同子句声明为单源/独立源 1（单源最高只能标 `{rel}2`）",
                                    stripped,
                                )
                            )

        # --- D. 检查任意位置的 `【评估】` 显式标注行 ---
        if "【评估】" in stripped:
            if not ICD203_RE.search(stripped):
                issues.append(
                    _make_issue(
                        "ERROR",
                        "ASSESSMENT_MISSING_ICD203",
                        line_no,
                        "【评估】条目缺少 ICD 203 标准七级概率词（几乎不可能/极不可能/不可能/大致对半/可能/极可能/几乎确定）",
                        stripped,
                    )
                )
            if not CONFIDENCE_RE.search(stripped):
                issues.append(
                    _make_issue(
                        "ERROR",
                        "ASSESSMENT_MISSING_CONFIDENCE",
                        line_no,
                        "【评估】条目缺少三分级分析置信度（如“高置信度 / 置信度中 / 低置信度”）",
                        stripped,
                    )
                )

    flush_kj()

    # --- E. 汇总校验 BLUF 与关键判断章节完备性 ---
    if bluf_lines:
        bluf_joined = " ".join(t for _, t in bluf_lines)
        bluf_line_no = bluf_lines[0][0]
        if not ICD203_RE.search(bluf_joined):
            issues.append(
                _make_issue(
                    "ERROR",
                    "BLUF_MISSING_ICD203",
                    bluf_line_no,
                    "摘要 / 核心判断（BLUF）未包含 ICD 203 七级标准概率词",
                    bluf_joined,
                )
            )
        if not CONFIDENCE_RE.search(bluf_joined):
            issues.append(
                _make_issue(
                    "ERROR",
                    "BLUF_MISSING_CONFIDENCE",
                    bluf_line_no,
                    "摘要 / 核心判断（BLUF）未包含三分级置信度（高/中/低置信度）",
                    bluf_joined,
                )
            )
    else:
        issues.append(
            _make_issue(
                "ERROR",
                "MISSING_BLUF_SECTION",
                1,
                "报告缺少「摘要（BLUF）」或「核心判断（BLUF）」章节",
                "",
            )
        )

    if doc_mode == "report":
        if not key_judgment_blocks:
            issues.append(
                _make_issue(
                    "ERROR",
                    "MISSING_KEY_JUDGMENTS",
                    1,
                    "完整评估报告缺少「关键判断」章节或未列出编号判断条目",
                    "",
                )
            )
        for kj_line, kj_texts in key_judgment_blocks:
            kj_joined = " ".join(kj_texts)
            if not ICD203_RE.search(kj_joined):
                issues.append(
                    _make_issue(
                        "ERROR",
                        "JUDGMENT_MISSING_ICD203",
                        kj_line,
                        "关键判断缺少 ICD 203 七级标准概率词",
                        kj_joined,
                    )
                )
            if not CONFIDENCE_RE.search(kj_joined):
                issues.append(
                    _make_issue(
                        "ERROR",
                        "JUDGMENT_MISSING_CONFIDENCE",
                        kj_line,
                        "关键判断缺少三分级置信度标注（高/中/低）",
                        kj_joined,
                    )
                )
            has_inline_falsification = bool(FALSIFICATION_MARKER_RE.search(kj_joined))
            if not has_inline_falsification and not section_level_falsification_lines:
                issues.append(
                    _make_issue(
                        "ERROR",
                        "JUDGMENT_MISSING_FALSIFICATION",
                        kj_line,
                        "关键判断缺少「反证条件」（须明确写出“反证条件——若出现 X，本判断作废”）",
                        kj_joined,
                    )
                )
    else:
        # 一页简报模式：必须存在非空的“本期的判断可能错在哪”或显式反证条件段落
        full_text = "\n".join(t for _, t in active_lines)
        if not brief_falsification_lines and not FALSIFICATION_MARKER_RE.search(full_text):
            issues.append(
                _make_issue(
                    "ERROR",
                    "BRIEF_MISSING_FALSIFICATION",
                    1,
                    "一页简报缺少必填的「本期的判断可能错在哪 / 反证条件」章节（不写反证情形的简报不合格）",
                    "",
                )
            )

    if fact_items_total == 0:
        issues.append(
            _make_issue(
                "ERROR",
                "NO_FACT_ITEMS_FOUND",
                1,
                "文档中未检测到任何结构化事实/要闻条目（【事实】/ 事实基础 / 三条要闻），疑似退化为纯散文综述",
                "",
            )
        )

    coverage = (fact_items_rated / fact_items_total * 100.0) if fact_items_total else 0.0
    stats = {
        "document_mode": doc_mode,
        "fact_items_total": fact_items_total,
        "fact_items_rated": fact_items_rated,
        "rating_coverage_percent": round(coverage, 1),
        "key_judgments_checked": len(key_judgment_blocks),
    }
    return issues, stats


def lint_markdown_text(
    markdown_text: str,
    mode: str = "auto",
    strict_degree_benchmark: bool = True,
) -> Dict[str, Any]:
    """对报告或简报 Markdown 文本运行全套硬性门禁检查并返回结构化结果。
    Run all 4 quality-gate checks on report/briefing Markdown text and return structured report.
    """
    raw_lines = markdown_text.splitlines()
    doc_mode = detect_document_mode(raw_lines, requested_mode=mode)
    active_lines = strip_fenced_code_blocks(raw_lines)

    issues: List[Dict[str, Any]] = []
    issues.extend(_check_banned_phrases(active_lines, strict_degree_benchmark=strict_degree_benchmark))
    issues.extend(_check_four_layer_isolation(active_lines))
    fact_kj_issues, stats = _check_fact_ratings_and_judgments(active_lines, doc_mode=doc_mode)
    issues.extend(fact_kj_issues)

    issues.sort(key=lambda x: (x["line"], 0 if x["severity"] == "ERROR" else 1, x["code"]))
    errors = [i for i in issues if i["severity"] == "ERROR"]
    warnings = [i for i in issues if i["severity"] == "WARNING"]

    return {
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "stats": stats,
        "issues": issues,
    }


def build_arg_parser(subparser: Optional[argparse.ArgumentParser] = None) -> argparse.ArgumentParser:
    ap = subparser or argparse.ArgumentParser(
        description="开源情报定稿质量门禁 Linter（非 0 退出码禁止外发投递）/ OSINT Report Linter"
    )
    ap.add_argument("target", help="待检查的报告或简报 Markdown 文件路径")
    ap.add_argument(
        "--mode",
        choices=["auto", "report", "brief"],
        default="auto",
        help="文档体裁：auto（自动识别）| report（完整评估报告）| brief（一页简报）",
    )
    ap.add_argument(
        "--warn-unbenchmarked-degree",
        action="store_true",
        help="将无基准程度词（大幅/显著/严重）降级为 WARNING 而非 ERROR",
    )
    ap.add_argument("--json", action="store_true", help="输出机器可读 JSON 诊断结果")
    return ap


def run_cli(args: argparse.Namespace) -> int:
    target_path = Path(args.target)
    if not target_path.is_file():
        print(f"[错误] 待检文件不存在：{target_path}", file=sys.stderr)
        return 2

    text = target_path.read_text(encoding="utf-8")
    result = lint_markdown_text(
        text,
        mode=args.mode,
        strict_degree_benchmark=not args.warn_unbenchmarked_degree,
    )
    result["file"] = str(target_path)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        st = result["stats"]
        status_tag = "[通过 PASS]" if result["passed"] else "[拦截 FAIL]"
        print(
            f"{status_tag} {target_path.name} "
            f"(体裁={st['document_mode']}, 事实评级覆盖率={st['fact_items_rated']}/{st['fact_items_total']} "
            f"[{st['rating_coverage_percent']}%], 错误={result['error_count']}, 警告={result['warning_count']})"
        )
        for item in result["issues"]:
            prefix = "ERROR" if item["severity"] == "ERROR" else "WARN "
            print(f"  L{item['line']:03d} [{prefix}] ({item['code']}) {item['message']}")
            if item["excerpt"]:
                print(f"       > {item['excerpt']}")

    return 0 if result["passed"] else 1


def main(argv: Optional[List[str]] = None) -> int:
    ap = build_arg_parser()
    args = ap.parse_args(argv)
    return run_cli(args)


if __name__ == "__main__":
    sys.exit(main())
