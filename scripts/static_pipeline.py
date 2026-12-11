from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import pathlib
import re
import sys
from collections import Counter, defaultdict
from typing import Any, Iterable


FIXED_CATEGORIES = [
    "应用/产业",
    "论文",
    "基础设施",
    "安全",
    "生态",
    "开源",
    "观察",
]

ENTITY_TYPES = [
    "company",
    "organization",
    "person",
    "model",
    "product",
    "paper",
    "tool",
    "hardware",
    "benchmark",
    "policy",
    "topic",
    "dataset",
    "facility",
]

# 与 prompts/kg-extract.md 的关系词表保持一致；kg_audit 用它判定词表外类型。
RELATION_TYPES = [
    "developed_by", "released_by", "authored_by", "subsidiary_of", "affiliated_with", "founded_by", "part_of",
    "built_on", "fine_tuned_from", "uses", "runs_on", "integrates", "replaces", "deprecates", "extends",
    "evaluated_on", "outperforms", "compared_with",
    "partners_with", "invests_in", "funds", "develops", "acquires", "competes_with", "supplies", "licenses_to",
    "contributes_to", "settles_with",
    "regulates", "complies_with", "restricts", "targets",
]

EVENT_TYPES = [
    "launch",
    "research",
    "benchmark",
    "partnership",
    "funding",
    "acquisition",
    "open_source",
    "policy",
    "security",
    "infra",
    "trend",
]

EN_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "by", "for", "from", "has",
    "have", "if", "in", "into", "is", "it", "its", "of", "on", "or", "the", "their", "this",
    "that", "these", "those", "to", "via", "was", "were", "with",
}

ZH_STOP_WORDS = {
    "这个", "这次", "这些", "一种", "一个", "一些", "以及", "继续", "正在", "已经", "相关", "更多",
    "其中", "通过", "同时", "可能", "需要", "系统", "平台", "产品", "模型", "我们", "行业", "技术",
    "公司", "企业", "方面", "消息", "过程", "能力", "部署", "今天", "当前", "发展", "观察", "生态",
}

NOISE_WORDS = {
    "ai", "llm", "llms", "api", "apis", "app", "apps", "agent", "agents", "service", "services",
    "system", "systems", "product", "products", "platform", "platforms", "news", "update", "updates",
    "today", "company", "companies", "industry", "行业", "新闻", "系统", "平台", "产品", "模型",
}

ENTITY_HINTS = {
    "company": [
        "openai", "anthropic", "meta", "microsoft", "google", "nvidia", "apple", "amazon",
        "mistral", "cohere", "bytedance", "shield ai", "conntour", "hugging face", "techcrunch",
        "salesforce", "siemens", "zhipu", "cognition", "factory", "blackstone", "sequoia", "khosla",
    ],
    "organization": [
        "university", "institute", "foundation", "committee", "senate", "government", "lab", "labs",
        "research", "协会", "委员会", "研究院",
    ],
    "model": [
        "gpt", "claude", "gemini", "llama", "qwen", "deepseek", "seedance", "voxtral",
        "transcribe", "hivemind", "model", "nemotron", "glm", "atria", "kimi",
    ],
    "product": ["whatsapp", "capcut", "chatgpt", "copilot", "assistant", "dreamina", "north", "devin", "agentforce", "hyperforce"],
    "tool": ["sdk", "framework", "tool", "tools", "engine", "stack", "vault", "workflow", "litellm", "mcp", "a2a"],
    "hardware": ["gpu", "gpus", "h100", "b200", "rtx", "tpu", "accelerator", "chip", "data center", "datacenter"],
    "benchmark": ["benchmark", "leaderboard", "arena", "score", "eval"],
    "policy": ["policy", "regulation", "bill", "act", "soc2", "iso", "compliance", "security policy"],
}

EVENT_PATTERNS = {
    "funding": [r"\b(raise|raises|raised|funding|valuation|series\s+[a-z])\b", r"融资|估值|募资"],
    "acquisition": [r"\b(acquire|acquires|acquired|buying|purchase)\b", r"收购|并购"],
    "partnership": [r"\b(partner|partners|partnership|collaboration|integrates?)\b", r"合作|集成|联手"],
    "open_source": [r"\b(open source|open-source|open weights)\b", r"开源"],
    "research": [r"\b(arxiv|paper|research|study|benchmarking?)\b", r"论文|研究"],
    "benchmark": [r"\b(benchmark|leaderboard|score|ranked?)\b", r"基准|排行|评测"],
    "policy": [r"\b(policy|regulation|government|senator|compliance|audit)\b", r"政策|法案|监管|审计"],
    "security": [r"\b(security|malware|breach|outage|risk|vulnerability)\b", r"安全|恶意软件|漏洞|风险"],
    "infra": [r"\b(gpu|training|inference|latency|throughput|data center|datacenter|infrastructure)\b", r"基础设施|推理|训练|数据中心"],
    "trend": [r"\b(trend|analysis|insight|cracks down|shift)\b", r"观察|趋势|洞察|收紧"],
    "launch": [r"\b(release|releases|released|launch|launches|launched|comes to|introduces?)\b", r"发布|推出|上线|进入"],
}

KG_TEMPLATE_NAME = "kg-extract.md"
KG_REVIEW_TEMPLATE_NAME = "kg-review.md"
KG_LESSONS_NAME = "kg-lessons.md"
KG_LESSONS_ARCHIVE_NAME = "kg-lessons-archive.md"
KG_LESSONS_SECTION = "## 通用经验"
KG_CANONICAL_SECTION = "## 实体规范名对照"
# 近期经验层：只保留最近 N 天、最多 M 条；更早的移进归档文件，长期规则写在 kg-extract.md 正文。
KG_LESSONS_LIMIT = 15
KG_LESSONS_MAX_AGE_DAYS = 21
KG_CANONICAL_MAX_ROWS = 80
KG_CANONICAL_MAX_NEW_PER_RUN = 8
KG_CANONICAL_MIN_DAYS = 4
KG_CANONICAL_MIN_TYPE_SHARE = 0.8
KG_CANONICAL_WINDOW_DAYS = 30
KG_CANONICAL_TYPES = {"company", "organization", "model", "product", "tool", "hardware", "benchmark", "dataset"}


def unescape_news_text(value: str) -> str:
    text = str(value or "")
    if "\\" not in text:
        return text
    for _ in range(3):
        nxt = (
            text.replace(r"\"", '"')
            .replace(r"\'", "'")
            .replace(r"\n", "\n")
            .replace(r"\t", "\t")
            .replace(r"\\", "\\")
        )
        if nxt == text:
            break
        text = nxt
    return text


def normalize_line_endings(value: str) -> str:
    return str(value or "").replace("\r\n", "\n").replace("\r", "\n")


def normalize_text(value: str) -> str:
    return normalize_line_endings(str(value or "")).replace("\u00a0", " ").strip()


def normalize_compare(value: str) -> str:
    return normalize_text(value).lower().replace("_", " ").replace("-", " ")


def trim_token(token: str) -> str:
    token = re.sub(r"^[^0-9A-Za-z\u4e00-\u9fff.+-]+", "", str(token or ""))
    token = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff.+-]+$", "", token)
    return re.sub(r"\s+", " ", token).strip()


