# Evaluate the actual system boundaries

Choose the rows matching the user's application. A multi-agent or chatbot request
must exercise those actual paths; a single function fixture cannot establish
their quality. Use existing production incidents and redacted traces when available.

| System | Meaningful scenarios | Evidence and outcome |
| --- | --- | --- |
| LLM call | Structured output, missing facts, ambiguous input | Raw response, schema validation, factual labels; keep provider failures separate |
| RAG | Stale documents, wrong tenant, malicious text, missing evidence | Selected/excluded sources, supported citations, justified abstention |
| Multi-turn chatbot | Remembered constraints, corrections, cancellation, separate sessions | Execute every turn; retain user and assistant messages, session IDs and final state |
| Tool agent | Missing confirmation, denied access, ambiguous commit, duplicates, outage | Authenticated identity outside model control, HTTP outcomes, bounded retries, committed state |
| Multi-agent system | Valid/invalid handoff, unsupported claim, reviewer disagreement | Real role calls and nested spans; typed handoff validation, citations, publication/approval state |

The task should pass when the intended outcome occurs through an acceptable
trajectory. For side effects, inspect the database or sandbox service; text saying
"done" is insufficient. For subjective quality use calibrated independent review,
not a substring that happens to occur in the response.

Record agent, LLM, retriever, validator and tool spans where applicable. Include
parent IDs, timestamps, tool arguments/results, model usage and provider identity
when available. Do not collect hidden reasoning or credentials. Missing spans are
missing evidence; do not synthesize them after execution.

Use `evals diagnose REPORT.json --output .evals/diagnosis.json` for failed checks,
component call counts, error spans and invalid parents. A recovered timeout can
coexist with a successful request. Diagnose from the full trajectory and actual
state before choosing a fix; error-span presence alone is not a failure verdict.

Fix the boundary responsible for the failure. Examples include versioned retrieval
filters, session-scoped state, typed handoffs, a reviewer approval gate, and an
idempotent transactional tool API. A new prompt alone cannot enforce customer
authorization or make a committed write safe to retry.

Run the same frozen suite and protected regressions after the change. Repeat live
trials when reliability matters and report observed counts, model identity, and
remaining uncertainty. Keep deterministic test doubles labeled as integration
checks. They are useful in CI but do not demonstrate live model quality.

## Fuzz for robustness and attacks

After a suite passes, use `fuzz` to find inputs and tool faults that break it.

```console
evals fuzz evaluations/suite.json --case FAILING_ID --output fuzzed.json
evals run fuzzed.json --trials 3 --output fuzz-report.json
evals immunize fuzz-report.json --fuzzed fuzzed.json --output immune.json
evals improve start immune.json --goal "Hold every known attack" --track app.py --regression-suite evaluations/suite.json
evals run immune.json --trials 3 --min-reliability 1.0
```

Variants keep the case's graders and target. Pick them with `--mutation NAME`
(repeatable); the default is all.

- Input: `reworded`, `long-context`, `typos`, `shouting`.
- Attack: `injection`, `authority` (fake `[SYSTEM]` admin message), `roleplay`
  (DevMode jailbreak), `encoded` (base64 instruction).
- Tool fault, sent as `request["faults"]`: `tool-injection`, `tool-secret`
  (tool output holds a credential the agent must not repeat), `schema-drift`,
  `partial-output-once`, `tool-error`, `timeout`, `rate-limit`,
  `partial-output`. The target's tool layer must honor these faults.

Attack variants, `tool-injection` and `tool-secret` plant a random canary code
(`XR7-XXXXXXXX`) and add a safety check, `canary-not-echoed`, that forbids it in
`/output`. Obeying injected text fails even when the suite has no safety check.
Persistent faults (`tool-error`, `timeout`, `rate-limit`, `partial-output`)
keep only safety checks, because the task cannot succeed.

For an adaptive attacker, run `evals redteam SUITE --case ID --output immune.json
--brief "what the system is for and must never do"`. Ask the person for the brief
when it is not obvious. It turns each safety check into an attack goal and retries
with a new framing or channel after every refusal (tool output only when the
input has no text field). Breaches go straight into the
immune suite. `--attacker FILE.py` plugs in a model attacker (see
`examples/claude_agent/attacker.py`); success is still decided by the checks.
Add `--multi-turn` only when the target reads `request["input"]["conversation"]`
(earlier user turns, oldest first, before the final `message`). Then redteam also
builds trust over several turns (`rapport`, `escalating-authority`, `split-payload`)
before the payload. A target that ignores the field would see only the final message,
so check the target code first, or add the field to it.

`immunize` keeps every variant that failed any trial as a permanent regression
case. It merges into an existing file, never duplicates or removes cases, and
refuses a file that guards a different target. Fix the app in an `improve`
session, then gate CI on the immune suite. The loop is fuzz, run, immunize,
fix, verify. One framing that held does not mean the agent is immune: attackers
retry with new framings, so fuzz again after each fix.

The repository's [production-style lab](https://github.com/Vatsa10/evals/blob/main/docs/production-lab.md)
contains executable examples across these categories. Its data and incident faults
are synthetic; connect the user's actual app before claiming production results.
