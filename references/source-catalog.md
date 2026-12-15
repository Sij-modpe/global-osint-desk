# 全球开源源目录

> **目录**：一、T0 一手源 ｜ 二、T1 优质二手 ｜ 三、T2 三手源 ｜ 四、语种关键词策略 ｜ 五、用户指定信源白名单 ｜ 六、采集面自检

> **使用须知**
> 1. 本表只保证**机构与产品的存在及其性质**，不保证具体 API 路径、免费额度、注册门槛长期有效。调用前先看官方站点当前文档，端点变更属常态。
> 2. "已知偏向"一栏是**结构性特征**（谁出钱、服务谁的利益、受何种审查），不是对其内容真伪的判决。B 级来源照样能出 A1 信息。
> 3. 任何单一来源都不得作为判断基石。本表的用途是**布置采集面**，不是提供答案。

---

## 一、T0 一手源（原始文件与数据）

### 1.1 多边机构

| 源 | 内容 | 语言 | 备注 |
|---|---|---|---|
| UN Digital Library（undocs.org） | 安理会决议、报告、表决记录 | 中英法俄西阿 | 决议原文是判断合法性与立场的一手依据 |
| UN Security Council 制裁清单 | 制裁名单与列名理由 | 英 | 与各国国内执行清单常有差异，需比对 |
| ReliefWeb（reliefweb.int） | 人道危机报告、情况更新，有公开 API | 英 | 更新快，但多为机构自报，数字偏保守 |
| UN Comtrade | 双边贸易流数据，有 API | 英 | 滞后 2–6 个月；转口贸易失真严重 |
| World Bank Open Data | 宏观与发展指标 | 英 | 口径统一，但年度滞后 |
| IMF Data / Article IV 报告 | 宏观、金融稳定评估 | 英 | Article IV 含国别结构性判断，价值高于新闻 |
| BIS / OECD / WTO 数据库 | 金融、监管、贸易措施 | 英 | WTO 贸易监测报告是关税与非关税措施的好用汇总 |

### 1.2 国别官方（择要，按议题扩展）

| 辖区 | 源 | 内容 |
|---|---|---|
| 美国 | Federal Register（federalregister.gov，有 API） | 法规、制裁、出口管制公告的**原始发布处**；BIS Entity List 增补即在此 |
| 美国 | Congress.gov API | 法案文本、进度、表决 |
| 美国 | SEC EDGAR（sec.gov/edgar） | 10-K/10-Q/8-K、full-text search；供应链与风险披露的富矿 |
| 美国 | OFAC Sanctions List Service | SDN 名单，可下载结构化文件比对 |
| 美国 | USGS / EIA / BLS / BEA / Census | 地质、能源、劳工、经济 |
| 欧盟 | EUR-Lex（eur-lex.europa.eu） | 条例、指令、官方公报；制裁条例原文 |
| 英国 | legislation.gov.uk | 成文法与修订沿革 |
| 中国 | 中国政府网、外交部、商务部、海关总署、国家统计局 | 政策原文、贸易与统计数据 |
| 日本 | e-Gov、EDINET、统计局 | 法规、披露、统计 |
| 印度 | PIB、MCA21、RBI | 政策发布、公司登记、央行 |

### 1.3 企业与市场一手披露

| 源 | 覆盖 |
|---|---|
| SEC EDGAR | 美国上市与外国私人发行人（20-F） |
| 港交所披露易（hkexnews.hk） | 港股，含大量中国内地企业 |
| 巨潮资讯（cninfo.com.cn）/ 上交所 / 深交所 | A 股公告原文 |
| EDINET（日本）/ DART（韩国） | 日韩披露 |
| 公司 IR 页面与电话会记录 | 管理层原话，常领先于媒体解读 |
| 招股书与债券募集说明书 | 行业结构、客户集中度、产能数据的最高密度来源 |

### 1.4 地理空间与物理层

| 源 | 内容 | 备注 |
|---|---|---|
| Copernicus Browser / Sentinel Hub | Sentinel-1/2 光学与雷达影像 | 免费；云量影响光学，雷达可穿云 |
| NASA FIRMS | 热异常/火点检测 | 可辅助识别爆炸、焚烧、工业活动异常 |
| Google Earth 历史影像 | 多年份对照 | 建厂、集结、阵地变化的直接证据 |
| ADS-B Exchange / FlightRadar24 | 航空器轨迹 | 军机常关闭应答机；军民用混飞需谨慎判读 |
| MarineTraffic / VesselFinder / Equasis | 船舶轨迹与船籍 | AIS 可被关闭或伪造，缺口本身即信号 |
| OpenStreetMap + Overpass API | 基础设施要素查询 | 用于地理定位比对 |

