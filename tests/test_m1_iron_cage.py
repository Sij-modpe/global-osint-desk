#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M1 里程碑单元测试集：去宿主化审计 + 引用图台账铁笼 + 定稿质量门禁 Linter + 统一 CLI。
M1 Milestone Unit Test Suite: De-hosting Audit, Citation Graph Ledger, Report Linter & Unified CLI.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import config_loader  # noqa: E402
import ledger  # noqa: E402
import lint_report  # noqa: E402
import osint  # noqa: E402


def make_entry(**overrides):
    """构造合规的 15 字段基准台账条目供各测试用例按需覆写。
    Helper factory producing a valid 15-field baseline ledger entry.
    """
    base = {
        "id": "E-001",
        "claim_group": "CLAIM-REDSEA-01",
        "event_time_local": "2026-12-14 09:00 UTC+3",
        "event_time_utc8": "2026-12-14 14:00",
        "location": "红海南部曼德海峡",
        "actors": "英国海上贸易行动办公室 (UKMTO) / 过境商船",
        "description": "UKMTO 发布第 142 号航行警告称曼德海峡以北 35 海里处发生不明水上无人艇抵近事件。",
        "source_name": "UKMTO",
        "source_tier": "T0",
        "source_reliability": "A",
        "info_credibility": "2",
        "url": "https://www.ukmto.org/indian-ocean/recent-incidents/2026-142",
        "published_date": "2026-12-14",
        "fetched_date": "2026-12-15",
        "pir_id": "PIR-1",
        "verification_method": "官方航行通告原件核对",
        "caveats": "无",
        "cites": [],
        "lead_excerpt": "UKMTO has received a report of an incident 35NM north of Bab el-Mandeb.",
    }
    base.update(overrides)
    return base


VALID_FULL_REPORT_MD = """# 红海航运态势 · 开源情报评估
编制时间：2026-12-15 ｜ 情报窗口：2026-12-08—2026-12-15 ｜ 密级：内部 ｜ 版本：v1.0

## 摘要（BLUF）
未来两周曼德海峡商船绕行率**极可能**（80–95%）维持高位（中等置信度），主要受近期水上无人艇抵近袭扰影响。

## 一、关键判断
1. 曼德海峡集装箱船保费附加费率在下月**极可能**（80–95%）上调 15%–25%，置信度**高**。依据：UKMTO 官方通告（A1）与两家海事保险经纪商独立费率报价单（B1）。
   > **反证条件**——若未来 14 天内主要护航编队公布联合护航走廊且连续两周零袭扰通报，本判断作废。
2. 部分中小型散货船船东短期内恢复苏伊士航线的可能性**大致对半**（45–55%），置信度**中**。依据：运价差额与绕行燃油成本接近平衡点（B2）。
   > **反证条件**——若伦敦保赔协会取消红海特别战争险除外条款，本判断作废。

## 二、事实基础
### 2.1 已确证事实（可直接引用）
- 【事实】UKMTO 与美国海事管理局分别通报 12 月 14 日曼德海峡以北 35 海里发生无人艇抵近事件，集装箱绕行量较 2026 年 11 月基期大幅上升 22%（A1，独立源 3）。

### 2.2 存疑但重要
- 【存疑】某地区航运论坛称某航运联盟已秘密签署全面停航协议（C3，单源，待核原因：联盟官方尚未披露）。

### 2.3 被证伪的说法
- 社交平台流传的“某大型油轮沉没视频”经反向检索确认为 2020 年旧画面。

## 三、分析
### 3.1 驱动因素与四层推演
- 【推断】保险费率跳升将直接挤压亚欧航线现货长协价差。
- 【评估】绕行好望角常态化**可能**（55–80%）在 2027 年 Q1 继续分流约 12% 全球有效运力（中等置信度）。
- 【预测】若未来 15 天内亚丁湾再次出现 ≥2 起实弹命中商船事件，则 30 天内亚欧线即期运价极可能突破每标箱 4500 美元。
"""

