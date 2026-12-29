# Zhivoy Redaktor (Living Editor)

[Русский](README.md) · **English**

A Claude Code and Codex skill for editing **Russian** text. It cuts officialese and AI clichés and tries to leave a real voice alone. The skill's instructions and replies are in Russian. Version 0.4.4.

In a small blind comparison (6 sample texts, one model, one run each) a model judge picked the skill's version over a plain "make it sound human" request in 6 of 6, in two passes. A second judge (Claude, one pass) also picked the skill in 6 of 6. The comparison was run on version 0.4.3. The plain request kept the author's voice better in 1 of 6. The skill costs several times more tokens and time. Details in Russian: [docs/comparison.md](docs/comparison.md).

Install: clone this repository and copy `skills/living-editor` to `~/.claude/skills/` (Claude Code) or `~/.agents/skills/` (Codex). Invoke it with `/living-editor` or `$living-editor`.

It edits wording. It does not check facts or tell who wrote a text. Your text goes to the provider of the model you use.

Tests: `python3 -m unittest discover -s skills/living-editor/tests -p 'test_*.py'`. License: MIT.