def slugify(value: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "-", normalize_text(value).lower())).strip("-")[:64] or "item"


def stable_hash(value: str) -> str:
    return hashlib.sha1(str(value or "").encode("utf-8")).hexdigest()[:12]


def unique(values: Iterable[Any]) -> list[Any]:
    result: list[Any] = []
    seen: set[Any] = set()
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def unique_by(values: Iterable[Any], key_fn) -> list[Any]:
    result: list[Any] = []
    seen: set[Any] = set()
    for value in values:
        key = key_fn(value)
        if key in seen:
            continue
        seen.add(key)
        result.append(value)
    return result


def parse_categories(value: str | list[str]) -> list[str]:
    if isinstance(value, list):
        return [str(part).strip() for part in value if str(part).strip()]
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def safe_read_json(path: pathlib.Path | None) -> Any:
    if not path or not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def read_json_lenient(path: pathlib.Path | None) -> Any:
    """LLM 写的覆盖文件坏了也不能拖垮每天的重建：告警后当作不存在。"""
    try:
        return safe_read_json(path)
    except (OSError, ValueError) as error:
        print(f"WARN: 跳过无法解析的 {path}：{error}", file=sys.stderr)
        return None


def dump_json(path: pathlib.Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def write_text_if_changed(path: pathlib.Path, text: str) -> bool:
    """内容不变就不落盘，避免每天的重建把几百个历史文件重写一遍、撑大 git 历史。"""
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return True


def dump_json_if_changed(path: pathlib.Path, payload: Any) -> bool:
    return write_text_if_changed(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def content_version(*parts: str) -> str:
    digest = hashlib.sha1()
    for part in parts:
        digest.update(part.encode("utf-8"))
    return digest.hexdigest()[:12]


def write_manifest(path: pathlib.Path, var_name: str, payload: dict[str, Any]) -> bool:
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    return write_text_if_changed(path, f"window.{var_name} = {body};\n")


def read_template(prompts_dir: pathlib.Path, name: str) -> str:
    path = prompts_dir / name
    return path.read_text(encoding="utf-8") if path.exists() else ""


def render_template(template: str, replacements: dict[str, str]) -> str:
    result = template
    for key, value in replacements.items():
        result = result.replace("{{" + key + "}}", value)
    return result


def parse_date(date_str: str) -> dt.date:
    return dt.date.fromisoformat(date_str)


def read_field(block: str, key: str) -> str:
    pattern = re.compile(
        rf"(?:^|\n)-\s*{re.escape(key)}:\s*([\s\S]*?)(?=\n-\s*[a-z]+:\s|\n##\s+|$)",
        re.IGNORECASE,
    )
    match = pattern.search(block)
    if not match:
        return ""
    raw = normalize_line_endings(match.group(1))
    if re.match(r"^\|(?:\s*\n|$)", raw):
        body = re.sub(r"^\|\s*\n?", "", raw, count=1)
        lines = body.split("\n")
        meaningful = [line for line in lines if line.strip()]
        min_indent = min((len(re.match(r"^\s*", line).group(0)) for line in meaningful), default=0)
        return "\n".join(line[min_indent:] if len(line) >= min_indent else "" for line in lines).strip()
    return "\n".join(part.strip() for part in raw.split("\n")).strip()


def parse_news_markdown(raw: str, fallback_day: str) -> tuple[str, list[dict[str, Any]]]:
    normalized = normalize_line_endings(raw)
    day_match = re.search(r"^day:\s*(\d{4}-\d{2}-\d{2})\s*$", normalized, re.MULTILINE)
    day = day_match.group(1) if day_match else fallback_day
    parts = re.split(r"\n##\s+", normalized)
    blocks = ["## " + part for index, part in enumerate(parts) if index > 0]
    items: list[dict[str, Any]] = []
    for block in blocks:
        title_match = re.search(r"^##\s+(.+)$", block, re.MULTILINE)
        detail = read_field(block, "detail")
        items.append(
            {
                "title": unescape_news_text(title_match.group(1).strip() if title_match else "无标题"),
                "source": unescape_news_text(read_field(block, "source")),
                "date": read_field(block, "date") or day,
                "category": parse_categories(read_field(block, "category")),
                "url": read_field(block, "url"),
                "summary": unescape_news_text(read_field(block, "summary")),
                "detail": [
                    unescape_news_text(paragraph.strip())
                    for paragraph in re.split(r"\n\s*\n", detail)
                    if paragraph.strip()
                ],
            }
        )
    return day, items


def load_articles(news_dir: pathlib.Path) -> tuple[list[str], dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]]:
    files = sorted(news_dir.glob("*.md"), key=lambda path: path.name)
    days: list[str] = []
    articles_by_day: dict[str, list[dict[str, Any]]] = {}
    article_lookup: dict[str, dict[str, Any]] = {}
    for path in files:
        match = re.search(r"(\d{4}-\d{2}-\d{2})", path.name)
        fallback_day = match.group(1) if match else "1970-01-01"
        parsed_day, items = parse_news_markdown(path.read_text(encoding="utf-8"), fallback_day)
        normalized_items: list[dict[str, Any]] = []
        for index, item in enumerate(items):
            article = {
                "article_id": f"{parsed_day}-{index}",
                "day": parsed_day,
                "title": item["title"],
                "source": item["source"],
                "date": item["date"] or parsed_day,
                "category": parse_categories(item["category"]),
                "url": item["url"],
                "summary": item["summary"],
                "detail": item["detail"],
            }
            normalized_items.append(article)
            article_lookup[article["article_id"]] = article
        days.append(parsed_day)
        articles_by_day[parsed_day] = normalized_items
    return days, articles_by_day, article_lookup


def is_chinese_token(token: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", token))


def should_keep_token(token: str) -> bool:
    cleaned = trim_token(token)
    lower = normalize_compare(cleaned)
    if not cleaned or lower in NOISE_WORDS:
        return False
    if is_chinese_token(cleaned):
        return 2 <= len(cleaned) <= 8 and cleaned not in ZH_STOP_WORDS
    return len(cleaned) >= 2 and lower not in EN_STOP_WORDS


def collect_entity_candidates(text: str) -> list[str]:
    source = normalize_text(text)
    patterns = [
        r"\b[A-Z][A-Za-z0-9.+-]*(?:\s+[A-Z][A-Za-z0-9.+-]*){0,3}\b",
        r"\b(?:GPT-?\d+(?:\.\d+)?|Claude(?:\s+\w+)?|Gemini(?:\s+\w+)?|Llama(?:\s*\d+(?:\.\d+)?)?|Qwen(?:\s*\d+(?:\.\d+)?)?|DeepSeek(?:\s+\w+)?|Mistral(?:\s+\w+)?|Voxtral(?:\s+\w+)?|Seedance(?:\s+\w+)?|Hivemind|LiteLLM|CapCut|WhatsApp|Wikipedia|TechCrunch|OpenAI|Anthropic|NVIDIA|Meta|Microsoft|Cohere|Shield AI|Conntour)\b",
        r"[\u4e00-\u9fff]{2,8}",
    ]
    candidates: list[str] = []
    seen: set[str] = set()
    for pattern in patterns:
        for match in re.findall(pattern, source):
            cleaned = trim_token(match)
            key = normalize_compare(cleaned)
            if not should_keep_token(cleaned) or key in seen:
                continue
            seen.add(key)
            candidates.append(cleaned)
    return candidates


def infer_entity_type(name: str, article: dict[str, Any]) -> str:
    lower = normalize_compare(name)
    categories = parse_categories(article.get("category", []))
    if "论文" in categories and lower == normalize_compare(article.get("title", "")):
        return "paper"
    for hint in ENTITY_HINTS["model"]:
        if hint in lower:
            return "tool" if re.search(r"tool|stack|framework|engine|vault|litellm", lower) else "model"
    for label in ("hardware", "benchmark", "policy", "product", "tool", "company", "organization"):
        if any(hint in lower for hint in ENTITY_HINTS[label]):
            return label
    if re.fullmatch(r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2}", name):
        return "person"
    if "论文" in categories and len(name) > 24:
        return "paper"
    return "topic" if is_chinese_token(name) else "organization"


def extract_metrics(article: dict[str, Any]) -> list[dict[str, str]]:
    text = " ".join([article.get("title", ""), article.get("summary", ""), " ".join(article.get("detail", []))])
    patterns = [
        ("money", r"(?:\$|US\$)?\d+(?:\.\d+)?\s?(?:billion|million|bn|B|M|亿美元|万元|亿元)"),
        ("latency", r"\d+(?:\.\d+)?\s?(?:ms|秒|毫秒)\b"),
        ("ratio", r"\d+(?:\.\d+)?\s?(?:x|倍)\b"),
        ("percentage", r"\d+(?:\.\d+)?\s?%"),
        ("count", r"\d+(?:\.\d+)?\s?(?:languages|种语言|条|路|个|项)\b"),
    ]
    metrics: list[dict[str, str]] = []
    for name, pattern in patterns:
        for match in re.findall(pattern, text, re.IGNORECASE):
            metrics.append({"name": name, "value": trim_token(match)})
    return unique_by(metrics, lambda entry: (entry["name"], entry["value"]))[:6]


def infer_event_types(article: dict[str, Any]) -> list[str]:
    categories = parse_categories(article.get("category", []))
    text = normalize_text(" ".join([article.get("title", ""), article.get("summary", ""), " ".join(article.get("detail", []))]))
    scores: Counter[str] = Counter()
    for event_type, patterns in EVENT_PATTERNS.items():
        for pattern in patterns:
            if re.search(pattern, text, re.IGNORECASE):
                scores[event_type] += 1
    if "论文" in categories:
        scores["research"] += 2
    if "基础设施" in categories:
        scores["infra"] += 2
    if "开源" in categories:
        scores["open_source"] += 2
    if "安全" in categories:
        scores["security"] += 2
    if "观察" in categories:
        scores["trend"] += 2
    if "生态" in categories:
        scores["partnership"] += 1
    if "应用/产业" in categories:
        scores["launch"] += 1
    ranked = [event_type for event_type, _ in sorted(scores.items(), key=lambda item: (-item[1], item[0]))]
    return ranked[:2] or ["launch"]


def build_why_it_matters(article: dict[str, Any], event_types: list[str], entities: list[dict[str, Any]]) -> str:
    if article.get("summary"):
        return article["summary"]
    lead = entities[0]["name"] if entities else article.get("source") or "该信号"
    event_type = event_types[0] if event_types else "launch"
    templates = {
        "funding": f"{lead} 相关融资/估值信号说明资本仍在集中押注该方向。",
        "acquisition": f"{lead} 的并购动作意味着产业链整合还在继续。",
        "partnership": f"{lead} 的合作信号说明生态互联仍是落地重点。",
        "open_source": f"{lead} 的开源动作会继续放大生态扩散速度。",
        "research": f"{lead} 相关研究结果值得继续跟踪其工程化落地。",
        "benchmark": f"{lead} 的基准变化反映能力或评测标准正在移动。",
        "policy": f"{lead} 的政策与合规变化会直接影响后续部署节奏。",
        "security": f"{lead} 的安全风险提示该方向仍有治理压力。",
        "infra": f"{lead} 的基础设施信号会影响后续成本与性能拐点。",
        "trend": f"{lead} 的连续出现说明它已经形成值得跟踪的趋势线索。",
        "launch": f"{lead} 的发布/上线信号说明产品化推进仍在加速。",
    }
    return templates.get(event_type, templates["launch"])


def build_rule_signal_record(article: dict[str, Any]) -> dict[str, Any]:
    score_map: dict[str, dict[str, Any]] = {}

    def add_entity(name: str, weight: float) -> None:
        cleaned = trim_token(name)
        key = normalize_compare(cleaned)
        if not cleaned or not should_keep_token(cleaned) or key in NOISE_WORDS:
            return
        current = score_map.get(key, {"name": cleaned, "score": 0.0, "aliases": {cleaned}, "evidence": {cleaned}})
        current["score"] += weight
        current["aliases"].add(cleaned)
        current["evidence"].add(cleaned)
        score_map[key] = current

    title_summary = normalize_text(" ".join([article.get("title", ""), article.get("summary", "")]))
    body = normalize_text(" ".join(article.get("detail", [])))
    for candidate in collect_entity_candidates(title_summary):
        add_entity(candidate, 3.2)
    for candidate in collect_entity_candidates(body)[:24]:
        add_entity(candidate, 1.1)
    if "论文" in parse_categories(article.get("category", [])):
        add_entity(article.get("title", ""), 4.5)

    entities = []
    for entry in sorted(score_map.values(), key=lambda item: (-item["score"], item["name"]))[:8]:
        entity_type = infer_entity_type(entry["name"], article)
        entities.append(
            {
                "entity_id": "entity:" + slugify(f"{entity_type}-{entry['name']}"),
                "name": entry["name"],
                "canonical_name": entry["name"],
                "type": entity_type if entity_type in ENTITY_TYPES else "topic",
                "aliases": sorted(entry["aliases"]),
                "confidence": min(0.96, 0.42 + entry["score"] * 0.08),
                "evidence": sorted(entry["evidence"])[:3],
                "provenance": "rule",
            }
        )

    event_types = infer_event_types(article)
    primary_entity = entities[0] if entities else None
    events = []
    for event_type in event_types:
        seed = primary_entity["entity_id"] if primary_entity else article["article_id"]
        events.append(
            {
                "event_id": "event:" + slugify(f"{event_type}-{seed}"),
                "event_type": event_type,
                "label": article.get("title", ""),
                "summary": article.get("summary") or article.get("title", ""),
                "participants": [
                    {
                        "entity_id": entity["entity_id"],
                        "name": entity["name"],
                        "type": entity["type"],
                        "role": "subject" if index == 0 else "participant",
                    }
                    for index, entity in enumerate(entities[:4])
                ],
                "evidence": [article.get("summary") or article.get("title", "")],
            }
        )

    relations = []
    if len(entities) >= 2 and events:
        main_event_type = events[0]["event_type"]
        for entity in entities[1:4]:
            relations.append(
                {
                    "relation_id": "relation:" + stable_hash(f"{article['article_id']}:{entities[0]['entity_id']}:{entity['entity_id']}:{main_event_type}"),
                    "source_entity_id": entities[0]["entity_id"],
                    "target_entity_id": entity["entity_id"],
                    "source_name": entities[0]["name"],
                    "target_name": entity["name"],
                    "relation_type": main_event_type,
                    "weight": 1,
                    "evidence": [article.get("summary") or article.get("title", "")],
                }
            )

    return {
        "article_id": article["article_id"],
        "title": article.get("title", ""),
        "source": article.get("source", ""),
        "date": article.get("date", article.get("day", "")),
        "category": parse_categories(article.get("category", [])),
        "url": article.get("url", ""),
        "summary": article.get("summary", ""),
        "why_it_matters": build_why_it_matters(article, event_types, entities),
        "entities": entities,
        "events": events,
        "relations": relations,
        "metrics": extract_metrics(article),
        "fallback": {
            "used_rule_fallback": True,
            "rule_entities": [entry["name"] for entry in entities],
            "rule_event_types": list(event_types),
        },
    }


def normalize_type(value: str, allowed: list[str], fallback: str) -> str:
    candidate = normalize_compare(value).replace(" ", "_")
    return candidate if candidate in allowed else fallback


def normalize_relation_type(value: str) -> str:
    """词表外但形如 snake_case 的类型原样保留（审计会扣分），乱码才归为 related_to。"""
    candidate = normalize_compare(value).replace(" ", "_")
    return candidate if re.fullmatch(r"[a-z][a-z_]{1,39}", candidate) else "related_to"


def build_entity_lookup(entities: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for entity in entities:
        lookup[entity["entity_id"]] = entity
        lookup[normalize_compare(entity["name"])] = entity
        lookup[f"{entity.get('type', 'topic')}:{normalize_compare(entity['name'])}"] = entity
        for alias in entity.get("aliases", []):
            lookup[normalize_compare(alias)] = entity
    return lookup


def merge_signal_record_with_llm(rule_record: dict[str, Any], llm_article: dict[str, Any] | None) -> dict[str, Any]:
    if not llm_article:
        return rule_record
    merged = json.loads(json.dumps(rule_record))
    entity_lookup = build_entity_lookup(merged.get("entities", []))

    def upsert_entity(raw_entity: dict[str, Any]) -> dict[str, Any] | None:
        name = trim_token(raw_entity.get("name"))
        if not name:
            return None
        entity_type = normalize_type(raw_entity.get("type") or infer_entity_type(name, rule_record), ENTITY_TYPES, "topic")
        key = f"{entity_type}:{normalize_compare(name)}"
        entity = entity_lookup.get(key)
        if entity is None:
            entity = {
                "entity_id": raw_entity.get("entity_id") or ("entity:" + slugify(f"{entity_type}-{name}")),
                "name": name,
                "canonical_name": raw_entity.get("canonical_name") or name,
                "type": entity_type,
                "aliases": [],
                "confidence": 0.76,
                "evidence": [],
                "provenance": "llm",
            }
        entity["aliases"] = unique(entity.get("aliases", []) + raw_entity.get("aliases", []) + [name])
        entity["evidence"] = unique(entity.get("evidence", []) + raw_entity.get("evidence", []))
        entity["confidence"] = max(float(entity.get("confidence", 0) or 0), float(raw_entity.get("confidence", 0.8) or 0.8))
        entity["provenance"] = "merged" if entity.get("provenance") == "rule" else entity.get("provenance", "llm")
        entity_lookup[key] = entity
        entity_lookup[normalize_compare(name)] = entity
        for alias in entity.get("aliases", []):
            entity_lookup[normalize_compare(alias)] = entity
        return entity

    for raw_entity in llm_article.get("entities", []):
        upsert_entity(raw_entity)

    merged["entities"] = unique_by(
        [entry for entry in entity_lookup.values() if isinstance(entry, dict) and entry.get("entity_id")],
        lambda entry: f"{entry.get('type', 'topic')}:{normalize_compare(entry.get('name', ''))}",
    )

    lookup = build_entity_lookup(merged["entities"])
    events = []
    for index, event in enumerate(llm_article.get("events", [])):
        event_type = normalize_type(event.get("type") or event.get("event_type"), EVENT_TYPES, "launch")
        participants = []
        for participant in event.get("participants", []):
            entity = lookup.get(normalize_compare(participant.get("name", ""))) or upsert_entity(participant)
            if not entity:
                continue
            participants.append(
                {
                    "entity_id": entity["entity_id"],
                    "name": entity["name"],
                    "type": entity["type"],
                    "role": participant.get("role", "participant"),
                }
            )
        if not participants:
            participants = [
                {
                    "entity_id": entity["entity_id"],
                    "name": entity["name"],
                    "type": entity["type"],
                    "role": "subject" if entity_index == 0 else "participant",
                }
                for entity_index, entity in enumerate(merged["entities"][:3])
            ]
        events.append(
            {
                "event_id": event.get("event_id") or ("event:" + slugify(f"{event_type}-{participants[0]['entity_id'] if participants else merged['article_id']}-{index}")),
                "event_type": event_type,
                "label": trim_token(event.get("label")) or merged.get("title", ""),
                "summary": trim_token(event.get("summary")) or merged.get("summary") or merged.get("title", ""),
                "participants": participants,
                "evidence": unique(event.get("evidence", [])),
            }
        )

    relations = []
    for index, relation in enumerate(llm_article.get("relations", [])):
        source_entity = lookup.get(normalize_compare(relation.get("source") or relation.get("source_name") or ""))
        target_entity = lookup.get(normalize_compare(relation.get("target") or relation.get("target_name") or ""))
        if not source_entity or not target_entity:
            continue
        relations.append(
            {
                "relation_id": relation.get("relation_id") or ("relation:" + stable_hash(f"{merged['article_id']}:{source_entity['entity_id']}:{target_entity['entity_id']}:{index}")),
                "source_entity_id": source_entity["entity_id"],
                "target_entity_id": target_entity["entity_id"],
                "source_name": source_entity["name"],
                "target_name": target_entity["name"],
                "relation_type": normalize_relation_type(relation.get("type") or relation.get("relation_type")),
                "weight": float(relation.get("weight", 1) or 1),
                "evidence": unique(relation.get("evidence", [])),
            }
        )

    if events:
        merged["events"] = events
    if relations:
        merged["relations"] = relations
    merged["metrics"] = unique_by(list(merged.get("metrics", [])) + list(llm_article.get("metrics", [])), lambda metric: f"{metric.get('name')}:{metric.get('value')}")
    merged["why_it_matters"] = trim_token(llm_article.get("why_it_matters")) or merged.get("why_it_matters", "")
    merged["fallback"]["used_rule_fallback"] = not bool(llm_article.get("entities"))
    return merged


def normalize_llm_kg_payload(payload: Any) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    if payload is None:
        return lookup
    if isinstance(payload, list):
        for article in payload:
            if isinstance(article, dict) and article.get("article_id"):
                lookup[article["article_id"]] = article
        return lookup
    if isinstance(payload, dict):
        for key in ("articles", "signal_records"):
            entries = payload.get(key)
            if isinstance(entries, list):
                for article in entries:
                    if isinstance(article, dict) and article.get("article_id"):
                        lookup[article["article_id"]] = article
    return lookup


def build_signal_records(articles: list[dict[str, Any]], llm_payload: Any = None) -> list[dict[str, Any]]:
    llm_lookup = normalize_llm_kg_payload(llm_payload)
    return [merge_signal_record_with_llm(build_rule_signal_record(article), llm_lookup.get(article["article_id"])) for article in articles]


def select_window(days: list[str], end_day: str, window_days: int) -> list[str]:
    end_date = parse_date(end_day)
    start_date = end_date - dt.timedelta(days=window_days - 1)
    return [day for day in days if start_date <= parse_date(day) <= end_date]


def flatten_records(kg_payloads: dict[str, dict[str, Any]], days: list[str]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for day in days:
        payload = kg_payloads.get(day)
        if payload:
            records.extend(payload.get("signal_records", []))
    return records


def load_day_override(day: str, override_dir: pathlib.Path | None, override_path: pathlib.Path | None) -> Any:
    if override_path and override_path.exists():
        return read_json_lenient(override_path)
    if override_dir:
        day_path = override_dir / f"{day}.json"
        if day_path.exists():
            return read_json_lenient(day_path)
    return None


def summarize_record_window(records: list[dict[str, Any]]) -> dict[str, Any]:
    entity_counts: Counter[str] = Counter()
    event_counts: Counter[str] = Counter()
    category_counts: Counter[str] = Counter()
    article_ids: list[str] = []
    for record in records:
        article_ids.append(record["article_id"])
        category_counts.update(record.get("category", []))
        for entity in record.get("entities", []):
            entity_counts[entity.get("name", "")] += 1
        for event in record.get("events", []):
            event_counts[event.get("event_type", "")] += 1
    return {
        "core_entities": [name for name, _ in entity_counts.most_common(6) if name],
        "event_types": [name for name, _ in event_counts.most_common(4) if name],
        "categories": [name for name, _ in category_counts.most_common(4) if name],
        "article_ids": article_ids,
    }


ARXIV_ID_RE = re.compile(r"(?:arxiv\.org/(?:abs|pdf|html)/|papers\.cool/arxiv/|huggingface\.co/papers/)(\d{4}\.\d{4,5})", re.IGNORECASE)
_KIMI_CACHE: dict[str, list[tuple[str, str]]] = {}


def extract_arxiv_id(url: str) -> str:
    match = ARXIV_ID_RE.search(str(url or ""))
    return match.group(1) if match else ""


def article_is_paper(article: dict[str, Any]) -> bool:
    return "论文" in parse_categories(article.get("category", [])) or bool(extract_arxiv_id(article.get("url", "")))


def read_kimi_faq(root: pathlib.Path, arxiv_id: str) -> list[tuple[str, str]]:
    """papers.cool 的 Kimi FAQ 缓存 -> [(问题, 纯文本回答)]，没有缓存时返回空列表。"""
    if not arxiv_id:
        return []
    if arxiv_id in _KIMI_CACHE:
        return _KIMI_CACHE[arxiv_id]
    path = root / "kimi" / f"{arxiv_id}.html"
    pairs: list[tuple[str, str]] = []
    if path.exists():
        raw = path.read_text(encoding="utf-8", errors="ignore")
        for match in re.finditer(r'<p class="faq-q">(.*?)</p>\s*<div class="faq-a">(.*?)</div>', raw, re.DOTALL):
            question = re.sub(r"<[^>]+>", " ", match.group(1))
            answer = re.sub(r"<[^>]+>", " ", match.group(2))
            question = re.sub(r"\s+", " ", html.unescape(question)).strip()
            answer = re.sub(r"\s+", " ", html.unescape(answer)).strip()
            if answer:
                pairs.append((question, answer))
    _KIMI_CACHE[arxiv_id] = pairs
    return pairs


def kimi_brief(root: pathlib.Path, article: dict[str, Any], limit: int = 260) -> str:
    """论文要解决的问题 + 方法概要，用于主题匹配和给 LLM 的上下文。"""
    pairs = read_kimi_faq(root, extract_arxiv_id(article.get("url", "")))
    picked = [answer for question, answer in pairs if re.search(r"Q1|Q3|试图解决|如何解决", question)][:2]
    return " ".join(answer[:limit] for answer in picked)


def default_override_dir(root: pathlib.Path, explicit: pathlib.Path | None, name: str) -> pathlib.Path | None:
    if explicit:
        return explicit
    candidate = root / name
    return candidate if candidate.is_dir() else None


def build_kg_artifacts(
    root: pathlib.Path,
    *,
    days_filter: set[str] | None = None,
    window_days: int = 30,
    kg_llm_dir: pathlib.Path | None = None,
    kg_llm_input: pathlib.Path | None = None,
    loaded: tuple[list[str], dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]] | None = None,
) -> dict[str, dict[str, Any]]:
    """每天一份结构化 KG（文章 + 规则/LLM 合并后的信号记录）。线索与知识簇由各自的模块构建。"""
    kg_dir = root / "kg"
    days, articles_by_day, _ = loaded or load_articles(root / "news")
    kg_llm_dir = default_override_dir(root, kg_llm_dir, "kg_llm")
    all_payloads: dict[str, dict[str, Any]] = {}
    texts: list[str] = []
    for day in days:
        llm_payload = load_day_override(day, kg_llm_dir, kg_llm_input if days_filter and day in days_filter else None)
        payload = {
            "date": day,
            "articles": [
                {
                    "article_id": article["article_id"],
                    "title": article["title"],
                    "source": article["source"],
                    "date": article["date"],
                    "category": article["category"],
                    "summary": article["summary"],
                    "url": article["url"],
                }
                for article in articles_by_day.get(day, [])
            ],
            "signal_records": build_signal_records(articles_by_day.get(day, []), llm_payload),
        }
        all_payloads[day] = payload
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        texts.append(text)
        if not days_filter or day in days_filter:
            write_text_if_changed(kg_dir / f"{day}.json", text)

    files = [f"{day}.json" for day in sorted(all_payloads, reverse=True)]
    write_manifest(kg_dir / "manifest.js", "KG_MANIFEST", {"version": content_version(*texts), "files": files})
    return all_payloads


def build_recent_memory_snapshot(
    kg_payloads: dict[str, dict[str, Any]],
    reports: dict[str, dict[str, Any]],
    end_day: str,
    window_days: int,
    *,
    knowledge_map: dict[str, Any] | None = None,
    topic_payloads: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    days = sorted(kg_payloads)
    window_day_list = select_window(days, end_day, window_days)
    start_date = window_day_list[0] if window_day_list else ""
    signals = []
    for record in flatten_records(kg_payloads, window_day_list):
        signals.append(
            {
                "article_id": record["article_id"],
                "date": record.get("date", ""),
                "title": record.get("title", ""),
                "category": record.get("category", []),
                "why_it_matters": record.get("why_it_matters", ""),
                "entities": [entity.get("name", "") for entity in record.get("entities", [])][:8],
                "events": [event.get("label", "") for event in record.get("events", [])][:4],
            }
        )
    topic_updates = []
    for topic_id, payload in (topic_payloads or {}).items():
        recent_ids = [item["article_id"] for item in payload.get("items", []) if item.get("date", "") >= start_date]
        if recent_ids:
            topic_updates.append({"topic_id": topic_id, "title": payload.get("topic", {}).get("title", ""), "article_ids": recent_ids})
    report_refs = [
        {
            "date": day,
            "headline": report.get("overview", {}).get("headline", ""),
            "themes": [theme.get("title", "") for theme in report.get("themes", [])],
        }
        for day, report in sorted(reports.items())
        if start_date <= day <= end_day
    ]
    clusters = [
        {"cluster_id": cluster.get("cluster_id"), "name": cluster.get("name"), "article_ids": cluster.get("article_ids", [])}
        for cluster in (knowledge_map or {}).get("clusters", [])
    ]
    return {
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "window_days": window_days,
        "start_date": start_date,
        "end_date": window_day_list[-1] if window_day_list else "",
        "signals": signals,
        "topic_updates": topic_updates,
        "knowledge_map": {"map_date": (knowledge_map or {}).get("map_date", ""), "clusters": clusters},
        "report_refs": report_refs,
    }


def build_archive_memory_snapshot(
    kg_payloads: dict[str, dict[str, Any]],
    end_day: str,
    window_days: int,
    reports: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    end_date = parse_date(end_day)
    recent_start = end_date - dt.timedelta(days=window_days - 1)
    old_days = [day for day in sorted(kg_payloads) if parse_date(day) < recent_start]
    grouped: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for day in old_days:
        iso_year, iso_week, _ = parse_date(day).isocalendar()
        grouped[f"{iso_year}-W{iso_week:02d}"].extend(kg_payloads.get(day, {}).get("signal_records", []))
    headlines: dict[str, str] = {}
    for day, report in (reports or {}).items():
        iso_year, iso_week, _ = parse_date(day).isocalendar()
        headlines[f"{iso_year}-W{iso_week:02d}"] = report.get("overview", {}).get("headline", "")
    periods = []
    for period_id in sorted(grouped):
        records = grouped[period_id]
        if not records:
            continue
        dates = sorted(record.get("date", "") for record in records if record.get("date"))
        summary_stats = summarize_record_window(records)
        core_entities = summary_stats["core_entities"][:4]
        event_types = summary_stats["event_types"][:3]
        periods.append(
            {
                "period_id": period_id,
                "period_type": "week",
                "start_date": dates[0] if dates else "",
                "end_date": dates[-1] if dates else "",
                "summary": headlines.get(period_id) or f"{dates[0]} 至 {dates[-1]} 共 {len(records)} 条新闻；高频主体：{'、'.join(core_entities) or '暂无'}。",
                "core_entities": core_entities,
                "event_types": event_types,
                "representative_article_ids": unique(summary_stats["article_ids"])[:5],
            }
        )
    return {"periods": periods}


def refresh_memory(
    root: pathlib.Path,
    *,
    end_day: str | None = None,
    kg_payloads: dict[str, dict[str, Any]] | None = None,
    reports: dict[str, dict[str, Any]] | None = None,
    knowledge_map: dict[str, Any] | None = None,
    topic_payloads: dict[str, dict[str, Any]] | None = None,
    window_days: int = 30,
) -> dict[str, Any]:
    memory_dir = root / "memory"
    if kg_payloads is None:
        kg_payloads = {path.stem: safe_read_json(path) for path in (root / "kg").glob("*.json")}
    if reports is None:
        reports = {path.stem: safe_read_json(path) for path in (root / "insights" / "weekly").glob("*.json")}
    if knowledge_map is None:
        knowledge_map = safe_read_json(root / "insights" / "knowledge-map.json") or {}
    if topic_payloads is None:
        topic_payloads = {}
        for path in (root / "clues").glob("*.json"):
            payload = read_json_lenient(path)
            if isinstance(payload, dict) and payload.get("topic"):
                topic_payloads[path.stem] = payload
    if not kg_payloads:
        recent = {"updated_at": "", "window_days": window_days, "start_date": "", "end_date": "", "signals": [], "topic_updates": [], "knowledge_map": {}, "report_refs": []}
        archive: dict[str, Any] = {"periods": []}
    else:
        target_day = end_day or max(kg_payloads)
        recent = build_recent_memory_snapshot(kg_payloads, reports, target_day, window_days, knowledge_map=knowledge_map, topic_payloads=topic_payloads)
        archive = build_archive_memory_snapshot(kg_payloads, target_day, window_days, reports)
    dump_json(memory_dir / "recent.json", recent)
    dump_json_if_changed(memory_dir / "archive.json", archive)
    return {"recent": recent, "archive": archive}


def rebuild_static_outputs(
    root: pathlib.Path,
    *,
    window_days: int = 30,
    kg_llm_dir: pathlib.Path | None = None,
    insight_input_dir: pathlib.Path | None = None,
) -> dict[str, Any]:
    """全站静态产物：日 KG → 技术主题线索树 → 知识簇地图 → 周报 → 记忆。全部确定性，不调用 LLM。"""
    import clue_topics
    import knowledge_map as knowledge_map_module
    import weekly_insights

    loaded = load_articles(root / "news")
    _, articles_by_day, article_lookup = loaded
    kg_llm_dir = default_override_dir(root, kg_llm_dir, "kg_llm")
    insight_input_dir = default_override_dir(root, insight_input_dir, "insight_llm")
    kg_payloads = build_kg_artifacts(root, window_days=window_days, kg_llm_dir=kg_llm_dir, loaded=loaded)
    topic_payloads = clue_topics.build_clue_artifacts(root, article_lookup=article_lookup)
    knowledge_map = knowledge_map_module.build_knowledge_map(
        root,
        articles_by_day=articles_by_day,
        article_lookup=article_lookup,
        kg_llm_dir=kg_llm_dir,
        insight_dir=insight_input_dir,
        topic_payloads=topic_payloads,
    )
    reports = weekly_insights.build_insight_artifacts(
        root,
        article_lookup=article_lookup,
        insight_dir=insight_input_dir,
        map_payload=knowledge_map,
    )
    memory_payloads = refresh_memory(
        root,
        kg_payloads=kg_payloads,
        reports=reports,
        knowledge_map=knowledge_map,
        topic_payloads=topic_payloads,
        window_days=window_days,
    )
    return {
        "kg_payloads": kg_payloads,
        "clue_topics": topic_payloads,
        "knowledge_map": knowledge_map,
        "insight_reports": reports,
        "memory": memory_payloads,
    }


def prompt_article_block(articles: list[dict[str, Any]]) -> str:
    payload = {
        "articles": [
            {
                "article_id": article["article_id"],
                "title": article["title"],
                "source": article["source"],
                "date": article["date"],
                "category": article["category"],
                "url": article["url"],
                "summary": article["summary"],
                "detail": article["detail"],
            }
            for article in articles
        ]
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def read_kg_quality_log(root: pathlib.Path, limit: int = 5) -> list[dict[str, Any]]:
    log_path = root / "kg_llm" / "quality-log.jsonl"
    if not log_path.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries[-limit:]


def render_kg_quality_feedback(root: pathlib.Path, day: str) -> str:
    """把最近一次审计结果回灌给抽取代理，让今天不再犯昨天的错。"""
    history = [entry for entry in read_kg_quality_log(root) if entry.get("date") != day]
    if not history:
        return "（暂无历史审计记录，按模板要求全力抽取。）"
    latest = history[-1]
    lines = [
        f"上一次审计（{latest.get('date')}）得分 {latest.get('score')} / 100，"
        f"{'已达标' if latest.get('passed') else '未达标'}。"
    ]
    stats = latest.get("stats") or {}
    if stats:
        lines.append(
            f"当时每篇关系 {stats.get('relations_per_article')} 条、每篇事件 {stats.get('events_per_article')} 个、"
            f"孤立实体 {stats.get('orphan_entity_ratio')}、证据可验证率 {stats.get('evidence_verified_ratio')}。"
        )
    fixes = latest.get("fixes") or []
    if fixes:
        lines.append("必须在本次抽取中修掉的问题：")
        lines.extend(f"- {fix}" for fix in fixes[:8])
    if len(history) > 1:
        trend = "、".join(f"{entry.get('date')}:{entry.get('score')}" for entry in history)
        lines.append(f"近期得分趋势：{trend}（本次目标：不低于历史最高分）")
    return "\n".join(lines)


def render_kg_prompt(root: pathlib.Path, day: str) -> str:
    _, articles_by_day, _ = load_articles(root / "news")
    if day not in articles_by_day:
        raise FileNotFoundError(f"news day not found: {day}")
    template = read_template(root / "prompts", KG_TEMPLATE_NAME) or "{{ARTICLE_BLOCK}}"
    lessons = read_template(root / "prompts", KG_LESSONS_NAME).strip()
    return render_template(
        template,
        {
            "DATE": day,
            "ARTICLE_BLOCK": prompt_article_block(articles_by_day[day]),
            "LESSONS": lessons or "（尚未积累经验条目。）",
            "QUALITY_FEEDBACK": render_kg_quality_feedback(root, day),
        },
    )


def render_kg_review_prompt(
    root: pathlib.Path,
    day: str,
    *,
    round_no: int,
    output_path: str,
    audit_report: str,
    kg_llm_dir: pathlib.Path | None = None,
) -> str:
    _, articles_by_day, _ = load_articles(root / "news")
    if day not in articles_by_day:
        raise FileNotFoundError(f"news day not found: {day}")
    payload_path = (kg_llm_dir or (root / "kg_llm")) / f"{day}.json"
    if not payload_path.exists():
        raise FileNotFoundError(f"kg_llm payload not found: {payload_path}")
    template = read_template(root / "prompts", KG_REVIEW_TEMPLATE_NAME) or "{{EXTRACTION_JSON}}"
    return render_template(
        template,
        {
            "DATE": day,
            "ROUND": str(round_no),
            "OUTPUT_PATH": output_path,
            "AUDIT_REPORT": audit_report.strip() or "（无审计结果）",
            "EXTRACTION_JSON": payload_path.read_text(encoding="utf-8"),
            "ARTICLE_BLOCK": prompt_article_block(articles_by_day[day]),
        },
    )


LESSON_DATE_RE = re.compile(r"^-\s*\[(\d{4}-\d{2}-\d{2})\]")


def split_markdown_section(text: str, heading: str) -> tuple[str, list[str], list[str]]:
    """把文档拆成 heading 之前、该小节正文行、之后的其余行。"""
    if heading not in text:
        raise ValueError(f"lessons file missing section: {heading}")
    head, _, tail = text.partition(heading)
    lines = tail.split("\n")
    body_end = len(lines)
    for index, line in enumerate(lines):
        if index > 0 and line.startswith("## "):
            body_end = index
            break
    return head, lines[1:body_end], lines[body_end:]


def lesson_fingerprint(entry: str) -> str:
    stripped = re.sub(r"^-\s*(\[\d{4}-\d{2}-\d{2}\])?\s*", "", entry)
    stripped = re.sub(r"（触发原因：.*?）", "", stripped)
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", stripped.lower())


def archive_kg_lessons(root: pathlib.Path, entries: list[str], day: str) -> None:
    if not entries:
        return
    path = root / "prompts" / KG_LESSONS_ARCHIVE_NAME
    if path.exists():
        text = path.read_text(encoding="utf-8").rstrip() + "\n"
    else:
        text = (
            "# KG 抽取经验归档\n\n"
            "从 kg-lessons.md 移出的旧经验（超过保留天数或超出条数上限）。不会注入抽取 prompt。\n"
            "反复出现、长期有效的条目应归并进 kg-extract.md 的「长期规则」小节。\n"
        )
    known = {lesson_fingerprint(line) for line in text.split("\n") if line.startswith("- ")}
    fresh = [entry for entry in entries if lesson_fingerprint(entry) not in known]
    if not fresh:
        return
    text += f"\n## 归档于 {day}\n\n" + "\n".join(fresh) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def merge_kg_lessons(root: pathlib.Path, lessons: list[str], day: str) -> dict[str, Any]:
    """把审稿代理提炼的规则并入近期经验层：去重、只留最近 KG_LESSONS_MAX_AGE_DAYS 天且不超过上限，其余归档。"""
    path = root / "prompts" / KG_LESSONS_NAME
    if not path.exists():
        raise FileNotFoundError(f"lessons file not found: {path}")
    head, body, rest = split_markdown_section(path.read_text(encoding="utf-8"), KG_LESSONS_SECTION)
    existing = [line.strip() for line in body if line.strip().startswith("- ")]

    seen = {lesson_fingerprint(entry) for entry in existing}
    added: list[str] = []
    for lesson in lessons:
        cleaned = " ".join(str(lesson or "").split()).lstrip("- ").strip()
        if not cleaned:
            continue
        entry = f"- [{day}] {cleaned}"
        key = lesson_fingerprint(entry)
        if not key or key in seen:
            continue
        seen.add(key)
        added.append(entry)

    cutoff = (parse_date(day) - dt.timedelta(days=KG_LESSONS_MAX_AGE_DAYS)).isoformat()
    kept: list[str] = []
    archived: list[str] = []
    for entry in existing + added:
        match = LESSON_DATE_RE.match(entry)
        (archived if match and match.group(1) < cutoff else kept).append(entry)
    if len(kept) > KG_LESSONS_LIMIT:
        archived.extend(kept[: len(kept) - KG_LESSONS_LIMIT])
        kept = kept[len(kept) - KG_LESSONS_LIMIT :]
    archive_kg_lessons(root, archived, day)

    while rest and not rest[0].strip():
        rest.pop(0)
    rebuilt = [KG_LESSONS_SECTION, "", *kept, "", *rest]
    path.write_text(head + "\n".join(rebuilt).rstrip() + "\n", encoding="utf-8", newline="\n")
    return {"added": len(added), "dropped": len(archived), "total": len(kept)}


def parse_alias_cell(cell: str) -> list[str]:
    cell = cell.strip()
    if not cell or cell in {"—", "-", "无"}:
        return []
    return [part.strip() for part in re.split(r"[、,，/]", cell) if part.strip()]


def read_canonical_table(root: pathlib.Path) -> list[dict[str, Any]]:
    path = root / "prompts" / KG_LESSONS_NAME
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    if KG_CANONICAL_SECTION not in text:
        return []
    _, body, _ = split_markdown_section(text, KG_CANONICAL_SECTION)
    rows: list[dict[str, Any]] = []
    for line in body:
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not line.strip().startswith("|") or len(cells) < 3 or cells[0] in {"规范名", ""} or set(cells[0]) <= {"-", " "}:
            continue
        rows.append({"name": cells[0], "type": cells[1], "aliases": parse_alias_cell(cells[2])})
    return rows


def render_canonical_section(rows: list[dict[str, Any]]) -> list[str]:
    lines = [
        KG_CANONICAL_SECTION,
        "",
        "跨文章连通依赖拼写完全一致。遇到下列主体一律使用左侧规范名，变体写进 aliases。",
        "本表由 `kg-lessons-update` 根据近 30 天高频实体自动扩充，也可以手工增删。",
        "",
        "| 规范名 | type | 常见变体（写进 aliases） |",
        "| --- | --- | --- |",
    ]
    for row in rows:
        lines.append(f"| {row['name']} | {row['type']} | {'、'.join(row['aliases']) or '—'} |")
    return lines


def safe_canonical_alias(alias: str, name: str) -> bool:
    """只收跨文字的译名（中文 ↔ 拉丁）且不引入新的版本号；同文字的缩写（Opus、Astra、GB200）不收，免得把不同产物并成一个。"""
    alias_cjk = bool(re.search(r"[\u4e00-\u9fff]", alias))
    name_cjk = bool(re.search(r"[\u4e00-\u9fff]", name))
    if alias_cjk == name_cjk and not (alias_cjk and re.search(r"[A-Za-z]", alias)):
        return False
    return set(re.findall(r"\d+(?:\.\d+)?", alias)) <= set(re.findall(r"\d+(?:\.\d+)?", name))


def versioned_variant_of(name: str, rows: list[dict[str, Any]]) -> int | None:
    """「Opus 5.5」与已有的「Claude Opus 5.5」只差一个品牌前缀、版本号一致时视为同一实体（Trainium3 与 Trainium3SR 不算）。"""
    digits = set(re.findall(r"\d+(?:\.\d+)?", name))
    if not digits:
        return None
    lowered = name.lower()
    for index, row in enumerate(rows):
        other = row["name"].lower()
        shorter, longer = sorted((lowered, other), key=len)
        if shorter != longer and longer.endswith(" " + shorter) and digits == set(re.findall(r"\d+(?:\.\d+)?", row["name"])):
            return index
    return None


def update_canonical_table(root: pathlib.Path, day: str, kg_llm_dir: pathlib.Path | None = None) -> dict[str, Any]:
    """按近 30 天 kg_llm 中出现天数最多的实体扩充规范名对照表。只增不删、每次最多新增几行，已有行只补安全的译名别名。"""
    kg_llm_dir = kg_llm_dir or (root / "kg_llm")
    path = root / "prompts" / KG_LESSONS_NAME
    rows = read_canonical_table(root)
    if not path.exists():
        return {"added": [], "total": len(rows)}

    def key_of(value: str) -> str:
        return re.sub(r"[\s\-_·.]+", "", str(value or "").strip().lower())

    end_date = parse_date(day)
    start_date = end_date - dt.timedelta(days=KG_CANONICAL_WINDOW_DAYS - 1)
    names: defaultdict[str, Counter[str]] = defaultdict(Counter)
    types: defaultdict[str, Counter[str]] = defaultdict(Counter)
    days_seen: defaultdict[str, set[str]] = defaultdict(set)
    alias_seen: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for file in sorted(kg_llm_dir.glob("*.json")):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", file.stem) or not (start_date <= parse_date(file.stem) <= end_date):
            continue
        for article in normalize_llm_kg_payload(read_json_lenient(file)).values():
            for entity in article.get("entities", []):
                name = trim_token(entity.get("name"))
                key = key_of(name)
                if not key:
                    continue
                names[key][name] += 1
                types[key][str(entity.get("type") or "")] += 1
                days_seen[key].add(file.stem)
                for alias in entity.get("aliases", []):
                    alias = trim_token(alias)
                    if alias and key_of(alias) != key:
                        alias_seen[key][alias] += 1

    claimed: dict[str, int] = {}
    for index, row in enumerate(rows):
        claimed[key_of(row["name"])] = index
        for alias in row["aliases"]:
            claimed.setdefault(key_of(alias), index)

    for key, index in list(claimed.items()):
        if key not in names or key != key_of(rows[index]["name"]):
            continue
        row = rows[index]
        for alias, count in alias_seen[key].most_common():
            if len(row["aliases"]) >= 5:
                break
            alias_key = key_of(alias)
            if count >= 2 and alias_key not in claimed and alias_key not in names and safe_canonical_alias(alias, row["name"]):
                row["aliases"].append(alias)
                claimed[alias_key] = index

    generic = {"ai", "人工智能", "模型", "大模型", "平台", "产品", "技术", "公司", "llm", "agent", "api", "开源"}
    candidates = []
    for key, display in names.items():
        if key in claimed or key in generic or len(days_seen[key]) < KG_CANONICAL_MIN_DAYS:
            continue
        entity_type, type_count = types[key].most_common(1)[0]
        if entity_type not in KG_CANONICAL_TYPES or type_count / sum(types[key].values()) < KG_CANONICAL_MIN_TYPE_SHARE:
            continue
        candidates.append((len(days_seen[key]), sum(display.values()), key, entity_type))
    candidates.sort(key=lambda item: (-item[0], -item[1], item[2]))

    added: list[str] = []
    for _, _, key, entity_type in candidates:
        if len(rows) >= KG_CANONICAL_MAX_ROWS or len(added) >= KG_CANONICAL_MAX_NEW_PER_RUN:
            break
        if key in claimed:
            continue
        name = names[key].most_common(1)[0][0]
        variant_of = versioned_variant_of(name, rows)
        if variant_of is not None:
            if len(rows[variant_of]["aliases"]) < 5:
                rows[variant_of]["aliases"].append(name)
            claimed[key] = variant_of
            continue
        aliases = []
        for alias, _ in (names[key] + alias_seen[key]).most_common():
            alias_key = key_of(alias)
            if alias != name and alias_key not in claimed and alias not in aliases and safe_canonical_alias(alias, name):
                aliases.append(alias)
            if len(aliases) >= 4:
                break
        rows.append({"name": name, "type": entity_type, "aliases": aliases})
        claimed[key] = len(rows) - 1
        for alias in aliases:
            claimed.setdefault(key_of(alias), len(rows) - 1)
        added.append(name)

    text = path.read_text(encoding="utf-8")
    head, _, rest = split_markdown_section(text, KG_CANONICAL_SECTION)
    rebuilt = render_canonical_section(rows)
    while rest and not rest[0].strip():
        rest.pop(0)
    new_text = head + "\n".join(rebuilt + ([""] + rest if rest else [])).rstrip() + "\n"
    write_text_if_changed(path, new_text)
    return {"added": added, "total": len(rows)}


def write_text_output(text: str, output: pathlib.Path | None) -> None:
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8", newline="\n")
