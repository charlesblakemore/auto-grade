@AGENTS.md

## Claude Code

Claude Code reads this file at session start. The `@AGENTS.md` import above is
the source of truth for repository privacy rules, private-file workflow, and
development guidance.

This repository also includes `.claude/settings.json` with project-scoped
`permissions.deny` rules for the private data directories and file extensions
listed in `AGENTS.md`. These settings are guardrails only; move private grade
files out of the repository with `python ./move_grade_files.py` before using
agentic AI tools, and restore them with `python ./move_grade_files.py copyback`
after development work.
