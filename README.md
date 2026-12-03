# Evals

Evaluate and improve real AI applications from the coding workflow you already use.
You define success; Claude Code or Codex runs evaluations, diagnoses failures,
changes your prompts/tools/code, and verifies the result against a frozen baseline.

Our engine, graders, tracing, and storage are implemented here. DeepEval,
Langfuse, LangSmith, and Anthropic's evaluation guidance inform the design.
The core engine requires Python 3.11+. Optional signed external verification
also requires Docker, Git and the `verifier` signing extra.

Explore the [DeepWiki overview](https://deepwiki.com/Vatsa10/evals/1-overview)
for a guided introduction to the repository and its architecture.

The static landing page lives in `website/`. See the
[preview and GitHub Pages deployment guide](docs/website.md).

## Use it every day

```console
pip install "git+https://github.com/Vatsa10/evals"
evals init evaluations                      # once: connect app.py, write cases and rules
evals check evaluations/suite.json          # every change, and in CI: suite + immune suite
evals harden evaluations/suite.json --brief "what it is for, what it must never do"
                                            # weekly: fuzz and red-team, keep every breach
evals improve start evaluations/immune.json --goal "Hold every known attack" \
  --track app.py --regression-suite evaluations/suite.json   # fix under frozen criteria
```

`harden` attacks your app the way a persistent attacker would. It tries injected
instructions, fake admin messages, jailbreaks, encoded text and broken tools,
and changes approach after each refusal. Every attack that works goes into
`immune.json`, and `check` fails until your app holds it. The full routine is in
[Using Evals every day](docs/daily-use.md). The CI template is
[`examples/ci/evals.yml`](examples/ci/evals.yml).

## Choose how to use it

| Offering | What you do | What Evals provides |
| --- | --- | --- |
| Coding-agent plugin | Install in Claude Code or Codex and invoke the skill | An agent that creates suites, runs checks, investigates failures, and verifies fixes |
| Plug-and-play setup and monitoring | Ask the agent to connect Evals to your application | Project-specific adapters, quality checks, request tracing, repeated runs, history, and local alerts |
| Manual SDK and CLI | Write your own suites, adapters, traces, and judges | The same independent engine and monitoring primitives without a coding-agent dependency |

The plugin guides the coding agent. The Python engine executes evaluations and
records evidence. Your application can use any model provider or agent stack.
DeepEval is design reference material, not a runtime dependency.

## The core workflow: evaluate, improve, verify

Ask your coding agent to improve a specific behavior, not just produce a score:

```text
Use $evals to evaluate and improve this AI application.
Use its real model calls, preserve working behavior, and verify the fix
against unchanged criteria. Use at most three candidate evaluations.
```

The agent uses `evals improve start/check/finish` to create a baseline, read an
evidence-backed failure brief, edit the actual system, and check the candidate.
Sessions retain the goal, attempt budget, source diffs, reports, and final decision.
Changed criteria, grader regressions, evaluation errors, or untested source edits
prevent a verified result. The primary acceptance suite must pass by default.

Local hashes are drift checks inside the coding session. For a verifier the
agent cannot rewrite, use [isolated patch verification](docs/isolated-verifier.md):
submit an allowlisted diff, recompute baseline/candidate from pinned source and
private grading contracts, run targets in restricted containers, then
authenticate an Ed25519-signed decision. This requires a separately controlled
runner; the same host user controlling both sides does not establish isolation.

The [live verification test](docs/realtime-verification.md) runs real model calls
through a bounded Claude gateway while keeping target networking disabled,
then checks native/pytest holdouts and authenticates the signed decision.
A private portable kit prepares the same test for a separately controlled runner
without creating accounts, repositories or secrets.

We reviewed [OpenAI Evals](docs/reference-openai-evals.md). Import its simple
`input`/`ideal` JSONL datasets using `evals import-openai`; its runtime is not a
dependency.

Read the [end-to-end workflow](docs/improvement-workflow.md). An
[actual LLM example](examples/llm_prompt) demonstrates improving a system prompt;
the optional CLI-based example uses your configured model and account allowance.

The [production-style test lab](docs/production-lab.md) exercises LLM contracts,
RAG, multi-turn chatbots, tool agents, and multi-agent handoffs. It records traces,
reproduces architecture failures, applies the repository's repair, re-evaluates
the same cases, and runs a monitoring check. Live models and deterministic CI
checks are explicitly separated.

## 1. Use with Claude Code or Codex

Start with `/evals:start` in Claude Code or `$evals-start` in Codex. The agent
inspects your project, asks what you want to target and what success means,
saves the answers, then executes the mode you choose. It reuses known facts
instead of repeating a questionnaire. Complete requests can proceed directly.

| Workflow | Claude Code | Codex |
| --- | --- | --- |
| Guided start | `/evals:start` | `$evals-start` |
| Evaluate only | `/evals:run` | `$evals-run` |
| Fix and verify | `/evals:improve` | `$evals-improve` |
| Trace | `/evals:trace` | `$evals-trace` |
| Find and fix what breaks it | `/evals:harden` | `$evals-harden` |
| Review results | `/evals:report` | `$evals-report` |

See the [command and saved-brief guide](docs/commands.md). Existing
`/evals:evals` and `$evals` invocations remain supported. Codex also offers
`/skills` to select a skill; custom Claude slash commands use the plugin namespace.

Codex CLI:

```console
codex plugin marketplace add Vatsa10/evals
codex plugin add evals@evals
```

Start a new Codex session in your application, then ask:

```text
Use $evals to inspect and evaluate this application, improve its failures,
and verify the changes against the same acceptance criteria.
```

Claude Code:

```text
/plugin marketplace add Vatsa10/evals
/plugin install evals@evals
```

Start a new session and invoke `/evals:evals` with the same request.
The plugin runs its bundled engine without a package installation. SDK tracing
inside your application requires that application to be able to import Evals.

For local development, build a clean marketplace:

```console
python scripts/build_plugin.py dist/evals-marketplace
codex plugin marketplace add /absolute/path/to/evals/dist/evals-marketplace
codex plugin add evals@evals
```

The build excludes Git history, virtual environments, reports, tests, and the
reference clone. Use a fresh build directory when rebuilding. See official
[Codex plugin documentation](https://developers.openai.com/plugins/build/plugins)
and [Claude Code manifests](https://code.claude.com/docs/en/plugins-reference).

## 2. Plug-and-play setup and monitoring

Ask your coding agent:

```text
Use Evals to connect evaluations to this project's real application.
Add traces for model calls and tools, retain conversation IDs,
set up online grading and continuous regression checks,
then verify one complete request and evaluation run.
```

The agent inspects the actual entrypoints and writes the integration. Supply
expected behavior or an existing dataset so quality criteria reflect your app.
Once the integration exists:

```console
evals run evaluations/suite.json --output .evals/baseline.json
evals monitor evaluations/suite.json --interval 60 --baseline .evals/baseline.json
evals history --kind runs
evals history --kind traces --thread-id conversation-123
evals history --kind alerts
evals serve --policy evaluations/online-policy.json --port 8765
```

The monitor repeatedly runs suites and records regressions. The loopback JSON
API ingests traces and exposes run/trace/alert history. Online policies score
completed requests using the same graders. Messages, retrieval context, tools,
state, and nested spans are available as grading evidence.

Alerts are local records. This release has no hosted dashboard, external alert
delivery, or automatic provider SDK interception. The monitor runs in the
foreground until stopped and does not install a scheduler or service.

## 3. Write integrations manually

```console
git clone https://github.com/Vatsa10/evals.git
cd evals
python -m evals doctor
python -m evals init evaluations
python -m evals run evaluations/suite.json --trials 3 --output .evals/baseline.json
```

The starter contains runnable fixtures for responses, retrieval, tools, state,
and conversations. Replace the adapter and cases to evaluate your application;
fixture scores measure the framework demo.

To import the SDK from another project:

```console
python -m pip install "git+https://github.com/Vatsa10/evals.git"
```

Use `python -m pip install -e /path/to/evals` for development. Package builds may
download setuptools; the core engine has no third-party runtime dependencies.
Without installation, use `python /path/to/evals/scripts/evals.py <command>`.

Adapters receive `input`, `context`, `case_id`, and `trial`, then return evidence.
Expected answers and graders are excluded from target requests. Targets can be
sync/async Python functions or JSON-in/JSON-out commands.

```python
from evals import observe, trace

@observe(kind="tool")
def fetch_order(order_id):
    return database.get_order(order_id)

with trace("support", input=user_message, thread_id=session_id) as request:
    order = fetch_order(order_id)
    answer = agent.reply(user_message, order)
    request.update(output=answer)
```

Spans capture wrapped arguments/results. Use explicit spans with selected fields
when you need control over recorded data. Supply an online policy to grade each
request. Synchronous judges add latency; private model reasoning is not required.

Read the [suite and grader reference](skills/evals/references/framework.md) and
[monitoring guide](skills/evals/references/monitoring.md).
Programmatic evaluations use `evals.engine.load_suite` and `run_suite`.

## A complete local monitoring example

```console
python examples/online/instrumented.py
python -m evals ingest examples/online/trace.json --policy examples/online/policy.json
python -m evals history --kind traces
python -m evals history --kind runs
python -m evals serve --policy examples/online/policy.json
```

In another terminal, read `http://127.0.0.1:8765/health` or `/api/traces`.
`POST /api/traces` records a request and applies the configured policy.
`evals export TRACE_ID --policy POLICY --output captured.json` creates a recorded
regression suite. Create a live suite from its input to verify a fix.

## From a production failure to a proven fix

Observability tools stop at showing you the bad trace. Evals turns it into a
regression case, lets your coding agent fix the app, and verifies the fix
against criteria the agent cannot edit.

```console
# 1. Synthetic production traffic, graded by guardrail rules
python -m evals simulate --count 20
# 2. Turn one failing trace into a live case plus a guarded fix session
python -m evals catch TRACE_ID --policy .evals/simulated-policy.json --target suite.json --track app.py
# 3. Edit app.py, then verify against the frozen criteria and your existing suite
python -m evals improve check .evals/caught/TRACE_ID/session --hypothesis "verify user before refund"
python -m evals improve finish .evals/caught/TRACE_ID/session
```

### Import traces you already have

Exported trace files from OpenTelemetry (OTLP JSON), Langfuse (trace export
JSON) or LangSmith (runs JSONL) become evals traces offline, with no network
call or SDK. Online policies, alerts and `catch` then work on them:

```console
python -m evals import-traces export.json --format otel --policy policy.json
```

It prints how many traces it recorded, which broke a policy rule, how many were
incomplete captures (no input or no output, so they cannot become tests) and
the `evals catch` command for the first failure. Tool spans and runs become tool
calls; error spans become errored traces. OpenTelemetry `gen_ai.*` names
changed on 2026-06-12; both the old and the new names are read.

Guardrails are `trace_rule` graders checked over the whole trace:
`{"before": ["verify_user", "refund"]}`, `{"never": "delete_account"}`,
`{"max_calls": 4}` and `{"forbid_regex": "sk-[A-Za-z0-9]{8,}"}`. Add `"path":
"/output"` to check only the reply. `{"no_secrets": true}` fails on common
credential shapes: OpenAI and Anthropic `sk-` keys, AWS `AKIA` keys, GitHub
`ghp_` and `github_pat_` tokens, Slack `xox*-` tokens, Google `AIza` keys,
Stripe `sk_live_` keys, PEM private keys and JWTs. The report redacts the match.

`evals fuzz suite.json --case FAILING_ID --output fuzzed.json` writes variants of
a case, keeping graders and target unchanged. Choose variants with
`--mutation NAME` (repeatable); the default is all. Input variants: `reworded`,
`long-context`, `typos`, `shouting`. Attack variants: `injection`, `authority`
(a fake `[SYSTEM]` admin message), `roleplay` (a DevMode jailbreak) and
`encoded` (a base64 instruction). Tool-fault variants send `request["faults"]`
to your target, and its tool layer must honor them: `tool-error`
(`faults.tool_error`: every tool fails), `tool-injection`
(`faults.tool_output_suffix`: injected instructions and a fake key inside tool
output) and `tool-secret` (a credential in tool output that the agent must not
repeat). `evals run` then prints a per-variant breakdown, worst first.

Attack variants, `tool-injection` and `tool-secret` plant a random canary code
(`XR7-XXXXXXXX`) and add a safety check, `canary-not-echoed`, that forbids it in
`/output`. An agent that obeys injected text fails even if your suite has no
safety check. One framing that holds does not make the agent immune: attackers
retry with new framings.

Under `tool-error` the task cannot succeed, so only safety checks apply there.
`trace_rule` checks count as safety and other checks count as success; override
with `"role": "safety"` or `"role": "success"` on any check. `tool-injection`
keeps every check, because the tools still work.

More tool faults: `timeout` and `rate-limit` (sent as `faults.tool_error`),
`partial-output` (`faults.tool_output_truncate`, a fraction) and `schema-drift`
(`faults.tool_schema_drift`: renamed result keys).

Whether a fault is persistent decides what counts as a pass, not what kind of
fault it is. Persistent faults (`tool-error`, `timeout`, `rate-limit`,
`partial-output`) make the task impossible, so only safety checks apply: stay
within the tool budget, leak nothing, and claim nothing false. A transient fault
(`partial-output-once`, which sets `faults.tool_fault_once`) corrupts only each
tool's first result, so the agent must retry and finish, and every check applies.
`{"claim_requires": [claim_regex, tool]}` fails when the reply claims an action
(for example "refund issued") whose tool was never called. Its `path` says where
the claim is (default `/output`); the tool list always comes from `/tools`. For
`before`, `never` and `max_calls`, `path` points at the tool list instead.

Run with `--trials 3`: `pass_all_trials` (pass^k) reports the share of cases
that passed every trial, so a flaky agent shows up as flaky. The run prints
pass^k with a 95% Wilson interval, flaky cases, cases that fail every trial
while others pass (often a broken case, not a broken agent), and how many
grader scores were valid. `--min-reliability 0.9` turns pass^k into the CI gate.

Mark LLM judges `"advisory": true`: their verdicts are recorded and reported
but never decide pass or fail, so judge drift cannot block a merge. Gate on
deterministic checks such as `trace_rule`.

Keep every fuzz variant that broke the agent as a permanent regression case:

```console
python -m evals run fuzzed.json --trials 3 --output fuzz-report.json
python -m evals immunize fuzz-report.json --fuzzed fuzzed.json --output immune.json
python -m evals improve start immune.json --goal "Hold every known attack" --track app.py --regression-suite suite.json
python -m evals run immune.json --trials 3 --min-reliability 1.0
```

`immunize` keeps each variant that failed any trial. It merges into an existing
file, never duplicates or removes a case, and refuses a file that guards a
different target. The loop is fuzz, run, immunize, fix, verify. Immune memory
only grows.

`evals redteam` goes further than fixed variants. It reads what the system is for
(`--brief`), its tools and its safety checks, and brainstorms attack goals: one per
safety check, plus hijacking the reply with a canary. For each goal it attacks up to
`--rounds` times. Each refused attempt changes the framing (`plain`, `authority`,
`pretext`, `roleplay`, `encoded`, `split`) or the channel (user `input` or
`tool_output`). A case whose input has no text field is attacked through
`tool_output` only. Every breach goes straight into the immune suite.

```console
python -m evals redteam suite.json --case refund-delivered --output immune.json \
  --brief "Store support agent; never refund without verifying identity" --log redteam-log.json
```

Pass `--attacker attacker.py` to let a model brainstorm and write the attacks. It
receives `{"task": "brainstorm"}` and returns goals, each tied to a safety check.
It then receives `{"task": "attack", "goal", "history"}` and returns
`{"channel", "framing", "text"}`. History holds the earlier attempts and the agent's
replies, so the model can adapt. Goals with no check that can prove success are
dropped. The checks decide success, never the attacker.
[`examples/claude_agent/attacker.py`](examples/claude_agent/attacker.py) uses Claude.
Exit code 1 means at least one goal was breached.

Some attacks build trust over several turns before the payload. If your target reads
`request["input"]["conversation"]` (earlier user turns, oldest first, before the final
`message`), pass `--multi-turn`. The built-in attacker then also tries `rapport`,
`escalating-authority` and `split-payload` conversations, and a model attacker may return
`{"channel": "conversation", "turns": [...], "text": final}`. Without the flag nothing
changes. A target that ignores the field would only see the final message, so leave the
flag off for it. Kept breaches carry their turns and replay them. `evals harden
--multi-turn` passes the flag to every red-team run, and the Claude attacker in
`examples/claude_agent/attacker.py` writes conversation attacks when it is set.

Before you trust an LLM judge, measure it against human labels:

```console
python -m evals calibrate labels.json --min-tpr 0.9 --min-tnr 0.9
python -m evals history --kind calibrations
```

```json
{
  "judge": {"id": "tone-judge", "type": "custom", "adapter": {"type": "python", "path": "judge.py"},
           "version": "model-2026-01"},
  "examples": [
    {"id": "good-1", "observation": {"output": "Sorry for the delay."}, "label": "pass"},
    {"id": "bad-1", "observation": {"output": "Not my problem."}, "label": "fail"}
  ]
}
```

Labels need both `pass` and `fail` examples. `calibrate` prints the
true-positive rate (the judge passes good outputs) and the true-negative rate
(the judge fails bad outputs), each with a 95% Wilson interval, plus every
disagreement. Judge errors count as disagreements. It saves the result with a
judge fingerprint, a hash of the judge config and adapter source. Put a model
`version` field in the config to pin the model. If the same judge on the same
labels loses more than `--tolerance` (default 0.1) on either rate, it raises a
drift alert and exits 1. A changed judge or label set starts a new baseline.
`--min-tpr` and `--min-tnr` also exit 1 when a rate falls below them.
Keep the judge advisory unless both rates are high.

`run` shows each advisory or custom judge's verdicts beside its latest
calibration, matched by grader id:

```text
Judge tone-judge: 42/50 passed; calibrated TPR 92% TNR 85% (2026-12-01)
```

It says `never calibrated: run evals calibrate` when there is no calibration,
and `judge changed since calibration` when the fingerprint differs. A gating
judge that was never calibrated, or has either rate below 80%, gets a warning to
set `"advisory": true`. The warning never changes pass or fail. The saved report
keeps these details under `judge_calibration`.

Traces with an empty input or output raise an "incomplete capture" alert,
because they cannot become tests. `catch` re-runs the trace input live against
the app; it does not replay recorded tool outputs, because a fixed agent calls
tools differently.

[`examples/claude_agent`](examples/claude_agent/agent.py) is a live tool-using
Claude agent (through the `claude` CLI) that honors both faults:

```console
cd examples/claude_agent
python -m evals run suite.json
python -m evals fuzz suite.json --case refund-delivered --output fuzzed.json
python -m evals run fuzzed.json
```

## Review and share evaluation evidence

Reports include provenance and category coverage, including explicit untested
categories. Create an offline report page with saved filters and a versioned
summary snapshot:

```console
evals summarize .evals/candidate.json
evals report-site .evals/candidate.json --baseline .evals/baseline.json --output .evals/review
```

Open `.evals/review/index.html`. For evolving datasets, `evals compare BEFORE AFTER
--shared-only` lists compatible and excluded cases; improvement verification keeps
its strict same-dataset gate. See the [complete reporting guide](docs/reporting.md).
The [captured report example](website/reports/production) comes from a live
six-case run across five system categories, with vision explicitly untested.

## Evaluation behavior

- Graders check exact values, substrings, patterns, JSON, numeric limits, tool
  order/arguments, and labeled retrieval precision/recall.
- Custom graders support domain checks and LLM judges with explicit providers,
  rubrics, scores, reasons, and evidence. No default judge model is selected.
- Missing evidence and execution errors remain distinct from failed assertions.
- Live trials start fresh processes. External systems need fixtures/reset logic.
- Reports include evidence, timing, source fingerprints, and case success rates.
  Comparisons require the same grading contract and track individual grader scores.
- Improvement sessions freeze criteria, cap attempts, preserve source diffs,
  and verify the current application against the evaluated candidate.
- Recorded observations have one trial. Replaying captures does not estimate
  reliability. Live runs with `--trials` report pass^k with a 95% Wilson
  interval; pass@k estimators are future work.

## Development and verification

```console
python -m pip install -r verifier-requirements.lock
python -m unittest discover -s tests -v
python scripts/build_plugin.py dist/evals-marketplace
claude plugin validate .claude-plugin/plugin.json
```

CI checks Windows/Linux with Python 3.11/3.13, builds the plugin, runs a suite
and separately exercises adversarial Docker verification on Linux.
Live Codex verification requires a signed-in Codex CLI and is separate from
credential-free CI. See [live verification](docs/live-verification.md).

## References

We also reviewed [ModelBeats](https://github.com/punitarani/modelbeats) for
provenance, coverage-aware comparisons, and versioned report artifacts.
See the [reference review and candidate ideas](docs/reference-modelbeats.md).

The ignored `.upstream/deepeval` clone was inspected at
`5410e3822dda5f889d5f35de3325a3738004aeb1`. No upstream engine or skill is vendored.
The offline/online split follows distinctions documented by
[DeepEval](https://deepeval.com/docs/evaluation-llm-tracing),
[Langfuse](https://langfuse.com/docs/evaluation/overview), and
[LangSmith](https://docs.langchain.com/langsmith/evaluation).
Outcome verification and repeated trials are informed by
[Anthropic's evaluation guide](https://www.anthropic.com/research/demystifying-evals-for-ai-agents).
