#!/usr/bin/env python3
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import html
import json
import pathlib
import re
import sys
import textwrap
import time
import urllib.error
import urllib.request
from typing import Iterable
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

DEFAULT_TZ = ZoneInfo("Europe/London")

import clue_topics
import kg_audit
import knowledge_map
import static_pipeline
import weekly_insights


ROOT = pathlib.Path(__file__).resolve().parents[1]
PROMPTS_DIR = ROOT / "prompts"
NEWS_DIR = ROOT / "news"
KIMI_DIR = ROOT / "kimi"
SEMIANALYSIS_DIR = pathlib.Path("/root/Semianalysis/Reports-MD")
SEMIANALYSIS_NAME_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})__(?P<slug>.+?)__member-visible(?:__\d+)?\.md$"
)
SEMIANALYSIS_EXCERPT_LIMIT = 14000
PROMPT_PATH = PROMPTS_DIR / "PROMPT.md"

FIXED_CATEGORIES = [
    "应用/产业",
    "论文",
    "基础设施",
    "安全",
    "生态",
    "开源",
    "观察",
]

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/136.0.0.0 Safari/537.36"
)

ARXIV_KEYWORD_SCORES = [
    (r"\b(llm|large language model|language model)\b", 6),
    (r"\b(agent|agentic|multi-agent)\b", 5),
    (r"\b(inference|decoding|throughput|latency|cache|memory)\b", 5),
    (r"\b(reasoning|benchmark|alignment|safety|jailbreak|refusal)\b", 5),
    (r"\b(multimodal|retrieval|rag|tool use|search|distillation)\b", 4),
    (r"\b(open source|open-source|open weights)\b", 3),
]

GENERAL_AI_KEYWORD_SCORES = [
    (r"\bai\b|artificial intelligence|personal intelligence", 6),
    (r"\b(agent|agents|agentic)\b", 5),
    (r"\b(llm|language model|multimodal|reasoning|prompt)\b", 5),
    (r"\b(inference|training|throughput|latency|cache|memory|gpu|gpus)\b", 5),
    (r"\b(data center|datacenter|robot|robots|robotics|digital twin)\b", 4),
    (r"\b(generative|machine learning|open weights|open source|open-source)\b", 4),
    (r"\b(openai|anthropic|deepmind|gemini|chatgpt|xai|mistral|hugging face|claude|copilot|azure ai|gemma)\b", 3),
]

OFFICIAL_SOURCES = [
    ("OpenAI", "https://openai.com/news/", r"href=[\"']([^\"'#]+/index/[^\"'#]+)[\"']"),
    ("Anthropic", "https://www.anthropic.com/news", r"href=[\"']([^\"'#]+/news/[^\"'#]+)[\"']"),
    ("Hugging Face", "https://huggingface.co/blog", r"href=[\"']([^\"'#]+/blog/[^\"'#]+)[\"']"),
    ("Azure Blog", "https://azure.microsoft.com/en-us/blog/", r'href=["\'](https://azure\.microsoft\.com/[^"\']+/blog/[^"\'#]+)["\']'),
]

MEDIA_SOURCES = [
    ("TechCrunch", "https://techcrunch.com/{year}/{month}/", "month-archive"),
]

HISTORY_HINT_SOURCES = [
    ("Anthropic", "https://www.anthropic.com/news/announcing-our-updated-responsible-scaling-policy"),
    ("TechCrunch", "https://techcrunch.com/2026/03/02/openai-anthropic-department-of-defense-war-hegseth-ai-companies-work-with-us-government/"),
    ("TechCrunch", "https://techcrunch.com/2026/03/02/chatgpt-uninstalls-surged-by-295-after-dod-deal/"),
    ("TechCrunch", "https://techcrunch.com/2026/03/02/anthropics-claude-reports-widespread-outage/"),
    ("TechCrunch", "https://techcrunch.com/2026/03/02/stripe-wants-to-turn-your-ai-costs-into-a-profit-center/"),
    ("TechCrunch", "https://techcrunch.com/2026/03/02/apples-bakes-in-ai-smarts-into-its-new-599-iphone-17e/"),
    ("TechCrunch", "https://techcrunch.com/2026/03/02/cursor-has-reportedly-surpassed-2b-in-annualized-revenue/"),
    ("TechCrunch", "https://techcrunch.com/2026/03/02/users-are-ditching-chatgpt-for-claude-heres-how-to-make-the-switch/"),
]

DEFAULT_REQUEST_TIMEOUT = 12
DEFAULT_COLLECT_BUDGET_SECONDS = 90


class CliError(RuntimeError):
    pass


@dataclasses.dataclass(slots=True)
class CollectConfig:
    request_timeout: int = DEFAULT_REQUEST_TIMEOUT
    budget_seconds: int = DEFAULT_COLLECT_BUDGET_SECONDS
    max_official_links: int = 20
    max_media_links: int = 80
    max_nvidia_links: int = 40
    max_arxiv_items: int = 30


class CollectDeadlineExceeded(RuntimeError):
    pass


@dataclasses.dataclass(slots=True)
class Candidate:
    source: str
    title: str
    url: str
    date: str
    summary: str
    kind: str

    def to_dict(self) -> dict[str, str]:
        return {
            "source": self.source,
            "title": self.title,
            "url": self.url,
            "date": self.date,
            "summary": self.summary,
            "kind": self.kind,
        }


@dataclasses.dataclass(slots=True)
class NewsItem:
    title: str
    source: str
    date: str
    category: list[str]
    url: str
    summary: str
    detail: list[str]

    def render_markdown(self) -> str:
        detail_body = "\n\n".join(f"    {paragraph}" for paragraph in self.detail)
        return "\n".join(
            [
                f"## {self.title}",
                f"- source: {self.source}",
                f"- date: {self.date}",
                f"- category: {','.join(self.category)}",
                f"- url: {self.url}",
                f"- summary: {self.summary}",
                "- detail: |",
                detail_body,
            ]
        )


def ensure_within_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        raise CollectDeadlineExceeded()



ARXIV_ID_RE = re.compile(
    r"(?:arxiv\.org/(?:abs|pdf|html|e-print)/|papers\.cool/arxiv/|huggingface\.co/papers/)"
    r"(\d{4}\.\d{4,5})(?:v\d+)?",
    re.IGNORECASE,
)

PAPERS_COOL_CATEGORIES = (
    ("cs.AI", "https://papers.cool/arxiv/cs.AI"),
    ("cs.CL", "https://papers.cool/arxiv/cs.CL"),
)


def extract_arxiv_id(url: str) -> str:
    match = ARXIV_ID_RE.search(str(url or ""))
    return match.group(1) if match else ""


def papers_cool_url(arxiv_id: str) -> str:
    return f"https://papers.cool/arxiv/{arxiv_id}"


def papers_cool_page_ok(html_text: str) -> bool:
    title_match = re.search(r"<title>(.*?)</title>", html_text or "", re.IGNORECASE | re.DOTALL)
    title = clean_html_text(title_match.group(1)) if title_match else ""
    if re.match(r"not found\b", title, re.IGNORECASE):
        return False
    return "Cool Papers" in html_text or "citation_title" in html_text or "panel paper" in html_text


def probe_papers_cool(arxiv_id: str, *, timeout: int, deadline: float | None = None) -> str | None:
    if not arxiv_id:
        return None
    url = papers_cool_url(arxiv_id)
    try:
        html_text = fetch_text(url, timeout=timeout, deadline=deadline)
    except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded, Exception):
        return None
    return url if papers_cool_page_ok(html_text) else None


def kimi_cache_path(arxiv_id: str) -> pathlib.Path:
    return KIMI_DIR / f"{arxiv_id}.html"


def arxiv_ids_from_news_items(items: Iterable[NewsItem]) -> list[str]:
    ids: list[str] = []
    seen: set[str] = set()
    for item in items:
        blob = " ".join([item.url, item.source, item.title, item.summary])
        arxiv_id = extract_arxiv_id(item.url) or extract_arxiv_id(blob)
        if not arxiv_id and re.search(r"arxiv|papers\.cool", blob, re.IGNORECASE):
            bare = re.search(r"\b(\d{4}\.\d{4,5})(?:v\d+)?\b", blob)
            arxiv_id = bare.group(1) if bare else ""
        if arxiv_id and arxiv_id not in seen:
            seen.add(arxiv_id)
            ids.append(arxiv_id)
    return ids


def fetch_kimi_progress(arxiv_id: str, *, timeout: int = DEFAULT_REQUEST_TIMEOUT) -> str:
    try:
        raw = fetch_text(f"https://papers.cool/arxiv/progress?paper={arxiv_id}", timeout=timeout)
    except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded, Exception):
        return ""
    return str(raw or "").strip()


def fetch_kimi_faq_html(arxiv_id: str, *, timeout: int = DEFAULT_REQUEST_TIMEOUT) -> str:
    try:
        html_text = fetch_text(f"https://papers.cool/arxiv/kimi?paper={arxiv_id}", timeout=timeout)
    except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded, Exception):
        return ""
    if "faq-q" not in html_text:
        return ""
    return html_text


