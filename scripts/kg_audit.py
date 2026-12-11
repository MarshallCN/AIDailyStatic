"""知识图谱抽取质量审计。

对 `kg_llm/YYYY-MM-DD.json` 打分，给出可执行的改进项，
让每天的抽取质量可度量、可对比、可逐步提升。

`rules` 分项把经验库里能机械判定的教训固化成检查（关系方向、invests_in 对象、
参与者必须是实体、关系词表、规范名等），只扣分不阻断：硬性阻断项仍只有结构崩盘类问题。
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
from collections import Counter, defaultdict
from typing import Any

import static_pipeline

# 每篇文章期望的最低产出，低于此值说明抽取偷懒。
TARGET_RELATIONS_PER_ARTICLE = 2.5
TARGET_EVENTS_PER_ARTICLE = 1.4
MAX_ORPHAN_RATIO = 0.25
EVIDENCE_MATCH_THRESHOLD = 0.55
PASS_SCORE = 85

GENERIC_NAMES = {
    "ai", "a i", "人工智能", "模型", "大模型", "平台", "产品", "技术", "行业", "公司",
    "系统", "服务", "工具", "数据", "用户", "市场", "生态", "研究", "论文", "新闻",
    "llm", "llms", "agent", "agents", "api", "开源", "安全", "基础设施",
}

GENERIC_WHY_PATTERNS = [
    r"值得关注",
    r"值得持续跟踪",
    r"具有重要意义",
    r"产生深远影响",
    r"引发广泛关注",
    r"是一个重要信号",
]

RELATION_VOCAB = set(static_pipeline.RELATION_TYPES)
# 产出类关系：方向必须是「被产出物 -> 产出者」。
PRODUCER_RELATIONS = {"developed_by", "released_by", "authored_by"}
AGENT_TYPES = {"company", "organization", "person"}
ARTIFACT_TYPES = {"model", "product", "paper", "tool", "hardware", "benchmark", "dataset"}
INVESTEE_TYPES = {"company", "organization"}
BRACKET_PAIRS = [("（", "）"), ("(", ")"), ("「", "」"), ("《", "》"), ("“", "”"), ("[", "]"), ("【", "】")]

RULE_PENALTIES = {
    "direction_errors": 2.0,
    "invests_in_errors": 1.5,
    "event_type_relations": 1.5,
    "self_loops": 1.0,
    "participant_missing": 0.75,
    "redundant_producer_pairs": 0.75,
    "duplicate_relations": 0.5,
    "canonical_violations": 0.75,
    "type_conflicts": 0.75,
    "unknown_relation_types": 0.5,
    "unknown_entity_types": 0.5,
    "truncated_evidence": 0.3,
    "unanchored_relation_evidence": 0.3,
}
RULES_MAX = 15.0

RULE_FIXES = {
    "direction_errors": ("产出/归属类关系方向反了", "developed_by/released_by/authored_by 一律写成「被产出物 -> 产出者」（如 `Gemini 3 --developed_by--> Google`）；affiliated_with 写成「人 -> 机构」；founded_by 写成「机构 -> 创始人」。"),
    "invests_in_errors": ("invests_in 指向了非公司对象", "invests_in 只用于出资方 -> 被投公司/机构；向项目、园区、数据中心出资用 funds 或 develops。"),
    "event_type_relations": ("把事件类型当成了关系类型", "launch/research/funding 等是事件类型；发布关系写 released_by，研究产出写 authored_by。"),
    "self_loops": ("关系首尾是同一个实体", "删除自环关系，或把其中一端改成真正的对象。"),
    "participant_missing": ("事件参与者不在本篇实体表中", "事件 participants 里出现的每个主体都必须先进 entities（逐字同名），缺的先补实体。"),
    "redundant_producer_pairs": ("同一对实体同时有 developed_by 和 released_by", "同一产物与产出者之间只保留一条：本次发布用 released_by，否则用 developed_by。"),
    "duplicate_relations": ("重复关系", "同一 source/target/type 只保留一条，证据合并。"),
    "canonical_violations": ("没用规范名", "按 kg-lessons.md「实体规范名对照」使用左侧规范名，变体放进 aliases。"),
    "type_conflicts": ("同名实体在不同文章里类型不一致", "同一主体在当天所有文章里使用同一个 type，否则跨文章无法连通。"),
    "unknown_relation_types": ("关系类型不在词表中", "只用 kg-extract.md 关系词表里的类型；近义词归并到词表（如 supports→uses，evaluates→evaluated_on 反向）。"),
    "unknown_entity_types": ("实体类型不在允许列表中", "实体类型只用 kg-extract.md 列出的类型。"),
    "truncated_evidence": ("证据疑似半句截断（括号/引号不成对）", "evidence 摘完整成句的原文片段，括号与引号要成对。"),
    "unanchored_relation_evidence": ("关系证据没提到关系两端的任何一个实体", "关系 evidence 必须直接支撑这条关系：引用同时（至少）点名关系一端的原文句子。"),
}


def normalize_name(value: str) -> str:
    return re.sub(r"[\s\-_·.]+", "", str(value or "").strip().lower())


def normalize_for_match(value: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(value or "").lower())


def text_tokens(value: str) -> list[str]:
    text = str(value or "").lower()
    latin = re.findall(r"[a-z][a-z0-9.+-]{1,}", text)
    digits = re.findall(r"\d+(?:\.\d+)?", text)
    cjk = re.findall(r"[\u4e00-\u9fff]", text)
    bigrams = ["".join(pair) for pair in zip(cjk, cjk[1:])]
    return latin + digits + bigrams


def evidence_match_ratio(evidence: str, haystack_norm: str, haystack_tokens: set[str]) -> float:
    """证据片段能在原文中被验证的比例，用于发现杜撰。"""
    snippet = str(evidence or "").strip()
    if not snippet:
        return 0.0
    if normalize_for_match(snippet) and normalize_for_match(snippet) in haystack_norm:
        return 1.0
    tokens = text_tokens(snippet)
    if not tokens:
        return 0.0
    hit = sum(1 for token in tokens if token in haystack_tokens)
    return hit / len(tokens)


def article_text(article: dict[str, Any]) -> str:
    return " ".join(
        [
            article.get("title", ""),
            article.get("summary", ""),
            article.get("source", ""),
            " ".join(article.get("detail", [])),
        ]
    )


def relation_endpoints(relation: dict[str, Any]) -> tuple[str, str]:
    source = relation.get("source") or relation.get("source_name") or ""
    target = relation.get("target") or relation.get("target_name") or ""
    return str(source), str(target)


def collect_llm_articles(payload: Any) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    if isinstance(payload, dict):
        entries = payload.get("articles")
    elif isinstance(payload, list):
        entries = payload
    else:
        entries = None
    for entry in entries or []:
        if isinstance(entry, dict) and entry.get("article_id"):
            lookup[str(entry["article_id"])] = entry
    return lookup


def unbalanced_brackets(text: str) -> bool:
    return any(text.count(left) != text.count(right) for left, right in BRACKET_PAIRS)


def load_canonical_aliases(root: pathlib.Path) -> dict[str, str]:
    """规范名对照表里的变体 -> 规范名。变体与规范名本身归一化后相同的不算。"""
    rows = static_pipeline.read_canonical_table(root)
    aliases: dict[str, str] = {}
    for row in rows:
        canonical_key = normalize_name(row["name"])
        for alias in row.get("aliases", []):
            key = normalize_name(alias)
            if key and key != canonical_key:
                aliases.setdefault(key, row["name"])
    return aliases


def audit_day(root: pathlib.Path, day: str, kg_llm_dir: pathlib.Path | None = None) -> dict[str, Any]:
    kg_llm_dir = kg_llm_dir or (root / "kg_llm")
    payload_path = kg_llm_dir / f"{day}.json"
    _, articles_by_day, _ = static_pipeline.load_articles(root / "news")
    articles = articles_by_day.get(day, [])

    if not articles:
        raise FileNotFoundError(f"news day not found: {day}")
    if not payload_path.exists():
        raise FileNotFoundError(f"kg_llm payload not found: {payload_path}")

    llm_articles = collect_llm_articles(json.loads(payload_path.read_text(encoding="utf-8")))
    canonical_aliases = load_canonical_aliases(root)
    entity_types = set(static_pipeline.ENTITY_TYPES)
    event_types = set(static_pipeline.EVENT_TYPES)

    issues: list[str] = []
    fixes: list[str] = []

    missing_articles: list[str] = []
    no_event_articles: list[str] = []
    thin_relation_articles: list[str] = []
    missing_why: list[str] = []
    generic_why: list[str] = []
    unverified_evidence: list[str] = []
    missing_evidence: list[str] = []
    generic_entities: list[str] = []
    duplicate_entities: list[str] = []
    dangling_relations: list[str] = []
    missing_metrics: list[str] = []
    rule_hits: dict[str, list[str]] = {key: [] for key in RULE_PENALTIES}

    entity_total = 0
    event_total = 0
    relation_total = 0
    evidence_total = 0
    evidence_ok = 0
    orphan_total = 0
    relation_types: Counter[str] = Counter()
    entity_day_index: defaultdict[str, set[str]] = defaultdict(set)
    entity_day_types: defaultdict[str, Counter[str]] = defaultdict(Counter)
    entity_display: dict[str, str] = {}
    why_texts: list[str] = []

    for article in articles:
        article_id = article["article_id"]
        record = llm_articles.get(article_id)
        if not record:
            missing_articles.append(article_id)
            continue

        raw_text = article_text(article)
        haystack_norm = normalize_for_match(raw_text)
        haystack_tokens = set(text_tokens(raw_text))

        entities = [e for e in record.get("entities", []) if isinstance(e, dict)]
        events = [e for e in record.get("events", []) if isinstance(e, dict)]
        relations = [r for r in record.get("relations", []) if isinstance(r, dict)]
        metrics = [m for m in record.get("metrics", []) if isinstance(m, dict)]

        entity_total += len(entities)
        event_total += len(events)
        relation_total += len(relations)

        if not events:
            no_event_articles.append(article_id)
        if len(relations) < 2:
            thin_relation_articles.append(f"{article_id}({len(relations)})")

        entity_keys: dict[str, str] = {}
        entity_type_by_key: dict[str, str] = {}
        alias_keys: dict[str, set[str]] = {}
        seen_norm: dict[str, str] = {}
        for entity in entities:
            name = str(entity.get("name") or "").strip()
            key = normalize_name(name)
            if not key:
                continue
            entity_type = str(entity.get("type") or "").strip()
            entity_keys[key] = name
            entity_type_by_key[key] = entity_type
            alias_keys[key] = {key} | {normalize_name(alias) for alias in entity.get("aliases", []) if normalize_name(alias)}
            entity_day_index[key].add(article_id)
            entity_day_types[key][entity_type] += 1
            entity_display.setdefault(key, name)
            if entity_type and entity_type not in entity_types:
                rule_hits["unknown_entity_types"].append(f"{article_id}:{name}({entity_type})")
            if key in canonical_aliases:
                rule_hits["canonical_violations"].append(f"{article_id}:{name}→{canonical_aliases[key]}")
            if key in GENERIC_NAMES or normalize_for_match(name) in GENERIC_NAMES:
                generic_entities.append(f"{article_id}:{name}")
            squashed = re.sub(r"\d+(\.\d+)?", "#", key)
            if squashed in seen_norm and seen_norm[squashed] != name:
                duplicate_entities.append(f"{article_id}:{seen_norm[squashed]} / {name}")
            seen_norm.setdefault(squashed, name)

            evidences = [str(x) for x in entity.get("evidence", []) if str(x).strip()]
            if not evidences:
                missing_evidence.append(f"{article_id}:entity:{name}")
            for snippet in evidences:
                evidence_total += 1
                if evidence_match_ratio(snippet, haystack_norm, haystack_tokens) >= EVIDENCE_MATCH_THRESHOLD:
                    evidence_ok += 1
                else:
                    unverified_evidence.append(f"{article_id}:{name}:{snippet[:40]}")
                if unbalanced_brackets(snippet):
                    rule_hits["truncated_evidence"].append(f"{article_id}:{snippet[:40]}")

        known_keys = set()
        for keys in alias_keys.values():
            known_keys |= keys

        linked_keys: set[str] = set()
        for event in events:
            for participant in event.get("participants", []):
                if not isinstance(participant, dict):
                    continue
                participant_name = str(participant.get("name") or "").strip()
                participant_key = normalize_name(participant_name)
                linked_keys.add(participant_key)
                if participant_key and participant_key not in known_keys:
                    rule_hits["participant_missing"].append(f"{article_id}:{participant_name}")
            for snippet in [str(x) for x in event.get("evidence", []) if str(x).strip()]:
                evidence_total += 1
                if evidence_match_ratio(snippet, haystack_norm, haystack_tokens) >= EVIDENCE_MATCH_THRESHOLD:
                    evidence_ok += 1
                else:
                    unverified_evidence.append(f"{article_id}:event:{snippet[:40]}")
                if unbalanced_brackets(snippet):
                    rule_hits["truncated_evidence"].append(f"{article_id}:{snippet[:40]}")

        pair_types: defaultdict[tuple[str, str], Counter[str]] = defaultdict(Counter)
        for relation in relations:
            source, target = relation_endpoints(relation)
            relation_type = str(relation.get("type") or relation.get("relation_type") or "").strip()
            relation_types[relation_type] += 1
            source_key, target_key = normalize_name(source), normalize_name(target)
            linked_keys.update({source_key, target_key})
            label = f"{article_id}:{source} --{relation_type}--> {target}"
            if source_key not in entity_keys or target_key not in entity_keys:
                dangling_relations.append(f"{article_id}:{source}->{target}")
            if source_key and source_key == target_key:
                rule_hits["self_loops"].append(label)
            pair_types[(source_key, target_key)][relation_type] += 1

            if relation_type in event_types:
                rule_hits["event_type_relations"].append(label)
            elif relation_type and relation_type not in RELATION_VOCAB:
                rule_hits["unknown_relation_types"].append(label)

            source_type = entity_type_by_key.get(source_key, "")
            target_type = entity_type_by_key.get(target_key, "")
            if relation_type in PRODUCER_RELATIONS and source_type in AGENT_TYPES and target_type in ARTIFACT_TYPES:
                rule_hits["direction_errors"].append(label)
            elif relation_type == "affiliated_with" and source_type in {"company", "organization"} and target_type == "person":
                rule_hits["direction_errors"].append(label)
            elif relation_type == "founded_by" and source_type == "person" and target_type in {"company", "organization"}:
                rule_hits["direction_errors"].append(label)
            if relation_type == "invests_in" and target_type and target_type not in INVESTEE_TYPES:
                rule_hits["invests_in_errors"].append(f"{label}（{target_type}）")

            snippets = [str(x) for x in relation.get("evidence", []) if str(x).strip()]
            if snippets:
                endpoint_keys = alias_keys.get(source_key, {source_key}) | alias_keys.get(target_key, {target_key})
                joined = normalize_name(" ".join(snippets))
                if not any(key and key in joined for key in endpoint_keys):
                    rule_hits["unanchored_relation_evidence"].append(label)

        for (source_key, target_key), counts in pair_types.items():
            if counts.get("developed_by") and counts.get("released_by"):
                rule_hits["redundant_producer_pairs"].append(f"{article_id}:{entity_keys.get(source_key, source_key)} -> {entity_keys.get(target_key, target_key)}")
            for relation_type, count in counts.items():
                if count > 1:
                    rule_hits["duplicate_relations"].append(f"{article_id}:{entity_keys.get(source_key, source_key)} --{relation_type}--> {entity_keys.get(target_key, target_key)} ×{count}")

        orphan_total += sum(1 for key in entity_keys if key not in linked_keys)

        why = str(record.get("why_it_matters") or "").strip()
        if not why:
            missing_why.append(article_id)
        else:
            why_texts.append(why)
            if any(re.search(pattern, why) for pattern in GENERIC_WHY_PATTERNS) or len(why) < 12:
                generic_why.append(f"{article_id}:{why[:30]}")

        if not metrics and re.search(r"\d+(?:\.\d+)?\s*(?:%|亿|万|倍|美元|billion|million|ms|B\b)", raw_text):
            missing_metrics.append(article_id)

    for key, type_counts in entity_day_types.items():
        if len([entity_type for entity_type in type_counts if entity_type]) > 1:
            rule_hits["type_conflicts"].append(f"{entity_display.get(key, key)}({'/'.join(sorted(type_counts))})")

    covered = max(1, len(articles) - len(missing_articles))
    relations_per_article = relation_total / covered
    events_per_article = event_total / covered
    orphan_ratio = orphan_total / entity_total if entity_total else 1.0
    evidence_ratio = evidence_ok / evidence_total if evidence_total else 0.0
    cross_article_entities = sum(1 for ids in entity_day_index.values() if len(ids) >= 2)
    duplicate_why = len(why_texts) - len(set(why_texts))

    # --- 打分 ---
    coverage_score = 10.0
    if missing_articles:
        coverage_score -= min(10.0, 10.0 * len(missing_articles) / len(articles))
    if missing_why:
        coverage_score -= min(4.0, len(missing_why))
    coverage_score = max(0.0, coverage_score)

    relation_score = 15.0 * min(1.0, relations_per_article / TARGET_RELATIONS_PER_ARTICLE)
    if len(relation_types) >= 4:
        relation_score = min(15.0, relation_score + 1.5)
    relation_score -= min(5.0, len(dangling_relations) * 1.0)
    relation_score = max(0.0, relation_score)

    event_score = 10.0 * min(1.0, events_per_article / TARGET_EVENTS_PER_ARTICLE)
    event_score -= min(5.0, len(no_event_articles) * 1.5)
    event_score = max(0.0, event_score)

    connectivity_score = 15.0
    if orphan_ratio > MAX_ORPHAN_RATIO:
        connectivity_score -= min(10.0, (orphan_ratio - MAX_ORPHAN_RATIO) * 40)
    connectivity_score = max(0.0, connectivity_score * (0.7 + 0.3 * min(1.0, cross_article_entities / 3)))

    evidence_score = 15.0 * evidence_ratio
    evidence_score -= min(5.0, len(missing_evidence) * 0.5)
    evidence_score = max(0.0, evidence_score)

    precision_score = 10.0
    precision_score -= min(5.0, len(generic_entities) * 1.0)
    precision_score -= min(5.0, len(duplicate_entities) * 1.0)
    precision_score = max(0.0, precision_score)

    substance_score = 10.0
    substance_score -= min(4.0, len(missing_metrics) * 0.8)
    substance_score -= min(4.0, len(generic_why) * 1.0)
    substance_score -= min(2.0, duplicate_why * 1.0)
    substance_score = max(0.0, substance_score)

    rules_score = RULES_MAX - sum(len(rule_hits[key]) * penalty for key, penalty in RULE_PENALTIES.items())
    rules_score = max(0.0, rules_score)

    score = round(
        coverage_score
        + relation_score
        + event_score
        + connectivity_score
        + evidence_score
        + precision_score
        + substance_score
        + rules_score,
        1,
    )

    def add_issue(condition: bool, issue: str, fix: str) -> None:
        if condition:
            issues.append(issue)
            fixes.append(fix)

    add_issue(
        bool(missing_articles),
        f"{len(missing_articles)} 篇新闻没有抽取记录：{', '.join(missing_articles[:5])}",
        "为每篇 news 条目补齐 article_id 对应的抽取记录。",
    )
    add_issue(
        relations_per_article < TARGET_RELATIONS_PER_ARTICLE,
        f"关系密度偏低：平均每篇 {relations_per_article:.2f} 条（目标 ≥{TARGET_RELATIONS_PER_ARTICLE}）",
        "为每篇补足主体→客体的显式关系：谁发布了什么、谁与谁合作、谁在什么基准上被评测。",
    )
    add_issue(
        bool(thin_relation_articles),
        f"关系不足 2 条的文章：{', '.join(thin_relation_articles[:6])}",
        "针对这些文章补充关系，不要只列实体。",
    )
    add_issue(
        events_per_article < TARGET_EVENTS_PER_ARTICLE,
        f"事件覆盖偏低：平均每篇 {events_per_article:.2f} 个（目标 ≥{TARGET_EVENTS_PER_ARTICLE}）",
        "一篇新闻往往含多个事件（发布 + 评测 + 合作），分别建模而不是合并成一个。",
    )
    add_issue(
        orphan_ratio > MAX_ORPHAN_RATIO,
        f"孤立实体比例 {orphan_ratio:.0%}（目标 ≤{MAX_ORPHAN_RATIO:.0%}）",
        "每个实体都要出现在某个事件 participants 或关系端点上，否则删掉它。",
    )
    add_issue(
        cross_article_entities < 3,
        f"跨文章共享实体仅 {cross_article_entities} 个",
        "同一主体在多篇出现时使用完全一致的 name 和 type，让图谱跨文章连起来。",
    )
    add_issue(
        evidence_ratio < 0.8,
        f"证据可验证率 {evidence_ratio:.0%}（目标 ≥80%）",
        "evidence 必须摘自原文，不要改写或概括。",
    )
    add_issue(
        bool(unverified_evidence),
        f"{len(unverified_evidence)} 条证据无法在原文匹配：{unverified_evidence[0] if unverified_evidence else ''}",
        "把这些证据替换成原文里的真实片段。",
    )
    add_issue(
        bool(dangling_relations),
        f"{len(dangling_relations)} 条关系端点不在实体表：{', '.join(dangling_relations[:4])}",
        "relations 的 source/target 必须与本篇 entities 的 name 完全一致。",
    )
    add_issue(
        bool(generic_entities),
        f"存在泛化实体：{', '.join(generic_entities[:5])}",
        "删除 AI / 模型 / 平台 这类无信息量节点，换成具体主体。",
    )
    add_issue(
        bool(duplicate_entities),
        f"疑似重复实体：{', '.join(duplicate_entities[:4])}",
        "同一实体合并为一个规范名，变体放进 aliases。",
    )
    add_issue(
        bool(missing_metrics),
        f"{len(missing_metrics)} 篇有数字但没抽 metrics：{', '.join(missing_metrics[:5])}",
        "把分数、金额、倍数、延迟等关键数字抽进 metrics。",
    )
    add_issue(
        bool(generic_why) or duplicate_why > 0,
        f"{len(generic_why)} 条 why_it_matters 空洞、{duplicate_why} 条重复",
        "why_it_matters 要写出这条信息改变了什么判断，不要写“值得关注”。",
    )
    for key in RULE_PENALTIES:
        hits = rule_hits[key]
        if hits:
            title, fix = RULE_FIXES[key]
            add_issue(True, f"[规则] {title} ×{len(hits)}：{'；'.join(hits[:3])}", fix)

    # 单项崩盘不能被其他项的满分掩盖：这些是图谱可用性的下限。
    blockers: list[str] = []
    if missing_articles:
        blockers.append(f"{len(missing_articles)} 篇新闻完全没有抽取记录")
    if relations_per_article < 2.0:
        blockers.append(f"关系密度 {relations_per_article:.2f} 低于硬下限 2.0")
    if no_event_articles:
        blockers.append(f"{len(no_event_articles)} 篇没有任何事件")
    if orphan_ratio > 0.4:
        blockers.append(f"孤立实体比例 {orphan_ratio:.0%} 超过硬上限 40%")
    if evidence_ratio < 0.8:
        blockers.append(f"证据可验证率 {evidence_ratio:.0%} 低于硬下限 80%")
    if len(dangling_relations) > 2:
        blockers.append(f"{len(dangling_relations)} 条关系端点无法在实体表中解析，会被构建流程丢弃")

    return {
        "date": day,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "score": score,
        "passed": score >= PASS_SCORE and not blockers,
        "blockers": blockers,
        "pass_score": PASS_SCORE,
        "breakdown": {
            "coverage": round(coverage_score, 1),
            "relations": round(relation_score, 1),
            "events": round(event_score, 1),
            "connectivity": round(connectivity_score, 1),
            "evidence": round(evidence_score, 1),
            "precision": round(precision_score, 1),
            "substance": round(substance_score, 1),
            "rules": round(rules_score, 1),
        },
        "stats": {
            "articles": len(articles),
            "articles_extracted": covered,
            "entities": entity_total,
            "events": event_total,
            "relations": relation_total,
            "relations_per_article": round(relations_per_article, 2),
            "events_per_article": round(events_per_article, 2),
            "orphan_entity_ratio": round(orphan_ratio, 3),
            "evidence_verified_ratio": round(evidence_ratio, 3),
            "cross_article_entities": cross_article_entities,
            "relation_types": dict(relation_types),
            "rule_violations": {key: len(hits) for key, hits in rule_hits.items() if hits},
        },
        "rule_examples": {key: hits[:5] for key, hits in rule_hits.items() if hits},
        "issues": issues,
        "fixes": fixes,
    }


def append_quality_log(root: pathlib.Path, report: dict[str, Any]) -> pathlib.Path:
    log_path = root / "kg_llm" / "quality-log.jsonl"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    entry: dict[str, Any] = {
        "date": report["date"],
        "generated_at": report["generated_at"],
        "score": report["score"],
        "passed": report["passed"],
        "breakdown": report["breakdown"],
        "stats": report["stats"],
        "issues": report["issues"],
        "fixes": report["fixes"],
        "blockers": report["blockers"],
    }
    # 同一天只保留最后一次结果，重跑不会污染趋势线。
    kept: list[dict[str, Any]] = []
    if log_path.exists():
        for line in log_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError:
                continue
            if existing.get("date") != entry["date"]:
                kept.append(existing)
    kept.append(entry)
    kept.sort(key=lambda item: str(item.get("date", "")))
    log_path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in kept),
        encoding="utf-8",
        newline="\n",
    )
    return log_path


def recent_scores(root: pathlib.Path, limit: int = 7) -> list[dict[str, Any]]:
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


def format_report(report: dict[str, Any], root: pathlib.Path | None = None) -> str:
    lines = [
        f"KG 抽取质量审计：{report['date']}",
        f"得分：{report['score']} / 100（及格线 {report['pass_score']}）  {'通过' if report['passed'] else '未通过，需要修订后重新抽取'}",
        "",
        "分项：" + "、".join(f"{key} {value}" for key, value in report["breakdown"].items()),
        "",
        "关键指标：",
    ]
    stats = report["stats"]
    lines.extend(
        [
            f"- 文章 {stats['articles_extracted']}/{stats['articles']}，实体 {stats['entities']}，事件 {stats['events']}，关系 {stats['relations']}",
            f"- 每篇关系 {stats['relations_per_article']}（目标 ≥{TARGET_RELATIONS_PER_ARTICLE}），每篇事件 {stats['events_per_article']}（目标 ≥{TARGET_EVENTS_PER_ARTICLE}）",
            f"- 孤立实体比例 {stats['orphan_entity_ratio']:.0%}，证据可验证率 {stats['evidence_verified_ratio']:.0%}，跨文章共享实体 {stats['cross_article_entities']}",
        ]
    )
    violations = stats.get("rule_violations") or {}
    if violations:
        lines.append("- 规则违例：" + "、".join(f"{key} {count}" for key, count in violations.items()))
    if report["blockers"]:
        lines.append("")
        lines.append("硬性阻断项（任一存在即判不通过）：")
        lines.extend(f"- {item}" for item in report["blockers"])
    if report["issues"]:
        lines.append("")
        lines.append("问题与改进项：")
        for issue, fix in zip(report["issues"], report["fixes"]):
            lines.append(f"- {issue}")
            lines.append(f"  → {fix}")
    if root is not None:
        history = recent_scores(root)
        if len(history) > 1:
            trend = "、".join(f"{item['date']}:{item['score']}" for item in history)
            lines.append("")
            lines.append(f"近期得分趋势：{trend}")
    return "\n".join(lines) + "\n"
