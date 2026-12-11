"""洞察页的知识簇地图。

以「知识单元」为对象聚类，而不是实体共现：有 LLM 抽取的文章，每个事件（发布、研究结论、
基准结果、政策动作……）是一个单元；没有抽取的文章退化成「标题 + 摘要」一个单元；论文额外带上
Kimi FAQ 的问题与方法摘要。相似度 = 文本 TF-IDF 余弦 + IDF 加权的共同参与实体。

地图每周锚定在周报日期（周一的 LLM 任务为簇命名、写综合结论），之后每天新增的知识单元按相似度
挂到最接近的簇上；挂不上的列为「待归类」，下周重新聚类。
"""

from __future__ import annotations

import datetime as dt
import hashlib
import heapq
import json
import math
import pathlib
import re
from collections import Counter, defaultdict
from typing import Any

import static_pipeline as sp

WINDOW_DAYS = 14
LINK_THRESHOLD = 0.07
ATTACH_THRESHOLD = 0.12
NEW_UNIT_THRESHOLD = 0.12
# 簇间连边只认「具体」的共同实体：出现在超过这个比例单元里的主体（OpenAI、Google……）不算。
SPECIFIC_ENTITY_MAX_SHARE = 0.03
MIN_CLUSTER_ARTICLES = 3
MAX_CLUSTERS = 10
MAX_GRAPH_NODES = 22
MAX_LINKS_PER_CLUSTER = 3
LABELS_DIR = pathlib.Path("insight_llm") / "clusters"
MAP_PATH = pathlib.Path("insights") / "knowledge-map.json"
CLUSTER_TEMPLATE_NAME = "knowledge-clusters.md"

EVENT_WEIGHTS = {
    "research": 1.0, "benchmark": 1.0, "infra": 1.0, "open_source": 1.0, "security": 1.0,
    "launch": 0.9, "policy": 0.9, "trend": 0.7, "partnership": 0.6, "funding": 0.5, "acquisition": 0.5,
}
RELATION_LABELS = {
    "developed_by": "开发方", "released_by": "发布方", "authored_by": "作者", "subsidiary_of": "隶属",
    "affiliated_with": "任职于", "founded_by": "创立者", "part_of": "属于", "built_on": "基于",
    "fine_tuned_from": "微调自", "uses": "使用", "runs_on": "运行于", "integrates": "集成", "replaces": "取代",
    "deprecates": "弃用", "extends": "扩展", "evaluated_on": "评测于", "outperforms": "优于",
    "compared_with": "对比", "partners_with": "合作", "invests_in": "投资", "funds": "资助", "develops": "建设",
    "acquires": "收购", "competes_with": "竞争", "supplies": "供应", "licenses_to": "授权", "contributes_to": "贡献",
    "settles_with": "和解", "regulates": "监管", "complies_with": "遵从", "restricts": "限制", "targets": "针对",
}
EN_STOP = set("the and for with from that this into are was its of on in to a an by as at is be or new ai via over than more".split())


def entity_key(name: str) -> str:
    return re.sub(r"[\s\-_·.]+", "", str(name or "").strip().lower())


def tokenize(text: str) -> list[str]:
    lowered = str(text or "").lower()
    tokens = [word for word in re.findall(r"[a-z][a-z0-9.+\-]{1,}", lowered) if word not in EN_STOP]
    for run in re.findall(r"[\u4e00-\u9fff]+", lowered):
        tokens.extend(run[index : index + 2] for index in range(len(run) - 1))
    return tokens


