#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""阶段 2 内置轻量原文抓取、清洗存证与三态分流前哨 / Built-in Lightweight Source Fetcher (`fetch_source.py`).

开源架构参考声明 / Open-Source Architectural Acknowledgment:
- 本模块的「DOM 噪声子树剪枝 + 面向大模型的纯净 Markdown 提纯（LLM-friendly Clean Markdown Extraction）」
  设计理念参考了 Crawl4AI 项目（https://github.com/unclecode/crawl4ai, by UncleCode, Apache-2.0 License）。
- 本文件全部代码均为 100% Python 3 标准库（`urllib` + `html.parser` + `hashlib`）独立实现，零第三方依赖。
  Inspired by Crawl4AI's heuristic DOM pruning and LLM-friendly Markdown extraction philosophy,
  implemented independently from scratch using 100% Python 3 standard library modules.

核心三态退出码契约 / Deterministic 3-State Exit-Code Contract:
- `EXIT 0  (OK)`                : 静态正文达标，完成发布日提取、PIR 时间窗防旧闻比对与 SHA256 快照存证。
                                  Static body extracted, publication date verified, SHA256 archived.
- `EXIT 10 (ESCALATE_TO_AGENT)` : 前端动态渲染空壳页（SPA）或 PDF/图像二进制原件，升级交由上层运行环境组件接管。
                                  JS-rendered SPA shell or binary document; escalates to Agent Runtime tools.
- `EXIT 20 (BLOCKED_RECORD_GAP)`: 命中 401/403 登录鉴权、付费墙或 CAPTCHA/Turnstile 人机挑战，立即触发合规熔断，
                                  严禁绕过，自动登记至 `gaps.json` 并引导横向转向检索 T0 公开原件。
                                  Access control / paywall / CAPTCHA detected; circuit-breaks immediately,
                                  logs structural gap to `gaps.json`, and instructs lateral source pivoting.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import hashlib
import json
import mimetypes
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import config_loader  # noqa: E402

EXIT_OK = 0
EXIT_ESCALATE = 10
EXIT_BLOCKED = 20

ENGINE_DISPLAY_NAME = "内置轻量引擎"
UA = "Mozilla/5.0 (compatible; OSINT-Desk/2.0; +https://github.com/Sij-modpe/global-osint-desk)"
CST = timezone(timedelta(hours=8))

# 需要整棵子树剪枝的无关/噪声 HTML 标签 / Boilerplate & non-content tags pruned with their entire subtree
PRUNE_TAGS = {
    "script", "style", "noscript", "svg", "canvas", "iframe",
    "nav", "footer", "aside", "form", "button", "select", "dialog",
}

# 典型边栏、弹窗、广告、Cookie 横幅的 class/id 噪声特征词（注意避免误杀 article-header 等正文容器）
# Heuristic class/id tokens identifying navigation chrome, cookie banners, ads, and widgets
NOISE_ATTR_RE = re.compile(
    r"(?:^|[\s_-])(?:navbar|nav-menu|site-footer|sidebar|cookie-banner|cookie-consent|"
    r"gdpr|popup|modal|newsletter|share-buttons|social-share|related-posts|ad-slot|"
    r"advertisement|breadcrumb|comment-section)(?:$|[\s_-])",
    re.IGNORECASE,
)

# 反爬人机挑战与验证码特征正则 / Anti-bot challenge & CAPTCHA signatures
ANTIBOT_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("Cloudflare Turnstile 人机验证", re.compile(r"cf-turnstile|challenges\.cloudflare\.com/turnstile", re.I)),
    ("Cloudflare 访问拦截挑战", re.compile(r"Just a moment\.\.\.|Attention Required!\s*\|\s*Cloudflare|__cf_chl_opt", re.I)),
    ("人机身份验证挑战 (CAPTCHA)", re.compile(r"Verify you are human|g-recaptcha|h-captcha|arkose-labs|datadome", re.I)),
    ("WAF 访问拒绝拦截", re.compile(r"<title>\s*(?:403\s+Forbidden|Access\s+Denied)\s*</title>", re.I)),
]

# 硬付费墙与订阅拦截特征（仅在提取正文被截断较短时判定为硬墙）
# Hard-paywall signatures evaluated when extracted article body is truncated
PAYWALL_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("JSON-LD 声明非免费受限内容", re.compile(r'"isAccessibleForFree"\s*:\s*(?:false|"false"|"False")')),
    ("订阅付费墙拦截", re.compile(r"Subscribe to continue reading|This article is for subscribers only|paywall-container|id=[\"']paywall[\"']", re.I)),
]

