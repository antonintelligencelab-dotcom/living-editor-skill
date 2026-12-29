"""Снимок признаков из статьи Википедии: одна ревизия в ядре, короткой сборке, SKILL.md и скрипте."""
import re
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
REV = "156263406"


def read(rel):
    return (SKILL_DIR / rel).read_text(encoding="utf-8")


class WikiSnapshotTests(unittest.TestCase):
    def test_core_has_snapshot_section(self):
        core = read("references/editorial-core.md")
        self.assertIn(f"### 9.4 Признаки из статьи Википедии · снимок ревизии {REV}", core)
        section = core.split("### 9.4", 1)[1].split("\n## ", 1)[0]
        rows = re.findall(r"(?m)^\| (\d+) \|", section)
        self.assertEqual(rows, [str(i) for i in range(1, len(rows) + 1)])
        self.assertGreaterEqual(len(rows), 12)
        self.assertIn("не доказывает", section)
        self.assertIn("Только для энциклопедических", section)

    def test_same_revision_everywhere(self):
        for rel in ("SKILL.md", "compact/living-editor-compact.md", "scripts/editorial_gate.py"):
            text = read(rel)
            self.assertIn(REV, text, rel)
            others = set(re.findall(r"ревизи\w*\s+(\d{6,})", text)) - {REV}
            self.assertFalse(others, f"{rel}: другая ревизия {others}")

    def test_offline_status_is_not_success(self):
        skill = read("SKILL.md")
        self.assertIn("Снимок не заменяет проверку: это по-прежнему `SOURCE_READ=NO`", skill)
        compact = read("compact/living-editor-compact.md")
        self.assertIn("Источник: проверить не удалось, применён встроенный снимок признаков", compact)

    def test_findings_report_line(self):
        self.assertIn("Признаки: не найдены", read("SKILL.md"))
        self.assertIn("Признаки: не найдены", read("compact/living-editor-compact.md"))


if __name__ == "__main__":
    unittest.main()
