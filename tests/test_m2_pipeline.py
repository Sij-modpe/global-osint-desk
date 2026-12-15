#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M2 里程碑全链路单元测试与集成测试集（纯标准库本地 HTTP 桩服务器 + 端到端拼装门禁验收）。
M2 Milestone Unit & End-to-End Integration Test Suite (100% Python 3 Stdlib).
"""

from __future__ import annotations

import contextlib
import http.server
import io
import json
import os
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ach_matrix  # noqa: E402
import config_loader  # noqa: E402
import fetch_source  # noqa: E402
import ledger  # noqa: E402
import lint_report  # noqa: E402
import osint  # noqa: E402
import workspace  # noqa: E402


FRESH_ARTICLE_HTML = """<!DOCTYPE html>
<html>
<head>
  <title>Maritime Safety Bulletin 2026-145</title>
  <script type="application/ld+json">
  {"@context": "https://schema.org", "@type": "NewsArticle", "datePublished": "2026-12-12T08:30:00Z"}
  </script>
</head>
<body>
  <nav class="navbar"><a href="/home">Home Navigation Noise</a></nav>
  <div class="cookie-banner">Accept all cookies banner noise that must be pruned!</div>
  <article>
    <h1>Official Maritime Advisory 145</h1>
    <p>On December 12, 2026, port authorities confirmed normal vessel transit operations across the northern channel, with daily throughput rising 18% over the November baseline according to <a href="/stats/2026-w50">Weekly Telemetry Report</a>.</p>
    <p>Independent coast guard radar logs recorded 42 commercial bulk carriers completing scheduled passage without security incidents during the 24-hour observation window.</p>
    <table>
      <tr><th>Sector</th><th>Transit Count</th></tr>
      <tr><td>North Channel</td><td>42</td></tr>
    </table>
  </article>
  <footer>Copyright 2026 Footer Noise</footer>
</body>
</html>
"""

OLD_NEWS_HTML = """<!DOCTYPE html>
<html>
<head>
  <title>Archived Port Strike Notice</title>
  <meta property="article:published_time" content="2022-05-14T09:00:00Z" />
</head>
<body>
  <main>
    <h1>2022 Port Dockworker Walkout</h1>
    <p>Dockworkers at the terminal suspended crane operations on May 14, 2022 during collective bargaining negotiations over overtime schedules and shift allowances across three container berths.</p>
    <p>Operations resumed forty-eight hours later following an interim labor arbitration agreement signed by port management and union representatives.</p>
  </main>
</body>
</html>
"""

SPA_SHELL_HTML = """<!DOCTYPE html>
<html>
<head><title>Dynamic Portal</title></head>
<body>
  <div id="root"></div>
  <noscript>You need to enable JavaScript to run this app.</noscript>
  <script src="/static/js/main.chunk.js"></script>
</body>
</html>
"""

TURNSTILE_HTML = """<!DOCTYPE html>
<html>
<head><title>Just a moment...</title></head>
<body>
  <div class="cf-turnstile" data-sitekey="0x4AAAAAA"></div>
  <p>Verify you are human by completing the action below.</p>
</body>
</html>
"""

PAYWALL_HTML = """<!DOCTYPE html>
<html>
<head>
  <title>Exclusive Intelligence Brief</title>
  <script type="application/ld+json">
  {"@type": "NewsArticle", "isAccessibleForFree": false}
  </script>
</head>
<body>
  <p>Subscribers only teaser sentence.</p>
  <div id="paywall">Subscribe to continue reading full analysis.</div>