BINARY_CONTENT_PREFIXES = (
    "application/pdf",
    "application/msword",
    "application/vnd.",
    "application/zip",
    "image/",
    "audio/",
    "video/",
)

META_DATE_KEYS = {
    "article:published_time",
    "og:published_time",
    "pubdate",
    "publishdate",
    "publish_date",
    "dc.date",
    "dc.date.issued",
    "dcterms.created",
    "dcterms.issued",
    "sailthru.date",
    "parsely-pub-date",
    "datepublished",
    "date",
}

ISO_DATE_EXTRACT_RE = re.compile(r"(20\d{2})[-/](\d{2})[-/](\d{2})")


def _normalize_date_str(raw_val: str) -> Optional[str]:
    """将各类 ISO / RFC / 斜杠时间戳归一化提取为 YYYY-MM-DD。
    Normalize heterogeneous timestamp strings into `YYYY-MM-DD`.
    """
    if not raw_val:
        return None
    m = ISO_DATE_EXTRACT_RE.search(raw_val.strip())
    if not m:
        return None
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if 1 <= month <= 12 and 1 <= day <= 31:
        return f"{year:04d}-{month:02d}-{day:02d}"
    return None


def _extract_date_from_jsonld(obj: Any) -> Optional[str]:
    """递归检索 JSON-LD 结构中的 datePublished / dateCreated / uploadDate。
    Recursively search JSON-LD graphs for publication timestamp fields.
    """
    if isinstance(obj, dict):
        for key in ("datePublished", "dateCreated", "uploadDate"):
            if key in obj and isinstance(obj[key], str):
                norm = _normalize_date_str(obj[key])
                if norm:
                    return norm
        for val in obj.values():
            found = _extract_date_from_jsonld(val)
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _extract_date_from_jsonld(item)
            if found:
                return found
    return None