def cache_kimi_for_arxiv_ids(
    arxiv_ids: Iterable[str],
    *,
    force: bool = False,
    timeout: int = DEFAULT_REQUEST_TIMEOUT,
) -> dict[str, int]:
    KIMI_DIR.mkdir(parents=True, exist_ok=True)
    saved = skipped = pending = failed = 0
    for arxiv_id in arxiv_ids:
        path = kimi_cache_path(arxiv_id)
        if path.exists() and not force:
            skipped += 1
            continue
        if fetch_kimi_progress(arxiv_id, timeout=timeout) != "1":
            pending += 1
            continue
        html_text = fetch_kimi_faq_html(arxiv_id, timeout=timeout)
        if not html_text:
            failed += 1
            continue
        path.write_text(html_text, encoding="utf-8", newline="\n")
        saved += 1
    return {"saved": saved, "skipped": skipped, "pending": pending, "failed": failed}


def collect_arxiv_ids_from_news_dir(days_filter: set[str] | None = None) -> list[str]:
    ids: list[str] = []
    seen: set[str] = set()
    for path in sorted(NEWS_DIR.glob("*.md")):
        day_match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\.md", path.name)
        if days_filter and (not day_match or day_match.group(1) not in days_filter):
            continue
        _, items = parse_news_markdown(path.read_text(encoding="utf-8"), day_match.group(1) if day_match else "1970-01-01")
        for arxiv_id in arxiv_ids_from_news_items(items):
            if arxiv_id not in seen:
                seen.add(arxiv_id)
                ids.append(arxiv_id)
    return ids


def fetch_text(url: str, timeout: int = DEFAULT_REQUEST_TIMEOUT, deadline: float | None = None) -> str:
    ensure_within_deadline(deadline)
    request = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    effective_timeout = timeout
    if deadline is not None:
        remaining = max(0.1, deadline - time.monotonic())
        effective_timeout = min(timeout, remaining)
    with urllib.request.urlopen(request, timeout=effective_timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, "ignore")


def today_in_default_tz() -> dt.date:
    return dt.datetime.now(DEFAULT_TZ).date()


def parse_target_date(raw: str | None) -> str:
    if not raw or raw == "today":
        return today_in_default_tz().isoformat()
    try:
        return dt.date.fromisoformat(raw).isoformat()
    except ValueError as exc:
        raise CliError(f"无效日期: {raw!r}，请使用 YYYY-MM-DD") from exc


def candidate_dedupe_key(item: Candidate) -> str:
    arxiv_id = extract_arxiv_id(item.url)
    if arxiv_id:
        return f"arxiv:{arxiv_id}"
    return item.url.rstrip("/")


def merge_candidate_source(existing: Candidate, incoming: Candidate) -> None:
    incoming_source = (incoming.source or "").strip()
    if not incoming_source:
        return
    existing_lower = existing.source.lower()
    for part in re.split(r"\s*/\s*", incoming_source):
        piece = part.strip()
        if piece and piece.lower() not in existing_lower:
            existing.source = f"{existing.source} / {piece}"
            existing_lower = existing.source.lower()


def dedupe_candidates(candidates: Iterable[Candidate]) -> list[Candidate]:
    seen: dict[str, Candidate] = {}
    items: list[Candidate] = []
    for item in candidates:
        key = candidate_dedupe_key(item)
        existing = seen.get(key)
        if existing is not None:
            merge_candidate_source(existing, item)
            continue
        seen[key] = item
        items.append(item)
    return items


def candidate_relevance_score(title: str, summary: str) -> int:
    haystack = f"{title} {summary}".lower()
    score = 0
    for pattern, points in GENERAL_AI_KEYWORD_SCORES:
        if re.search(pattern, haystack, re.IGNORECASE):
            score += points
    return score


def sort_candidates(candidates: Iterable[Candidate]) -> list[Candidate]:
    kind_order = {"official": 0, "media": 1, "paper": 2}
    return sorted(
        candidates,
        key=lambda item: (
            kind_order.get(item.kind, 99),
            -candidate_relevance_score(item.title, item.summary),
            item.title.lower(),
        ),
    )


def clean_html_text(value: str) -> str:
    text = html.unescape(value)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def extract_meta(html_text: str, property_name: str) -> str:
    patterns = [
        rf'<meta[^>]+property=["\']{re.escape(property_name)}["\'][^>]+content=["\']([^"\']+)',
        rf'<meta[^>]+name=["\']{re.escape(property_name)}["\'][^>]+content=["\']([^"\']+)',
        rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']{re.escape(property_name)}["\']',
        rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']{re.escape(property_name)}["\']',
    ]
    for pattern in patterns:
        match = re.search(pattern, html_text, re.IGNORECASE)
        if match:
            return clean_html_text(match.group(1))
    return ""


def normalize_page_date(raw: str) -> str:
    match = re.search(r"(\d{4}-\d{2}-\d{2})", raw)
    if match:
        return match.group(1)
    match = re.search(r"(\d{4}/\d{2}/\d{2})", raw)
    if match:
        return match.group(1).replace("/", "-")
    return raw.strip()


def extract_title_and_summary(page: str) -> tuple[str, str]:
    title = extract_meta(page, "og:title") or extract_meta(page, "twitter:title")
    summary = extract_meta(page, "description") or extract_meta(page, "og:description")
    return title, summary


def extract_published_date(page: str) -> str:
    raw = (
        extract_meta(page, "article:published_time")
        or extract_meta(page, "datePublished")
        or extract_meta(page, "article:modified_time")
        or extract_meta(page, "publish-date")
        or extract_meta(page, "parsely-pub-date")
    )
    return normalize_page_date(raw)


def collect_official_site(
    index_url: str,
    source: str,
    link_pattern: str,
    date_str: str,
    limit: int = 12,
    *,
    timeout: int = DEFAULT_REQUEST_TIMEOUT,
    deadline: float | None = None,
) -> list[Candidate]:
    try:
        index_html = fetch_text(index_url, timeout=timeout, deadline=deadline)
    except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded):
        return []

    urls = []
    for raw_url in re.findall(link_pattern, index_html, re.IGNORECASE):
        absolute = urljoin(index_url, html.unescape(raw_url)).rstrip('/')
        if absolute.startswith('mailto:'):
            continue
        urls.append(absolute)
    urls = sorted(set(urls))[:limit]

    results: list[Candidate] = []
    for url in urls:
        try:
            page = fetch_text(url, timeout=timeout, deadline=deadline)
        except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded):
            continue

        published = extract_published_date(page)
        if published and published != date_str:
            continue

        title, summary = extract_title_and_summary(page)
        if not title:
            continue
        if candidate_relevance_score(title, summary) < 4:
            continue

        results.append(
            Candidate(
                source=source,
                title=title.strip(),
                url=url,
                date=published or date_str,
                summary=summary,
                kind='official',
            )
        )
    return results


def collect_techcrunch(
    date_str: str,
    *,
    timeout: int = DEFAULT_REQUEST_TIMEOUT,
    deadline: float | None = None,
    max_urls: int = 40,
) -> list[Candidate]:
    archive_url = f"https://techcrunch.com/{date_str[:4]}/{date_str[5:7]}/"
    archive_html = fetch_text(archive_url, timeout=timeout, deadline=deadline)
    pattern = rf"https://techcrunch\.com/{date_str[:4]}/{date_str[5:7]}/{date_str[8:10]}/[^\"'\s<>]+"
    urls = sorted(set(re.findall(pattern, archive_html)))[:max_urls]
    results: list[Candidate] = []

    for url in urls:
        try:
            page = fetch_text(url, timeout=timeout, deadline=deadline)
        except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded):
            continue

        title, summary = extract_title_and_summary(page)
        published = extract_published_date(page)

        if not title:
            continue

        if published and published != date_str:
            continue

        if candidate_relevance_score(title, summary) < 4:
            continue

        results.append(
            Candidate(
                source="TechCrunch",
                title=title.replace(" | TechCrunch", "").strip(),
                url=url,
                date=published or date_str,
                summary=summary,
                kind="media",
            )
        )
    return results


def collect_nvidia(
    date_str: str,
    *,
    timeout: int = DEFAULT_REQUEST_TIMEOUT,
    deadline: float | None = None,
    max_urls: int = 25,
) -> list[Candidate]:
    homepage = fetch_text("https://blogs.nvidia.com/", timeout=timeout, deadline=deadline)
    urls = []
    for url in re.findall(r"https://blogs\.nvidia\.com/blog/[^\"'\s<>]+", homepage):
        if any(marker in url for marker in ("/category/", "/tag/")):
            continue
        urls.append(url.rstrip("/"))
    urls = sorted(set(urls))

    results: list[Candidate] = []
    for url in urls[:max_urls]:
        try:
            page = fetch_text(url + "/", timeout=timeout, deadline=deadline)
        except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded):
            continue

        published = extract_published_date(page)
        if published != date_str:
            continue

        title, summary = extract_title_and_summary(page)
        if not title:
            continue

        if candidate_relevance_score(title, summary) < 4:
            continue

        results.append(
            Candidate(
                source="NVIDIA Blog",
                title=title,
                url=url + "/",
                date=published,
                summary=summary,
                kind="official",
            )
        )
    return results


def arxiv_interest_score(title: str, summary: str) -> int:
    haystack = f"{title} {summary}".lower()
    score = 0
    for pattern, points in ARXIV_KEYWORD_SCORES:
        if re.search(pattern, haystack, re.IGNORECASE):
            score += points
    return score


