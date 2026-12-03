"""Judge calibration: measure a judge against human labels, pin its version, and alarm on drift."""

from pathlib import Path

from evals.artifacts import read_json
from evals.engine import digest, judge_fingerprint, validate_observation
from evals.graders import grade, validate_grader
from evals.storage import Store


def load_labels(path):
    """A labels file holds one judge (a grader config) and examples a human marked pass or fail."""
    path = Path(path).resolve()
    labels, root = read_json(path), path.parent
    if not isinstance(labels, dict):
        raise ValueError("Labels file must be a JSON object")
    judge, examples = labels.get("judge"), labels.get("examples")
    if not isinstance(judge, dict) or not isinstance(judge.get("id"), str) or not judge["id"]:
        raise ValueError("Labels file needs a judge grader with an id")
    validate_grader(judge, root)
    if not isinstance(examples, list) or not examples:
        raise ValueError("Labels file needs a nonempty examples list")
    for i, example in enumerate(examples):
        if not isinstance(example, dict) or example.get("label") not in ("pass", "fail"):
            raise ValueError(f"Example {i + 1} needs label 'pass' or 'fail'")
        validate_observation(example.get("observation"))
    labelled = {e["label"] for e in examples}
    if labelled != {"pass", "fail"}:
        raise ValueError("Label both outcomes: true-negative rate needs 'fail' examples and true-positive rate 'pass' ones")
    return labels, root


def calibrate(path, *, store=None, tolerance=0.1, min_tpr=None, min_tnr=None):
    """Score the judge on every labeled example; compare with the last calibration of the same judge."""
    from evals.cli import wilson
    for name, value in (("tolerance", tolerance), ("min_tpr", min_tpr), ("min_tnr", min_tnr)):
        if value is not None and not 0 <= value <= 1:  # also rejects NaN
            raise ValueError(f"{name} must be between 0 and 1")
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
    fingerprint = judge_fingerprint(judge, root)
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
            if round(previous[rate] - record[rate], 9) > tolerance:  # 0.8 - 0.7 is 0.10000000000000009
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


def judge_calibrations(store, suite, root):
    """Latest calibration of each advisory or custom judge in a suite, and whether the judge changed since."""
    calibrations = store.list("calibrations", 1000)  # newest first
    found = {}
    for case in suite["cases"]:
        for i, config in enumerate(case["graders"]):
            judge_id = config.get("id", str(i + 1))
            if not (config.get("advisory") or config["type"] == "custom") or judge_id in found:
                continue  # shortcut: first config per grader id wins; split ids if one id hides different judges
            latest = next((c for c in calibrations if c["name"] == judge_id), None)
            info = {"grader_id": judge_id, "advisory": bool(config.get("advisory")),
                    "judge_fingerprint": judge_fingerprint(config, Path(root)), "calibration": None, "changed": False}
            if latest:
                info["calibration"] = {k: latest.get(k) for k in ("id", "created_at", "tpr", "tnr", "judge_fingerprint")}
                info["changed"] = latest.get("judge_fingerprint") != info["judge_fingerprint"]
            found[judge_id] = info
    return list(found.values())
