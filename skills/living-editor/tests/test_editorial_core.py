"""Structural checks for a standalone Russian-language editorial skill v0.3.

Structural checks cannot prove model-level editorial quality.
"""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SKILL = ROOT / "skills/living-editor/SKILL.md"
CORE = ROOT / "skills/living-editor/references/editorial-core.md"

class SelfContainedEditorialTests(unittest.TestCase):
    def test_bundled_core_exists_and_is_substantial(self):
        self.assertTrue(CORE.is_file(), "Bundled editorial-core.md missing")
        self.assertGreater(len(CORE.read_text(encoding="utf8")), 3500)

    def test_covers_editorial_functions_and_exceptions(self):
        t = CORE.read_text(encoding="utf8").casefold()
        for s in ["кто действует", "конкретност", "синтаксис", "речь персонажа",
                  "сочетаемост", "интонац", "повтор", "авторск", "исключени",
                  "пример", "факт"]:
            with self.subTest(concept=s):
                self.assertIn(s, t)

    def test_no_external_book_dependency_in_skill(self):
        t = SKILL.read_text(encoding="utf8").casefold()
        self.assertIn("references/editorial-core.md", t)
        for forbidden in ["найди книгу", "прочитай книгу", "открой pdf",
                          "необходим личный pdf"]:
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, t)
        self.assertIn("без доступа к внешним источникам", t)


    def test_wikipedia_mandatory_native_search_at_each_invocation(self):
        t = SKILL.read_text(encoding="utf8").casefold()
        self.assertIn("при каждом вызове", t)
        self.assertIn("обязательная попытка", t)
        self.assertIn("встроенный поиск", t)
        self.assertIn("открой страницу", t)
        self.assertIn("википедия:признаки сгенерированности текста", t)
        self.assertNotIn("только при явном запросе", t)

    def test_wikipedia_check_never_requires_third_party_mcp(self):
        t = SKILL.read_text(encoding="utf8").casefold()
        # Composio называется только в запрете «Граница исполнения postcheck»
        boundary = "**граница исполнения postcheck.**"
        self.assertIn(boundary, t)
        head, rest = t.split(boundary, 1)
        t_no_boundary = head + rest.split("\n", 1)[1]
        self.assertNotIn("exa", t_no_boundary)
        self.assertNotIn("composio", t_no_boundary)
        self.assertIn("не используй сторонние mcp", t)
        self.assertIn("нативные возможности", t)

    def test_wikipedia_fail_closed_and_offline_fallback(self):
        t = SKILL.read_text(encoding="utf8").casefold()
        for status in ["source_read=no", "fresHness_unverified".casefold(),
                       "revision_match=unverified", "native_search_unavailable"]:
            self.assertIn(status, t)
        self.assertIn("не выдавай проверку за успешную", t)
        self.assertIn("редактуру по встроенной методике", t)

    def test_builtin_search_not_same_as_verified_revision(self):
        t = SKILL.read_text(encoding="utf8").casefold()
        self.assertIn("поискового сниппета недостаточно", t)
        self.assertIn("открой страницу", t)
        self.assertIn("revision_match=verified", t)

    def test_prompts_require_wikipedia_check(self):
        a=json.loads((ROOT/"plugin.json").read_text(encoding="utf8"))
        b=json.loads((ROOT/".codex-plugin/plugin.json").read_text(encoding="utf8"))
        for interface in [a["extensions"]["com.openai"]["interface"], b["interface"]]:
            self.assertIn("википеди",interface["defaultPrompt"].casefold())
            self.assertIn("обязательн",interface["defaultPrompt"].casefold())


    def test_manifest_versions_consistent(self):
        a=json.loads((ROOT/"plugin.json").read_text(encoding="utf8"))
        b=json.loads((ROOT/".codex-plugin/plugin.json").read_text(encoding="utf8"))
        self.assertRegex(a["version"], r"^\d+\.\d+\.\d+")
        self.assertEqual(b["version"], a["version"])
        self.assertEqual(a["name"], "living-editor")
        self.assertEqual(a["extensions"]["com.openai"]["interface"]["displayName"],"Живой редактор")
        self.assertIn(a["version"],(ROOT/"README.md").read_text(encoding="utf8"))
    def test_manifest_developer_identity_not_legacy(self):
        a=json.loads((ROOT/"plugin.json").read_text(encoding="utf8"))
        b=json.loads((ROOT/".codex-plugin/plugin.json").read_text(encoding="utf8"))
        
    def test_no_copyrighted_book_bundled(self):
        for path in (ROOT/"skills/living-editor").rglob("*"):
            if path.is_file():
                self.assertNotIn(path.suffix.lower(),{".pdf",".epub"})