</body>
</html>
"""

FAKE_PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"


class _MockOSINTHandler(http.server.BaseHTTPRequestHandler):
    """本地测试用确定性 HTTP 桩处理器，覆盖 0 / 10 / 20 全部响应形态。"""

    def log_message(self, format, *args):  # noqa: A002
        return  # 测试期间静默访问日志

    def do_GET(self):  # noqa: N802
        routes = {
            "/fresh": (200, "text/html; charset=utf-8", FRESH_ARTICLE_HTML.encode("utf-8")),
            "/old": (200, "text/html; charset=utf-8", OLD_NEWS_HTML.encode("utf-8")),
            "/spa": (200, "text/html; charset=utf-8", SPA_SHELL_HTML.encode("utf-8")),
            "/turnstile": (200, "text/html; charset=utf-8", TURNSTILE_HTML.encode("utf-8")),
            "/paywall": (200, "text/html; charset=utf-8", PAYWALL_HTML.encode("utf-8")),
            "/forbidden": (403, "text/html; charset=utf-8", b"<html><title>403 Forbidden</title></html>"),
            "/doc.pdf": (200, "application/pdf", FAKE_PDF_BYTES),
        }
        code, ctype, body = routes.get(
            self.path, (404, "text/plain; charset=utf-8", b"Not Found")
        )
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True


class TestFetchSourceThreeStateEngine(unittest.TestCase):
    """测试内置轻量引擎：DOM 剪枝转 Markdown、防旧闻预警、SHA256 存证与 0/10/20 三态路由。"""

    @classmethod
    def setUpClass(cls):
        cls.server = _ThreadedTCPServer(("127.0.0.1", 0), _MockOSINTHandler)
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_three_state_routing_old_news_and_gap_recording(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            pir_path = run_dir / "pir.json"
            pir_path.write_text(
                json.dumps(
                    {"time_window": {"start": "2026-12-08T00:00:00+08:00", "end": "2026-12-15T12:00:00+08:00"}},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            # 1. 状态 0 (OK): 静态正文清洗、导航/Cookie 噪声剔除、表格与绝对链接还原、SHA256 落盘
            stderr_buf = io.StringIO()
            stdout_buf = io.StringIO()
            with contextlib.redirect_stderr(stderr_buf), contextlib.redirect_stdout(stdout_buf):
                rc_ok = osint.main(["fetch", f"{self.base_url}/fresh", "--run-dir", str(run_dir)])
            self.assertEqual(rc_ok, 0)
            self.assertIn("[抓取完成 EXIT=0] 引擎=内置轻量引擎", stderr_buf.getvalue())
            res_ok = json.loads(stdout_buf.getvalue())
            self.assertEqual(res_ok["published_date"], "2026-12-12")
            self.assertFalse(res_ok["is_old_news"])
            snap_text = Path(res_ok["snapshot_path"]).read_text(encoding="utf-8")
            self.assertIn("# Official Maritime Advisory 145", snap_text)
            self.assertIn(f"[Weekly Telemetry Report]({self.base_url}/stats/2026-w50)", snap_text)
            self.assertIn("| North Channel | 42 |", snap_text)
            self.assertNotIn("Home Navigation Noise", snap_text)
            self.assertNotIn("cookie", snap_text.lower())

            # 2. 状态 0 + 旧闻预警 (OLD_NEWS_WARNING): 2022 年旧闻自动标红预警
            stderr_old = io.StringIO()
            stdout_old = io.StringIO()
            with contextlib.redirect_stderr(stderr_old), contextlib.redirect_stdout(stdout_old):
                rc_old = osint.main(["fetch", f"{self.base_url}/old", "--run-dir", str(run_dir)])
            self.assertEqual(rc_old, 0)
            self.assertIn("[旧闻预警 OLD_NEWS_WARNING]", stderr_old.getvalue())
            res_old = json.loads(stdout_old.getvalue())
            self.assertTrue(res_old["is_old_news"])
            self.assertEqual(res_old["published_date"], "2022-05-14")

            # 3. 状态 10 (ESCALATE_TO_AGENT): SPA 空壳页 & PDF 二进制文档，且术语不含“宿主”
            for path_suffix, expected_kind in (("/spa", "dynamic_spa_or_thin"), ("/doc.pdf", "binary_document")):
                stderr_esc = io.StringIO()
                stdout_esc = io.StringIO()
                with contextlib.redirect_stderr(stderr_esc), contextlib.redirect_stdout(stdout_esc):
                    rc_esc = osint.main(["fetch", f"{self.base_url}{path_suffix}", "--run-dir", str(run_dir)])
                self.assertEqual(rc_esc, 10)
                self.assertIn("[升级接管 EXIT=10]", stderr_esc.getvalue())
                self.assertNotIn("宿主", stderr_esc.getvalue())
                res_esc = json.loads(stdout_esc.getvalue())
                self.assertEqual(res_esc["escalation_kind"], expected_kind)
                if expected_kind == "binary_document":
                    self.assertTrue(Path(res_esc["snapshot_path"]).is_file())

            # 4. 状态 20 (BLOCKED_RECORD_GAP): Turnstile 验证码、硬付费墙与 HTTP 403 -> 自动记入 gaps.json
            for blocked_suffix in ("/turnstile", "/paywall", "/forbidden"):
                stderr_blk = io.StringIO()
                stdout_blk = io.StringIO()
                with contextlib.redirect_stderr(stderr_blk), contextlib.redirect_stdout(stdout_blk):
                    rc_blk = osint.main(["fetch", f"{self.base_url}{blocked_suffix}", "--run-dir", str(run_dir)])
                self.assertEqual(rc_blk, 20)
                self.assertIn("[合规熔断 EXIT=20]", stderr_blk.getvalue())

            gaps_data = json.loads((run_dir / "gaps.json").read_text(encoding="utf-8"))
            self.assertEqual(len(gaps_data["blocked_sources"]), 3)

            # 5. 并发批量模式 (--batch-file)
            batch_txt = run_dir / "urls.txt"
            batch_txt.write_text(
                f"{self.base_url}/fresh\n{self.base_url}/spa\n{self.base_url}/forbidden\n",
                encoding="utf-8",
            )
            stderr_b = io.StringIO()
            stdout_b = io.StringIO()
            with contextlib.redirect_stderr(stderr_b), contextlib.redirect_stdout(stdout_b):
                rc_batch = osint.main(
                    ["fetch", "--batch-file", str(batch_txt), "--run-dir", str(run_dir)]
                )
            self.assertEqual(rc_batch, 0)
            batch_summary = json.loads(stdout_b.getvalue())
            self.assertEqual(batch_summary["ok_count"], 1)
            self.assertEqual(batch_summary["escalate_count"], 1)
            self.assertEqual(batch_summary["blocked_count"], 1)


class TestACHMatrixAndEndToEndPipeline(unittest.TestCase):
    """测试 ACH 双行加权证伪（铁证胜弱传闻）、跨期预警回填与草稿一键拼装过 Lint 全流程。"""

    def _sample_ledger_entries(self):
        return [
            {
                "id": "E-001",
                "claim_group": "CG-01",
                "event_time_local": "2026-12-12 08:30 UTC+0",
                "event_time_utc8": "2026-12-12 16:30",
                "location": "北方航道港口",
                "actors": "港务局 / 过境散货船队",
                "description": "港务局公报确认北方航道单日通行 42 艘散货船，吞吐量较 11 月基期上升 18%。",
                "source_name": "Port Authority Gazette",
                "source_tier": "T0",
                "source_reliability": "A",
                "info_credibility": "1",
                "url": "https://port.example.gov/advisory/145",
                "published_date": "2026-12-12",
                "fetched_date": "2026-12-15",
                "pir_id": "PIR-1",
                "verification_method": "官方公报与海岸警卫队雷达记录双源核对",
                "caveats": "无",
                "cites": [],
                "lead_excerpt": "Port authorities confirmed 42 bulk carriers completed transit across the northern channel.",
            },
            {
                "id": "E-002",
                "claim_group": "CG-01",
                "event_time_local": "2026-12-12 12:00 UTC+0",
                "event_time_utc8": "2026-12-12 20:00",
                "location": "北方航道雷达站",
                "actors": "海岸警卫队 / 商船编队",
                "description": "海岸警卫队与劳氏日报AIS轨迹独立确认航道通畅，无异常停航。",
                "source_name": "Lloyd's List Maritime",
                "source_tier": "T1",
                "source_reliability": "A",
                "info_credibility": "1",
                "url": "https://lloyds.example.com/north-channel-dec12",
                "published_date": "2026-12-12",
                "fetched_date": "2026-12-15",
                "pir_id": "PIR-1",
                "verification_method": "AIS 轨迹核对",
                "caveats": "无",
                "cites": [],
                "lead_excerpt": "AIS tracking independently verified uninterrupted commercial passage of 42 bulk vessels.",
            },
            {
                "id": "E-003",
                "claim_group": "CG-01",
                "event_time_local": "2026-12-12 15:00 UTC+0",
                "event_time_utc8": "2026-12-12 23:00",
                "location": "伦敦海事保险市场",
                "actors": "海事承保商协会",
                "description": "海事承保商周报维持北方航道常规保费费率 0.2% 不变。",
                "source_name": "Reuters Maritime Desk",
                "source_tier": "T1",
                "source_reliability": "B",
                "info_credibility": "1",
                "url": "https://reuters.example.com/shipping-rates-dec12",
                "published_date": "2026-12-12",
                "fetched_date": "2026-12-15",
                "pir_id": "PIR-1",
                "verification_method": "费率报价单核实",
                "caveats": "无",
                "cites": [],
                "lead_excerpt": "Marine underwriters kept war-risk and transit premiums steady at 0.2 percent.",
            },
            {
                "id": "E-004",
                "claim_group": "CG-RUMOR-A",
                "event_time_local": "2026-12-11 20:00 UTC+0",
                "event_time_utc8": "2026-12-12 04:00",
                "location": "北方航道外围",
                "actors": "竞争港口公关部门",
                "description": "某竞争港口单方宣传稿声称北方航道因冰情全面封航。",
                "source_name": "Rival Port PR Office",
                "source_tier": "T2",
                "source_reliability": "C",
                "info_credibility": "4",
                "url": "https://rivalport.example.org/pr/dec11",
                "published_date": "2026-12-11",
                "fetched_date": "2026-12-15",
                "pir_id": "PIR-1",
                "verification_method": "与 AIS 实测轨迹比对证伪",
                "caveats": "利益相关方失实宣传",
                "cites": [],
                "lead_excerpt": "Rival port claimed northern channel operations halted.",
            },
            {
                "id": "E-005",
                "claim_group": "CG-RUMOR-B",
                "event_time_local": "2026-12-11 21:00 UTC+0",
                "event_time_utc8": "2026-12-12 05:00",
                "location": "北方航道",
                "actors": "航运论坛账号",
                "description": "地方论坛帖子称北方航道引航员无限期罢工。",
                "source_name": "Local Shipping Forum User",
                "source_tier": "T2",
                "source_reliability": "C",
                "info_credibility": "4",
                "url": "https://forum.example.org/thread/8821",
                "published_date": "2026-12-11",
                "fetched_date": "2026-12-15",
                "pir_id": "PIR-1",
                "verification_method": "港务局排班实录证伪",
                "caveats": "已被实测通行数据证伪",
                "cites": [],
                "lead_excerpt": "Forum post alleged indefinite pilot strike.",
            },
        ]

    def test_ach_weighted_scoring_beats_weak_rumor_flood_and_rejects_x6(self):
        entries = self._sample_ledger_entries()
        validated_ledger, _ = ledger.validate_and_enrich_ledger({"entries": entries})

        # H1（航道封航）仅违背 1 条 A1 铁证 (E-001, 权重 2.00) -> 原始不一致 = 1 条，但加权证伪分 = 2.00
        # H2（航道正常通行）违背 2 条 C4 弱宣传/传言 (E-004, E-005, 权重各 0.15) -> 原始不一致 = 2 条，但加权证伪分仅 0.30！
        # E-003 对三个假设全为 C / N -> 应被自动识别为“零诊断力证据”
        ach_payload = {
            "question": "北方航道当前真实通航状态评估",
            "hypotheses": [
                {"id": "H1", "title": "航道已全面封航"},
                {"id": "H2", "title": "航道保持正常满负荷通航"},
                {"id": "H3", "title": "半封航限流运行（兜底假设）"},
            ],
            "matrix": {
                "E-001": {"H1": "I", "H2": "C", "H3": "I"},
                "E-003": {"H1": "N", "H2": "C", "H3": "C"},
                "E-004": {"H1": "C", "H2": "I", "H3": "N"},
                "E-005": {"H1": "C", "H2": "I", "H3": "I"},
            },
        }
        res = ach_matrix.evaluate_ach(ach_payload, validated_ledger)
        self.assertEqual(res["scores"]["H1"]["raw_inconsistencies"], 1)
        self.assertEqual(res["scores"]["H2"]["raw_inconsistencies"], 2)
        # 关键断言：尽管 H2 原始不一致条数 (2) 多于 H1 (1)，加权证伪分 (0.30 < 2.00) 正确选出 H2 为最优假设！
        self.assertEqual(res["leading_hypothesis"], "H2")
        self.assertAlmostEqual(res["scores"]["H2"]["weighted_falsification_score"], 0.30)
        self.assertAlmostEqual(res["scores"]["H1"]["weighted_falsification_score"], 2.00)
        self.assertEqual(res["zero_diagnostic_evidence"], ["E-003"])

        # 测试 x6 证据硬性禁入 ACH 矩阵
        bad_ledger = {"entries": entries + [dict(entries[0], id="E-006", claim_group="X6", info_credibility="6")]}
        bad_ach = dict(ach_payload, matrix=dict(ach_payload["matrix"], **{"E-006": {"H1": "I", "H2": "C", "H3": "N"}}))
        with self.assertRaises(ach_matrix.ACHValidationError) as ctx:
            ach_matrix.evaluate_ach(bad_ach, bad_ledger)
        self.assertTrue(any("x6" in err for err in ctx.exception.errors))

    def test_end_to_end_workspace_backfill_assemble_and_lint_zero_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prev_dir = base / "prev_run"
            prev_dir.mkdir()
            (prev_dir / "osint-20261208-shipping.md").write_text(
                "# 上期报告\n\n## 四、指标与预警\n"
                "| 指标编号 | 可观测先行指标 | 当前状态 | 触发阈值 | 若触发则 |\n"
                "|---|---|---|---|---|\n"
                "| IND-01 | 北方航道单日散货船通行量 | 36 艘/日 | 跌破 20 艘/日 | 航道受阻概率上升 |\n",
                encoding="utf-8",
            )

            # 1. 初始化新工作区并从上期报告自动提取回填预警指标
            out_init = io.StringIO()
            with contextlib.redirect_stdout(out_init):
                rc_init = osint.main(
                    [
                        "workspace", "init",
                        "--topic", "北方航道航运核查",
                        "--slug", "north-channel",
                        "--base-dir", str(base / "runs"),
                        "--prev", str(prev_dir),
                    ]
                )
            self.assertEqual(rc_init, 0)
            init_meta = json.loads(out_init.getvalue())
            self.assertEqual(init_meta["backfilled_indicators_count"], 1)
            run_dir = Path(init_meta["run_dir"])

            # 2. 完善 pir.json 并回填上期指标状态
            pir_path = run_dir / "pir.json"
            pir_data = json.loads(pir_path.read_text(encoding="utf-8"))
            pir_data["geo_scope"] = {"included": ["北方航道及周边港口"], "excluded": ["内河支流"]}
            pir_data["actors"]["primary"] = ["港务局", "过境商船队"]
            pir_data["actors"]["secondary"] = ["海事承保商"]
            pir_data["previous_indicators_backfill"][0]["current_backfill_status"] = "未触发（实测升至 42 艘/日）"
            pir_data["previous_indicators_backfill"][0]["current_evidence_id"] = "E-001"
            pir_path.write_text(json.dumps(pir_data, ensure_ascii=False, indent=2), encoding="utf-8")

            # 台账尚空时，尝试请求进入阶段 3 门禁必须被阻断
            err_gate = io.StringIO()
            with contextlib.redirect_stderr(err_gate):
                self.assertEqual(
                    osint.main(["workspace", "validate", "--dir", str(run_dir), "--stage", "3"]),
                    1,
                )

            # 3. 写入台账与 ACH 矩阵
            entries_file = run_dir / "batch.json"
            entries_file.write_text(
                json.dumps(self._sample_ledger_entries(), ensure_ascii=False),
                encoding="utf-8",
            )
            self.assertEqual(
                osint.main(
                    ["ledger", "add", "--file", str(run_dir / "ledger.json"), "--entry-file", str(entries_file)]
                ),
                0,
            )

            ach_path = run_dir / "ach.json"
            ach_path.write_text(
                json.dumps(
                    {
                        "question": "北方航道当前真实通航状态评估",
                        "hypotheses": [
                            {"id": "H1", "title": "全面封航"},
                            {"id": "H2", "title": "正常通航"},
                            {"id": "H3", "title": "限流通航"},
                        ],
                        "matrix": {
                            "E-001": {"H1": "I", "H2": "C", "H3": "I"},
                            "E-002": {"H1": "II", "H2": "C", "H3": "I"},
                            "E-004": {"H1": "C", "H2": "I", "H3": "N"},
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            # 此时阶段 5 前置产物门禁全部校验通过
            self.assertEqual(
                osint.main(["workspace", "validate", "--dir", str(run_dir), "--stage", "5"]),
                0,
            )

            # 4. 用占位符极简草稿运行 workspace assemble 一键拼装完整报告，并直接通过 lint 硬门禁！
            draft_md = run_dir / "draft.md"
            draft_md.write_text(
                """# 北方航道航运态势 · 开源情报评估

