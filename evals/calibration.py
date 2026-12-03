"""Judge calibration: measure a judge against human labels, pin its version, and alarm on drift."""

from pathlib import Path

from evals.artifacts import read_json
from evals.engine import digest, source_digest, validate_observation
from evals.graders import grade, validate_grader
from evals.storage import Store


def load_labels(path):
    """A labels file holds one judge (a grader config) and examples a human marked pass or fail."""
    path = Path(path).resolve()
    labels, root = read_json(path), path.parent
    judge, examples = labels.get("judge") if isinstance(labels, dict) else None, labels.get("examples")
    if not isinstance(judge, dict) or not isinstance(judge.get("id"), str) or not judge["id"]:
        raise ValueError("Labels file needs a judge grader with an id")
    validate_grader(judge, root)
    if not isinstance(examples, list) or not examples:
        raise ValueError("Labels file needs a nonempty examples list")
    for i, example in enumerate(examples):
        if not isinstance(example, dict) or example.get("label") not in {"pass", "fail"}:
            raise ValueError(f"Example {i + 1} needs label 'pass' or 'fail'")
        validate_observation(example.get("observation"))
    labelled = {e["label"] for e in examples}
    if labelled != {"pass", "fail"}:
        raise ValueError("Label both outcomes: true-negative rate needs 'fail' examples and true-positive rate 'pass' ones")
    return labels, root


def calibrate(path, *, store=None, tolerance=0.1, min_tpr=None, min_tnr=None):
    """Score the judge on every labeled example; compare with the last calibration of the same judge."""
    from evals.cli import wilson
    labels, root = load_labels(path)
    judge = labels["judge"]
    rows = []
    for i, example in enumerate(labels["examples"]):
        case = {"id": example.get("id", str(i + 1)), "input": example.get("input")}
        try:
            verdict = grade(judge, example["observation"], case, root)["status"]
        except Exception as exc:  # an unparseable judge answer is a calibration failure, not a pass
            verdict = f"error: {type(exc).__name__}: {exc}"
        rows.append({"id": case["id"], "label": example["label"], "judge": verdict})
    positives = [r for r in rows if r["label"] == "pass"]
    negatives = [r for r in rows if r["label"] == "fail"]
    tp = sum(r["judge"] == "passed" for r in positives)
    tn = sum(r["judge"] == "failed" for r in negatives)
    # Pin the exact judge: config (model, rubric, version field), adapter source, and the labeled set.
    fingerprint = digest({"judge": judge, "source": source_digest(judge.get("adapter"), root)})
    record = {"name": judge["id"], "judge_fingerprint": fingerprint, "labels_sha256": digest(labels["examples"]),
              "tpr": tp / len(positives), "tnr": tn / len(negatives),
              "tpr_ci": wilson(tp, len(positives)), "tnr_ci": wilson(tn, len(negatives)),
              "positives": len(positives), "negatives": len(negatives),
              "errors": sum(r["judge"].startswith("error") for r in rows),
              "disagreements": [r for r in rows if r["judge"] != {"pass": "passed", "fail": "failed"}[r["label"]]]}
    db = Store(store)
    previous = next((c for c in db.list("calibrations", 1000) if c["name"] == judge["id"]), None)
    problems = []
    if min_tpr is not None and record["tpr"] < min_tpr:
        problems.append(f"true-positive rate {record['tpr']:.0%} below required {min_tpr:.0%}")
    if min_tnr is not None and record["tnr"] < min_tnr:
        problems.append(f"true-negative rate {record['tnr']:.0%} below required {min_tnr:.0%}")
    if previous is None:
        record["baseline"] = "first calibration of this judge"
    elif (previous["judge_fingerprint"], previous["labels_sha256"]) != (fingerprint, record["labels_sha256"]):
        record["baseline"] = "judge or labels changed since the last calibration; this run is the new baseline"
    else:
        # Same pinned judge, same labels: any drop is drift (provider model update, sampling, prompt cache).
        for rate in ("tpr", "tnr"):
            if previous[rate] - record[rate] > tolerance:
                problems.append(f"drift: {rate} fell from {previous[rate]:.0%} to {record[rate]:.0%} "
                                f"with the same judge and labels (tolerance {tolerance:.0%})")
        record["baseline"] = f"compared with calibration {previous['id']}"
    record["status"] = "failed" if problems else "passed"
    record["problems"] = problems
    record = db.add("calibrations", record)
    if problems:
        db.add("alerts", {"name": judge["id"], "status": "open", "calibration_id": record["id"],
                          "reason": "Judge calibration: " + "; ".join(problems)})
    return record
