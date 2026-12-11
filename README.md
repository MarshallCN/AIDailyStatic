# AI Daily（纯静态版）

一个简约的 AI 新闻网址示例：
- 无需后端
- HTML / CSS / JS 分离
- 新闻数据按天存放在 `news/*.md`
- 支持按分类筛选 + 滚动懒加载更早日期
- 首页点击标题进入站内详情页（`detail.html?id=YYYY-MM-DD-idx`）
- 可部署到 GitHub Pages

## 目录结构

```text
.
├── index.html / app.js            # 新闻首页
├── detail.html / detail.js        # 文章详情
├── wordcloud.html / wordcloud.js  # 词云
├── clues.html / clues.js          # 线索：技术主题时间树
├── insights.html / insights.js    # 洞察：知识簇地图 + 周报
├── styles.css
├── prompts/                       # 日报、KG 抽取/审稿、周报、知识簇、主题总结与月度评估模板
├── scripts/
│   ├── ai_daily.py                # CLI 入口
│   ├── static_pipeline.py         # 解析新闻、日 KG、记忆、经验库与规范名表
│   ├── clue_topics.py             # 线索主题匹配、主题树、月度自动加主题
│   ├── knowledge_map.py           # 知识单元聚类与知识簇地图
│   ├── weekly_insights.py         # 周报构建与校验
│   └── kg_audit.py                # KG 抽取确定性审计
├── clues/                         # 主题定义 topics.json + 生成的主题树（见 clues/README.md）
├── clue_llm/                      # LLM 主题趋势总结
├── kg/ kg_llm/                    # 日 KG 产物 / LLM 抽取
├── insights/ insight_llm/         # 知识簇地图与周报 / LLM 周报与簇命名
├── kimi/                          # papers.cool Kimi 论文 FAQ 缓存
├── memory/                        # 近期/长期记忆（recent.json 不提交）
├── vendor/                        # jQuery、d3、marked、wordcloud2
└── news/
    ├── manifest.js                # 新闻清单（列出每日 Markdown 文件）
    ├── 2026-03-14.md
    └── ...
```

## 固定标签定义

本项目采用固定标签体系，不再添加新标签。共有9个标签（包括2个固定导航标签）：

### 固定导航标签
- **每日**：按天组织的日报视图（默认首页视图）
- **全部**：以列表形式展示所有新闻

### 内容分类标签（3个或以上可选）
1. **应用/产业**：工业界、商业化应用、产品发布、商业动态等内容
2. **论文**：学术研究、论文发布、研究进展等内容
3. **基础设施**：基础设施、系统优化、工具链、平台建设等内容
4. **观察**：行业洞察、趋势分析、观察评论等内容
5. **安全**：安全相关、治理、合规、隐私保护等内容
6. **生态**：生态建设、平台功能、规范制定等内容
7. **开源**：开源项目、开源社区、开源工具等内容

### 新闻标签使用说明
- 标签 3-9（应用/产业、论文、基础设施、观察、安全、生态、开源）允许**多选**
- category 字段使用逗号分隔的格式表示多个标签，例如：`应用/产业,生态`
- 如果新闻涉及多个领域，应该列举所有相关标签，而不是只选主要标签
- 当用户点击某个标签时，会显示所有包含该标签的新闻，无论该新闻是否还有其他标签

## 新闻 Markdown 格式

每个日文件（如 `news/2026-03-14.md`）示例：

```md
day: 2026-03-14

## 新闻标题
- source: 来源
- date: 2026-03-14
- category: 论文,基础设施
- url: https://example.com/news
- summary: 一句话摘要（首页列表使用）
- detail: |
    第一段：背景

    第二段：核心更新

    第三段：影响与后续观察点
```

可在同一个文件中追加多个 `## 标题` 区块，每个区块对应一条新闻。

字段说明：
- `summary`：用于首页新闻列表，仅展示一句话摘要。
- `detail`：用于详情页正文，建议 2~4 段（可使用 YAML 多行文本 `|`）。
- `category`：支持多选，用逗号分隔，例如 `应用/产业,生态` 表示既是商业产品又涉及生态建设。
- `url` + `source`：用于详情页底部统一渲染“来源链接”。

## 清单文件（manifest）

`news/manifest.js` 由全局变量提供新闻文件列表：

```js
window.NEWS_MANIFEST = {
  version: '20260314',
  files: ['2026-03-14.md', '2026-03-13.md']
};
```

- 新增一天新闻时，追加对应 Markdown 文件名到 `files`。
- 建议同步更新 `version`，用于给 `app.js` 与新闻请求附加版本号，避免浏览器缓存旧内容。

