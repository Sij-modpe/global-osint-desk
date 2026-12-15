#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""事件与信源台账确定性引擎 / Deterministic Event & Source Ledger Engine (`ledger.py`).

核心职责与算法原理 / Core Responsibilities & Algorithmic Principles:
1. 15 字段完整性与 Admiralty 双轴评级（A-F × 1-6）硬校验：
   15-field schema completeness & Admiralty dual-axis rating ([A-F] x [1-6]) validation.
   严禁空缺 URL/发布方/发布日/抓取日，严禁填入“据悉/多家媒体/消息人士”等无主体伪信源。
   Rejects missing URL/publisher/dates and anonymous placeholder source names.

2. 引用有向图末端实源归并（Tarjan SCC 缩点 + 并查集同源通稿归并）：
   Terminal root-source counting via Directed Citation Graph Condensation + Union-Find:
   - 第一步（环检测与缩点）：将 `cites` 引用关系建模为有向图 `u -> v`（u 引用 v）。
     运行 Tarjan 强连通分量（SCC）算法识别循环引用（如 A -> B -> C -> A），将环缩为单个超节点
     构建有向无环缩点图（Condensation DAG），所有出度为 0 的汇点（Terminal Sinks）即为候选源头簇。
     Step 1 (Cycle Detection & Condensation): Models `cites` as directed edges `u -> v`.
     Runs Tarjan's SCC algorithm to catch circular reporting cycles, condenses cycles into
     supernodes in a DAG, and extracts out-degree-0 terminal sink clusters.
   - 第二步（隐式同源与通稿归并）：对同一断言组（`claim_group`）内的候选源头簇，使用并查集
     （Union-Find）归并具有相同规范化 URL、相同机构名（`source_name`）、相同共同信源标识
     （`shared_origin`）或首段关键句（`lead_excerpt`）文本高度相似（字符 3-gram Jaccard
     或 SequenceMatcher >= 0.75）的隐式转载稿，得出真实的**末端独立源计数**。
     Step 2 (Implicit Wire-Copy Merging): Applies Union-Find across terminal sinks within the
     same `claim_group` to merge identical canonical URLs, identical publisher organizations,
     shared anonymous/named origins (`shared_origin`), or near-duplicate `lead_excerpt` wire copy.

3. `x1` 确证等级铁笼门禁 / Hard Gate on Credibility `1`:
   凡非 F 级末端独立源数 `< 2` 的条目，若被标记为 `info_credibility = "1"`（如单源标 `A1` 或
   三家互抄循环引用标 `B1`），引擎直接抛出校验错误驳回，从代码层根绝“虚报多源印证”。
   Hard-rejects any entry rated `info_credibility = "1"` when corroborated by fewer than 2
   non-F independent terminal root sources.

4. PIR 信源配额缺口导航 / PIR Source Quota Gap Navigation:
   按每条 PIR 统计独立 T0 源（目标 >= 1）与彼此独立的 T1 源（目标 >= 2），输出精确补搜指令。
   Computes per-PIR progress toward `>= 1 T0 + >= 2 mutually independent T1` sources.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

# 支持既可作为独立脚本执行，也可被 osint.py 或 unittest 模块化导入
# Support both standalone script execution and modular import from osint.py / unittest
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import config_loader  # noqa: E402

VALID_RELIABILITY = {"A", "B", "C", "D", "E", "F"}
VALID_CREDIBILITY = {"1", "2", "3", "4", "5", "6"}
VALID_TIERS = {"T0", "T1", "T2"}

# 对应 report-templates.md 第三节的 15 个核心业务字段（发布日与抓取日拆分为独立强校验字段）
# Maps 1-to-1 to the 15 required ledger columns in report-templates.md Section 3
REQUIRED_ENTRY_FIELDS = (
    "id",                 # 1. ID (e.g., E-001)
    "event_time_local",   # 2. 事件时间（当地）
    "event_time_utc8",    # 3. UTC+8 换算值
    "location",           # 4. 地点
    "actors",             # 5. 行为体
    "description",        # 6. 事件描述（纯事实，无评价）
    "source_name",        # 7. 来源方（具名机构/账号）
    "source_reliability", # 8. 来源等级 (A-F)
    "info_credibility",   # 9. 信息评级 (1-6)
    # 10. independent_sources 由图算法自动计算与强校验 / auto-computed by graph engine
    "url",                # 11. 一手出处 URL
    "published_date",     # 12a. 发布日 (YYYY-MM-DD)
    "fetched_date",       # 12b. 抓取日 (YYYY-MM-DD)
    "pir_id",             # 13. 关联 PIR (字符串或列表，如 "PIR-1" 或 ["PIR-1", "PIR-2"])
    "verification_method",# 14. 核验手段
    "caveats",            # 15. 存疑点（无则写“无”）
)

# 严禁充当具名“来源方”的无主体模糊词 / Banned vague/unattributed source placeholders
VAGUE_SOURCE_PATTERNS = (
    r"^消息人士$",
    r"^知情人士$",
    r"^分析人士$",
    r"^业内人士$",
    r"^匿名.*$",
    r"^多家(媒体|外媒).*$",
    r"^综合.*媒体.*$",
    r"^网络传言$",
    r"^网友$",
    r"^unknown$",
    r"^anonymous$",
    r"^multiple\s+sources?$",
)

DATE_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
TRACKING_QUERY_KEYS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "spm", "from", "fbclid", "gclid", "ref", " feature",
}


