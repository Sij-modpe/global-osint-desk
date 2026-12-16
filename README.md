# Global OSINT Desk：跨运行环境开源情报工程架构与方法论

**工程架构（中文）** ｜ [Engineering Architecture (EN)](#engineering-en) ｜ [方法论论文（中文）](#paper-zh) ｜ [Methodology Paper (EN)](#english)

> **导读**：本文档分为前后两个独立部分——**第一部分（工程篇）**阐述 `global-osint-desk` v2 的确定性程序架构、三态抓取路由、引用图独立源引擎、时空地理物理核验（GEOINT）及 Google Material Design 3 交互式地图工作台的实现原理与使用指南；**第二部分（方法论篇）**完整收录支撑本系统的情报科学理论基线论文《作为情报科学的范式之一：开源情报技术（OSINT）的原理与应用》（中英双语原稿）。

---

<a id="engineering-zh"></a>

# 第一部分：v2 工程架构原理与跨运行环境工具链

为消除不同大语言模型与客户端运行环境（Agent Runtime / Client）在长链路情报作业中的表现方差，本仓库在情报科学方法论之上构建了一套 **100% 基于 Python 3 标准库（零第三方运行时依赖）** 的确定性后端铁笼与 **Google Material Design 3（M3）** 交互式地理核验界面。

## 1. 核心架构原理：确定性程序链路 vs. Agent 认知链路

系统按认知容错率严格切分“零幻觉度量计算”与“启发式语义推演”的边界——凡属协议确定、批量同构或零容错逻辑运算的环节一律交由标准库程序强制执行；仅将跨语种机动寻址、竞争假设构造与定性博弈交由上层模型推理：

```mermaid
flowchart TD
    W["阶段 0: workspace.py<br/>初始化运行目录 · PIR 强校验 · 上期预警指标自动回填"] --> R["阶段 2 前端: gdelt_scan / rss_scan + 多语种定向寻址"]
    R --> F["阶段 2 中段: fetch_source.py 内置轻量引擎"]
    F -->|"EXIT 0 (静态正文达标)"| OK["DOM 去噪转纯净 Markdown + 发布日防旧闻比对 + SHA256 存证"]
    F -->|"EXIT 10 (动态 SPA / PDF 二进制)"| ESC["升级接管: 交由运行环境浏览器或文档解析组件读取"]
    F -->|"EXIT 20 (401·403 / 付费墙 / CAPTCHA)"| BLK["合规熔断: 严禁绕过! 自动记入 gaps.json 并横向转向 T0 原件"]
    OK --> L["阶段 3: ledger.py + geoint.py<br/>Tarjan 循环引用缩点 · 并查集通稿去重 · x1 硬门禁 · 时空物理核验"]
    ESC --> L
    L --> A["阶段 4: ach_matrix.py<br/>双轴评级加权证伪计分 + 零诊断力证据自动筛查"]
    A --> M["阶段 5: workspace assemble -> lint_report.py -> build_briefing.py<br/>毫秒级注入大表 -> 16 类违禁词/评级/ICD 203/四层混写硬门禁 -> M3 简报渲染"]
```

1. **跨运行环境去耦合与三级外部配置（`config_loader.py`）**：剥离特定平台私有工具原语与硬编码个人白名单。外部代理（`OSINT_PROXY` / `HTTPS_PROXY`）、投递凭据与用户自定义信源白名单（`whitelist.json`，支持 `allowed_domains` 领域内升格与跨领域自动降级为 `C/D`）统一遵循三级查找链：`进程环境变量 OSINT_*` → `工作区 .osint/` → `~/.config/osint-desk/`（Windows 兼容 `%USERPROFILE%\.osint-desk\`），敏感配置绝不进版本库。
2. **内置轻量抓取与三态分流存证（`fetch_source.py`）**：借鉴 Crawl4AI 的启发式网页去噪思想，基于纯标准库 `html.parser` 独立实现 DOM 噪声子树剪枝、HTML 转纯净 Markdown、JSON-LD/Meta/`<time>` 发布日级联提取及 PIR 时间窗旧闻预警（`OLD_NEWS_WARNING`），通过 `0 (OK)` / `10 (升级接管)` / `20 (合规熔断)` 退出码实现静态直取、上层运行环境组件接管与访问受限熔断的确定性流转。
3. **引用有向图末端独立源引擎（`ledger.py`）**：强制校验 15 字段完整性与 Admiralty `[A-F] × [1-6]` 双轴独立评级；采用 **Tarjan 强连通分量（SCC）算法** 识别 `A → B → C → A` 循环引用闭环并坍缩为单一源头簇，结合 **并查集（Union-Find）** 与首段字符 3-gram 相似度归并同源通稿；**从代码层硬性驳回“有效独立实源 `< 2` 却标 `x1`”的违规评级**，并实时计算每条 PIR 距 `>= 1 T0 + >= 2 独立 T1` 的补搜配额缺口。
4. **双行加权 ACH 矩阵与高速报告拼装（`ach_matrix.py` & `workspace.py`）**：联动台账双轴评级自动映射证据证伪权重（防止多条 `C3/C4` 弱传言在纯条数上压倒单一 `A1` 物理铁证），并列输出原始不一致条数与加权证伪分，自动高亮“零诊断力证据”；支持 `workspace init --prev` 跨周期自动提取上期预警指标回填，并通过 `{{ACH_MATRIX}}`、`{{APPENDIX_A}}`、`{{APPENDIX_BC}}`、`{{STRUCTURAL_GAPS}}` 占位符毫秒级零误差拼装定稿，最后经 `lint_report.py` 执行 16 类违禁词、评级覆盖率、ICD 203/反证条件与四层混写硬拦截。

## 2. 时空与地理物理核验（GEOINT）+ Google Material Design 3 交互工作台

针对图像与视频空间核查，系统采用“多模态提炼地物拓扑 → 确定性程序筛坐标与算物理约束 → 交互地图人工终核”三段式闭环，同时兼容 **通用命令行 Skill** 与 **MCP App 内嵌交互小窗口（`SEP-1865` 规范）** 双形态：

* **离线天体太阳与阴影硬证伪（`geoint sun`）**：纯标准库 `math` 实现 NOAA 天体力学公式（精度 `~0.05°`），离线计算任意经纬度与 UTC 时刻下的太阳方位角、高度角、理论阴影朝向与物影长度比，支持夜间/伪阴影一票证伪，以及由实测阴影朝向以 5 分钟步长反推当日 UTC 拍摄时间窗。
* **字节级原图 EXIF 取证（`geoint exif`）**：基于 `struct` 直接解析 JPEG `APP1` Little/Big-Endian TIFF 与 GPS 段，提取相机信息、度分秒 GPS 坐标、SHA256 哈希，并自动识别 `Photoshop` 等后期编辑软件签名或 PNG 截图元数据丢失风险。
* **免 Key 空间拓扑交集与历史气象核验（`geoint geocode / overpass / weather`）**：对接 OSM Nominatim 多语种地理编码、Overpass API 多地物链式 `around:<radius>` 缓冲区交集枚举（80m 大圆距离聚类去重）以及 Open-Meteo 历史逐小时云量与雨雪记录核验。
* **L1–L6 动态误差半径封顶与 Google Material Design 3 交互界面**：
  * 强制按证据支撑度绑定 `L1`（国家 `±250km`）至 `L6`（米级视线交会 `±5m`）误差半径与未终核评级上限，严防大模型伪精确坐标幻觉；
  * 地图复核台与邮件简报渲染全面遵循最新 **Google Material Design 3（M3）** 设计规范（动态色调五级表面容器、亮暗双主题实时同步、M3 分段底图切换按钮、过滤芯片与连续误差半径滑块）；
  * 在支持 `MCP Apps`（`ui://geoint/workbench.html`）的图形客户端中，调用 `geoint_open_workbench` 可直接在对话流内嵌小窗或右侧分屏栏（`aux_pane`）自动展开四底图（Esri 高清卫片 / OSM 街道 / OpenTopo 地形 / CARTO 暗色）交互地图，支持点击屋顶或拖拽星标图钉微调定标并一键回传对话上下文；在纯终端环境中亦可通过 `osint.py geoint map` 导出完全自包含的离线单文件 `.html` 与 `.geojson`。

## 3. 仓库结构与统一 CLI 速查

```text
global-osint-desk/
├── SKILL.md                          # 技能主入口与六阶段作业纪律规范
├── README.md                         # v2 工程架构原理说明（前篇）+ 中英双语方法论论文（后篇）
├── plugin.json / mcp_config.json     # 可选 Plugin 与零依赖 GEOINT MCP App 挂载清单
├── assets/
│   ├── geoint_mcp_app.html           # 单文件自包含 Google MD3 地理定位交互视图（内联 SDK 与 Leaflet）
│   └── logo.svg                      # 插件矢量图标
├── config/
│   ├── config.env.example            # 代理 / SMTP / Webhook 三级外部配置模板
│   └── whitelist.example.json        # 领域作用域用户自定义信源白名单模板
├── references/                       # 渐进式方法论参考库（度量衡、信源库、核验手册、伦理合规、模板、投递适配）
├── scripts/
│   ├── osint.py                      # 跨运行环境统一单入口 CLI 调度器
│   ├── config_loader.py              # 三级配置、代理构造器与白名单跨界自动降级求值器
│   ├── workspace.py                  # 工作区状态机、跨期预警指标回填与报告占位符拼装器
│   ├── fetch_source.py               # 内置轻量抓取引擎（DOM 去噪转 Markdown、防旧闻、0/10/20 三态路由）
│   ├── ledger.py                     # 15 字段事件台账、Tarjan 循环引用缩点与并查集独立源计数引擎
│   ├── geoint.py                     # 太阳阴影天体几何、二进制 EXIF、Overpass 拓扑搜点与 MD3 地图导出
│   ├── geoint_mcp_server.py          # 纯标准库 SEP-1865 GEOINT MCP App 服务端（Stdio JSON-RPC 2.0）
│   ├── ach_matrix.py                 # ACH 竞争假设双行加权证伪与零诊断力筛查引擎
│   ├── lint_report.py                # 定稿质量硬门禁（违禁词、评级覆盖率、ICD 203、反证条件与四层混写拦截）
│   ├── gdelt_scan.py / rss_scan.py   # 支持代理与外部源合并的多语种全景线索雷达
│   └── build_briefing.py / send_briefing.py / attach_payload.py  # M3 风格简报 HTML 渲染与投递工具
└── tests/                            # 纯标准库 unittest 全链路单测集（共 19 项单测与协议握手测试）
```

**常用统一 CLI 命令（仅需 Python 3.9+ 标准库）：**

```bash
# 1. 环境、代理与内置轻量引擎无敏自检
python scripts/osint.py config-check

# 2. 初始化新运行目录（可选 --prev 自动提取上期报告预警指标生成本期回填清单）
python scripts/osint.py workspace init --topic "红海航运安全周报" --slug red-sea --prev runs/prev_run

# 3. 内置轻量引擎抓取候选原文（自动完成 Markdown 提纯、发布日防旧闻核对、SHA256 存证与 0/10/20 三态路由）
python scripts/osint.py fetch "https://example.org/official-gazette" --run-dir runs/osint-20261215-red-sea

# 4. 写入 15 字段台账、执行引用有向图独立源核算并检查 PIR 配额缺口（>=1 T0 + >=2 独立 T1）
python scripts/osint.py ledger add --file runs/.../ledger.json --entry-file entries.json
python scripts/osint.py ledger gaps --file runs/.../ledger.json --pirs PIR-1,PIR-2 --require-met

# 5. 时空与地理物理核验（太阳阴影证伪 / 原图 EXIF / Overpass 地物交集 / 导出 Google MD3 交互复核地图）
python scripts/osint.py geoint sun --lat 47.5342 --lon 34.5985 --time "2026-12-09T11:00:00+02:00" --observed-azimuth 10
python scripts/osint.py geoint overpass --bbox 47.40,34.40,47.65,34.80 --feature railway --feature substation:200
python scripts/osint.py geoint map --title "北岸变电站定位复核" --lat 47.5342 --lon 34.5985 --granularity L4 -o review_map.html

# 6. 计算 ACH 双行加权矩阵、一键拼装报告大表并执行定稿 Linter 硬门禁（退出码 0 方可交付）
python scripts/osint.py ach evaluate --file runs/.../ach.json --ledger runs/.../ledger.json
python scripts/osint.py workspace assemble runs/.../draft.md --dir runs/... -o runs/.../report.md
python scripts/osint.py lint runs/.../report.md
python scripts/osint.py render-html runs/.../briefing.md -o runs/.../briefing.html

# 7. 运行全仓单元测试套件
python -m unittest discover -s tests -v
```

## 4. 工程开源参考与致谢

- **[Crawl4AI](https://github.com/unclecode/crawl4ai)**（作者：UncleCode，Apache-2.0 License）：本项目阶段 2 内置轻量抓取引擎（`scripts/fetch_source.py`）在“网页噪声子树剪枝与面向大模型的纯净 Markdown 提纯（LLM-friendly Clean Markdown Extraction）”设计上参考了 Crawl4AI 的架构理念（文献著录：`UNCLECODE. Crawl4AI: open-source LLM-friendly web crawler and scraper[CP/OL]. GitHub, 2024. https://github.com/unclecode/crawl4ai`）。本仓库全部后端代码均保持 100% Python 3 标准库独立实现，未复制或嵌入其源码。

---

<a id="engineering-en"></a>

# Part I (EN): Engineering Architecture & Cross-Runtime Toolchain (v2)

To eliminate performance variance across heterogeneous large language models and Agent Runtimes / Clients, `global-osint-desk` v2 pairs its intelligence-science doctrine with a deterministic **100% Python 3 standard-library backend toolchain (zero third-party runtime dependencies)** and a **Google Material Design 3 (M3)** interactive geolocation workbench.

## 1. Core Deterministic Engines & Quality Gates

1. **Cross-Runtime Decoupling & 3-Tier External Configuration (`config_loader.py`)**: Removes platform-specific primitives and private hardcoded whitelists. Proxies (`OSINT_PROXY` / `HTTPS_PROXY`), delivery credentials, and domain-scoped user whitelists (`whitelist.json` with automatic out-of-domain reliability downgrade) resolve via `Process Env` → `Workspace .osint/` → `~/.config/osint-desk/`.
2. **Built-in Lightweight Fetch Engine & 3-State Routing (`fetch_source.py`)**: Drawing architectural inspiration from Crawl4AI's heuristic DOM pruning and implemented purely in Python stdlib, the fetcher strips navigation/cookie chrome into clean Markdown, extracts canonical publication dates (JSON-LD / Meta / `<time>`) to flag out-of-window recycled news (`OLD_NEWS_WARNING`), archives SHA256 snapshots, and routes deterministically via exit codes: `0 (OK)`, `10 (ESCALATE_TO_AGENT)` for JS SPA shells or binary PDFs, and `20 (BLOCKED_RECORD_GAP)` for `401/403`, paywalls, or CAPTCHA challenges (strictly prohibiting bypasses and logging structural gaps to `gaps.json`).
3. **Citation-Graph Ledger & Independent Root Counting (`ledger.py`)**: Enforces all 15 event-ledger fields and dual-axis Admiralty ratings (`[A-F] × [1-6]`), runs **Tarjan's Strongly Connected Components (SCC)** algorithm to collapse circular-reporting loops (`A → B → C → A` = 1 root cluster), merges syndicated wire copies via **Union-Find** + character 3-gram similarity, **hard-rejects `x1` ratings backed by `< 2` independent terminal roots**, and reports per-PIR T0/T1 quota gaps.
4. **Weighted ACH Falsification, Compounding Workspace & Report Linter (`ach_matrix.py`, `workspace.py`, `lint_report.py`)**: Weights ACH inconsistencies by validated Admiralty ratings (preventing multiple `C3/C4` weak rumors from outweighing an `A1` primary proof) while flagging zero-diagnosticity evidence; extracts previous-cycle warning indicators (`workspace init --prev`) for compounding backfill; injects validated tables via placeholders (`workspace assemble`); and enforces zero banned vague phrases, 100% fact-rating coverage, ICD 203 + confidence + falsification triads, and 4-layer epistemic isolation (`lint`).
5. **Spatiotemporal GEOINT Engine & Google Material Design 3 MCP App (`geoint.py` & `geoint_mcp_server.py`)**:
   - **Deterministic Forensics**: Offline NOAA solar azimuth/elevation & shadow-ratio verification + capture time-window inversion (`geoint sun`), stdlib binary JPEG EXIF/GPS & editing-software detection (`geoint exif`), zero-key Nominatim/Overpass chained multi-feature topological search (`geoint overpass`), and Open-Meteo hourly historical cloud/precipitation cross-checks (`geoint weather`).
   - **L1–L6 Error-Radius Discipline & Google Material Design 3 UI**: Enforces honest error-radius reporting (`L1 ±250km` down to `L6 ±5m`) and renders an interactive 4-basemap review workbench (Esri World Imagery / OSM / OpenTopoMap / CARTO Dark) built to the latest **Google Material Design 3** specification (5-tier tonal surface containers, live Light/Dark sync, segmented basemap buttons, filter chips, continuous radius slider, and click/drag rooftop pin fine-tuning). Operates both as a standalone single-file `.html` + `.geojson` generator and as a zero-dependency **SEP-1865 MCP App** (`ui://geoint/workbench.html`) opening inline in chat or in the client's side pane (`aux_pane`) with one-click verified coordinate round-tripping.

## 2. Quick Start & Open-Source Credits

```bash
python scripts/osint.py config-check
python scripts/osint.py workspace init --topic "Red Sea Maritime Security" --slug red-sea
python scripts/osint.py fetch "https://example.org/notice" --run-dir runs/osint-20261215-red-sea
python scripts/osint.py ledger add --file runs/.../ledger.json --entry-file entries.json
python scripts/osint.py geoint map --title "Substation Review" --lat 47.5342 --lon 34.5985 --granularity L4 -o map.html
python scripts/osint.py workspace assemble runs/.../draft.md --dir runs/... -o runs/.../report.md
python scripts/osint.py lint runs/.../report.md
python -m unittest discover -s tests -v
```

- **Open-Source Acknowledgment**: **[Crawl4AI](https://github.com/unclecode/crawl4ai)** (by UncleCode, Apache-2.0 License) inspired the heuristic DOM pruning and LLM-friendly clean Markdown extraction design in `scripts/fetch_source.py`. All backend code in this repository remains an independent 100% Python 3 standard-library implementation without vendoring Crawl4AI source code.

---
---

<a id="paper-zh"></a>

> **以下为第二部分：情报科学方法论基线论文（中英双语原稿） / Part II: Original Intelligence-Science Methodology Paper**

# 作为情报科学的范式之一：开源情报技术（OSINT）的原理与应用

[返回顶部工程架构](#engineering-zh) ｜ **中文论文** ｜ [English Paper](#english)

> **摘要**：开源情报技术（OSINT）的任务聚焦于两个维度：第一层是尽可能拓宽信息来源，第二层是将未经处理的信息噪声转化为高置信度的情报。本文旨在简要梳理其主要工作流程。一般而言，一项开源情报技术工作首先从情报循环的需求端出发，经 Admiralty 双轴信息来源评估（信息质量检验）、结构化竞争假设分析（ACH，处理信息矛盾），到情报共同体指令（ICD）203 的概率语言规范（结论置信度评级），再到溯源、时间与地理三个维度的核验技术，并讨论人工智能的精度红线与法律伦理边界。
>
> **关键词**：开源情报；情报循环；情报科学

---

## 引言

信息在传播的过程中难免会出现失真现象。在人类历史中，各种主体会出于自身的种种考量，充分利用信息失真的不可避免性来达成相应的目的。而在近现代，这一特性在新闻传播学中得到更为广泛的应用，其已然上升为政府治理和国家竞争的重要手段。闭源情报虽然可置信度极高，但鉴于其敏感性和难获取性，难以作为决策主体进行信息整合的主要手段。因此，美国及北大西洋公约组织（NATO）率先将开源情报技术（Open-Source Intelligence, OSINT）引入自身情治体系中。对于从事区域政治及安全研究的人员而言，闭源信息不仅难以获取，即使持有闭源信息，其不可溯源性也容易遭到同行评审的质疑，因此，开源情报技术便成为极为重要的研究工具。而之于普通人，合理使用这一技术有助于掌握到相对可信的信息。

## 1 公开信息的两个失效模式

公开信息的可得性虽然在持续上升，但"搜到了"与"知道了"之间的鸿沟并没有因此收窄。实践中的失效大多可以归约为以下两类。

**其一，无靶采集。** 缺乏事先定义的情报需求（PIR，priority intelligence requirement）的情况下，信息采集便等同于为无方向的浏览。所以，明晰的情报需求是开展开源情报收集的基础环节。[6]

**其二，评级缺失。** 一些媒体通常会把转载当成印证。A 媒体引 B 通讯社、B 引 A 的原始报道，在"综合多家媒体报道"的措辞下被计为多个独立来源。来源评估体系存在的意义，正是让每一条信息都携带可追溯的可靠性标定[6][7]。

## 2 情报循环与需求定义

情报循环通常包含四个阶段：方向（direction）—采集（collection）—处理（processing）—分发（dissemination）[6]。"方向"阶段通常包含情报需求及其优先级排序。

```mermaid
flowchart LR
    D["方向<br/>PIR / EEI · 时空范围 · 置信度门槛"] --> C["采集<br/>面感知 + 定点回溯"]
    C --> P["处理<br/>双轴评级 · 独立性判定"]
    P --> A["分析<br/>ACH · 诊断性证据"]
    A --> S["分发<br/>带评级的结论 · 待核清单"]
    S -. "指标回填：复利机制（由分发回流至方向）" .-> D
```

其中有两个细节需要强调。第一，需求定义约束的是终止条件。没有预设的时间窗口与置信度门槛，采集会无限蔓延，信息的噪声亦会放大，信息采集的成本会被无意义提高。第二，循环末端的指标回填是情报工作产生福利的重要步骤。分发阶段产出的预警指标（当前值、触发阈值、触发后果）应在下一循环逐项回填——这使每一次作业成为下一次作业的输入，而非孤立的重复劳动。

## 3 来源评估：双轴评级与独立性判定

现代来源评估的通行框架是 Admiralty（NATO）体系[6][7]。在该框架下，对每一条信息分别标定两个维度，且两个维度在评估时相互隔离——来源的可靠性不得影响对信息本身的判断。

| 维度 | 记号 | 含义 |
|---|---|---|
| 来源可靠性 | **A–F** | A 完全可靠 → E 不可靠；F 无法判定 |
| 信息可信度 | **1–6** | 1 已被其他独立来源证实 → 5 与现有信息矛盾；6 无法判定 |

结合该体系，双轴评估时有以下注意事项：

**一、两轴不得合并。** 举例而言， "B2"（通常可靠的来源、大概为真的信息）不是一个"可信度分数"，不代表其信息完全可信。完全可靠的来源也可能传递失实信息，不可靠的来源偶尔也有真实信息（如各种匿名消息）。

**二、独立性按末端实源计数。** 转引链上无论隔多少层，独立来源数只按可追溯到的原始信源计算，互引的双方归并为同一来源。

**三、口径冲突并列。** 当两个可信来源给出互相矛盾的数字（如产量、伤亡）时，须将矛盾如实并列、标注各自评级。这是因为矛盾本身就是情报。当若干口径对于同一件事的信息出现矛盾时，要么某些口径的信息不实，要么这其中存在未知的关键信息。

## 4 分析策略：结构化竞争假设

情报分析的要害不在于信息不足，而是确认偏差、以己度人、后见之明等认知层面的偏差。结构化分析技术（SATs）认为这种偏差无法靠分析者的智识水平来消除，只能依靠程序化矫正[2]。

其中最核心的是 Heuer 的竞争假设分析（ACH）[1]。该分析方法把所有合理假设并列，逐条证据逐一检验其与各假设的一致性，最终采信的标准不是"最像真的"的假设，而是被证伪证据最少的假设。

此外，该分析策略还引入诊断性证据作为辅助。试想如果一个证据同所有假设相匹配，即使它确实具有极高新闻价值，但它对于假设的检验毫无意义，因为它无法区分任何一个假设。

## 5 置信度与可能性语言

ICD 203[3]确立了两个必须分离的表达维度：分析置信度（高/中/低，描述判断的证据基础强弱）与估计性概率（描述事件的估计可能性）。两者不得在同一句话中混用——"我高度置信地认为它不太可能发生"是一个合法陈述，"很可能（高置信度）"则混淆了两个维度。

估计性概率使用校准的七级语言，每级绑定概率区间[3][4]：

| 术语 | 概率区间 |
|---|---|
| 几乎确定（almost certain） | 95–99% |
| 极可能（very likely） | 80–95% |
| 可能（likely） | 55–80% |
| 大致均等（roughly even chance） | 45–55% |
| 不太可能（unlikely） | 20–45% |
| 极不可能（very unlikely） | 5–20% |
| 几乎不可能（almost no chance） | 1–5% |

规范的反面同样重要："不排除""或将""存在可能"这类无操作表述应被禁用——它们不绑定任何区间，因此无法被后续证据证伪或证实，也就无法回填校验。Kent 在六十多年前的告诫至今成立：模糊的词汇不是在表达不确定性，而是在掩盖分析分歧[4][5]。

## 6 核验技术：从溯源到地理定位

OSINT除了评估信息外，还提供了三个维度的技术作为OSINT的核验方法[8][10][11]。

**其一，溯源链。** 对每条关键信息追问五件事：谁首发、何时首发、有无原文链接、是否可独立访问、转述时内容有无变形（从另一个版本来看，即著名的5W1H原则）。信息溯源的终点应当是可独立访问的原始载体，例如官方公报、司法文书、一手影像等。只要隔一层转述，那么信息的评级便降一档。

**其二，时间核验。** 影子方位与太阳高度角、植被季节、光线方向都可以对拍摄时间进行约束与核对。这一技术用于核验"旧酒装新瓶"的图像极具价值。在俄乌战争中，俄方信源曾多次使用旧有图片为自身制造占领宣称。

**其三，地理定位。** Bellingcat 式定位具有明晰的线索清单：招牌文字、车牌制式、建筑风格、植被、行车方向。基于这些线索可以实现对候选区域的缩小，同时可与卫星影像逐点比对。AI 定位模型已显著进步——PIGEON 在街景图像上可实现全球 25 公里内超过 40% 的命中率[9]——但精度分布极不均匀：在地标性窄分布图像上表现优异的模型，对未见过的一般场景泛化能力有限[9]。大模型固然可以缩小搜索空间，但不能直接充当证据。

## 7 法律与伦理边界

公开可获取不等于可任意使用，其有以下边界。

**一、个人信息红线。** 以识别、定位真实个人为目的的聚合分析，触及个人信息保护的法律与伦理底线，无论技术是否可行，都不应当执行。

**二、操作者安全（OPSEC）。** 采集行为本身会留下痕迹。查询什么、用什么查询、以什么频率查询，都需要与情报需求相匹配。在互联网中，过度采集对操作者与信息来源双方都是暴露。

**三、公开≠授权。** 未加密可访问的信息，其再分发、聚合与商业化仍受著作权、数据保护与平台条款约束。

## 8 结语

本文的介绍无疑向读者和用户传达以下事实：在AI技术时代，高效的信息采集已不再是爬虫程序设计者的专利，但最重要的不在于"收集信息"，而在于"评估信息"。开源情报分析技术是一套公开且成熟的情报科学工作方法，尽管情报科学拥有诸多其他模型工具，但这套方法显然能提供更便捷、更廉价的信息整合与分析的解决方案。

---

## 参考文献

1. HEUER R J. Psychology of intelligence analysis[M]. Reston, VA: Central Intelligence Agency, Center for the Study of Intelligence, 1999.
2. HEUER R J, PHERSON R H. Structured analytic techniques for intelligence analysis[M]. 3rd ed. Thousand Oaks, CA: CQ Press, 2019.
3. OFFICE OF THE DIRECTOR OF NATIONAL INTELLIGENCE. Intelligence Community Directive 203: analytic standards[S]. Washington, DC: ODNI, 2007 (revised 2015-01-02).
4. KENT S. Words of estimative probability[J]. Studies in Intelligence, 1964, 8(4).
5. KENT S. Strategic intelligence for American world policy[M]. Princeton: Princeton University Press, 1949.
6. UK MINISTRY OF DEFENCE. JDP 2-00: intelligence, counter-intelligence and security support to joint operations[S/OL]. Shrivenham: Development, Concepts and Doctrine Centre, 2023.
7. US DEPARTMENT OF THE ARMY. FM 2-22.3: human intelligence collector operations[S]. Washington, DC: Headquarters, Department of the Army, 2006.
8. NATO. NATO open source intelligence handbook[S/OL]. Version 1.2, 2002.
9. HAAS L, SKRETA M, ALBERTI S, et al. PIGEON: predicting image geolocations[C]//Proceedings of the IEEE/CVF Conference on Computer Vision and Pattern Recognition (CVPR). Seattle: IEEE, 2024: 12893-12902.
10. HIGGINS E. We are Bellingcat: global crime, online sleuths, and the bold future of news[M]. London: Bloomsbury, 2021.
11. HASSAN N A, HIJAZI S. Open source intelligence methods and tools: a practical guide to online intelligence[M]. Cham: Springer, 2018.

---

<a id="english"></a>

# As One Paradigm of Intelligence Science: Principles and Applications of Open-Source Intelligence (OSINT) Technology

[Back to Engineering Architecture](#engineering-en) ｜ [中文论文](#paper-zh) ｜ **English Paper**

> **Abstract**: The task of open-source intelligence (OSINT) focuses on two dimensions: the first is to broaden the sources of information as far as possible, and the second is to convert unprocessed information noise into high-confidence intelligence. This paper aims to outline briefly its main workflow. In general, an OSINT operation begins at the requirement end of the intelligence cycle, passes through Admiralty two-axis source evaluation (information quality checking) and Analysis of Competing Hypotheses (ACH, for handling contradictory information), reaches the estimative-probability language of Intelligence Community Directive (ICD) 203 (confidence grading of conclusions), and then proceeds to verification techniques across three dimensions — provenance, time, and geography — before discussing the accuracy red lines and legal-ethical boundaries that apply to artificial intelligence.
>
> **Keywords**: open-source intelligence; intelligence cycle; intelligence science

## Introduction

Information is inevitably distorted in the course of transmission. Throughout human history, various actors have, for their own considerations, made full use of the inevitability of information distortion to achieve their ends. In modern times, this property has been applied more extensively in journalism and communication studies and has risen to become an important instrument of government governance and state competition. Although closed-source intelligence is highly credible, its sensitivity and difficulty of access make it hard to serve as the principal means of information integration for decision-makers. The United States and the North Atlantic Treaty Organization (NATO) were therefore the first to introduce open-source intelligence (OSINT) into their intelligence and security apparatus. For researchers in regional politics and security studies, closed-source information is not only difficult to obtain; even when held, its untraceability is liable to draw objections in peer review. OSINT has thus become an extremely important research tool. For ordinary people, the reasonable use of this technique helps in obtaining relatively trustworthy information.

## 1 Two Failure Modes of Public Information

Although the availability of public information continues to rise, the gap between "having found" and "knowing" has not narrowed accordingly. Most failures in practice can be reduced to the following two types.

**First, targetless collection.** In the absence of a predefined priority intelligence requirement (PIR), information collection amounts to undirected browsing. A clear intelligence requirement is therefore the foundational step of OSINT collection [6].

**Second, missing grading.** Some media outlets routinely treat re-reporting as corroboration: outlet A cites wire service B, B cites A's original story, and under the phrase "multiple media outlets report" the item is counted as several independent sources. The purpose of a source-evaluation system is precisely to make every item carry a traceable reliability marker [6][7].

## 2 The Intelligence Cycle and Requirement Definition

The intelligence cycle usually comprises four stages: direction, collection, processing, and dissemination [6]. The "direction" stage generally contains the intelligence requirements and their prioritization.

```mermaid
flowchart LR
    D["Direction<br/>PIR / EEI · scope · confidence threshold"] --> C["Collection<br/>surface awareness + targeted retro-search"]
    C --> P["Processing<br/>two-axis grading · independence test"]
    P --> A["Analysis<br/>ACH · diagnostic evidence"]
    A --> S["Dissemination<br/>graded conclusions · verification queue"]
    S -. "Indicator feedback: compounding (from dissemination back to direction)" .-> D
```

Two details deserve emphasis. First, requirement definition constrains the termination condition. Without a preset time window and confidence threshold, collection expands without limit, the noise in the information is amplified, and the cost of collection is raised without purpose. Second, indicator feedback at the end of the cycle is an important step in producing the benefits of intelligence work. The warning indicators produced at dissemination (current value, trigger threshold, consequence of triggering) should be filled back item by item in the next cycle — which makes each operation an input to the next rather than an isolated repetition of labor.

## 3 Source Evaluation: Two-Axis Grading and the Independence Test

The prevailing framework for modern source evaluation is the Admiralty (NATO) system [6][7]. Under it, two dimensions are marked separately for each item, and the two are kept isolated at the moment of assessment — the reliability of the source must not influence the judgment of the information itself.

| Dimension | Notation | Meaning |
|---|---|---|
| Source reliability | **A–F** | A completely reliable → E unreliable; F cannot be judged |
| Information credibility | **1–6** | 1 confirmed by other independent sources → 5 contradicted by existing information; 6 cannot be judged |

Within this framework, the following points require attention in two-axis assessment:

**One, the two axes must not be collapsed.** For example, "B2" (a usually reliable source, probably true information) is not a "credibility score" and does not mean the information is entirely credible. A fully reliable source can still pass on false information, and an unreliable source may occasionally provide true information (as with various anonymous tips).

**Two, independence is counted at the terminal real source.** However many layers a citation chain runs through, the count of independent sources is computed only from the original source that can be traced; two parties citing each other are merged into a single source.

**Three, conflicting accounts are juxtaposed.** When two credible sources give contradictory numbers (output, casualties), the contradiction must be set out as it stands and each figure marked with its own grade. This is because the contradiction is itself intelligence: when accounts of the same event conflict, either some of them are untrue, or there exists unknown key information.

## 4 Analytic Strategy: Structured Competing Hypotheses

The crux of intelligence analysis lies not in insufficient information but in cognitive biases such as confirmation bias, mirror-imaging, and hindsight. Structured analytic techniques (SATs) hold that such bias cannot be eliminated by the analyst's intellect, only by procedural correction [2].

Central among them is Heuer's Analysis of Competing Hypotheses (ACH) [1]. This method sets all plausible hypotheses side by side and tests each item of evidence against every hypothesis; the criterion for adoption is not the hypothesis that "sounds truest" but the one carrying the least disconfirming evidence.

In addition, this strategy introduces diagnostic evidence as an aid. Consider: if an item of evidence is consistent with all hypotheses, then however newsworthy it may be, it contributes nothing to the testing of the hypotheses, because it cannot discriminate among any of them.

## 5 Confidence and the Language of Likelihood

ICD 203 [3] establishes two expressive dimensions that must be separated: analytic confidence (high / moderate / low, describing the strength of the evidentiary base) and estimative probability (describing the estimated likelihood of an event). The two must not be mixed within one sentence — "I am highly confident that it is unlikely to occur" is a legitimate statement, whereas "likely (high confidence)" conflates the dimensions.

Estimative probability uses a calibrated seven-level lexicon, each level bound to a probability range [3][4]:

| Term | Probability range |
|---|---|
| almost certain | 95–99% |
| very likely | 80–95% |
| likely | 55–80% |
| roughly even chance | 45–55% |
| unlikely | 20–45% |
| very unlikely | 5–20% |
| almost no chance | 1–5% |

The reverse of the norm matters equally: vacuous formulations such as "cannot be ruled out," "may," and "there exists a possibility" should be prohibited — they bind no range, so they can neither be confirmed nor disconfirmed by later evidence, and therefore cannot be scored on feedback. Kent's admonition of more than sixty years ago still holds: vague words do not express uncertainty, they conceal analytic disagreement [4][5].

## 6 Verification Technique: From Provenance to Geolocation

Beyond evaluating information, OSINT provides three dimensions of technique as its verification methods [8][10][11].

**First, the provenance chain.** Five questions are asked of every key item: who published it first, when, whether there is a link to the original, whether it is independently accessible, and whether the content was deformed in retelling (in another version, the well-known 5W1H principle). The endpoint of provenance should be an independently accessible original carrier — an official gazette, a court document, first-hand imagery, and so on. Every layer of retelling lowers the grade by one step.

**Second, temporal verification.** Shadow azimuth and solar elevation, seasonal vegetation, and the direction of light can all constrain and cross-check the time of capture. This technique is highly valuable for verifying images of "new wine in old bottles," that is, recycled imagery. In the Russia–Ukraine war, Russian sources have repeatedly used old pictures to manufacture claims of occupation.

**Third, geolocation.** The Bellingcat approach has a clear checklist of cues: signage lettering, licence-plate format, architectural style, vegetation, and direction of traffic. These cues narrow the candidate area and allow point-by-point comparison with satellite imagery. AI geolocation models have improved markedly — PIGEON achieves over 40% accuracy within 25 km worldwide on street-view imagery [9] — but the accuracy distribution is highly uneven: models that excel on narrow, landmark-rich distributions generalize poorly to unseen ordinary scenes [9]. A large model may narrow the search space, but it cannot serve directly as evidence.

## 7 Legal and Ethical Boundaries

Public accessibility does not mean freedom of use. The following boundaries apply.

**One, the personal-data red line.** Aggregated analysis aimed at identifying or locating a real individual touches the legal and ethical floor of personal-data protection and should not be carried out, whether or not the technique is feasible.

**Two, operational security (OPSEC).** Collection itself leaves traces. What is queried, with what tool, and at what frequency must all be matched to the intelligence requirement. On the internet, over-collection exposes both the operator and the sources.

**Three, public does not mean licensed.** For unencrypted, accessible information, redistribution, aggregation, and commercialization remain subject to copyright, data-protection law, and platform terms.

## 8 Conclusion

What this paper presents conveys the following fact to readers and users: in the age of AI, efficient information collection is no longer the exclusive preserve of crawler programmers, but what matters most is not "collecting information" — it is "evaluating information." OSINT analysis is an open and mature working method within intelligence science; although the field possesses many other models and tools, this method evidently provides a more convenient and cheaper solution for information integration and analysis.

---

## References

1. HEUER R J. Psychology of intelligence analysis[M]. Reston, VA: Central Intelligence Agency, Center for the Study of Intelligence, 1999.
2. HEUER R J, PHERSON R H. Structured analytic techniques for intelligence analysis[M]. 3rd ed. Thousand Oaks, CA: CQ Press, 2019.
3. OFFICE OF THE DIRECTOR OF NATIONAL INTELLIGENCE. Intelligence Community Directive 203: analytic standards[S]. Washington, DC: ODNI, 2007 (revised 2015-01-02).
4. KENT S. Words of estimative probability[J]. Studies in Intelligence, 1964, 8(4).
5. KENT S. Strategic intelligence for American world policy[M]. Princeton: Princeton University Press, 1949.
6. UK MINISTRY OF DEFENCE. JDP 2-00: intelligence, counter-intelligence and security support to joint operations[S/OL]. Shrivenham: Development, Concepts and Doctrine Centre, 2023.
7. US DEPARTMENT OF THE ARMY. FM 2-22.3: human intelligence collector operations[S]. Washington, DC: Headquarters, Department of the Army, 2006.
8. NATO. NATO open source intelligence handbook[S/OL]. Version 1.2, 2002.
9. HAAS L, SKRETA M, ALBERTI S, et al. PIGEON: predicting image geolocations[C]//Proceedings of the IEEE/CVF Conference on Computer Vision and Pattern Recognition (CVPR). Seattle: IEEE, 2024: 12893-12902.
10. HIGGINS E. We are Bellingcat: global crime, online sleuths, and the bold future of news[M]. London: Bloomsbury, 2021.
11. HASSAN N A, HIJAZI S. Open source intelligence methods and tools: a practical guide to online intelligence[M]. Cham: Springer, 2018.