def collect_media_month_archive(
    source: str,
    date_str: str,
    *,
    timeout: int = DEFAULT_REQUEST_TIMEOUT,
    deadline: float | None = None,
    max_urls: int = 40,
) -> list[Candidate]:
    archive_url = f"https://techcrunch.com/{date_str[:4]}/{date_str[5:7]}/"
    try:
        archive_html = fetch_text(archive_url, timeout=timeout, deadline=deadline)
    except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded):
        return []
    pattern = rf"https://techcrunch\.com/{date_str[:4]}/{date_str[5:7]}/{date_str[8:10]}/[^\"'\s<>]+"
    urls = sorted(set(re.findall(pattern, archive_html)))[:max_urls]
    results: list[Candidate] = []
    for url in urls:
        try:
            page = fetch_text(url, timeout=timeout, deadline=deadline)
        except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded):
            continue
        title, summary = extract_title_and_summary(page)
        published = extract_published_date(page)
        if published and published != date_str:
            continue
        if not title:
            continue
        if candidate_relevance_score(title, summary) < 4:
            continue
        results.append(
            Candidate(
                source=source,
                title=title.replace(" | TechCrunch", "").strip(),
                url=url,
                date=published or date_str,
                summary=summary,
                kind="media",
            )
        )
    return results


def collect_history_hints(
    date_str: str,
    *,
    timeout: int = DEFAULT_REQUEST_TIMEOUT,
    deadline: float | None = None,
) -> list[Candidate]:
    results: list[Candidate] = []
    for source, url in HISTORY_HINT_SOURCES:
        if date_str not in url:
            continue
        try:
            page = fetch_text(url, timeout=timeout, deadline=deadline)
        except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded):
            continue
        title, summary = extract_title_and_summary(page)
        published = extract_published_date(page)
        if published and published != date_str:
            continue
        if not title:
            continue
        if candidate_relevance_score(title, summary) < 4:
            continue
        results.append(
            Candidate(
                source=source,
                title=title.replace(" | TechCrunch", "").strip(),
                url=url,
                date=published or date_str,
                summary=summary,
                kind="official" if source != "TechCrunch" else "media",
            )
        )
    return results


def collect_arxiv(
    date_str: str,
    *,
    timeout: int = DEFAULT_REQUEST_TIMEOUT,
    deadline: float | None = None,
    max_items: int = 18,
) -> list[Candidate]:
    target_heading = dt.date.fromisoformat(date_str).strftime("%A, %d %B %Y")
    pages = [
        ("cs.AI", "https://arxiv.org/list/cs.AI/new"),
        ("cs.CL", "https://arxiv.org/list/cs.CL/new"),
        ("cs.LG", "https://arxiv.org/list/cs.LG/new"),
    ]
    results: list[Candidate] = []

    for category_name, url in pages:
        try:
            raw = fetch_text(url, timeout=timeout, deadline=deadline)
        except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded):
            continue

        if target_heading not in raw:
            continue

        article_pattern = re.compile(
            r"<dt>(?P<dt>.*?)</dt>\s*<dd>(?P<dd>.*?)</dd>",
            re.IGNORECASE | re.DOTALL,
        )
        for match in article_pattern.finditer(raw):
            dt_html = match.group("dt")
            dd_html = match.group("dd")
            id_match = re.search(r"/abs/(\d+\.\d+)", dt_html)
            title_match = re.search(
                r"<div class='list-title mathjax'>.*?<span class='descriptor'>Title:</span>\s*(.*?)\s*</div>",
                dd_html,
                re.IGNORECASE | re.DOTALL,
            )
            abstract_match = re.search(
                r"<p class='mathjax'>(.*?)</p>",
                dd_html,
                re.IGNORECASE | re.DOTALL,
            )

            if not id_match or not title_match or not abstract_match:
                continue

            title = clean_html_text(title_match.group(1))
            summary = clean_html_text(abstract_match.group(1))
            if arxiv_interest_score(title, summary) < 4:
                continue

            paper_id = id_match.group(1)
            results.append(
                Candidate(
                    source=f"arXiv ({category_name})",
                    title=title,
                    url=f"https://arxiv.org/abs/{paper_id}",
                    date=date_str,
                    summary=summary,
                    kind="paper",
                )
            )

    results.sort(key=lambda item: (-arxiv_interest_score(item.title, item.summary), item.title))
    return results[:max_items]


def collect_papers_cool(
    date_str: str,
    *,
    timeout: int = DEFAULT_REQUEST_TIMEOUT,
    deadline: float | None = None,
    max_items: int = 18,
) -> list[Candidate]:
    results: list[Candidate] = []
    seen_ids: set[str] = set()

    for category_name, index_url in PAPERS_COOL_CATEGORIES:
        listing_url = f"{index_url}?date={date_str}"
        try:
            raw = fetch_text(listing_url, timeout=timeout, deadline=deadline)
        except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded):
            continue

        date_label = re.search(r'class="date"[^>]*>(.*?)</a>', raw)
        listed_date = clean_html_text(date_label.group(1)) if date_label else ""
        if listed_date and listed_date != date_str:
            continue

        for paper_id in re.findall(r'<div id="(\d{4}\.\d{4,5})" class="panel paper"', raw):
            if paper_id in seen_ids:
                continue
            title_match = re.search(
                rf'id="title-{re.escape(paper_id)}"[^>]*>(.*?)</a>',
                raw,
                re.IGNORECASE | re.DOTALL,
            )
            summary_match = re.search(
                rf'id="summary-{re.escape(paper_id)}"[^>]*>(.*?)</p>',
                raw,
                re.IGNORECASE | re.DOTALL,
            )
            if not title_match:
                continue
            title = clean_html_text(title_match.group(1))
            summary = clean_html_text(summary_match.group(1)) if summary_match else ""
            if arxiv_interest_score(title, summary) < 4:
                continue
            seen_ids.add(paper_id)
            results.append(
                Candidate(
                    source=f"papers.cool ({category_name})",
                    title=title,
                    url=f"https://arxiv.org/abs/{paper_id}",
                    date=date_str,
                    summary=summary,
                    kind="paper",
                )
            )

    results.sort(key=lambda item: (-arxiv_interest_score(item.title, item.summary), item.title))
    return results[:max_items]


def collect_candidates(date_str: str, config: CollectConfig | None = None) -> list[Candidate]:
    config = config or CollectConfig()
    deadline = time.monotonic() + config.budget_seconds if config.budget_seconds > 0 else None
    candidates = []

    for source, index_url, link_pattern in OFFICIAL_SOURCES:
        if deadline is not None and time.monotonic() >= deadline:
            break
        candidates.extend(
            collect_official_site(
                index_url,
                source,
                link_pattern,
                date_str,
                limit=config.max_official_links,
                timeout=config.request_timeout,
                deadline=deadline,
            )
        )

    for source, _template, mode in MEDIA_SOURCES:
        if deadline is not None and time.monotonic() >= deadline:
            break
        if mode == "month-archive":
            candidates.extend(
                collect_media_month_archive(
                    source,
                    date_str,
                    timeout=config.request_timeout,
                    deadline=deadline,
                    max_urls=config.max_media_links,
                )
            )

    if deadline is None or time.monotonic() < deadline:
        candidates.extend(collect_history_hints(date_str, timeout=config.request_timeout, deadline=deadline))
    if deadline is None or time.monotonic() < deadline:
        try:
            candidates.extend(
                collect_techcrunch(
                    date_str,
                    timeout=config.request_timeout,
                    deadline=deadline,
                    max_urls=config.max_media_links,
                )
            )
        except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded):
            pass
    if deadline is None or time.monotonic() < deadline:
        try:
            candidates.extend(
                collect_nvidia(
                    date_str,
                    timeout=config.request_timeout,
                    deadline=deadline,
                    max_urls=config.max_nvidia_links,
                )
            )
        except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded):
            pass
    if deadline is None or time.monotonic() < deadline:
        paper_candidates: list[Candidate] = []
        try:
            paper_candidates.extend(
                collect_papers_cool(
                    date_str,
                    timeout=config.request_timeout,
                    deadline=deadline,
                    max_items=config.max_arxiv_items,
                )
            )
        except (urllib.error.URLError, TimeoutError, CollectDeadlineExceeded):
            pass
        if deadline is None or time.monotonic() < deadline:
            paper_candidates.extend(
                collect_arxiv(
                    date_str,
                    timeout=config.request_timeout,
                    deadline=deadline,
                    max_items=config.max_arxiv_items,
                )
            )
        paper_candidates = dedupe_candidates(paper_candidates)
        paper_candidates.sort(key=lambda item: (-arxiv_interest_score(item.title, item.summary), item.title))
        candidates.extend(paper_candidates[: config.max_arxiv_items])
    return sort_candidates(dedupe_candidates(candidates))


