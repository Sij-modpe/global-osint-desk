#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""零第三方依赖的 GEOINT MCP App 服务端 / Zero-Dependency Stdlib GEOINT MCP App Server (`geoint_mcp_server.py`).

协议与架构原理 / Protocol & Architectural Principles:
1. 纯 Python 3 标准库实现 MCP JSON-RPC 2.0（Stdio 传输层）：
   无需安装 `mcp` / `fastmcp` / `pydantic` 等外部包，原生兼容换行分隔 JSON-RPC（MCP 2024-11-05 / 2025-03-26）
   与 `Content-Length` 帧头两种主流客户端传输格式，保证在任意 Python 3 环境下零配置秒级拉起。
   Implements MCP JSON-RPC 2.0 over stdio in 100% Python 3 stdlib, auto-detecting both
   newline-delimited JSON and `Content-Length` framing.

2. 原生实现 MCP Apps (`SEP-1865` / `modelcontextprotocol/ext-apps`) 内嵌交互小窗口协议：
   - 暴露 `ui://geoint/workbench.html` 资源（MIME `text/html;profile=mcp-app`），通过 `_meta.ui.csp`
     最小权限白名单声明公开卫星与矢量瓦片源（Esri World Imagery / OSM / OpenTopoMap / CARTO）；
   - `geoint_open_workbench` 工具同时挂载对话内联小窗（Inline）与侧边分屏栏（`aux_pane`）入口，
     支持空参 `{}` 默认启动及带太阳阴影射线、Overpass 候选靶点与历史气象数据的富交互渲染；
   - `geoint_record_verified_pin` 与 `geoint_query_weather` 为 `visibility: ["app"]` 视图专属工具，
     支持用户在 Google Material Design 3 地图小窗上拖动微调准星后一键落盘定标并回传对话上下文。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import geoint  # noqa: E402

APP_URI = "ui://geoint/workbench.html"
APP_MIME = "text/html;profile=mcp-app"
CST = timezone(timedelta(hours=8))

# 严格遵循 SEP-1865 CSP 最小源声明规范（仅裸协议+域名，不含路径）
# Strict SEP-1865 CSP origin allowlist for map tiles and Leaflet/Material assets
RESOURCE_CSP_META = {
    "ui": {
        "prefersBorder": False,
        "csp": {
            "resourceDomains": [
                "https://unpkg.com",
                "https://server.arcgisonline.com",
                "https://*.tile.openstreetmap.org",
                "https://*.tile.opentopomap.org",
                "https://*.basemaps.cartocdn.com",
                "https://fonts.googleapis.com",
                "https://fonts.gstatic.com",
            ],
            "connectDomains": [
                "https://server.arcgisonline.com",
                "https://*.tile.openstreetmap.org",
                "https://*.tile.opentopomap.org",
                "https://*.basemaps.cartocdn.com",
            ],
        },
    }
}


def get_app_html_path() -> Path:
    """支持通过环境变量 GEOINT_APP_HTML 热更新视图文件 / Support hot-reload via `GEOINT_APP_HTML`."""
    override = os.environ.get("GEOINT_APP_HTML", "").strip()
    if override:
        return Path(override)
    return REPO_ROOT / "assets" / "geoint_mcp_app.html"


