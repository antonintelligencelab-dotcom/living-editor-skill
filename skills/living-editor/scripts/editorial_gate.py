#!/usr/bin/env python3
"""Small dependency-free editorial diagnostic gate for Russian-language drafts.

Two modes:
- audit (default): diagnose one text or an original/final pair;
- postcheck (--postcheck): check a model's reply against the source text.
  It catches new dashes, lists, bridges, arrows and "не X, а Y", lost numbers
  and placeholders, service lines inside the text and a rewritten author's
  text. It can replace a dash with a comma where that is mechanically safe
  and reports every such change; it never rewrites anything else.

This tool does not detect AI authorship, adjudicate Russian grammar,
establish facts, or establish Wikipedia source freshness.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

META_OPEN = re.compile(
    r"(?iu)^(?:коротко\s+(?:зафиксирую|скажу|напишу|отмечу|подведу)"
    r"|вот\s+небольшое\s+резюме"
    r"|важно\s+(?:отметить|подчеркнуть))\b"
)
DASH_MIN_COUNT = 3
DASH_MAX_WORDS = 120


def _issue(rule_id: str, severity: str, excerpt: str, start: int,
           end: int, message: str) -> dict[str, Any]:
    return {
        "rule_id": rule_id, "severity": severity, "excerpt": excerpt,
        "start": start, "end": end, "message": message
    }


def _visible_prose(text: str) -> str:
    """Mask fenced code and quoted Markdown lines without shifting offsets."""
    masked: list[str] = []
    in_fence = False
    for line in text.splitlines(keepends=True):
        is_fence = bool(re.match(r"^\s*(?:```|~~~)", line))
        is_quote = bool(re.match(r"^\s*>", line))
        masked.append(
            "".join("\n" if char == "\n" else " " for char in line)
            if in_fence or is_fence or is_quote else line
        )
        if is_fence:
            in_fence = not in_fence
    return "".join(masked)


def _normal(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def audit_text(text: str, genre: str = "chat_message",
               author_avoid: list[str] | None = None,
               required_literals: list[str] | None = None) -> dict[str, Any]:
    """Diagnose style candidates; preserve exact input, never auto-fix."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if author_avoid is not None and (
        not isinstance(author_avoid, list) or
        any(not isinstance(x, str) for x in author_avoid)
    ):
        raise TypeError("author_avoid must be a list of strings")
    issues: list[dict[str, Any]] = []
    visible = _visible_prose(text)

    for phrase in author_avoid or []:
        if not phrase.strip():
            continue
        pattern = r"(?<!\w)" + re.escape(phrase).replace(r"\ ", r"\s+") + r"(?!\w)"
        for found in re.finditer(pattern, visible, flags=re.IGNORECASE):
            issues.append(_issue("AUTHOR_AVOID", "error", text[found.start():found.end()],
                found.start(), found.end(),
                "Фраза прямо исключена автором для этого текста."))
    if genre_kind(genre) == "conversational":
        counted = 0
        offset = 0
        for line in visible.splitlines(keepends=True):
            stripped = line.strip()
            if stripped:
                counted += 1
                m = META_OPEN.match(stripped)
                if m:
                    start = offset + (len(line) - len(line.lstrip()))
                    issues.append(_issue("META_INTRO", "warning",
                        text[start:start + len(m.group())], start, start + len(m.group()),
                        "Шаблонное вступление: проверьте, добавляет ли оно смысл адресату."))
                if counted >= 2:
                    break
            offset += len(line)
    if len(re.findall(r"\b[\wЁёА-я]+\b", visible, flags=re.UNICODE)) <= DASH_MAX_WORDS:
        dash_matches = list(re.finditer(r"(?<!\S)—(?!\S)|(?<=\s)—(?=\s)", visible))
        if len(dash_matches) >= DASH_MIN_COUNT:
            pos = dash_matches[0].start()
            if genre_kind(genre) == "conversational":
                issues.append(_issue("DASH_DENSITY", "error", "—", pos, pos + 1,
                    "Несколько длинных тире в коротком разговорном тексте: замените запятой, точкой или перестройте фразу."))
            else:
                issues.append(_issue("DASH_DENSITY", "warning", "—", pos, pos + 1,
                    "Несколько длинных тире в коротком тексте: проверьте каждое по смыслу и грамматике."))
    if required_literals is not None and (
        not isinstance(required_literals, list) or
        any(not isinstance(x, str) for x in required_literals)
    ):
        raise TypeError("required_literals must be a list of strings")
    for literal in required_literals or []:
        if literal.strip() and _normal(literal) not in _normal(text):
            issues.append(_issue("FACT_LITERAL_MISSING", "error", literal, -1, -1,
                "Не найден обязательный защищённый фрагмент. Проверьте факты до отправки."))
    return {
        "text": text,
        "issues": issues,
        "blocking": any(item["severity"] == "error" for item in issues),
        "machine_authorship_inferred": False,
    }