## 摘要（BLUF）
北方航道未来两周**极可能**（80–95%）保持正常商业通航（高置信度），单日散货船通行量较 11 月基期上升 18%。

## 一、关键判断
1. 北方航道主航道在本月下半月**极可能**（80–95%）维持日均 35 艘以上正常通行水平，置信度**高**。依据：港务局公报与 AIS 实测双源确认（A1）。
   > **反证条件**——若港务局发布正式封航航行警告或连续 48 小时 AIS 实测过境船只跌破 10 艘，本判断作废。

## 二、事实基础
### 2.1 已确证事实
- 【事实】港务局公报与劳氏日报 AIS 轨迹独立确认 12 月 12 日共有 42 艘散货船安全通过北方航道，较 11 月基期增长 18%（A1，独立源 3）。

### 2.3 被证伪的说法
- 某竞争港口公关部门关于“航道全面封航”的说法已被实测 AIS 通行轨迹证伪。

## 三、分析
### 3.1 推演
- 【推断】保费费率维持 0.2% 不变说明伦敦承保市场未采信封航传言。
- 【评估】竞争港口散布封航传言**可能**（55–80%）意在诱导冬季现货货主改签南线港口长协（中等置信度）。
- 【预测】若未来 14 天内该海区未出现持续低于零下 25 摄氏度的极端寒潮，则本月航道周转效率大概率维持当前基线。

