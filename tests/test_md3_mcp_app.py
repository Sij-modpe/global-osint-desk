#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Google Material Design 3 界面与 SEP-1865 MCP App 协议完整握手测试集。
Google Material Design 3 UI & SEP-1865 GEOINT MCP App Protocol Handshake Test Suite.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import geoint  # noqa: E402
import geoint_mcp_server  # noqa: E402


class TestMD3GeointMCPApp(unittest.TestCase):
    """验证 MCP App JSON-RPC 生命周期、空参侧栏启动、MD3 设计令牌、定标持久化与简报 MD3 渲染。"""

    def test_mcp_app_lifecycle_and_md3_resource_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            srv = geoint_mcp_server.GeointMCPServer(data_dir=Path(tmp))

            # 1. initialize 握手校验
            init_resp = srv.handle_request(
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}
            )
            self.assertIn("tools", init_resp["result"]["capabilities"])
            self.assertIn("resources", init_resp["result"]["capabilities"])

            # 2. notifications/initialized 通知不返回响应体
            notif_resp = srv.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"})
            self.assertIsNone(notif_resp)

            # 3. resources/read 返回 MIME text/html;profile=mcp-app 且含 Google MD3 令牌与小于 10 MiB
            read_resp = srv.handle_request(
                {"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "ui://geoint/workbench.html"}}
            )
            contents = read_resp["result"]["contents"]
            self.assertEqual(len(contents), 1)
            self.assertEqual(contents[0]["mimeType"], "text/html;profile=mcp-app")
            html_body = contents[0]["text"]
            self.assertLess(len(html_body.encode("utf-8")), 10 * 1024 * 1024)
            self.assertIn("--md-sys-color-primary: #0b57d0", html_body)
            self.assertIn("md3-segmented", html_body)
            self.assertIn("md3-filter-chip", html_body)
            csp_domains = contents[0]["_meta"]["ui"]["csp"]["resourceDomains"]
            self.assertIn("https://server.arcgisonline.com", csp_domains)

            # 4. tools/list 与 aux_pane 空参 `{}` 启动规范校验
            tools_resp = srv.handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
            tools_by_name = {t["name"]: t for t in tools_resp["result"]["tools"]}
            wb_tool = tools_by_name["geoint_open_workbench"]
            self.assertEqual(wb_tool["_meta"]["ui"]["resourceUri"], "ui://geoint/workbench.html")
            self.assertEqual(
                wb_tool["_meta"]["com.google.antigravity/ui"]["entrypoints"][0]["type"],
                "aux_pane",
            )
            self.assertEqual(tools_by_name["geoint_record_verified_pin"]["_meta"]["ui"]["visibility"], ["app"])

            empty_call = srv.handle_request(
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "geoint_open_workbench", "arguments": {}}}
            )
            self.assertFalse(empty_call["result"]["isError"])
            self.assertTrue(empty_call["result"]["structuredContent"]["is_default_view"])

            # 5. 带天体参数调用与 App 专属定标持久化回调
            active_call = srv.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "geoint_open_workbench",
                        "arguments": {
                            "title": "第聂伯河变电站核验",
                            "latitude": 47.5342,
                            "longitude": 34.5985,
                            "granularity": "L4",
                            "timestamp": "2026-12-09T11:00:00+02:00",
                        },
                    },
                }
            )
            sc = active_call["result"]["structuredContent"]
            self.assertIsNotNone(sc["solar"])
            self.assertIsNotNone(sc["candidates"][0]["shadow_ray_end"])

            pin_save = srv.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {
                        "name": "geoint_record_verified_pin",
                        "arguments": {
                            "title": "第聂伯河变电站主开关区",
                            "latitude": 47.53435,
                            "longitude": 34.59862,
                            "granularity": "L5",
                            "radius_m": 25,
                            "recommended_credibility": "1",
                            "analyst_note": "卫片确认龙门架与朝北偏东阴影完全吻合",
                        },
                    },
                }
            )
            self.assertTrue(pin_save["result"]["structuredContent"]["saved"])
            self.assertTrue((Path(tmp) / "verified_pins.json").is_file())

    def test_stdio_subprocess_newline_jsonrpc_and_standalone_md3_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            req_line = json.dumps(
                {"jsonrpc": "2.0", "id": 99, "method": "ping", "params": {}}
            ) + "\n"
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "geoint_mcp_server.py"), "--data-dir", tmp],
                input=req_line.encode("utf-8"),
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(proc.returncode, 0)
            resp = json.loads(proc.stdout.decode("utf-8").strip())
            self.assertEqual(resp["id"], 99)

            # 验证离线导出的 geoint_map.html 同样复用了统一 MD3 单文件模板并注入初始载荷
            html_doc = geoint.render_interactive_review_html(
                title="MD3 离线复核测试",
                granularity="L4",
                center_lat=47.5342,
                center_lon=34.5985,
                radius_m=300.0,
                candidates=[],
            )
            self.assertIn("window.__OSINT_INITIAL_DATA__", html_doc)
            self.assertIn("--md-sys-color-primary: #0b57d0", html_doc)

        # 验证插件清单 JSON 合法存在
        plugin_manifest = json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(plugin_manifest["name"], "global-osint-desk")
        self.assertTrue((REPO_ROOT / "assets" / "logo.svg").is_file())


if __name__ == "__main__":
    unittest.main()