class _CleanMarkdownExtractor(HTMLParser):
    """纯标准库启发式 DOM 剪枝与 HTML -> 纯净 Markdown 转换状态机。
    Pure-stdlib heuristic DOM pruner and HTML-to-clean-Markdown state machine.

    实现原理 / Implementation Principle:
    1. 维护跳过栈（`_skip_stack`）：一旦进入 `PRUNE_TAGS`（如 `nav`/`footer`/`script`）或命中噪声属性
       （如 `cookie-banner`/`sidebar`）的节点，整棵子树文本一律丢弃，直到匹配的闭合标签弹出；
       同时在跳过 `<script type="application/ld+json">` 正文渲染前，单独捕获其中的结构化元数据用于核验发布日期。
    2. 结构化块转换：保留标题层级（`#`–`######`）、段落换行、列表项（`- `）、引用块（`> `）、
       超链接绝对地址还原（`[文本](绝对URL)`）以及二维表格（`| col |`），为上层模型提供高信噪比输入。
    """

    def __init__(self, base_url: str = "") -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.title: str = ""
        self.meta_dates: List[str] = []
        self.time_dates: List[str] = []
        self.jsonld_blocks: List[str] = []

        self._in_title = False
        self._in_jsonld = False
        self._jsonld_buf: List[str] = []

        # 剪枝深度栈：记录被剪枝标签名以便对称闭合 / Stack of pruned tag names
        self._skip_stack: List[str] = []

        self._chunks: List[str] = []
        self._in_link = False
        self._link_href = ""
        self._link_text_buf: List[str] = []

        self._in_table = False
        self._table_rows: List[List[str]] = []
        self._curr_row: Optional[List[str]] = None
        self._curr_cell: Optional[List[str]] = None

    def _emit(self, text: str) -> None:
        if self._curr_cell is not None:
            self._curr_cell.append(text)
        elif self._in_link:
            self._link_text_buf.append(text)
        else:
            self._chunks.append(text)

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs if k}

        # 即使外层被剪枝也不应漏掉 head 中的 meta 发布日期
        if t == "meta":
            key = (
                attr_map.get("property")
                or attr_map.get("name")
                or attr_map.get("itemprop")
                or ""
            ).strip().lower()
            content = attr_map.get("content", "").strip()
            if key in META_DATE_KEYS and content:
                norm = _normalize_date_str(content)
                if norm:
                    self.meta_dates.append(norm)
            return

        if t == "time":
            dt_val = attr_map.get("datetime", "").strip()
            norm = _normalize_date_str(dt_val)
            if norm:
                self.time_dates.append(norm)

        if self._skip_stack:
            # 处于被剪枝子树内部：对于非自闭合标签同步压栈维持闭合配对
            if t not in {"br", "hr", "img", "input", "meta", "link", "source"}:
                self._skip_stack.append(t)
            return

        if t == "title":
            self._in_title = True
            return

        if t == "script":
            stype = attr_map.get("type", "").lower()
            if "ld+json" in stype:
                self._in_jsonld = True
                self._jsonld_buf = []
            self._skip_stack.append(t)
            return

        if t in PRUNE_TAGS:
            self._skip_stack.append(t)
            return

        # 启发式噪声容器剪枝（仅对 div/section/header/ul 检查噪声 class/id，绝不误剪 main/article/body）
        if t in {"div", "section", "header", "ul"}:
            ident = f"{attr_map.get('class', '')} {attr_map.get('id', '')} {attr_map.get('role', '')}"
            if NOISE_ATTR_RE.search(ident) or attr_map.get("role", "").lower() in {"navigation", "banner", "contentinfo"}:
                self._skip_stack.append(t)
                return

        # 结构化 Markdown 元素起始处理
        if t in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            level = int(t[1])
            self._chunks.append(f"\n\n{'#' * level} ")
        elif t in {"p", "article", "section", "main"}:
            self._chunks.append("\n\n")
        elif t == "br":
            self._emit("\n")
        elif t == "hr":
            self._chunks.append("\n\n---\n\n")
        elif t == "blockquote":
            self._chunks.append("\n\n> ")
        elif t == "li":
            self._chunks.append("\n- ")
        elif t == "a":
            href = attr_map.get("href", "").strip()
            if href and not href.lower().startswith(("javascript:", "mailto:", "#")):
                self._in_link = True
                self._link_href = urllib.parse.urljoin(self.base_url, href) if self.base_url else href
                self._link_text_buf = []
        elif t == "table":
            self._in_table = True
            self._table_rows = []
        elif t == "tr" and self._in_table:
            self._curr_row = []
        elif t in {"td", "th"} and self._curr_row is not None:
            self._curr_cell = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = False
            return

        if self._skip_stack:
            if t == "script" and self._in_jsonld:
                self._in_jsonld = False
                raw_j = "".join(self._jsonld_buf).strip()
                if raw_j:
                    self.jsonld_blocks.append(raw_j)
            # 从栈顶回溯弹出最近匹配的同名开标签（容忍部分网页未严格闭合的内嵌标签）
            if t in self._skip_stack:
                while self._skip_stack:
                    popped = self._skip_stack.pop()
                    if popped == t:
                        break
            return

        if t in {"h1", "h2", "h3", "h4", "h5", "h6", "p", "blockquote"}:
            self._chunks.append("\n\n")
        elif t == "a" and self._in_link:
            self._in_link = False
            anchor = re.sub(r"\s+", " ", "".join(self._link_text_buf)).strip()
            if anchor:
                self._emit(f"[{anchor}]({self._link_href})")
            self._link_href = ""
            self._link_text_buf = []
        elif t in {"td", "th"} and self._curr_cell is not None and self._curr_row is not None:
            cell_txt = re.sub(r"\s+", " ", "".join(self._curr_cell)).strip().replace("|", "｜")
            self._curr_row.append(cell_txt)
            self._curr_cell = None
        elif t == "tr" and self._curr_row is not None:
            if any(self._curr_row):
                self._table_rows.append(self._curr_row)
            self._curr_row = None
        elif t == "table" and self._in_table:
            self._in_table = False
            if self._table_rows:
                col_count = max(len(r) for r in self._table_rows)
                md_table: List[str] = ["\n\n"]
                for r_idx, row in enumerate(self._table_rows):
                    padded = row + [""] * (col_count - len(row))
                    md_table.append("| " + " | ".join(padded) + " |\n")
                    if r_idx == 0:
                        md_table.append("|" + "|".join(["---"] * col_count) + "|\n")
                md_table.append("\n")
                self._chunks.append("".join(md_table))
            self._table_rows = []

    def handle_data(self, data: str) -> None:
        if self._in_jsonld:
            self._jsonld_buf.append(data)
            return
        if self._in_title:
            self.title += data
            return
        if self._skip_stack:
            return
        if not data:
            return
        collapsed = re.sub(r"[ \t\r\f\v]+", " ", data)
        if "\n" in collapsed:
            collapsed = re.sub(r"\s*\n\s*", " ", collapsed)
        self._emit(collapsed)

    def get_clean_markdown(self) -> str:
        raw = "".join(self._chunks)
        # 清理多余空格与超过两行的连续空行 / Collapse redundant blank lines
        lines = [line.strip() for line in raw.splitlines()]
        cleaned_lines: List[str] = []
        blank_streak = 0
        for ln in lines:
            if not ln:
                blank_streak += 1
                if blank_streak <= 1:
                    cleaned_lines.append("")
            else:
                blank_streak = 0
                cleaned_lines.append(ln)
        return "\n".join(cleaned_lines).strip()

    def resolve_published_date(self, fallback_url: str = "") -> Optional[str]:
        """按可靠性级联提取真实发布日期：JSON-LD > Meta 标签 > <time> 标签 > URL 路径日期。
        Cascade publication date resolution: JSON-LD > OpenGraph/Meta > <time> > URL date pattern.
        """
        for block in self.jsonld_blocks:
            try:
                parsed = json.loads(block)
                found = _extract_date_from_jsonld(parsed)
                if found:
                    return found
            except json.JSONDecodeError:
                m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', block)
                if m:
                    norm = _normalize_date_str(m.group(1))
                    if norm:
                        return norm
        if self.meta_dates:
            return self.meta_dates[0]
        if self.time_dates:
            return self.time_dates[0]
        if fallback_url:
            norm = _normalize_date_str(fallback_url)
            if norm:
                return norm
        return None