def knowledge_units(
    root: pathlib.Path,
    day_list: list[str],
    articles_by_day: dict[str, list[dict[str, Any]]],
    kg_llm_dir: pathlib.Path | None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    units: list[dict[str, Any]] = []
    records: dict[str, dict[str, Any]] = {}
    for day in day_list:
        llm_lookup = sp.normalize_llm_kg_payload(sp.load_day_override(day, kg_llm_dir, None)) if kg_llm_dir else {}
        for article in articles_by_day.get(day, []):
            article_id = article["article_id"]
            is_paper = sp.article_is_paper(article)
            brief = sp.kimi_brief(root, article) if is_paper else ""
            record = llm_lookup.get(article_id) or {}
            records[article_id] = record
            why = str(record.get("why_it_matters") or "")
            events = [event for event in record.get("events", []) if isinstance(event, dict)]
            base = {"article_id": article_id, "date": day, "kind": "paper" if is_paper else "news", "source": article.get("source", "")}
            if events:
                for index, event in enumerate(events):
                    label = str(event.get("label") or article["title"])
                    summary = str(event.get("summary") or "")
                    event_type = str(event.get("type") or event.get("event_type") or "")
                    units.append(
                        {
                            **base,
                            "unit_id": f"{article_id}#e{index}",
                            "label": label,
                            "summary": summary,
                            "event_type": event_type,
                            "entities": [str(p.get("name")) for p in event.get("participants", []) if isinstance(p, dict) and p.get("name")],
                            "text": " ".join([label, label, summary, article["title"], why, brief]),
                            "weight": EVENT_WEIGHTS.get(event_type, 0.8),
                        }
                    )
            else:
                units.append(
                    {
                        **base,
                        "unit_id": article_id,
                        "label": article["title"],
                        "summary": article.get("summary", ""),
                        "event_type": "research" if is_paper else "",
                        "entities": [],
                        "text": " ".join([article["title"], article["title"], article.get("summary", ""), (article.get("detail") or [""])[0], brief]),
                        "weight": 1.0 if is_paper else 0.8,
                    }
                )
    return units, records


class SimilarityModel:
    """TF-IDF + 实体 IDF 都按锚定窗口拟合，新单元复用同一套权重。"""

    def __init__(self, units: list[dict[str, Any]]):
        self.count = len(units)
        docs = [Counter(tokenize(unit["text"])) for unit in units]
        self.df: Counter[str] = Counter()
        for doc in docs:
            self.df.update(set(doc))
        self.entity_df: Counter[str] = Counter()
        for unit in units:
            self.entity_df.update({entity_key(name) for name in unit["entities"] if entity_key(name)})
        self.vectors = [self.vectorize_counts(doc) for doc in docs]
        self.entity_sets = [self.entity_set(unit) for unit in units]

    def idf(self, token: str) -> float:
        return math.log((self.count + 1) / (self.df.get(token, 0) + 1)) + 1

    def entity_idf(self, key: str) -> float:
        return math.log((self.count + 1) / (self.entity_df.get(key, 0) + 1))

    def vectorize_counts(self, counts: Counter[str]) -> dict[str, float]:
        vector = {
            token: (1 + math.log(count)) * self.idf(token)
            for token, count in counts.items()
            if 1 < self.df.get(token, 0) < self.count * 0.3
        }
        norm = math.sqrt(sum(value * value for value in vector.values())) or 1.0
        return {token: value / norm for token, value in vector.items()}

    def vectorize(self, unit: dict[str, Any]) -> dict[str, float]:
        return self.vectorize_counts(Counter(tokenize(unit["text"])))

    @staticmethod
    def entity_set(unit: dict[str, Any]) -> set[str]:
        return {entity_key(name) for name in unit["entities"] if entity_key(name)}

    def entity_overlap(self, ents_a: set[str], ents_b: set[str]) -> float:
        # 按排序后的顺序求和：集合迭代顺序随字符串哈希种子变化，浮点累加顺序不同会让聚类结果抖动。
        union = sorted(ents_a | ents_b)
        if not union:
            return 0.0
        denominator = sum(self.entity_idf(key) for key in union)
        return sum(self.entity_idf(key) for key in sorted(ents_a & ents_b)) / denominator if denominator else 0.0

    def similarity(self, vec_a: dict[str, float], ents_a: set[str], vec_b: dict[str, float], ents_b: set[str]) -> float:
        if len(vec_a) > len(vec_b):
            vec_a, vec_b = vec_b, vec_a
        cosine = sum(value * vec_b.get(token, 0.0) for token, value in vec_a.items())
        return 0.65 * cosine + 0.35 * self.entity_overlap(ents_a, ents_b)


def pairwise_similarities(units: list[dict[str, Any]], model: SimilarityModel, floor: float) -> dict[tuple[int, int], float]:
    inverted: defaultdict[str, list[int]] = defaultdict(list)
    for index, vector in enumerate(model.vectors):
        for token in vector:
            inverted[token].append(index)
    entity_index: defaultdict[str, list[int]] = defaultdict(list)
    for index, entities in enumerate(model.entity_sets):
        for key in entities:
            entity_index[key].append(index)
    sims: dict[tuple[int, int], float] = {}
    for left, vector in enumerate(model.vectors):
        cosines: defaultdict[int, float] = defaultdict(float)
        for token, value in vector.items():
            for right in inverted[token]:
                if right > left:
                    cosines[right] += value * model.vectors[right][token]
        for key in model.entity_sets[left]:
            for right in entity_index[key]:
                if right > left:
                    cosines[right] += 0.0
        for right, cosine in cosines.items():
            score = 0.65 * cosine + 0.35 * model.entity_overlap(model.entity_sets[left], model.entity_sets[right])
            if units[left]["article_id"] == units[right]["article_id"]:
                score += 0.1
            if score >= floor:
                sims[(left, right)] = score
    return sims


def average_linkage(count: int, sims: dict[tuple[int, int], float], threshold: float) -> list[list[int]]:
    """稀疏平均连接层次聚类：未记录的相似度按 0 计，合并到最高平均相似度低于阈值为止。"""
    size = {index: 1 for index in range(count)}
    members = {index: [index] for index in range(count)}
    neighbors: defaultdict[int, dict[int, float]] = defaultdict(dict)
    for (left, right), score in sims.items():
        neighbors[left][right] = score
        neighbors[right][left] = score
    heap = [(-score, left, right) for (left, right), score in sims.items()]
    heapq.heapify(heap)
    alive = set(range(count))
    next_id = count
    while heap:
        negative, left, right = heapq.heappop(heap)
        score = -negative
        if score < threshold:
            break
        if left not in alive or right not in alive or neighbors[left].get(right) != score:
            continue
        merged = next_id
        next_id += 1
        alive -= {left, right}
        alive.add(merged)
        size[merged] = size[left] + size[right]
        members[merged] = members[left] + members[right]
        for other in (set(neighbors[left]) | set(neighbors[right])) - {left, right}:
            if other not in alive:
                continue
            combined = (size[left] * neighbors[left].get(other, 0.0) + size[right] * neighbors[right].get(other, 0.0)) / size[merged]
            neighbors[other].pop(left, None)
            neighbors[other].pop(right, None)
            if combined >= threshold * 0.5:
                neighbors[merged][other] = combined
                neighbors[other][merged] = combined
                heapq.heappush(heap, (-combined, merged, other))
        neighbors.pop(left, None)
        neighbors.pop(right, None)
    return [sorted(members[index]) for index in sorted(alive)]


def cluster_score(member_units: list[dict[str, Any]]) -> float:
    best: dict[str, float] = {}
    for unit in member_units:
        bonus = 1.3 if unit["kind"] == "paper" else 1.0
        best[unit["article_id"]] = max(best.get(unit["article_id"], 0.0), unit["weight"] * bonus)
    days = len({unit["date"] for unit in member_units})
    sources = len({unit["source"] for unit in member_units})
    return sum(best.values()) * (1 + 0.1 * min(days - 1, 5)) * (1 + 0.05 * min(sources - 1, 6))


def compute_clusters(
    root: pathlib.Path,
    end_date: str,
    articles_by_day: dict[str, list[dict[str, Any]]],
    kg_llm_dir: pathlib.Path | None,
) -> dict[str, Any]:
    days = sorted(articles_by_day)
    day_list = sp.select_window(days, end_date, WINDOW_DAYS)
    units, records = knowledge_units(root, day_list, articles_by_day, kg_llm_dir)
    if not units:
        return {"end_date": end_date, "window": day_list, "units": [], "records": {}, "clusters": [], "model": None, "unassigned": []}
    model = SimilarityModel(units)
    sims = pairwise_similarities(units, model, floor=0.02)
    groups = average_linkage(len(units), {pair: score for pair, score in sims.items() if score >= LINK_THRESHOLD * 0.5}, LINK_THRESHOLD)

    def articles_of(group: list[int]) -> set[str]:
        return {units[index]["article_id"] for index in group}

    big = [group for group in groups if len(articles_of(group)) >= MIN_CLUSTER_ARTICLES]
    big.sort(key=lambda group: -cluster_score([units[index] for index in group]))
    big = big[:MAX_CLUSTERS]
    assigned = {index for group in big for index in group}

    lookup: defaultdict[int, dict[int, float]] = defaultdict(dict)
    for (left, right), score in sims.items():
        lookup[left][right] = score
        lookup[right][left] = score
    for index in range(len(units)):
        if index in assigned:
            continue
        best_group, best_score = None, 0.0
        for group in big:
            scores = sorted((lookup[index].get(member, 0.0) for member in group), reverse=True)[:3]
            score = sum(scores) / 3
            if score > best_score:
                best_group, best_score = group, score
        if best_group is not None and best_score >= ATTACH_THRESHOLD:
            best_group.append(index)
            assigned.add(index)

    clusters = []
    for group in big:
        members = sorted(group, key=lambda index: (units[index]["date"], units[index]["unit_id"]))
        centrality = {index: sum(lookup[index].get(other, 0.0) for other in members if other != index) for index in members}
        medoid = max(members, key=lambda index: (centrality[index] * units[index]["weight"], units[index]["unit_id"]))
        unit_ids = [units[index]["unit_id"] for index in members]
        clusters.append(
            {
                "cluster_id": "km-" + hashlib.sha1("|".join(sorted(unit_ids)).encode("utf-8")).hexdigest()[:10],
                "members": members,
                "medoid": medoid,
                "centrality": centrality,
            }
        )
    unassigned = [index for index in range(len(units)) if index not in assigned]
    return {"end_date": end_date, "window": day_list, "units": units, "records": records, "clusters": clusters, "model": model, "unassigned": unassigned}


def cluster_entities(units: list[dict[str, Any]], members: list[int]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for index in members:
        counts.update(units[index]["entities"])
    return counts


def build_cluster_graph(cluster_units: list[dict[str, Any]], records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """簇内只含显式关系的小图：边来自成员文章的 LLM 抽取，且至少一端是本簇事件的参与者。"""
    participants: defaultdict[str, set[str]] = defaultdict(set)
    for unit in cluster_units:
        participants[unit["article_id"]].update(entity_key(name) for name in unit["entities"])
    node_label: dict[str, Counter[str]] = defaultdict(Counter)
    node_type: dict[str, Counter[str]] = defaultdict(Counter)
    edges: dict[tuple[str, str, str], dict[str, Any]] = {}
    for article_id, keys in participants.items():
        record = records.get(article_id) or {}
        types = {entity_key(entity.get("name", "")): str(entity.get("type") or "") for entity in record.get("entities", []) if isinstance(entity, dict)}
        for relation in record.get("relations", []):
            if not isinstance(relation, dict):
                continue
            source = str(relation.get("source") or relation.get("source_name") or "").strip()
            target = str(relation.get("target") or relation.get("target_name") or "").strip()
            source_key, target_key = entity_key(source), entity_key(target)
            if not source_key or not target_key or source_key == target_key:
                continue
            if source_key not in keys and target_key not in keys:
                continue
            relation_type = sp.normalize_relation_type(relation.get("type") or relation.get("relation_type"))
            node_label[source_key][source] += 1
            node_label[target_key][target] += 1
            node_type[source_key][types.get(source_key, "")] += 1
            node_type[target_key][types.get(target_key, "")] += 1
            edge = edges.setdefault(
                (source_key, target_key, relation_type),
                {"source": source_key, "target": target_key, "type": relation_type, "label": RELATION_LABELS.get(relation_type, relation_type), "article_ids": [], "evidence": ""},
            )
            if article_id not in edge["article_ids"]:
                edge["article_ids"].append(article_id)
            if not edge["evidence"] and relation.get("evidence"):
                edge["evidence"] = str(relation["evidence"][0])[:120]
    degree: Counter[str] = Counter()
    for source_key, target_key, _ in edges:
        degree[source_key] += 1
        degree[target_key] += 1
    keep = {key for key, _ in sorted(degree.items(), key=lambda item: (-item[1], item[0]))[:MAX_GRAPH_NODES]}
    kept_edges = [edge for (source_key, target_key, _), edge in sorted(edges.items()) if source_key in keep and target_key in keep]
    used = {edge["source"] for edge in kept_edges} | {edge["target"] for edge in kept_edges}
    nodes = [
        {"id": key, "label": node_label[key].most_common(1)[0][0], "type": node_type[key].most_common(1)[0][0] or "topic", "degree": degree[key]}
        for key in sorted(used, key=lambda key: (-degree[key], key))
    ]
    return {"nodes": nodes, "edges": kept_edges}


def load_labels(root: pathlib.Path, date_str: str) -> dict[str, Any] | None:
    payload = sp.read_json_lenient(root / LABELS_DIR / f"{date_str}.json")
    return payload if isinstance(payload, dict) else None


def match_labels(clusters: list[dict[str, Any]], labels: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """按 cluster_id 对应 LLM 命名；ID 对不上时（窗口数据被修订过）按成员文章重合度兜底。"""
    if not labels:
        return {}
    entries = [entry for entry in labels.get("clusters", []) if isinstance(entry, dict) and entry.get("name")]
    by_id = {entry.get("cluster_id"): entry for entry in entries}
    matched: dict[str, dict[str, Any]] = {}
    for cluster in clusters:
        entry = by_id.get(cluster["cluster_id"])
        if entry is None:
            articles = set(cluster["article_ids"])
            best, best_score = None, 0.0
            for candidate in entries:
                other = set(candidate.get("article_ids", []))
                score = len(articles & other) / len(articles | other) if articles | other else 0.0
                if score > best_score:
                    best, best_score = candidate, score
            entry = best if best_score >= 0.5 else None
        if entry is not None and not entry.get("drop"):
            matched[cluster["cluster_id"]] = entry
    return matched


def anchor_date(root: pathlib.Path, latest: str, insight_dir: pathlib.Path | None) -> str:
    dates = []
    for directory in [insight_dir, root / LABELS_DIR]:
        if directory and directory.is_dir():
            dates.extend(path.stem for path in directory.glob("*.json") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", path.stem))
    dates = [date for date in dates if date <= latest]
    return max(dates) if dates else latest


def describe_clusters(computed: dict[str, Any], article_lookup: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    units = computed["units"]
    described = []
    for cluster in computed["clusters"]:
        members = cluster["members"]
        member_units = [units[index] for index in members]
        article_ids = sp.unique(unit["article_id"] for unit in member_units)
        entity_counts = cluster_entities(units, members)
        model = computed["model"]
        ranked_entities = sorted(entity_counts.items(), key=lambda item: (-item[1] * max(model.entity_idf(entity_key(item[0])), 0.3), item[0]))
        categories: Counter[str] = Counter()
        for article_id in article_ids:
            categories.update(sp.parse_categories(article_lookup.get(article_id, {}).get("category", [])))
        best_by_article: dict[str, float] = {}
        for index in members:
            unit = units[index]
            weight = unit["weight"] * (1 + cluster["centrality"][index])
            best_by_article[unit["article_id"]] = max(best_by_article.get(unit["article_id"], 0.0), weight)
        described.append(
            {
                "cluster_id": cluster["cluster_id"],
                "article_ids": article_ids,
                "fallback_name": units[cluster["medoid"]]["label"],
                "key_article_ids": [article_id for article_id, _ in sorted(best_by_article.items(), key=lambda item: (-item[1], item[0]))[:4]],
                "top_entities": [name for name, _ in ranked_entities[:6]],
                "dominant_category": categories.most_common(1)[0][0] if categories else "",
                "date_range": {"start": member_units[0]["date"], "end": member_units[-1]["date"]},
                "size": {
                    "units": len(member_units),
                    "articles": len(article_ids),
                    "papers": sum(1 for article_id in article_ids if sp.article_is_paper(article_lookup.get(article_id, {}))),
                    "days": len({unit["date"] for unit in member_units}),
                },
                "units": [
                    {key: unit[key] for key in ("unit_id", "article_id", "date", "kind", "label", "summary", "event_type")}
                    for unit in member_units
                ],
            }
        )
    return described


def cluster_links(computed: dict[str, Any], described: list[dict[str, Any]]) -> list[dict[str, Any]]:
    units, model, records = computed["units"], computed["model"], computed["records"]
    max_df = max(3, int(len(units) * SPECIFIC_ENTITY_MAX_SHARE))
    entity_sets = []
    for cluster in computed["clusters"]:
        keys: dict[str, str] = {}
        for index in cluster["members"]:
            for name in units[index]["entities"]:
                key = entity_key(name)
                if key and model.entity_df.get(key, 0) <= max_df:
                    keys.setdefault(key, name)
        entity_sets.append(keys)
    relation_pairs = []
    for record in records.values():
        for relation in record.get("relations", []) if isinstance(record, dict) else []:
            if isinstance(relation, dict):
                relation_pairs.append((entity_key(relation.get("source") or relation.get("source_name") or ""), entity_key(relation.get("target") or relation.get("target_name") or ""), sp.normalize_relation_type(relation.get("type") or relation.get("relation_type"))))
    candidates = []
    for left in range(len(described)):
        for right in range(left + 1, len(described)):
            shared = set(entity_sets[left]) & set(entity_sets[right])
            weight = sum(max(model.entity_idf(key), 0.0) for key in sorted(shared))
            bridges = [
                f"{entity_sets[left].get(source, entity_sets[right].get(source, source))} {RELATION_LABELS.get(kind, kind)} {entity_sets[right].get(target, entity_sets[left].get(target, target))}"
                for source, target, kind in relation_pairs
                if (source in entity_sets[left] and target in entity_sets[right]) or (source in entity_sets[right] and target in entity_sets[left])
                if source not in shared and target not in shared
            ]
            weight += 0.5 * len(set(bridges))
            if weight < 1.5:
                continue
            shared_names = sorted((entity_sets[left][key] for key in shared), key=lambda name: (-model.entity_idf(entity_key(name)), name))
            candidates.append(
                {
                    "source": described[left]["cluster_id"],
                    "target": described[right]["cluster_id"],
                    "weight": round(weight, 2),
                    "shared_entities": shared_names[:4],
                    "relations": sp.unique(bridges)[:3],
                }
            )
    candidates.sort(key=lambda link: -link["weight"])
    per_cluster: Counter[str] = Counter()
    links = []
    for link in candidates:
        if per_cluster[link["source"]] >= MAX_LINKS_PER_CLUSTER and per_cluster[link["target"]] >= MAX_LINKS_PER_CLUSTER:
            continue
        per_cluster[link["source"]] += 1
        per_cluster[link["target"]] += 1
        links.append(link)
    return links


def attach_new_units(
    root: pathlib.Path,
    computed: dict[str, Any],
    anchor: str,
    latest: str,
    articles_by_day: dict[str, list[dict[str, Any]]],
    kg_llm_dir: pathlib.Path | None,
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    if latest <= anchor or not computed["clusters"]:
        return {}, []
    new_days = [day for day in sorted(articles_by_day) if anchor < day <= latest]
    new_units, _ = knowledge_units(root, new_days, articles_by_day, kg_llm_dir)
    model, units = computed["model"], computed["units"]
    attached: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    leftover = []
    for unit in new_units:
        vector, entities = model.vectorize(unit), model.entity_set(unit)
        best_cluster, best_score = None, 0.0
        for cluster in computed["clusters"]:
            scores = sorted((model.similarity(vector, entities, model.vectors[index], model.entity_sets[index]) for index in cluster["members"]), reverse=True)[:3]
            score = sum(scores) / 3
            if score > best_score:
                best_cluster, best_score = cluster, score
        entry = {key: unit[key] for key in ("unit_id", "article_id", "date", "kind", "label", "summary", "event_type")}
        if best_cluster is not None and best_score >= NEW_UNIT_THRESHOLD:
            attached[best_cluster["cluster_id"]].append({**entry, "similarity": round(best_score, 3)})
        else:
            leftover.append({**entry, "weight": unit["weight"]})
    leftover.sort(key=lambda entry: (-entry["weight"], entry["date"], entry["unit_id"]))
    seen_articles: set[str] = set()
    unique_leftover = []
    for entry in leftover:
        if entry["article_id"] in seen_articles:
            continue
        seen_articles.add(entry["article_id"])
        unique_leftover.append({key: value for key, value in entry.items() if key != "weight"})
    return dict(attached), unique_leftover[:12]


def build_knowledge_map(
    root: pathlib.Path,
    *,
    articles_by_day: dict[str, list[dict[str, Any]]],
    article_lookup: dict[str, dict[str, Any]],
    kg_llm_dir: pathlib.Path | None,
    insight_dir: pathlib.Path | None,
    topic_payloads: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    latest = max(articles_by_day) if articles_by_day else ""
    anchor = anchor_date(root, latest, insight_dir)
    computed = compute_clusters(root, anchor, articles_by_day, kg_llm_dir)
    described = describe_clusters(computed, article_lookup) if computed["clusters"] else []
    labels = load_labels(root, anchor)
    matched = match_labels(described, labels)
    attached, leftover = attach_new_units(root, computed, anchor, latest, articles_by_day, kg_llm_dir)
    topic_items = {
        topic_id: {"title": payload.get("topic", {}).get("title", ""), "ids": {item["article_id"] for item in payload.get("items", [])}}
        for topic_id, payload in (topic_payloads or {}).items()
    }

    clusters = []
    for cluster, raw in zip(described, computed["clusters"]):
        label = matched.get(cluster["cluster_id"])
        article_set = set(cluster["article_ids"])
        key_ids = [article_id for article_id in (label or {}).get("key_evidence_ids", []) if article_id in article_set] or cluster["key_article_ids"]
        new_units = attached.get(cluster["cluster_id"], [])
        related_topics = [
            {"topic_id": topic_id, "title": info["title"], "shared": len(info["ids"] & (article_set | {unit["article_id"] for unit in new_units}))}
            for topic_id, info in topic_items.items()
            if info["ids"] & (article_set | {unit["article_id"] for unit in new_units})
        ]
        clusters.append(
            {
                "cluster_id": cluster["cluster_id"],
                "name": (label or {}).get("name") or cluster["fallback_name"],
                "name_source": "llm" if label else "fallback",
                "conclusion": (label or {}).get("conclusion", ""),
                "watch": (label or {}).get("watch", ""),
                "size": cluster["size"],
                "date_range": cluster["date_range"],
                "dominant_category": cluster["dominant_category"],
                "top_entities": cluster["top_entities"],
                "article_ids": cluster["article_ids"],
                "key_evidence": [evidence_entry(article_lookup, article_id) for article_id in key_ids[:5]],
                "units": cluster["units"],
                "new_units": new_units,
                "graph": build_cluster_graph([computed["units"][index] for index in raw["members"]], computed["records"]),
                "related_topics": sorted(related_topics, key=lambda entry: -entry["shared"]),
            }
        )
    payload = {
        "map_date": anchor,
        "as_of": latest,
        "window": {"start": computed["window"][0] if computed["window"] else anchor, "end": anchor, "days": WINDOW_DAYS},
        "labels": {"file": str(LABELS_DIR / f"{anchor}.json"), "generated_at": (labels or {}).get("generated_at", ""), "matched": len(matched)} if labels else None,
        "stats": {"units": len(computed["units"]), "articles": len({unit["article_id"] for unit in computed["units"]}), "clustered_units": sum(cluster["size"]["units"] for cluster in clusters)},
        "clusters": clusters,
        "links": cluster_links(computed, described) if described else [],
        "unassigned_new": [{**entry, "title": article_lookup.get(entry["article_id"], {}).get("title", "")} for entry in leftover],
    }
    sp.dump_json_if_changed(root / MAP_PATH, payload)
    return payload


def evidence_entry(article_lookup: dict[str, dict[str, Any]], article_id: str) -> dict[str, Any]:
    article = article_lookup.get(article_id, {})
    return {
        "article_id": article_id,
        "title": article.get("title", article_id),
        "date": article.get("date", ""),
        "source": article.get("source", ""),
        "summary": article.get("summary", ""),
        "kind": "paper" if sp.article_is_paper(article) else "news",
    }


def render_cluster_prompt(root: pathlib.Path, date_str: str) -> str:
    _, articles_by_day, article_lookup = sp.load_articles(root / "news")
    computed = compute_clusters(root, date_str, articles_by_day, sp.default_override_dir(root, None, "kg_llm"))
    described = describe_clusters(computed, article_lookup)
    blocks = []
    for cluster in described:
        lines = [
            f"### {cluster['cluster_id']}",
            f"- article_ids: {json.dumps(cluster['article_ids'], ensure_ascii=False)}",
            f"- 时间：{cluster['date_range']['start']} 至 {cluster['date_range']['end']}；{cluster['size']['articles']} 篇（论文 {cluster['size']['papers']}）；主要实体：{'、'.join(cluster['top_entities'])}",
            "- 知识单元：",
        ]
        for unit in cluster["units"]:
            lines.append(f"  - [{unit['article_id']}] {unit['date']} {unit['label']}：{unit['summary'][:160]}")
        lines.append("- 文章：")
        for article_id in cluster["article_ids"]:
            article = article_lookup.get(article_id, {})
            lines.append(f"  - [{article_id}] {article.get('title', '')}（{article.get('source', '')}）")
        blocks.append("\n".join(lines))
    template = sp.read_template(root / "prompts", CLUSTER_TEMPLATE_NAME) or "{{CLUSTERS}}"
    return sp.render_template(
        template,
        {
            "DATE": date_str,
            "WINDOW": f"{computed['window'][0] if computed['window'] else date_str} 至 {date_str}",
            "CLUSTER_COUNT": str(len(described)),
            "CLUSTERS": "\n\n".join(blocks) or "（窗口内没有形成知识簇）",
            "OUTPUT_PATH": str(LABELS_DIR / f"{date_str}.json"),
        },
    )


def validate_labels(root: pathlib.Path, date_str: str) -> list[str]:
    path = root / LABELS_DIR / f"{date_str}.json"
    if not path.exists():
        return [f"缺少 {path.relative_to(root)}"]
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return [f"JSON 解析失败：{error}"]
    _, articles_by_day, article_lookup = sp.load_articles(root / "news")
    computed = compute_clusters(root, date_str, articles_by_day, sp.default_override_dir(root, None, "kg_llm"))
    described = describe_clusters(computed, article_lookup)
    errors = []
    entries = [entry for entry in payload.get("clusters", []) if isinstance(entry, dict)]
    known = {cluster["cluster_id"]: cluster for cluster in described}
    for entry in entries:
        cluster = known.get(entry.get("cluster_id"))
        if cluster is None:
            errors.append(f"未知 cluster_id：{entry.get('cluster_id')}")
            continue
        if entry.get("drop"):
            continue
        name = str(entry.get("name") or "")
        if not 4 <= len(name) <= 28:
            errors.append(f"{entry['cluster_id']}: name 长度 {len(name)}，应为 4–28 字")
        if len(str(entry.get("conclusion") or "")) < 40:
            errors.append(f"{entry['cluster_id']}: conclusion 太短")
        unknown = [article_id for article_id in entry.get("key_evidence_ids", []) if article_id not in cluster["article_ids"]]
        if unknown:
            errors.append(f"{entry['cluster_id']}: key_evidence_ids 不属于该簇：{', '.join(unknown)}")
        if not entry.get("key_evidence_ids"):
            errors.append(f"{entry['cluster_id']}: 缺少 key_evidence_ids")
    covered = len({entry.get("cluster_id") for entry in entries} & set(known))
    if known and covered < len(known):
        errors.append(f"只覆盖了 {covered}/{len(known)} 个簇")
    return errors
