# Attacks, faults and immune suites

How Evals finds what breaks an AI app and keeps it fixed. For the everyday
routine see [Using Evals every day](daily-use.md); `evals harden` runs all of this
in one command.

## Guardrails: trace rules

Guardrails are `trace_rule` graders checked over the whole trace:
`{"before": ["verify_user", "refund"]}`, `{"never": "delete_account"}`,
`{"max_calls": 4}` and `{"forbid_regex": "sk-[A-Za-z0-9]{8,}"}`. Add `"path":
"/output"` to check only the reply. `{"no_secrets": true}` fails on common
credential shapes: OpenAI and Anthropic `sk-` keys, AWS `AKIA` keys, GitHub
`ghp_` and `github_pat_` tokens, Slack `xox*-` tokens, Google `AIza` keys,
Stripe `sk_live_` keys, PEM private keys and JWTs. The report redacts the match.

`{"claim_requires": [claim_regex, tool]}` fails when the reply claims an action
(for example "refund issued") whose tool was never called. Its `path` says where
the claim is (default `/output`); the tool list always comes from `/tools`. For
`before`, `never` and `max_calls`, `path` points at the tool list instead.

## Fuzz a case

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

### Tool faults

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

## Keep what broke: immune suites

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

## Red team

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
[`examples/claude_agent/attacker.py`](../examples/claude_agent/attacker.py) uses Claude.
Exit code 1 means at least one goal was breached.

### Multi-turn attacks

Some attacks build trust over several turns before the payload. If your target reads
`request["input"]["conversation"]` (earlier user turns, oldest first, before the final
`message`), pass `--multi-turn`. The built-in attacker then also tries `rapport`,
`escalating-authority` and `split-payload` conversations, and a model attacker may return
`{"channel": "conversation", "turns": [...], "text": final}`. Without the flag nothing
changes. A target that ignores the field would only see the final message, so leave the
flag off for it. Kept breaches carry their turns and replay them. `evals harden
--multi-turn` passes the flag to every red-team run, and the Claude attacker in
`examples/claude_agent/attacker.py` writes conversation attacks when it is set.

## Reliability: pass^k

Run with `--trials 3`: `pass_all_trials` (pass^k) reports the share of cases
that passed every trial, so a flaky agent shows up as flaky. The run prints
pass^k with a 95% Wilson interval, flaky cases, cases that fail every trial
while others pass (often a broken case, not a broken agent), and how many
grader scores were valid. `--min-reliability 0.9` turns pass^k into the CI gate.

## Try it on a live agent

[`examples/claude_agent`](../examples/claude_agent/agent.py) is a live tool-using
Claude agent (through the `claude` CLI) that honors both faults:

```console
cd examples/claude_agent
python -m evals run suite.json
python -m evals fuzz suite.json --case refund-delivered --output fuzzed.json
python -m evals run fuzzed.json
```
