#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨宿主三级外部配置与信源白名单加载器 / Cross-host 3-tier config & whitelist loader.

设计原理 / Design Principles:
1. 零第三方依赖（仅使用 Python 3 标准库），消除不同 Agent 宿主环境差异。
   Zero third-party dependencies (Python 3 stdlib only) for universal host compatibility.
2. 三级配置查找链（高优先级 -> 低优先级）/ 3-tier lookup chain (High -> Low):
   (a) 进程真实环境变量 / Process environment variables (`OSINT_*`)
   (b) 显式指定路径或当前工作区 `.osint/` / Explicit env path or workspace `.osint/`
   (c) 跨平台用户目录 / User config dir (`~/.config/osint-desk/` & `~/.osint-desk/`)
3. 领域作用域白名单升降级 / Domain-scoped whitelist elevation & auto-downgrade:
   白名单账号仅在 `allowed_domains` 内享受升格评级，跨领域自动回退至普通 T2 评级。
   Whitelisted accounts only receive elevated reliability inside `allowed_domains` and
   automatically downgrade outside their designated domain.
"""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional


def candidate_config_paths(workspace_dir: Optional[Path] = None) -> List[Path]:
    """构建 config.env 候选查找路径列表 / Build ordered candidate paths for config.env."""
    paths: List[Path] = []
    explicit = os.environ.get("OSINT_ENV_FILE", "").strip()
    if explicit:
        paths.append(Path(explicit).expanduser())

    base = Path(workspace_dir) if workspace_dir else Path.cwd()
    paths.append(base / ".osint" / "config.env")
    paths.append(Path.home() / ".config" / "osint-desk" / "config.env")
    # Windows 习惯路径兼容 / Windows %USERPROFILE%\.osint-desk\config.env fallback
    paths.append(Path.home() / ".osint-desk" / "config.env")
    return paths


def load_osint_config(
    explicit_path: Optional[str] = None,
    workspace_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """加载外部 config.env 并注入尚未设置的环境变量（绝不覆盖已有进程环境变量）。
    Load external config.env into unset os.environ keys without overriding existing ones.

    返回加载诊断元数据（不含任何敏感值明文）/ Returns diagnostic metadata without secret values.
    """
    candidates = (
        [Path(explicit_path).expanduser()]
        if explicit_path
        else candidate_config_paths(workspace_dir)
    )
    selected: Optional[Path] = None
    for p in candidates:
        if p.is_file():
            selected = p
            break

    loaded_keys: List[str] = []
    if selected is not None:
        try:
            lines = selected.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for raw in lines:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            # 真实环境变量优先：仅当进程中未设置或为空时才回填
            # Process env wins: only populate if key is absent or empty in os.environ
            if key and val and not os.environ.get(key):
                os.environ[key] = val
                loaded_keys.append(key)

    return {
        "resolved_path": str(selected) if selected else None,
        "loaded_count": len(loaded_keys),
        "loaded_keys": loaded_keys,
    }


def candidate_whitelist_paths(workspace_dir: Optional[Path] = None) -> List[Path]:
    """构建 whitelist.json 候选查找路径列表 / Build ordered candidate paths for whitelist.json."""
    paths: List[Path] = []
    explicit = os.environ.get("OSINT_WHITELIST_FILE", "").strip()
    if explicit:
        paths.append(Path(explicit).expanduser())

    base = Path(workspace_dir) if workspace_dir else Path.cwd()
    paths.append(base / ".osint" / "whitelist.json")
    paths.append(Path.home() / ".config" / "osint-desk" / "whitelist.json")
    paths.append(Path.home() / ".osint-desk" / "whitelist.json")
    return paths


def load_whitelist(
    explicit_path: Optional[str] = None,
    workspace_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """读取用户自定义信源白名单 / Load external user-defined source whitelist JSON."""
    candidates = (
        [Path(explicit_path).expanduser()]
        if explicit_path
        else candidate_whitelist_paths(workspace_dir)
    )
    for p in candidates:
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("sources"), list):
                raise ValueError(f"白名单格式非法（缺少 sources 数组）/ Invalid whitelist schema: {p}")
            data["_resolved_path"] = str(p)
            return data
    return {"schema_version": "1.0", "sources": [], "_resolved_path": None}


def evaluate_whitelist_source(
    source_name: str,
    url: str = "",
    topic_domain: str = "",
    whitelist_data: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """匹配并评估白名单信源的领域内升格与跨界自动降级。
    Match a source against user whitelist and enforce domain-scoped reliability rules.

    实现原理 / Implementation Principle:
    - 按 `name`（忽略大小写）或 `url_pattern` 子串匹配白名单条目。
      Matches by case-insensitive `name` or `url_pattern` substring.
    - 若条目配置了非空 `allowed_domains`，则检查当前条目所属 `topic_domain` 是否命中；
      未命中或未声明领域时，强制降级为 `out_of_domain_reliability`（默认 C），防止光环外溢。
      If `allowed_domains` is non-empty, verifies `topic_domain` membership; otherwise
      automatically downgrades to `out_of_domain_reliability` (default 'C').
    """
    if not whitelist_data:
        return None
    norm_name = (source_name or "").strip().lower()
    norm_url = (url or "").strip().lower()
    norm_domain = (topic_domain or "").strip().lower()

    for item in whitelist_data.get("sources", []):
        item_name = str(item.get("name", "")).strip().lower()
        url_pat = str(item.get("url_pattern", "")).strip().lower()
        matched = False
        if item_name and item_name == norm_name:
            matched = True
        elif url_pat and norm_url and url_pat in norm_url:
            matched = True
        if not matched:
            continue

        allowed = [str(d).strip() for d in item.get("allowed_domains", []) if str(d).strip()]
        elevated = str(item.get("elevated_reliability", "B")).strip().upper()
        fallback = str(item.get("out_of_domain_reliability", "C")).strip().upper()

        in_domain = False
        if not allowed:
            in_domain = True
        elif norm_domain:
            in_domain = any(
                norm_domain == d.lower() or d.lower() in norm_domain or norm_domain in d.lower()
                for d in allowed
            )

        effective_reliability = elevated if in_domain else fallback
        return {
            "matched_id": item.get("id", item.get("name", "")),
            "in_allowed_domain": in_domain,
            "effective_reliability": effective_reliability,
            "elevated_reliability": elevated,
            "out_of_domain_reliability": fallback,
            "allowed_domains": allowed,
            "report_tag": whitelist_data.get("rules", {}).get(
                "require_explicit_report_tag", "（用户白名单指定源）"
            ),
        }
    return None


def resolve_proxy_map() -> Dict[str, str]:
    """解析网络代理配置，优先级：OSINT_PROXY > HTTPS_PROXY/HTTP_PROXY > 小写环境变量。
    Resolve HTTP/HTTPS proxy mapping with precedence: OSINT_PROXY > HTTPS_PROXY/HTTP_PROXY.
    """
    osint_proxy = os.environ.get("OSINT_PROXY", "").strip()
    if osint_proxy:
        return {"http": osint_proxy, "https": osint_proxy}

    proxies: Dict[str, str] = {}
    http_p = (os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy") or "").strip()
    https_p = (os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or "").strip()
    if http_p:
        proxies["http"] = http_p
    if https_p:
        proxies["https"] = https_p
    return proxies


def build_url_opener(follow_redirects: bool = True) -> urllib.request.OpenerDirector:
    """构建统一注入代理配置的 urllib OpenerDirector（供 gdelt/rss/fetch_source 共用）。
    Build a stdlib `urllib.request.OpenerDirector` pre-configured with resolved proxies.
    """
    handlers: List[urllib.request.BaseHandler] = []
    proxies = resolve_proxy_map()
    if proxies:
        handlers.append(urllib.request.ProxyHandler(proxies))
    else:
        # 显式查询系统默认环境代理；若无则直连
        handlers.append(urllib.request.ProxyHandler())

    if not follow_redirects:
        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        handlers.append(_NoRedirect())

    return urllib.request.build_opener(*handlers)

