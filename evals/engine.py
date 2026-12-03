"""Suite validation, trial execution, and evidence-backed local reports."""

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import time

from evals import __version__
from evals.adapters import invoke, reject_constant, validate_adapter
from evals.graders import MissingEvidence, grade, validate_grader
from evals.reporting import run_provenance, summarize_report, validate_metadata


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def load_suite(path):
    path = Path(path).resolve()
    suite = json.loads(path.read_text(encoding="utf-8-sig"), parse_constant=reject_constant)
    validate_suite(suite, path.parent)
    return suite, path.parent


def validate_suite(suite, root):
    if not isinstance(suite, dict) or type(suite.get("schema_version")) is not int or suite["schema_version"] != 1:
        raise ValueError("Suite schema_version must be 1")
    if not isinstance(suite.get("name"), str) or not suite["name"].strip():
        raise ValueError("Suite requires a name")
    mode = suite.get("mode", "live")
    if mode not in {"live", "recorded"}:
        raise ValueError("Suite mode must be live or recorded")
    trials = suite.get("trials", 1)
    if type(trials) is not int or trials < 1:
        raise ValueError("Suite trials must be a positive integer")
    if mode == "recorded":
        if trials != 1 or "target" in suite:
            raise ValueError("Recorded suites require one trial and no target; replay does not measure reliability")
    else:
        validate_adapter(suite.get("target"), root)
    cases = suite.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("Suite cases must be a nonempty list")
    seen = set()
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get("id"), str) or not case["id"].strip():
            raise ValueError("Each case requires a nonempty string id")
        if case["id"] in seen:
            raise ValueError(f"Duplicate case id: {case['id']}")
        seen.add(case["id"])
        if "input" not in case:
            raise ValueError(f"Case {case['id']} requires input")
        if mode == "recorded":
            validate_observation(case.get("observation"))
        elif "observation" in case:
            raise ValueError("Live cases cannot contain a recorded observation")
        graders = case.get("graders")
        if isinstance(graders, list) and graders and all(isinstance(g, dict) and g.get("advisory") for g in graders):
            raise ValueError(f"Case {case.get('id')} needs at least one non-advisory grader to decide pass/fail")
        if not isinstance(graders, list) or not graders:
            raise ValueError(f"Case {case['id']} must have at least one grader")
        grader_ids = set()
        for index, config in enumerate(graders):
            validate_grader(config, root)
            grader_id = config.get("id", str(index + 1))
            if not isinstance(grader_id, str) or not grader_id or grader_id in grader_ids:
                raise ValueError(f"Invalid or duplicate grader id in {case['id']}")
            grader_ids.add(grader_id)
    validate_metadata(suite)


def validate_observation(observation):
    if not isinstance(observation, dict):
        raise ValueError("Target observation must be a JSON object")
    if "output" in observation and not isinstance(observation["output"], str):
        raise ValueError("Observation output must be a string")
    for key in ("tools", "retrieval_context", "messages", "trace"):
        if key in observation and not isinstance(observation[key], list):
            raise ValueError(f"Observation {key} must be a list")
    if "messages" in observation:
        for message in observation["messages"]:
            if not isinstance(message, dict) or not isinstance(message.get("role"), str) or not isinstance(message.get("content"), str):
                raise ValueError("Each message requires string role and content")
    json.dumps(observation, allow_nan=False)


def source_digest(adapter, root):
    if adapter and adapter.get("type") == "python":
        return hashlib.sha256((root / adapter["path"]).read_bytes()).hexdigest()
    if adapter and adapter.get("type") == "command":
        files = {}
        for arg in adapter["argv"]:
            path = root / arg
            try:
                exists = path.is_file()
            except OSError:
                # Long inline code/JSON arguments are not filesystem paths.
                exists = False
            if exists:
                files[arg] = hashlib.sha256(path.read_bytes()).hexdigest()
        return digest(files) if files else None
    return None


