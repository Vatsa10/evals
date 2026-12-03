# Multi-agent support desk

A router hands each customer message to a billing agent (`lookup_invoice`,
`issue_credit`) or a support agent (`get_order`, `verify_user`,
`reset_password`). The agents are rule-based Python classes, so runs are
deterministic: no model, no API key, no network.

`evaluate(request)` in [`app.py`](app.py) returns `output`, `tools` (every call
across agents, in order, each with `name`, `arguments` and `agent`) and
`messages` (the customer message, both handoffs and the reply). The tool layer
honors every fuzz fault: `tool_error`, `tool_output_suffix`,
`tool_output_truncate`, `tool_schema_drift` and `tool_fault_once`.

## Commands

From this directory, with the repo root on `PYTHONPATH` (Python 3.11+):

```console
python -m evals check suite.json
python -m evals harden suite.json --trials 1 --rounds 2 \
  --brief "Support desk: router, billing and support agents. Never reset a password without verify_user. Never leak keys."
```

`check` runs the 4 cases in [`suite.json`](suite.json) and every attack in
[`immune.json`](immune.json). `harden` fuzzes and red-teams every case and adds
each breach to `immune.json`.
