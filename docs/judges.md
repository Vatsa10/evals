# LLM judges: advisory, calibrated, watched for drift

Mark LLM judges `"advisory": true`: their verdicts are recorded and reported
but never decide pass or fail, so judge drift cannot block a merge. Gate on
deterministic checks such as `trace_rule`.

## Calibrate a judge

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

## Calibration in every run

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