VALID_BRIEF_MD = """# 情报简报 · 红海航运安全周度扫描
**期号** OSINT-20261215-01 ｜ **窗口** 12-08—12-15 ｜ **密级** 内部 ｜ **编制** 2026-12-15 11:00

## 一、核心判断（BLUF）
红海南部商船绕行态势在下周**极可能**延续（高置信度），保费成本较上月基期显著上浮 18%。

## 二、三条要闻
1. **曼德海峡无人艇抵近** —— UKMTO 与 MARAD 独立确认海峡以北 35 海里处发生抵近袭扰（A1／独立源 2）
   影响：高价值班轮将继续维持好望角绕行航线。
2. **战争险费率报价上浮** —— 伦敦海事承保商将单航次附加费率由 0.5% 上调至 0.7%（B2／独立源 1）
   影响：单船航次保险支出增加约 15 万美元。
3. **苏伊士运河通行量回落** —— 运河管理局周度统计显示集装箱船过境艘次环比下降 14%（A2）
   影响：地中海枢纽港中转排期顺延 5–7 天。

## 三、趋势判断
- 【评估】主流班轮联盟维持绕行方案：**极可能**（80–95%），高置信度。依据：官方警告（A1）与保费上调（B2）。

## 四、预警指标（下期回填）
| 指标 | 当前 | 阈值 | 若触发则 |
|---|---|---|---|
| 战争险单航次费率 | 0.7% | 突破 1.0% | 散货船亦将大规模改道好望角 |

## 五、待核清单
- [ ] 某支线船东声称获局部安全通行豁免（当前 C3／单源）——需港口 AIS 连续轨迹核验

## 六、本期的判断可能错在哪
若各方在本周日内瓦斡旋中达成临时海事停火协议并由多边机构确认生效，上述保费与绕行判断将在 72 小时内失效。
"""


class TestDehostingAndConfig(unittest.TestCase):
    """验证 M1 第一支柱：去宿主化清理、三级配置加载与外部白名单作用域。"""

    def test_no_private_host_or_author_whitelist_residue(self):
        forbidden_tokens = [
            ".workbuddy",
            "agent_created",
            "瑞帕布利克",
            "糖喵",
            "奔跑中的小羔羊",
            "Kalyna",
        ]
        scan_targets = [REPO_ROOT / "SKILL.md"]
        scan_targets.extend((REPO_ROOT / "references").glob("*.md"))
        scan_targets.extend((REPO_ROOT / "scripts").glob("*.py"))

        for path in scan_targets:
            content = path.read_text(encoding="utf-8")
            for tok in forbidden_tokens:
                self.assertNotIn(
                    tok,
                    content,
                    f"文件 {path.name} 中仍残留宿主耦合或私有白名单标记: {tok}",
                )

        self.assertTrue((REPO_ROOT / "config" / "config.env.example").is_file())
        self.assertTrue((REPO_ROOT / "config" / "whitelist.example.json").is_file())
        self.assertTrue((REPO_ROOT / "references" / "delivery-adapters.md").is_file())

    def test_config_env_precedence_and_whitelist_domain_downgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            env_file = tmp_dir / "config.env"
            env_file.write_text(
                "OSINT_TEST_KEY_A=from_file\nOSINT_TEST_KEY_B=from_file_b\n",
                encoding="utf-8",
            )
            os.environ["OSINT_TEST_KEY_A"] = "from_process_env"
            os.environ.pop("OSINT_TEST_KEY_B", None)
            try:
                meta = config_loader.load_osint_config(explicit_path=str(env_file))
                self.assertEqual(os.environ["OSINT_TEST_KEY_A"], "from_process_env")
                self.assertEqual(os.environ["OSINT_TEST_KEY_B"], "from_file_b")
                self.assertEqual(meta["loaded_count"], 1)
            finally:
                os.environ.pop("OSINT_TEST_KEY_A", None)
                os.environ.pop("OSINT_TEST_KEY_B", None)

            wl_data = json.loads(
                (REPO_ROOT / "config" / "whitelist.example.json").read_text(encoding="utf-8")
            )
            # 领域内：保持升格 A 级
            in_dom = config_loader.evaluate_whitelist_source(
                "@example_maritime_tracker",
                topic_domain="航运物流",
                whitelist_data=wl_data,
            )
            self.assertIsNotNone(in_dom)
            self.assertTrue(in_dom["in_allowed_domain"])
            self.assertEqual(in_dom["effective_reliability"], "A")

            # 跨领域：强制自动降级为 C 级
            out_dom = config_loader.evaluate_whitelist_source(
                "@example_maritime_tracker",
                topic_domain="半导体光刻机管制",
                whitelist_data=wl_data,
            )
            self.assertIsNotNone(out_dom)
            self.assertFalse(out_dom["in_allowed_domain"])
            self.assertEqual(out_dom["effective_reliability"], "C")


