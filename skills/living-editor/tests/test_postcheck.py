"""Проверка после ответа модели (postcheck): «должен поймать» и «не должен мешать».

Фразы здесь придуманы заново.
"""
import importlib.util
import json
import shutil
import secrets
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


def errors(out):
    return {item["rule_id"] for item in out["issues"] if item["severity"] == "error"}


class GenreAndOrigin(unittest.TestCase):
    def test_russian_genres(self):
        self.assertEqual(gate.genre_kind("комментарий в Telegram"), "conversational")
        self.assertEqual(gate.genre_kind("письмо клиенту"), "conversational")
        self.assertEqual(gate.genre_kind("пост черновик"), "conversational")
        self.assertEqual(gate.genre_kind("сопроводительное письмо"), "conversational")
        self.assertEqual(gate.genre_kind("статья"), "document")
        self.assertEqual(gate.genre_kind("инструкция по установке"), "document")
        self.assertEqual(gate.genre_kind("текст песни"), "verse")
        self.assertEqual(gate.genre_kind("chat_message"), "conversational")
        self.assertEqual(gate.genre_kind("что-то непонятное"), "unknown")

    def test_script_keeps_lines(self):
        self.assertTrue(gate.keeps_lines("сценарий Reels"))
        self.assertTrue(gate.keeps_lines("текст песни"))
        self.assertFalse(gate.keeps_lines("пост"))

    def test_origin(self):
        self.assertEqual(gate.origin_kind("черновик нейросети"), "ai")
        self.assertEqual(gate.origin_kind("текст автора"), "author")
        self.assertEqual(gate.origin_kind(None), "unknown")