class LedgerValidationError(Exception):
    """台账数据不满足情报纪律或 Schema 时抛出的结构化异常。
    Structured exception raised when ledger entries violate schema or tradecraft rules.
    """

    def __init__(self, errors: List[str], warnings: Optional[List[str]] = None) -> None:
        self.errors = errors
        self.warnings = warnings or []
        super().__init__("\n".join(errors))


class _UnionFind:
    """轻量并查集：用于归并同源通稿、相同机构或共享上游信源的终端节点。
    Lightweight Disjoint-Set (Union-Find) to merge wire copies and shared-origin roots.
    """

    def __init__(self, elements: List[str]) -> None:
        self.parent: Dict[str, str] = {e: e for e in elements}

    def find(self, x: str) -> str:
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        # 路径压缩 / Path compression
        curr = x
        while curr != root:
            nxt = self.parent[curr]
            self.parent[curr] = root
            curr = nxt
        return root

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # 按字典序固定代表元，保证跨平台结果 100% 确定性
            # Deterministic lexicographical tie-breaking for cross-platform reproducibility
            if ra < rb:
                self.parent[rb] = ra
            else:
                self.parent[ra] = rb


def canonicalize_url(raw_url: str) -> str:
    """规范化 URL（剥离常见追踪参数、统一小写域名与尾部斜杠），识别同文不同链。
    Canonicalize URL by stripping tracking query params and normalizing host/path.
    """
    raw = (raw_url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = parsed.path.rstrip("/") or "/"
    filtered_q = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in TRACKING_QUERY_KEYS
    ]
    filtered_q.sort()
    return urlunparse((scheme, netloc, path, "", urlencode(filtered_q), ""))


def _normalize_text_for_similarity(text: str) -> str:
    """去除空白与标点噪声，保留多语种核心字符用于通稿比对。
    Strip whitespace and punctuation noise while preserving multilingual characters.
    """
    if not text:
        return ""
    cleaned = re.sub(r"[\s\W_]+", "", text.lower(), flags=re.UNICODE)
    return cleaned


def is_near_duplicate_excerpt(
    text_a: str,
    text_b: str,
    threshold: float = 0.75,
) -> bool:
    """基于字符 3-gram Jaccard 与 SequenceMatcher 双重判定两段引语/首段是否属同源通稿。
    Detect syndicated wire copy using character 3-gram Jaccard + SequenceMatcher ratio.

    原理说明 / Implementation Principle:
    通讯社通稿被多家媒体改标题转载时，首段核心事实句与数字引语往往保持 75%+ 重合。
    对长度 >= 16 字符的有效摘要同时计算 3-gram Jaccard 与最长公共子序列相似度，任一达标即判同源。
    """
    na = _normalize_text_for_similarity(text_a)
    nb = _normalize_text_for_similarity(text_b)
    if len(na) < 16 or len(nb) < 16:
        return False
    if na == nb:
        return True

    grams_a = {na[i : i + 3] for i in range(len(na) - 2)}
    grams_b = {nb[i : i + 3] for i in range(len(nb) - 2)}
    union_len = len(grams_a | grams_b)
    jaccard = (len(grams_a & grams_b) / union_len) if union_len else 0.0
    if jaccard >= threshold:
        return True

    seq_ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    return seq_ratio >= threshold


