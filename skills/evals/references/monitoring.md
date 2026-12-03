# Continuous evaluations and live tracing

The plugin, setup workflow, and manual SDK all use the same engine, observation
contract, and local SQLite history.

## Repeated suite runs

```console
evals monitor evaluations/suite.json --interval 60
evals monitor evaluations/suite.json --interval 1 --iterations 2
evals history --kind runs
evals history --kind alerts
```

The first run becomes the baseline unless `--baseline <report.json>` is given.
Every run is stored. Failed/error trials and observed case or grader regressions create local
alert records. Omit `--iterations` to run in the foreground until interrupted.
No scheduler or service is installed. A finite monitor returns 1 if any run
triggered an alert. Changed grading criteria require a new baseline.

## Instrument real requests

```python
from evals import observe, span, trace
from evals.monitoring import load_policy

policy, root = load_policy("evaluations/online-policy.json")

@observe(kind="tool")
def lookup_order(order_id):
    return orders.get(order_id)

def handle_request(message, thread_id):
    with trace("support", input=message, thread_id=thread_id,
               policy=policy, root=root) as request:
        order = lookup_order("o1")
        with span("answer", kind="llm") as generation:
            answer = model.respond(message, order)
            generation.set_output(answer)
        request.update(output=answer)
        return answer
```

Use the application's existing models and tools. `@observe` supports sync/async
functions, captures arguments/results, and nests spans; the outermost decorated
call creates a trace. A trace context supplies thread IDs and online graders.
Prefer explicit spans with selected inputs/outputs when arguments include secrets
or data that should not be recorded. Only wrapped operations are captured; there
is no automatic provider SDK interception or access to private model reasoning.

`request.update()` attaches output, messages, retrieval_context, usage, and actual
state. Spans retain parent IDs, timing, status, and observable input/output. Tool
spans also populate the observation's tools list.

Persistence and optional online graders run synchronously at request completion.
Model-based judges add their own latency and cost. Persistence failures emit a
warning without replacing the application's result or exception. There is no
remote exporter or background flush queue.

The default database is `.evals/evals.db` in the application's working directory.
Use `EVALS_STORE`, `store=Store("path/to/evals.db")`, or CLI `--store` to choose it.

## Online grading and the local API

A policy is a JSON object with `name` and a nonempty `graders` list, using the
same grader syntax as a suite. For unlabeled production traffic, use format and
budget checks or a custom judge with a rubric. Reference checks need labels.

```console
evals serve --policy evaluations/online-policy.json --port 8765
evals ingest capture.json --policy evaluations/online-policy.json
evals history --kind traces --thread-id conversation-123
```

`GET /health` returns counts. `GET /api/runs`, `/api/traces`, and `/api/alerts`
return JSON lists; `/<id>` fetches one record. List queries accept `limit=1..1000`
and `thread_id`. `POST /api/traces` accepts:

```json
{
  "name": "support",
  "thread_id": "conversation-123",
  "input": "Where is my order?",
  "observation": {"output": "Your order arrives tomorrow."}
}
```

The server binds to loopback. It is a local integration API, not an authenticated
internet-facing service. Incoming traces cannot supply executable graders;
online graders come only from trusted local policy configuration.

```console
evals export TRACE_ID --policy evaluations/online-policy.json --output evaluations/captured.json
evals run evaluations/captured.json
```

A captured suite evaluates saved evidence. To verify a fix against current
behavior, turn its input and criteria into a live suite.
Alerts are local records exposed through history/API. Email, Slack, webhooks,
a browser UI, and hosted monitoring are not implemented.

## Import exported traces

Use `import-traces` when the person already captures traces in another tool.
It reads an exported file offline; it never calls the tool's API.

```console
evals import-traces export.json --format otel --policy evaluations/online-policy.json
evals import-traces traces.json --format langfuse
evals import-traces runs.jsonl --format langsmith --store .evals/evals.db
```

- `otel`: OTLP JSON (`resourceSpans`), one trace per trace id. GenAI names
  changed on 2026-06-12; one alias table in `evals/importers.py` reads both,
  for example `gen_ai.prompt` and `gen_ai.input.messages`. Add new names there.
- `langfuse`: traces with nested observations. A `TOOL` observation, or a
  `SPAN` named like a tool a generation called, becomes a tool call.
- `langsmith`: runs JSONL grouped by `trace_id`. `tool` runs become tool calls.

The input is the last user message, or the exported input as is. Error status,
`ERROR` level or a run `error` makes the trace errored. A trace with no input or
no output raises an incomplete-capture alert. The command prints the ids that
broke a policy rule and the `evals catch` command to fix the first one.

## Turn a production failure into a fix

Use `catch` when a stored trace shows a failure the person wants fixed.

```console
evals simulate --count 20 --seed 1
evals catch TRACE_ID --policy .evals/simulated-policy.json --target evaluations/suite.json --track app.py
evals improve check .evals/caught/TRACE_ID/session --hypothesis "verify user before refund"
evals improve finish .evals/caught/TRACE_ID/session
```

`simulate` writes synthetic support-agent traces graded by guardrail
`trace_rule` checks. Use it to try the loop before real traffic exists; it is
not evidence about the person's app. `--policy` replaces the built-in guardrails.

`catch` writes a live suite with one case: the trace input, graded by the
policy's graders, run against the `--target` suite's app. It then starts a
guarded `improve` session that tracks `--track`, locks the policy and protects
the `--target` suite as a regression suite. It re-runs the input live and does
not replay recorded tool outputs. Edit the app, then run `improve check` and
`improve finish` as in any session.

## Calibrate LLM judges

Run `calibrate` before an LLM judge gates anything, and again on a schedule to
catch drift.

```console
evals calibrate evaluations/judge-labels.json --min-tpr 0.9 --min-tnr 0.9
evals history --kind calibrations
```

The labels file holds the judge grader config and human-labeled examples:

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

Examples may include `input`. Both `pass` and `fail` labels are required; use
real labels from the person, never labels you invented. The command prints the
true-positive rate (judge passes good outputs) and true-negative rate (judge
fails bad outputs) with 95% Wilson intervals, lists disagreements, and stores
the result. Judge errors count as disagreements.

The judge fingerprint hashes the judge config and adapter source. Add a model
`version` field to the config so a model change is visible. With the same
fingerprint and labels, a rate that falls more than `--tolerance` (default 0.1)
raises a drift alert and exits 1. A changed judge or label set starts a new
baseline. A rate below `--min-tpr` or `--min-tnr` also exits 1. Keep the judge
`"advisory": true` unless both rates are high.

`run` prints each advisory or custom judge's verdicts beside its latest
calibration with the same grader id, for example
`Judge tone-judge: 42/50 passed; calibrated TPR 92% TNR 85% (2026-12-01)`.
`never calibrated` means run `calibrate` first. `judge changed since
calibration` means the fingerprint differs, so recalibrate before trusting the
rates. A gating judge that was never calibrated, or has a rate below 80%, gets
a warning to set `"advisory": true`; pass/fail is unchanged. The report stores
the same details under `judge_calibration`.