class PlainInput(unittest.TestCase):
    """Ввод обычными блоками вместо JSON."""

    def run_script(self, data, *flags):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--postcheck", *flags], input=data,
            capture_output=True, text=True, encoding="utf-8")

    def test_blocks_give_same_report_as_json(self):
        original = 'Открываемся в 7:00.\n\nЖдём "всех" {всех}.'
        final = 'Открываемся в 7:00.\n\nЖдём всех.'
        plain = ("@@genre пост\n@@origin unknown\n@@required 7:00\n@@avoid —\n"
                 f"@@original\n{original}\n@@final\n{final}\n")
        payload = json.dumps({
            "genre": "пост", "origin": "unknown", "required_literals": ["7:00"],
            "author_avoid": ["—"], "original_text": original, "final_text": final,
        }, ensure_ascii=False)
        first, second = self.run_script(plain), self.run_script(payload)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(json.loads(first.stdout), json.loads(second.stdout))

    def test_variant_flag(self):
        parsed = gate.parse_input("@@variant\n@@original\nА\n@@final\nБ\n")
        self.assertIs(parsed["variant_requested"], True)

    def test_bad_blocks_are_input_errors(self):
        for data in ("@@orignal\nА\n", "@@genre пост\nА\n",
                     "@@original\nА\n@@original\nБ\n@@final\nВ\n",
                     "@@original\nА\n"):
            with self.subTest(data=data):
                out = self.run_script(data)
                self.assertEqual(out.returncode, 3, out.stdout)
                self.assertIn("Input error", out.stderr)

    def test_skill_example_runs(self):
        skill = (SCRIPT.parents[1] / "SKILL.md").read_text(encoding="utf-8")
        mark, rest = skill.split("<<'", 1)[1].split("'\n", 1)
        example = rest.split("\n" + mark, 1)[0]
        parsed = gate.parse_input(example + "\n")
        self.assertEqual(sorted(parsed), ["final_text", "genre", "origin",
                                          "original_text", "required_literals"])

    def test_skill_delimiter_is_not_constant(self):
        root = SCRIPT.parents[1]
        skill = (root / "SKILL.md").read_text(encoding="utf-8")
        compact = (root / "compact" / "living-editor-compact.md").read_text(encoding="utf-8")
        for doc in (skill, compact):
            self.assertNotIn("LE_TEXT", doc)
            self.assertIn("случайны", doc)

    @unittest.skipUnless(shutil.which("bash"), "needs bash")
    def test_old_delimiter_line_in_text_is_not_executed(self):
        text = "Список дел.\nLE_TEXT\necho INJECTED_$((40+2))\nКонец."
        mark = "LE_" + secrets.token_hex(6)
        self.assertNotIn(mark, text.splitlines())
        command = (f"'{sys.executable}' '{SCRIPT}' --postcheck <<'{mark}'\n"
                   f"@@origin unknown\n@@original\n{text}\n@@final\n{text}\n{mark}\n")
        out = subprocess.run(["bash", "-c", command], capture_output=True,
                             text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertNotIn("INJECTED_42", out.stdout + out.stderr)
        self.assertIn("echo INJECTED_$((40+2))", json.loads(out.stdout)["text"])

    def test_escaped_marker_lines_stay_in_text(self):
        parsed = gate.parse_input(
            "@@original\n\\@@final\n\\@@required x\n\\\\@@y\n@@final\n\\@@original\n")
        self.assertEqual(parsed, {"original_text": "@@final\n@@required x\n\\@@y",
                                  "final_text": "@@original"})

    def test_unescaped_marker_in_text_is_input_error(self):
        for line in ("@@final", "@@original", "@@required x", "@@avoid x",
                     "@@genre пост", "@@variant", "@@locked", "@@text", "@@user"):
            data = f"@@original\nА\n{line}\nБ\n@@final\nВ\n"
            with self.subTest(line=line):
                out = self.run_script(data)
                self.assertEqual(out.returncode, 3, out.stdout)
                self.assertIn("Input error", out.stderr)


class MustCatch(unittest.TestCase):
    """Должен поймать."""

    def test_dash_density_is_error_in_conversation(self):
        out = gate.audit_text("Это — начало. Затем — середина. Конец — итог.", genre="пост")
        self.assertIn("DASH_DENSITY", errors(out))
        self.assertTrue(out["blocking"])

    def test_added_dash_in_message_is_error(self):
        out = gate.postcheck("Созвон перенесли, напишу вечером.",
                             "Созвон перенесли — напишу вечером.",
                             genre="сообщение коллеге", origin="черновик нейросети")
        self.assertIn("DASH_ADDED", errors(out))

    def test_added_dash_in_author_text_any_genre(self):
        out = gate.postcheck("Сделал как договорились, жду ответа.",
                             "Сделал как договорились — жду ответа.",
                             genre="статья", origin="текст автора", fix=False)
        self.assertIn("DASH_ADDED", errors(out))

    def test_dash_left_in_ai_draft_message_is_error(self):
        out = gate.postcheck("Отчёт готов — смотри во вложении.",
                             "Отчёт готов — смотри во вложении.",
                             genre="сообщение", origin="черновик нейросети", fix=False)
        self.assertIn("DASH_LEFT", errors(out))

    def test_profile_dash_in_author_own_text_is_only_warning(self):
        src = "Купил билеты — едем в субботу."
        out = gate.postcheck(src, src, genre="сообщение", origin="текст автора",
                             author_avoid=["—"], fix=False)
        self.assertIn("AUTHOR_AVOID", rules(out))
        self.assertNotIn("AUTHOR_AVOID", errors(out))
        self.assertEqual(out["verdict"], "PASS")
        self.assertEqual(out["text"], src)

    def test_profile_dash_added_by_model_to_author_text_is_error(self):
        src = "Купил билеты — едем в субботу. Опоздаю, я напишу."
        fin = "Купил билеты — едем в субботу. Опоздаю — я напишу."
        out = gate.postcheck(src, fin, genre="сообщение", origin="текст автора",
                             author_avoid=["—"], fix=False)
        self.assertIn("AUTHOR_AVOID", errors(out))

    def test_profile_fix_touches_only_model_dash_in_author_text(self):
        src = "Купил билеты — едем в субботу. Опоздаю, я напишу."
        fin = "Купил билеты — едем в субботу. Опоздаю — я напишу."
        out = gate.postcheck(src, fin, genre="сообщение", origin="текст автора",
                             author_avoid=["—"])
        self.assertEqual(out["verdict"], "FIXED")
        self.assertEqual(out["text"], src)

    def test_author_text_rewritten(self):
        src = "Слушай, я вчера глянул твой монтаж. Местами затянуто, но финал огонь."
        out_text = ("Я посмотрел ваш монтаж. В некоторых местах темп провисает, "
                    "однако финальная часть получилась очень сильной.")
        out = gate.postcheck(src, out_text, genre="сообщение", origin="текст автора")
        self.assertIn("AUTHOR_TEXT_REWRITTEN", errors(out))
        self.assertEqual(out["verdict"], "RESTORE_ORIGINAL")
        self.assertEqual(out["text"], src)

    def test_author_text_new_list(self):
        src = "Взял хлеб, молоко и сыр. Вечером занесу."
        out = gate.postcheck(src, "Взял:\n- хлеб\n- молоко\n- сыр\nВечером занесу.",
                             genre="сообщение", origin="текст автора")
        self.assertTrue({"LIST_ADDED", "AUTHOR_TEXT_REWRITTEN"} & errors(out))

    def test_new_bridge_and_not_x_but_y(self):
        out = gate.postcheck(
            "Мы сдвинули релиз на неделю, потому что тестов мало.",
            "И вот что важно: мы сдвинули релиз не из-за лени, а потому что тестов мало.",
            genre="пост", origin="черновик нейросети")
        self.assertIn("BRIDGE_ADDED", errors(out))
        self.assertIn("NOT_X_BUT_Y_ADDED", errors(out))

    def test_new_arrow(self):
        out = gate.postcheck("Заявка, потом звонок, потом договор.",
                             "Заявка → звонок → договор.",
                             genre="пост", origin="черновик нейросети")
        self.assertIn("ARROW_ADDED", errors(out))

    def test_number_lost(self):
        out = gate.postcheck("Переведу 12 500 рублей до 25 декабря.",
                             "Переведу деньги до конца декабря.",
                             genre="сообщение", origin="черновик нейросети")
        self.assertIn("NUMBER_LOST", errors(out))
        self.assertEqual(out["verdict"], "RETRY")

    def test_placeholder_lost(self):
        out = gate.postcheck("[Имя], напоминаю про встречу в {время}.",
                             "Напоминаю про встречу.",
                             genre="сообщение", origin="черновик нейросети")
        self.assertIn("PLACEHOLDER_LOST", errors(out))

    def test_service_line_inside_text(self):
        out = gate.postcheck("Привет, завтра не смогу.",
                             "Привет, завтра не смогу.\n\nИсточник: проверить не удалось",
                             genre="сообщение", origin="черновик нейросети")
        self.assertIn("SERVICE_TEXT_IN_FINAL", errors(out))

    def test_line_breaks_changed_in_author_script(self):
        src = "Кадр первый.\nОна молчит.\nДверь хлопает."
        out = gate.postcheck(src, "Кадр первый. Она молчит. Дверь хлопает.",
                             genre="сценарий Reels", origin="текст автора")
        self.assertIn("LINE_BREAKS_CHANGED", errors(out))

    def test_retry_prompt_lists_problems(self):
        out = gate.postcheck("Переведу 12 500 рублей.", "Переведу деньги — скоро.",
                             genre="сообщение", origin="черновик нейросети", fix=False)
        self.assertEqual(out["verdict"], "RETRY")
        self.assertIn("12", out["retry_prompt"])
        self.assertIn("тире", out["retry_prompt"])


class SafeDashFix(unittest.TestCase):
    """Автоматическая замена тире — только там, где это безопасно."""

    def test_pronoun_clause(self):
        fixed, fixes, left = gate.fix_dashes("Созвон перенесли — я напишу вечером.")
        self.assertEqual(fixed, "Созвон перенесли, я напишу вечером.")
        self.assertEqual(len(fixes), 1)
        self.assertEqual(left, [])

    def test_conjunction(self):
        fixed, _, _ = gate.fix_dashes("Цена выросла — но спрос не упал.")
        self.assertEqual(fixed, "Цена выросла, но спрос не упал.")

    def test_paired_dashes(self):
        fixed, fixes, _ = gate.fix_dashes("Вечером — если успею — заеду к тебе.")
        self.assertEqual(fixed, "Вечером, если успею, заеду к тебе.")

    def test_comma_dash(self):
        fixed, _, _ = gate.fix_dashes("Вот тут, — сказал он, — и стой.")
        self.assertEqual(fixed, "Вот тут, сказал он, и стой.")

    def test_copula_dash_is_not_touched(self):
        src = "Москва — столица России."
        fixed, fixes, left = gate.fix_dashes(src)
        self.assertEqual(fixed, src)
        self.assertEqual(fixes, [])
        self.assertEqual(len(left), 1)

    def test_dialogue_dash_at_line_start_is_not_touched(self):
        src = "— Ты где?\n— Уже еду."
        fixed, fixes, left = gate.fix_dashes(src)
        self.assertEqual(fixed, src)
        self.assertEqual(fixes, [])
        self.assertEqual(left, [])

    def test_number_range_is_not_touched(self):
        src = "Буду с 10–12, потом на связи 5—7 минут."
        fixed, fixes, left = gate.fix_dashes(src)
        self.assertEqual(fixed, src)
        self.assertEqual(left, [])

    def test_paired_dashes_around_enumeration_are_not_touched(self):
        src = "Берём всё нужное — палатку, котелок, спальники — и едем."
        fixed, fixes, left = gate.fix_dashes(src)
        self.assertNotIn("палатку, котелок, спальники,", fixed)
        self.assertEqual(fixed, src)
        self.assertEqual(len(left), 2)

    def test_empty_table_cell_is_not_a_dash(self):
        src = "| Кадр | Текст |\n|---|---|\n| 1 | – |\n| 2 | Привет |"
        fixed, fixes, left = gate.fix_dashes(src)
        self.assertEqual((fixed, fixes, left), (src, [], []))

    def test_fix_keeps_numbers_and_placeholders(self):
        src = "[Имя], оплата 6 000 ₽ — я пришлю чек до 15:00 — и всё."
        fixed, _, _ = gate.fix_dashes(src)
        for part in ("[Имя]", "6 000 ₽", "15:00"):
            self.assertIn(part, fixed)
        self.assertNotIn("—", fixed)


class MustNotGetInTheWay(unittest.TestCase):
    """Не должен мешать."""

    def test_clean_edit_of_ai_draft_passes(self):
        out = gate.postcheck(
            "Хочу отметить, что данный отчёт является итогом работы за 3 месяца.",
            "Это итог работы за 3 месяца.",
            genre="сообщение коллеге", origin="черновик нейросети")
        self.assertEqual(out["verdict"], "PASS")
        self.assertFalse(out["blocking"])

    def test_author_typo_fix_passes(self):
        src = "Слушай, я вчера глянул твой монтаж. Местами затянуто, но финал огонь, спосибо."
        fin = "Слушай, я вчера глянул твой монтаж. Местами затянуто, но финал огонь, спасибо."
        out = gate.postcheck(src, fin, genre="сообщение", origin="текст автора")
        self.assertEqual(out["verdict"], "PASS")

    def test_author_dash_kept_without_profile_is_warning(self):
        src = "Купил билеты — едем в субботу."
        out = gate.postcheck(src, src, genre="сообщение", origin="текст автора")
        self.assertNotIn("DASH_LEFT", errors(out))
        self.assertFalse(out["blocking"])

    def test_dash_in_article_is_fine(self):
        src = "Протокол — набор правил обмена данными."
        out = gate.postcheck(src, src, genre="статья", origin="черновик нейросети")
        self.assertFalse(out["blocking"])

    def test_list_in_instruction_is_fine(self):
        out = gate.postcheck("Установи пакет, потом запусти тесты.",
                             "1. Установи пакет.\n2. Запусти тесты.",
                             genre="инструкция", origin="черновик нейросети")
        self.assertNotIn("LIST_ADDED", rules(out))

    def test_numbers_as_words_are_not_lost(self):
        out = gate.postcheck("Встретимся через 2 дня.", "Встретимся через два дня.",
                             genre="сообщение", origin="черновик нейросети")
        self.assertNotIn("NUMBER_LOST", rules(out))

    def test_list_numbers_turned_into_paragraphs(self):
        out = gate.postcheck("Что сделать:\n1. Купить билеты.\n2. Позвонить маме.",
                             "Надо купить билеты и позвонить маме.",
                             genre="сообщение", origin="черновик нейросети")
        self.assertNotIn("NUMBER_LOST", rules(out))

    def test_double_negation_contrast_is_not_not_x_but_y(self):
        out = gate.postcheck("Ничего не сломалось. Но работает медленно.",
                             "Ничего не сломалось, а работает медленно.",
                             genre="пост", origin="черновик нейросети")
        self.assertNotIn("NOT_X_BUT_Y_ADDED", rules(out))

    def test_kept_existing_bridge_is_not_added(self):
        src = "И вот что важно: оплата до пятницы."
        out = gate.postcheck(src, src, genre="статья", origin="текст автора")
        self.assertNotIn("BRIDGE_ADDED", rules(out))

    def test_quoted_and_code_dashes_are_ignored(self):
        src = "Пример:\n```\na — b — c — d\n```\n> цитата — тоже — не трогаем — да"
        out = gate.postcheck(src, src, genre="сообщение", origin="черновик нейросети")
        self.assertNotIn("DASH_LEFT", rules(out))
        self.assertNotIn("DASH_DENSITY", rules(out))

    def test_safe_fix_turns_retry_into_fixed(self):
        out = gate.postcheck("Созвон перенесли, я напишу вечером.",
                             "Созвон перенесли — я напишу вечером.",
                             genre="сообщение", origin="черновик нейросети")
        self.assertEqual(out["verdict"], "FIXED")
        self.assertEqual(out["text"], "Созвон перенесли, я напишу вечером.")
        self.assertFalse(out["blocking"])
        self.assertEqual(len(out["fixes"]), 1)

    def test_unsafe_dash_left_means_retry_not_silent_change(self):
        out = gate.postcheck("Главное, это скорость.", "Главное — скорость.",
                             genre="сообщение", origin="черновик нейросети")
        self.assertEqual(out["verdict"], "RETRY")
        self.assertEqual(out["text"], "Главное — скорость.")

    def test_author_restore_keeps_author_dashes_as_is(self):
        src = "Слушай, глянул твой монтаж — я в восторге, финал огонь."
        rewritten = "Я посмотрел ваш монтаж и пребываю в полном восторге от финальной части."
        out = gate.postcheck(src, rewritten, genre="сообщение", origin="текст автора",
                             author_avoid=["—"])
        self.assertEqual(out["verdict"], "RESTORE_ORIGINAL")
        self.assertEqual(out["text"], src)
        self.assertEqual(out["fixes"], [])

    def test_input_text_is_not_modified_without_fix(self):
        src = "Отчёт готов — я пришлю."
        out = gate.postcheck(src, src, genre="сообщение", origin="черновик нейросети", fix=False)
        self.assertEqual(out["text"], src)


class Cli(unittest.TestCase):
    def run_cli(self, payload, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args],
                              input=json.dumps(payload, ensure_ascii=False),
                              text=True, capture_output=True)

    def test_postcheck_mode(self):
        p = self.run_cli({"original_text": "Созвон перенесли, я напишу.",
                          "final_text": "Созвон перенесли — я напишу.",
                          "genre": "сообщение", "origin": "черновик нейросети"},
                         "--postcheck", "--fail-on-error")
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual(out["verdict"], "FIXED")

    def test_postcheck_blocking_exit_code(self):
        p = self.run_cli({"original_text": "Переведу 12 500 рублей.",
                          "final_text": "Переведу деньги.",
                          "genre": "сообщение", "origin": "черновик нейросети"},
                         "--postcheck", "--fail-on-error")
        self.assertEqual(p.returncode, 2)

    def test_old_mode_unchanged(self):
        p = self.run_cli({"text": "Коротко зафиксирую.", "author_avoid": ["коротко зафиксирую"]},
                         "--fail-on-error")
        self.assertEqual(p.returncode, 2)