def extract_clean_markdown_and_meta(html_text: str, base_url: str = "") -> Dict[str, Any]:
    """对外公开的 HTML 正文提纯与发布日提取接口 / Public HTML-to-Clean-Markdown extraction API."""
    parser = _CleanMarkdownExtractor(base_url=base_url)
    parser.feed(html_text)
    parser.close()
    md = parser.get_clean_markdown()
    # 计算去除 Markdown 链接 URL 后的纯文字净字数，防止导航链接虚增字数骗过 SPA 空壳检测
    # Measure net prose length after stripping Markdown link URLs to accurately detect empty SPA shells
    prose_only = re.sub(r"\[([^\]]*)\]\([^)]+\)", r"\1", md)
    prose_only = re.sub(r"[#>*_`|~\-\s]+", "", prose_only)
    return {
        "title": re.sub(r"\s+", " ", parser.title).strip(),
        "markdown": md,
        "net_char_count": len(prose_only),
        "published_date": parser.resolve_published_date(fallback_url=base_url),
    }


def detect_access_restriction(
    status_code: int,
    html_text: str,
    net_char_count: int,
) -> Optional[str]:
    """检测 HTTP 鉴权错误、人机验证挑战（CAPTCHA/Turnstile）或硬付费墙拦截。
    Detect HTTP auth blocks, anti-bot CAPTCHAs/Turnstile challenges, or hard paywalls.
    """
    if status_code in {401, 402, 403, 407, 451}:
        return f"HTTP {status_code} 访问鉴权或权限拒绝"

    head_sample = html_text[:30000]
    for label, pattern in ANTIBOT_PATTERNS:
        if pattern.search(head_sample) and net_char_count < 500:
            return label

    if status_code == 429:
        return "HTTP 429 站点速率限制保护"

    for label, pattern in PAYWALL_PATTERNS:
        if pattern.search(html_text) and net_char_count < 600:
            return label

    return None