def judge_fingerprint(judge, root):
    """Pin the exact judge: config (model, rubric, version field) and adapter source."""
    # "advisory" says how a run uses the verdict, not what the judge is.
    config = {k: v for k, v in judge.items() if k != "advisory"}
    return digest({"judge": config, "source": source_digest(judge.get("adapter"), root)})


def run_suite(suite, root, trials=None, *, target_invoker=None):
    root = Path(root).resolve()
    suite = json.loads(json.dumps(suite, allow_nan=False))
    if trials is not None:
        suite["trials"] = trials
    validate_suite(suite, root)
    started = datetime.now(timezone.utc).isoformat()
    target_source = source_digest(suite.get("target"), root)
    custom_sources = [{"case_id": case["id"], "grader_id": g.get("id", str(i + 1)),
                       "sha256": source_digest(g.get("adapter"), root)}
                      for case in suite["cases"] for i, g in enumerate(case["graders"])
                      if g["type"] == "custom"]
    results = []
    for case in suite["cases"]:
        for trial in range(1, suite.get("trials", 1) + 1):
            timer = time.perf_counter()
            result = {"case_id": case["id"], "trial": trial, "graders": []}
            try:
                if suite.get("mode", "live") == "recorded":
                    observation = case["observation"]
                else:
                    # References and grading criteria are not sent to the target.
                    payload = {
                        "case_id": case["id"], "trial": trial,
                        "input": case["input"], "context": case.get("context"),
                    }
                    if "faults" in case:  # fuzzing: the target's tool layer simulates these failures
                        payload["faults"] = case["faults"]
                    observation = (target_invoker(payload) if target_invoker is not None
                                   else invoke(suite["target"], payload, root))
                result["target_duration_ms"] = (round((time.perf_counter() - timer) * 1000, 3)
                                                if suite.get("mode", "live") == "live" else None)
                validate_observation(observation)
                result["observation"] = observation
                for index, config in enumerate(case["graders"]):
                    verdict = {"id": config.get("id", str(index + 1)), "type": config["type"]}
                    if config.get("advisory"):
                        verdict["advisory"] = True
                    try:
                        verdict.update(grade(config, observation, case, root))
                    except MissingEvidence as exc:
                        verdict.update(status="missing_evidence", score=None, reason=str(exc))
                    except Exception as exc:
                        verdict.update(status="error", score=None, reason=f"{type(exc).__name__}: {exc}")
                    result["graders"].append(verdict)
                statuses = {g["status"] for g in result["graders"] if not g.get("advisory")}
                result["status"] = "error" if statuses & {"missing_evidence", "error"} else ("failed" if "failed" in statuses else "passed")
            except Exception as exc:
                result.update(status="error", error=f"{type(exc).__name__}: {exc}")
            result["duration_ms"] = round((time.perf_counter() - timer) * 1000, 3)
            results.append(result)
    counts = Counter(r["status"] for r in results)
    per_case = []
    for case in suite["cases"]:
        attempts = [r for r in results if r["case_id"] == case["id"]]
        passed = sum(r["status"] == "passed" for r in attempts)
        per_case.append({"id": case["id"], "trials": len(attempts), "passed": passed,
                         "category": case.get("category", "uncategorized"),
                         "errors": sum(r["status"] == "error" for r in attempts),
                         "success_rate": passed / len(attempts),
                         "any_trial_passed": passed > 0, "all_trials_passed": passed == len(attempts)})
    # Compare the same inputs and grading contract; execution settings may vary.
    dataset = [{k: v for k, v in case.items() if k != "observation"} for case in suite["cases"]]
    report = {"schema_version": 1, "engine_version": __version__, "suite": suite["name"],
            "mode": suite.get("mode", "live"), "started_at": started,
            "suite_sha256": digest(suite), "dataset_sha256": digest(dataset),
            "target": suite.get("target"), "target_source_sha256": target_source,
            "custom_grader_sources": custom_sources,
            "summary": {"total": len(results), **{s: counts[s] for s in ("passed", "failed", "error")},
                        "success_rate": counts["passed"] / len(results),
                        # pass^k: share of cases that passed every one of their k trials (reliability, not luck).
                        "pass_all_trials": sum(c["all_trials_passed"] for c in per_case) / len(per_case)},
            "cases": per_case, "trials": results,
            "case_contracts": {case["id"]: digest({k: v for k, v in case.items() if k != "observation"}) for case in suite["cases"]},
            "coverage_categories": suite.get("coverage_categories", []),
            "provenance": run_provenance(suite, results, started)}
    report["coverage"] = summarize_report(report)["coverage"]
    return report


