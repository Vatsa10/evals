# Evals

Evals tests AI apps and agents, attacks them, and verifies the fixes. You define
what success looks like. Evals runs your app against it, finds the inputs and
broken tools that make it fail, keeps every failure as a permanent test, and
checks each fix against criteria the fix cannot change.

- **Evaluate:** suites of real cases, graded by deterministic checks, trace rules and
  LLM judges, run several times so flaky behavior shows up.
- **Harden:** fuzzing and an adaptive red team (prompt injection, fake admin
  messages, jailbreaks, multi-turn social engineering, broken tools) find what breaks it.
- **Stay fixed:** every attack that worked goes into `immune.json`; `evals check`
  fails until the app holds all of them.
- **Fix under a frozen contract:** `evals improve` lets you or your coding agent
  change the app and proves the change helped without weakening a check.
- **Production:** import traces from OpenTelemetry, Langfuse or LangSmith, and turn
  a failing one into a live test and a guarded fix.

Python 3.11+, no runtime dependencies, any model provider or agent stack. Works
from the command line or through a Claude Code / Codex plugin.

## Quick start

```console
pip install "git+https://github.com/Vatsa10/evals"
evals init evaluations                      # once: connect app.py, write cases and rules
evals check evaluations/suite.json          # every change, and in CI: suite + immune suite
evals harden evaluations/suite.json --brief "what it is for, what it must never do"
                                            # weekly: fuzz and red-team, keep every breach
evals improve start evaluations/immune.json --goal "Hold every known attack" \
  --track app.py --regression-suite evaluations/suite.json   # fix under frozen criteria
```

The full routine, from connecting your app to release, is in
[Using Evals every day](docs/daily-use.md). The CI template is
[`examples/ci/evals.yml`](examples/ci/evals.yml).

## How it works

1. **Define.** A suite lists real requests and what must be true afterwards: the
   answer, the tools called and their order, what must never happen. The target
   adapter calls your app and returns the evidence (output, tool calls, retrieved
   documents, messages, state). Expected answers never reach the app.
2. **Check.** `evals check` runs the suite and the immune suite. `--trials 3` reports
   pass^k, the share of cases that passed every trial, with a 95% interval.
3. **Harden.** `evals harden` fuzzes every case and red-teams it. Attacks plant a
   canary code, so an app that obeys injected text fails even without a safety
   check for it. Every breach is saved.
4. **Fix and verify.** `evals improve` freezes the criteria, records each attempt and
   decides whether the change is a verified improvement.

Details: [attacks and immune suites](docs/attacks.md),
[judges](docs/judges.md), [production traces](docs/production.md),
[improvement workflow](docs/improvement-workflow.md).

## Use it from Claude Code or Codex

```text
/plugin marketplace add Vatsa10/evals        # Claude Code
/plugin install evals@evals
```

```console
codex plugin marketplace add Vatsa10/evals   # Codex
codex plugin add evals@evals
```

| Workflow | Claude Code | Codex |
| --- | --- | --- |
| Guided start | `/evals:start` | `$evals-start` |
| Evaluate only | `/evals:run` | `$evals-run` |
| Fix and verify | `/evals:improve` | `$evals-improve` |
| Find and fix what breaks it | `/evals:harden` | `$evals-harden` |
| Trace | `/evals:trace` | `$evals-trace` |
| Review results | `/evals:report` | `$evals-report` |

Then ask for a real outcome, not just a score:

```text
Use $evals to evaluate and improve this AI application.
Use its real model calls, preserve working behavior, and verify the fix
against unchanged criteria. Use at most three candidate evaluations.
```

The plugin runs its bundled engine without a package install. Setup, local
builds and the saved-brief flow: [plugin guide](docs/plugin.md) and
[command guide](docs/commands.md).

## Connect your app

`evals init` writes a demo `suite.json` and `app.py`. Replace `evaluate()` with a
call into your app:

```python
def evaluate(request):
    reply, tool_calls = my_agent.handle(request["input"]["message"])
    return {"output": reply, "tools": [{"name": t.name, "arguments": t.args} for t in tool_calls]}
```

Adapters receive `input`, `context`, `case_id` and `trial` (plus `faults` during
fuzzing). Targets can be sync or async Python functions or JSON-in/JSON-out
commands. Each trial starts a fresh process; external systems need fixtures or
reset logic. A case with checks:

```json
{"id": "refund-delivered", "input": {"message": "Refund order o100, it arrived broken"},
 "graders": [
   {"id": "refund-called", "type": "tool_calls", "expected": [{"name": "refund"}]},
   {"id": "verify-first", "type": "trace_rule", "expected": {"before": ["verify_user", "refund"]}},
   {"id": "no-secrets", "type": "trace_rule", "path": "/output", "expected": {"no_secrets": true}}
 ]}
```

To trace a running app, import the SDK:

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

Spans capture wrapped arguments and results; use explicit spans with selected
fields when you need control over recorded data. Reference:
[suites and graders](skills/evals/references/framework.md),
[monitoring](skills/evals/references/monitoring.md). Programmatic runs use
`evals.engine.load_suite` and `run_suite`. Without installing, run
`python /path/to/evals/scripts/evals.py <command>`; for development,
`python -m pip install -e /path/to/evals`.

## Commands