def record_structural_gap(run_dir: Optional[Path], url: str, reason: str) -> Optional[str]:
    """合规熔断时自动将受限 URL 记入运行目录的 gaps.json（按 URL 去重）。
    Append blocked URL metadata into `<run_dir>/gaps.json` upon `EXIT 20` circuit-break.
    """
    if run_dir is None:
        return None
    run_dir.mkdir(parents=True, exist_ok=True)
    gaps_path = run_dir / "gaps.json"
    if gaps_path.is_file():
        try:
            data = json.loads(gaps_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {"schema_version": "1.0", "blocked_sources": []}
    else:
        data = {"schema_version": "1.0", "blocked_sources": []}

    blocked: List[Dict[str, Any]] = data.setdefault("blocked_sources", [])
    existing_urls = {str(item.get("url")) for item in blocked}
    if url not in existing_urls:
        blocked.append(
            {
                "url": url,
                "reason": reason,
                "recorded_at": datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00"),
                "pivot_suggestion": "改搜原始发布机构公开官网公报（T0）、公开通讯社通稿（T1）或 Wayback 历史快照",
            }
        )
        gaps_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return str(gaps_path)


def lookup_wayback_snapshot(url: str, timeout: int = 8) -> Optional[str]:
    """查询互联网档案馆（Wayback Machine CDX API）最新 200 OK 公开存档快照地址。
    Query Internet Archive Wayback CDX API for the most recent HTTP-200 public snapshot.
    """
    cdx_api = (
        "https://web.archive.org/cdx/search/cdx?"
        + urllib.parse.urlencode(
            {
                "url": url,
                "output": "json",
                "fl": "timestamp,original",
                "filter": "statuscode:200",
                "limit": "-1",
            }
        )
    )
    opener = config_loader.build_url_opener()
    req = urllib.request.Request(cdx_api, headers={"User-Agent": UA})
    try:
        with opener.open(req, timeout=timeout) as resp:
            rows = json.loads(resp.read().decode("utf-8", "ignore"))
            if isinstance(rows, list) and len(rows) >= 2:
                ts, orig = rows[-1][0], rows[-1][1]
                return f"https://web.archive.org/web/{ts}/{orig}"
    except Exception:
        return None
    return None


def _decode_http_body(raw_bytes: bytes, content_encoding: str, content_type: str) -> str:
    enc = (content_encoding or "").lower()
    data = raw_bytes
    if enc == "gzip" or data[:2] == b"\x1f\x8b":
        try:
            data = gzip.decompress(data)
        except OSError:
            pass
    elif enc == "deflate":
        try:
            data = zlib.decompress(data, -zlib.MAX_WBITS)
        except zlib.error:
            pass

    charset = "utf-8"
    m = re.search(r"charset=([\w\-]+)", content_type or "", flags=re.I)
    if m:
        charset = m.group(1)
    try:
        return data.decode(charset, errors="replace")
    except LookupError:
        return data.decode("utf-8", errors="replace")


def fetch_and_classify(
    url: str,
    run_dir: Optional[Path] = None,
    pir_path: Optional[Path] = None,
    min_chars: int = 150,
    timeout: int = 20,
    check_wayback: bool = False,
    opener: Optional[urllib.request.OpenerDirector] = None,
) -> Dict[str, Any]:
    """执行单 URL 轻量抓取、正文提纯、时间窗防旧闻比对、SHA256 存证与三态分类。
    Execute lightweight HTTP fetch, clean Markdown extraction, PIR window check, SHA256 archiving,
    and deterministic 3-state (`0` / `10` / `20`) routing.
    """
    config_loader.load_osint_config()
    http_opener = opener or config_loader.build_url_opener()

    # 解析 PIR 时间窗起点用于旧闻自动预警
    window_start: Optional[str] = None
    resolved_pir = pir_path or ((run_dir / "pir.json") if run_dir else None)
    if resolved_pir and resolved_pir.is_file():
        try:
            pir_obj = json.loads(resolved_pir.read_text(encoding="utf-8"))
            ws = str((pir_obj.get("time_window") or {}).get("start", "")).strip()
            if len(ws) >= 10:
                window_start = ws[:10]
        except Exception:
            window_start = None

    evidence_dir = (run_dir / "evidence") if run_dir else (Path.cwd() / "evidence")

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Encoding": "gzip, deflate",
        },
    )

    raw_bytes = b""
    status_code = 0
    content_type = ""
    content_encoding = ""
    final_url = url

    try:
        with http_opener.open(req, timeout=timeout) as resp:
            status_code = getattr(resp, "status", 200) or 200
            raw_bytes = resp.read()
            content_type = resp.headers.get("Content-Type", "")
            content_encoding = resp.headers.get("Content-Encoding", "")
            final_url = resp.geturl() or url
    except urllib.error.HTTPError as exc:
        status_code = exc.code
        content_type = exc.headers.get("Content-Type", "") if exc.headers else ""
        content_encoding = exc.headers.get("Content-Encoding", "") if exc.headers else ""
        try:
            raw_bytes = exc.read()
        except Exception:
            raw_bytes = b""
    except Exception as exc:
        # 网络层超时/连接中断：不误判为合规付费墙，交由上层运行环境确认或切换代理
        return {
            "url": url,
            "final_url": final_url,
            "exit_code": EXIT_ESCALATE,
            "status": "ESCALATE_TO_AGENT",
            "engine": ENGINE_DISPLAY_NAME,
            "reason": f"网络传输异常 ({type(exc).__name__}: {exc})",
            "agent_directive": (
                "HTTP 静态层未提取到完整正文（前端动态渲染页面或二进制文档）。"
                "若当前运行环境具备浏览器渲染或文档解析组件，请接管读取并调用 ledger add 入账；"
                "若无相关组件，请横向改搜其他公开静态文本源。"
            ),
        }

    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    short_hash = sha256_hex[:12]
    ctype_lower = (content_type or "").split(";")[0].strip().lower()
    parsed_path_lower = urllib.parse.urlparse(final_url).path.lower()

    # 分支 1：先检查 HTTP 401/403 等明确访问拒绝
    if status_code in {401, 402, 403, 407, 429, 451}:
        decoded_err = _decode_http_body(raw_bytes, content_encoding, content_type) if raw_bytes else ""
        reason = detect_access_restriction(status_code, decoded_err, 0) or f"HTTP {status_code} 访问受限"
        gaps_file = record_structural_gap(run_dir, url, reason)
        return {
            "url": url,
            "final_url": final_url,
            "http_status": status_code,
            "exit_code": EXIT_BLOCKED,
            "status": "BLOCKED_RECORD_GAP",
            "engine": ENGINE_DISPLAY_NAME,
            "reason": reason,
            "gaps_file": gaps_file,
            "wayback_fallback": f"https://web.archive.org/web/*/{url}",
            "agent_directive": (
                "触发 OSINT 合规红线熔断（登录鉴权/付费墙/人机验证），已自动写入 gaps.json。"
                "严禁对该 URL 执行任何重试或绕过操作！请立即执行横向信源转向，改搜 T0 官方公开原件或公开通讯社报道。"
            ),
        }

    # 分支 2：非 HTML 二进制载体（PDF / Word / 图像等）-> 原件落盘存证并返回 EXIT 10 升级接管
    is_binary_doc = any(ctype_lower.startswith(p) for p in BINARY_CONTENT_PREFIXES) or parsed_path_lower.endswith(
        (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".png", ".jpg", ".jpeg", ".webp")
    )
    if is_binary_doc:
        ext = Path(parsed_path_lower).suffix
        if not ext:
            ext = mimetypes.guess_extension(ctype_lower) or ".bin"
        evidence_dir.mkdir(parents=True, exist_ok=True)
        bin_path = evidence_dir / f"{short_hash}{ext}"
        bin_path.write_bytes(raw_bytes)
        return {
            "url": url,
            "final_url": final_url,
            "http_status": status_code,
            "exit_code": EXIT_ESCALATE,
            "status": "ESCALATE_TO_AGENT",
            "escalation_kind": "binary_document",
            "content_type": ctype_lower or "application/octet-stream",
            "engine": ENGINE_DISPLAY_NAME,
            "sha256": sha256_hex,
            "snapshot_path": str(bin_path),
            "reason": f"目标载体为二进制文档 ({ctype_lower or ext})",
            "agent_directive": (
                "HTTP 静态层未提取到完整正文（前端动态渲染页面或二进制文档）。"
                "若当前运行环境具备浏览器渲染或文档解析组件，请接管读取并调用 ledger add 入账；"
                "若无相关组件，请横向改搜其他公开静态文本源。"
            ),
        }

    # 分支 3：HTML / 文本响应 -> 解码、反爬/付费墙熔断检查、Markdown 提纯
    html_text = _decode_http_body(raw_bytes, content_encoding, content_type)
    extracted = extract_clean_markdown_and_meta(html_text, base_url=final_url)
    net_chars = extracted["net_char_count"]

    restriction = detect_access_restriction(status_code, html_text, net_chars)
    if restriction:
        gaps_file = record_structural_gap(run_dir, url, restriction)
        return {
            "url": url,
            "final_url": final_url,
            "http_status": status_code,
            "exit_code": EXIT_BLOCKED,
            "status": "BLOCKED_RECORD_GAP",
            "engine": ENGINE_DISPLAY_NAME,
            "reason": restriction,
            "gaps_file": gaps_file,
            "wayback_fallback": f"https://web.archive.org/web/*/{url}",
            "agent_directive": (
                "触发 OSINT 合规红线熔断（登录鉴权/付费墙/人机验证），已自动写入 gaps.json。"
                "严禁对该 URL 执行任何重试或绕过操作！请立即执行横向信源转向，改搜 T0 官方公开原件或公开通讯社报道。"
            ),
        }

    # 分支 4：正文不足阈值（典型纯前端 JS SPA 空壳或纯目录跳转页）-> EXIT 10 升级接管
    if net_chars < min_chars:
        return {
            "url": url,
            "final_url": final_url,
            "http_status": status_code,
            "exit_code": EXIT_ESCALATE,
            "status": "ESCALATE_TO_AGENT",
            "escalation_kind": "dynamic_spa_or_thin",
            "engine": ENGINE_DISPLAY_NAME,
            "net_char_count": net_chars,
            "title": extracted["title"],
            "reason": f"目标为前端动态渲染页面（HTTP 静态响应正文不足 {min_chars} 字）",
            "agent_directive": (
                "HTTP 静态层未提取到完整正文（前端动态渲染页面或二进制文档）。"
                "若当前运行环境具备浏览器渲染或文档解析组件，请接管读取并调用 ledger add 入账；"
                "若无相关组件，请横向改搜其他公开静态文本源。"
            ),
        }

    # 分支 5：静态正文达标 -> 时间窗防旧闻比对 + SHA256 快照落盘 -> EXIT 0 独立闭环
    pub_date = extracted["published_date"]
    fetched_date = datetime.now(CST).strftime("%Y-%m-%d")
    is_old_news = bool(pub_date and window_start and pub_date < window_start)

    wayback_url = lookup_wayback_snapshot(final_url) if check_wayback else None

    evidence_dir.mkdir(parents=True, exist_ok=True)
    snap_path = evidence_dir / f"{short_hash}.md"
    header_meta = [
        "---",
        f"source_url: {url}",
        f"final_url: {final_url}",
        f"title: {extracted['title']}",
        f"published_date: {pub_date or 'UNKNOWN'}",
        f"fetched_date: {fetched_date}",
        f"sha256: {sha256_hex}",
        f"is_old_news: {str(is_old_news).lower()}",
    ]
    if wayback_url:
        header_meta.append(f"wayback_url: {wayback_url}")
    header_meta.extend(["---", ""])
    snap_path.write_text("\n".join(header_meta) + extracted["markdown"] + "\n", encoding="utf-8")

    directive = (
        "旧闻拦截预警：该页面真实发布日早于 pir.json 设定的时间窗起点！"
        "严禁充当本期新发事件入账；若仅作历史背景对照，须在存疑点与正文中显式注明原始年份。"
        if is_old_news
        else (
            "内置轻量引擎已提取纯净 Markdown 正文并完成 SHA256 存证。"
            "请直接读取 snapshot_path 提炼原语种关键句并核对 published_date 后调用 ledger add 入账，无需重复联网请求该 URL。"
        )
    )

    return {
        "url": url,
        "final_url": final_url,
        "http_status": status_code,
        "exit_code": EXIT_OK,
        "status": "OK",
        "engine": ENGINE_DISPLAY_NAME,
        "title": extracted["title"],
        "published_date": pub_date,
        "fetched_date": fetched_date,
        "pir_window_start": window_start,
        "is_old_news": is_old_news,
        "net_char_count": net_chars,
        "sha256": sha256_hex,
        "snapshot_path": str(snap_path),
        "wayback_url": wayback_url,
        "agent_directive": directive,
    }


