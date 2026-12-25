<a id="chinese"></a>

# 作为情报科学的范式之一：开源情报技术（OSINT）的原理与应用

**中文** ｜ [English](#english) ｜ [仓库结构 / Repository Structure](#repository-structure)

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

[中文](#chinese) ｜ **English** ｜ [仓库结构 / Repository Structure](#repository-structure)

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

---

<a id="repository-structure"></a>

## 仓库结构 / Repository Structure

```text
global-osint-desk/
├── SKILL.md                          # 技能主入口与六阶段作业纪律规范 / Skill entry & 6-stage doctrine
├── README.md                         # 中英双语方法论论文与仓库结构 / Bilingual methodology paper & structure
├── plugin.json                       # 通用插件清单 / Plugin manifest
├── assets/
│   └── logo.svg                      # 矢量图标 / Vector logo
├── config/
│   ├── config.env.example            # 外部环境变量配置模板 / External config template
│   └── whitelist.example.json        # 领域作用域信源白名单模板 / Domain-scoped whitelist template
├── references/                       # 方法论参考库 / Progressive methodology references
│   ├── osint-doctrine.md
│   ├── source-catalog.md
│   ├── verification-playbook.md
│   ├── tradecraft-and-ethics.md
│   ├── report-templates.md
│   └── delivery-adapters.md
├── scripts/                          # 100% Python 3 标准库工具链 / Pure Python 3 stdlib toolchain
│   ├── osint.py
│   ├── config_loader.py
│   ├── workspace.py
│   ├── fetch_source.py
│   ├── ledger.py
│   ├── ach_matrix.py
│   ├── lint_report.py
│   ├── gdelt_scan.py
│   ├── rss_scan.py
│   ├── build_briefing.py
│   ├── send_briefing.py
│   └── attach_payload.py
└── tests/                            # 单元测试套件 / Unit test suite
    ├── test_m1_iron_cage.py
    └── test_m2_pipeline.py
```
