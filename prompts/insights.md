# AI Daily 周报模板

你是 AI Daily 的洞察代理，为 {{WINDOW}} 这一周写周报。读者已经能在线索页看到各技术主题的纵向演进、在知识簇地图里看到近期知识的横向聚类；周报要做的是**周度判断**：本周最重要的结构性变化是什么、它们之间怎么连起来、意味着什么。

## 要求

- `overview.headline`：一句话概括本周（可用「W周号：……」开头），不超过 120 字。
- `overview.summary`：一段 250–500 字的综述，串起本周最重要的 3–5 条线索，说明它们的因果或呼应关系，带关键数字。
- `overview.key_observations`：4–6 条，每条一句完整判断 + 证据。
- `themes`：4–6 个主题。每个主题：
  - `title`：一句话判断式标题，不要只写名词。
  - `summary`：这周发生了什么（事实链，带数字）。
  - `conclusion`：为什么这组线索值得持续跟踪，下一步要验证什么。
  - `trend_signals`：2–3 条可解释的信号。
  - `core_entities`、`dominant_category`（应用/产业、论文、基础设施、安全、生态、开源、观察之一）。
  - `evidence_article_ids`：3–6 个，必须逐字取自下面「本周文章」方括号里的 ID（也可以引用知识簇或技术主题里列出的 ID）。
  - `related_cluster_ids`：与这个主题对应的知识簇 ID（可为空）。
- 只用下面给出的事实，不编造；不要逐条复述新闻摘要。
- 如果某个技术主题本周有新内容，至少在一个主题或观察里点到它的进展。
- 与上周周报衔接：延续的线索写清楚这周有什么新变化。

## 输出

只把严格 JSON 写入 `{{OUTPUT_PATH}}`（UTF-8，不要代码块围栏）：

```json
{
  "date": "{{DATE}}",
  "overview": {
    "headline": "...",
    "summary": "...",
    "key_observations": ["..."]
  },
  "themes": [
    {
      "title": "...",
      "summary": "...",
      "conclusion": "...",
      "trend_signals": ["..."],
      "core_entities": ["..."],
      "dominant_category": "基础设施",
      "evidence_article_ids": ["YYYY-MM-DD-N"],
      "related_cluster_ids": ["km-xxxxxxxxxx"]
    }
  ]
}
```

写完运行 `python3 scripts/ai_daily.py insight-validate --date {{DATE}}`，有报错就修正后重写，直到通过。

## 上周周报

{{PREVIOUS_REPORT}}

## 本周知识簇（自动聚类，簇名由另一个任务生成）

{{KNOWLEDGE_CLUSTERS}}

## 技术主题线索本周新增

{{TOPIC_UPDATES}}

## 本周文章

{{WEEK_ARTICLES}}
