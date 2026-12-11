"""线索主题、知识簇、KG 审计规则与经验分层的回归测试。

运行：python3 -m unittest discover -s scripts/tests
"""

from __future__ import annotations

import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import ai_daily  # noqa: E402
import clue_topics  # noqa: E402
import kg_audit  # noqa: E402
import knowledge_map  # noqa: E402
import static_pipeline  # noqa: E402

NEWS = """day: 2026-12-01

## Acme 发布推理芯片 Bolt
- source: Example
- date: 2026-12-01
- category: 基础设施
- url: https://example.com/a
- summary: Acme 发布推理芯片 Bolt，并获得 Contoso 投资。
- detail: |
    Acme 发布推理芯片 Bolt，Bolt 由 Acme 开发。

    Contoso 向 Acme 投资 1 亿美元，用于 Bolt 量产。
"""


def topic(topic_id: str, added_by: str = "user", added_at: str = "2026-12-01", keywords: list[str] | None = None) -> dict:
    return {
        "id": topic_id,
        "title": topic_id,
        "added_by": added_by,
        "added_at": added_at,
        "reason": "测试",
        "keywords": keywords or ["speculative decoding", "投机解码", "draft model"],
        "branches": [],
    }


class TopicConfigTests(unittest.TestCase):
    def test_second_hermes_topic_in_same_month_is_rejected(self):
        config = {"topics": [topic("aa", "hermes", "2026-12-02"), topic("bb", "hermes", "2026-12-20"), topic("cc", "hermes", "2027-01-03")]}
        valid, errors = clue_topics.validate_topics(config)
        self.assertEqual([entry["id"] for entry in valid], ["aa", "cc"])
        self.assertTrue(any("每月最多 1 个" in error for error in errors))

    def test_generic_keywords_are_rejected(self):
        _, errors = clue_topics.validate_topics({"topics": [topic("xx", keywords=["AI", "模型", "推理"])]})
        self.assertTrue(any("过泛" in error for error in errors))

    def test_hermes_quota_counts_log_even_after_topic_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "clues").mkdir()
            (root / "news").mkdir()
            (root / "news" / "2026-12-01.md").write_text(NEWS, encoding="utf-8")
            clue_topics.save_topic_config(root, {"topics": []})
            clue_topics.append_auto_topic_log(root, {"month": "2026-12", "date": "2026-12-01", "result": "added", "topic_id": "old"})
            result = clue_topics.add_topic(root, topic("new"), added_by="hermes", date_str="2026-12-15")
            self.assertFalse(result["added"])
            self.assertTrue(any("每月最多 1 个" in error for error in result["errors"]))
            self.assertFalse(clue_topics.month_status(root, "2026-12-15")["due"])
            self.assertTrue(clue_topics.month_status(root, "2027-01-04")["due"])


class MatchingTests(unittest.TestCase):
    def doc(self, head: str, body: str = "", categories: list[str] | None = None, title: str = "") -> dict:
        article = {"article_id": "2026-12-01-0", "date": "2026-12-01", "title": title or head, "summary": "", "source": "s", "url": "", "category": categories or ["论文"]}
        return {"article": article, "head": head, "body": body, "faq": "", "is_paper": True, "observation_only": categories == ["观察"], "digest": bool(clue_topics.DIGEST_TITLE_RE.match(article["title"]))}

    def test_term_variants_and_case(self):
        self.assertTrue(clue_topics.compile_term("KV cache").search("复用 KV-cache 与 KVCache"))
        self.assertFalse(clue_topics.compile_term("AWQ").search("AWQX 方法"))
        self.assertFalse(clue_topics.compile_term("cs:MTP").search("mtp head"))
        self.assertTrue(clue_topics.compile_term("re:quantiz").search("Quantization-aware"))

    def test_body_needs_two_strong_terms_and_digests_are_skipped(self):
        matcher = clue_topics.TopicMatcher(topic("s"))
        self.assertIsNone(matcher.match(self.doc("新模型发布", "顺带提到 speculative decoding")))
        self.assertIsNotNone(matcher.match(self.doc("新模型发布", "支持 speculative decoding 与 draft model")))
        self.assertIsNone(matcher.match(self.doc("观察：8 月 19 日 投机解码与路由", title="观察：8 月 19 日 投机解码与路由")))

    def test_regex_keywords_report_matched_text(self):
        matcher = clue_topics.TopicMatcher(topic("rx", keywords=["re:(?:专家|权重)[^。]{0,12}住在", "SSD 卸载", "expert offloading"]))
        result = matcher.match(self.doc("Edge0 让专家权重住在 SSD 上"))
        self.assertEqual(result["matched"], ["专家权重住在"])

    def test_summary_evidence_must_exist_on_tree(self):
        items = [{"article_id": "2026-12-01-0", "title": "t", "date": "2026-12-01", "kind": "paper"}]
        merged, problems = clue_topics.merge_summary({"summary": "x" * 80, "evidence_article_ids": ["2026-12-01-0", "2026-12-09-9"], "covers_until": "2026-12-01"}, items)
        self.assertEqual([entry["article_id"] for entry in merged["evidence"]], ["2026-12-01-0"])
        self.assertTrue(problems)
        merged, problems = clue_topics.merge_summary({"summary": "x" * 80, "evidence_article_ids": ["2026-12-09-9"]}, items)
        self.assertIsNone(merged)


