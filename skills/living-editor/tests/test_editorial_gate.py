"""Behavioral unit tests for v0.2 deterministic gate. These SHOULD fail in RED phase."""
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "editorial_gate.py"
spec = importlib.util.spec_from_file_location("editorial_gate", SCRIPT)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

def rules(out):
    return {item["rule_id"] for item in out["issues"]}

class EditorialGateTests(unittest.TestCase):
    def test_meta_intro_at_start_is_flagged(self):
        out = gate.audit_text("Коротко зафиксирую наши договорённости. Оплатил 6 000 рублей.")
        self.assertIn("META_INTRO", rules(out))
        self.assertFalse(out["blocking"])

    def test_korotko_in_ordinary_sentence_is_not_flagged(self):
        out = gate.audit_text("Встреча прошла коротко и по делу.")
        self.assertNotIn("META_INTRO", rules(out))
        self.assertFalse(out["blocking"])

    def test_explicit_author_ban_is_blocking(self):
        out = gate.audit_text("Сегодня коротко зафиксирую договорённости.", author_avoid=["коротко зафиксирую"])
        self.assertIn("AUTHOR_AVOID", rules(out))
        self.assertTrue(out["blocking"])

    def test_nonmatching_author_ban_does_not_infer_preference(self):
        out = gate.audit_text("Коротко отмечу результат.", author_avoid=["коротко зафиксирую"])
        self.assertNotIn("AUTHOR_AVOID", rules(out))

    def test_single_grammatical_em_dash_is_protected(self):
        out = gate.audit_text("Москва — столица России.")
        self.assertNotIn("DASH_DENSITY", rules(out))

    def test_em_dash_overuse_is_warning_not_ban(self):
        out = gate.audit_text("Это — начало. Затем — середина. Конец — результат. Смысл — живой.",
                              genre="статья")
        self.assertIn("DASH_DENSITY", rules(out))
        self.assertFalse(out["blocking"])

    def test_real_inventory_of_three_is_not_pattern_detected(self):
        out = gate.audit_text("Проверили масло, фильтры и антифриз.")
        self.assertEqual(rules(out), set())

    def test_required_literal_missing_blocks(self):
        out = gate.audit_final("Оплатил 6 000 ₽ за 16, 18 и 19 ноября.",
                               "Оплатил 8 000 ₽ за 16, 18 и 19 ноября.",
                               required_literals=["6 000 ₽"])
        self.assertIn("FACT_LITERAL_LOST", rules(out))
        self.assertTrue(out["blocking"])

    def test_nbsp_in_money_does_not_trigger_fact_loss(self):
        out = gate.audit_final("6 000 ₽", "6\u00a0000 ₽",
                               required_literals=["6 000 ₽"])
        self.assertNotIn("FACT_LITERAL_LOST", rules(out))
        self.assertFalse(out["blocking"])

    def test_final_gate_detects_reintroduced_intro(self):
        out = gate.audit_final("Оплатил 6 000 ₽.", "Коротко зафиксирую. Оплатил 6 000 ₽.")
        self.assertIn("META_INTRO", rules(out))

    def test_final_gate_accepts_cleaning_intro(self):
        out = gate.audit_final("Коротко зафиксирую. Оплатил 6 000 ₽.", "Оплатил 6 000 ₽.")
        self.assertNotIn("META_INTRO", rules(out))
        self.assertFalse(out["blocking"])

    def test_locked_final_is_unchanged(self):
        out = gate.audit_final("Подтверждаю 6 000 ₽.", "Подтверждаю 8 000 ₽.", final_locked=True)
        self.assertIn("FINAL_LOCK_VIOLATION", rules(out))
        self.assertTrue(out["blocking"])

    def test_blockquote_is_not_target(self):
        out = gate.audit_text("> Коротко зафиксирую наши договорённости.\nОстальное хорошо.")
        self.assertNotIn("META_INTRO", rules(out))

    def test_code_fence_is_not_target(self):
        out = gate.audit_text("'''\nКоротко зафиксирую.\n'''".replace("'''", "```"))
        self.assertNotIn("META_INTRO", rules(out))

    def test_does_not_modify_user_text(self):
        src = "Коротко зафиксирую!\n6 000 ₽."
        out = gate.audit_text(src)
        self.assertEqual(out["text"], src)

    def test_json_cli_reports_blocking(self):
        payload = {"text": "Коротко зафиксирую.", "author_avoid": ["коротко зафиксирую"]}
        p = subprocess.run([sys.executable, str(SCRIPT), "--fail-on-error"],
                           input=json.dumps(payload), text=True, capture_output=True)
        self.assertEqual(p.returncode, 2, p.stderr)
        parsed = json.loads(p.stdout)
        self.assertTrue(parsed["blocking"])

if __name__ == "__main__":
    unittest.main()