def audit_final(original_text: str, final_text: str, genre: str = "chat_message",
                author_avoid: list[str] | None = None,
                required_literals: list[str] | None = None,
                final_locked: bool = False) -> dict[str, Any]:
    """Recheck the exact final message and explicit, literal fact locks."""
    result = audit_text(final_text, genre=genre, author_avoid=author_avoid,
                        required_literals=required_literals)
    issues = result["issues"]
    for item in issues:
        if (item["rule_id"] == "FACT_LITERAL_MISSING" and
                _normal(item["excerpt"]) in _normal(original_text)):
            item["rule_id"] = "FACT_LITERAL_LOST"
            item["message"] = "Защищённый фрагмент исходного текста утрачен в финале."
    if final_locked and original_text != final_text:
        issues.append(_issue("FINAL_LOCK_VIOLATION", "error", "", -1, -1,
            "Утверждённый Final изменён без разрешения автора."))
    for literal in required_literals or []:
        if literal.strip() and _normal(literal) not in _normal(original_text):
            issues.append(_issue("SOURCE_LITERAL_UNSUPPORTED", "error", literal, -1, -1,
                "Защищённый литерал отсутствует в исходном сообщении: проверьте источник."))
    result["blocking"] = any(item["severity"] == "error" for item in issues)
    return result


# ---- genre and origin ------------------------------------------------------
_GENRE_VERSE = re.compile(r"(?iu)песн|стих|lyrics|song|poem")
_GENRE_DOC = re.compile(r"(?iu)стать|справк|инструкц|документ|договор|отч[её]т|регламент|"
                        r"readme|article|manual|instruction|report|\bdoc")
_GENRE_TALK = re.compile(r"(?iu)комментар|сообщени|пост|письм|резюме|лендинг|озвуч|шапк|"
                         r"ответ|отзыв|переписк|чат|телеграм|telegram|рассылк|анонс|сценари|"
                         r"chat_message|email|social_post|comment|post|letter|resume|landing|"
                         r"voiceover|message|script")
_KEEP_LINES = re.compile(r"(?iu)сценари|песн|стих|script|lyrics|song|poem")


def genre_kind(genre: str | None) -> str:
    """conversational | document | verse | unknown, from a code or a Russian description."""
    g = genre or ""
    if _GENRE_VERSE.search(g):
        return "verse"
    if _GENRE_DOC.search(g):
        return "document"
    if _GENRE_TALK.search(g):
        return "conversational"
    return "unknown"


def keeps_lines(genre: str | None) -> bool:
    """Scripts, songs and verse keep their line breaks."""
    return bool(_KEEP_LINES.search(genre or ""))


def origin_kind(origin: str | None) -> str:
    """ai | author | unknown, from what the user said about the text."""
    o = origin or ""
    if re.search(r"(?iu)нейросет|(?<!\w)ии(?!\w)|(?<!\w)ai(?!\w)|gpt|claude|модел|машинн|сгенерир", o):
        return "ai"
    if re.search(r"(?iu)автор|author|(?<!\w)мо[йяеё](?!\w)|human|человек", o):
        return "author"
    return "unknown"


# ---- marks -----------------------------------------------------------------
_DASH = re.compile(r"(?<=\s)[—–-](?=\s)|(?<=[^\W\d_])—(?=[^\W\d_])")
_ARROW = re.compile(r"[→⇒➔➜⟶]|(?<!-)->(?!>)")
_LIST = re.compile(r"(?m)^[ \t]*(?:[-*•]|\d+[.)])[ \t]+\S")
_BRIDGE = re.compile(
    r"(?iu)(?<!\w)(?:и\s+вот\s+(?:здесь|тут|что|это)|вот\s+что\s+(?:важно|интересно|получается|главное)|"
    r"а\s+теперь\s+(?:самое|главное|о\s+главном)|(?:и\s+)?самое\s+(?:интересное|главное|важное|обидное|"
    r"сложное|неприятное|мерзкое|страшное)|главный\s+фокус|давай(?:те)?\s+разбер[её]м|"
    r"начинается\s+(?:самое|главное)|короче\s+говоря|по\s+сути[,.])")