def build_tools_manifest() -> List[Dict[str, Any]]:
    """构造 MCP `tools/list` 工具注册清单（区分模型可见工具与 App 专属回调工具）。
    Build MCP `tools/list` schema declaring inline/pane UI metadata and app-only callbacks.
    """
    return [
        {
            "name": "geoint_open_workbench",
            "title": "OSINT 地理定位复核台",
            "description": (
                "打开 Google Material Design 3 交互式开源情报地理定位复核小窗口（支持 Esri 高清卫片/OSM/地形切换、"
                "L1–L6 误差半径收敛圈、太阳光线与理论阴影矢量线绘制、以及人工微调坐标一键回传定标）。"
                "所有参数均为可选；传入候选坐标与声称拍摄时间时自动叠加天体物理阴影校验。"
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "待核影像或事件定位任务标题"},
                    "latitude": {"type": "number", "description": "收敛区间中心纬度 (-90 ~ 90)"},
                    "longitude": {"type": "number", "description": "收敛区间中心经度 (-180 ~ 180)"},
                    "granularity": {
                        "type": "string",
                        "enum": ["L1", "L2", "L3", "L4", "L5", "L6"],
                        "description": "定位颗粒度等级（默认 L4 街区/路口级 ±300m）",
                    },
                    "radius_m": {"type": "number", "description": "可选自定义误差收敛半径（米）"},
                    "timestamp": {
                        "type": "string",
                        "description": "可选声称拍摄时间 ISO-8601（如 2026-12-09T11:00:00+02:00），传入后自动绘出太阳与阴影矢量线",
                    },
                    "check_weather": {
                        "type": "boolean",
                        "description": "是否联网查询 Open-Meteo 拍摄日历史云量与雨雪记录",
                    },
                    "candidates": {
                        "type": "array",
                        "description": "可选候选靶点数组 [{id, name, latitude, longitude, notes}]",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "name": {"type": "string"},
                                "latitude": {"type": "number"},
                                "longitude": {"type": "number"},
                                "notes": {"type": "string"},
                            },
                            "required": ["latitude", "longitude"],
                        },
                    },
                },
            },
            "_meta": {
                "ui": {
                    "resourceUri": APP_URI,
                    "visibility": ["model", "app"],
                },
                "com.google.antigravity/ui": {
                    "entrypoints": [
                        {
                            "type": "aux_pane",
                            "title": "OSINT 地理核验",
                            "hideFloatingComposer": False,
                        }
                    ]
                },
            },
        },
        {
            "name": "geoint_record_verified_pin",
            "title": "保存人工复核定标坐标",
            "description": "仅由地图交互视图内部调用：将分析师微调确认后的精确坐标、颗粒度与备注持久化落盘。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "latitude": {"type": "number"},
                    "longitude": {"type": "number"},
                    "granularity": {"type": "string"},
                    "radius_m": {"type": "number"},
                    "recommended_credibility": {"type": "string"},
                    "analyst_note": {"type": "string"},
                    "timestamp_utc": {"type": "string"},
                },
                "required": ["latitude", "longitude", "granularity"],
            },
            "_meta": {
                "ui": {
                    "visibility": ["app"],
                }
            },
        },
        {
            "name": "geoint_recompute_solar",
            "title": "实时重算微调点太阳与阴影几何",
            "description": "仅由地图交互视图内部调用：当用户在图上拖拽准星或修改时间时实时重算精确天体参数。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "latitude": {"type": "number"},
                    "longitude": {"type": "number"},
                    "timestamp": {"type": "string"},
                },
                "required": ["latitude", "longitude", "timestamp"],
            },
            "_meta": {
                "ui": {
                    "visibility": ["app"],
                }
            },
        },
    ]


def build_workbench_structured_payload(args: Dict[str, Any]) -> Dict[str, Any]:
    """根据工具入参计算太阳阴影射线、历史气象与深链，构造供 MD3 地图前端渲染的 structuredContent。
    Assemble `structuredContent` payload for the MD3 interactive geolocation mini-window.
    """
    # 支持侧栏菜单空参 `{}` 启动：默认展示全球战略航道/东欧态势参考视图
    is_default_empty = ("latitude" not in args) or ("longitude" not in args)
    title = str(args.get("title") or ("OSINT 地理空间复核工作台（就绪）" if is_default_empty else "待核影像空间收敛区间"))
    lat = float(args.get("latitude", 47.5342))
    lon = float(args.get("longitude", 34.5985))
    gran = str(args.get("granularity") or ("L3" if is_default_empty else "L4")).upper()
    if gran not in geoint.GRANULARITY_SPECS:
        gran = "L4"

    spec = geoint.GRANULARITY_SPECS[gran]
    raw_rad = float(args.get("radius_m") or 0.0)
    radius_m = raw_rad if raw_rad > 0 else float(spec["default_radius_m"])

    ts_str = str(args.get("timestamp") or "").strip()
    dt_utc = geoint.parse_iso_to_utc(ts_str) if ts_str else None
    solar = geoint.compute_solar_position(lat, lon, dt_utc) if dt_utc else None

    weather = None
    if args.get("check_weather") and dt_utc:
        try:
            weather = geoint.fetch_historical_weather(lat, lon, dt_utc.strftime("%Y-%m-%d"))
        except Exception:
            weather = None

    raw_cands = args.get("candidates")
    candidates: List[Dict[str, Any]] = []
    ray_len_m = max(60.0, min(radius_m * 0.65, 450.0))

    source_list = (
        raw_cands
        if isinstance(raw_cands, list) and len(raw_cands) > 0
        else [{"id": "CAND-01", "name": title, "latitude": lat, "longitude": lon, "notes": "初始收敛中心锚点（可点击地图任意屋顶或拖拽图钉进行微调定标）"}]
    )

    for idx, item in enumerate(source_list, start=1):
        clat = float(item["latitude"])
        clon = float(item["longitude"])
        sun_origin = None
        shadow_end = None
        if solar and solar.get("is_daylight") and solar.get("shadow_azimuth_deg") is not None:
            sun_origin = list(geoint._destination_point(clat, clon, float(solar["solar_azimuth_deg"]), ray_len_m))
            shadow_end = list(geoint._destination_point(clat, clon, float(solar["shadow_azimuth_deg"]), ray_len_m))

        candidates.append(
            {
                "rank": idx,
                "id": str(item.get("id") or f"CAND-{idx:02d}"),
                "name": str(item.get("name") or f"候选靶点 #{idx}"),
                "latitude": round(clat, 6),
                "longitude": round(clon, 6),
                "notes": str(item.get("notes") or "待人工切卫片比对建筑轮廓与道路夹角"),
                "links": geoint.build_verification_links(clat, clon, dt_utc=dt_utc),
                "sun_ray_origin": sun_origin,
                "shadow_ray_end": shadow_end,
            }
        )

    return {
        "title": title,
        "is_default_view": is_default_empty,
        "center": [round(lat, 6), round(lon, 6)],
        "granularity": gran,
        "granularity_label": spec["label"],
        "granularity_specs": geoint.GRANULARITY_SPECS,
        "radius_m": radius_m,
        "credibility_cap": f"x{spec['credibility_cap']}",
        "tradecraft_note": spec["note"],
        "timestamp_input": ts_str,
        "solar": solar,
        "weather": weather,
        "candidates": candidates,
    }