## 可视化说明

项目包含三个分析视图，都是纯静态页面，数据由 `scripts/ai_daily.py` 预先构建：

- `wordcloud.html`：高频词云
- `clues.html`：**线索**——按技术主题组织的、带时间轴的树，看一个技术方向的纵向演进
- `insights.html`：**洞察**——近期知识的横向聚类（知识簇地图）+ 每周一的 LLM 周报

线索和洞察分工明确、互不重复：线索 = 技术主题的纵向时间演进；洞察 = 近期知识的横向聚类和周度判断。

### 高频词云是什么

高频词云会在当前筛选范围内，统计新闻标题、摘要和正文中反复出现的词，并按词频展示。

词云的处理方式大致如下：

- 先对 `title`、`summary`、`detail` 做文本规范化。
- 优先使用浏览器内置的 `Intl.Segmenter('zh-CN')` 做中文分词；如果浏览器不支持，就退化为按空白切分。
- 同时补抓英文/拉丁字母词串。
- 过滤停用词、分析噪声词、过短词、纯数字词；年份如 `2026` 可以保留。
- 统计每个词的总出现次数、涉及新闻数和日期分布。
- 页面上默认只展示达到最小词频阈值的前若干个词。

这意味着词云更接近“过滤后的高频词统计”，不是 TF-IDF、TextRank 或大模型语义抽取。

### 线索：技术主题时间树

- 主题定义在 `clues/topics.json`：每个主题有中英文关键词、歧义排除词和若干子方向分支。预置主题：KV cache 显存管理、模型权重切换、模型量化、投机解码、LLM 服务调度和路由。
- 每天重建时，脚本用关键词确定性地匹配全部历史新闻和论文（论文额外匹配 Kimi FAQ 里的问题与方法），把命中的条目按日期挂到对应分支上，产物是 `clues/<topic>.json` 和 `clues/manifest.js`。新内容每天自动挂树，不调用 LLM。
- 页面：主题根 → 分支 → 按日期排列的新闻（圆点）和论文（方块），横向时间轴可缩放拖动；点节点看摘要并跳到站内详情页。下方按分支列出全部条目。
- 每个主题有一段由 LLM 写的技术线索/趋势总结（`clue_llm/<topic>.json`），每周一只刷新有新内容的主题；构建时校验证据 ID 必须是这棵树上真实存在的条目。
- 匹配不到 4 条的主题显示「内容积累中」，不生成总结、不硬凑。
- 如何新增主题、关键词语法见 [`clues/README.md`](clues/README.md)。

#### Hermes 每月自动加主题

Hermes 可以根据近期新闻自己添加技术主题，**每个自然月最多 1 个**，当月没有显著方向就不加：

- 周一的周报任务检查本月是否评估过，没评估过才评估一次（每月最多触发一次）。
- 候选来自近 90 天 LLM 抽取里高频、且大多不在现有主题里的实体；Hermes 从中提炼技术方向（例如从大量 Cerebras 新闻提炼出「晶圆级芯片」），写出关键词和分支。
- 只能通过 `clue-topic-add --added-by hermes` 添加：代码按提案关键词在近 90 天实际匹配，要求 ≥8 条、≥4 个自然周、论文 ≥2 篇或来源 ≥5 个、近 30 天 ≥3 条、与现有主题重合 ≤50%、命中比例 ≤15%；同月第二个 Hermes 主题会被拒绝（构建时也会剔除）。
- 主题里记录 `added_by`、`added_at`、`reason`（引用具体文章）和门槛统计；每次评估都写入 `clues/auto-topic-log.jsonl`。

### 洞察：知识簇地图 + 周报

- **知识单元**：有 LLM 抽取的文章，每个事件（发布、研究结论、基准结果、政策动作……）是一个单元；没有抽取的文章退化为「标题 + 摘要」；论文额外带上 Kimi FAQ 的问题与方法。
- **聚类**：相似度 = 文本 TF-IDF 余弦 + IDF 加权的共同参与实体（不是实体共现图），用平均连接层次聚类得到最多 10 个、每个至少 3 篇文章的知识簇。簇之间按「具体的」共同实体和跨簇显式关系连边（OpenAI、Google 这类到处出现的主体不算）。
- **下钻**：每个簇有一张只含 LLM 抽取出的显式关系的小图（带中文边标签，最多 22 个实体），没有文章/来源/分类这类枢纽节点。
- **节奏**：地图每周锚定在周报日期（窗口 14 天），周一由 LLM 为每个簇命名、写综合结论和「接下来看」（`insight_llm/clusters/<date>.json`）；之后每天新增的知识单元按相似度挂到最接近的簇上，挂不上的列为「待归类」，下周重新聚类。没有 LLM 命名时暂用簇内代表事件做名字并明确标注。
- **周报**：每周一 LLM 写的 `insight_llm/<date>.json`（overview + themes），构建时补全证据文章、丢弃不存在的 ID，并与同周知识簇按共同证据关联。非周一不再生成任何确定性「洞察」。

