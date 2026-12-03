# Production traces, monitoring and fixes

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

Traces with an empty input or output raise an "incomplete capture" alert,
because they cannot become tests. `catch` re-runs the trace input live against
the app; it does not replay recorded tool outputs, because a fixed agent calls
tools differently.

## Import traces you already have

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

## Plug-and-play setup and monitoring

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