def render_candidates_markdown(candidates: Iterable[Candidate]) -> str:
    groups = [
        ("official", "官方来源"),
        ("media", "媒体来源"),
        ("paper", "论文来源"),
    ]
    lines: list[str] = []
    candidate_list = list(candidates)
    for group_key, group_title in groups:
        group_items = [item for item in candidate_list if item.kind == group_key]
        if not group_items:
            continue
        lines.append(f"## {group_title}")
        lines.append("")
        for index, item in enumerate(group_items, start=1):
            lines.append(f"{index}. [{item.source}] {item.title}")
            lines.append(f"   - date: {item.date}")
            lines.append(f"   - url: {item.url}")
            if item.summary:
                lines.append(f"   - summary: {item.summary}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def build_compact_prompt(date_str: str, candidates: list[Candidate]) -> str:
    lines = [
        f"请生成 `news/{date_str}.md` 的最终内容。",
        "",
        "硬性约束：",
        "- 只输出纯 Markdown，不要解释、前言、代码块。",
        "- 总条数 7 到 20 条。",
        "- 采集结果只是种子，必须补充搜索；优先开放 HTML（arXiv、papers.cool、官方博客、TechCrunch、Reuters）。",
        "- 付费墙/403 只试一次，立刻换源；不要因个别站点拒绝而声称无法搜索。",
        f"- 每条 date 必须是 {date_str}，除非正文明确说明“旧闻在当天继续发酵”的背景。",
        "- 固定分类仅允许：应用/产业、论文、基础设施、安全、生态、开源、观察。",
        "- 至少覆盖：应用/产业、论文、基础设施，并至少有 1 条观察。",
        "- 每条必须包含：标题、source、date、category、url、summary、detail。",
        "- summary 必须是一句话；detail 必须 2 到 4 段。",
        "- 如果 summary 里直接出现固定分类名，category 必须同步包含该标签。",
        "- 观察类最后一段必须显式写：参考来源：来源A；来源B；来源C（至少 2 个）。",
        "",
        "输出结构：",
        f"day: {date_str}",
        "",
        "## 新闻标题",
        "- source: 来源",
        f"- date: {date_str}",
        "- category: 应用/产业",
        "- url: https://example.com",
        "- summary: 一句话摘要",
        "- detail: |",
        "    第一段",
        "",
        "    第二段",
        "",
        "    第三段",
        "",
        "优先参考以下候选；若不足，可补充可信一手来源，但不要编造。",
        "",
    ]

    for index, item in enumerate(candidates, start=1):
        lines.append(f"{index}. [{item.source}] {item.title}")
        lines.append(f"   URL: {item.url}")
        if item.summary:
            lines.append(f"   摘要: {item.summary}")

    return "\n".join(lines).rstrip() + "\n"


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
    return value.replace("\r\n", "\n").replace("\r", "\n")


def normalize_field_value(value: str) -> str:
    normalized = normalize_line_endings(value)
    if re.match(r"^\|(?:\s*\n|$)", normalized):
        body = re.sub(r"^\|\s*\n?", "", normalized, count=1)
        lines = body.split("\n")
        meaningful = [line for line in lines if line.strip()]
        min_indent = min((len(re.match(r"^\s*", line).group(0)) for line in meaningful), default=0)
        cleaned = "\n".join(line[min_indent:] if len(line) >= min_indent else "" for line in lines)
        return cleaned.strip()

    return "\n".join(part.strip() for part in normalized.split("\n")).strip()


def read_field(block: str, key: str) -> str:
    pattern = re.compile(
        rf"(?:^|\n)-\s*{re.escape(key)}:\s*([\s\S]*?)(?=\n-\s*[a-z]+:\s|\n##\s+|$)",
        re.IGNORECASE,
    )
    match = pattern.search(block)
    if not match:
        return ""
    return normalize_field_value(match.group(1))


def parse_news_markdown(raw: str, fallback_day: str) -> tuple[str, list[NewsItem]]:
    normalized = normalize_line_endings(raw)
    day_match = re.search(r"^day:\s*(\d{4}-\d{2}-\d{2})\s*$", normalized, re.MULTILINE)
    day = day_match.group(1) if day_match else fallback_day
    parts = re.split(r"\n##\s+", normalized)
    blocks = []
    for index, part in enumerate(parts):
        if index == 0:
            continue
        blocks.append("## " + part)

    items: list[NewsItem] = []
    for block in blocks:
        title_match = re.search(r"^##\s+(.+)$", block, re.MULTILINE)
        detail = read_field(block, "detail")
        detail_paragraphs = [paragraph.strip() for paragraph in re.split(r"\n\s*\n", detail) if paragraph.strip()]
        categories = [part.strip() for part in read_field(block, "category").split(",") if part.strip()]
        items.append(
            NewsItem(
                title=unescape_news_text(title_match.group(1).strip() if title_match else "无标题"),
                source=unescape_news_text(read_field(block, "source")),
                date=read_field(block, "date") or day,
                category=categories,
                url=read_field(block, "url"),
                summary=unescape_news_text(read_field(block, "summary")),
                detail=[unescape_news_text(paragraph) for paragraph in detail_paragraphs],
            )
        )
    return day, items


def render_news_markdown(day: str, items: list[NewsItem]) -> str:
    blocks = [f"day: {day}", ""]
    for index, item in enumerate(items):
        if index:
            blocks.append("")
        blocks.append(item.render_markdown())
    return "\n".join(blocks).rstrip() + "\n"


def validate_news(day: str, items: list[NewsItem], expected_day: str | None, strict_count: bool = True) -> list[str]:
    errors: list[str] = []
    actual_day = expected_day or day

    if expected_day and day != expected_day:
        errors.append(f"day 头部为 {day}，预期为 {expected_day}")

    if strict_count and not (7 <= len(items) <= 20):
        errors.append(f"新闻条数为 {len(items)}，预期应在 7 到 20 条之间")

    if not any("观察" in item.category for item in items):
        errors.append("缺少至少 1 条“观察”类条目")

    seen_urls: set[str] = set()
    for index, item in enumerate(items, start=1):
        prefix = f"第 {index} 条《{item.title}》"
        if not item.title:
            errors.append(f"{prefix} 缺少标题")
        if not item.source:
            errors.append(f"{prefix} 缺少 source")
        if not item.url:
            errors.append(f"{prefix} 缺少 url")
        if not item.summary:
            errors.append(f"{prefix} 缺少 summary")
        if not item.detail:
            errors.append(f"{prefix} 缺少 detail")
        if expected_day and item.date != actual_day:
            errors.append(f"{prefix} 的 date 为 {item.date}，预期为 {actual_day}")
        is_semianalysis = item.source.strip().lower() == "semianalysis"
        min_detail, max_detail = (3, 6) if is_semianalysis else (2, 4)
        if len(item.detail) < min_detail or len(item.detail) > max_detail:
            errors.append(f"{prefix} 的 detail 段落数为 {len(item.detail)}，预期为 {min_detail} 到 {max_detail} 段")
        if is_semianalysis and not item.url.startswith("internal:semianalysis/"):
            errors.append(f"{prefix} 是 Semianalysis 专题，url 必须是 internal:semianalysis/<稿件文件名不含扩展名>，不要写公开链接")
        if is_semianalysis and re.search(r"https?://", " ".join([item.summary, *item.detail, item.url])):
            errors.append(f"{prefix} 的 Semianalysis 专题不能出现公开链接")
        if "\n" in item.summary:
            errors.append(f"{prefix} 的 summary 不是单句单行")

        invalid_categories = [category for category in item.category if category not in FIXED_CATEGORIES]
        if invalid_categories:
            errors.append(f"{prefix} 含有非法分类：{', '.join(invalid_categories)}")
        if not item.category:
            errors.append(f"{prefix} 缺少 category")

        for category in FIXED_CATEGORIES:
            if category in item.summary and category not in item.category:
                errors.append(f"{prefix} 的 summary 提到了“{category}”，但 category 未包含该标签")

        if "观察" in item.category:
            last_paragraph = item.detail[-1] if item.detail else ""
            if "参考来源：" not in last_paragraph:
                errors.append(f"{prefix} 是观察类，但最后一段未写“参考来源：...”")

        if item.url:
            key = item.url.rstrip("/")
            if key in seen_urls:
                errors.append(f"{prefix} 的 url 与其他条目重复：{item.url}")
            seen_urls.add(key)

    covered = {category for item in items for category in item.category}
    for required in ("应用/产业", "论文", "基础设施"):
        if required not in covered:
            errors.append(f"整体缺少必需分类：{required}")

    return errors


def load_items_from_json(raw: str, expected_day: str) -> tuple[str, list[NewsItem]]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CliError(f"JSON 解析失败：{exc}") from exc

    if not isinstance(payload, dict):
        raise CliError("JSON 顶层必须是对象")

    day = payload.get("day") or expected_day
    items_payload = payload.get("items")
    if not isinstance(items_payload, list):
        raise CliError("JSON 中必须包含 items 数组")

    items: list[NewsItem] = []
    for index, item in enumerate(items_payload, start=1):
        if not isinstance(item, dict):
            raise CliError(f"第 {index} 条 JSON item 不是对象")
        detail = item.get("detail", [])
        if isinstance(detail, str):
            detail = [paragraph.strip() for paragraph in re.split(r"\n\s*\n", normalize_line_endings(detail)) if paragraph.strip()]
        if not isinstance(detail, list):
            raise CliError(f"第 {index} 条 JSON item 的 detail 必须是数组或字符串")
        category = item.get("category", [])
        if isinstance(category, str):
            category = [part.strip() for part in category.split(",") if part.strip()]
        if not isinstance(category, list):
            raise CliError(f"第 {index} 条 JSON item 的 category 必须是数组或字符串")

        items.append(
            NewsItem(
                title=unescape_news_text(str(item.get("title", "")).strip()),
                source=unescape_news_text(str(item.get("source", "")).strip()),
                date=str(item.get("date", day)).strip(),
                category=[str(part).strip() for part in category if str(part).strip()],
                url=str(item.get("url", "")).strip(),
                summary=unescape_news_text(str(item.get("summary", "")).strip()),
                detail=[unescape_news_text(str(part).strip()) for part in detail if str(part).strip()],
            )
        )

    return day, items


def update_manifest(date_str: str) -> None:
    manifest_path = NEWS_DIR / "manifest.js"

    files = [path.name for path in NEWS_DIR.glob("*.md") if path.is_file()]

    def sort_key(name: str) -> tuple[int, str]:
        match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\.md", name)
        if match:
            return (0, match.group(1))
        return (1, name)

    files = sorted(set(files), key=sort_key, reverse=True)
    latest_date = next((name[:-3] for name in files if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", name)), date_str)
    target_version = latest_date.replace("-", "")
    rendered_files = ",\n".join(f"    '{name}'" for name in files)
    content = (
        "window.NEWS_MANIFEST = {\n"
        "  // 每次更新新闻后修改 version，可强制浏览器重新拉取最新资源\n"
        f"  version: '{target_version}',\n"
        "  files: [\n"
        f"{rendered_files}\n"
        "  ]\n"
        "};\n"
    )
    manifest_path.write_text(content, encoding="utf-8", newline="\n")


def read_input_text(path: str | None) -> str:
    if path:
        return pathlib.Path(path).read_text(encoding="utf-8")
    return sys.stdin.read()


def build_collect_config(args: argparse.Namespace) -> CollectConfig:
    return CollectConfig(
        request_timeout=args.request_timeout,
        budget_seconds=args.budget_seconds,
        max_official_links=args.max_official_links,
        max_media_links=args.max_media_links,
        max_nvidia_links=args.max_nvidia_links,
        max_arxiv_items=args.max_arxiv_items,
    )



def list_semianalysis_reports(directory: pathlib.Path) -> list[dict[str, object]]:
    reports: list[dict[str, object]] = []
    if not directory.is_dir():
        return reports
    for path in directory.glob("*.md"):
        match = SEMIANALYSIS_NAME_RE.match(path.name)
        if not match:
            continue
        reports.append(
            {
                "date": match.group("date"),
                "stem": path.stem,
                "path": path,
                "mtime": path.stat().st_mtime,
            }
        )
    reports.sort(key=lambda item: (str(item["date"]), float(item["mtime"])), reverse=True)
    return reports


def semianalysis_already_covered(stem: str, news_dir: pathlib.Path) -> bool:
    needle = f"internal:semianalysis/{stem}"
    for path in news_dir.glob("*.md"):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if needle in text:
            return True
    return False


def extract_semianalysis_excerpt(path: pathlib.Path, limit: int = SEMIANALYSIS_EXCERPT_LIMIT) -> dict[str, str]:
    title = ""
    subtitle = ""
    authors = ""
    published = ""
    chunks: list[str] = []
    size = 0
    with path.open(encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line or line == "---":
                if chunks and not chunks[-1].endswith("\n\n"):
                    chunks.append("\n")
                continue
            if "data:image" in line or line.startswith("!["):
                continue
            if len(line) > 500 and " " not in line[:120]:
                continue
            if line.startswith("- Source:"):
                continue
            if line.startswith("# ") and not title:
                title = line[2:].strip()
                continue
            if line.startswith("- Published:"):
                published = line.split(":", 1)[1].strip()
                continue
            if line.startswith("- Subtitle:"):
                subtitle = line.split(":", 1)[1].strip()
                continue
            if line.startswith("- Authors:"):
                authors = line.split(":", 1)[1].strip()
                continue
            piece = line + "\n"
            if size + len(piece) > limit:
                break
            chunks.append(piece)
            size += len(piece)
    return {
        "title": title,
        "subtitle": subtitle,
        "authors": authors,
        "published": published,
        "excerpt": "".join(chunks).strip(),
    }


def brief_semianalysis_report(report: dict[str, object]) -> dict[str, object]:
    path = report["path"]
    assert isinstance(path, pathlib.Path)
    stem = str(report["stem"])
    meta = extract_semianalysis_excerpt(path)
    return {
        "id": stem,
        "published": meta["published"] or str(report["date"]),
        "title": meta["title"],
        "subtitle": meta["subtitle"],
        "authors": meta["authors"],
        "internal_url": f"internal:semianalysis/{stem}",
        "source": "Semianalysis",
        "excerpt": meta["excerpt"],
    }


def latest_uncovered_semianalysis(news_dir: pathlib.Path, directory: pathlib.Path) -> dict[str, object] | None:
    reports = list_semianalysis_reports(directory)
    if not reports:
        return None
    latest = reports[0]
    if semianalysis_already_covered(str(latest["stem"]), news_dir):
        return None
    return brief_semianalysis_report(latest)


def semianalysis_report_by_stem(directory: pathlib.Path, stem: str) -> dict[str, object] | None:
    needle = stem.removesuffix(".md")
    for report in list_semianalysis_reports(directory):
        if report["stem"] == needle:
            return report
    return None


def cmd_semianalysis_brief(args: argparse.Namespace) -> int:
    directory = pathlib.Path(args.dir) if args.dir else SEMIANALYSIS_DIR
    if args.stem:
        found = semianalysis_report_by_stem(directory, args.stem)
        if found is None:
            payload = {"status": "none", "reason": f"找不到稿件：{args.stem}"}
            text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
            return write_text_command_result(text, args.output)
        if semianalysis_already_covered(str(found["stem"]), NEWS_DIR):
            payload = {"status": "none", "reason": "这篇已经写进过新闻，不要再总结一次。"}
            text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
            return write_text_command_result(text, args.output)
        report = brief_semianalysis_report(found)
    else:
        report = latest_uncovered_semianalysis(NEWS_DIR, directory)
    if report is None:
        payload = {
            "status": "none",
            "reason": "目录里最新一篇 Semianalysis 已经写进过新闻，或目录里没有稿件。今天不要再加 Semianalysis 专题。",
        }
    else:
        payload = {
            "status": "pending",
            "reason": "最新一篇还没总结过。今天的日报里单独加一条专题，写详细一点，source 只写 Semianalysis，url 用 internal_url，不要写公开链接。",
            "report": report,
        }
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    return write_text_command_result(text, args.output)


def cmd_collect(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    candidates = collect_candidates(date_str, build_collect_config(args))
    if args.output:
        output_path = pathlib.Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if args.format == "json":
            output_path.write_text(
                json.dumps([item.to_dict() for item in candidates], ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
        else:
            output_path.write_text(render_candidates_markdown(candidates), encoding="utf-8", newline="\n")

    if args.format == "json":
        json.dump([item.to_dict() for item in candidates], sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    else:
        sys.stdout.write(render_candidates_markdown(candidates))
    return 0


def cmd_prompt(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    candidates = collect_candidates(date_str, build_collect_config(args))
    prompt_candidates = candidates[:18]
    if args.style == "full":
        template = PROMPT_PATH.read_text(encoding="utf-8").replace("{{DATE}}", date_str)
        if prompt_candidates:
            prompt = (
                template.rstrip()
                + "\n\n候选素材（优先参考，可自行补充可信一手来源）：\n\n"
                + render_candidates_markdown(prompt_candidates)
            )
        else:
            prompt = template
    else:
        prompt = build_compact_prompt(date_str, prompt_candidates)
    sys.stdout.write(prompt)
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date) if args.date else None
    raw = read_input_text(args.input)
    input_format = args.input_format
    if input_format == "auto" and args.input:
        suffix = pathlib.Path(args.input).suffix.lower()
        input_format = "json" if suffix == ".json" else "markdown"
    elif input_format == "auto":
        input_format = "markdown"

    if input_format == "json":
        day, items = load_items_from_json(raw, date_str or today_in_default_tz().isoformat())
    else:
        day, items = parse_news_markdown(raw, date_str or today_in_default_tz().isoformat())

    errors = validate_news(day, items, date_str, strict_count=not args.allow_any_count)
    if errors:
        for error in errors:
            print(f"- {error}")
        return 1

    print(f"验证通过：day={day}，items={len(items)}")
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    raw = read_input_text(args.input)
    input_format = args.input_format
    if input_format == "auto" and args.input:
        suffix = pathlib.Path(args.input).suffix.lower()
        input_format = "json" if suffix == ".json" else "markdown"
    elif input_format == "auto":
        input_format = "markdown"

    if input_format == "json":
        day, items = load_items_from_json(raw, date_str)
        markdown = render_news_markdown(day, items)
    else:
        day, items = parse_news_markdown(raw, date_str)
        markdown = render_news_markdown(day, items)

    errors = validate_news(day, items, date_str, strict_count=not args.allow_any_count)
    if errors and not args.force:
        raise CliError("发布失败，校验未通过：\n" + "\n".join(f"- {error}" for error in errors))

    news_path = NEWS_DIR / f"{date_str}.md"
    news_path.write_text(markdown, encoding="utf-8", newline="\n")
    update_manifest(date_str)

    rebuild_result = static_pipeline.rebuild_static_outputs(
        ROOT,
        window_days=args.window_days,
        kg_llm_dir=pathlib.Path(args.kg_llm_dir) if args.kg_llm_dir else None,
        insight_input_dir=pathlib.Path(args.insight_input_dir) if args.insight_input_dir else None,
    )

    print(f"已写入 {news_path}")
    print(f"已更新 {(NEWS_DIR / 'manifest.js')}")
    print_rebuild_summary(rebuild_result)
    kimi_stats = cache_kimi_for_arxiv_ids(arxiv_ids_from_news_items(items))
    print(
        "已缓存 Kimi 总结："
        f"写入 {kimi_stats['saved']}，已有 {kimi_stats['skipped']}，"
        f"未生成 {kimi_stats['pending']}，失败 {kimi_stats['failed']}"
    )
    if errors:
        print("注意：已使用 --force 发布，以下校验问题仍然存在：")
        for error in errors:
            print(f"- {error}")
    return 0


def print_rebuild_summary(result: dict) -> None:
    topics = result.get("clue_topics", {})
    km = result.get("knowledge_map", {})
    print(f"KG 日产物数：{len(result.get('kg_payloads', {}))}")
    print(
        "线索主题：" + "，".join(f"{payload['topic']['title']} {payload['stats']['items']} 条" for payload in topics.values())
        if topics
        else "线索主题：0"
    )
    print(f"知识簇：{len(km.get('clusters', []))} 个（锚定 {km.get('map_date', '-')}，数据截至 {km.get('as_of', '-')}）")
    print(f"周报数：{len(result.get('insight_reports', {}))}")


def optional_path(value: str | None) -> pathlib.Path | None:
    return pathlib.Path(value) if value else None


def print_errors_and_exit(errors: list[str], ok_message: str) -> int:
    if errors:
        for error in errors:
            print(f"- {error}")
        return 1
    print(ok_message)
    return 0


def require_date_or_all(args: argparse.Namespace) -> tuple[str | None, set[str] | None]:
    if getattr(args, "all", False):
        return None, None
    if not getattr(args, "date", None):
        raise CliError("请提供 --date YYYY-MM-DD，或使用 --all")
    date_str = parse_target_date(args.date)
    return date_str, {date_str}


def write_text_command_result(text: str, output: str | None) -> int:
    output_path = pathlib.Path(output) if output else None
    static_pipeline.write_text_output(text, output_path)
    if not output:
        sys.stdout.write(text)
    elif sys.stdout.isatty():
        print(f"已写入 {output_path}")
    return 0


def cmd_kimi_fetch(args: argparse.Namespace) -> int:
    if getattr(args, "all", False):
        arxiv_ids = collect_arxiv_ids_from_news_dir()
    elif args.date:
        date_str = parse_target_date(args.date)
        arxiv_ids = collect_arxiv_ids_from_news_dir({date_str})
    else:
        raise CliError("请提供 --date YYYY-MM-DD，或使用 --all")
    stats = cache_kimi_for_arxiv_ids(arxiv_ids, force=bool(args.force), timeout=args.request_timeout)
    print(f"目标 arXiv 编号：{len(arxiv_ids)}")
    print(f"写入 {stats['saved']}，已有 {stats['skipped']}，papers.cool 尚未生成 {stats['pending']}，失败 {stats['failed']}")
    return 0


def cmd_kg_prompt(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    text = static_pipeline.render_kg_prompt(ROOT, date_str)
    return write_text_command_result(text, args.output)


def cmd_kg_audit(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    report = kg_audit.audit_day(
        ROOT,
        date_str,
        kg_llm_dir=pathlib.Path(args.kg_llm_dir) if args.kg_llm_dir else None,
    )
    if args.log:
        kg_audit.append_quality_log(ROOT, report)
    if args.format == "json":
        text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    else:
        text = kg_audit.format_report(report, ROOT)
    write_text_command_result(text, args.output)
    return 0 if report["passed"] or not args.strict else 1


def cmd_kg_review_prompt(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    kg_llm_dir = pathlib.Path(args.kg_llm_dir) if args.kg_llm_dir else None
    try:
        report = kg_audit.audit_day(ROOT, date_str, kg_llm_dir=kg_llm_dir)
        audit_report = kg_audit.format_report(report, ROOT)
    except (FileNotFoundError, ValueError) as error:
        audit_report = f"（审计未能运行：{error}）"
    text = static_pipeline.render_kg_review_prompt(
        ROOT,
        date_str,
        round_no=args.round,
        output_path=args.output_path,
        audit_report=audit_report,
        kg_llm_dir=kg_llm_dir,
    )
    return write_text_command_result(text, args.output)


def cmd_kg_lessons_update(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    review_path = pathlib.Path(args.review)
    if not review_path.exists():
        print(f"审查报告不存在：{review_path}", file=sys.stderr)
        return 1
    try:
        payload = json.loads(review_path.read_text(encoding="utf-8"))
    except ValueError as error:
        print(f"审查报告不是合法 JSON，跳过经验沉淀：{error}", file=sys.stderr)
        payload = {}
    lessons = [str(item) for item in payload.get("lessons", []) if str(item).strip()]
    if lessons:
        stats = static_pipeline.merge_kg_lessons(ROOT, lessons, date_str)
        print(f"近期经验已更新：新增 {stats['added']} 条，归档 {stats['dropped']} 条，当前 {stats['total']} 条")
    else:
        print("本轮审查没有提炼出新规则，近期经验保持不变")
    canonical = static_pipeline.update_canonical_table(ROOT, date_str)
    print(f"规范名对照表：新增 {len(canonical['added'])} 行{('（' + '、'.join(canonical['added']) + '）') if canonical['added'] else ''}，共 {canonical['total']} 行")
    return 0


def cmd_kg_canonical_update(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    canonical = static_pipeline.update_canonical_table(ROOT, date_str)
    print(f"规范名对照表：新增 {len(canonical['added'])} 行{('（' + '、'.join(canonical['added']) + '）') if canonical['added'] else ''}，共 {canonical['total']} 行")
    return 0


def cmd_kg_review_gate(args: argparse.Namespace) -> int:
    """审稿通过标准：没有 high 级问题。medium/low 进经验库和次日反馈，不再触发下一轮。"""
    review_path = pathlib.Path(args.review)
    result = {"accept": False, "verdict": "", "high": 0, "medium": 0, "low": 0, "quality_score": None, "reason": ""}
    try:
        payload = json.loads(review_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        result["reason"] = f"审查报告不可读：{error}"
    else:
        severities = [str((finding or {}).get("severity") or "").lower() for finding in payload.get("findings", []) if isinstance(finding, dict)]
        result.update(
            verdict=str(payload.get("verdict") or ""),
            high=severities.count("high"),
            medium=severities.count("medium"),
            low=severities.count("low"),
            quality_score=payload.get("quality_score"),
        )
        result["accept"] = result["high"] == 0
        result["reason"] = "无 high 级问题" if result["accept"] else f"{result['high']} 个 high 级问题"
    print(json.dumps(result, ensure_ascii=False))
    return 0


def cmd_kg_build(args: argparse.Namespace) -> int:
    date_str, days_filter = require_date_or_all(args)
    payloads = static_pipeline.build_kg_artifacts(
        ROOT,
        days_filter=days_filter,
        window_days=args.window_days,
        kg_llm_dir=optional_path(args.kg_llm_dir),
        kg_llm_input=optional_path(args.input),
    )
    print(f"已更新 KG 产物目录：{ROOT / 'kg'}")
    if date_str:
        print(f"目标日期：{date_str}")
    print(f"当前已生成 {len(payloads)} 份 KG 日产物")
    return 0


def cmd_insight_prompt(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    text = weekly_insights.render_insight_prompt(ROOT, date_str, window_days=args.window_days)
    return write_text_command_result(text, args.output)


def cmd_insight_validate(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    return print_errors_and_exit(weekly_insights.validate_insight(ROOT, date_str), f"周报校验通过：insight_llm/{date_str}.json")


def cmd_cluster_prompt(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    return write_text_command_result(knowledge_map.render_cluster_prompt(ROOT, date_str), args.output)


def cmd_cluster_validate(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    return print_errors_and_exit(knowledge_map.validate_labels(ROOT, date_str), f"知识簇命名校验通过：{knowledge_map.LABELS_DIR / (date_str + '.json')}")


def cmd_clue_build(args: argparse.Namespace) -> int:
    payloads = clue_topics.build_clue_artifacts(ROOT)
    for topic_id, payload in payloads.items():
        stats = payload["stats"]
        summary = payload.get("summary") or {}
        print(f"- {topic_id}：{stats['items']} 条（新闻 {stats['news']} / 论文 {stats['papers']}），{payload['status']}，总结 {summary.get('generated_at') or '无'}")
    return 0


def cmd_clue_validate(args: argparse.Namespace) -> int:
    try:
        config = clue_topics.load_topic_config(ROOT)
    except ValueError as error:
        return print_errors_and_exit([f"clues/topics.json 不是合法 JSON：{error}"], "")
    topics, errors = clue_topics.validate_topics(config)
    for topic_id, payload in clue_topics.load_topic_payloads(ROOT).items():
        errors.extend(f"{topic_id}: 总结证据问题：{problem}" for problem in payload.get("summary_problems", []))
    return print_errors_and_exit(errors, f"主题配置校验通过：{len(topics)} 个主题")


def cmd_clue_summary_plan(args: argparse.Namespace) -> int:
    plan = clue_topics.summary_plan(ROOT, force=args.force)
    if args.format == "json":
        print(json.dumps(plan, ensure_ascii=False))
    else:
        for entry in plan:
            print(f"{entry['topic_id']}\t{entry['items']}\t{entry['reason']}")
    return 0


def cmd_clue_summary_prompt(args: argparse.Namespace) -> int:
    today = parse_target_date(args.date)
    return write_text_command_result(clue_topics.render_summary_prompt(ROOT, args.topic, today=today), args.output)


def cmd_clue_summary_validate(args: argparse.Namespace) -> int:
    return print_errors_and_exit(clue_topics.validate_summary_file(ROOT, args.topic), f"主题总结校验通过：clue_llm/{args.topic}.json")


def cmd_clue_topic_candidates(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    payload = clue_topics.topic_candidates(ROOT, date_str) if not args.status_only else {"status": clue_topics.month_status(ROOT, date_str)}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_clue_topic_prompt(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    return write_text_command_result(clue_topics.render_proposal_prompt(ROOT, date_str), args.output)


def cmd_clue_topic_add(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    try:
        proposal = json.loads(pathlib.Path(args.proposal).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise CliError(f"无法读取主题提案：{error}") from error
    result = clue_topics.add_topic(ROOT, proposal, added_by=args.added_by, date_str=date_str, dry_run=args.dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["errors"]:
        return 2
    if result["added"]:
        clue_topics.build_clue_artifacts(ROOT)
        print(f"已添加主题 {result['topic_id']} 并重建线索树")
    return 0


def cmd_clue_topic_log(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date)
    considered = [part.strip() for part in (args.considered or "").split(",") if part.strip()]
    result = clue_topics.log_no_topic(ROOT, date_str, args.reason, considered)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("logged") else 2


def cmd_insight_build(args: argparse.Namespace) -> int:
    return cmd_repair_static(args)


def cmd_memory_refresh(args: argparse.Namespace) -> int:
    date_str = parse_target_date(args.date) if args.date else None
    payloads = static_pipeline.refresh_memory(ROOT, end_day=date_str, window_days=args.window_days)
    print(f"已更新 {(ROOT / 'memory' / 'recent.json')}")
    print(f"已更新 {(ROOT / 'memory' / 'archive.json')}")
    print(f"近期详细信号数：{len(payloads['recent'].get('signals', []))}")
    print(f"长期压缩周期数：{len(payloads['archive'].get('periods', []))}")
    return 0


def cmd_repair_static(args: argparse.Namespace) -> int:
    result = static_pipeline.rebuild_static_outputs(
        ROOT,
        window_days=args.window_days,
        kg_llm_dir=optional_path(getattr(args, "kg_llm_dir", None)),
        insight_input_dir=optional_path(getattr(args, "insight_input_dir", None) or getattr(args, "input_dir", None)),
    )
    print(f"已重建静态产物：{ROOT / 'kg'}、{ROOT / 'clues'}、{ROOT / 'insights'}、{ROOT / 'memory'}")
    print_rebuild_summary(result)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="AI Daily 日报辅助脚本：抓候选、生成 prompt、校验并发布新闻。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(
            """\
            示例：
              python scripts/ai_daily.py collect --date 2026-03-17
              python scripts/ai_daily.py prompt --date 2026-03-17 > prompt.txt
              python scripts/ai_daily.py validate --input news/2026-03-17.md
              python scripts/ai_daily.py publish --date 2026-03-17 --input draft.md
              python scripts/ai_daily.py kg-prompt --date 2026-03-17 > kg-prompt.md
              python scripts/ai_daily.py kg-audit --date 2026-03-17 --log
              python scripts/ai_daily.py insight-prompt --date 2026-03-17 > insights-prompt.md
              python scripts/ai_daily.py insight-build --date 2026-03-17
              python scripts/ai_daily.py repair-static
            """
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    collect_parser = subparsers.add_parser("collect", help="抓取当天候选新闻")
    collect_parser.add_argument("--date", help="目标日期，格式 YYYY-MM-DD，默认 Europe/London 的今天")
    collect_parser.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="输出格式",
    )
    collect_parser.add_argument("--output", help="可选：把结果额外写入文件")
    collect_parser.add_argument("--request-timeout", type=int, default=DEFAULT_REQUEST_TIMEOUT, help="单个网络请求超时秒数")
    collect_parser.add_argument("--budget-seconds", type=int, default=DEFAULT_COLLECT_BUDGET_SECONDS, help="整轮抓取总预算秒数；超时后跳过剩余慢源")
    collect_parser.add_argument("--max-official-links", type=int, default=20, help="每个官方源最多检查多少链接")
    collect_parser.add_argument("--max-media-links", type=int, default=80, help="媒体归档最多检查多少链接")
    collect_parser.add_argument("--max-nvidia-links", type=int, default=40, help="NVIDIA 首页最多检查多少链接")
    collect_parser.add_argument("--max-arxiv-items", type=int, default=30, help="arXiv 最多保留多少条论文")
    collect_parser.set_defaults(func=cmd_collect)

    semianalysis_parser = subparsers.add_parser(
        "semianalysis-brief",
        help="列出尚未写进新闻的最新一篇 Semianalysis 内部稿",
    )
    semianalysis_parser.add_argument("--dir", help="稿件目录，默认 /root/Semianalysis/Reports-MD")
    semianalysis_parser.add_argument("--stem", help="指定某一篇的文件名（可带或不带 .md）；日常自动任务不要传，默认只取最新未写过的一篇")
    semianalysis_parser.add_argument("--output", help="可选：写入 JSON 文件")
    semianalysis_parser.set_defaults(func=cmd_semianalysis_brief)

    prompt_parser = subparsers.add_parser("prompt", help="生成给 AI 的 prompt")
    prompt_parser.add_argument("--date", help="目标日期，格式 YYYY-MM-DD，默认 Europe/London 的今天")
    prompt_parser.add_argument(
        "--style",
        choices=("compact", "full"),
        default="compact",
        help="compact 为精简提示词，full 为 PROMPT.md 原文加候选素材",
    )
    prompt_parser.add_argument("--request-timeout", type=int, default=DEFAULT_REQUEST_TIMEOUT, help="单个网络请求超时秒数")
    prompt_parser.add_argument("--budget-seconds", type=int, default=DEFAULT_COLLECT_BUDGET_SECONDS, help="整轮抓取总预算秒数；超时后跳过剩余慢源")
    prompt_parser.add_argument("--max-official-links", type=int, default=20, help="每个官方源最多检查多少链接")
    prompt_parser.add_argument("--max-media-links", type=int, default=80, help="媒体归档最多检查多少链接")
    prompt_parser.add_argument("--max-nvidia-links", type=int, default=40, help="NVIDIA 首页最多检查多少链接")
    prompt_parser.add_argument("--max-arxiv-items", type=int, default=30, help="arXiv 最多保留多少条论文")
    prompt_parser.set_defaults(func=cmd_prompt)

    validate_parser = subparsers.add_parser("validate", help="校验日报 Markdown 或 JSON")
    validate_parser.add_argument("--date", help="目标日期，格式 YYYY-MM-DD")
    validate_parser.add_argument("--input", help="输入文件路径；不传则从 stdin 读取")
    validate_parser.add_argument(
        "--input-format",
        choices=("auto", "markdown", "json"),
        default="auto",
        help="输入格式",
    )
    validate_parser.add_argument(
        "--allow-any-count",
        action="store_true",
        help="不强制限制 7 到 20 条",
    )
    validate_parser.set_defaults(func=cmd_validate)

    publish_parser = subparsers.add_parser("publish", help="发布日报并更新 manifest")
    publish_parser.add_argument("--date", required=True, help="目标日期，格式 YYYY-MM-DD")
    publish_parser.add_argument("--input", help="输入文件路径；不传则从 stdin 读取")
    publish_parser.add_argument(
        "--input-format",
        choices=("auto", "markdown", "json"),
        default="auto",
        help="输入格式",
    )
    publish_parser.add_argument(
        "--allow-any-count",
        action="store_true",
        help="不强制限制 7 到 20 条",
    )
    publish_parser.add_argument(
        "--force",
        action="store_true",
        help="即使校验失败也继续写入文件和 manifest",
    )
    publish_parser.add_argument("--window-days", type=int, default=30, help="滚动窗口天数，默认 30")
    publish_parser.add_argument("--kg-llm-dir", help="可选：按天存放 KG LLM 抽取 JSON 的目录")
    publish_parser.add_argument("--insight-input-dir", help="可选：按天存放洞察 Agent JSON 输出的目录")
    publish_parser.set_defaults(func=cmd_publish)

    kimi_parser = subparsers.add_parser("kimi-fetch", help="从 papers.cool 缓存已生成的 Kimi 论文 FAQ")
    kimi_parser.add_argument("--date", help="目标日期，格式 YYYY-MM-DD")
    kimi_parser.add_argument("--all", action="store_true", help="处理全部已发布新闻中的 arXiv 论文")
    kimi_parser.add_argument("--force", action="store_true", help="覆盖已有 kimi/*.html 缓存")
    kimi_parser.add_argument("--request-timeout", type=int, default=DEFAULT_REQUEST_TIMEOUT, help="单个网络请求超时秒数")
    kimi_parser.set_defaults(func=cmd_kimi_fetch)

    kg_prompt_parser = subparsers.add_parser("kg-prompt", help="生成知识图谱抽取 prompt")
    kg_prompt_parser.add_argument("--date", required=True, help="目标日期，格式 YYYY-MM-DD")
    kg_prompt_parser.add_argument("--output", help="可选：写入 prompt 文件")
    kg_prompt_parser.set_defaults(func=cmd_kg_prompt)

    kg_audit_parser = subparsers.add_parser("kg-audit", help="审计 KG 抽取质量并打分")
    kg_audit_parser.add_argument("--date", required=True, help="目标日期，格式 YYYY-MM-DD")
    kg_audit_parser.add_argument("--kg-llm-dir", help="可选：按天存放 KG LLM 抽取 JSON 的目录，默认 kg_llm")
    kg_audit_parser.add_argument("--format", choices=["text", "json"], default="text", help="输出格式")
    kg_audit_parser.add_argument("--log", action="store_true", help="把本次得分写入 kg_llm/quality-log.jsonl")
    kg_audit_parser.add_argument("--strict", action="store_true", help="未达及格线时返回非零退出码")
    kg_audit_parser.add_argument("--output", help="可选：写入报告文件")
    kg_audit_parser.set_defaults(func=cmd_kg_audit)

    kg_review_parser = subparsers.add_parser("kg-review-prompt", help="生成给审稿代理的 KG 审查 prompt")
    kg_review_parser.add_argument("--date", required=True, help="目标日期，格式 YYYY-MM-DD")
    kg_review_parser.add_argument("--round", type=int, default=1, help="第几轮审查，默认 1")
    kg_review_parser.add_argument("--output-path", required=True, help="审稿代理应写入的审查报告路径")
    kg_review_parser.add_argument("--kg-llm-dir", help="可选：按天存放 KG LLM 抽取 JSON 的目录，默认 kg_llm")
    kg_review_parser.add_argument("--output", help="可选：写入 prompt 文件")
    kg_review_parser.set_defaults(func=cmd_kg_review_prompt)

    kg_lessons_parser = subparsers.add_parser("kg-lessons-update", help="把审查报告里的规则并入近期经验层，并按高频实体扩充规范名对照表")
    kg_lessons_parser.add_argument("--date", required=True, help="目标日期，格式 YYYY-MM-DD")
    kg_lessons_parser.add_argument("--review", required=True, help="审稿代理产出的审查报告 JSON 路径")
    kg_lessons_parser.set_defaults(func=cmd_kg_lessons_update)

    kg_canonical_parser = subparsers.add_parser("kg-canonical-update", help="只按近 30 天高频实体扩充规范名对照表")
    kg_canonical_parser.add_argument("--date", required=True, help="目标日期，格式 YYYY-MM-DD")
    kg_canonical_parser.set_defaults(func=cmd_kg_canonical_update)

    kg_gate_parser = subparsers.add_parser("kg-review-gate", help="按「无 high 级问题」判定审稿是否通过，输出 JSON")
    kg_gate_parser.add_argument("--review", required=True, help="审查报告 JSON 路径")
    kg_gate_parser.set_defaults(func=cmd_kg_review_gate)

    clue_build_parser = subparsers.add_parser("clue-build", help="按 clues/topics.json 重建技术主题线索树")
    clue_build_parser.set_defaults(func=cmd_clue_build)

    clue_validate_parser = subparsers.add_parser("clue-validate", help="校验主题配置（含 Hermes 每月最多 1 个）与总结证据")
    clue_validate_parser.set_defaults(func=cmd_clue_validate)

    clue_plan_parser = subparsers.add_parser("clue-summary-plan", help="列出需要（重新）生成趋势总结的主题")
    clue_plan_parser.add_argument("--force", action="store_true", help="内容够数的主题全部列出")
    clue_plan_parser.add_argument("--format", choices=["text", "json"], default="text", help="输出格式")
    clue_plan_parser.set_defaults(func=cmd_clue_summary_plan)

    clue_prompt_parser = subparsers.add_parser("clue-summary-prompt", help="生成某个主题的趋势总结 prompt")
    clue_prompt_parser.add_argument("--topic", required=True, help="主题 id")
    clue_prompt_parser.add_argument("--date", help="今天的日期（写进 generated_at），默认 Europe/London 今天")
    clue_prompt_parser.add_argument("--output", help="可选：写入 prompt 文件")
    clue_prompt_parser.set_defaults(func=cmd_clue_summary_prompt)

    clue_summary_validate_parser = subparsers.add_parser("clue-summary-validate", help="校验 clue_llm/<topic>.json")
    clue_summary_validate_parser.add_argument("--topic", required=True, help="主题 id")
    clue_summary_validate_parser.set_defaults(func=cmd_clue_summary_validate)

    clue_candidates_parser = subparsers.add_parser("clue-topic-candidates", help="本月是否该评估自动加主题，以及近 90 天未被覆盖的高频线索")
    clue_candidates_parser.add_argument("--date", help="目标日期，默认 Europe/London 今天")
    clue_candidates_parser.add_argument("--status-only", action="store_true", help="只输出本月评估状态")
    clue_candidates_parser.set_defaults(func=cmd_clue_topic_candidates)

    clue_topic_prompt_parser = subparsers.add_parser("clue-topic-prompt", help="生成给 Hermes 的月度主题评估 prompt")
    clue_topic_prompt_parser.add_argument("--date", help="目标日期，默认 Europe/London 今天")
    clue_topic_prompt_parser.add_argument("--output", help="可选：写入 prompt 文件")
    clue_topic_prompt_parser.set_defaults(func=cmd_clue_topic_prompt)

    clue_add_parser = subparsers.add_parser("clue-topic-add", help="添加主题；Hermes 添加时强制每月最多 1 个并检查显著门槛")
    clue_add_parser.add_argument("--proposal", required=True, help="主题提案 JSON 路径")
    clue_add_parser.add_argument("--added-by", choices=sorted(clue_topics.ADDED_BY), default="user", help="user 或 hermes")
    clue_add_parser.add_argument("--date", help="添加日期，默认 Europe/London 今天")
    clue_add_parser.add_argument("--dry-run", action="store_true", help="只检查门槛，不写入")
    clue_add_parser.set_defaults(func=cmd_clue_topic_add)

    clue_log_parser = subparsers.add_parser("clue-topic-log", help="记录本月评估结论为「不新增主题」")
    clue_log_parser.add_argument("--date", help="评估日期，默认 Europe/London 今天")
    clue_log_parser.add_argument("--reason", required=True, help="为什么本月不加")
    clue_log_parser.add_argument("--considered", help="考虑过的候选，逗号分隔")
    clue_log_parser.set_defaults(func=cmd_clue_topic_log)

    cluster_prompt_parser = subparsers.add_parser("cluster-prompt", help="生成知识簇命名与综合结论的 prompt")
    cluster_prompt_parser.add_argument("--date", required=True, help="知识簇地图的锚定日期（周报日期）")
    cluster_prompt_parser.add_argument("--output", help="可选：写入 prompt 文件")
    cluster_prompt_parser.set_defaults(func=cmd_cluster_prompt)

    cluster_validate_parser = subparsers.add_parser("cluster-validate", help="校验 insight_llm/clusters/<date>.json")
    cluster_validate_parser.add_argument("--date", required=True, help="锚定日期")
    cluster_validate_parser.set_defaults(func=cmd_cluster_validate)

    kg_build_parser = subparsers.add_parser("kg-build", help="生成静态 KG 日产物")
    kg_build_parser.add_argument("--date", help="目标日期，格式 YYYY-MM-DD")
    kg_build_parser.add_argument("--all", action="store_true", help="重建全部 KG 日产物")
    kg_build_parser.add_argument("--window-days", type=int, default=30, help="滚动窗口天数，默认 30")
    kg_build_parser.add_argument("--input", help="可选：单日 KG LLM JSON 输入")
    kg_build_parser.add_argument("--kg-llm-dir", help="可选：按天存放 KG LLM 抽取 JSON 的目录")
    kg_build_parser.set_defaults(func=cmd_kg_build)

    insight_prompt_parser = subparsers.add_parser("insight-prompt", help="生成周报 prompt（本周文章 + 知识簇 + 主题新增）")
    insight_prompt_parser.add_argument("--date", required=True, help="周报日期（通常是最新一天的新闻日期）")
    insight_prompt_parser.add_argument("--window-days", type=int, default=7, help="周报覆盖天数，默认 7")
    insight_prompt_parser.add_argument("--output", help="可选：写入 prompt 文件")
    insight_prompt_parser.set_defaults(func=cmd_insight_prompt)

    insight_validate_parser = subparsers.add_parser("insight-validate", help="校验 insight_llm/<date>.json 周报")
    insight_validate_parser.add_argument("--date", required=True, help="周报日期")
    insight_validate_parser.set_defaults(func=cmd_insight_validate)

    insight_build_parser = subparsers.add_parser("insight-build", help="同 repair-static（保留旧命令名）")
    insight_build_parser.add_argument("--date", help="兼容旧参数，已忽略")
    insight_build_parser.add_argument("--all", action="store_true", help="兼容旧参数，已忽略")
    insight_build_parser.add_argument("--window-days", type=int, default=30, help="记忆窗口天数，默认 30")
    insight_build_parser.add_argument("--input-dir", help="可选：周报 LLM 输出目录，默认 insight_llm")
    insight_build_parser.add_argument("--kg-llm-dir", help="可选：KG LLM 抽取目录，默认 kg_llm")
    insight_build_parser.set_defaults(func=cmd_insight_build)

    memory_refresh_parser = subparsers.add_parser("memory-refresh", help="刷新近期/长期记忆静态文件")
    memory_refresh_parser.add_argument("--date", help="可选：以该日期作为记忆窗口终点，格式 YYYY-MM-DD")
    memory_refresh_parser.add_argument("--window-days", type=int, default=30, help="近期详细记忆窗口天数，默认 30")
    memory_refresh_parser.set_defaults(func=cmd_memory_refresh)

    repair_parser = subparsers.add_parser("repair-static", help="重建全部静态产物：日 KG、线索主题树、知识簇地图、周报、记忆")
    repair_parser.add_argument("--window-days", type=int, default=30, help="记忆窗口天数，默认 30")
    repair_parser.add_argument("--kg-llm-dir", help="可选：KG LLM 抽取目录，默认 kg_llm")
    repair_parser.add_argument("--insight-input-dir", help="可选：周报 LLM 输出目录，默认 insight_llm")
    repair_parser.set_defaults(func=cmd_repair_static)

    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except CliError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("操作已取消", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