### 全屏浏览

词云、线索时间树和知识簇地图都提供右上角的全屏切换按钮；退出全屏可再次点击按钮或使用 `Esc`。

## 本地打开说明

不要直接双击 `index.html` 以 `file://` 方式打开。

当前首页和详情页都会通过 Ajax / `fetch()` 读取 `news/*.md`，浏览器通常会拦截 `file://` 下的这类请求，因此需要用一个本地 HTTP 服务启动项目。

推荐使用 Python：

```powershell
cd D:\Onebox\AI-Daily-Static
python3 -m http.server 8080
```

然后在浏览器打开：

```text
http://localhost:8080
```

说明：
- 首页依赖的 jQuery 已改为本地文件 `vendor/jquery-3.7.1.min.js`，离线也能加载脚本。
- 但新闻内容仍然需要通过本地 HTTP 服务读取，所以启动方式仍然不是双击 HTML。

## 新闻来源网站

### 官方一手来源（优先）

#### 大模型公司官方
- **OpenAI** - https://openai.com/news
- **Anthropic** - https://www.anthropic.com/news
- **Google DeepMind** - https://deepmind.google/
- **Meta AI** - https://ai.meta.com/
- **xAI** - https://x.ai/
- **Mistral AI** - https://mistral.ai/

#### 基础设施 & 平台官方
- **NVIDIA** - https://blogs.nvidia.com/
- **Microsoft Azure** - https://azure.microsoft.com/en-us/blog/
- **Hugging Face** - https://huggingface.co/blog
- **Stability AI** - https://stability.ai/news
- **TensorFlow** - https://blog.tensorflow.org/
- **PyTorch** - https://pytorch.org/blog/

### 学术论文 & 研究
- **arXiv AI/ML** - https://arxiv.org/list/cs.AI
- **Papers with Code** - https://paperswithcode.com/
- **ACL Anthology** - https://aclanthology.org/
- **Nature AI** - https://www.nature.com/

### 高质量科技媒体（二手来源）
- **VentureBeat** - https://venturebeat.com/
- **The Information** - https://theinformation.com/
- **MIT Technology Review** - https://www.technologyreview.com/
- **TechCrunch** - https://techcrunch.com/
- **Reuters Technology** - https://www.reuters.com/technology/

## 自动化脚本

项目新增了一个 Python CLI：`scripts/ai_daily.py`，把 Prompt 里重复执行的几步收敛成了命令行工具。

### 1. 抓取当天候选新闻

```powershell
python scripts/ai_daily.py collect --date 2026-03-17
```

默认会抓取：
- TechCrunch 当天 AI 相关文章
- NVIDIA Blog 当天官方文章
- arXiv `cs.AI / cs.CL / cs.LG` 当天新列表中的高相关论文

也可以输出 JSON，方便后续二次处理：

```powershell
python scripts/ai_daily.py collect --date 2026-03-17 --format json
```

### 2. 生成精简 Prompt

```powershell
python scripts/ai_daily.py prompt --date 2026-03-17 > prompt.txt
```

默认使用 `compact` 模式，只输出必要规则和当天候选素材，比直接复制整份 `prompts/PROMPT.md` 更省 token。

如果你仍想保留原 Prompt 全文，也可以：

```powershell
python scripts/ai_daily.py prompt --date 2026-03-17 --style full > prompt.txt
```

### 3. 校验 AI 生成结果

```powershell
python scripts/ai_daily.py validate --input draft.md
```

它会检查：
- `day` / `date` 是否一致
- 是否有 7 到 20 条新闻
- 是否覆盖 `应用/产业`、`论文`、`基础设施`
- 是否至少有 1 条 `观察`
- `category` 是否只使用固定标签
- `summary` / `detail` / 观察类参考来源是否符合约束

### 4. 发布日报并更新 manifest

如果 AI 已经生成好 Markdown：

```powershell
python scripts/ai_daily.py publish --date 2026-03-17 --input draft.md
```

脚本会自动：
- 保存为 `news/2026-03-17.md`
- 更新 `news/manifest.js`
- 同步设置 `version: '20260317'`

### 建议工作流