### 3.3 竞争假设分析（ACH）
{{ACH_MATRIX}}

## 六、情报缺口
{{STRUCTURAL_GAPS}}

---
{{APPENDIX_A}}

{{APPENDIX_BC}}
""",
                encoding="utf-8",
            )

            final_report = run_dir / "report.md"
            self.assertEqual(
                osint.main(
                    ["workspace", "assemble", str(draft_md), "--dir", str(run_dir), "-o", str(final_report)]
                ),
                0,
            )
            assembled_text = final_report.read_text(encoding="utf-8")
            self.assertIn("加权证伪得分（越低越优）", assembled_text)
            self.assertIn("上期预警指标本期回填核查表", assembled_text)
            self.assertIn("## 附录 B · 事件台账", assembled_text)
            self.assertIn("## 附录 C · 来源评级表", assembled_text)

            # 5. 拼装定稿直接过 lint_report.py 零错误放行！
            self.assertEqual(osint.main(["lint", str(final_report)]), 0)

    def test_proxy_resolution_and_config_check_engine_label(self):
        os.environ["OSINT_PROXY"] = "http://127.0.0.1:7890"
        try:
            pmap = config_loader.resolve_proxy_map()
            self.assertEqual(pmap, {"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"})

            err_cfg = io.StringIO()
            out_cfg = io.StringIO()
            with contextlib.redirect_stderr(err_cfg), contextlib.redirect_stdout(out_cfg):
                self.assertEqual(osint.main(["config-check"]), 0)
            self.assertIn("[抓取引擎] 当前模式：内置轻量引擎", err_cfg.getvalue())
            cfg_json = json.loads(out_cfg.getvalue())
            self.assertTrue(cfg_json["fetch_engine"]["proxy_active"])
        finally:
            os.environ.pop("OSINT_PROXY", None)


if __name__ == "__main__":
    unittest.main()
