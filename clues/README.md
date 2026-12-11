# 线索主题（clues/）

线索页按**技术主题**组织：每个主题是一棵带时间轴的树（主题 → 子方向分支 → 按日期排列的新闻和论文），外加一段由 LLM 写的技术趋势总结。

| 文件 | 谁写 | 说明 |
| --- | --- | --- |
| `topics.json` | 用户 / Hermes（经 `clue-topic-add`） | 主题定义，唯一需要手工维护的文件 |
| `<topic-id>.json` | `repair-static` / `clue-build` | 确定性生成的主题树，每天重建，不要手改 |
| `manifest.js` | 同上 | 前端读取的主题清单 |
| `auto-topic-log.jsonl` | `clue-topic-add` / `clue-topic-log` | Hermes 月度自动加主题的评估记录 |
| `../clue_llm/<topic-id>.json` | Hermes（周一） | 一段话趋势总结，构建时校验证据后合并进主题树 |

## 新增一个预置主题

1. 在 `topics.json` 的 `topics` 数组里追加一项（也可以写成单独的 JSON 文件后运行 `python3 scripts/ai_daily.py clue-topic-add --proposal 文件 --added-by user`）：

```json
{
  "id": "moe-routing",
  "title": "MoE 专家路由",
  "title_en": "MoE expert routing",
  "description": "一句话说明主题边界。",
  "added_by": "user",
  "added_at": "2026-12-20",
  "reason": "用户预置主题",
  "keywords": ["MoE 路由", "expert routing", "专家路由", "load balancing loss", "cs:MoE"],
  "related": ["稀疏", "sparse", "专家", "experts"],
  "exclude": [],
  "branches": [
    {"id": "routing", "title": "路由算法", "keywords": ["路由", "routing", "router"]},
    {"id": "systems", "title": "专家并行与系统", "keywords": ["专家并行", "expert parallel", "all-to-all", "DeepEP"]}
  ]
}
```

2. 运行 `python3 scripts/ai_daily.py clue-validate` 检查配置，再运行 `python3 scripts/ai_daily.py clue-build` 看匹配结果（每个主题匹配到多少条、各分支分布）。
3. 不满意就调关键词再 `clue-build`，直到命中的条目确实属于这个主题。满 4 条后，下一次周一任务会自动生成趋势总结；也可以手动跑 `clue-summary-prompt --topic <id>` 交给 Hermes。
4. 提交 `clues/`。

### 关键词怎么写

- 文本范围：标题+摘要、正文；论文还会匹配 Kimi FAQ 里的「要解决的问题」和「方法」。
- `keywords`（强关键词）：标题或摘要命中 1 个即入选；只在正文命中时需要 2 个不同的强关键词，或 1 个强关键词 + 论文 FAQ 命中 2 个 / `related` 命中 3 个。当日「观察：X 月 Y 日」汇总稿不参与匹配；纯观察类只认标题/摘要命中。
- `related`（弱关键词）：只用来加分，可以宽一些。
- `exclude`：匹配前先从文本里抹掉的歧义短语（例如「专家路由」之于 LLM 请求路由）。
- 英文按词边界、不区分大小写；空格同时匹配空格、连字符和无空格写法（`KV cache` 也匹配 `KV-cache`、`KVCache`）。
- 前缀 `cs:` 表示区分大小写（`cs:MTP`、`cs:FP8`），`re:` 表示正则（`re:quantiz`）。
- 不要用「AI、模型、推理、芯片、GPU、OpenAI」这类泛词做强关键词，`clue-validate` 会拒绝。
- 分支按分支关键词的命中数归类（标题/摘要权重更高），都没命中的进「综合进展」。

## Hermes 每月自动加主题

- **频率**：每个自然月最多 1 个。周一的 `aidaily-run-weekly-insights.sh` 会检查本月是否已经评估过（`clue-topic-candidates --status-only`），没评估过才让 Hermes 评估一次；当月没有显著方向就记录「不加」并结束，当月不再评估。
- **强制**：Hermes 只能通过 `clue-topic-add --added-by hermes` 添加。代码检查同月是否已有 Hermes 主题（有就拒绝），并按提案的关键词在近 90 天新闻里实际匹配、计算门槛；构建时 `validate_topics` 也会把同月第二个 Hermes 主题剔除。
- **显著门槛**（`scripts/clue_topics.py` 的 `AUTO_TOPIC_GATE`）：近 90 天 ≥8 条、分布在 ≥4 个自然周、论文 ≥2 篇或来源 ≥5 个、近 30 天 ≥3 条、与现有主题重合 ≤50%、命中比例 ≤15%（防止关键词过宽）。
- **记录**：主题里写 `added_by: hermes`、`added_at`、`reason`（引用具体文章 ID）和 `evidence`（门槛统计与样例文章）；每次评估（加或不加）都追加到 `auto-topic-log.jsonl`。
- 不想要某个自动主题：从 `topics.json` 删掉那一项再 `clue-build` 即可（当月配额不会因此恢复）。