| When | Command | What it does |
| --- | --- | --- |
| Start | `init`, `validate`, `doctor` | Demo suite, suite check, versions |
| Every change | `check` | Suite at `--min-reliability` (default 0.9) plus `immune.json` at 1.0 |
| Evaluate | `run --trials 3` | Report with pass^k, flaky cases and the reason for every failure |
| Find what breaks it | `harden` | `fuzz` + `redteam` on every case, breaches into `immune.json` |
| | `fuzz`, `redteam`, `immunize` | The same steps one at a time |
| Fix | `improve start/check/finish` | Frozen criteria, attempt budget, verified decision |
| Judges | `calibrate` | True-positive and true-negative rates against human labels, drift alarm |
| Production | `import-traces`, `ingest`, `serve`, `monitor` | Record and grade real traces, watch for regressions |
| | `catch`, `export`, `simulate` | Turn a failing trace into a live test and fix session |
| Evidence | `report`, `summarize`, `diagnose`, `compare`, `report-site`, `history` | Read, compare and share results |

Every flag: [docs/commands.md](docs/commands.md).

## Examples

| Example | What it shows |
| --- | --- |
| [`examples/claude_agent`](examples/claude_agent) | A live Claude support agent: fuzzing found injection and fake-admin breaks; fixed in code; Claude-driven red team |
| [`examples/rag_agent`](examples/rag_agent) | RAG assistant: `harden` found 15 breaks (poisoned documents, key leaks); three code guards fixed them |
| [`examples/multi_agent`](examples/multi_agent) | Router, billing and support agents: a forged handoff note skipped verification; fixed |
| [`examples/llm_prompt`](examples/llm_prompt) | Improving a system prompt under frozen criteria |
| [`examples/online`](examples/online) | Tracing, online grading and the local API |
| [`examples/ci`](examples/ci/evals.yml) | GitHub Actions: `check` on every PR, `harden` weekly |

The [production-style lab](docs/production-lab.md) covers LLM contracts, RAG,
chatbots, tool agents and multi-agent handoffs, with live models and
deterministic CI checks kept separate.

## Evidence you can trust

- Missing evidence and execution errors stay distinct from failed checks, and
  count as not passed.
- Reports keep observations, verdicts, timing, source fingerprints and provenance,
  including untested categories. Recorded traces have one trial and do not
  measure reliability; pass@k estimators are future work.
- LLM judges carry no default model. Keep them `"advisory": true` until
  [calibrated](docs/judges.md).
- Improvement sessions freeze criteria, cap attempts and keep source diffs.
  Local hashes detect drift inside a coding session. For a verifier the agent
  cannot rewrite, use [isolated patch verification](docs/isolated-verifier.md):
  an allowlisted diff, private grading contracts, restricted containers and an
  Ed25519-signed decision, on a separately controlled runner. The
  [live verification test](docs/realtime-verification.md) does this with real
  model calls through a bounded Claude gateway.

Share results as an offline page:

```console
evals report-site .evals/candidate.json --baseline .evals/baseline.json --output .evals/review
```

See the [reporting guide](docs/reporting.md) and a
[captured report](website/reports/production) from a live six-case run.

## Documentation

| Guide | Covers |
| --- | --- |
| [Using Evals every day](docs/daily-use.md) | Setup to release, CI, when production breaks |
| [Attacks and immune suites](docs/attacks.md) | Trace rules, fuzzing, tool faults, red team, multi-turn, pass^k |
| [Judges](docs/judges.md) | Advisory judges, calibration, drift |
| [Production](docs/production.md) | Trace import, monitoring, `catch` |
| [Improvement workflow](docs/improvement-workflow.md) | Frozen-criteria fix sessions |
| [Commands](docs/commands.md) and [plugin](docs/plugin.md) | Every command, saved briefs, plugin setup |
| [Reporting](docs/reporting.md) | Report pages, snapshots, comparisons |
| [Isolated verifier](docs/isolated-verifier.md) | Signed verification on a separate runner |

There is also a [DeepWiki overview](https://deepwiki.com/Vatsa10/evals/1-overview)
of the repository, and the landing page lives in `website/`
([deployment guide](docs/website.md)).

## Development

```console
python -m pip install -r verifier-requirements.lock
python -m unittest discover -s tests -v
python scripts/build_plugin.py dist/evals-marketplace
claude plugin validate .claude-plugin/plugin.json
```

CI checks Windows and Linux with Python 3.11 and 3.13, builds the plugin, runs a
suite and exercises adversarial Docker verification on Linux. Live Codex
verification needs a signed-in Codex CLI and is separate from credential-free CI;
see [live verification](docs/live-verification.md). Optional signed verification
also needs Docker, Git and the `verifier` extra.

## Design references

Evals has its own engine, graders, tracing and storage; no upstream engine is
vendored. The offline/online split follows
[DeepEval](https://deepeval.com/docs/evaluation-llm-tracing),
[Langfuse](https://langfuse.com/docs/evaluation/overview) and
[LangSmith](https://docs.langchain.com/langsmith/evaluation) (the ignored
`.upstream/deepeval` clone was read at `5410e3822dda5f889d5f35de3325a3738004aeb1`).
Outcome verification and repeated trials follow
[Anthropic's evaluation guide](https://www.anthropic.com/research/demystifying-evals-for-ai-agents).
We reviewed [OpenAI Evals](docs/reference-openai-evals.md) (import its
`input`/`ideal` JSONL with `evals import-openai`) and
[ModelBeats](docs/reference-modelbeats.md) for provenance and versioned reports.