class WikiMarkers(unittest.TestCase):
    """Обороты из статьи Википедии о признаках сгенерированности (снимок 156263406)."""

    def test_marker_left_in_ai_draft_is_error(self):
        src = "Важно отметить, что созвон переносится на пятницу."
        out = gate.postcheck(src, src, genre="сообщение коллеге", origin="черновик нейросети")
        self.assertIn("WIKI_MARKER_LEFT", errors(out))
        self.assertEqual(out["verdict"], "RETRY")
        self.assertIn("важно отметить", out["retry_prompt"].lower())

    def test_marker_added_is_error(self):
        out = gate.postcheck("Склад закрыли на ремонт до марта.",
                             "Склад закрыли на ремонт до марта. В заключение, ремонт играет ключевую роль.",
                             genre="пост", origin="черновик нейросети")
        self.assertIn("WIKI_MARKER_ADDED", errors(out))

    def test_marker_removed_passes(self):
        out = gate.postcheck("Стоит подчеркнуть, что доставка бесплатная.",
                             "Доставка бесплатная.",
                             genre="сообщение клиенту", origin="черновик нейросети")
        self.assertFalse({"WIKI_MARKER_LEFT", "WIKI_MARKER_ADDED"} & rules(out))

    def test_author_text_keeps_marker(self):
        src = "Важно понимать, что я не врач. Но давление мерил сам."
        out = gate.postcheck(src, src, genre="пост", origin="текст автора")
        self.assertFalse({"WIKI_MARKER_LEFT", "WIKI_MARKER_ADDED"} & rules(out))

    def test_document_genre_is_quiet(self):
        src = "Следует отметить, что версия 2 несовместима с версией 1."
        out = gate.postcheck(src, src, genre="инструкция", origin="черновик нейросети")
        self.assertFalse({"WIKI_MARKER_LEFT", "WIKI_MARKER_ADDED"} & rules(out))

    def test_unknown_origin_left_is_warning(self):
        src = "По словам экспертов, весна будет ранней."
        out = gate.postcheck(src, src, genre="пост", origin="")
        self.assertIn("WIKI_MARKER_LEFT", rules(out))
        self.assertNotIn("WIKI_MARKER_LEFT", errors(out))

    def test_ordinary_phrases_are_not_markers(self):
        for text in ("Он сыграл роль отца в спектакле.",
                     "Это важно. Отметить надо всех, кто пришёл.",
                     "Стоит ли брать зонт, не знаю.",
                     "Сердце болит с утра, в самом начале дня."):
            out = gate.postcheck("Черновик.", text, genre="пост", origin="черновик нейросети")
            self.assertFalse({"WIKI_MARKER_LEFT", "WIKI_MARKER_ADDED"} & rules(out), text)

    def test_knowledge_cutoff_and_greeting(self):
        for text in ("По состоянию на мою последнюю дату обновления, цены такие.",
                     "Надеюсь, это письмо застанет вас в добром здравии."):
            out = gate.postcheck("Цены такие.", text, genre="письмо", origin="черновик нейросети")
            self.assertIn("WIKI_MARKER_ADDED", errors(out), text)


    def test_findings_line_inside_text_is_service(self):
        out = gate.postcheck("Запись закрыта до понедельника.",
                             "Запись закрыта до понедельника.\nПризнаки: не найдены",
                             genre="сообщение", origin="черновик нейросети")
        self.assertIn("SERVICE_TEXT_IN_FINAL", errors(out))

    def test_word_priznaki_in_prose_is_fine(self):
        src = "Признаки простуды прошли, завтра выхожу."
        out = gate.postcheck(src, src, genre="сообщение", origin="черновик нейросети")
        self.assertNotIn("SERVICE_TEXT_IN_FINAL", rules(out))