```powershell
python scripts/ai_daily.py collect --date 2026-03-17 > candidates.md
python scripts/ai_daily.py prompt --date 2026-03-17 > prompt.txt
# 将 prompt.txt 发给具备联网能力的 AI，拿回 draft.md
python scripts/ai_daily.py validate --date 2026-03-17 --input draft.md
python scripts/ai_daily.py publish --date 2026-03-17 --input draft.md
```

## 静态产物与定时流程

整个站点仍然可以直接部署到 GitHub Pages；所有页面数据都是预先构建的静态文件。

| 路径 | 内容 | 更新 |
| --- | --- | --- |
| `kg/YYYY-MM-DD.json` | 当天文章 + 规则/LLM 合并后的结构化信号（实体、事件、显式关系、metrics） | 每天（内容不变的历史文件不会重写） |
| `kg_llm/YYYY-MM-DD.json` | Hermes 抽取代理的 LLM 抽取，覆盖规则抽取 | 每天 |
| `clues/` | 技术主题定义、主题树、manifest、自动加主题记录 | 每天挂树；主题定义按需 |
| `clue_llm/<topic>.json` | 主题的一段话趋势总结 | 每周一（有新内容才刷新） |
| `insights/knowledge-map.json` | 知识簇地图（含簇内关系图、簇间连边、之后挂上的新知识） | 每天 |
| `insights/weekly/YYYY-MM-DD.json` | 周报（由 `insight_llm/` 构建） | 每周一 |
| `insight_llm/YYYY-MM-DD.json`、`insight_llm/clusters/YYYY-MM-DD.json` | LLM 周报、知识簇命名与结论 | 每周一 |
| `memory/archive.json` | 早于 30 天的周级压缩记忆 | 每天 |
| `memory/recent.json` | 近 30 天详细记忆（gitignore，永不提交） | 每天 |

每天 23:00（Europe/London）`aidaily-run-today.sh`：发布代理写新闻 → `aidaily-kg-loop.sh`（抽取代理 ↔ 确定性审计 ↔ 审稿代理，最多 2 轮，审稿无 high 级问题且审计及格即通过）→ `repair-static` 确定性重建 → 脚本提交。

每周一 07:00 `aidaily-run-weekly-insights.sh`：确定性重建 → Hermes 写周报 → Hermes 为知识簇命名 → 月度自动加主题评估（每月最多一次）→ Hermes 刷新有新内容的主题总结 → 再次重建 → 提交。每一步写完都有对应的 `*-validate` 命令校验，失败会把报错交回 Hermes 重试一次。

### 知识图谱抽取闭环

- `prompts/kg-extract.md`：抽取模板，正文里的「长期规则」由历次审稿教训归并而来，永久有效。
- `prompts/kg-lessons.md`：近期经验层，只保留最近 21 天、最多 15 条新教训，旧条目自动移进 `prompts/kg-lessons-archive.md`；「实体规范名对照」由 `kg-lessons-update` 按近 30 天高频实体自动扩充。
- `scripts/kg_audit.py`：确定性审计（及格线 85）。除结构指标外，`rules` 分项机械检查关系方向、invests_in 对象、参与者是否在实体表、关系词表、规范名、证据截断等，违例扣分但不硬阻断。
- 审稿代理默认用 `anthropic/claude-haiku-5.5`（与抽取用的 DeepSeek 不同家族），可用 `KG_REVIEW_MODEL` 覆盖。

### 常用命令

```bash
python3 scripts/ai_daily.py repair-static            # 重建全部静态产物（日 KG、线索树、知识簇、周报、记忆）
python3 scripts/ai_daily.py clue-validate            # 校验主题配置（含 Hermes 每月最多 1 个）
python3 scripts/ai_daily.py clue-build               # 只重建线索主题树
python3 scripts/ai_daily.py clue-summary-plan        # 哪些主题需要刷新总结
python3 scripts/ai_daily.py clue-summary-prompt --topic kv-cache
python3 scripts/ai_daily.py clue-topic-candidates --date 2026-12-14
python3 scripts/ai_daily.py clue-topic-add --proposal proposal.json --added-by user
python3 scripts/ai_daily.py insight-prompt --date 2026-12-13 --window-days 7
python3 scripts/ai_daily.py cluster-prompt --date 2026-12-13
python3 scripts/ai_daily.py kg-audit --date 2026-12-13
python3 scripts/ai_daily.py kg-review-gate --review kg_llm/reviews/2026-12-13-r1.json
```

`publish` 写入新闻后也会自动执行同样的确定性重建（默认读取 `kg_llm/` 与 `insight_llm/`）。
