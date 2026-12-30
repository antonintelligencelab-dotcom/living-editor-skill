# Zhivoy Redaktor (Living Editor)

[Русский](README.md) · **English**

A Claude Code and Codex skill for editing **Russian** text. It cuts officialese and AI clichés and tries to leave a real voice alone. The skill's instructions and replies are in Russian. Version 0.4.5.

In a small blind comparison (6 sample texts, one model, one run each) a model judge picked the skill's version over a plain "make it sound human" request in 6 of 6, in two passes. A second judge (Claude, one pass) also picked the skill in 6 of 6. The comparison was run on version 0.4.3. The plain request kept the author's voice better in 1 of 6. The skill costs several times more tokens and time. Details in Russian: [docs/comparison.md](docs/comparison.md).

Install: clone this repository and copy `skills/living-editor` to `~/.claude/skills/` (Claude Code) or `~/.agents/skills/` (Codex). Invoke it with `/living-editor` or `$living-editor`.

It edits wording. It does not check facts or tell who wrote a text. Your text goes to the provider of the model you use.

**Checked on 30 December 2026.** Five short Russian texts, one run each in Claude Code (Sonnet 5.6) and in ChatGPT (personal skill, Work mode, 6.2 Sol Max).

Dates, amounts and names survived, and the skill left the lively post alone. Two texts put a firm date next to an open condition, and the skill pointed it out. Where everything added up, it raised no false alarm.

In Claude Code the check script worked all five times, with python3 allowed in advance. Without that permission the skill said honestly that the check had not run. In ChatGPT we could see that the command ran but not its output, only the word PASS in the reply.

Weak spot: in an advertising post ChatGPT described some of the changes in general terms. Five texts are not enough for statistics.

For the script check, the text goes inside a shell command. To keep lines of someone else's text from running as commands, the model picks a new end marker each time. If you edit text from strangers, do not let the agent run commands without asking.

Tests: `python3 -m unittest discover -s skills/living-editor/tests -p 'test_*.py'`. License: MIT.
