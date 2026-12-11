"""洞察页的周报部分。

周报只来自每周一 LLM 写的 insight_llm/<date>.json；不再每天用线索包拼确定性「洞察」。
构建时补全证据文章信息、丢弃不存在的文章 ID，并把主题与同期知识簇按共同证据关联起来。
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
from typing import Any

import knowledge_map
import static_pipeline as sp

INSIGHT_TEMPLATE_NAME = "insights.md"
WEEKLY_DIR = pathlib.Path("insights") / "weekly"
MANIFEST_PATH = pathlib.Path("insights") / "manifest.js"
DATE_FILE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def load_llm_reports(insight_dir: pathlib.Path | None) -> dict[str, dict[str, Any]]:
    reports: dict[str, dict[str, Any]] = {}
    if not insight_dir or not insight_dir.is_dir():
        return reports
    for path in sorted(insight_dir.glob("*.json")):
        if DATE_FILE_RE.fullmatch(path.stem):
            payload = sp.read_json_lenient(path)
            if isinstance(payload, dict):
                reports[path.stem] = payload
    return reports


def theme_evidence_ids(theme: dict[str, Any]) -> list[str]:
    ids = [str(article_id) for article_id in theme.get("evidence_article_ids", []) if str(article_id).strip()]
    for entry in theme.get("evidence", []) or []:
        if isinstance(entry, dict) and entry.get("article_id"):
            ids.append(str(entry["article_id"]))
    return sp.unique(ids)


def week_label(date_str: str) -> str:
    year, week, _ = sp.parse_date(date_str).isocalendar()
    return f"{year}-W{week:02d}"


def normalize_report(
    date_str: str,
    payload: dict[str, Any],
    article_lookup: dict[str, dict[str, Any]],
    clusters: list[dict[str, Any]],
) -> dict[str, Any]:
    overview = payload.get("overview") if isinstance(payload.get("overview"), dict) else {}
    themes = []
    dropped: list[str] = []
    for index, theme in enumerate(payload.get("themes", []) or []):
        if not isinstance(theme, dict):
            continue
        evidence = []
        for article_id in theme_evidence_ids(theme):
            if article_id in article_lookup:
                evidence.append(knowledge_map.evidence_entry(article_lookup, article_id))
            else:
                dropped.append(article_id)
        evidence_ids = {entry["article_id"] for entry in evidence}
        related = [
            {"cluster_id": cluster["cluster_id"], "name": cluster["name"], "shared": len(evidence_ids & set(cluster["article_ids"]))}
            for cluster in clusters
            if evidence_ids & set(cluster["article_ids"])
        ]
        themes.append(
            {
                "theme_index": index + 1,
                "title": str(theme.get("title") or "").strip(),
                "summary": str(theme.get("summary") or "").strip(),
                "conclusion": str(theme.get("conclusion") or "").strip(),
                "trend_signals": [str(signal) for signal in theme.get("trend_signals", []) or [] if str(signal).strip()],
                "core_entities": [str(entity) for entity in theme.get("core_entities", []) or [] if str(entity).strip()],
                "dominant_category": str(theme.get("dominant_category") or ""),
                "evidence": evidence,
                "related_clusters": sorted(related, key=lambda entry: -entry["shared"]),
            }
        )
    start = (sp.parse_date(date_str) - dt.timedelta(days=6)).isoformat()
    return {
        "date": date_str,
        "week": week_label(date_str),
        "window": {"start": start, "end": date_str},
        "overview": {
            "headline": str(overview.get("headline") or "").strip(),
            "summary": str(overview.get("summary") or "").strip(),
            "key_observations": [str(item) for item in overview.get("key_observations", []) or [] if str(item).strip()],
        },
        "themes": [theme for theme in themes if theme["title"]],
        "dropped_evidence_ids": sp.unique(dropped),
    }


def build_insight_artifacts(
    root: pathlib.Path,
    *,
    article_lookup: dict[str, dict[str, Any]],
    insight_dir: pathlib.Path | None,
    map_payload: dict[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    insights_dir = root / "insights"
    weekly_dir = root / WEEKLY_DIR
    llm_reports = load_llm_reports(insight_dir)
    map_payload = map_payload or {}
    reports: dict[str, dict[str, Any]] = {}
    texts = []
    for date_str, payload in sorted(llm_reports.items()):
        clusters = map_payload.get("clusters", []) if map_payload.get("map_date") == date_str else []
        report = normalize_report(date_str, payload, article_lookup, clusters)
        reports[date_str] = report
        text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        texts.append(text)
        sp.write_text_if_changed(weekly_dir / f"{date_str}.json", text)

    for path in weekly_dir.glob("*.json"):
        if path.stem not in reports:
            path.unlink()
    # 旧版每天一份的确定性洞察已废弃，残留文件一并清理。
    for path in insights_dir.glob("*.json"):
        if DATE_FILE_RE.fullmatch(path.stem):
            path.unlink()

    latest = max(reports) if reports else ""
    map_meta = {
        "file": "knowledge-map.json",
        "map_date": map_payload.get("map_date", ""),
        "as_of": map_payload.get("as_of", ""),
        "clusters": len(map_payload.get("clusters", [])),
        "named": sum(1 for cluster in map_payload.get("clusters", []) if cluster.get("name_source") == "llm"),
    }
    sp.write_manifest(
        root / MANIFEST_PATH,
        "INSIGHT_MANIFEST",
        {
            "version": sp.content_version(json.dumps(map_payload, ensure_ascii=False, sort_keys=True), *texts),
            "latest_week": latest,
            "weeks": [{"date": date_str, "week": report["week"], "headline": report["overview"]["headline"][:80]} for date_str, report in sorted(reports.items(), reverse=True)],
            "map": map_meta,
        },
    )
    return reports


def render_insight_prompt(root: pathlib.Path, date_str: str, *, window_days: int = 7) -> str:
    days, articles_by_day, article_lookup = sp.load_articles(root / "news")
    if date_str not in articles_by_day:
        raise FileNotFoundError(f"news day not found: {date_str}")
    kg_llm_dir = sp.default_override_dir(root, None, "kg_llm")
    window = sp.select_window(days, date_str, window_days)
    article_lines = []
    for day in window:
        llm_lookup = sp.normalize_llm_kg_payload(sp.load_day_override(day, kg_llm_dir, None)) if kg_llm_dir else {}
        for article in articles_by_day[day]:
            why = str((llm_lookup.get(article["article_id"]) or {}).get("why_it_matters") or "")
            line = f"- [{article['article_id']}] {', '.join(article['category'])} · {article['source']}\n  {article['title']}\n  {article['summary']}"
            if why:
                line += f"\n  why_it_matters：{why}"
            article_lines.append(line)

    computed = knowledge_map.compute_clusters(root, date_str, articles_by_day, kg_llm_dir)
    cluster_lines = [
        f"- {cluster['cluster_id']}（{cluster['size']['articles']} 篇，{cluster['date_range']['start']}–{cluster['date_range']['end']}）代表事件：{cluster['fallback_name']}；文章：{', '.join(cluster['article_ids'])}"
        for cluster in knowledge_map.describe_clusters(computed, article_lookup)
    ]

    topic_lines = []
    for topic_id, payload in sorted(load_topic_payloads(root).items()):
        recent = [item for item in payload.get("items", []) if window and window[0] <= item["date"] <= date_str]
        if recent:
            topic_lines.append(f"- {payload['topic']['title']}（{topic_id}）本周新增：" + "；".join(f"[{item['article_id']}] {item['title'][:50]}" for item in recent))

    reports = load_llm_reports(sp.default_override_dir(root, None, "insight_llm"))
    previous = [day for day in sorted(reports) if day < date_str]
    previous_text = "（暂无）"
    if previous:
        last = reports[previous[-1]]
        previous_text = f"{previous[-1]}：{last.get('overview', {}).get('headline', '')}\n" + "\n".join(f"- {theme.get('title', '')}" for theme in last.get("themes", []))

    template = sp.read_template(root / "prompts", INSIGHT_TEMPLATE_NAME) or "{{WEEK_ARTICLES}}"
    return sp.render_template(
        template,
        {
            "DATE": date_str,
            "WINDOW": f"{window[0] if window else date_str} 至 {date_str}",
            "WEEK_ARTICLES": "\n".join(article_lines),
            "KNOWLEDGE_CLUSTERS": "\n".join(cluster_lines) or "（本周没有形成知识簇）",
            "TOPIC_UPDATES": "\n".join(topic_lines) or "（本周没有预置技术主题的新内容）",
            "PREVIOUS_REPORT": previous_text,
            "OUTPUT_PATH": f"insight_llm/{date_str}.json",
        },
    )


def load_topic_payloads(root: pathlib.Path) -> dict[str, dict[str, Any]]:
    import clue_topics

    return clue_topics.load_topic_payloads(root)


def validate_insight(root: pathlib.Path, date_str: str) -> list[str]:
    path = root / "insight_llm" / f"{date_str}.json"
    if not path.exists():
        return [f"缺少 insight_llm/{date_str}.json"]
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return [f"JSON 解析失败：{error}"]
    _, _, article_lookup = sp.load_articles(root / "news")
    errors = []
    overview = payload.get("overview") or {}
    for field in ("headline", "summary"):
        if not str(overview.get(field) or "").strip():
            errors.append(f"overview.{field} 为空")
    themes = [theme for theme in payload.get("themes", []) if isinstance(theme, dict)]
    if not 3 <= len(themes) <= 7:
        errors.append(f"themes 有 {len(themes)} 个，应为 3–7 个")
    for index, theme in enumerate(themes, start=1):
        for field in ("title", "summary", "conclusion"):
            if not str(theme.get(field) or "").strip():
                errors.append(f"主题 {index} 缺少 {field}")
        ids = theme_evidence_ids(theme)
        unknown = [article_id for article_id in ids if article_id not in article_lookup]
        if unknown:
            errors.append(f"主题 {index} 引用了不存在的文章：{', '.join(unknown)}")
        if len(ids) - len(unknown) < 2:
            errors.append(f"主题 {index} 有效证据少于 2 条")
    return errors
