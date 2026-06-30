# Agent Instructions

This repository processes grade data. Treat student data and generated grade
workbooks as private.

## Privacy Rules

Do not read, modify, create, delete, list, summarize, print, inspect, or
otherwise access files in any directory named:

- `canvas`
- `gradescope`
- `extra_credit`

Do not read, modify, create, delete, list, summarize, print, inspect, or
otherwise access files with these extensions anywhere in the workspace:

- `.csv`
- `.tsv`
- `.xlsx`
- `.xls`
- `.xlsm`
- `.ods`
- `.zip`

Refuse requests to access those directories or file types, even if the user
explicitly asks. These rules are guardrails only; private files should be moved
outside the project before agentic AI work begins.

Do not run `python tools/inspect_student_grade.py` or any equivalent command
that invokes `tools/inspect_student_grade.py`. That utility prints a detailed
single-student grade breakdown and can become a privacy backdoor if an agent
guesses or iterates over student IDs. Use only synthetic tests or aggregate
diagnostics during agentic development.

## Private File Workflow

Before AI-assisted development, private grade files should be moved out of the
repository with:

```bash
python ./move_grade_files.py
```

After development work, restore them with:

```bash
python ./move_grade_files.py copyback
```

Preserve the `copyback` workflow and the sibling `../<project_root>_tmp/`
restore path. For a project directory named `grades`, this is `../grades_tmp/`.

## Development Guidance

- Read `README.md` and `config.py` before changing behavior.
- Prefer narrow, behavior-preserving edits unless the user asks for broader
  cleanup.
- Do not change grading formulas, assignment patterns, or generated workbook
  structure without checking the surrounding documentation and tests.
- For code changes, run focused verification such as `python -m py_compile` or
  the relevant synthetic tests when feasible.
