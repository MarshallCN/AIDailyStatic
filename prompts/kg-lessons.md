# KG 抽取近期经验

这个文件是知识图谱抽取的「近期经验层」，会被自动注入 `kg-extract.md` 的「近期新增经验与规范名对照」小节。

分层规则：

- **长期规则**写在 `kg-extract.md` 正文（「长期规则」小节），永久有效。反复出现、已经稳定的教训归并到那里。
- **本文件只放最近三周的新教训**：`kg-lessons-update` 每天把审稿代理提炼的 lessons 追加进来，超过 21 天或超过 15 条的旧条目自动移进 `kg-lessons-archive.md`（归档文件不注入 prompt，供日后归并参考）。
- 每条经验写成可执行的指令，格式 `- [YYYY-MM-DD] 指令。`。能机械判定的规则应该写进 `scripts/kg_audit.py` 的 `rules` 检查，而不是只留在这里。
- 「实体规范名对照」由 `kg-lessons-update` 按近 30 天高频实体自动扩充（只增不删，每次最多 8 行，只收译名类别名），也可以手工维护。

## 通用经验

- [2026-12-10] evidence 必须引用完整成句的原文片段，禁止半句截断（如括号未闭合、断言中途断开）；截断引用无法验证且常丢失关键限定，抽取时补全整句或换用完整引文。
- [2026-12-10] 同一份报告/研究在多篇文章出现时，必须在每篇文章里抽同一个规范的 paper 实体并带统一别名（如"VLSI 2026 报告/大会综述"、"OpenAI 能耗报告"），即使某篇只是引用它；只在一篇抽实体会让引用链在图上断裂。
- [2026-12-10] 实体类型按本体含义分配：数据中心、园区等设施类主体标 facility，不要因"与科技相关"就归入 hardware；同一事件内的数值（估值、金额）必须自洽，发现原文数字冲突时以标题/摘要/多数一致值为准统一。
- [2026-12-11] 关系类型必须能被证据动词直接支持：只有原文明确写出投资、收购、隶属、开发时才使用 invests_in、acquires、subsidiary_of、developed_by；仅有共同提及、提供意见、提供算力或建议性描述时，不得升格为上述关系或 partners_with。
- [2026-12-11] 同一名称在不同公司出现时（如 Anthropic 与 OpenAI 各有一个 Model 7），实体名必须加公司前缀并各自建节点，不得共用裸名，也不得把两者的 aliases 合并。
- [2026-12-11] 并列发布多份文件或多项成果时（如一次发布三份草案、一篇论文中的协议与实验），每份单独建事件；原文只给出建议或设计方向的，不得写成已实现的构建或运行关系。
- [2026-12-12] 计划、预告、即将上线或未来日期的合作、供货、接入、弃用，只能写成带「计划」状态的关系或 metrics，不得用 integrates、supplies、deprecates 等表示当前已成立的关系。
- [2026-12-12] 关系的 evidence 必须直接包含支撑该关系的原文句子；不得用行业常识补全公司归属（如 Chrome developed_by Google），找不到原文支撑就不建边。
- [2026-12-12] 多基准的 outperforms 关系必须限定到原文给出的具体基准，关系或 event 中要写明基准名，不得表示全面领先。
- [2026-12-13] 政策、法案与监管调查类新闻中，尚未生效或仅为「拟议」「倾向于」「若落地」的措施，summary 与 why_it_matters 必须保留条件语气，不得写成已施加或已生效。
- [2026-12-13] 厂商自报的内部基准或自测结果写入 relation 或 metric 时，名称必须带「内部基准」「厂商自测」等限定，不得写成客观的胜负关系。
- [2026-12-13] 离职或前任人员与原机构的关系必须用过去式或 former 标注（如 former_employee_of），不得用现在时 affiliated_with。
- [2026-12-14] 原文写明取消、暂停、拟议或传闻中的投资、收购、合作时，不得生成 invests_in、acquires、partners_with 等已发生关系边，删除该边，只在事件 summary 中用「取消」「拟」等词描述。
- [2026-12-14] 同一实体在 entities 与各事件 participants 中的 type 必须完全一致；发现不一致时统一为本体中最贴切的类型后再输出。
- [2026-12-14] 原文只出现「一家未具名的公司」等占位描述时不建实体节点，也不用占位名连边，只在事件 summary 中描述交易或事件。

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