def normalize_pir_list(pir_field: Any) -> List[str]:
    """将关联 PIR 字段统一解析为去重有序列表（支持 'PIR-1, PIR-2' 或 ['PIR-1']）。
    Normalize `pir_id` field (string or list) into a deduplicated ordered list of PIR IDs.
    """
    if isinstance(pir_field, list):
        raw_items = [str(x).strip() for x in pir_field]
    elif isinstance(pir_field, str):
        raw_items = [x.strip() for x in re.split(r"[,;/｜|]+", pir_field)]
    else:
        raw_items = []
    seen: Set[str] = set()
    result: List[str] = []
    for item in raw_items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def tarjan_scc(nodes: List[str], adj: Dict[str, List[str]]) -> List[List[str]]:
    """Tarjan 强连通分量算法（迭代/递归安全实现），时间复杂度 O(V + E)。
    Tarjan's Strongly Connected Components (SCC) algorithm in O(V + E) time.

    原理说明 / Implementation Principle:
    在引用图 `u -> v`（u 转引自 v）中：
    - 若不存在循环引用，每个节点各自构成大小为 1 的 SCC；
    - 若存在 `A -> B -> C -> A` 的闭环互引，A/B/C 会被捕获进同一个 `|SCC| > 1` 的强连通分量，
      从而既能精准发出循环引用警报，又能将该闭环在缩点 DAG 中坍缩为单一源头，防止卡死或重复计数。
    """
    index_counter = 0
    indices: Dict[str, int] = {}
    lowlink: Dict[str, int] = {}
    stack: List[str] = []
    on_stack: Set[str] = set()
    sccs: List[List[str]] = []

    def strongconnect(v: str) -> None:
        nonlocal index_counter
        indices[v] = index_counter
        lowlink[v] = index_counter
        index_counter += 1
        stack.append(v)
        on_stack.add(v)

        for w in adj.get(v, []):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])

        if lowlink[v] == indices[v]:
            comp: List[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            comp.sort()
            sccs.append(comp)

    for n in sorted(nodes):
        if n not in indices:
            strongconnect(n)
    return sccs


def analyze_citation_independence(
    entries: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """对全量台账运行引用图缩点与末端独立实源归并分析。
    Run citation-graph condensation and terminal root-source deduplication across ledger entries.

    返回值包含 / Returns dict with:
    - `entry_metrics`: 每条记录对应的真实独立源总数、非 F 级有效独立源数、末端根集合与告警
    - `claim_groups`: 每个断言组（`claim_group`）的独立源详情与同源归并日志
    - `circular_citations`: 检测到的全部循环引用环列表
    - `warnings`: 图谱层面的结构性告警（循环引用、同源通稿归并等）
    """
    by_id: Dict[str, Dict[str, Any]] = {str(e["id"]): e for e in entries if e.get("id")}
    all_nodes: Set[str] = set(by_id.keys())
    adj: Dict[str, List[str]] = {nid: [] for nid in all_nodes}
    self_loops: Set[str] = set()

    # 构建有向引用图：不仅包含台账内部条目 ID，也纳入指向台账外部原始信源的虚拟节点
    # Build directed citation graph including both internal entry IDs and external cited root tokens
    for nid, entry in by_id.items():
        raw_cites = entry.get("cites") or []
        if isinstance(raw_cites, str):
            raw_cites = [x.strip() for x in raw_cites.split(",") if x.strip()]
        for target in raw_cites:
            t = str(target).strip()
            if not t:
                continue
            if t == nid:
                self_loops.add(nid)
                continue
            if t not in all_nodes:
                all_nodes.add(t)
                adj.setdefault(t, [])
            if t not in adj[nid]:
                adj[nid].append(t)

    sorted_nodes = sorted(all_nodes)
    sccs = tarjan_scc(sorted_nodes, adj)
    node_to_scc: Dict[str, int] = {}
    circular_sccs: List[List[str]] = []
    warnings: List[str] = []

    for idx, comp in enumerate(sccs):
        for n in comp:
            node_to_scc[n] = idx
        if len(comp) > 1:
            circular_sccs.append(comp)
            warnings.append(
                f"[CIRCULAR_CITATION] 检测到循环引用闭环 / Circular reporting cycle detected: "
                f"{' <-> '.join(comp)}（已自动坍缩计为 1 个源头簇）"
            )
        elif comp[0] in self_loops:
            circular_sccs.append(comp)
            warnings.append(
                f"[SELF_CITATION] 条目 {comp[0]} 存在自引用 / Self-citation detected on {comp[0]}"
            )

    # 构建缩点有向无环图（Condensation DAG），找出每个节点可达的所有末端汇点 SCC（出度为 0）
    # Build Condensation DAG and find reachable terminal sink SCCs (out-degree == 0) for each node
    scc_adj: Dict[int, Set[int]] = {i: set() for i in range(len(sccs))}
    for u, targets in adj.items():
        su = node_to_scc[u]
        for v in targets:
            sv = node_to_scc[v]
            if su != sv:
                scc_adj[su].add(sv)

    memo_sinks: Dict[int, Set[int]] = {}

    def reachable_sink_sccs(scc_idx: int) -> Set[int]:
        if scc_idx in memo_sinks:
            return memo_sinks[scc_idx]
        nxt = scc_adj[scc_idx]
        if not nxt:
            res = {scc_idx}
        else:
            res = set()
            for child in nxt:
                res |= reachable_sink_sccs(child)
        memo_sinks[scc_idx] = res
        return res

    # 为每个汇点 SCC 提取代表元特征，供并查集做隐式同源通稿/同机构/共同信源归并
    # Extract representative attributes for each terminal sink SCC for Union-Find equivalence merging
    def scc_representative_info(scc_idx: int) -> Dict[str, Any]:
        members = sccs[scc_idx]
        # 优先挑在台账中有完整元数据的成员作为代表 / Prefer an in-ledger member with metadata
        in_ledger = [by_id[m] for m in members if m in by_id]
        if in_ledger:
            primary = in_ledger[0]
            # 若环中全为 F 级匿名源，则该源头簇视为 F 级不可评估源
            # A sink cluster is assessable (non-F) if at least one root member has reliability A-E
            reliabilities = {
                str(e.get("source_reliability", "F")).strip().upper() for e in in_ledger
            }
            non_f = any(r in {"A", "B", "C", "D", "E"} for r in reliabilities)
            tiers = {str(e.get("source_tier", "T2")).strip().upper() for e in in_ledger}
            best_tier = "T0" if "T0" in tiers else ("T1" if "T1" in tiers else "T2")
            return {
                "token": f"SCC#{scc_idx}({'+'.join(members)})",
                "members": members,
                "source_name": str(primary.get("source_name", "")).strip().lower(),
                "canonical_url": canonicalize_url(str(primary.get("url", ""))),
                "shared_origin": str(primary.get("shared_origin", "")).strip().lower(),
                "lead_excerpt": str(primary.get("lead_excerpt", "")).strip(),
                "assessable_non_f": non_f,
                "best_tier": best_tier,
            }
        # 外部被引原始信源符号（如 cites=["UNSC-Res-2728"]）
        ext_token = members[0]
        return {
            "token": f"EXT#{ext_token}",
            "members": members,
            "source_name": ext_token.strip().lower(),
            "canonical_url": canonicalize_url(ext_token) if "://" in ext_token else "",
            "shared_origin": "",
            "lead_excerpt": "",
            "assessable_non_f": True,
            "best_tier": "T1",
        }

    # 按断言组（claim_group）聚合所有成员可达的末端汇点 SCC，并执行同源并查集归并
    # Group entries by `claim_group` (defaults to entry's own ID if ungrouped) and merge roots
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for entry in entries:
        eid = str(entry["id"])
        cg = str(entry.get("claim_group") or eid).strip()
        groups.setdefault(cg, []).append(entry)

    claim_group_summary: Dict[str, Any] = {}
    entry_metrics: Dict[str, Dict[str, Any]] = {}

    for cg, group_entries in groups.items():
        sink_indices: Set[int] = set()
        entry_in_cycle: Dict[str, bool] = {}
        for e in group_entries:
            eid = str(e["id"])
            s_idx = node_to_scc[eid]
            entry_in_cycle[eid] = (len(sccs[s_idx]) > 1) or (eid in self_loops)
            sink_indices |= reachable_sink_sccs(s_idx)

        ordered_sinks = sorted(sink_indices)
        sink_infos = {idx: scc_representative_info(idx) for idx in ordered_sinks}
        uf = _UnionFind([str(idx) for idx in ordered_sinks])

        # 两两比对汇点簇：同 URL / 同机构名 / 同 shared_origin / 首段高度相似 -> 合并为同一独立源
        # Pairwise equivalence test across terminal sink clusters in this claim group
        for i in range(len(ordered_sinks)):
            for j in range(i + 1, len(ordered_sinks)):
                a_idx, b_idx = ordered_sinks[i], ordered_sinks[j]
                ia, ib = sink_infos[a_idx], sink_infos[b_idx]
                merge_reason = ""
                if ia["canonical_url"] and ia["canonical_url"] == ib["canonical_url"]:
                    merge_reason = "相同一手 URL / identical canonical URL"
                elif ia["source_name"] and ia["source_name"] == ib["source_name"]:
                    merge_reason = f"同一发布机构 ({ia['source_name']}) / same publisher"
                elif ia["shared_origin"] and ia["shared_origin"] == ib["shared_origin"]:
                    merge_reason = f"共同上游信源 ({ia['shared_origin']}) / shared origin"
                elif is_near_duplicate_excerpt(ia["lead_excerpt"], ib["lead_excerpt"]):
                    merge_reason = "首段/关键句高度重合疑似同源通稿 / near-duplicate wire excerpt"

                if merge_reason:
                    uf.union(str(a_idx), str(b_idx))
                    warnings.append(
                        f"[SAME_ORIGIN_MERGED] 断言组 {cg} 中 {ia['members']} 与 {ib['members']} "
                        f"因「{merge_reason}」归并计为 1 个独立源"
                    )

        merged_clusters: Dict[str, List[Dict[str, Any]]] = {}
        for idx in ordered_sinks:
            root_key = uf.find(str(idx))
            merged_clusters.setdefault(root_key, []).append(sink_infos[idx])

        total_independent = len(merged_clusters)
        assessable_independent = sum(
            1
            for cluster in merged_clusters.values()
            if any(item["assessable_non_f"] for item in cluster)
        )
        root_labels = [
            "/".join("+".join(item["members"]) for item in cluster)
            for cluster in merged_clusters.values()
        ]

        claim_group_summary[cg] = {
            "entry_ids": [str(e["id"]) for e in group_entries],
            "independent_sources": total_independent,
            "assessable_independent_sources": assessable_independent,
            "terminal_roots": root_labels,
        }

        for e in group_entries:
            eid = str(e["id"])
            entry_metrics[eid] = {
                "claim_group": cg,
                "independent_sources": total_independent,
                "assessable_independent_sources": assessable_independent,
                "terminal_roots": root_labels,
                "in_circular_citation": entry_in_cycle[eid],
            }

    return {
        "entry_metrics": entry_metrics,
        "claim_groups": claim_group_summary,
        "circular_citations": circular_sccs,
        "warnings": warnings,
    }


def validate_and_enrich_ledger(
    ledger_data: Dict[str, Any],
    whitelist_data: Optional[Dict[str, Any]] = None,
    strict_credibility_gate: bool = True,
) -> Tuple[Dict[str, Any], List[str]]:
    """校验全部台账记录的 15 字段完整性、白名单跨界降级、双轴评级与独立源硬门禁，并回写计算后的独立源计数。
    Validate 15-field schema, apply whitelist domain scoping, enforce dual-axis rating & `x1`
    independent-source iron gate, and enrich entries with graph-computed `independent_sources`.
    """
    if not isinstance(ledger_data, dict) or not isinstance(ledger_data.get("entries"), list):
        raise LedgerValidationError(["台账 JSON 顶层必须包含 `entries` 列表 / Missing `entries` list."])

    entries: List[Dict[str, Any]] = ledger_data["entries"]
    errors: List[str] = []
    warnings: List[str] = []
    seen_ids: Set[str] = set()

    # 第一遍：单条目字段、格式、无主体源与白名单作用域检查
    # Pass 1: Per-entry field completeness, format, anonymous-placeholder, and whitelist checks
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            errors.append(f"entries[{idx}] 不是 JSON 对象 / Entry is not a JSON object.")
            continue

        eid = str(entry.get("id", "")).strip() or f"#idx-{idx}"
        if eid in seen_ids:
            errors.append(f"[{eid}] 台账 ID 重复 / Duplicate ledger entry ID: {eid}")
        seen_ids.add(eid)

        for field in REQUIRED_ENTRY_FIELDS:
            val = entry.get(field)
            if field == "pir_id":
                if not normalize_pir_list(val):
                    errors.append(f"[{eid}] 缺少必填关联需求字段 `pir_id` / Missing `pir_id`.")
                continue
            if val is None or str(val).strip() == "":
                errors.append(f"[{eid}] 缺少 15 字段必填项 `{field}` / Missing required field `{field}`.")

        src_name = str(entry.get("source_name", "")).strip()
        for pat in VAGUE_SOURCE_PATTERNS:
            if src_name and re.match(pat, src_name, flags=re.IGNORECASE):
                errors.append(
                    f"[{eid}] `source_name` 不得填写无主体模糊来源「{src_name}」，必须具体到发布机构或账号 / "
                    f"Unattributed vague source_name '{src_name}' is prohibited."
                )
                break

        rel = str(entry.get("source_reliability", "")).strip().upper()
        cred = str(entry.get("info_credibility", "")).strip()
        if rel not in VALID_RELIABILITY:
            errors.append(
                f"[{eid}] 来源可靠性等级 `{rel}` 非法，必须为 A–F 独立单字母 / "
                f"Invalid source_reliability '{rel}' (must be A-F)."
            )
        else:
            entry["source_reliability"] = rel

        if cred not in VALID_CREDIBILITY:
            errors.append(
                f"[{eid}] 信息可信度等级 `{cred}` 非法，必须为 1–6 独立数字（严禁两轴合并或取均值）/ "
                f"Invalid info_credibility '{cred}' (must be 1-6)."
            )
        else:
            entry["info_credibility"] = cred

        tier = str(entry.get("source_tier", "T1")).strip().upper()
        if tier not in VALID_TIERS:
            errors.append(
                f"[{eid}] `source_tier` 值 `{tier}` 非法，必须为 T0 / T1 / T2 / "
                f"Invalid source_tier '{tier}'."
            )
        else:
            entry["source_tier"] = tier

        url = str(entry.get("url", "")).strip()
        if url and not (url.startswith("http://") or url.startswith("https://")):
            errors.append(
                f"[{eid}] `url` 必须为可回溯的 http(s) 一手链接，当前值：`{url}` / "
                f"Invalid URL scheme on '{url}'."
            )

        for date_field in ("published_date", "fetched_date"):
            dval = str(entry.get(date_field, "")).strip()
            if dval and not DATE_PREFIX_RE.match(dval):
                errors.append(
                    f"[{eid}] `{date_field}` 格式必须以 YYYY-MM-DD 开头，当前值：`{dval}` / "
                    f"Date field `{date_field}` must start with YYYY-MM-DD."
                )

        # 白名单匹配与跨领域强行降级检查 / Whitelist matching & out-of-domain auto-downgrade check
        wl_eval = config_loader.evaluate_whitelist_source(
            source_name=src_name,
            url=url,
            topic_domain=str(entry.get("topic_domain", "")),
            whitelist_data=whitelist_data,
        )
        if wl_eval:
            entry["_whitelist_meta"] = wl_eval
            if not wl_eval["in_allowed_domain"] and rel in {"A", "B"}:
                errors.append(
                    f"[{eid}] 白名单信源「{src_name}」当前议题领域 `{entry.get('topic_domain', '未声明')}` "
                    f"不在其授权领域 {wl_eval['allowed_domains']} 内，必须按跨界规则降级为 "
                    f"`{wl_eval['out_of_domain_reliability']}`（当前误标为 `{rel}`）/ "
                    f"Whitelisted source '{src_name}' used outside allowed_domains must downgrade."
                )

    if errors:
        raise LedgerValidationError(errors, warnings)

    # 第二遍：运行引用有向图分析，计算真实独立源计数并执行 `x1` 硬性门禁
    # Pass 2: Citation graph analysis, independent-source override, and hard `x1` gate
    graph_res = analyze_citation_independence(entries)
    warnings.extend(graph_res["warnings"])

    for entry in entries:
        eid = str(entry["id"])
        metrics = graph_res["entry_metrics"][eid]
        computed_indep = metrics["independent_sources"]
        assessable_indep = metrics["assessable_independent_sources"]

        declared = entry.get("independent_sources")
        if declared is not None and int(declared) != computed_indep:
            warnings.append(
                f"[INDEP_COUNT_ADJUSTED] [{eid}] 手填独立印证数 ({declared}) 与引用图实算值 "
                f"({computed_indep}) 不符，已强制修正为实算值 {computed_indep}"
            )
        entry["independent_sources"] = computed_indep
        entry["_terminal_roots"] = metrics["terminal_roots"]

        if metrics["in_circular_citation"]:
            caveat_text = str(entry.get("caveats", "")).strip()
            if "循环引用" not in caveat_text:
                entry["caveats"] = (
                    "检测到循环引用链" if caveat_text in ("", "无") else f"{caveat_text}；检测到循环引用链"
                )

        # 硬性驳回：有效独立末端源 < 2 却标 `x1`（已由其他独立来源确认）
        # Hard Gate: info_credibility == "1" strictly requires >= 2 independent non-F terminal roots
        if strict_credibility_gate and entry["info_credibility"] == "1" and assessable_indep < 2:
            errors.append(
                f"[{eid}] 评级违规（单源/同源禁标 x1）：当前评级为 `{entry['source_reliability']}1`，"
                f"但经引用图归并后的有效独立末端信源数仅为 {assessable_indep} "
                f"（末端根：{metrics['terminal_roots']}）。按 Admiralty 规范，独立源 < 2 最高只能标 `x2`！"
            )

    if errors:
        raise LedgerValidationError(errors, warnings)

    ledger_data["updated_at"] = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    ledger_data["graph_summary"] = {
        "total_entries": len(entries),
        "total_claim_groups": len(graph_res["claim_groups"]),
        "circular_citation_count": len(graph_res["circular_citations"]),
    }
    return ledger_data, warnings


def compute_pir_quota_gaps(
    ledger_data: Dict[str, Any],
    expected_pirs: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """计算每条 PIR 的信源分层覆盖度与配额缺口（目标：每条 PIR >= 1 个 T0 + >= 2 个彼此独立的 T1）。
    Compute per-PIR source tier coverage against quota (`>= 1 T0` and `>= 2 independent T1`).

    实现原理 / Implementation Principle:
    不能简单统计 `source_tier == 'T1'` 的行数（否则 3 家互抄通稿的 T1 媒体会骗过配额检查）！
    本函数基于引用图缩点与同源并查集，在每条 PIR 内部对所有非 x5/x6 有效条目的**末端实源簇**按层级
    去重计数，确保 `independent_t1_count` 代表真正彼此独立的 T1 源头数。
    """
    entries: List[Dict[str, Any]] = ledger_data.get("entries", [])
    graph_res = analyze_citation_independence(entries)

    pir_ids: List[str] = []
    if expected_pirs:
        for p in expected_pirs:
            if p and p not in pir_ids:
                pir_ids.append(p)
    for e in entries:
        for p in normalize_pir_list(e.get("pir_id")):
            if p not in pir_ids:
                pir_ids.append(p)
    pir_ids.sort()

    report: Dict[str, Any] = {}
    all_met = True

    for pir in pir_ids:
        pir_entries = [
            e for e in entries
            if pir in normalize_pir_list(e.get("pir_id"))
            and str(e.get("info_credibility", "")) not in {"5", "6"}
        ]
        # 单独在该 PIR 子集上对 T0 与 T1 源做同源去重计数
        # Count distinct independent roots per tier within this PIR
        tier_entries: Dict[str, List[Dict[str, Any]]] = {"T0": [], "T1": [], "T2": []}
        for e in pir_entries:
            t = str(e.get("source_tier", "T1")).upper()
            if t in tier_entries:
                # 构造同一虚拟归组以利用 analyze_citation_independence 的完整图+文本去重能力
                cloned = dict(e)
                cloned["claim_group"] = f"__PIR_QUOTA_{pir}_{t}__"
                tier_entries[t].append(cloned)

        # 为了不丢失跨层引用（例如 T1 媒体实为转述 T0 官方公报，此时该 T1 不应算作独立于 T0 的额外独立源！）
        # Crucial Tradecraft Check: If a T1 article merely cites a T0 official notice already in
        # the ledger, its terminal root IS that T0 notice, NOT an independent T1 corroboration!
        combined_subset: List[Dict[str, Any]] = []
        id_to_tier: Dict[str, str] = {}
        for e in entries:
            cloned = dict(e)
            cloned["claim_group"] = f"__PIR_ALL_{pir}__"
            combined_subset.append(cloned)
            id_to_tier[str(e["id"])] = str(e.get("source_tier", "T1")).upper()

        pir_entry_ids = {str(e["id"]) for e in pir_entries}
        sub_graph = analyze_citation_independence(combined_subset) if combined_subset else None

        # 精确统计落在该 PIR 下的独立 T0 根簇与独立 T1 根簇
        t0_roots: Set[str] = set()
        t1_roots: Set[str] = set()
        t2_count = len(tier_entries["T2"])

        if pir_entries:
            # 对该 PIR 关联条目加上其引用的所有上游条目建子图
            relevant_ids = set(pir_entry_ids)
            by_id = {str(e["id"]): e for e in entries}
            queue = list(pir_entry_ids)
            while queue:
                curr = queue.pop()
                e_obj = by_id.get(curr)
                if not e_obj:
                    continue
                cites = e_obj.get("cites") or []
                if isinstance(cites, str):
                    cites = [x.strip() for x in cites.split(",") if x.strip()]
                for target in cites:
                    if target in by_id and target not in relevant_ids:
                        relevant_ids.add(target)
                        queue.append(target)

            pir_subgraph_entries = []
            for rid in sorted(relevant_ids):
                cloned = dict(by_id[rid])
                cloned["claim_group"] = f"__PIR_SUB_{pir}__"
                pir_subgraph_entries.append(cloned)

            sg = analyze_citation_independence(pir_subgraph_entries)
            # 对每个终端根标签判断其真实源头层级：若根含 T0 但无独立 T1 源头，则只计入 T0，不虚增 T1！
            # Classify each distinct merged terminal root by its origin tier
            roots = sg["claim_groups"].get(f"__PIR_SUB_{pir}__", {}).get("terminal_roots", [])
            for r_label in roots:
                member_tokens = re.split(r"[+/]", r_label)
                member_tiers = {
                    id_to_tier[m] for m in member_tokens if m in id_to_tier
                }
                # 仅当该根簇被本 PIR 的条目直接或间接命中时才计入
                if "T0" in member_tiers:
                    t0_roots.add(r_label)
                elif "T1" in member_tiers:
                    t1_roots.add(r_label)
                elif any(m not in id_to_tier for m in member_tokens):
                    # 指向台账外具名通讯社/机构的外部根默认视作 T1
                    t1_roots.add(r_label)

        missing_t0 = max(0, 1 - len(t0_roots))
        missing_t1 = max(0, 2 - len(t1_roots))
        quota_met = (missing_t0 == 0) and (missing_t1 == 0)
        if not quota_met:
            all_met = False

        actions: List[str] = []
        if missing_t0 > 0:
            actions.append(f"需补采至少 {missing_t0} 个 T0 一手源（官方公报/立法原文/财报/物理遥感）")
        if missing_t1 > 0:
            actions.append(f"需补采至少 {missing_t1} 个彼此独立的 T1 优质二手源（注意排除同源通稿转载）")
        if not pir_entries and t2_count == 0:
            actions.append("当前该 PIR 尚无任何有效入账证据")
        elif len(t0_roots) == 0 and len(t1_roots) == 0 and t2_count > 0:
            actions.append("警告：当前仅停留在 T2 三手/社媒线索层，严禁据此形成正文判断！")

        report[pir] = {
            "quota_met": quota_met,
            "independent_t0_count": len(t0_roots),
            "independent_t1_count": len(t1_roots),
            "t2_entry_count": t2_count,
            "missing_t0": missing_t0,
            "missing_t1": missing_t1,
            "t0_roots": sorted(t0_roots),
            "t1_roots": sorted(t1_roots),
            "next_collection_actions": actions,
        }
        _ = sub_graph  # keep reference clean

    return {
        "all_pirs_quota_met": all_met if pir_ids else False,
        "total_pirs_checked": len(pir_ids),
        "pir_status": report,
    }


def export_markdown_tables(ledger_data: Dict[str, Any]) -> str:
    """一键从 ledger.json 渲染标准附录 B（15 字段事件台账）与附录 C（来源评级表）Markdown。
    Export standardized Appendix B (15-column Event Ledger) & Appendix C (Source Rating Table).
    """
    entries: List[Dict[str, Any]] = ledger_data.get("entries", [])

    def esc(val: Any) -> str:
        return str(val if val is not None else "").replace("|", "\\|").replace("\n", " ").strip()

    lines: List[str] = [
        "## 附录 B · 事件台账",
        "",
        "| ID | 事件时间（当地） | UTC+8 | 地点 | 行为体 | 事件描述 | 来源方 | 来源等级 | 信息评级 | 独立印证数 | URL | 发布日 / 抓取日 | 关联 PIR | 核验手段 | 存疑点 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]

    source_summary: Dict[str, Dict[str, str]] = {}
    for e in entries:
        pir_str = " / ".join(normalize_pir_list(e.get("pir_id")))
        pub_fetch = f"{esc(e.get('published_date'))} / {esc(e.get('fetched_date'))}"
        wl_meta = e.get("_whitelist_meta")
        src_display = esc(e.get("source_name"))
        if wl_meta and wl_meta.get("in_allowed_domain"):
            tag = wl_meta.get("report_tag", "（用户白名单指定源）")
            if tag not in src_display:
                src_display = f"{src_display}{tag}"

        lines.append(
            f"| {esc(e.get('id'))} | {esc(e.get('event_time_local'))} | {esc(e.get('event_time_utc8'))} | "
            f"{esc(e.get('location'))} | {esc(e.get('actors'))} | {esc(e.get('description'))} | "
            f"{src_display} | {esc(e.get('source_reliability'))} | {esc(e.get('info_credibility'))} | "
            f"{esc(e.get('independent_sources'))} | {esc(e.get('url'))} | {pub_fetch} | "
            f"{esc(pir_str)} | {esc(e.get('verification_method'))} | {esc(e.get('caveats'))} |"
        )

        src_key = src_display
        if src_key not in source_summary:
            source_summary[src_key] = {
                "name": src_display,
                "tier": esc(e.get("source_tier", "T1")),
                "reliability": esc(e.get("source_reliability")),
                "rationale": esc(e.get("rating_rationale", "按历史记录与一手可核查性定级")),
                "bias": esc(e.get("known_bias", "未注明结构性偏向")),
                "scope": esc(e.get("usage_scope", "事实核验与交叉印证")),
            }

    lines.extend([
        "",
        "## 附录 C · 来源评级表",
        "",
        "| # | 机构/个人 | 类型 | 等级 | 定级理由 | 已知偏向 | 使用范围 |",
        "|---|---|---|---|---|---|---|",
    ])
    for idx, s in enumerate(source_summary.values(), start=1):
        lines.append(
            f"| {idx} | {s['name']} | {s['tier']} | {s['reliability']} | "
            f"{s['rationale']} | {s['bias']} | {s['scope']} |"
        )

    return "\n".join(lines) + "\n"


def load_ledger_file(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"台账文件不存在 / Ledger file not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def save_ledger_file(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build_arg_parser(subparser: Optional[argparse.ArgumentParser] = None) -> argparse.ArgumentParser:
    ap = subparser or argparse.ArgumentParser(
        description="OSINT 15 字段事件台账与引用图独立源引擎 / Ledger & Citation Graph Engine"
    )
    sub = ap.add_subparsers(dest="ledger_action", required=True)

    p_init = sub.add_parser("init", help="初始化空 ledger.json / Initialize empty ledger.json")
    p_init.add_argument("--file", default="ledger.json", help="台账 JSON 路径")
    p_init.add_argument("--force", action="store_true", help="覆盖已有文件")

    p_add = sub.add_parser("add", help="新增或更新台账记录并立即执行图校验 / Add or upsert entry")
    p_add.add_argument("--file", default="ledger.json", help="台账 JSON 路径")
    p_add.add_argument("--entry-json", default="", help="单条或数组 JSON 字符串")
    p_add.add_argument("--entry-file", default="", help="包含单条或数组条目的 JSON 文件路径")
    p_add.add_argument("--whitelist", default="", help="可选外部 whitelist.json 路径")

    p_val = sub.add_parser("validate", help="校验全表字段、双轴评级与独立源计数 / Validate ledger")
    p_val.add_argument("--file", default="ledger.json", help="台账 JSON 路径")
    p_val.add_argument("--whitelist", default="", help="可选外部 whitelist.json 路径")
    p_val.add_argument("--write-back", action="store_true", help="将实算独立源计数回写落盘")

    p_gaps = sub.add_parser("gaps", help="输出每条 PIR 的 T0/T1 配额缺口导航 / Report PIR quota gaps")
    p_gaps.add_argument("--file", default="ledger.json", help="台账 JSON 路径")
    p_gaps.add_argument("--pirs", default="", help="逗号分隔的目标 PIR 清单，如 PIR-1,PIR-2")
    p_gaps.add_argument("--require-met", action="store_true", help="若存在未达标 PIR 则返回退出码 2")

    p_exp = sub.add_parser("export", help="导出附录 B/C 标准 Markdown 表格 / Export Markdown tables")
    p_exp.add_argument("--file", default="ledger.json", help="台账 JSON 路径")
    p_exp.add_argument("-o", "--output", default="", help="输出 Markdown 文件路径（省略则打到 stdout）")

    return ap


def run_cli(args: argparse.Namespace) -> int:
    config_loader.load_osint_config()
    action = args.ledger_action
    ledger_path = Path(args.file)

    if action == "init":
        if ledger_path.exists() and not args.force:
            print(f"[错误] 台账已存在（加 --force 可覆盖）：{ledger_path}", file=sys.stderr)
            return 1
        skeleton = {
            "schema_version": "2.0",
            "created_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            "entries": [],
        }
        save_ledger_file(ledger_path, skeleton)
        print(f"[完成] 已初始化空台账：{ledger_path}")
        return 0

    if action == "add":
        if not args.entry_json and not args.entry_file:
            print("[错误] 必须提供 --entry-json 或 --entry-file", file=sys.stderr)
            return 2
        raw_payload = (
            Path(args.entry_file).read_text(encoding="utf-8")
            if args.entry_file
            else args.entry_json
        )
        incoming = json.loads(raw_payload)
        new_items = incoming if isinstance(incoming, list) else [incoming]

        if ledger_path.exists():
            data = load_ledger_file(ledger_path)
        else:
            data = {
                "schema_version": "2.0",
                "created_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                "entries": [],
            }

        existing_index = {str(e.get("id")): i for i, e in enumerate(data.get("entries", []))}
        for item in new_items:
            eid = str(item.get("id", "")).strip()
            if eid and eid in existing_index:
                data["entries"][existing_index[eid]] = item
            else:
                data.setdefault("entries", []).append(item)
                if eid:
                    existing_index[eid] = len(data["entries"]) - 1

        wl = config_loader.load_whitelist(args.whitelist or None)
        try:
            validated, warnings = validate_and_enrich_ledger(data, whitelist_data=wl)
        except LedgerValidationError as exc:
            for w in exc.warnings:
                print(f"[警告] {w}", file=sys.stderr)
            for err in exc.errors:
                print(f"[拦截] {err}", file=sys.stderr)
            return 1

        save_ledger_file(ledger_path, validated)
        for w in warnings:
            print(f"[警告] {w}", file=sys.stderr)
        print(f"[完成] 已写入并通过图校验，当前共 {len(validated['entries'])} 条记录 -> {ledger_path}")
        return 0

    if action == "validate":
        data = load_ledger_file(ledger_path)
        wl = config_loader.load_whitelist(args.whitelist or None)
        try:
            validated, warnings = validate_and_enrich_ledger(data, whitelist_data=wl)
        except LedgerValidationError as exc:
            for w in exc.warnings:
                print(f"[警告] {w}", file=sys.stderr)
            for err in exc.errors:
                print(f"[拦截] {err}", file=sys.stderr)
            return 1

        if args.write_back:
            save_ledger_file(ledger_path, validated)
        for w in warnings:
            print(f"[警告] {w}", file=sys.stderr)
        print(
            f"[通过] 台账校验合格：共 {len(validated['entries'])} 条记录，"
            f"{validated['graph_summary']['total_claim_groups']} 个断言组，"
            f"循环引用 {validated['graph_summary']['circular_citation_count']} 处。"
        )
        return 0

    if action == "gaps":
        data = load_ledger_file(ledger_path)
        expected = [x.strip() for x in args.pirs.split(",") if x.strip()] if args.pirs else None
        gap_res = compute_pir_quota_gaps(data, expected_pirs=expected)
        print(json.dumps(gap_res, ensure_ascii=False, indent=2))
        if args.require_met and not gap_res["all_pirs_quota_met"]:
            return 2
        return 0

    if action == "export":
        data = load_ledger_file(ledger_path)
        wl = config_loader.load_whitelist()
        try:
            validated, _ = validate_and_enrich_ledger(data, whitelist_data=wl)
        except LedgerValidationError as exc:
            for err in exc.errors:
                print(f"[拦截] 导出失败，台账存在违规项：{err}", file=sys.stderr)
            return 1
        md = export_markdown_tables(validated)
        if args.output:
            out_p = Path(args.output)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(md, encoding="utf-8")
            print(f"[完成] 已导出附录 B/C 表格：{out_p}")
        else:
            sys.stdout.write(md)
        return 0

    return 2


def main(argv: Optional[List[str]] = None) -> int:
    ap = build_arg_parser()
    args = ap.parse_args(argv)
    try:
        return run_cli(args)
    except (FileNotFoundError, json.JSONDecodeError, ValueError) as exc:
        print(f"[错误] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
