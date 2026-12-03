---
name: evals-run
description: Evaluate an existing AI application against its acceptance criteria without fixing application behavior.
---

# Evals run

Read the shared workflow at `../evals/SKILL.md` and
`../evals/references/intake.md`, resolving them relative to this skill's real
folder. Reuse the person's request, project discoveries and saved brief.
The requested mode is **evaluate**. Preserve that scope when collecting missing
requirements and executing the workflow.
Do not ask again for facts already supplied. Do not run target calls or make
application edits while critical intake questions are unanswered.
For reliability, run `--trials 3 --min-reliability 0.9`. For robustness,
`fuzz` and `immunize` are in scope; they add test cases, not app fixes.
