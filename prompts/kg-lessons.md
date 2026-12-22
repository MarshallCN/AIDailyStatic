# KG 抽取近期经验

这个文件是知识图谱抽取的「近期经验层」，会被自动注入 `kg-extract.md` 的「近期新增经验与规范名对照」小节。

分层规则：

- **长期规则**写在 `kg-extract.md` 正文（「长期规则」小节），永久有效。反复出现、已经稳定的教训归并到那里。
- **本文件只放最近三周的新教训**：`kg-lessons-update` 每天把审稿代理提炼的 lessons 追加进来，超过 21 天或超过 15 条的旧条目自动移进 `kg-lessons-archive.md`（归档文件不注入 prompt，供日后归并参考）。
- 每条经验写成可执行的指令，格式 `- [YYYY-MM-DD] 指令。`。能机械判定的规则应该写进 `scripts/kg_audit.py` 的 `rules` 检查，而不是只留在这里。
- 「实体规范名对照」由 `kg-lessons-update` 按近 30 天高频实体自动扩充（只增不删，每次最多 8 行，只收译名类别名），也可以手工维护。

## 通用经验

- [2026-12-17] 厂商自测或单一来源的比较结果，关系类型不得直接用 outperforms；需用 compared_with 并在 evidence 中保留「厂商自测」或「某盲测」等口径，且降低 weight。
- [2026-12-18] 同一段落或并列列表中出现的多个主体，只因共现不得建立 compared_with、competes_with 或 affiliated_with 边；只有原文明确写出比较、竞争或隶属关系时才建边。
- [2026-12-18] 原文注明为独立评测机构的结果（如 Vals AI）只能挂到该机构名下；同文中报告方自测或未注明来源的基准必须单列 event 并标注口径，不得并入独立评测事件。
- [2026-12-18] 原文带有「据称」「拟」「招聘要求」「谈判中」等限定的硬件运行、部署目标或供货关系，relation 的 type 与 label 必须保留该限定，不得写成既成事实。
- [2026-12-19] 凡原文以目标、预期、宣称或据报道形式出现的数字与事实，抽取时必须标注为 target 或 claim，不得写成已测得的 metric 或既成事实。
- [2026-12-19] 关系必须由证据句直接陈述；母子公司、开发商、创始人等常识性隶属关系，若原文未直接写明，不得据此建边，或只给低 weight 并注明为背景知识。
- [2026-12-19] 同一产品的不同版本（如 1.0 与 1.5、GPT-Live-1 与 GPT-Live-1.2）各自独立成实体并用 extends 或 built_on 连接；不得把通用单字（如 Muse、Claude）作为别名。
- [2026-12-20] 事件 participants 只列原文该事件的直接主体；仅在背景句或同段落中出现的公司与人物不得作为 participants，也不得赋予 competitor 或 partner 角色，除非原文明确写出竞争或合作。
- [2026-12-20] 厂商自报或未经独立验证的基准结果，evaluated_on 与 compared_with 边的 evidence 必须保留「自报」或「未经独立验证」口径，并覆盖原文列出的全部模型与基准，不得只连其中一个。
- [2026-12-21] 计划、拟议、传闻或匿名消息来源（如“据报”“拟”“考虑”“若落实”）的关系不得写成确定的关系边；要么不建边，要么只放在事件 label 中并保留限定语。
- [2026-12-21] 关系方向按“获得方作 source”核对：获得或使用类关系用 uses（如 Program --uses--> Model），不得用 supplies 把获得方写成提供方；写完后把每条关系念成一句话检查是否成立。
- [2026-12-21] 同名但版本号不同的模型（如 GPT-6 Astra 与 GPT-6.2 Astra）是不同实体，不得因名称相近合并；kg-audit 报出的疑似重复须先对照原文确认。
- [2026-12-22] 原文用“洽谈、拟、计划、已承诺未转订单”等条件性措辞时，event 的 label、summary 与 why_it_matters 必须保留该条件语，不得写成既成事实。
- [2026-12-22] 云端执行、终端仅作控制入口的产品，不要用 runs_on 连接到终端设备；只有软件/模型确实在该硬件上运行时才用 runs_on。
- [2026-12-22] 政府或企业向供应商采购、签订合同的关系使用采购/合同类关系（买方指向卖方），不要用 partners_with 兜底。