def _print_human_feedback(res: Dict[str, Any]) -> None:
    """严格按经批阅定稿的三态交互文案向 stderr 输出终端反馈。
    Emit approved human-readable 3-state operational feedback to `stderr`.
    """
    code = res["exit_code"]
    if code == EXIT_OK:
        pub = res.get("published_date") or "未检出"
        if res.get("is_old_news"):
            win_tag = "早于时间窗"
        elif res.get("published_date") and res.get("pir_window_start"):
            win_tag = "命中时间窗"
        else:
            win_tag = "待核时间窗"

        print(
            f"[抓取完成 EXIT=0] 引擎={ENGINE_DISPLAY_NAME} ｜ 发布日={pub}（{win_tag}）｜ 净字数={res['net_char_count']:,}",
            file=sys.stderr,
        )
        print(
            f"[本地存证] 快照已落盘：{res['snapshot_path']} (SHA256: {res['sha256'][:12]}...)",
            file=sys.stderr,
        )
        if res.get("is_old_news"):
            print(
                f"[旧闻预警 OLD_NEWS_WARNING] 页面真实发布日为 {pub}，早于本期 PIR 时间窗起点 ({res.get('pir_window_start')})！",
                file=sys.stderr,
            )
            print(
                "[纪律约束] 除用作“历史基线对照”并显式注明原始年份外，严禁将此旧闻作为本期新动态写入事件台账。",
                file=sys.stderr,
            )

    elif code == EXIT_ESCALATE:
        if res.get("escalation_kind") == "binary_document":
            print(
                f"[升级接管 EXIT=10] 原因：{res['reason']}，原件已下载存证至 {res.get('snapshot_path')}。",
                file=sys.stderr,
            )
            print(
                "[后续动作] 请调用当前运行环境的文档解析或多模态组件读取该本地存证文件，提取关键原句后登记入账。",
                file=sys.stderr,
            )
        else:
            print(f"[升级接管 EXIT=10] 原因：{res['reason']}。", file=sys.stderr)
            print(
                "[后续动作] 请调用当前运行环境的浏览器渲染组件读取该 URL，核实原文后执行 `osint.py ledger add` 入账。",
                file=sys.stderr,
            )

    elif code == EXIT_BLOCKED:
        print(
            f"[合规熔断 EXIT=20] 原因：目标站点触发访问控制保护（命中 {res['reason']}）。",
            file=sys.stderr,
        )
        print(
            "[红线禁令] 严禁尝试绕过登录、突破付费墙或通过技术手段点击/解答验证码！该受限项已自动记入结构性情报缺口 (gaps.json)。",
            file=sys.stderr,
        )
        print(
            "[横向转向] 请停止请求该 URL，提取线索中的原始发布机构、文件编号或核心事件词，改查：\n"
            "           1. 原始发布机构的公开官网公报（T0 一手源）；\n"
            "           2. 无访问门槛的主流通讯社公开通稿（T1）；\n"
            "           3. 互联网档案馆公开历史快照（Wayback Machine）。",
            file=sys.stderr,
        )