_NOT_X = re.compile(r"(?iu)(?<!\w)(?<!ни\w\w\w\s)(?<!ни\w\w\w\w\s)(?<!ни\w\w\w\w\w\s)не\s+(?:просто\s+|только\s+|про\s+)?[^.,!?;:\n]{1,40},\s+а\s+")
# Обороты-приметы из статьи «Википедия:Признаки сгенерированности текста» (ревизия 156263406).
# Только однозначные: бытовые «стоит учесть», «не только…, но и» сюда намеренно не входят.
_WIKI = re.compile(
    r"(?iu)(?<!\w)(?:(?:важно|стоит|следует|необходимо)\s+(?:отметить|подчеркнуть)|"
    r"важно\s+(?:помнить|понимать|учитывать|учесть)|в\s+заключение\s*,|подводя\s+итоги?|"
    r"в\s+целом\s*,?\s*можно\s+сказать|"
    r"игра(?:ет|ют|л[аио]?)\s+(?:важную|ключевую|значительную|решающую|огромную|центральную)\s+роль|"
    r"(?:служит|служат|является|являются|стал[аио]?|станет)\s+напоминанием|неизгладим\w+\s+след|"
    r"поворотн\w+\s+момент|в\s+самом\s+сердце|на\s+момент\s+моего\s+(?:обучения|последнего\s+обновления)|"
    r"по\s+состоянию\s+на\s+(?:мо[еёюй]|момент\s+мо)\w*|на\s+основе\s+(?:имеющейся|доступной)\s+информации|"
    r"надеюсь,?\s+(?:это|мо[её])\s+(?:письмо|сообщение)\s+застан\w*|"
    r"по\s+(?:словам|мнению)\s+экспертов|эксперты\s+(?:считают|отмечают|сходятся))")
_PLACEHOLDER = re.compile(r"\{\{[^{}\n]{1,40}\}\}|\[[^\[\]\n]{1,40}\]|\{[^{}\n]{1,40}\}|<<[^<>\n]{1,40}>>")
_SERVICE = re.compile(
    r"(?imu)^[ \t*_]*(?:источник|статус\s+источника|source|source_read|automated_gate)\b[^\n]*$|"
    r"^[ \t*_]*признаки\s*:[^\n]*$|"
    r"^[ \t]*вот\s+(?:исправленн|отредактированн|переписанн|готов|итогов|ваш)\w*\s+(?:текст|вариант)\w*[^\n]*:")
_NUM_WORDS = {
    "1": r"од(?:ин|на|но|ного|ной|ному|ним|ну|ни|ном|ну)",
    "2": r"дв(?:а|е|ух|ум|умя|ое|оих)", "3": r"тр(?:и|[её]х|[её]м|емя|ое|оих)",
    "4": r"четыр(?:е|[её]х|[её]м|ьмя)|четверо", "5": r"пят(?:ь|и|ью|еро)",
    "6": r"шест(?:ь|и|ью|еро)", "7": r"сем(?:ь|и|ью|еро)", "8": r"вос(?:емь|ьми|емью|ьмеро)",
    "9": r"девят(?:ь|и|ью)", "10": r"десят(?:ь|и|ью)",
}
TALK_ERRORS = ("conversational",)


def _dash_positions(text: str) -> list[int]:
    """Dashes used as punctuation in visible prose: not dialogue, not ranges, not list markers."""
    visible = _visible_prose(text)
    found = []
    for m in _DASH.finditer(visible):
        line_start = visible.rfind("\n", 0, m.start()) + 1
        if not visible[line_start:m.start()].strip():
            continue  # dialogue line or list marker
        before = visible[line_start:m.start()].rstrip()
        if before and before[-1] in "?!…»\"“”":
            continue  # dialogue attribution after direct speech
        after = visible[m.end():].lstrip(" \t")
        if before.endswith("|") and after.startswith("|"):
            continue  # empty table cell
        found.append(m.start())
    return found


def _numbers(text: str) -> set[str]:
    text = re.sub(r"(?m)^\s*(?:\*\*)?\d+[.)]\s", " ", text)
    text = re.sub("\\d\ufe0f?\u20e3", " ", text)
    return set(re.findall(r"\d+(?:[.,]\d+)?", text))


def _numbers_lost(src: str, out: str) -> list[str]:
    lost = []
    for n in sorted(_numbers(src) - _numbers(out)):
        word = _NUM_WORDS.get(n)
        if word and re.search(r"(?iu)(?<!\w)(?:" + word + r")(?!\w)", out):
            continue
        lost.append(n)
    out_nums = _numbers(out)
    for n, word in _NUM_WORDS.items():
        if n == "1" or n in out_nums:
            continue  # «один/одна» чаще не число, а цифра в ответе уже сохраняет значение
        rx = r"(?iu)(?<!\w)(?:" + word + r")(?!\w)"
        if re.search(rx, src) and not re.search(rx, out) and n not in lost:
            lost.append(n + " (словом)")
    return lost


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold().replace("ё", "е"))


