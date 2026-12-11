"""线索页：按技术主题把新闻和论文串成带时间轴的树。

- 主题定义在 clues/topics.json（用户预置 + Hermes 每月最多自动添加 1 个）。
- 每天确定性匹配：新内容自动挂到对应主题的分支上，产物是 clues/<topic>.json 与 clues/manifest.js。
- 一段话的趋势总结由 LLM 写进 clue_llm/<topic>.json（每周一刷新），构建时校验证据 ID 后合并。
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
from collections import Counter, defaultdict
from typing import Any

import static_pipeline as sp

TOPICS_FILE = pathlib.Path("clues") / "topics.json"
CLUES_DIR = pathlib.Path("clues")
CLUE_LLM_DIR = pathlib.Path("clue_llm")
AUTO_TOPIC_LOG = pathlib.Path("clues") / "auto-topic-log.jsonl"
SUMMARY_TEMPLATE_NAME = "clue-summary.md"
PROPOSAL_TEMPLATE_NAME = "clue-topic-proposal.md"
RESERVED_FILES = {"topics", "manifest"}

# 少于这个条数的主题只显示「内容积累中」，不生成 LLM 总结。
MIN_TOPIC_ITEMS = 4
# 总结之后新挂上这么多条就标记为待刷新。
SUMMARY_STALE_NEW_ITEMS = 1
OTHER_BRANCH_ID = "_other"
OTHER_BRANCH_TITLE = "综合进展"
TOPIC_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
# 「观察：8 月 19 日 ……」这类当日汇总稿顺带点名一切，不挂到技术主题树上。
DIGEST_TITLE_RE = re.compile(r"^观察[:：]\s*\d{1,2}\s*月\s*\d{1,2}\s*日")
ADDED_BY = {"user", "hermes"}

# Hermes 自动加主题的「显著」门槛，clue-topic-add 用代码强制执行。
AUTO_TOPIC_GATE = {
    "window_days": 90,
    "min_items": 8,
    "min_weeks": 4,
    "min_papers": 2,
    "min_sources": 5,
    "recent_days": 30,
    "min_recent_items": 3,
    "max_overlap": 0.5,
    "max_share": 0.15,
}
GENERIC_KEYWORDS = {
    "ai", "llm", "llms", "agent", "agents", "model", "models", "模型", "大模型", "人工智能", "智能体", "推理",
    "训练", "数据", "算力", "芯片", "开源", "安全", "论文", "研究", "发布", "gpu", "openai", "google", "nvidia",
    "anthropic", "meta", "microsoft", "芯片", "data", "inference", "training", "compute",
}
CANDIDATE_ENTITY_TYPES = {"topic", "hardware", "tool", "model", "product", "company", "benchmark", "paper", "dataset"}


# ---------- 主题配置 ----------


def load_topic_config(root: pathlib.Path) -> dict[str, Any]:
    payload = sp.safe_read_json(root / TOPICS_FILE)
    if not isinstance(payload, dict):
        return {"schema_version": 1, "topics": []}
    payload.setdefault("topics", [])
    return payload


def save_topic_config(root: pathlib.Path, config: dict[str, Any]) -> None:
    sp.dump_json(root / TOPICS_FILE, config)


def month_of(date_str: str) -> str:
    return str(date_str or "")[:7]


def keyword_problems(keywords: list[str]) -> list[str]:
    problems = []
    for term in keywords:
        bare = re.sub(r"^(cs:|re:)", "", str(term or "")).strip()
        if len(bare) < 2:
            problems.append(f"关键词过短：{term!r}")
        elif bare.lower() in GENERIC_KEYWORDS:
            problems.append(f"关键词过泛：{term!r}")
    return problems


def validate_topic(topic: Any, *, seen_ids: set[str]) -> list[str]:
    if not isinstance(topic, dict):
        return ["主题必须是对象"]
    errors = []
    topic_id = str(topic.get("id") or "")
    if not TOPIC_ID_RE.fullmatch(topic_id) or topic_id in RESERVED_FILES:
        errors.append(f"非法 id：{topic_id!r}（小写字母/数字/连字符，2–41 位）")
    if topic_id in seen_ids:
        errors.append(f"重复 id：{topic_id}")
    if not str(topic.get("title") or "").strip():
        errors.append(f"{topic_id}: 缺少 title")
    keywords = topic.get("keywords")
    if not isinstance(keywords, list) or len([k for k in keywords if str(k).strip()]) < 3:
        errors.append(f"{topic_id}: keywords 至少 3 个")
    else:
        errors.extend(f"{topic_id}: {problem}" for problem in keyword_problems(keywords))
    for field in ("related", "exclude"):
        if field in topic and not isinstance(topic[field], list):
            errors.append(f"{topic_id}: {field} 必须是数组")
    branch_ids: set[str] = set()
    for branch in topic.get("branches", []) or []:
        if not isinstance(branch, dict) or not branch.get("id") or not branch.get("title"):
            errors.append(f"{topic_id}: 分支缺少 id/title")
            continue
        if branch["id"] in branch_ids or branch["id"] == OTHER_BRANCH_ID:
            errors.append(f"{topic_id}: 分支 id 重复或保留：{branch['id']}")
        branch_ids.add(branch["id"])
        if not isinstance(branch.get("keywords"), list) or not branch["keywords"]:
            errors.append(f"{topic_id}: 分支 {branch['id']} 缺少 keywords")
    added_by = topic.get("added_by", "user")
    if added_by not in ADDED_BY:
        errors.append(f"{topic_id}: added_by 只能是 user 或 hermes")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(topic.get("added_at") or "")):
        errors.append(f"{topic_id}: added_at 必须是 YYYY-MM-DD")
    if added_by == "hermes" and not str(topic.get("reason") or "").strip():
        errors.append(f"{topic_id}: Hermes 添加的主题必须写 reason")
    return errors


def validate_topics(config: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """返回可用主题与错误。同一自然月里 Hermes 添加的第二个及以后的主题一律拒绝。"""
    valid: list[dict[str, Any]] = []
    errors: list[str] = []
    seen_ids: set[str] = set()
    hermes_month: dict[str, str] = {}
    for topic in config.get("topics", []):
        topic_errors = validate_topic(topic, seen_ids=seen_ids)
        if isinstance(topic, dict) and topic.get("id"):
            seen_ids.add(str(topic["id"]))
        if topic_errors:
            errors.extend(topic_errors)
            continue
        if topic.get("added_by") == "hermes":
            month = month_of(topic["added_at"])
            if month in hermes_month:
                errors.append(f"{topic['id']}: {month} 已有 Hermes 添加的主题 {hermes_month[month]}，每月最多 1 个，已拒绝")
                continue
            hermes_month[month] = topic["id"]
        valid.append(topic)
    return valid, errors


# ---------- 匹配 ----------


def compile_term(term: str) -> re.Pattern[str]:
    raw = str(term)
    flags = re.IGNORECASE
    if raw.startswith("cs:"):
        raw = raw[3:]
        flags = 0
    if raw.startswith("re:"):
        return re.compile(raw[3:], flags)
    escaped = re.escape(raw).replace(r"\ ", r"[\s\-]?")
    if re.match(r"[A-Za-z0-9]", raw):
        escaped = r"(?<![A-Za-z0-9])" + escaped
    if re.search(r"[A-Za-z0-9]$", raw):
        escaped += r"(?![A-Za-z0-9])"
    return re.compile(escaped, flags)


class TopicMatcher:
    def __init__(self, topic: dict[str, Any]):
        self.topic = topic
        self.strong = [(term, compile_term(term)) for term in topic.get("keywords", []) if str(term).strip()]
        self.weak = [(term, compile_term(term)) for term in topic.get("related", []) if str(term).strip()]
        self.exclude = [compile_term(term) for term in topic.get("exclude", []) if str(term).strip()]
        self.branches = [
            (branch, [compile_term(term) for term in branch.get("keywords", []) if str(term).strip()])
            for branch in topic.get("branches", []) or []
        ]

    def clean(self, text: str) -> str:
        for pattern in self.exclude:
            text = pattern.sub(" ", text)
        return text

    def match(self, doc: dict[str, Any]) -> dict[str, Any] | None:
        if doc["digest"]:
            return None
        head = self.clean(doc["head"])
        body = self.clean(doc["body"])
        faq = self.clean(doc["faq"])
        head_hits = {term for term, pattern in self.strong if pattern.search(head)}
        body_hits = {term for term, pattern in self.strong if pattern.search(body)}
        faq_hits = {term for term, pattern in self.strong if pattern.search(faq)}
        weak_hits = {term for term, pattern in self.weak if pattern.search(head) or pattern.search(body)}
        if doc["observation_only"]:
            qualified = bool(head_hits)
        else:
            qualified = bool(head_hits) or len(body_hits) >= 2 or (len(body_hits) >= 1 and (len(faq_hits) >= 2 or len(weak_hits) >= 3))
        if not qualified:
            return None
        score = 3 * len(head_hits) + 1.5 * len(body_hits) + 0.5 * len(faq_hits) + 0.5 * len(weak_hits)
        best_branch, best_score = OTHER_BRANCH_ID, 0.0
        for branch, patterns in self.branches:
            branch_score = sum(2 if pattern.search(head) else (1 if pattern.search(body) else (0.5 if pattern.search(faq) else 0)) for pattern in patterns)
            if branch_score > best_score:
                best_branch, best_score = branch["id"], branch_score
        return {
            "score": round(score, 1),
            "branch": best_branch,
            "matched": sorted({self.label(term, (head, body, faq)) for term in head_hits | body_hits | faq_hits})[:8],
        }

    def label(self, term: str, texts: tuple[str, ...]) -> str:
        """正则关键词展示实际命中的原文，而不是正则本身。"""
        if not re.sub(r"^cs:", "", term).startswith("re:"):
            return term
        pattern = dict(self.strong)[term]
        for text in texts:
            match = pattern.search(text)
            if match:
                return re.sub(r"\s+", " ", match.group(0)).strip()[:24]
        return term


def build_corpus(root: pathlib.Path, article_lookup: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    docs = []
    for article in sorted(article_lookup.values(), key=article_sort_key):
        categories = sp.parse_categories(article.get("category", []))
        is_paper = sp.article_is_paper(article)
        docs.append(
            {
                "article": article,
                "head": f"{article.get('title', '')} {article.get('summary', '')}",
                "body": " ".join(article.get("detail", [])),
                "faq": sp.kimi_brief(root, article, limit=1200) if is_paper else "",
                "is_paper": is_paper,
                "observation_only": categories == ["观察"],
                "digest": bool(DIGEST_TITLE_RE.match(article.get("title", ""))),
            }
        )
    return docs


def article_sort_key(article: dict[str, Any]) -> tuple[str, int]:
    article_id = article.get("article_id", "")
    tail = article_id.rsplit("-", 1)[-1]
    return (article.get("date") or article.get("day", ""), int(tail) if tail.isdigit() else 0)


def match_topic(topic: dict[str, Any], docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    matcher = TopicMatcher(topic)
    items = []
    for doc in docs:
        result = matcher.match(doc)
        if not result:
            continue
        article = doc["article"]
        items.append(
            {
                "article_id": article["article_id"],
                "date": article.get("date") or article.get("day", ""),
                "title": article.get("title", ""),
                "source": article.get("source", ""),
                "url": article.get("url", ""),
                "category": sp.parse_categories(article.get("category", [])),
                "kind": "paper" if doc["is_paper"] else "news",
                "summary": article.get("summary", ""),
                **result,
            }
        )
    return items


# ---------- 构建 ----------


def load_summary(root: pathlib.Path, topic_id: str) -> dict[str, Any] | None:
    payload = sp.read_json_lenient(root / CLUE_LLM_DIR / f"{topic_id}.json")
    return payload if isinstance(payload, dict) else None


def merge_summary(payload: dict[str, Any] | None, items: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[str]]:
    """校验 LLM 总结：证据必须是本主题树上真实存在的文章，否则丢弃对应引用。"""
    if not payload:
        return None, []
    problems: list[str] = []
    text = str(payload.get("summary") or "").strip()
    if not text:
        return None, ["summary 为空"]
    item_map = {item["article_id"]: item for item in items}
    evidence_ids = [str(article_id) for article_id in payload.get("evidence_article_ids", []) if str(article_id).strip()]
    unknown = [article_id for article_id in evidence_ids if article_id not in item_map]
    if unknown:
        problems.append(f"证据不在主题树上：{', '.join(unknown[:6])}")
    evidence = [
        {"article_id": article_id, "title": item_map[article_id]["title"], "date": item_map[article_id]["date"], "kind": item_map[article_id]["kind"]}
        for article_id in sp.unique(evidence_ids)
        if article_id in item_map
    ]
    if not evidence:
        problems.append("没有任何有效证据")
        return None, problems
    milestones = []
    for entry in payload.get("milestones", []) or []:
        article_id = str((entry or {}).get("article_id") or "")
        if article_id in item_map and str(entry.get("note") or "").strip():
            milestones.append({"article_id": article_id, "note": str(entry["note"]).strip()})
    covers_until = str(payload.get("covers_until") or "")
    new_items = [item["article_id"] for item in items if covers_until and item["date"] > covers_until]
    return (
        {
            "text": text,
            "branch_notes": {str(key): str(value) for key, value in (payload.get("branch_notes") or {}).items() if str(value).strip()},
            "milestones": milestones,
            "evidence": evidence,
            "generated_at": str(payload.get("generated_at") or ""),
            "covers_until": covers_until,
            "new_items_since": len(new_items),
            "stale": len(new_items) >= SUMMARY_STALE_NEW_ITEMS,
        },
        problems,
    )


def build_topic_payload(root: pathlib.Path, topic: dict[str, Any], docs: list[dict[str, Any]]) -> dict[str, Any]:
    items = match_topic(topic, docs)
    branches = [{"id": branch["id"], "title": branch["title"]} for branch in topic.get("branches", []) or []]
    if any(item["branch"] == OTHER_BRANCH_ID for item in items):
        branches.append({"id": OTHER_BRANCH_ID, "title": OTHER_BRANCH_TITLE})
    for branch in branches:
        branch["item_ids"] = [item["article_id"] for item in items if item["branch"] == branch["id"]]
    summary, problems = merge_summary(load_summary(root, topic["id"]), items)
    months = Counter(item["date"][:7] for item in items)
    status = "ok" if len(items) >= MIN_TOPIC_ITEMS else "accumulating"
    return {
        "topic": {
            key: topic[key]
            for key in ("id", "title", "title_en", "description", "added_by", "added_at", "reason", "evidence")
            if key in topic
        },
        "status": status,
        "stats": {
            "items": len(items),
            "news": sum(1 for item in items if item["kind"] == "news"),
            "papers": sum(1 for item in items if item["kind"] == "paper"),
            "first_date": items[0]["date"] if items else "",
            "last_date": items[-1]["date"] if items else "",
            "months": dict(sorted(months.items())),
        },
        "branches": branches,
        "items": items,
        "summary": summary if status == "ok" else None,
        "summary_problems": problems,
    }


def build_clue_artifacts(
    root: pathlib.Path,
    *,
    article_lookup: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    if article_lookup is None:
        _, _, article_lookup = sp.load_articles(root / "news")
    try:
        config = load_topic_config(root)
    except ValueError as error:
        print(f"[clues] clues/topics.json 无法解析，保留现有主题树不动：{error}")
        return load_topic_payloads(root)
    topics, errors = validate_topics(config)
    for error in errors:
        print(f"[clues] 跳过无效主题：{error}")
    docs = build_corpus(root, article_lookup)
    payloads: dict[str, dict[str, Any]] = {}
    texts = []
    for topic in topics:
        payload = build_topic_payload(root, topic, docs)
        payloads[topic["id"]] = payload
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        texts.append(text)
        sp.write_text_if_changed(root / CLUES_DIR / f"{topic['id']}.json", text)

    for path in (root / CLUES_DIR).glob("*.json"):
        if path.stem not in payloads and path.stem not in RESERVED_FILES:
            path.unlink()

    latest = max((article.get("date") or article.get("day", "") for article in article_lookup.values()), default="")
    manifest_topics = []
    for topic in topics:
        payload = payloads[topic["id"]]
        summary = payload.get("summary") or {}
        manifest_topics.append(
            {
                "id": topic["id"],
                "title": topic["title"],
                "title_en": topic.get("title_en", ""),
                "added_by": topic.get("added_by", "user"),
                "added_at": topic.get("added_at", ""),
                "status": payload["status"],
                **{key: payload["stats"][key] for key in ("items", "news", "papers", "first_date", "last_date")},
                "summary_excerpt": (summary.get("text") or "")[:90],
                "summary_date": summary.get("generated_at", ""),
            }
        )
    sp.write_manifest(
        root / CLUES_DIR / "manifest.js",
        "CLUE_MANIFEST",
        {"version": sp.content_version(latest, *texts), "latest_date": latest, "min_items": MIN_TOPIC_ITEMS, "topics": manifest_topics},
    )
    return payloads


def load_topic_payloads(root: pathlib.Path) -> dict[str, dict[str, Any]]:
    payloads = {}
    for path in sorted((root / CLUES_DIR).glob("*.json")):
        if path.stem in RESERVED_FILES:
            continue
        payload = sp.read_json_lenient(path)
        if isinstance(payload, dict) and payload.get("topic"):
            payloads[path.stem] = payload
    return payloads


# ---------- LLM 趋势总结 ----------


def summary_plan(root: pathlib.Path, *, force: bool = False) -> list[dict[str, Any]]:
    """需要（重新）生成一段话总结的主题：内容够数，且还没有总结或总结之后挂上了新内容。"""
    plan = []
    for topic_id, payload in load_topic_payloads(root).items():
        if payload.get("status") != "ok":
            continue
        summary = payload.get("summary")
        if force or not summary or summary.get("stale") or payload.get("summary_problems"):
            plan.append(
                {
                    "topic_id": topic_id,
                    "title": payload["topic"]["title"],
                    "items": payload["stats"]["items"],
                    "reason": "forced" if force else ("missing" if not summary else ("invalid" if payload.get("summary_problems") else f"{summary.get('new_items_since', 0)} new items")),
                }
            )
    return plan


def render_summary_prompt(root: pathlib.Path, topic_id: str, *, today: str) -> str:
    payloads = load_topic_payloads(root)
    if topic_id not in payloads:
        raise FileNotFoundError(f"topic not built: {topic_id}")
    payload = payloads[topic_id]
    _, _, article_lookup = sp.load_articles(root / "news")
    branch_titles = {branch["id"]: branch["title"] for branch in payload["branches"]}
    lines = []
    for item in payload["items"]:
        article = article_lookup.get(item["article_id"], {})
        line = f"- [{item['article_id']}] {item['date']} · {'论文' if item['kind'] == 'paper' else '新闻'} · 分支：{branch_titles.get(item['branch'], item['branch'])}\n  标题：{item['title']}\n  摘要：{item['summary']}"
        brief = sp.kimi_brief(root, article) if item["kind"] == "paper" else ""
        if brief:
            line += f"\n  论文要点（Kimi FAQ）：{brief}"
        elif article.get("detail"):
            line += f"\n  正文首段：{article['detail'][0][:220]}"
        lines.append(line)
    previous = load_summary(root, topic_id)
    template = sp.read_template(root / "prompts", SUMMARY_TEMPLATE_NAME) or "{{TOPIC}}\n{{ITEMS}}"
    topic_brief = {
        **payload["topic"],
        "branches": [{"id": branch["id"], "title": branch["title"], "items": len(branch["item_ids"])} for branch in payload["branches"]],
        "stats": payload["stats"],
    }
    return sp.render_template(
        template,
        {
            "TOPIC_ID": topic_id,
            "TODAY": today,
            "TOPIC": json.dumps(topic_brief, ensure_ascii=False, indent=2),
            "ITEMS": "\n".join(lines),
            "LATEST_DATE": payload["stats"]["last_date"],
            "ITEM_COUNT": str(payload["stats"]["items"]),
            "PREVIOUS_SUMMARY": json.dumps(previous, ensure_ascii=False, indent=2) if previous else "（暂无）",
            "OUTPUT_PATH": str(CLUE_LLM_DIR / f"{topic_id}.json"),
        },
    )


def validate_summary_file(root: pathlib.Path, topic_id: str) -> list[str]:
    path = root / CLUE_LLM_DIR / f"{topic_id}.json"
    if not path.exists():
        return [f"缺少 {path.relative_to(root)}"]
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return [f"JSON 解析失败：{error}"]
    errors = []
    for field in ("topic_id", "generated_at", "covers_until", "summary", "evidence_article_ids"):
        if not payload.get(field):
            errors.append(f"缺少字段 {field}")
    if payload.get("topic_id") and payload["topic_id"] != topic_id:
        errors.append(f"topic_id 应为 {topic_id}")
    text = str(payload.get("summary") or "")
    if text and not 60 <= len(text) <= 700:
        errors.append(f"summary 长度 {len(text)}，应在 60–700 字之间")
    topic_payload = load_topic_payloads(root).get(topic_id)
    if topic_payload:
        _, problems = merge_summary(payload, topic_payload["items"])
        errors.extend(problems)
        if payload.get("covers_until") and payload["covers_until"] < topic_payload["stats"]["last_date"]:
            errors.append(f"covers_until={payload['covers_until']} 早于主题最新条目 {topic_payload['stats']['last_date']}")
    return errors


# ---------- Hermes 每月自动加主题 ----------


def read_auto_topic_log(root: pathlib.Path) -> list[dict[str, Any]]:
    path = root / AUTO_TOPIC_LOG
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


def append_auto_topic_log(root: pathlib.Path, entry: dict[str, Any]) -> None:
    path = root / AUTO_TOPIC_LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def month_status(root: pathlib.Path, date_str: str) -> dict[str, Any]:
    month = month_of(date_str)
    topics = load_topic_config(root).get("topics", [])
    hermes_topics = [topic.get("id") for topic in topics if isinstance(topic, dict) and topic.get("added_by") == "hermes" and month_of(topic.get("added_at", "")) == month]
    evaluations = [entry for entry in read_auto_topic_log(root) if entry.get("month") == month]
    due = not hermes_topics and not evaluations
    if hermes_topics:
        reason = f"{month} 已添加过 Hermes 主题：{', '.join(hermes_topics)}"
    elif evaluations:
        reason = f"{month} 已评估过（{evaluations[-1].get('result')}，{evaluations[-1].get('date')}）"
    else:
        reason = f"{month} 尚未评估"
    return {"month": month, "due": due, "reason": reason, "hermes_topics": hermes_topics, "evaluations": evaluations}


def window_docs(docs: list[dict[str, Any]], end_date: str, days: int) -> list[dict[str, Any]]:
    start = (sp.parse_date(end_date) - dt.timedelta(days=days - 1)).isoformat()
    return [doc for doc in docs if start <= (doc["article"].get("date") or doc["article"].get("day", "")) <= end_date]


def gate_stats(topic: dict[str, Any], docs: list[dict[str, Any]], end_date: str, existing: list[dict[str, Any]]) -> dict[str, Any]:
    gate = AUTO_TOPIC_GATE
    in_window = window_docs(docs, end_date, gate["window_days"])
    items = match_topic(topic, in_window)
    recent_start = (sp.parse_date(end_date) - dt.timedelta(days=gate["recent_days"] - 1)).isoformat()
    covered: set[str] = set()
    for other in existing:
        covered |= {item["article_id"] for item in match_topic(other, in_window)}
    ids = [item["article_id"] for item in items]
    weeks = {sp.parse_date(item["date"]).isocalendar()[:2] for item in items}
    stats = {
        "window": {"start": (sp.parse_date(end_date) - dt.timedelta(days=gate["window_days"] - 1)).isoformat(), "end": end_date},
        "items": len(items),
        "news": sum(1 for item in items if item["kind"] == "news"),
        "papers": sum(1 for item in items if item["kind"] == "paper"),
        "weeks": len(weeks),
        "sources": len({item["source"] for item in items}),
        "recent_items": sum(1 for item in items if item["date"] >= recent_start),
        "overlap": round(len(covered & set(ids)) / len(ids), 2) if ids else 0.0,
        "share": round(len(ids) / len(in_window), 3) if in_window else 0.0,
        "sample_article_ids": ids[-12:],
    }
    failures = []
    if stats["items"] < gate["min_items"]:
        failures.append(f"近 {gate['window_days']} 天只有 {stats['items']} 条（需 ≥{gate['min_items']}）")
    if stats["weeks"] < gate["min_weeks"]:
        failures.append(f"只分布在 {stats['weeks']} 个自然周（需 ≥{gate['min_weeks']}）")
    if stats["papers"] < gate["min_papers"] and stats["sources"] < gate["min_sources"]:
        failures.append(f"论文 {stats['papers']} 篇且来源 {stats['sources']} 个（需论文 ≥{gate['min_papers']} 或来源 ≥{gate['min_sources']}）")
    if stats["recent_items"] < gate["min_recent_items"]:
        failures.append(f"近 {gate['recent_days']} 天只有 {stats['recent_items']} 条（需 ≥{gate['min_recent_items']}）")
    if stats["overlap"] > gate["max_overlap"]:
        failures.append(f"{stats['overlap']:.0%} 的内容已被现有主题覆盖（需 ≤{gate['max_overlap']:.0%}）")
    if stats["share"] > gate["max_share"]:
        failures.append(f"命中了窗口内 {stats['share']:.0%} 的新闻，关键词太宽（需 ≤{gate['max_share']:.0%}）")
    stats["passed"] = not failures
    stats["failures"] = failures
    return stats


def topic_candidates(root: pathlib.Path, date_str: str, limit: int = 30) -> dict[str, Any]:
    """给 Hermes 的确定性线索：近 90 天高频、且大部分不在现有主题里的实体。"""
    days, articles_by_day, article_lookup = sp.load_articles(root / "news")
    topics, _ = validate_topics(load_topic_config(root))
    docs = build_corpus(root, article_lookup)
    gate = AUTO_TOPIC_GATE
    in_window = window_docs(docs, date_str, gate["window_days"])
    window_ids = {doc["article"]["article_id"] for doc in in_window}
    covered: set[str] = set()
    for topic in topics:
        covered |= {item["article_id"] for item in match_topic(topic, in_window)}

    stats: dict[str, dict[str, Any]] = {}
    kg_llm_dir = root / "kg_llm"
    window_start = (sp.parse_date(date_str) - dt.timedelta(days=gate["window_days"] - 1)).isoformat()
    for day in days:
        if not window_start <= day <= date_str:
            continue
        for article_id, record in sp.normalize_llm_kg_payload(sp.load_day_override(day, kg_llm_dir, None)).items():
            if article_id not in window_ids:
                continue
            for entity in record.get("entities", []):
                entity_type = str(entity.get("type") or "")
                name = sp.trim_token(entity.get("name"))
                key = re.sub(r"[\s\-_·.]+", "", name.lower())
                if entity_type not in CANDIDATE_ENTITY_TYPES or not key or key in GENERIC_KEYWORDS:
                    continue
                entry = stats.setdefault(key, {"name": name, "types": Counter(), "articles": set(), "days": set()})
                entry["types"][entity_type] += 1
                entry["articles"].add(article_id)
                entry["days"].add(day)
    candidates = []
    for entry in stats.values():
        articles = entry["articles"]
        if len(articles) < 4:
            continue
        uncovered = articles - covered
        if len(uncovered) / len(articles) < 0.5:
            continue
        sample = sorted(articles, reverse=True)[:4]
        candidates.append(
            {
                "name": entry["name"],
                "type": entry["types"].most_common(1)[0][0],
                "articles": len(articles),
                "days": len(entry["days"]),
                "papers": sum(1 for article_id in articles if sp.article_is_paper(article_lookup[article_id])),
                "uncovered_ratio": round(len(uncovered) / len(articles), 2),
                "samples": [f"{article_id} {article_lookup[article_id]['title'][:60]}" for article_id in sample],
            }
        )
    candidates.sort(key=lambda item: (-item["articles"], -item["days"], item["name"]))
    return {
        "date": date_str,
        "status": month_status(root, date_str),
        "gate": gate,
        "existing_topics": [{"id": topic["id"], "title": topic["title"], "added_by": topic.get("added_by", "user")} for topic in topics],
        "candidates": candidates[:limit],
    }


def render_proposal_prompt(root: pathlib.Path, date_str: str) -> str:
    candidates = topic_candidates(root, date_str)
    template = sp.read_template(root / "prompts", PROPOSAL_TEMPLATE_NAME) or "{{CANDIDATES}}"
    return sp.render_template(
        template,
        {
            "DATE": date_str,
            "MONTH": month_of(date_str),
            "STATUS": json.dumps(candidates["status"], ensure_ascii=False),
            "GATE": json.dumps(candidates["gate"], ensure_ascii=False, indent=2),
            "EXISTING_TOPICS": json.dumps(candidates["existing_topics"], ensure_ascii=False, indent=2),
            "CANDIDATES": json.dumps(candidates["candidates"], ensure_ascii=False, indent=2),
        },
    )


def add_topic(root: pathlib.Path, proposal: dict[str, Any], *, added_by: str, date_str: str, dry_run: bool = False) -> dict[str, Any]:
    if added_by not in ADDED_BY:
        raise ValueError("added_by 只能是 user 或 hermes")
    config = load_topic_config(root)
    existing, _ = validate_topics(config)
    topic = {
        "id": str(proposal.get("id") or "").strip(),
        "title": str(proposal.get("title") or "").strip(),
        "title_en": str(proposal.get("title_en") or "").strip(),
        "description": str(proposal.get("description") or "").strip(),
        "added_by": added_by,
        "added_at": date_str,
        "reason": str(proposal.get("reason") or ("用户预置主题" if added_by == "user" else "")).strip(),
        "keywords": [str(term) for term in proposal.get("keywords", []) if str(term).strip()],
        "related": [str(term) for term in proposal.get("related", []) if str(term).strip()],
        "exclude": [str(term) for term in proposal.get("exclude", []) if str(term).strip()],
        "branches": proposal.get("branches", []) or [],
    }
    errors = validate_topic(topic, seen_ids={str(item.get("id")) for item in config.get("topics", []) if isinstance(item, dict)})
    result: dict[str, Any] = {"topic_id": topic["id"], "added": False, "errors": errors}
    if added_by == "hermes":
        status = month_status(root, date_str)
        added_this_month = status["hermes_topics"] or [str(entry.get("topic_id")) for entry in status["evaluations"] if entry.get("result") == "added"]
        if added_this_month:
            errors.append(f"{status['month']} 已有 Hermes 添加的主题 {', '.join(added_this_month)}，每月最多 1 个")
        if not errors:
            _, _, article_lookup = sp.load_articles(root / "news")
            stats = gate_stats(topic, build_corpus(root, article_lookup), date_str, existing)
            result["gate"] = stats
            if not stats["passed"]:
                errors.extend(f"未达显著门槛：{failure}" for failure in stats["failures"])
            else:
                topic["evidence"] = {key: stats[key] for key in ("window", "items", "news", "papers", "weeks", "sources", "recent_items", "overlap", "sample_article_ids")}
    if errors or dry_run:
        return result
    config.setdefault("topics", []).append(topic)
    save_topic_config(root, config)
    if added_by == "hermes":
        append_auto_topic_log(root, {"month": month_of(date_str), "date": date_str, "result": "added", "topic_id": topic["id"], "reason": topic["reason"], "gate": result.get("gate")})
    result["added"] = True
    return result


def log_no_topic(root: pathlib.Path, date_str: str, reason: str, considered: list[str]) -> dict[str, Any]:
    status = month_status(root, date_str)
    if not status["due"]:
        return {"logged": False, "reason": status["reason"]}
    entry = {"month": status["month"], "date": date_str, "result": "none", "reason": reason.strip(), "considered": considered}
    append_auto_topic_log(root, entry)
    return {"logged": True, **entry}
