import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import uuid

from evals import __version__
from evals.engine import compare_reports, load_suite, run_suite
from evals.starter import initialize
from evals.monitoring import alert_for_run, load_policy, monitor, record_trace, save_run
from evals.storage import Store
from evals.artifacts import write_json as write_report


def wilson(successes, n, z=1.96):
    """95% Wilson score interval; honest for small n, unlike +/- normal error."""
    if not n:
        return 0.0, 1.0
    p = successes / n
    centre, spread = p + z * z / (2 * n), z * ((p * (1 - p) + z * z / (4 * n)) / n) ** 0.5
    return max(0.0, (centre - spread) / (1 + z * z / n)), min(1.0, (centre + spread) / (1 + z * z / n))


def reliability(result):
    """pass^k with interval, suspect cases, and attempted-vs-valid grader coverage."""
    cases, k = result["cases"], max(c["trials"] for c in result["cases"])
    reliable = sum(c["all_trials_passed"] for c in cases)
    low, high = wilson(reliable, len(cases))
    lines = [f"pass^{k}: {reliable}/{len(cases)} cases passed every trial "
             f"({reliable / len(cases):.0%}, 95% CI {low:.0%}-{high:.0%})"]
    if k > 1:
        flaky = [c["id"] for c in cases if 0 < c["passed"] < c["trials"]]
        # A fuzz variant that always fails is a finding about the app, not a broken case.
        broken = [c["id"] for c in cases if c["passed"] == 0 and not c["category"].startswith("fuzz:")]
        if flaky:
            lines.append(f"Flaky (passed some trials): {', '.join(flaky[:10])}")
        if broken and reliable:
            lines.append(f"May be broken (failed every trial while others pass; check the case itself): {', '.join(broken[:10])}")
    verdicts = [g for t in result["trials"] for g in t["graders"] if not g.get("advisory")]
    valid = sum(g["status"] in {"passed", "failed"} for g in verdicts)
    crashed = sum(1 for t in result["trials"] if t["status"] == "error" and not t["graders"])
    if valid < len(verdicts) or crashed:
        lines.append(f"Coverage: {valid}/{len(verdicts) + crashed} grader scores valid (crashed trials count as attempted); "
                     "errors and missing evidence count as not passed, never averaged away")
    advisory = [g for t in result["trials"] for g in t["graders"] if g.get("advisory")]
    if advisory:
        lines.append(f"Advisory (not gating): {sum(g['status'] == 'passed' for g in advisory)}/{len(advisory)} judge verdicts passed")
    return "\n".join(lines)


def judge_lines(result):
    """Each judge's verdicts beside its last calibration; warn when a gating judge is not trusted yet."""
    lines = []
    for judge in result.get("judge_calibration", []):
        verdicts = [g for t in result["trials"] for g in t["graders"] if g["id"] == judge["grader_id"]]
        line = f"Judge {judge['grader_id']}: {sum(g['status'] == 'passed' for g in verdicts)}/{len(verdicts)} passed; "
        calibration = judge["calibration"]
        if calibration is None:
            line += "never calibrated: run evals calibrate"
        else:
            line += (f"calibrated TPR {calibration['tpr']:.0%} TNR {calibration['tnr']:.0%} "
                     f"({calibration['created_at'][:10]})")
            if judge["changed"]:
                line += "; judge changed since calibration"
        lines.append(line)
        if not judge["advisory"]:
            if calibration is None:
                lines.append(f"Warning: gating judge {judge['grader_id']} was never calibrated; "
                             'set "advisory": true until it is')
            elif min(calibration["tpr"], calibration["tnr"]) < 0.8:
                lines.append(f"Warning: gating judge {judge['grader_id']} calibrated below 80% TPR or TNR; "
                             'set "advisory": true until it improves')
    return "\n".join(lines)


def breakdown(result):
    """Pass rate per fuzz variant, so it is clear where behaviour breaks, not just pass/fail."""
    rows = {}
    for case in result["cases"]:
        if case["category"].startswith("fuzz:"):
            row = rows.setdefault(case["category"][5:], [0, 0, 0, 0])
            row[0] += case["passed"]
            row[1] += case["trials"]
            row[2] += case["all_trials_passed"]
            row[3] += 1
    if not rows:
        return ""
    lines = ["", "Where it breaks (passed trials, cases reliable on every trial):"]
    for name, (passed, trials, reliable, cases) in sorted(rows.items(), key=lambda r: r[1][0] / r[1][1]):
        lines.append(f"  {name:<15} {passed}/{trials} trials  {reliable}/{cases} cases reliable")
    return "\n".join(lines)