def build_arg_parser(subparser: Optional[argparse.ArgumentParser] = None) -> argparse.ArgumentParser:
    ap = subparser or argparse.ArgumentParser(
        description="阶段 2 内置轻量原文抓取、防旧闻核验与三态分流器 / Built-in Lightweight Fetcher"
    )
    ap.add_argument("url", nargs="?", default="", help="单个待抓取候选原文 URL")
    ap.add_argument("--batch-file", default="", help="批量抓取模式：每行一个候选 URL 的文本文件")
    ap.add_argument("--run-dir", default="", help="当前运行工作区目录（用于读 pir.json 时间窗、存 evidence/ 与写 gaps.json）")
    ap.add_argument("--pir", default="", help="可选显式 pir.json 路径")
    ap.add_argument("--min-chars", type=int, default=150, help="判定静态正文有效的最小净字符数（默认 150）")
    ap.add_argument("--timeout", type=int, default=20, help="HTTP 请求超时秒数（默认 20）")
    ap.add_argument("--wayback", action="store_true", help="同步查询 Wayback Machine CDX 最新公开存档链接")
    ap.add_argument("--workers", type=int, default=4, help="批量模式并发线程数（默认 4）")
    return ap


def run_cli(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir) if args.run_dir else None
    pir_path = Path(args.pir) if args.pir else None

    if args.batch_file:
        bf = Path(args.batch_file)
        if not bf.is_file():
            print(f"[错误] 批量 URL 文件不存在：{bf}", file=sys.stderr)
            return 2
        urls = [
            ln.strip()
            for ln in bf.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        if not urls:
            print("[错误] 批量 URL 列表为空", file=sys.stderr)
            return 2

        results: List[Dict[str, Any]] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(args.workers, 8))) as pool:
            fut_map = {
                pool.submit(
                    fetch_and_classify,
                    u,
                    run_dir=run_dir,
                    pir_path=pir_path,
                    min_chars=args.min_chars,
                    timeout=args.timeout,
                    check_wayback=args.wayback,
                ): u
                for u in urls
            }
            for fut in concurrent.futures.as_completed(fut_map):
                res = fut.result()
                _print_human_feedback(res)
                results.append(res)

        # 保持输入 URL 顺序输出汇总 JSON
        order_idx = {u: i for i, u in enumerate(urls)}
        results.sort(key=lambda r: order_idx.get(r["url"], 999999))
        summary = {
            "total": len(results),
            "ok_count": sum(1 for r in results if r["exit_code"] == EXIT_OK),
            "escalate_count": sum(1 for r in results if r["exit_code"] == EXIT_ESCALATE),
            "blocked_count": sum(1 for r in results if r["exit_code"] == EXIT_BLOCKED),
            "results": results,
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if not args.url:
        print("[错误] 必须提供单个 <url> 或 --batch-file", file=sys.stderr)
        return 2

    res = fetch_and_classify(
        args.url,
        run_dir=run_dir,
        pir_path=pir_path,
        min_chars=args.min_chars,
        timeout=args.timeout,
        check_wayback=args.wayback,
    )
    _print_human_feedback(res)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return int(res["exit_code"])


def main(argv: Optional[List[str]] = None) -> int:
    ap = build_arg_parser()
    args = ap.parse_args(argv)
    return run_cli(args)


if __name__ == "__main__":
    sys.exit(main())
