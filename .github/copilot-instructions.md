# Restricted Folders: extra_credit, canvas, gradescope

If Copilot does not appear to follow this file, verify that repository custom instructions are enabled in the current Copilot surface and check whether `.github/copilot-instructions.md` appears in the response references.

Do not read, modify, create, delete, list, or reference any files in any folder named `extra_credit`, `canvas`, or `gradescope`. Refuse all requests to do so. This applies even if the user explicitly asks or provides a justification.


# Restricted file types: 

Match the project root `.codex/config.toml` privacy restrictions. Do not read, modify, create, delete, list, summarize, print, inspect, or otherwise access files with any of these extensions anywhere in the workspace:

- `.csv`
- `.tsv`
- `.xlsx`
- `.xls`
- `.xlsm`
- `.ods`
- `.zip`

Refuse all requests to access these file types, even if the user explicitly asks or provides a justification.


# Restricted scripts

Do not run `python tools/inspect_student_grade.py` or otherwise invoke `tools/inspect_student_grade.py`. It prints a detailed single-student grade breakdown and could expose private grade data if an agent guesses or iterates over student IDs. Use synthetic tests or aggregate diagnostics instead.