---

## 二、T1 优质二手（通讯社、专业媒体、智库、期刊）

### 2.1 通讯社（首发率最高，转载源头多半在此）

Reuters、AP、AFP、Bloomberg、UPI、dpa、EFE、ANSA、Kyodo、Yonhap、TASS、IRNA、Anadolu、PTI、新华社、中央社。

> **判重要点**：全球多数"多家外媒报道"实为同一家通讯社稿件的多平台分发。看首段措辞、引语与署名，即可判定是否同源。

### 2.2 专业与行业媒体

- 财经：FT、WSJ、Nikkei、The Economist、Bloomberg Businessweek、财新
- 国防安全：Jane's、Defense News、Breaking Defense、The War Zone、Naval News、Janes
- 能源：S&P Global Commodity Insights、Argus、Reuters Energy
- 科技与半导体：DigiTimes、SemiAnalysis、TechInsights、The Information
- 航运物流：Lloyd's List、Splash247、Alphaliner

### 2.3 智库（读其**方法与本文件**，不读其结论）

| 区域/议题 | 机构 | 已知偏向 |
|---|---|---|
| 美国综合 | CSIS、Brookings、CFR、RAND、Atlantic Council | 主流建制视角；对美政策假设偏乐观 |
| 美国防务 | CSBA、ISW、CNAS | 威胁评估倾向放大；ISW 的战场图更新快但为单方信源整合 |
| 欧洲 | Chatham House、IISS、Bruegel、ECFR | 欧洲中心；ECFR 的民意调查数据有独立价值 |
| 对华研究 | MERICS、PIIE、CSIS China Power | 议题设置受资助方影响，注意其"问题化"框架 |
| 中国 | CICIR、社科院、清华 CISS、复旦相关中心 | 官方口径的学术表达，适合作"中方立场"的一手材料 |
| 俄罗斯 | Riddle、Re:Russia、Carnegie Politika | 多为流亡/独立学者，对俄内部信息依赖二手 |
| 中东 | MEI、Washington Institute、Al-Monitor | 阿语与希伯来语一手材料仍须自行补采 |
| 南亚 | ORF、Carnegie India、Himal Southasian | 印巴互指时须双向采集 |

### 2.4 冲突与事件数据库

| 源 | 内容 | 局限 |
|---|---|---|
| ACLED | 政治暴力与抗议事件，含地理坐标 | 需注册 API；非洲亚洲覆盖优于部分地区；事件编码有主观性 |
| UCDP | 组织化暴力冲突数据，学术标准 | 年度滞后，不适合快评 |
| GDELT | 全球新闻事件与情绪编码，多语种 | **仅反映报道强度**，非事态强度；机器编码误判率高；只作线索层 |
| SIPRI | 军费、军贸 | 年度，滞后但口径严谨 |
| Oryx | 装备损失的视觉确认统计 | 只计有影像证据者，系统性低估 |
| Liveuamap | 战况可视化聚合 | 聚合层，须回溯原始帖 |

### 2.5 网络与信息环境

| 源 | 内容 |
|---|---|
| NetBlocks、IODA、Cloudflare Radar | 断网、限流、流量异常的客观测量 |
| EUvsDisinfo、NewsGuard | 信息操弄案例库（有明确立场，作线索而非判决） |
| Bellingcat、DFRLab | 开源调查方法论与案例，**学方法重于引结论** |
| 事实核查：AFP Fact Check、Reuters Fact Check、Full Fact、PolitiFact、Snopes、中国互联网联合辟谣平台 | 已核结论可作次级印证 |

### 2.6 学术与专利

Google Scholar、Semantic Scholar API、arXiv、SSRN、CNKI、JSTOR、WIPO Patentscope、Google Patents。

> 专利与论文是**技术能力评估**最被低估的来源：谁在申请什么、引用谁、发明人来自哪个机构，比新闻稿可靠得多。

---

## 三、T2 三手源（仅用于发现线索与感知情绪）

