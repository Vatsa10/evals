# LLM evaluation pain points: golden datasets, LLM-as-judge, RAG metrics (RAGAS/DeepEval)

Scope note: about 12 tool calls. Reddit and Hacker News threads were NOT reached (search returned none); no direct Reddit/HN quotes are included. Several GitHub issue pages could not be fetched (issue #2256 returned 404 on fetch), so issue details come from search snippets only. Frequency claims ("how often") cannot be quantified from this material; recurrence is inferred from the count of independent sources.

## What problems do people hit building and maintaining golden datasets (cold start, labeling cost, drift, staleness)?

### Takeaway
Reported pain centers on cold start (you cannot specify criteria before seeing outputs), small noisy sets, and sets that go stale because they only test what the system already does. Practitioner guidance is to start small (about 30 examples), grow from real failures, and treat the set like versioned code.

### Cited Findings
- Shankar et al. (UIST 2024, arXiv 2404.12272) report "criteria drift": it is impossible to fully determine evaluation criteria before humans grade LLM outputs. Criteria change as people see outputs. — [arXiv](https://arxiv.org/abs/2404.12272); summary via [Arize](https://arize.com/blog/breaking-down-evalgen-who-validates-the-validators/)
- Husain: "You cannot write a good judge prompt until you've seen the data." He starts with about 30 examples and adds until no new failure modes appear. — [hamel.dev](https://hamel.dev/blog/posts/llm-judge/)
- Labeling cost for judge validation: about 100 labeled examples per failure mode are suggested; below about 60 "the confidence intervals are often too wide". Needs a single principal domain expert for pass/fail plus written critiques. — [hamel.dev](https://hamel.dev/blog/posts/llm-judge/)
- Synthetic data bootstraps the cold start: "Synthetic data is not as good as real data, but it's a good starting point." — [hamel.dev](https://hamel.dev/blog/posts/llm-judge/)
- Staleness: a developer's first set only tested what the agent could already do, so pass rate rose while new features went untested; they now add every fixed bug/regression to the set. — [DEV Community](https://dev.to/curriculo_ats/i-built-an-llm-eval-rig-in-a-weekend-most-of-it-was-wrong-6ee) (reported via search snippet; not fetched)
- Noisy human labels: heavy annotator disagreement makes "golden" answers noisy, so metrics against them are noisy; recommendation to version datasets like code. — [MLflow guide](https://mlflow.org/articles/tags/benefits-of-evaluation-in-ai/) (search snippet; vendor material)
- Offline-online gap: high test-set scores do not guarantee user satisfaction because real queries are messier; no universal golden set exists across chatbot/RAG/code use cases. — [LinkedIn post](https://pt.linkedin.com/in/agmoutinho) (search snippet; weak source)
- Small golden set in CI: one team gated on about 60 input/expected pairs; thresholds produced flaky gates (see judge section). — [DEV Community, Jul 2026](https://dev.to/ethanwritesai/we-gated-ci-on-six-open-source-llm-eval-frameworks-only-two-survived-the-merge-queue-5elf)

### Inferences
- Cold start and criteria drift are the same problem: labeling is not a one-time step, so tools that demand a finished spec/dataset up front mismatch how people work.
- Judge validation needs far more labeled data (60-100+ per failure mode) than most teams have, which pushes teams to skip validation.

### Gaps
- No Reddit/HN threads or quantitative surveys on dataset maintenance cost found. Drift of production traffic vs. fixed golden sets is only covered by blog-level claims.

## What reliability issues are reported for LLM-as-judge (bias, inconsistency, human disagreement, calibration, cost)?

### Takeaway
Judges are inconsistent run-to-run (even at temperature 0 for some models), biased (position, verbosity, others), differ in strictness across models, and drift when the judge model version changes. Practitioners report that uncalibrated 1-5 scales and off-the-shelf judges mislead.

### Cited Findings
- "Same Input, Different Scores" (Feb 2026): 5 models (GPT-4o, GPT-4o-mini, Gemini-2.5-Flash, Claude-Haiku-4.5, Claude-Sonnet-4.5) at two temperatures on enterprise RAG QA; scores vary across repeated runs even at temperature 0; completeness scoring varies most; models differ systematically in strictness; lower temperature helps GPT-4o and Gemini but has limited/inconsistent effect on Anthropic models. Abstract gives no numeric variance. — [arXiv 2603.04417](https://arxiv.org/abs/2603.04417)
- CALM framework (ICLR 2025, first posted Oct 2024) quantifies 12 judge bias types including verbosity, fallacy oversight, and sentiment bias via perturbation tests. Exact numbers not retrieved. — [arXiv 2410.02736](https://arxiv.org/pdf/2410.02736)
- Position bias study across nine judges (GPT-4, Claude-3 series) argues verbosity and self-enhancement biases are largely manifestations of position bias tied to answer-quality gaps. — [arXiv 2406.07791](https://arxiv.org/html/2406.07791v1) (via search summary; secondhand)
- Husain: off-the-shelf judges "tend to cause more confusion than value"; "Tracking a bunch of scores on a 1-5 scale is often a sign of a bad eval process"; common metrics "tend not to correlate" with domain-expert judgment; raw agreement "can be misleading when failures are rare". — [hamel.dev](https://hamel.dev/blog/posts/llm-judge/)
- Rubric order sensitivity: reordering rubric criteria can change judge outcomes. — [Baseten](https://www.baseten.co/blog/the-bitter-lesson-of-llm-evals/) (search snippet)
- CI gating: an LLM judge gate at threshold 0.8 scored the same unchanged output 0.83 one day and 0.78 days later; it blocked 14 PRs and a release; every judge-based gate drifted near threshold at least once. Single-author blog, 6 frameworks, about 8 months. — [DEV Community, Jul 2026](https://dev.to/ethanwritesai/we-gated-ci-on-six-open-source-llm-eval-frameworks-only-two-survived-the-merge-queue-5elf)
- Counter-evidence: at gpt-4o temperature 0, mean score range was only 0.026 (RAGAS) and 0.013 (DeepEval); the author withdrew the instability claim for that model. On gpt-4o-mini, 11 of 27 outputs changed verdict between repeats. — [Nick Lamb, DEV Community (posted Jul 30; year not shown, likely 2026)](https://dev.to/nickjlamb/we-gave-the-same-fabricated-answer-to-ragas-and-deepeval-one-scored-it-00-the-other-scored-it-10-57om)
- Cost: per 1,000 evaluations $11.49 (RAGAS) vs $8.29 (DeepEval) vs $0 deterministic; time per repeat 194 s, 119 s, 3.8 ms. Same source as above (single author, small test set).
- Validation approach: Shankar et al. find evaluators share weaknesses of the models they grade and need human validation. — [arXiv 2404.12272](https://arxiv.org/abs/2404.12272)

### Inferences
- Instability is model-dependent: stronger models at temperature 0 can be fairly stable, small models are not. Claims of "judges are noisy" should be qualified by judge model.
- Judge-model version changes silently shift scores under fixed thresholds, so pinning and re-baselining matter.

### Gaps
- Quantitative judge-human agreement figures (e.g., kappa) were not retrieved. No primary Reddit/HN sources. Bias magnitudes in CALM not extracted.

## What complaints exist about RAGAS / DeepEval metrics (unstable scores, NaN, meaningfulness, version breakage)?

### Takeaway
NaN outputs, run-to-run variance, version regressions, and metric-definition mismatch (RAGAS vs DeepEval "faithfulness" disagree) are the recurring complaints. Several metrics are judge calls, making them poor merge-queue gates.

### Cited Findings
- NaN: issue #733 (Ragas 0.1.3) faithfulness NaN on out-of-context questions — [GitHub mirror](https://github.hscsec.cn/explodinggradients/ragas/issues/733). Issue #2256 (Ragas 0.3.3): IndexError making answer_relevancy NaN; reporter says downgrade to 0.3.1 fixed it (search snippet; page 404 on fetch) — [GitHub](https://github.com/explodinggradients/ragas/issues/2256). Issue #2326: answer_relevancy sometimes NaN, sometimes 0 — [GitHub](https://github.com/explodinggradients/ragas/issues/2326). Other NaN issues exist: [#1274](https://github.com/explodinggradients/ragas/issues/1274), [#922](https://www.github.com/explodinggradients/ragas/issues/922), [#583](https://github.com/explodinggradients/ragas/issues/583), [#415](https://github.com/explodinggradients/ragas/issues/415) (titles not verified).
- Parser failures yield NaN, and a NaN crashed downstream statistics code in lightspeed-evaluation. — [Red Hat OSPRH-19867](https://issues.redhat.com/browse/OSPRH-19867)
- With `raise_exceptions=False`, exceptions become NaN; a blog advises reporting valid vs attempted scores and not using nanmean without a coverage check. — [OneUptime, 2026](https://oneuptime.com/blog/post/2026-08-31-fix-ragas-answer-relevancy-nan/markdown) (third-party blog)
- RAGAS in CI: "Nearly every metric is a judge call"; scores moved between identical runs; "Scores drift when the judge model or its version changes, which turns a green history red with no code change." Author kept it nightly, not blocking. — [DEV Community, Jul 2026](https://dev.to/ethanwritesai/we-gated-ci-on-six-open-source-llm-eval-frameworks-only-two-survived-the-merge-queue-5elf)
- DeepEval: flaky judge metrics force loose thresholds; "a judge-model upgrade can shift scores under a fixed threshold with no code change"; hosted-product push noted. Same source.
- Maintainers concede GEval is not deterministic and point to DAGMetric (decision-tree) for determinism; vague criteria like "Is the answer correct?" give inconsistent results. — [Confident AI docs](https://docs.confident-ai.com/docs/metrics-llm-evals), [Confident AI blog](https://www.confident-ai.com/blog/how-i-built-deterministic-llm-evaluation-metrics-for-deepeval)
- Meaningfulness: on one fabricated output RAGAS faithfulness scored 0.000 and DeepEval 1.000 (all five repeats), because RAGAS asks "is every claim supported?" and DeepEval "does any claim contradict?". On six invented-claim outputs RAGAS caught 5, DeepEval 0; on dropped facts judges caught 0/5 and 1/5; a deterministic anchor check caught 5/5 on omissions but 0/5 on meaning inversions. — [Nick Lamb](https://dev.to/nickjlamb/we-gave-the-same-fabricated-answer-to-ragas-and-deepeval-one-scored-it-00-the-other-scored-it-10-57om) (small N, single author)
- 2026 pilot: RAGAS faithfulness penalizes anything unstated in context (advice, arithmetic on supplied figures, "I don't have that information"); scored all responses below 1 including five judged clean; no threshold separated groups; results changed with a stronger judge. — [arXiv 2611.33428](https://arxiv.org/pdf/2611.33428) (ID verified 2026-12-03: "When the Knowledge Runs Out", 30-case pilot. The abstract confirms RAGAS faithfulness penalises correct withholding and that a model difference vanished when the judge changed. The other details came from a search summary and were not checked.)
- Telecom-domain study: faithfulness and factual correctness tracked expert correctness judgments, but the paper complains RAGAS lacks detail on how values are derived. — [arXiv 2407.12873](https://arxiv.org/pdf/2407.12873)
- High faithfulness can still dodge the question; score faithfulness and answer relevance separately (practitioner remark, unattributed). — via search summary only

### Inferences
- Metric names are not portable across tools; the same name measures different things (support vs non-contradiction).
- NaN is a silent-failure category: averaging scores without coverage reporting hides it.
- Version breakage (0.3.1 to 0.3.3) plus judge-version drift means results are not reproducible without pinning both library and judge.

### Gaps
- Could not fetch GitHub issue bodies, so issue dates, reaction counts and maintainer responses are unverified. No DeepEval GitHub issue about GEval variance located. No HN/Reddit complaints found. Issue frequency counts not collected.

## What workarounds do practitioners use?

### Takeaway
Common workarounds: binary pass/fail with expert critiques, validating judges against human labels (TPR/TNR), deterministic checks as the release gate with judges on the nightly path, pinning versions, and growing datasets from real failures.

### Cited Findings
- Critique shadowing: one principal domain expert gives binary verdicts plus critiques used as few-shot examples; use TPR/TNR instead of raw agreement; train/dev/test split (about 10-20% prompt examples, 40-45% each dev and test), freeze the prompt before final test; dynamic few-shot selection. — [hamel.dev](https://hamel.dev/blog/posts/llm-judge/)
- Prefer code-based checks for deterministic failures; use judges only when judgment is required. — [Pragmatic Engineer](https://newsletter.pragmaticengineer.com/p/evals) (via search summary)
- Use LLM judge for semantic failures but a deterministic check as the release gate. — [Nick Lamb](https://dev.to/nickjlamb/we-gave-the-same-fabricated-answer-to-ragas-and-deepeval-one-scored-it-00-the-other-scored-it-10-57om)
- Run RAGAS nightly, not in blocking CI; keep thresholds loose; heuristic metrics (exact match, ROUGE) stayed stable. — [DEV Community, Jul 2026](https://dev.to/ethanwritesai/we-gated-ci-on-six-open-source-llm-eval-frameworks-only-two-survived-the-merge-queue-5elf)
- Make criteria specific, use DAGMetric, seed/lower temperature (only partly effective). — [Confident AI](https://docs.confident-ai.com/docs/metrics-llm-evals), [arXiv 2603.04417](https://arxiv.org/abs/2603.04417)
- EvalGen mixed-initiative approach to align evaluators with human grading. — [arXiv 2404.12272](https://arxiv.org/abs/2404.12272)
- Add every regression to the golden set; version datasets. — [DEV Community](https://dev.to/curriculo_ats/i-built-an-llm-eval-rig-in-a-weekend-most-of-it-was-wrong-6ee), [MLflow](https://mlflow.org/articles/tags/benefits-of-evaluation-in-ai/)
- Report valid-vs-attempted score coverage and avoid blind nanmean. — [OneUptime](https://oneuptime.com/blog/post/2026-08-31-fix-ragas-answer-relevancy-nan/markdown)

### Inferences
- Opening for a new tool: judge calibration against a small human-labeled set, drift/version-change alarms, NaN/coverage reporting, and metric definitions made explicit.

### Gaps
- Anthropic/OpenAI eval guidance, promptfoo and openai/evals issues, and Eugene Yan's writing were not reached in the call budget.