def _changed_words(src: str, out: str) -> tuple[int, float, int]:
    a, b = _words(src), _words(out)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    changed = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal")
    return changed, sm.ratio(), len(a)


def _paragraphs(text: str) -> int:
    return len([p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()])


def _lines(text: str) -> int:
    return len([line for line in text.splitlines() if line.strip()])


# ---- safe dash replacement -------------------------------------------------
_SAFE_NEXT = {
    "и", "но", "а", "или", "либо", "потому", "поэтому", "так", "то", "зато", "причём", "причем",
    "ведь", "хотя", "если", "когда", "чтобы", "пока", "где", "ибо", "однако", "иначе",
    "например", "впрочем", "потом", "затем", "тогда", "я", "мы", "ты", "вы", "он", "она",
    "оно", "они",
}
PAIR_MAX_WORDS = 8


def fix_dashes(text: str, skip: set[int] | None = None) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Replace punctuation dashes with commas where it is mechanically safe.

    Returns (fixed_text, fixes, left). `left` lists dashes that need a human or
    model rewrite (for example «Москва — столица»). Dialogue dashes at the start
    of a line, number ranges and list markers are not touched and not listed.
    Only the dash and its surrounding spaces change; numbers and placeholders
    stay as they are.
    """
    skip = skip or set()
    positions = [p for p in _dash_positions(text) if p not in skip]
    edits: dict[int, tuple[int, int, str, str]] = {}
    left: list[dict[str, Any]] = []

    def span(pos: int) -> tuple[int, int]:
        a, b = pos, pos + 1
        while a > 0 and text[a - 1] in " \t\u00a0":
            a -= 1
        while b < len(text) and text[b] in " \t\u00a0":
            b += 1
        return a, b

    def ctx(pos: int) -> str:
        return text[max(0, pos - 25):pos + 26].replace("\n", " ")

    used: set[int] = set()
    unsafe_pair: set[int] = set()
    # paired dashes around a short insertion within one sentence
    comma_dash = {p for p in positions if text[:p].rstrip(" \t\u00a0").endswith(",")}
    for i, p in enumerate(positions):
        if p in used or p in comma_dash or i + 1 >= len(positions):
            continue
        q = positions[i + 1]
        if q in comma_dash:
            continue
        middle = text[p + 1:q]
        clean = re.sub(r"\d[.,:]\d", "00", middle)
        if re.search(r"[.!?\n]", clean):
            continue  # different sentences
        if re.search(r"[:;,]", clean) or len(_words(middle)) > PAIR_MAX_WORDS or not _words(middle):
            unsafe_pair.update((p, q))  # an insertion with an enumeration: rewrite, do not guess
            continue
        if text[:p].rstrip().endswith(",") or not text[q + 1:].strip()[:1].isalnum():
            continue
        for pos in (p, q):
            a, b = span(pos)
            edits[pos] = (a, b, ", ", "PAIR")
            used.add(pos)
    for p in positions:
        if p in used:
            continue
        a, b = span(p)
        if p in unsafe_pair:
            left.append({"start": p, "end": p + 1, "excerpt": ctx(p),
                         "message": "Парные тире вокруг вставки с перечнем: перестройте фразу."})
            continue
        before = text[:a]
        after = text[b:]
        nxt = re.match(r"\w+", after)
        if before.endswith(","):
            edits[p] = (a, b, " ", "COMMA_DASH")
        elif nxt and nxt.group().casefold() in _SAFE_NEXT and (before[-1:].isalnum() or before[-1:] in ")₽$€%"):
            edits[p] = (a, b, ", ", "SAFE_NEXT_WORD")
        else:
            left.append({"start": p, "end": p + 1, "excerpt": ctx(p),
                         "message": "Тире нельзя безопасно заменить механически: перестройте фразу."})
    fixes: list[dict[str, Any]] = []
    out = text
    for p in sorted(edits, reverse=True):
        a, b, rep, rule = edits[p]
        fixes.append({"start": a, "end": b, "before": text[a:b], "after": rep,
                      "rule": rule, "excerpt": ctx(p)})
        out = out[:a] + rep + out[b:]
    fixes.reverse()
    return out, fixes, left


# ---- postcheck -------------------------------------------------------------
def _count_issue(rule: str, severity: str, before: int, after: int, what: str) -> dict[str, Any]:
    return _issue(rule, severity, what, -1, -1,
                  f"{what}: в исходном {before}, в ответе {after}.")


def _check_pair(original: str, final: str, genre: str, origin: str,
                author_avoid: list[str] | None, required_literals: list[str] | None,
                variant: bool = False) -> list[dict[str, Any]]:
    gk, ok = genre_kind(genre), origin_kind(origin)
    talk = gk == "conversational"
    strict = talk or ok == "author"
    issues = audit_text(final, genre=genre, author_avoid=author_avoid,
                        required_literals=required_literals)["issues"]
    for item in issues:
        if item["rule_id"] == "FACT_LITERAL_MISSING" and _normal(item["excerpt"]) in _normal(original):
            item["rule_id"] = "FACT_LITERAL_LOST"
            item["message"] = "Защищённый фрагмент исходного текста утрачен в ответе."
    if ok == "author":
        own = _author_dash_positions(original, final)
        for item in issues:
            if (item["rule_id"] == "AUTHOR_AVOID" and item["excerpt"] in {"—", "–"}
                    and item["start"] in own):
                item["severity"] = "warning"
                item["message"] = ("Тире было в исходном тексте автора: профиль его не любит, "
                                   "но авторское тире не меняем.")
    vis_o, vis_f = _visible_prose(original), _visible_prose(final)

    d0, d1 = len(_dash_positions(original)), len(_dash_positions(final))
    if d1 > d0 and (strict or gk == "unknown"):
        issues.append(_count_issue("DASH_ADDED", "error" if strict else "warning", d0, d1,
                                   "Новые тире"))
    if min(d0, d1) > 0 and talk and ok != "author":
        sev = "error" if ok == "ai" else "warning"
        for pos in _dash_positions(final)[:min(d0, d1)]:
            issues.append(_issue("DASH_LEFT", sev, final[max(0, pos - 25):pos + 26], pos, pos + 1,
                                 "Тире в разговорном тексте: замените запятой, точкой или перестройте фразу."))

    for rule, rx, what in (("ARROW_ADDED", _ARROW, "Стрелки"),
                           ("LIST_ADDED", _LIST, "Пункты списка"),
                           ("BRIDGE_ADDED", _BRIDGE, "Мосты-анонсы"),
                           ("NOT_X_BUT_Y_ADDED", _NOT_X, "Обороты «не X, а Y»"),
                           ("WIKI_MARKER_ADDED", _WIKI, "Обороты-приметы машинного текста")):
        c0, c1 = len(rx.findall(vis_o)), len(rx.findall(vis_f))
        if c1 > c0 and gk != "document":
            issues.append(_count_issue(rule, "error" if strict else "warning", c0, c1, what))

    w0, w1 = _WIKI.findall(vis_o), list(_WIKI.finditer(vis_f))
    if talk and ok != "author" and w0 and w1:
        sev = "error" if ok == "ai" else "warning"
        for m in w1[:min(len(w0), len(w1))]:
            issues.append(_issue("WIKI_MARKER_LEFT", sev, m.group(), -1, -1,
                                 "Оборот-примета машинного текста остался: скажите прямо или уберите."))

    lost = _numbers_lost(original, final)
    if lost:
        issues.append(_issue("NUMBER_LOST", "error", ", ".join(lost), -1, -1,
                             "Числа из исходного текста пропали в ответе: " + ", ".join(lost) + "."))
    ph_lost = [ph for ph in dict.fromkeys(_PLACEHOLDER.findall(original)) if ph not in final]
    if ph_lost:
        issues.append(_issue("PLACEHOLDER_LOST", "error", ", ".join(ph_lost), -1, -1,
                             "Заглушки пропали в ответе: " + ", ".join(ph_lost) + "."))
    for m in _SERVICE.finditer(final):
        if not _SERVICE.search(original):
            issues.append(_issue("SERVICE_TEXT_IN_FINAL", "error", m.group().strip(), m.start(), m.end(),
                                 "Служебная строка внутри итогового текста: вынесите её из текста."))

    if ok == "author":
        changed, ratio, n = _changed_words(original, final)
        if changed > max(2, 0.15 * n):
            if variant:
                issues.append(_issue("AUTHOR_TEXT_REWRITTEN", "warning", "", -1, -1,
                    f"Вариант по просьбе автора: изменено слов {changed} из {n} (сходство {ratio:.2f}). "
                    "Покажите его рядом с исходником, исходник не заменяйте."))
            else:
                issues.append(_issue("AUTHOR_TEXT_REWRITTEN", "error", "", -1, -1,
                    f"Текст автора переписан: изменено слов {changed} из {n} (сходство {ratio:.2f}). "
                    "В тексте автора правят только явные кальки и опечатки."))
        elif changed:
            issues.append(_issue("AUTHOR_WORDS_CHANGED", "warning", "", -1, -1,
                f"В тексте автора изменено слов: {changed}. Покажите автору каждую пару из `changes`. "
                "Замена действия, числа, времени, участника, адресата или мотива меняет событие: "
                "её вносят только с согласия автора."))
        if _paragraphs(original) != _paragraphs(final):
            issues.append(_count_issue("PARAGRAPHS_CHANGED", "warning" if variant else "error",
                                       _paragraphs(original), _paragraphs(final), "Абзацы"))
        for claim in _new_claims(original, final):
            issues.append(_issue("NEW_AUTHOR_CLAIM", "warning", claim, -1, -1,
                "Новые слова за автора: «" + claim + "». Это предложение, а не его мысль: "
                "покажите отдельно с пометкой «Новое за автора» и не выдавайте за установленное намерение."))
    if keeps_lines(genre) and _lines(original) != _lines(final):
        issues.append(_count_issue("LINE_BREAKS_CHANGED",
                                   "error" if ok == "author" and not variant else "warning",
                                   _lines(original), _lines(final), "Строки"))
    return issues


def _new_claims(src: str, out: str) -> list[str]:
    """Runs of words the reply adds on top of the author's own: two or more new words in one place.

    A swap of one word for one word is a change, not a new claim; it stays in `changes`.
    """
    a, b = _WORD_TOKEN.findall(src), _WORD_TOKEN.findall(out)
    norm = lambda ws: [w.casefold().replace("ё", "е") for w in ws]
    sm = difflib.SequenceMatcher(None, norm(a), norm(b), autojunk=False)
    return [" ".join(b[j1:j2]) for tag, i1, i2, j1, j2 in sm.get_opcodes()
            if tag in ("insert", "replace") and (j2 - j1) - (i2 - i1) >= 2]


_RETRY_HINTS = {
    "DASH_ADDED": "не добавляй тире: замени их запятой, точкой или перестрой фразу",
    "DASH_LEFT": "в разговорном тексте не оставляй тире: замени запятой, точкой или перестрой фразу",
    "DASH_DENSITY": "убери тире: замени запятой, точкой или перестрой фразу",
    "AUTHOR_AVOID": "убери обороты, которые автор запретил",
    "ARROW_ADDED": "не используй стрелки, скажи словами",
    "LIST_ADDED": "не превращай текст в список, пиши абзацем",
    "BRIDGE_ADDED": "убери мосты-анонсы вроде «И вот что важно», «самое интересное»",
    "NOT_X_BUT_Y_ADDED": "не строй фразы по схеме «не X, а Y», скажи прямо",
    "WIKI_MARKER_ADDED": "убери обороты-приметы вроде «важно отметить», «в заключение», «играет ключевую роль», «по словам экспертов»: скажи прямо",
    "WIKI_MARKER_LEFT": "убери оборот-примету, скажи прямо или удали",
    "NUMBER_LOST": "верни все числа из исходного текста",
    "PLACEHOLDER_LOST": "верни все заглушки из исходного текста",
    "SERVICE_TEXT_IN_FINAL": "не пиши служебные строки внутри текста",
    "AUTHOR_TEXT_REWRITTEN": "это текст автора: верни его слова и исправь только явные кальки",
    "PARAGRAPHS_CHANGED": "не склеивай и не дроби абзацы автора",
    "LINE_BREAKS_CHANGED": "сохрани разбивку на строки",
    "FACT_LITERAL_LOST": "верни защищённые факты",
    "FACT_LITERAL_MISSING": "верни защищённые факты",
    "META_INTRO": "убери вступление",
}


def _retry_prompt(issues: list[dict[str, Any]]) -> str:
    lines = []
    for item in issues:
        if item["severity"] != "error":
            continue
        hint = _RETRY_HINTS.get(item["rule_id"], item["message"])
        detail = item["excerpt"] if item["rule_id"] in {"NUMBER_LOST", "PLACEHOLDER_LOST",
                                                         "AUTHOR_AVOID", "DASH_LEFT",
                                                         "WIKI_MARKER_LEFT"} else ""
        line = f"- {hint}" + (f" ({detail.strip()})" if detail.strip() else "")
        if line not in lines:
            lines.append(line)
    if not lines:
        return ""
    return "Проверка нашла в ответе:\n" + "\n".join(lines) + "\nИсправь только это и верни текст целиком."


def _author_dash_positions(original: str, final: str) -> set[int]:
    """Dashes in `final` that stand where they stood in the author's original."""
    norm_o = _normal(original)
    own = set()
    for m in re.finditer(r"[—–]", final):
        pos = m.start()
        ctx = _normal(final[max(0, pos - 12):pos + 13])
        if ctx and ctx in norm_o:
            own.add(pos)
    return own