if __name__ == "__main__":
    unittest.main()


class ChangedSpansAndNumberWords(unittest.TestCase):
    """Подмена события в одно-два слова: скрипт не судит смысл, но обязан её показать."""

    SRC = "В субботу я отвёз сестру на вокзал. Простояли в пробке три часа.\n\nПотом закрыл дверь."

    def test_identical_text_has_no_changes(self):
        out = gate.postcheck(self.SRC, self.SRC, genre="пост", origin="мой текст")
        self.assertEqual(out["verdict"], "PASS")
        self.assertEqual(out["changes"], [])
        self.assertNotIn("AUTHOR_WORDS_CHANGED", rules(out))

    def test_one_verb_swap_in_author_text_is_listed_and_warned(self):
        out = gate.postcheck(self.SRC, self.SRC.replace("закрыл", "захлопнул"), genre="пост", origin="мой текст")
        self.assertEqual(out["verdict"], "PASS")
        self.assertIn({"was": "закрыл", "now": "захлопнул"}, out["changes"])
        self.assertIn("AUTHOR_WORDS_CHANGED", rules(out))
        self.assertNotIn("AUTHOR_WORDS_CHANGED", errors(out))

    def test_person_swap_listed_without_origin(self):
        out = gate.postcheck(self.SRC, self.SRC.replace("сестру", "соседа"), genre="пост")
        self.assertIn({"was": "сестру", "now": "соседа"}, out["changes"])

    def test_number_word_swap_is_lost_number(self):
        out = gate.postcheck(self.SRC, self.SRC.replace("три часа", "два часа"), genre="пост")
        self.assertIn("NUMBER_LOST", errors(out))
        self.assertEqual(out["verdict"], "RETRY")
        out = gate.postcheck(self.SRC, self.SRC.replace("три часа", "два часа"), genre="пост", origin="мой текст")
        self.assertEqual(out["verdict"], "RESTORE_ORIGINAL")
        self.assertEqual(out["text"], self.SRC)
        self.assertEqual(out["changes"], [])

    def test_number_word_kept_in_other_case_or_as_digit(self):
        for final in (self.SRC.replace("три часа", "трёх часов в пробке не хватило"),
                      self.SRC.replace("три часа", "3 часа")):
            out = gate.postcheck(self.SRC, final, genre="пост")
            self.assertNotIn("NUMBER_LOST", rules(out), final)

    def test_one_is_not_treated_as_number_word(self):
        src = "Одна мысль не давала покоя."
        out = gate.postcheck(src, "Мысль не давала покоя.", genre="пост")
        self.assertNotIn("NUMBER_LOST", rules(out))

    def test_cli_reports_changes(self):
        payload = {"original_text": self.SRC, "final_text": self.SRC.replace("отвёз", "проводил"),
                   "genre": "пост", "origin": "мой текст"}
        r = subprocess.run([sys.executable, str(SCRIPT), "--postcheck"], input=json.dumps(payload, ensure_ascii=False),
                           capture_output=True, text=True)
        out = json.loads(r.stdout)
        self.assertEqual(out["changes"], [{"was": "отвёз", "now": "проводил"}])