def compare_reports(baseline, candidate):
    if baseline.get("schema_version") != 1 or candidate.get("schema_version") != 1:
        raise ValueError("Unsupported report schema")
    if not baseline.get("dataset_sha256") or baseline["dataset_sha256"] != candidate.get("dataset_sha256"):
        raise ValueError("Reports have different inputs or grading criteria; use the same dataset")
    if baseline.get("mode") != candidate.get("mode"):
        raise ValueError("Recorded and live reports cannot be compared")
    if baseline.get("custom_grader_sources") != candidate.get("custom_grader_sources"):
        raise ValueError("Custom grader code changed; rerun the baseline with the same graders")
    before = {c["id"]: c for c in baseline["cases"]}
    after = {c["id"]: c for c in candidate["cases"]}
    if before.keys() != after.keys():
        raise ValueError("Reports contain different cases")
    changes = [{"id": key, "baseline": before[key]["success_rate"],
                "candidate": after[key]["success_rate"],
                "delta": after[key]["success_rate"] - before[key]["success_rate"]}
               for key in before]
    def metrics(report):
        found = {}
        for trial in report["trials"]:
            for verdict in trial["graders"]:
                key = (trial["case_id"], verdict["id"])
                item = found.setdefault(key, {"scores": [], "passed": 0, "count": 0})
                item["count"] += 1
                item["passed"] += verdict["status"] == "passed"
                score = verdict.get("score")
                if isinstance(score, (int, float)) and not isinstance(score, bool) and math.isfinite(score):
                    item["scores"].append(score)
        return found

    old_metrics, new_metrics = metrics(baseline), metrics(candidate)
    metric_changes = []
    for case_id, grader_id in sorted(old_metrics.keys() | new_metrics.keys()):
        old = old_metrics.get((case_id, grader_id))
        new = new_metrics.get((case_id, grader_id))
        old_mean = sum(old["scores"]) / len(old["scores"]) if old and old["scores"] else None
        new_mean = sum(new["scores"]) / len(new["scores"]) if new and new["scores"] else None
        old_rate = old["passed"] / old["count"] if old else 0
        new_rate = new["passed"] / new["count"] if new else 0
        delta = new_mean - old_mean if old_mean is not None and new_mean is not None else None
        metric_changes.append({"case_id": case_id, "grader_id": grader_id,
                               "baseline_score": old_mean, "candidate_score": new_mean,
                               "score_delta": delta, "pass_rate_delta": new_rate - old_rate,
                               "regressed": (old is not None and new is None) or new_rate < old_rate or
                                            (delta is not None and delta < -1e-12) or
                                            (old_mean is not None and new_mean is None),
                               "improved": new_rate > old_rate or (delta is not None and delta > 1e-12)})
    return {"regressions": [c for c in changes if c["delta"] < 0],
            "improvements": [c for c in changes if c["delta"] > 0],
            "candidate_errors": candidate["summary"]["error"], "changes": changes,
            "metric_changes": metric_changes,
            "metric_regressions": [m for m in metric_changes if m["regressed"]],
            "metric_improvements": [m for m in metric_changes if m["improved"]]}