def _dash_skip(original: str, final: str, origin: str, author_avoid: list[str] | None) -> set[int]:
    """In an author's text never touch the author's own dashes, even if the profile bans
    dashes: the ban is for dashes a model adds (style marks diagnose, they do not forbid)."""
    if origin_kind(origin) != "author":
        return set()
    return _author_dash_positions(original, final)


_WORD_TOKEN = re.compile(r"[^\W_]+(?:-[^\W_]+)*")


def changed_spans(src: str, out: str, limit: int = 60) -> list[dict[str, str]]:
    """Every changed run of words, as {"was": ..., "now": ...}: the list a person checks by eye.

    It shows a swap of one verb or name as plainly as a rewrite; it cannot tell
    whether the swap changed what happened, so the reader of the list decides.
    """
    a, b = _WORD_TOKEN.findall(src), _WORD_TOKEN.findall(out)
    norm = lambda ws: [w.casefold().replace("ё", "е") for w in ws]
    sm = difflib.SequenceMatcher(None, norm(a), norm(b), autojunk=False)
    spans = [{"was": " ".join(a[i1:i2]), "now": " ".join(b[j1:j2])}
             for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal"]
    return spans[:limit]


def postcheck(original_text: str, final_text: str, genre: str = "chat_message",
              origin: str | None = None, author_avoid: list[str] | None = None,
              required_literals: list[str] | None = None, fix: bool = True,
              variant_requested: bool = False) -> dict[str, Any]:
    """Check a model's reply against the source text and decide what to deliver.

    variant_requested: the author asked to rewrite, strengthen or add to the text, and the
    reply is a variant shown next to the unchanged original. Then a rewrite is a warning,
    the original is not restored, and every run of words said for the author is reported
    as NEW_AUTHOR_CLAIM.

    verdict: PASS — deliver the reply; FIXED — deliver `text` with safe dash fixes;
    RESTORE_ORIGINAL — the author's text was rewritten, deliver the original
    exactly as it was, dashes included; RETRY — ask the
    model again with `retry_prompt`; NEEDS_CONTEXT — the model asked for context.
    """
    for name, value in (("original_text", original_text), ("final_text", final_text)):
        if not isinstance(value, str):
            raise TypeError(name + " must be a string")
    if final_text.strip().upper().startswith("NEEDS_CONTEXT"):
        return {"verdict": "NEEDS_CONTEXT", "text": final_text, "issues": [], "fixes": [],
                "left": [], "blocking": False, "retry_prompt": "", "changes": [],
                "attempted_changes": [], "machine_authorship_inferred": False}
    result = _postcheck(original_text, final_text, genre, origin, author_avoid, required_literals, fix,
                        bool(variant_requested))
    result["changes"] = changed_spans(original_text, result["text"])
    result["attempted_changes"] = (changed_spans(original_text, final_text)
                                   if result["verdict"] == "RESTORE_ORIGINAL" else [])
    return result


def _postcheck(original_text: str, final_text: str, genre: str, origin: str | None,
               author_avoid: list[str] | None, required_literals: list[str] | None,
               fix: bool, variant: bool = False) -> dict[str, Any]:
    args = (genre, origin, author_avoid, required_literals, variant)
    issues = _check_pair(original_text, final_text, *args)
    result = {"verdict": "PASS", "text": final_text, "issues": issues, "fixes": [], "left": [],
              "blocking": False, "retry_prompt": "", "machine_authorship_inferred": False}
    if not any(i["severity"] == "error" for i in issues):
        return result
    text = final_text
    if fix:
        fixed, fixes, left = fix_dashes(final_text, _dash_skip(original_text, final_text, origin, author_avoid))
        if fixes:
            text = fixed
            result["fixes"], result["left"] = fixes, left
            issues = _check_pair(original_text, fixed, *args)
            result["issues"] = issues
            if not any(i["severity"] == "error" for i in issues):
                result.update(verdict="FIXED", text=fixed)
                return result
        else:
            result["left"] = left
    if origin_kind(origin) == "author" and fix and not variant:
        restored = original_text
        rfixes: list[dict[str, Any]] = []
        rest_issues = _check_pair(original_text, restored, *args)
        for item in rest_issues:
            if item["severity"] == "error":
                item["severity"] = "warning"
                item["message"] = "В исходном тексте автора: " + item["message"]
        result.update(verdict="RESTORE_ORIGINAL", text=restored, fixes=rfixes,
                      issues=issues + rest_issues, blocking=False)
        return result
    result.update(verdict="RETRY", text=text, blocking=True, retry_prompt=_retry_prompt(issues))
    return result


_SECTIONS = {"@@original": "original_text", "@@final": "final_text", "@@text": "text"}
_LISTS = {"@@required": "required_literals", "@@avoid": "author_avoid"}
_FLAGS = {"@@variant": "variant_requested", "@@locked": "final_locked"}


def parse_input(raw: str) -> Any:
    """Read the payload as JSON or as plain ``@@`` blocks.

    Plain blocks exist because a JSON heredoc is rejected by the shell checks of
    some agents. A directive is a whole line that starts with ``@@``; the lines
    after ``@@original``, ``@@final`` or ``@@text`` are the text itself.

    A text line that starts with ``@@`` must be written with a backslash in
    front (``\\@@``); exactly one backslash is removed. Once a block is open,
    only another block marker may follow unescaped, so a marker hidden in
    someone's text is an input error instead of silently replacing a field.
    """
    raw = raw.lstrip("\ufeff")
    if not raw.lstrip().startswith("@@"):
        return json.loads(raw)
    payload: dict[str, Any] = {}
    section: str | None = None
    body: list[str] = []
    opened = False

    def close() -> None:
        if section is not None:
            payload[section] = "\n".join(body).strip("\n")

    for line in raw.lstrip().splitlines():
        if section is not None and re.match(r"\\+@@", line):
            body.append(line[1:])
            continue
        if not line.startswith("@@"):
            if section is None:
                if line.strip():
                    raise ValueError("Text outside @@original, @@final or @@text")
                continue
            body.append(line)
            continue
        close()
        section, body = None, []
        name, _, value = line.rstrip().partition(" ")
        value = value.strip()
        if name in _SECTIONS and not value:
            section, opened = _SECTIONS[name], True
            if section in payload:
                raise ValueError("Repeated block: " + name
                                 + ". In your own text write it as \\" + name)
        elif opened:
            raise ValueError("Line starting with @@ inside a text block; "
                             "write it as \\@@: " + line)
        elif name in ("@@genre", "@@origin") and value:
            payload[name[2:]] = value
        elif name in _LISTS and value:
            payload.setdefault(_LISTS[name], []).append(value)
        elif name in _FLAGS and not value:
            payload[_FLAGS[name]] = True
        else:
            raise ValueError("Unknown or incomplete directive: " + line)
    close()
    if "text" in payload and ("original_text" in payload or "final_text" in payload):
        raise ValueError("@@text cannot be combined with @@original or @@final; "
                         "in your own text write it as \\@@text")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fail-on-error", action="store_true",
                        help="Exit 2 when blocking errors are reported.")
    parser.add_argument("--postcheck", action="store_true",
                        help="Check a model reply: original_text, final_text, genre, origin.")
    parser.add_argument("--no-fix", action="store_true",
                        help="With --postcheck: report dashes, do not replace them.")
    parser.add_argument("--author-profile", type=Path,
                        help="Explicitly supplied local JSON author profile; never auto-loaded.")
    args = parser.parse_args(argv)
    try:
        payload = parse_input(sys.stdin.read())
        if not isinstance(payload, dict):
            raise ValueError("JSON input must be an object")
        if args.author_profile is not None:
            profile = json.loads(args.author_profile.read_text(encoding="utf-8"))
            if not isinstance(profile, dict):
                raise ValueError("Author profile must be a JSON object")
            from_profile = profile.get("author_avoid", [])
            from_request = payload.get("author_avoid")
            if from_request is None:
                from_request = []
            if not isinstance(from_profile, list) or any(
                not isinstance(item, str) for item in from_profile
            ):
                raise TypeError("Profile author_avoid must be a list of strings")
            if not isinstance(from_request, list) or any(
                not isinstance(item, str) for item in from_request
            ):
                raise TypeError("Request author_avoid must be a list of strings")
            payload["author_avoid"] = list(dict.fromkeys(
                from_profile + from_request
            ))
        if args.postcheck:
            report = postcheck(
                original_text=payload["original_text"],
                final_text=payload["final_text"],
                genre=payload.get("genre", "chat_message"),
                origin=payload.get("origin"),
                author_avoid=payload.get("author_avoid"),
                required_literals=payload.get("required_literals"),
                fix=not args.no_fix,
                variant_requested=payload.get("variant_requested", False) is True,
            )
        elif "final_text" in payload:
            report = audit_final(
                original_text=payload["original_text"],
                final_text=payload["final_text"],
                genre=payload.get("genre", "chat_message"),
                author_avoid=payload.get("author_avoid"),
                required_literals=payload.get("required_literals"),
                final_locked=payload.get("final_locked", False),
            )
        else:
            report = audit_text(
                text=payload["text"],
                genre=payload.get("genre", "chat_message"),
                author_avoid=payload.get("author_avoid"),
                required_literals=payload.get("required_literals"),
            )
    except (ValueError, TypeError, KeyError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        print("Input error: " + str(exc), file=sys.stderr)
        return 3
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if args.fail_on_error and report["blocking"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