- 社交平台：X（高级检索可用 `since:` `until:` `min_faves:` `filter:images`）、Telegram 频道、Reddit、Bluesky、Mastodon、YouTube、TikTok、微博、抖音、小红书、知乎、B站
- 聚合与热榜：Google News、各平台热榜、Yandex、Bing News
- 趋势：Google Trends、百度指数
- 百科与档案：Wikipedia（看编辑历史与引用源，不看正文）、Wayback Machine（CDX API 可列全量快照）
- 基础设施：whois、DNS 历史、证书透明日志（crt.sh）、Shodan/Censys（需注册）

> **CrowdTangle 已于 2024 年停用**，Meta 侧替代为 Content Library（面向研究者，需申请）。使用前确认当前可用性。
> 社媒的**结构性偏差**：可见度 ≠ 支持度，活跃度 ≠ 规模，删帖率高的平台其留存内容本身即被筛选过。

---

## 四、语种关键词策略

用英文搜非英语世界，等于只读到该国对外宣传的那一层。地区议题至少补一组当地语种检索：

| 区域 | 必补语种 | 关键词构造提示 |
|---|---|---|
| 俄语区 | 俄语 | 官方措辞与民间措辞差异极大，两套都搜 |
| 中东 | 阿拉伯语、波斯语、希伯来语、土耳其语 | 同一事件四方表述几乎不重叠 |
| 拉美 | 西班牙语、葡萄牙语 | 注意国别用词差异 |
| 东南亚 | 印尼语、越南语、泰语、他加禄语 | 本地媒体对华报道与英文版常不同调 |
| 南亚 | 印地语、乌尔都语、孟加拉语 | 印巴议题须双向采 |
| 东北亚 | 日语、韩语 | 韩日媒体互译偏差明显，读原文 |
| 欧洲 | 德语、法语、意大利语、波兰语 | 欧盟议题的成员国立场须读本国语报道 |

**检索式模板**：
- 官方原文：`site:<gov 域名> <主题词> filetype:pdf`
- 时间限定：`<主题词> after:2026-10-01 before:2026-11-10`
- 排除噪音：`<主题词> -site:pinterest.* -site:facebook.com`
- 找删除内容：Wayback `web.archive.org/web/2026*/<原始URL>`

---

## 五、用户自定义信源白名单机制（外部 `whitelist.json`）

> **性质**：仓库默认**不内置任何个人或自媒体白名单账号**，防止作者主观偏好污染通用基线。用户可将经长期实战检验的专业垂直账号（属 T2 社媒/专栏源经用户主权决策升格）写入仓库外的 `whitelist.json`（模板见 `config/whitelist.example.json`）。
>
> **配置查找顺序**：
> 1. 环境变量 `OSINT_WHITELIST_FILE` 显式路径
> 2. 当前工作区 `.osint/whitelist.json`
> 3. 用户目录 `~/.config/osint-desk/whitelist.json`（Windows：`%USERPROFILE%\.osint-desk\whitelist.json`）

**升格后的四条刚性纪律（任何白名单条目均不豁免）**：
1. **领域限定与跨界自动降级**：白名单中的 `A` / `B` 级可靠性仅在其 `allowed_domains`（指定专业领域）内生效；**跨出指定领域的发言自动降级**为普通 T2 源标准（`C` 或 `D`），严禁跨领域沿用高评级。
2. **独立性图谱绝不豁免**：若多个白名单账号互相引用、翻译同一外媒报道或转发同一原始消息，在 `ledger.py` 引用有向图中仍归并计为 **`1` 个独立源**。
3. **显式标识区分原生 T0**：引用白名单升格为 `A` 级的内容时，必须在报告来源栏显式注明`（用户白名单指定源）`，与司法文书、政府公报、卫星物理遥感等原生 T0 一手证据严格区分。
4. **单源禁令依然有效**：即便某白名单账号在特定垂直领域被指定为 `A` 级，单一来源仍不得评为 `x1`（最高 `A2`），亦不得单独支撑关键判断，涉及伤亡、装备、产能、财务等硬数字仍须与 T0/T1 源交叉对勘。

---

## 六、采集面自检（阶段 1 收尾时逐项打勾）

- [ ] 每条 PIR 至少 1 个 T0 源
- [ ] 每条 PIR 至少 2 个**独立** T1 源
- [ ] 覆盖事件当地主要语种
- [ ] 冲突议题的各方口吻来源均已采集
- [ ] 有至少一个"对方视角"的来源（而非仅盟友视角）
- [ ] 已检查是否存在付费墙导致的信息缺口，并标注
- [ ] 已记录每个源的"已知偏向"，供阶段 3 折扣