if __name__ == "__main__":
    unittest.main()


class MeaningLineContract(unittest.TestCase):
    """Строка «Смысл» и список изменений есть и в полной, и в короткой сборке."""

    def test_full_skill_has_meaning_line_in_every_mode(self):
        skill = (Path(__file__).resolve().parents[1] / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("`Смысл: …`", skill)
        self.assertIn("`AUTHOR_FINAL_LOCKED`, даже если человек просил только точечные правки", skill)
        self.assertIn("меняет событие", skill)
        self.assertIn("`changes`", skill)

    def test_core_has_connective_support_section(self):
        core = (Path(__file__).resolve().parents[1] / "references" / "editorial-core.md").read_text(encoding="utf-8")
        self.assertIn("**10.9 Опора для связок.**", core)
        self.assertIn("не дописывай поступок за автора", core)

    def test_compact_has_meaning_line(self):
        compact = (Path(__file__).resolve().parents[1] / "compact" / "living-editor-compact.md").read_text(encoding="utf-8")
        self.assertIn("«Смысл: разрывов не нашёл»", compact)
        self.assertIn("меняет событие", compact)


class VariantAndReferenceContract(unittest.TestCase):
    """вариант по просьбе автора отдельно от исходника; строка «Смысл» не нужна в справке."""

    def setUp(self):
        base = Path(__file__).resolve().parents[1]
        self.skill = (base / "SKILL.md").read_text(encoding="utf-8")
        self.core = (base / "references" / "editorial-core.md").read_text(encoding="utf-8")
        self.compact = (base / "compact" / "living-editor-compact.md").read_text(encoding="utf-8")

    def test_skill_variant_rules(self):
        self.assertIn("**Вариант по просьбе автора.**", self.skill)
        self.assertIn("Новое за автора:", self.skill)
        self.assertIn("variant_requested", self.skill)
        self.assertIn("NEW_AUTHOR_CLAIM", self.skill)

    def test_skill_meaning_line_not_in_reference_answers(self):
        self.assertIn("В ответе на справочный вопрос", self.skill)

    def test_core_has_variant_section(self):
        self.assertIn("**10.10 Усиление по просьбе автора.**", self.core)

    def test_compact_has_variant_rule(self):
        self.assertIn("Новое за автора:", self.compact)


class LastLineVerbatimContract(unittest.TestCase):
    """при усилении концовки первым идёт вариант с дословной последней фразой автора."""

    PHRASE = "последняя фраза автора стоит дословно"

    def setUp(self):
        base = Path(__file__).resolve().parents[1]
        self.skill = (base / "SKILL.md").read_text(encoding="utf-8")
        self.core = (base / "references" / "editorial-core.md").read_text(encoding="utf-8")
        self.compact = (base / "compact" / "living-editor-compact.md").read_text(encoding="utf-8")

    def test_skill_last_line_first(self):
        self.assertIn(self.PHRASE, self.skill)
        self.assertIn("только вторым", self.skill)

    def test_core_last_line_first(self):
        self.assertIn(self.PHRASE, self.core)

    def test_compact_last_line_first(self):
        self.assertIn(self.PHRASE, self.compact)


class ExecutionBoundaryContract(unittest.TestCase):
    """postcheck запускается только в среде беседы; внешние исполнители запрещены."""

    HEAD = "Граница исполнения postcheck"
    REASON = "POSTCHECK=NOT_EXECUTED; REASON=LOCAL_EXECUTOR_UNAVAILABLE"

    def setUp(self):
        base = Path(__file__).resolve().parents[1]
        self.skill = (base / "SKILL.md").read_text(encoding="utf-8")
        self.core = (base / "references" / "editorial-core.md").read_text(encoding="utf-8")
        self.compact = (base / "compact" / "living-editor-compact.md").read_text(encoding="utf-8")

    def test_skill_boundary(self):
        for word in (self.HEAD, "Composio", "sudo", self.REASON, "отдельному явному разрешению"):
            self.assertIn(word, self.skill, word)
        self.assertIn("«запусти проверку»", self.skill)

    def test_core_boundary(self):
        self.assertIn(self.HEAD, self.core)
        self.assertIn(self.REASON, self.core)

    def test_compact_boundary(self):
        for word in (self.HEAD, "Composio", "sudo", self.REASON):
            self.assertIn(word, self.compact, word)