class GeointMCPServer:
    """纯标准库状态化 GEOINT MCP App JSON-RPC 处理器 / Pure-stdlib GEOINT MCP App RPC handler."""

    def __init__(self, data_dir: Optional[Path] = None) -> None:
        self.data_dir = data_dir or (REPO_ROOT / ".osint" / "geoint_data")

    def handle_request(self, msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """处理单条 JSON-RPC 2.0 请求或通知；通知（无 id）返回 None。
        Dispatch a single JSON-RPC 2.0 message; returns None for notifications.
        """
        method = msg.get("method", "")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        # 通知类消息无需响应体 / Notifications have no `id` and expect no response
        if req_id is None:
            return None

        try:
            if method == "initialize":
                client_proto = params.get("protocolVersion") or "2024-11-05"
                return self._ok(
                    req_id,
                    {
                        "protocolVersion": client_proto,
                        "capabilities": {
                            "tools": {"listChanged": False},
                            "resources": {"subscribe": False, "listChanged": False},
                        },
                        "serverInfo": {
                            "name": "global-osint-desk-geoint",
                            "version": "2.0.0",
                        },
                    },
                )

            if method == "ping":
                return self._ok(req_id, {})

            if method == "resources/list":
                return self._ok(
                    req_id,
                    {
                        "resources": [
                            {
                                "uri": APP_URI,
                                "name": "OSINT 地理定位 MD3 交互复核工作台",
                                "description": "采用 Google Material Design 3 规范构建的卫星/街道多图层收敛区间复核与微调定标视图",
                                "mimeType": APP_MIME,
                                "_meta": RESOURCE_CSP_META,
                            }
                        ]
                    },
                )

            if method == "resources/read":
                uri = params.get("uri", "")
                if uri != APP_URI:
                    return self._err(req_id, -32602, f"未知的 UI 资源 URI: {uri}")
                html_path = get_app_html_path()
                if not html_path.is_file():
                    return self._err(req_id, -32603, f"UI 单文件资源尚未构建: {html_path}")
                html_text = html_path.read_text(encoding="utf-8")
                return self._ok(
                    req_id,
                    {
                        "contents": [
                            {
                                "uri": APP_URI,
                                "mimeType": APP_MIME,
                                "text": html_text,
                                "_meta": RESOURCE_CSP_META,
                            }
                        ]
                    },
                )

            if method == "tools/list":
                return self._ok(req_id, {"tools": build_tools_manifest()})

            if method == "tools/call":
                t_name = params.get("name", "")
                t_args = params.get("arguments") or {}
                return self._ok(req_id, self._dispatch_tool(t_name, t_args))

            return self._err(req_id, -32601, f"不支持的 JSON-RPC 方法: {method}")

        except Exception as exc:
            return self._err(req_id, -32603, f"{type(exc).__name__}: {exc}")

    def _dispatch_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if name == "geoint_open_workbench":
            structured = build_workbench_structured_payload(args)
            summary_lines = [
                f"已打开 OSINT 地理定位交互复核小窗口：{structured['title']}",
                f"- 收敛中心：({structured['center'][0]}, {structured['center'][1]}) ｜ 等级：{structured['granularity']}（±{int(structured['radius_m'])}m）",
                f"- 未经人工终核评级上限：{structured['credibility_cap']} ｜ 候选靶点数：{len(structured['candidates'])}",
            ]
            if structured["solar"]:
                sol = structured["solar"]
                summary_lines.append(
                    f"- 太阳/阴影几何 ({sol['timestamp_utc']})：太阳高度角 {sol['solar_elevation_deg']}°，"
                    f"理论阴影朝向 {sol['shadow_azimuth_deg']}°，物影比 {sol['shadow_to_height_ratio']}x"
                )
            return {
                "content": [{"type": "text", "text": "\n".join(summary_lines)}],
                "structuredContent": structured,
                "isError": False,
            }

        if name == "geoint_record_verified_pin":
            self.data_dir.mkdir(parents=True, exist_ok=True)
            pins_file = self.data_dir / "verified_pins.json"
            existing: List[Dict[str, Any]] = []
            if pins_file.is_file():
                try:
                    existing = json.loads(pins_file.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    existing = []

            record = {
                "verified_at": datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00"),
                "title": args.get("title", "人工复核定标点"),
                "latitude": round(float(args["latitude"]), 6),
                "longitude": round(float(args["longitude"]), 6),
                "granularity": str(args["granularity"]).upper(),
                "radius_m": float(args.get("radius_m", 30.0)),
                "recommended_credibility": str(args.get("recommended_credibility", "x1")),
                "analyst_note": str(args.get("analyst_note", "")),
                "timestamp_utc": str(args.get("timestamp_utc", "")),
            }
            existing.append(record)
            pins_file.write_text(json.dumps(existing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return {
                "content": [{"type": "text", "text": f"已持久化核定坐标至 {pins_file}"}],
                "structuredContent": {"saved": True, "file": str(pins_file), "record": record},
                "isError": False,
            }

        if name == "geoint_recompute_solar":
            lat = float(args["latitude"])
            lon = float(args["longitude"])
            ts = str(args["timestamp"]).strip()
            dt_utc = geoint.parse_iso_to_utc(ts)
            sol = geoint.compute_solar_position(lat, lon, dt_utc)
            ray_len = 250.0
            sun_origin = (
                list(geoint._destination_point(lat, lon, float(sol["solar_azimuth_deg"]), ray_len))
                if sol["is_daylight"]
                else None
            )
            shadow_end = (
                list(geoint._destination_point(lat, lon, float(sol["shadow_azimuth_deg"]), ray_len))
                if sol["is_daylight"] and sol["shadow_azimuth_deg"] is not None
                else None
            )
            payload = {
                "solar": sol,
                "sun_ray_origin": sun_origin,
                "shadow_ray_end": shadow_end,
                "links": geoint.build_verification_links(lat, lon, dt_utc=dt_utc),
            }
            return {
                "content": [{"type": "text", "text": json.dumps(sol, ensure_ascii=False)}],
                "structuredContent": payload,
                "isError": False,
            }

        raise ValueError(f"未知的工具名称: {name}")

    @staticmethod
    def _ok(req_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _err(req_id: Any, code: int, message: str) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def serve_stdio(server: GeointMCPServer) -> int:
    """自适应双模式 Stdio 消息循环（自动识别换行 JSON-RPC 与 Content-Length 帧格式）。
    Dual-framing stdio event loop supporting both newline-delimited JSON and Content-Length headers.
    """
    stdin_bin = sys.stdin.buffer
    stdout_bin = sys.stdout.buffer

    while True:
        first_line = stdin_bin.readline()
        if not first_line:
            break  # EOF

        stripped = first_line.strip()
        if not stripped:
            continue

        use_content_length = False
        if stripped.lower().startswith(b"content-length:"):
            use_content_length = True
            length = int(stripped.split(b":", 1)[1].strip())
            # 读取直到空行结束的剩余 HTTP 风格头部
            while True:
                hdr_line = stdin_bin.readline()
                if not hdr_line or hdr_line in (b"\r\n", b"\n"):
                    break
            body_bytes = stdin_bin.read(length)
            raw_json = body_bytes.decode("utf-8", errors="replace")
        else:
            raw_json = stripped.decode("utf-8", errors="replace")

        try:
            msg = json.loads(raw_json)
        except json.JSONDecodeError:
            continue

        resp = server.handle_request(msg)
        if resp is not None:
            encoded = json.dumps(resp, ensure_ascii=False).encode("utf-8")
            if use_content_length:
                header = f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii")
                stdout_bin.write(header + encoded)
            else:
                stdout_bin.write(encoded + b"\n")
            stdout_bin.flush()

    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="global-osint-desk GEOINT MCP App Server (Stdlib)")
    ap.add_argument("--data-dir", default="", help="持久化核定坐标存储目录")
    args = ap.parse_args(argv)
    data_dir = Path(args.data_dir) if args.data_dir else None
    srv = GeointMCPServer(data_dir=data_dir)
    return serve_stdio(srv)


if __name__ == "__main__":
    sys.exit(main())