class TestLedgerCitationGraphIronCage(unittest.TestCase):
    """验证 M1 台账铁笼：单源禁 A1、循环引用缩点、同源通稿归并、白名单跨界拦截与 PIR 缺口导航。"""

    def test_single_source_marked_x1_is_hard_rejected(self):
        data = {"entries": [make_entry(source_reliability="A", info_credibility="1")]}
        with self.assertRaises(ledger.LedgerValidationError) as ctx:
            ledger.validate_and_enrich_ledger(data)
        self.assertTrue(any("禁标 x1" in e for e in ctx.exception.errors))

    def test_circular_citation_collapses_to_single_source_and_blocks_x1(self):
        # 构造典型三方互引闭环：E-001 -> E-003 -> E-002 -> E-001
        e1 = make_entry(
            id="E-001",
            source_name="Agency Alpha",
            source_tier="T1",
            source_reliability="B",
            info_credibility="1",
            url="https://alpha.example.com/1",
            lead_excerpt="Alpha report distinct phrasing one.",
            cites=["E-003"],
        )
        e2 = make_entry(
            id="E-002",
            source_name="Media Beta",
            source_tier="T1",
            source_reliability="B",
            info_credibility="1",
            url="https://beta.example.com/2",
            lead_excerpt="Beta summary completely rewritten two.",
            cites=["E-001"],
        )
        e3 = make_entry(
            id="E-003",
            source_name="Portal Gamma",
            source_tier="T2",
            source_reliability="C",
            info_credibility="1",
            url="https://gamma.example.com/3",
            lead_excerpt="Gamma commentary distinct wording three.",
            cites=["E-002"],
        )
        with self.assertRaises(ledger.LedgerValidationError) as ctx:
            ledger.validate_and_enrich_ledger({"entries": [e1, e2, e3]})
        self.assertTrue(any("CIRCULAR_CITATION" in w for w in ctx.exception.warnings))
        self.assertTrue(any("有效独立末端信源数仅为 1" in err for err in ctx.exception.errors))

        # 当全部诚实降级为 x2/x3 时，允许入账，但独立印证数被强制锁定为 1 且自动写入循环引用存疑备注
        for item in (e1, e2, e3):
            item["info_credibility"] = "3"
            item["independent_sources"] = 3  # 故意虚报 3，测试引擎自动纠偏为 1
        validated, warnings = ledger.validate_and_enrich_ledger({"entries": [e1, e2, e3]})
        self.assertEqual(validated["entries"][0]["independent_sources"], 1)
        self.assertIn("循环引用", validated["entries"][0]["caveats"])
        self.assertTrue(any("INDEP_COUNT_ADJUSTED" in w for w in warnings))

    def test_wire_copy_near_duplicate_excerpt_merges_to_one_source(self):
        wire_sentence = (
            "The Ministry of Commerce announced new export licensing controls on gallium "
            "and germanium compounds effective December 31 across all customs ports."
        )
        e1 = make_entry(
            id="E-001",
            source_name="Outlet One",
            source_tier="T1",
            source_reliability="B",
            info_credibility="1",
            url="https://outlet1.example.com/news/101",
            lead_excerpt=wire_sentence,
        )
        e2 = make_entry(
            id="E-002",
            source_name="Outlet Two",
            source_tier="T1",
            source_reliability="B",
            info_credibility="1",
            url="https://outlet2.example.org/world/998",
            lead_excerpt=wire_sentence + " Officials declined further comment.",
        )
        with self.assertRaises(ledger.LedgerValidationError) as ctx:
            ledger.validate_and_enrich_ledger({"entries": [e1, e2]})
        self.assertTrue(any("SAME_ORIGIN_MERGED" in w for w in ctx.exception.warnings))

    def test_valid_corroboration_pir_quota_gaps_and_markdown_export(self):
        # PIR-1: 1 个 T0 + 2 个彼此独立 T1 -> 配额达标，且独立源 = 3 允许标 A1/B1
        e1 = make_entry(
            id="E-001",
            pir_id="PIR-1",
            source_name="UKMTO",
            source_tier="T0",
            source_reliability="A",
            info_credibility="1",
            url="https://www.ukmto.org/incidents/142",
            lead_excerpt="Official notice 142: USV sighting 35NM north of Bab el-Mandeb at 0600Z.",
        )
        e2 = make_entry(
            id="E-002",
            pir_id="PIR-1",
            source_name="Reuters Maritime",
            source_tier="T1",
            source_reliability="B",
            info_credibility="1",
            url="https://www.reuters.com/world/middle-east/red-sea-ship-2026-12-14",
            lead_excerpt="Ship crew aboard MV Horizon confirmed visual contact with unmanned craft via VHF.",
        )
        e3 = make_entry(
            id="E-003",
            pir_id="PIR-1",
            source_name="Lloyd's List",
            source_tier="T1",
            source_reliability="A",
            info_credibility="1",
            url="https://lloydslist.com/LL1150992/ais-track-anomaly",
            lead_excerpt="AIS telemetry shows abrupt 40-degree evasive maneuver at 13.12N 43.20E.",
        )
        # PIR-2: 仅有 1 个 T0 + 1 家转述该 T0 的 T1 媒体 -> 该 T1 末端根就是 T0，独立 T1 应为 0（缺 2 个独立 T1）
        e4 = make_entry(
            id="E-004",
            claim_group="CLAIM-PIR2",
            pir_id="PIR-2",
            source_name="Suez Canal Authority",
            source_tier="T0",
            source_reliability="A",
            info_credibility="2",
            url="https://www.suezcanal.gov.eg/stats/2026-w50",
            lead_excerpt="Weekly transit statistics recorded 212 vessels transiting north and south.",
        )
        e5 = make_entry(
            id="E-005",
            claim_group="CLAIM-PIR2",
            pir_id="PIR-2",
            source_name="Secondary Shipping Blog",
            source_tier="T1",
            source_reliability="B",
            info_credibility="2",
            url="https://shippingblog.example.com/suez-w50",
            lead_excerpt="Citing Suez Canal Authority weekly release, 212 ships crossed.",
            cites=["E-004"],
        )

        validated, _ = ledger.validate_and_enrich_ledger({"entries": [e1, e2, e3, e4, e5]})
        self.assertEqual(validated["entries"][0]["independent_sources"], 3)
        self.assertEqual(validated["entries"][3]["independent_sources"], 1)

        gaps = ledger.compute_pir_quota_gaps(validated, expected_pirs=["PIR-1", "PIR-2", "PIR-3"])
        self.assertFalse(gaps["all_pirs_quota_met"])
        self.assertTrue(gaps["pir_status"]["PIR-1"]["quota_met"])
        self.assertEqual(gaps["pir_status"]["PIR-1"]["independent_t0_count"], 1)
        self.assertEqual(gaps["pir_status"]["PIR-1"]["independent_t1_count"], 2)

        # PIR-2 中的 T1 条目因 cites E-004 (T0)，不虚增独立 T1 计数
        self.assertFalse(gaps["pir_status"]["PIR-2"]["quota_met"])
        self.assertEqual(gaps["pir_status"]["PIR-2"]["independent_t0_count"], 1)
        self.assertEqual(gaps["pir_status"]["PIR-2"]["independent_t1_count"], 0)
        self.assertEqual(gaps["pir_status"]["PIR-2"]["missing_t1"], 2)

        md = ledger.export_markdown_tables(validated)
        self.assertIn("## 附录 B · 事件台账", md)
        self.assertIn("## 附录 C · 来源评级表", md)
        self.assertIn("UKMTO", md)