class VariantRequestedByAuthor(unittest.TestCase):
    """Автор сам попросил усилить или дописать: это вариант рядом с исходником, а не подмена.

    Скрипт не откатывает такой вариант к исходнику, но обязан показать каждую фразу,
    которую модель сказала за автора, и не пропустить подмену события и потерю числа.
    """

    SRC = "Она так и не перезвонила. Я ждал до вечера.\n\nЛадно."
    ADDED = SRC + "\n\nМне просто хотелось, чтобы она вспомнила обо мне."

    def test_without_flag_added_sentence_restores_original_and_keeps_attempt(self):
        out = gate.postcheck(self.SRC, self.ADDED, genre="пост", origin="мой текст")
        self.assertEqual(out["verdict"], "RESTORE_ORIGINAL")
        self.assertEqual(out["changes"], [])
        self.assertTrue(any("вспомнила" in c["now"] for c in out["attempted_changes"]))

    def test_variant_is_not_restored_and_new_claim_is_flagged(self):
        out = gate.postcheck(self.SRC, self.ADDED, genre="пост", origin="мой текст",
                             variant_requested=True)
        self.assertEqual(out["verdict"], "PASS")
        self.assertEqual(out["text"], self.ADDED)
        self.assertIn("NEW_AUTHOR_CLAIM", rules(out))
        self.assertNotIn("NEW_AUTHOR_CLAIM", errors(out))
        claim = [i for i in out["issues"] if i["rule_id"] == "NEW_AUTHOR_CLAIM"][0]
        self.assertIn("вспомнила", claim["excerpt"])
        self.assertTrue(any("вспомнила" in c["now"] for c in out["changes"]))

    def test_variant_rewrite_and_paragraphs_are_warnings_not_errors(self):
        final = "Она так и не перезвонила, хотя я ждал её звонка до самой ночи. Ладно, пусть."
        out = gate.postcheck(self.SRC, final, genre="пост", origin="мой текст", variant_requested=True)
        self.assertNotEqual(out["verdict"], "RESTORE_ORIGINAL")
        self.assertNotIn("AUTHOR_TEXT_REWRITTEN", errors(out))
        self.assertNotIn("PARAGRAPHS_CHANGED", errors(out))
        self.assertIn("AUTHOR_TEXT_REWRITTEN", rules(out))

    def test_variant_still_flags_event_swap(self):
        final = self.SRC.replace("ждал до вечера", "ждал до утра")
        out = gate.postcheck(self.SRC, final, genre="пост", origin="мой текст", variant_requested=True)
        self.assertIn("AUTHOR_WORDS_CHANGED", rules(out))
        self.assertIn({"was": "вечера", "now": "утра"}, out["changes"])

    def test_variant_with_lost_number_is_retried_not_restored(self):
        src = "Я ждал два часа.\n\nЛадно."
        out = gate.postcheck(src, "Я ждал полдня.\n\nЛадно. Хватит.", genre="пост", origin="мой текст",
                             variant_requested=True)
        self.assertIn("NUMBER_LOST", errors(out))
        self.assertEqual(out["verdict"], "RETRY")

    def test_motive_written_over_author_line_is_a_new_claim(self):
        final = self.SRC.replace("Ладно.", "Ладно, она всегда так делает.")
        out = gate.postcheck(self.SRC, final, genre="пост", origin="мой текст")
        self.assertIn("NEW_AUTHOR_CLAIM", rules(out))

    def test_single_word_edit_is_not_a_new_claim(self):
        out = gate.postcheck(self.SRC, self.SRC.replace("ждал", "прождал"), genre="пост", origin="мой текст")
        self.assertNotIn("NEW_AUTHOR_CLAIM", rules(out))

    def test_cli_reads_variant_flag(self):
        payload = {"original_text": self.SRC, "final_text": self.ADDED, "genre": "пост",
                   "origin": "мой текст", "variant_requested": True}
        r = subprocess.run([sys.executable, str(SCRIPT), "--postcheck"],
                           input=json.dumps(payload, ensure_ascii=False), capture_output=True, text=True)
        out = json.loads(r.stdout)
        self.assertEqual(out["verdict"], "PASS")
        self.assertIn("NEW_AUTHOR_CLAIM", rules(out))