class AuditRuleTests(unittest.TestCase):
    def test_mechanical_lesson_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "news").mkdir()
            (root / "kg_llm").mkdir()
            (root / "prompts").mkdir()
            (root / "news" / "2026-12-01.md").write_text(NEWS, encoding="utf-8")
            (root / "prompts" / "kg-lessons.md").write_text("# x\n\n## 通用经验\n\n## 实体规范名对照\n\n| 规范名 | type | 常见变体（写进 aliases） |\n| --- | --- | --- |\n| Acme | company | 艾克米 |\n", encoding="utf-8")
            payload = {
                "articles": [
                    {
                        "article_id": "2026-12-01-0",
                        "entities": [
                            {"name": "艾克米", "type": "company", "evidence": ["Acme 发布推理芯片 Bolt"]},
                            {"name": "Bolt", "type": "hardware", "evidence": ["Acme 发布推理芯片 Bolt"]},
                            {"name": "Contoso", "type": "company", "evidence": ["Contoso 向 Acme 投资 1 亿美元"]},
                        ],
                        "events": [{"type": "launch", "label": "发布", "participants": [{"name": "艾克米"}, {"name": "Bolt"}, {"name": "Globex"}], "evidence": ["Acme 发布推理芯片 Bolt"]}],
                        "relations": [
                            {"source": "艾克米", "target": "Bolt", "type": "developed_by", "evidence": ["Bolt 由 Acme 开发"]},
                            {"source": "Contoso", "target": "Bolt", "type": "invests_in", "evidence": ["Contoso 向 Acme 投资 1 亿美元，用于 Bolt 量产"]},
                            {"source": "Contoso", "target": "艾克米", "type": "partnership", "evidence": ["Contoso 向 Acme 投资"]},
                        ],
                        "metrics": [{"name": "投资额", "value": "1 亿美元"}],
                        "why_it_matters": "推理芯片的资本支持说明专用解码硬件正在进入量产阶段。",
                    }
                ]
            }
            (root / "kg_llm" / "2026-12-01.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            report = kg_audit.audit_day(root, "2026-12-01")
            violations = report["stats"]["rule_violations"]
            for key in ("direction_errors", "invests_in_errors", "event_type_relations", "participant_missing", "canonical_violations"):
                self.assertIn(key, violations)
            self.assertLess(report["breakdown"]["rules"], kg_audit.RULES_MAX)


class CanonicalTableTests(unittest.TestCase):
    def test_alias_safety(self):
        self.assertTrue(static_pipeline.safe_canonical_alias("台积电", "TSMC"))
        self.assertFalse(static_pipeline.safe_canonical_alias("GB200", "Blackwell"))
        self.assertFalse(static_pipeline.safe_canonical_alias("Astra", "GPT-6.2 Astra"))
        self.assertFalse(static_pipeline.safe_canonical_alias("混元 Hy5", "Hy4"))

    def test_versioned_variant(self):
        rows = [{"name": "Claude Opus 5.5", "type": "model", "aliases": []}, {"name": "Trainium3SR", "type": "hardware", "aliases": []}]
        self.assertEqual(static_pipeline.versioned_variant_of("Opus 5.5", rows), 0)
        self.assertIsNone(static_pipeline.versioned_variant_of("Trainium3", rows))


class GateAndClusterTests(unittest.TestCase):
    def test_review_gate_accepts_without_high(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "r.json"
            path.write_text(json.dumps({"verdict": "revise", "findings": [{"severity": "medium"}, {"severity": "low"}]}), encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                ai_daily.main(["kg-review-gate", "--review", str(path)])
            self.assertTrue(json.loads(output.getvalue())["accept"])
            path.write_text(json.dumps({"verdict": "revise", "findings": [{"severity": "high"}]}), encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                ai_daily.main(["kg-review-gate", "--review", str(path)])
            self.assertFalse(json.loads(output.getvalue())["accept"])

    def test_entity_overlap_is_order_independent(self):
        units = [{"text": "a", "entities": names} for names in (["Acme", "Bolt"], ["Bolt", "Contoso"], ["Globex"])]
        model = knowledge_map.SimilarityModel(units)
        left, right = {"acme", "bolt"}, {"bolt", "contoso"}
        self.assertEqual(model.entity_overlap(left, right), model.entity_overlap(set(reversed(sorted(left))), right))

    def test_average_linkage_merges_close_pairs_only(self):
        groups = knowledge_map.average_linkage(4, {(0, 1): 0.5, (2, 3): 0.3, (1, 2): 0.02}, threshold=0.1)
        self.assertEqual(sorted(groups), [[0, 1], [2, 3]])


if __name__ == "__main__":
    unittest.main()