class TestReportQualityGateLinter(unittest.TestCase):
    """验证 M1 定稿门禁 Linter：违禁模糊词、评级覆盖率、ICD 203 + 反证条件、四层混写。"""

    def test_valid_full_report_and_brief_pass_cleanly(self):
        res_report = lint_report.lint_markdown_text(VALID_FULL_REPORT_MD, mode="auto")
        self.assertTrue(res_report["passed"], msg=json.dumps(res_report, ensure_ascii=False))
        self.assertEqual(res_report["error_count"], 0)
        self.assertEqual(res_report["stats"]["rating_coverage_percent"], 100.0)

        res_brief = lint_report.lint_markdown_text(VALID_BRIEF_MD, mode="auto")
        self.assertTrue(res_brief["passed"], msg=json.dumps(res_brief, ensure_ascii=False))
        self.assertEqual(res_brief["stats"]["document_mode"], "brief")
        self.assertEqual(res_brief["error_count"], 0)

    def test_violating_report_caught_on_all_hard_gates(self):
        bad_md = """# 某地区事态综述

## 摘要（BLUF）
据悉近期当地冲突大幅升级，未来局势将持续紧张，不排除进一步恶化。

## 一、关键判断
1. 该国下月或将宣布紧急状态。

## 二、事实基础
### 2.1 已确证事实
- 【事实】综合多家媒体报道，边境口岸已于昨日关闭。【评估】此举似乎影响深远。
- 【事实】某部门发布内部整顿通知（A1／单源）。
- 【事实】网传某仓库夜间受损情况不明（C6）。
- 【预测】港口吞吐量接下来肯定会继续下滑。
"""
        res = lint_report.lint_markdown_text(bad_md, mode="report")
        self.assertFalse(res["passed"])
        codes = {issue["code"] for issue in res["issues"]}

        expected_codes = {
            "BANNED_UNATTRIBUTED",           # "据悉"
            "UNBENCHMARKED_DEGREE_WORD",     # "大幅" 无数字基期
            "BANNED_UNFALSIFIABLE_CLICHE",   # "局势将持续紧张"
            "BANNED_WEASEL_PROBABILITY",     # "不排除" / "或将" / "似乎"
            "BANNED_FAKE_MULTISOURCE",       # "综合多家媒体报道"
            "BLUF_MISSING_ICD203",           # BLUF 无标准概率词
            "BLUF_MISSING_CONFIDENCE",       # BLUF 无置信度
            "JUDGMENT_MISSING_ICD203",       # 关键判断 1 无标准概率词
            "JUDGMENT_MISSING_CONFIDENCE",   # 关键判断 1 无置信度
            "JUDGMENT_MISSING_FALSIFICATION",# 关键判断 1 无反证条件
            "MISSING_DUAL_AXIS_RATING",      # 第一条【事实】无 [A-F][1-6]
            "FOUR_LAYER_MIXING",             # 同一列表项混写【事实】与【评估】
            "CONTRADICTORY_X1_SINGLE_SOURCE",# A1 与 单源 自相矛盾
            "CITED_X6_UNASSESSABLE",         # 引用 C6 进已确证事实
            "PREDICTION_MISSING_CONDITION",  # 【预测】无触发条件
            "PREDICTION_MISSING_TIMEFRAME",  # 【预测】无明确时间窗
        }
        missing = expected_codes - codes
        self.assertFalse(missing, f"以下预期违规未被 Linter 捕获: {missing}\n实际捕获: {codes}")


