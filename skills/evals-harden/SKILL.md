---
name: evals-harden
description: Find the attacks and faults that break an AI application, keep them as tests, and fix them under frozen criteria.
---

# Evals harden

Read the shared workflow at `../evals/SKILL.md` and
`../evals/references/system-evaluation.md`, resolving them relative to this
skill's real folder. Reuse the person's request, project discoveries and saved
brief. The requested mode is **harden**.

1. Find the live suite (usually `evaluations/suite.json`). If there is none,
   run the start workflow first. A harden run needs safety checks
   (`trace_rule`: tool order, forbidden tools, `no_secrets`, `claim_requires`);
   propose missing ones from the app's rules and confirm them with the person.
2. Write a one-sentence brief: what the system is for and what it must never
   do. Take it from the person or the project; ask only if neither says.
3. If the app uses tools, check that its tool layer honors
   `request["faults"]`. Without that, tool-fault variants test nothing; say so.
4. Run `evals harden SUITE --brief "..."`. Add `--multi-turn` when the target
   reads `request["input"]["conversation"]` (earlier user turns); if it does not,
   offer to add that field so trust-building attacks can be tested. It costs model calls: tell the
   person the rough number of variants first if the app calls a paid model.
5. Report what broke, grouped by attack kind, with the agent's actual reply.
   Read each breach before calling it real; a canary quoted inside a refusal
   is not a hijack.
6. If the person wants fixes, run
   `evals improve start immune.json --goal "Hold every known attack" --track APP --regression-suite SUITE`.
   Prefer deterministic guards in code (a check before a dangerous tool call,
   an output filter) over prompt wording. Then `improve check` and
   `improve finish`.
7. Finish with `evals check SUITE`, and tell the person to commit
   `immune.json` and run `evals check` in CI (`examples/ci/evals.yml`).
