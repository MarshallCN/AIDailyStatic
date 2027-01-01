# KG 抽取近期经验

这个文件是知识图谱抽取的「近期经验层」，会被自动注入 `kg-extract.md` 的「近期新增经验与规范名对照」小节。

分层规则：

- **长期规则**写在 `kg-extract.md` 正文（「长期规则」小节），永久有效。反复出现、已经稳定的教训归并到那里。
- **本文件只放最近三周的新教训**：`kg-lessons-update` 每天把审稿代理提炼的 lessons 追加进来，超过 21 天或超过 15 条的旧条目自动移进 `kg-lessons-archive.md`（归档文件不注入 prompt，供日后归并参考）。
- 每条经验写成可执行的指令，格式 `- [YYYY-MM-DD] 指令。`。能机械判定的规则应该写进 `scripts/kg_audit.py` 的 `rules` 检查，而不是只留在这里。
- 「实体规范名对照」由 `kg-lessons-update` 按近 30 天高频实体自动扩充（只增不删，每次最多 8 行，只收译名类别名），也可以手工维护。

## 通用经验

- [2026-12-28] 融资、担保、背书类新闻中，条件性或最高额的信用支持用 guarantees 或 credit_support，不用 funds 或 contributes_to；保留「条件性」「最高」等限定，weight 不高于 0.5。
- [2026-12-28] 事件 label 中的动作词（修订、上线、承接、宣布等）必须与 evidence 中原文的动词与时态一致；原文为「将」「会」「计划」时，label 不得去掉这些词，也不得加入原文没有的动作（如承接负债）。
- [2026-12-28] 事件中陈述原因或评价时，公司官方解释写作「某公司称」，媒体或作者分析写作「文章认为」「分析认为」，不得把推断写成既成原因。
- [2026-12-29] 模型或工具的权重发布/分发平台（Hugging Face、ModelScope、GitHub、npm）使用 published_on 或 hosted_on，不要用 runs_on；runs_on 只用于推理或运行环境。
- [2026-12-29] 论文提出的方法只建一个实体，用「论文 --introduces--> 方法」连接；不要同时建「论文」与「方法」两个实体再用 part_of 连接。
- [2026-12-29] 匿名知情人士或单一来源的交易、租约、合作类报道，事件 label 必须保留「据知情人士」等归属词，关系证据必须包含归属句。
- [2026-12-30] 关系类型必须对应原文明确表述的动作：资金投入用 invests_in 或 funds，算力/资源分配用 allocates_to，部署优化用 optimized_for，不要用 runs_on、funds 或 partners_with 去兜底。
- [2026-12-30] 厂商或个人自述的数字、官方宣称的成绩、计划中的合作，在事件 summary 与关系 evidence 中都必须保留归因词（如「据某某称」「计划」「未经独立核实」），并把 weight 降到 0.3 以下，不得写成无归因的既成事实边。
- [2026-12-30] 同领域并列、共同出现在同一趋势段落、或只是背景提及，不得建立 contributes_to、targets、partners_with 等实质关系边；只有原文明确写出主体与对象之间的作用关系时才建边。
- [2026-12-31] 新闻中的商业关系（融资、供应、合作）若原文以「据报道」「据知情人士」「未经核实」转述，关系边必须同样降级：加限定 type 或 weight 不超过 0.3，证据带上「据报道」；双方均未点名对方时不得建有向边。
- [2026-12-31] relation 与 event 的 evidence 必须是原文中可逐字检索到的句子，写入前先在原文中定位；不得用概括句或改写句充当证据，也不得用只支持主体、不支持断言的句子。
- [2026-12-31] 预测、计划、观点（如「预计」「拟」「被认为」「将」）不得建为已发生的关系边，只能写入 event label 或 metrics；厂商或当事人自称的对比与命名（如「自报」「马斯克称」）必须在 label 或 metric 中保留该限定。
- [2027-01-01] 报道援引、计划或传闻性质的投资、合作、供应关系不得写成既成事实：使用带计划语义的关系类型或降低 weight，并在 evidence 中保留「据报道 / 援引 / 拟」等限定词。
- [2027-01-01] 厂商自测的基准结果只记为该厂商的 benchmark 结果（evaluated_on 加 metric 标注「自测」），不要生成泛化的 outperforms 关系；独立评测与自测结论冲突时不得生成 outperforms。
- [2027-01-01] 同一厂商的不同版本或系列（如 Gemini 3.8 Flash 与 Gemini 3.6 Flash）是不同实体，不得因审计器的重复提示而合并，只合并同一模型的别名。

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
| Tencent | company | 腾讯、腾讯混元 |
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