## 实体规范名对照

跨文章连通依赖拼写完全一致。遇到下列主体一律使用左侧规范名，变体写进 aliases。
本表由 `kg-lessons-update` 根据近 30 天高频实体自动扩充，也可以手工增删。

| 规范名 | type | 常见变体（写进 aliases） |
| --- | --- | --- |
| Google | company | 谷歌、Google Inc. |
| Google DeepMind | company | DeepMind、谷歌 DeepMind |
| OpenAI | company | Open AI |
| Anthropic | company | — |
| Meta | company | Facebook、Meta AI |
| Microsoft | company | 微软、MSFT |
| NVIDIA | company | 英伟达、Nvidia |
| Alibaba | company | 阿里巴巴、阿里 |
| DeepSeek | company | 深度求索 |
| Moonshot AI | company | 月之暗面、Kimi 团队 |
| Hugging Face | company | HuggingFace、HF |
| arXiv | organization | Arxiv |
| Qwen | model | 通义千问、千问、Qwen 团队 |
| xAI | company | X.AI |
| AWS | company | Amazon Web Services、亚马逊云科技、亚马逊云 |
| Amazon | company | 亚马逊 |
| TSMC | company | 台积电、Taiwan Semiconductor、台湾积体电路 |
| Samsung | company | 三星、Samsung Electronics、三星电子 |
| Huawei | company | 华为 |
| Tencent | company | 腾讯 |
| ByteDance | company | 字节跳动、字节 |
| Zhipu AI | company | 智谱、Z.ai、智谱 AI |
| Baidu | company | 百度 |
| AMD | company | 超威半导体、Advanced Micro Devices |
| Apple | company | 苹果 |
| Cerebras | company | Cerebras Systems |
| Claude | model | — |
| ChatGPT | product | — |
| SpaceX | company | — |
| Gemini | product | Gemini 应用 |
| GPT-6.2 Astra | model | — |
| Claude Code | tool | — |
| GPT-6 Astra | model | — |
| NSA | organization | 美国国家安全局、美国国安局 |
| Gemini 4 Neon | model | — |
| Megaspeed | company | — |
| Claude Opus 5.5 | model | Opus 5.5 |
| Gemini 4 Carbon | model | — |
| Kimi K3.1 Pro | model | — |
| Antigravity | product | — |
| GLM-5.4 | model | — |
| METR | organization | — |
| vLLM | tool | — |
| Claude Fable 5.2 | model | — |
| Cognition | company | — |
| Gemini 4 Hydrogen | model | — |
| Blackwell | hardware | — |
| Cloudflare | company | — |
| GPT-5.6 Sol | model | — |
| Lean | tool | Lean 证明助手 |
| Muse | product | — |
| SemiAnalysis | organization | — |
| MIT | organization | 麻省理工、麻省理工学院 |
| SGLang | tool | — |
| Trainium3 | hardware | — |
| Alphabet | company | 谷歌母公司 |
| Dots | product | 主动式个人智能体 Dots、自主式个人智能体 Dots、OpenAI 的主动式智能体 |
| Salesforce | company | — |
| Terminal-Bench 4.1 | benchmark | — |
| 美国国会 | organization | US Congress |
| Copilot | product | — |
| GB300 | hardware | — |
| Gemini API | product | — |
| GPT-6.2 Sol | model | — |
| Hy4 | model | 混元 Hy4 |
| Nasdaq | organization | 纳斯达克 |
| 美国商务部 | organization | — |
| Vera Rubin | hardware | — |
| 美国司法部 | organization | DOJ |
| Mistral | company | — |
| Mistral Large 4 | model | — |
| Gemini Agent | product | — |
| Gemini 4 Live | model | — |
| Perplexity | company | — |
| WhatsApp | product | — |
| GPT-6.3 Astra | model | — |
| Nebius | company | — |
| Qwen3.8-27B | model | — |
| DeepSeek V4.1-Flash-1214 | model | — |
| Intel | company | 英特尔 |