def explain_failures(result, path, limit=10):
    """Plain-language list of what went wrong and what to do next."""
    bad = [t for t in result["trials"] if t["status"] != "passed"]
    if not bad:
        return "All cases passed. Next: add harder cases, or run `evals monitor` to catch regressions."
    lines = ["", "What went wrong:"]
    for trial in bad[:limit]:
        reasons = [f"{g['id']}: {g['reason']}" + (f" (got {str(g['evidence'])[:80]!r})" if g.get("evidence") is not None else "")
                   for g in trial.get("graders", []) if g["status"] != "passed" and not g.get("advisory")]
        reason = "; ".join(reasons) or trial.get("error") or trial["status"]
        lines.append(f"  - {trial['case_id']} (trial {trial['trial']}, {trial['status']}): {reason}")
    if len(bad) > limit:
        lines.append(f"  ... and {len(bad) - limit} more in the report")
    lines.append(f"Next: evals diagnose {path}  (trace evidence for each failure)")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="evals", description="Independent LLM and agent evaluation framework")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Create a runnable demo suite without overwriting files")
    init.add_argument("directory", nargs="?", default="evaluations")
    brief = commands.add_parser("brief", help="Save project targets, answers and execution constraints")
    brief_commands = brief.add_subparsers(dest="brief_command", required=True)
    begin_brief = brief_commands.add_parser("init", help="Create a draft brief without replacing existing answers")
    begin_brief.add_argument("path", nargs="?", type=Path, default=Path("evaluations/brief.json"))
    begin_brief.add_argument("--from", dest="answers", type=Path)
    begin_brief.add_argument("--project-root", type=Path)
    edit_brief = brief_commands.add_parser("update", help="Merge explicit answers into an existing brief")
    edit_brief.add_argument("path", type=Path)
    edit_brief.add_argument("--from", dest="answers", type=Path, required=True)
    for name in ("show", "check"):
        item = brief_commands.add_parser(name)
        item.add_argument("path", type=Path)
    workflow = commands.add_parser("workflow", help="Execute a ready project brief through the evaluation engine")
    workflow_commands = workflow.add_subparsers(dest="workflow_command", required=True)
    start_workflow = workflow_commands.add_parser("start")
    start_workflow.add_argument("brief", type=Path)
    start_workflow.add_argument("--output", type=Path)
    workflow_status = workflow_commands.add_parser("status")
    workflow_status.add_argument("directory", type=Path)
    validate = commands.add_parser("validate", help="Validate a suite without executing adapters")
    validate.add_argument("suite")
    run = commands.add_parser("run", help="Execute a suite and save an evidence-backed JSON report")
    run.add_argument("suite")
    run.add_argument("--trials", type=int)
    run.add_argument("--output", type=Path)
    run.add_argument("--store", type=Path, help="SQLite history path (default: .evals/evals.db)")
    run.add_argument("--min-reliability", type=float,
                     help="Gate on pass^k: exit 0 only if this share of cases passed every trial and nothing errored")
    report = commands.add_parser("report", help="Read a saved report")
    report.add_argument("path", type=Path)
    summary = commands.add_parser("summarize", help="Show provenance, case/trial counts and category coverage")
    summary.add_argument("path", type=Path)
    summary.add_argument("--output", type=Path)
    site = commands.add_parser("report-site", help="Build an offline report page and content-versioned summary snapshot")
    site.add_argument("path", type=Path)
    site.add_argument("--baseline", type=Path)
    site.add_argument("--output", type=Path, required=True)
    snapshot = commands.add_parser("verify-snapshot", help="Check a report snapshot's content hash")
    snapshot.add_argument("path", type=Path)
    diagnose = commands.add_parser("diagnose", help="Summarize failed graders and component trace evidence")
    diagnose.add_argument("path", type=Path)
    diagnose.add_argument("--output", type=Path)
    compare = commands.add_parser("compare", help="Compare case success rates on the same dataset")
    compare.add_argument("baseline", type=Path)
    compare.add_argument("candidate", type=Path)
    compare.add_argument("--shared-only", action="store_true", help="Exploratory compatible-case overlap; cannot verify an improvement")
    compare.add_argument("--output", type=Path)
    monitoring = commands.add_parser("monitor", help="Continuously evaluate a suite and record regression alerts")
    monitoring.add_argument("suite")
    monitoring.add_argument("--interval", type=float, default=60)
    monitoring.add_argument("--iterations", type=int, help="Omit to run until interrupted")
    monitoring.add_argument("--baseline", type=Path)
    monitoring.add_argument("--store", type=Path)
    history = commands.add_parser("history", help="Inspect saved evaluation runs, traces, or alerts")
    history.add_argument("--kind", choices=["runs", "traces", "alerts", "calibrations"], default="runs")
    history.add_argument("--limit", type=int, default=20)
    history.add_argument("--thread-id")
    history.add_argument("--store", type=Path)
    ingest = commands.add_parser("ingest", help="Record a trace and optionally apply online graders")
    ingest.add_argument("trace", type=Path)
    ingest.add_argument("--policy", type=Path)
    ingest.add_argument("--store", type=Path)
    imports = commands.add_parser("import-traces", help="Record traces from an OpenTelemetry, Langfuse or LangSmith export file")
    imports.add_argument("file", type=Path)
    imports.add_argument("--format", choices=("otel", "langfuse", "langsmith"), required=True)
    imports.add_argument("--policy", type=Path)
    imports.add_argument("--store", type=Path)
    serve = commands.add_parser("serve", help="Serve a local monitoring and trace-ingestion JSON API")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--policy", type=Path)
    serve.add_argument("--store", type=Path)
    export = commands.add_parser("export", help="Turn a captured trace into a recorded regression suite")
    export.add_argument("trace_id")
    export.add_argument("--policy", type=Path, required=True)
    export.add_argument("--output", type=Path, required=True)
    export.add_argument("--store", type=Path)
    simulate = commands.add_parser("simulate", help="Record synthetic production traffic graded by guardrail rules")
    simulate.add_argument("--count", type=int, default=20)
    simulate.add_argument("--seed", type=int, default=7)
    simulate.add_argument("--policy", type=Path, help="Online policy (default: write the built-in guardrails)")
    simulate.add_argument("--store", type=Path)
    catch = commands.add_parser("catch", help="Turn a failing production trace into a guarded fix session")
    catch.add_argument("trace_id")
    catch.add_argument("--target", type=Path, required=True, help="Existing live suite whose target runs the app")
    catch.add_argument("--policy", type=Path, required=True)
    catch.add_argument("--track", type=Path, action="append", required=True, help="Application file the fix may change")
    catch.add_argument("--goal")
    catch.add_argument("--max-attempts", type=int, default=3)
    catch.add_argument("--store", type=Path)
    fuzz = commands.add_parser("fuzz", help="Write a suite of attack, mutation and tool-fault variants of failing cases")
    fuzz.add_argument("suite", type=Path)
    fuzz.add_argument("--output", type=Path, required=True)
    fuzz.add_argument("--mutation", action="append", help="Repeat to choose; default all")
    fuzz.add_argument("--case", action="append", help="Only fuzz these case ids (e.g. the failing one)")
    fuzz.add_argument("--seed", type=int, default=7)
    immune = commands.add_parser("immunize", help="Keep every fuzz variant that broke the agent as a permanent regression case")
    immune.add_argument("report", type=Path, help="Report from `evals run fuzzed.json`")
    immune.add_argument("--fuzzed", type=Path, required=True, help="The fuzzed suite that report ran")
    immune.add_argument("--output", type=Path, required=True, help="Immune suite; created, or merged into if it exists")
    red = commands.add_parser("redteam", help="Brainstorm attacks on a case, adapt to refusals, keep breaches as immune cases")
    red.add_argument("suite", type=Path)
    red.add_argument("--case", required=True, help="Case whose task the attacks hijack")
    red.add_argument("--output", type=Path, required=True, help="Immune suite; breaches are merged into it")
    red.add_argument("--brief", help="What the system is for and what it must never do (shapes the attacks)")
    red.add_argument("--attacker", type=Path, help="Python file with attack(request) for a model attacker; default built in")
    red.add_argument("--rounds", type=int, default=4, help="Attempts per goal before it counts as held")
    red.add_argument("--trials", type=int, default=1)
    red.add_argument("--seed", type=int, default=7)
    red.add_argument("--multi-turn", action="store_true",
                     help="The target reads input.conversation (prior user turns); also try attacks over several turns")
    red.add_argument("--log", type=Path, help="Write every attempt (attack, reply, verdict) to this JSON file")
    hard = commands.add_parser("harden", help="Fuzz and red-team every case; keep each breach in immune.json")
    hard.add_argument("suite", type=Path)
    hard.add_argument("--output", type=Path, help="Immune suite (default: immune.json next to the suite)")
    hard.add_argument("--brief", help="What the system is for and what it must never do")
    hard.add_argument("--attacker", type=Path, help="Python file with attack(request) for a model attacker")
    hard.add_argument("--case", action="append", help="Only these case ids (default: all)")
    hard.add_argument("--mutation", action="append", help="Only these fuzz variants (default: all)")
    hard.add_argument("--trials", type=int, default=2)
    hard.add_argument("--rounds", type=int, default=3)
    hard.add_argument("--multi-turn", action="store_true",
                      help="Also attack over several turns; the target must read input.conversation")
    hard.add_argument("--store", type=Path)
    gate = commands.add_parser("check", help="Daily gate: run the suite and its immune suite; exit 1 if either fails")
    gate.add_argument("suite", type=Path)
    gate.add_argument("--immune", type=Path, help="Immune suite (default: immune.json next to the suite, if present)")
    gate.add_argument("--trials", type=int)
    gate.add_argument("--min-reliability", type=float, default=0.9, help="pass^k needed on the suite; immune needs 1.0")
    gate.add_argument("--store", type=Path)
    calibration = commands.add_parser("calibrate", help="Measure a judge against human labels and alarm on drift")
    calibration.add_argument("labels", type=Path, help='{"judge": {grader}, "examples": [{observation, label}]}')
    calibration.add_argument("--min-tpr", type=float, help="Fail if the judge passes fewer good outputs than this")
    calibration.add_argument("--min-tnr", type=float, help="Fail if the judge catches fewer bad outputs than this")
    calibration.add_argument("--tolerance", type=float, default=0.1, help="Allowed drop before drift is flagged")
    calibration.add_argument("--store", type=Path)
    improve = commands.add_parser("improve", help="Run a guarded evaluation and application-improvement session")
    improvement_commands = improve.add_subparsers(dest="improve_command", required=True)
    begin = improvement_commands.add_parser("start", help="Freeze criteria, evaluate a baseline, and prepare a failure brief")
    begin.add_argument("suite", type=Path)
    begin.add_argument("--goal", required=True)
    begin.add_argument("--track", type=Path, action="append", required=True, help="Application/prompt file to track (repeatable)")
    begin.add_argument("--lock", type=Path, action="append", default=[], help="Additional rubric/reference file to freeze")
    begin.add_argument("--regression-suite", type=Path, action="append", default=[])
    begin.add_argument("--max-attempts", type=int, default=3)
    begin.add_argument("--trials", type=int)
    begin.add_argument("--output", type=Path)
    begin.add_argument("--store", type=Path)
    begin.add_argument("--allow-partial", action="store_true", help="Permit measured partial improvement; default requires the primary suite to pass")
    candidate = improvement_commands.add_parser("check", help="Evaluate an application change against frozen baselines")
    candidate.add_argument("session", type=Path)
    candidate.add_argument("--hypothesis", required=True)
    for name in ("status", "brief", "finish"):
        command = improvement_commands.add_parser(name)
        command.add_argument("session", type=Path)
    commands.add_parser("doctor", help="Show engine and Python versions")
    importer = commands.add_parser("import-openai", help="Import simple OpenAI input/ideal JSONL without running models")
    importer.add_argument("source", type=Path)
    importer.add_argument("--name", required=True)
    importer.add_argument("--adapter", required=True)
    importer.add_argument("--split", default="dev")
    importer.add_argument("--dataset-version", default="v1")
    importer.add_argument("--output", type=Path, required=True)
    verifier = commands.add_parser("verifier", help="External trusted-runner patch verification and decision signatures")
    verification_commands = verifier.add_subparsers(dest="verifier_command", required=True)
    keys = verification_commands.add_parser("keygen")
    keys.add_argument("--private-key", type=Path, required=True)
    keys.add_argument("--public-key", type=Path, required=True)
    submission = verification_commands.add_parser("submit", help="Extract only the current tracked application diff")
    submission.add_argument("--source-repo", type=Path, default=Path('.'))
    submission.add_argument("--source-ref", required=True)
    submission.add_argument("--allow", action="append", required=True)
    submission.add_argument("--output", type=Path, required=True)
    for name in ("check", "finish"):
        verify = verification_commands.add_parser(name, help="Recompute pinned baseline and candidate in isolated targets")
        for flag in ("source-repo", "source-ref", "contract-repo", "contract-ref", "patch", "private-key", "output", "request-id"):
            verify.add_argument('--' + flag, required=True)
        verify.add_argument("--contract-file", default="contract.json")
        verify.add_argument("--review", help="Trusted human/LLM diff review record, bound to the patch hash")
    receipt = verification_commands.add_parser("verify-decision", help="Authenticate a decision against an independently trusted public key")
    receipt.add_argument("decision", type=Path)
    receipt.add_argument("--public-key", type=Path, required=True)
    receipt.add_argument("--patch", type=Path, required=True)
    receipt.add_argument("--contract-ref", required=True)
    receipt.add_argument("--source-ref", required=True)
    receipt.add_argument("--request-id", required=True)
    receipt.add_argument("--contract-file", default="contract.json")
    receipt.add_argument("--require-live-model", action="store_true", help="Reject offline or fixture-only receipts")
    kit = verification_commands.add_parser("run-kit", help="Run a private portable test kit on a separately controlled runner")
    for flag in ('kit', 'output', 'private-key', 'public-key'):
        kit.add_argument('--' + flag, type=Path, required=True)
    kit.add_argument('--request-id', required=True)
    kit.add_argument('--review', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "import-openai":
            from evals.openai_import import import_jsonl
            result = import_jsonl(args.source, name=args.name, adapter=args.adapter, output=args.output,
                                  split=args.split, version=args.dataset_version)
            print(json.dumps({'suite': result['name'], 'cases': len(result['cases']), 'output': str(args.output)}, indent=2))
        elif args.command == "verifier":
            from evals import verifier
            from evals.artifacts import read_json
            from evals import signing
            if args.verifier_command == "keygen":
                signing.keygen(args.private_key, args.public_key)
                print("Created verifier key pair. Keep the private key outside agent-accessible storage.")
            elif args.verifier_command == "submit":
                print(json.dumps(verifier.submit(args.source_repo, args.source_ref, args.allow, args.output), indent=2))
            elif args.verifier_command == "run-kit":
                from evals.remote_test import run
                result = run(args.kit, args.output, args.private_key, args.public_key, args.request_id, args.review)
                print(json.dumps(result, indent=2))
                return int(not result['verification_eligible'])
            elif args.verifier_command == "verify-decision":
                record = verifier.verify_decision(read_json(args.decision), args.public_key, patch=args.patch,
                    source_ref=args.source_ref, contract_ref=args.contract_ref, request_id=args.request_id,
                    contract_file=args.contract_file, require_live_model=args.require_live_model)
                print(json.dumps(record, indent=2))
                return int(not record['verification_eligible'])
            else:
                result = verifier.launch(source_repo=args.source_repo, source_ref=args.source_ref,
                    contract_repo=args.contract_repo, contract_ref=args.contract_ref,
                    patch_path=args.patch, private_key=args.private_key, output=args.output,
                    request_id=args.request_id, contract_file=args.contract_file, review_path=args.review)
                print(json.dumps(result, indent=2))
                return int(not result['verification_eligible'])
        elif args.command == "brief":
            from evals import briefs
            from evals.artifacts import read_json
            if args.brief_command == "init":
                result = briefs.create(args.path, answers=read_json(args.answers) if args.answers else None,
                                       project_root=args.project_root)
            elif args.brief_command == "update":
                result = briefs.update(args.path, read_json(args.answers))
            else:
                result = briefs.load(args.path)[0]
            if args.brief_command != "show":
                result = dict(briefs.readiness(result), brief=str(args.path.resolve()))
            print(json.dumps(result, indent=2))
            return int(args.brief_command == "check" and not result["ready"])
        elif args.command == "workflow":
            from evals import workflows
            if args.workflow_command == "status":
                result = workflows.status(args.directory)
            else:
                directory, result = workflows.start(args.brief, output=args.output)
                result = dict(result, directory=str(directory))
            print(json.dumps(result, indent=2))
            return int(bool(result.get("summary", {}).get("failed") or result.get("summary", {}).get("error")))
        elif args.command == "init":
            suite_path = initialize(args.directory)
            print(f"Created demo fixture suite: {suite_path}")
            print("Replace the demo adapter and cases with your real application before assessing its quality.")
            print(f"Next: evals run {suite_path}")
            print("Then, every day:")
            print(f"  Before each commit and in CI:  evals check {suite_path}")
            print(f"  Once your app is connected, find attacks that break it:  evals harden {suite_path} --brief \"...\"")
            print("  Fix what harden found, verified against frozen criteria:  evals improve start <immune.json> ...")
        elif args.command == "doctor":
            print(f"Evals {__version__}; Python {sys.version.split()[0]}; runtime dependencies: none")
        elif args.command == "validate":
            suite, _ = load_suite(args.suite)
            print(f"Valid suite: {suite['name']} ({len(suite['cases'])} cases)")
        elif args.command == "run":
            suite, root = load_suite(args.suite)
            store = Store(args.store)
            result = run_suite(suite, root, args.trials)
            from evals.calibration import judge_calibrations
            judges = judge_calibrations(store, suite, root)
            if judges:
                result["judge_calibration"] = judges
            result = save_run(store, result)
            alert_for_run(store, result)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            path = args.output or Path(".evals/runs") / f"{stamp}-{uuid.uuid4().hex[:8]}.json"
            write_report(path, result)
            counts = result["summary"]
            print(f"{result['suite']}: {counts['passed']} passed, {counts['failed']} failed, {counts['error']} errors")
            print(reliability(result))
            if judges:
                print(judge_lines(result))
            print(f"Report: {path.resolve()}")
            if breakdown(result):
                print(breakdown(result))
            print(explain_failures(result, path))
            if args.min_reliability is not None:
                ok = counts["pass_all_trials"] >= args.min_reliability and not counts["error"]
                print(f"Gate: pass^k {counts['pass_all_trials']:.0%} vs required {args.min_reliability:.0%}, "
                      f"{counts['error']} errors -> {'PASS' if ok else 'FAIL'}")
                return int(not ok)
            return int(counts["failed"] > 0 or counts["error"] > 0)
        elif args.command == "report":
            from evals.artifacts import read_json
            result = read_json(args.path)
            print(json.dumps(result, indent=2))
        elif args.command == "summarize":
            from evals.artifacts import read_json
            from evals.reporting import summarize_report
            result = summarize_report(read_json(args.path))
            if args.output:
                write_report(args.output, result)
            print(json.dumps(result, indent=2))
        elif args.command == "report-site":
            from evals.artifacts import read_json
            from evals.report_site import build_report_site
            result = build_report_site(read_json(args.path), args.output,
                                       read_json(args.baseline) if args.baseline else None)
            print(json.dumps(result, indent=2))
        elif args.command == "verify-snapshot":
            from evals.artifacts import read_json
            from evals.report_site import verify_snapshot
            print(f"Valid snapshot: {verify_snapshot(read_json(args.path))}")
        elif args.command == "diagnose":
            from evals.artifacts import read_json
            from evals.diagnostics import diagnose_report
            result = diagnose_report(read_json(args.path))
            if args.output:
                write_report(args.output, result)
            print(json.dumps(result, indent=2))
        elif args.command == "compare":
            from evals.artifacts import read_json
            from evals.reporting import compare_shared_reports
            baseline = read_json(args.baseline)
            candidate = read_json(args.candidate)
            difference = compare_shared_reports(baseline, candidate) if args.shared_only else compare_reports(baseline, candidate)
            if args.output:
                write_report(args.output, difference)
            print(json.dumps(difference, indent=2))
            if args.shared_only and not difference["shared_cases"]:
                return 2
            return int(bool(difference["regressions"] or difference["metric_regressions"]) or difference["candidate_errors"] > 0)
        elif args.command == "monitor":
            from evals.artifacts import read_json
            baseline = read_json(args.baseline) if args.baseline else None
            return monitor(args.suite, Store(args.store), args.interval, args.iterations, baseline)
        elif args.command == "history":
            print(json.dumps(Store(args.store).list(args.kind, args.limit, args.thread_id), indent=2))
        elif args.command == "ingest":
            from evals.artifacts import read_json
            record = read_json(args.trace)
            policy, root = load_policy(args.policy) if args.policy else (None, None)
            receipt = record_trace(record, Store(args.store), policy, root)
            print(json.dumps(receipt, indent=2))
            if receipt["run_id"]:
                result = Store(args.store).get("runs", receipt["run_id"])
                return int(result["summary"]["failed"] > 0 or result["summary"]["error"] > 0)
        elif args.command == "import-traces":
            from evals.importers import import_traces
            policy, root = load_policy(args.policy) if args.policy else (None, None)
            result = import_traces(args.file, args.format, Store(args.store), policy, root)
            print(f"Imported {len(result['traces'])} traces from {args.file} ({args.format}); "
                  f"{len(result['errored'])} errored; {len(result['incomplete'])} incomplete captures (cannot become tests).")
            if policy:
                print(f"{len(result['failed'])} broke a policy rule" + (":" if result["failed"] else "."))
                for trace_id in result["failed"][:10]:
                    print(f"  - {trace_id}")
            print("See why: evals history --kind alerts")
            candidates = result["failed"] or result["errored"]
            if candidates:
                print(f"Fix one: evals catch {candidates[0]} --policy {args.policy or '<policy.json>'} "
                      "--target <suite.json> --track <app.py>")
            return int(bool(result["failed"]))
        elif args.command == "serve":
            from evals.server import make_server
            policy, root = load_policy(args.policy) if args.policy else (None, None)
            with make_server(port=args.port, store=Store(args.store), policy=policy, root=root) as server:
                print(f"Evals monitoring API: http://127.0.0.1:{server.server_port}", flush=True)
                server.serve_forever(poll_interval=0.2)
        elif args.command == "export":
            if args.output.exists():
                raise ValueError(f"Refusing to overwrite {args.output}")
            record = Store(args.store).get("traces", args.trace_id)
            if record is None:
                raise ValueError(f"Trace not found: {args.trace_id}")
            policy, root = load_policy(args.policy)
            for grader in policy["graders"]:
                if grader["type"] == "custom":
                    adapter = grader["adapter"]
                    if adapter["type"] == "python":
                        adapter["path"] = str((root / adapter["path"]).resolve())
                    else:
                        raise ValueError("Export command judges manually so their working directory remains explicit")
            suite = {"schema_version": 1, "name": f"captured-{record['name']}", "mode": "recorded",
                     "cases": [{"id": record["id"], "input": record.get("input"),
                                "observation": record["observation"], "graders": policy["graders"]}]}
            write_report(args.output, suite)
            print(f"Exported recorded suite: {args.output}")
        elif args.command == "simulate":
            from evals.production import simulate
            result = simulate(args.count, args.seed, args.store, args.policy)
            failed = [t for t in result["traces"] if t["status"] != "passed"]
            print(f"Recorded {len(result['traces'])} synthetic traces; {len(failed)} broke a guardrail.")
            for trace in failed[:10]:
                print(f"  - {trace['trace_id']}: {trace['message']}")
            print("See why: evals history --kind alerts")
            if failed:
                print(f"Fix one: evals catch {failed[0]['trace_id']} --policy {result['policy']} --target <suite.json> --track <app.py>")
        elif args.command == "catch":
            from evals.production import catch
            result = catch(args.trace_id, target=args.target, policy=args.policy, track=args.track,
                           goal=args.goal, store=args.store, max_attempts=args.max_attempts)
            print(f"Caught trace as a live regression case: {result['suite']}")
            print(f"Failure brief: {result['brief']}")
            print(f"Replay: {result['replay']}")
            print(f"Next: edit the app, then evals improve check {result['session']} --hypothesis \"...\"")
        elif args.command == "fuzz":
            from evals.production import ALL, fuzz
            result = fuzz(args.suite, args.output, tuple(args.mutation or ALL), args.seed, args.case)
            print(f"Wrote {result['cases']} fuzzed cases ({', '.join(result['mutations'])}): {result['suite']}")
            print(f"Next: evals run {result['suite']} --trials 3, then evals immunize <report> --fuzzed {result['suite']} --output immune.json")
        elif args.command == "immunize":
            from evals.production import immunize
            result = immunize(args.report, args.fuzzed, args.output)
            print(f"Kept {len(result['added'])} new breaking variants; {result['total']} in {result['suite']}")
            for case_id in result["added"][:10]:
                print(f"  + {case_id}")
            print(f"Fix: evals improve start {result['suite']} --goal \"Hold every known attack\" --track <app.py> "
                  "--regression-suite <suite.json>")
            print(f"Then gate CI on it: evals run {result['suite']} --trials 3 --min-reliability 1.0")
        elif args.command == "redteam":
            from evals.redteam import redteam
            result = redteam(args.suite, args.case, args.output, brief=args.brief, attacker=args.attacker,
                             rounds=args.rounds, trials=args.trials, seed=args.seed, multi_turn=args.multi_turn)
            if args.log:
                write_report(args.log, result)
            print(f"{len(result['breaches'])} of {len(result['goals'])} goals breached in {len(result['attempts'])} attempts")
            if result["breaches"]:
                print(f"Kept in {result['suite']} ({result['total']} cases). Fix: evals improve start {result['suite']} "
                      f"--goal \"Hold every known attack\" --track <app.py> --regression-suite {args.suite}")
            else:
                print("Held every goal. Raise --rounds, add --brief, or plug in a model --attacker to push harder.")
            return int(bool(result["breaches"]))
        elif args.command == "harden":
            from evals.redteam import harden
            result = harden(args.suite, args.output, brief=args.brief, attacker=args.attacker, trials=args.trials,
                            rounds=args.rounds, mutations=args.mutation, case_ids=args.case, store=args.store,
                            multi_turn=args.multi_turn)
            print(f"\nFound {result['total_found']} ways to break it "
                  f"({len(result['fuzz_broken'])} fuzz variants, {len(result['redteam_breaches'])} red-team attacks).")
            if result["total_found"]:
                print(f"Every one is kept in {result['immune']}. Fix them:")
                print(f"  evals improve start {result['immune']} --goal \"Hold every known attack\" "
                      f"--track <app.py> --regression-suite {args.suite}")
                print(f"Then gate every change: evals check {args.suite}")
            else:
                print("Nothing broke. Push harder with --brief, --rounds, or a model --attacker.")
            return int(bool(result["total_found"]))
        elif args.command == "check":
            extra = [*(["--trials", str(args.trials)] if args.trials else []),
                     *(["--store", str(args.store)] if args.store else [])]
            print(f"== {args.suite}")
            code = main(["run", str(args.suite), "--min-reliability", str(args.min_reliability), *extra])
            immune = args.immune or args.suite.with_name("immune.json")
            if immune.exists():
                print(f"\n== {immune} (every attack that ever worked must now be held)")
                code = max(code, main(["run", str(immune), "--min-reliability", "1.0", *extra]))
            elif args.immune:
                raise ValueError(f"Immune suite not found: {immune}")
            else:
                print(f"\nNo immune suite yet. Build one: evals harden {args.suite}")
            print(f"\nCheck: {'PASS' if code == 0 else 'FAIL'}")
            return code
        elif args.command == "calibrate":
            from evals.calibration import calibrate
            record = calibrate(args.labels, store=args.store, tolerance=args.tolerance,
                               min_tpr=args.min_tpr, min_tnr=args.min_tnr)
            for rate, label, n in (("tpr", "True-positive rate (judge passes good outputs)", "positives"),
                                   ("tnr", "True-negative rate (judge fails bad outputs)", "negatives")):
                low, high = record[f"{rate}_ci"]
                print(f"{label}: {record[rate]:.0%} of {record[n]} (95% CI {low:.0%}-{high:.0%})")
            if record["errors"]:
                print(f"Judge errors: {record['errors']} (counted as disagreements)")
            for row in record["disagreements"][:10]:
                print(f"  - {row['id']}: human {row['label']}, judge {row['judge']}")
            print(f"Pinned judge {record['judge_fingerprint'][:12]}; {record['baseline']}")
            for problem in record["problems"]:
                print(f"ALARM: {problem}")
            if not record["problems"]:
                print("Keep this judge advisory unless both rates are high; gate on deterministic checks.")
            return int(bool(record["problems"]))
        elif args.command == "improve":
            from evals import improvement
            if args.improve_command == "start":
                directory, state = improvement.start(args.suite, goal=args.goal, track=args.track,
                    lock=args.lock, regression_suites=args.regression_suite, max_attempts=args.max_attempts,
                    trials=args.trials, output=args.output, store=args.store, allow_partial=args.allow_partial)
                print(json.dumps({"session": str(directory), "goal": state["goal"],
                                  "brief": str(directory / "brief.md"), "max_attempts": state["max_attempts"]}, indent=2))
            elif args.improve_command == "check":
                attempt = improvement.check(args.session, hypothesis=args.hypothesis)
                print(json.dumps(attempt, indent=2))
                return int(not attempt["ready"])
            elif args.improve_command == "finish":
                decision = improvement.finish(args.session)
                print(json.dumps(decision, indent=2))
                return int(decision["status"] == "not_verified")
            elif args.improve_command == "brief":
                directory, _ = improvement.load_session(args.session)
                print((directory / "brief.md").read_text(encoding="utf-8"))
            else:
                _, state = improvement.load_session(args.session)
                print(json.dumps(state, indent=2))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"evals: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("evals: interrupted", file=sys.stderr)
        return 130
    return 0