class TestUnifiedCliEntryPoint(unittest.TestCase):
    """验证统一单入口 scripts/osint.py 的子命令路由与退出码契约。"""

    def test_osint_cli_ledger_and_lint_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            ledger_file = tmp_dir / "ledger.json"
            good_report = tmp_dir / "good_report.md"
            bad_report = tmp_dir / "bad_report.md"

            good_report.write_text(VALID_FULL_REPORT_MD, encoding="utf-8")
            bad_report.write_text("# 简报\n据悉不排除或将发生变动。\n", encoding="utf-8")

            self.assertEqual(osint.main(["ledger", "init", "--file", str(ledger_file)]), 0)

            entry_payload = json.dumps(make_entry(info_credibility="2"), ensure_ascii=False)
            self.assertEqual(
                osint.main(["ledger", "add", "--file", str(ledger_file), "--entry-json", entry_payload]),
                0,
            )

            # 试图写入单源 A1 -> 统一 CLI 必须返回非 0 退出码拦截
            bad_entry = json.dumps(make_entry(id="E-999", claim_group="SOLO", info_credibility="1"))
            self.assertEqual(
                osint.main(["ledger", "add", "--file", str(ledger_file), "--entry-json", bad_entry]),
                1,
            )

            # Linter 退出码契约：合规报告返回 0，违规报告返回 1
            self.assertEqual(osint.main(["lint", str(good_report)]), 0)
            self.assertEqual(osint.main(["lint", str(bad_report)]), 1)
            self.assertEqual(osint.main(["config-check"]), 0)


if __name__ == "__main__":
    unittest.main()
