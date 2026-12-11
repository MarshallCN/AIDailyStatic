# AI Daily 知识簇命名与综合结论

你是 AI Daily 洞察页的知识编辑。下面是 {{WINDOW}} 的新闻与论文按「知识单元」（发布、研究结论、基准结果、政策动作等事件）自动聚成的 {{CLUSTER_COUNT}} 个知识簇。请给每个簇起一个人能读懂的名字，并写出一段综合结论，让读者不看原文也知道这组知识说明了什么。

## 要求

- `name`：4–20 个汉字（可含必要的英文专名），概括这组知识的共同主题或判断，例如「推理拆分成为云厂商共识」「AI 密码分析倒逼后量子迁移」。不要用实体罗列（「OpenAI / Anthropic / NSA」）当名字，也不要照抄某条新闻标题。
- `conclusion`：2–4 句、80–220 字，把簇内多条事实串成一个判断：发生了什么变化、证据是什么（可带关键数字）、意味着什么。只用簇内给出的事实，不编造，不写「值得关注」。
- `watch`：一句话，接下来最值得验证的问题（不超过 40 字）。
- `key_evidence_ids`：2–5 个最能支撑结论的文章 ID，必须取自该簇的 article_ids。
- `article_ids`：原样复制该簇的 article_ids（用于对齐）。
- 某个簇确实是互不相干的拼盘、写不出成立的共同结论时，设 `"drop": true` 并在 `conclusion` 里写一句原因；不要硬凑。
- 每个簇都要输出一条，`cluster_id` 原样复制。

## 输出

只把严格 JSON 写入 `{{OUTPUT_PATH}}`（UTF-8，不要代码块围栏）：

```json
{
  "date": "{{DATE}}",
  "generated_at": "{{DATE}}",
  "clusters": [
    {
      "cluster_id": "km-xxxxxxxxxx",
      "article_ids": ["YYYY-MM-DD-N"],
      "name": "簇名",
      "conclusion": "综合结论",
      "watch": "后续看点",
      "key_evidence_ids": ["YYYY-MM-DD-N"],
      "drop": false
    }
  ]
}
```

写完运行 `python3 scripts/ai_daily.py cluster-validate --date {{DATE}}`，有报错就修正后重写，直到通过。

## 知识簇

{{CLUSTERS}}
