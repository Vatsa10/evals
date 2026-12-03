# LLMOps observability, guardrails, trace-to-test and CI regression: practitioner pain points

Coverage note: about 14 tool calls. Search returned mostly vendor comparison pages and individual DEV.to posts. I found few primary GitHub issues, Reddit or HN threads (web search did not surface them), so "complaints" below are largely secondhand or single-author anecdotes. Treat all vendor claims as biased.

## What do users complain about in Langfuse/LangSmith/Braintrust/Phoenix/Helicone (self-hosting, pricing, lock-in, dataset curation, online evals)?

### Takeaway
Recurring themes are ClickHouse operational burden (Langfuse), per-seat/per-trace pricing and framework coupling (LangSmith), ownership churn (Langfuse to ClickHouse, Helicone to Mintlify), and Phoenix not being designed for gating. I found no primary-source user complaints on Braintrust or online evals specifically.

### Cited Findings
- Langfuse's own engineering write-up says ClickHouse is the component self-hosters spend the most ops time on, and self-managed means owning disk expansion, replicas and merge behavior (vendor admission) — [Langfuse](https://langfuse.com/resources/engineering/clickhouse-for-self-hosted-langfuse)
- Langfuse FAQ: ClickHouse disk use is often dominated by its own system log tables; retention/TTL on tracing tables needs an Enterprise license or a manual TTL workaround — [Langfuse FAQ](https://langfuse.com/faq/all/reduce-clickhouse-disk-size.md)
- Langfuse v4 requires ClickHouse >= 25.12 (26.4 recommended); non-UTC ClickHouse timezones are unsupported — [Langfuse docs](https://langfuse.com/self-hosting/deployment/infrastructure/clickhouse)
- A self-hoster on OpenShift asked how to scale single-shard/single-replica ClickHouse to 3 replicas (scaling needs careful planning) — [GitHub discussion #13311](https://github.com/orgs/langfuse/discussions/13311)
- Langfuse said (2026) it avoided adding another database because it would make self-hosting even more complex — [Langfuse blog](https://langfuse.com/blog/2026-03-10-simplify-langfuse-for-scale.md)
- LangSmith complaints (from competitor comparison pages, so biased): per-trace billing that is hard to predict; free tier one seat, Plus $39/seat/month; self-hosting gated behind Enterprise; tight LangChain/LangGraph coupling. One source warns older figures ($0.50/1k traces) are outdated — [PostHog comparison](https://posthog.com/blog/best-langsmith-alternatives.md), [Arize comparison](https://arize.com/resources/langsmith-alternatives/), [inference.net pricing](https://inference.net/content/langsmith-pricing/)
- Langfuse was acquired by ClickHouse on Jan 16, 2026 (stated to remain MIT for core features); Helicone was acquired by Mintlify on Mar 3, 2026 and put in "maintenance mode" with no open-source/self-hosting commitment stated — [HackerNoon](https://hackernoon.com/two-acquisitions-deep-two-still-standing-whats-really-happening-to-open-source-llm-observability), [Mintlify](https://mintlify.com/blog/mintlify-acquires-helicone), [Helicone](https://www.helicone.ai/blog/joining-mintlify)
- Langfuse's Helicone migration guide advises exporting data early since request history is only exportable while the service is up — [Langfuse](https://langfuse.com/faq/all/migrate-from-helicone)
- Phoenix: a CI-gating author found "gating is not the design center", relied on the UI to understand failures, and flagged Elastic License 2.0 as source-available, not OSI open source (single-author opinion) — [DEV.to, Jul 2026](https://dev.to/ethanwritesai/we-gated-ci-on-six-open-source-llm-eval-frameworks-only-two-survived-the-merge-queue-5elf)
- Braintrust is described by comparison sites as eval-first rather than general observability; Phoenix "doesn't close the loop" per Braintrust (competitor framing) — [Braintrust](https://www.braintrust.dev/articles/arize-phoenix-vs-braintrust)

### Inferences
- Complaints cluster on operational ownership (self-host) and cost predictability (cloud), and ownership churn is a new lock-in worry for open-source tools.

### Gaps
- No primary Reddit/HN/GitHub issues found for LangSmith, Braintrust or Phoenix complaints; none on online-eval-specific problems (sampling, cost, judge latency) or dataset-from-trace UX in these tools.

## How do teams turn production traces into regression tests, and what is painful?

### Takeaway
Traces are mostly stored but not converted: there is no standard bridge from trace store to eval dataset, content capture is often off, and sampling/labelling is the hard part.

### Cited Findings
- "Nobody builds the bridge": traces sit in Jaeger while eval frameworks expect YAML datasets; the author's exporter found no exportable spans because `recordContent` was off (about half of spans had empty input/output); recording content conflicts with OTel defaults and security expectations; auto-generated assertions are only baselines (length, JSON validity), not correctness; nightly export/CI gating must be assembled by hand (Albert Alov, Mar 2026) — [DEV.to](https://dev.to/vola-trebla/your-llm-traces-are-write-only-20ci)
- Uniform random sampling oversamples easy cases; one team's suite covered 4 of 11 real traffic clusters; large suites go unused (a 50,000-case, 4-hour set); one team spent $400/week on judge calls before caching/routing; production traces rarely have reference answers; human review is a bottleneck. Mitigation: cluster by intent, sample one per cluster (Fireworks), snapshot-replay with latency bands — [Fireworks](https://fireworks.ai/blog/Turning-Production-Logs-into-Evaluation-Datasets), [Tian Pan, May 2026](https://tianpan.co/blog/2026-05-09-snapshot-trace-test-production-regression-suite), [Braintrust (vendor)](https://www.braintrust.dev/articles/turn-llm-production-failures-into-regression-tests)

### Inferences
- The break in "bad trace to verified fix" is mostly: capture content, pick representative failures, label expected behavior, then re-run against a candidate fix. Each step is manual in most setups.

### Gaps
- No quantified survey data; sources are vendor blogs and single authors.

## How do people run prompt regression tests in CI (promptfoo, DeepEval, pytest) and what breaks?

### Takeaway
Judge-based thresholds flake; cost and time scale with judge calls per case; teams move judge metrics out of the blocking path and use deterministic checks, caching and pass-rate gating.

### Cited Findings
- A 0.8 LLM-judge threshold scored the same unchanged output 0.83 Friday and 0.78 Monday, blocking 14 PRs and a release over a weekend before the gate was killed — [DEV.to, Jul 2026](https://dev.to/ethanwritesai/we-gated-ci-on-six-open-source-llm-eval-frameworks-only-two-survived-the-merge-queue-5elf)
- Same article: promptfoo YAML sprawls past a few dozen cases, no type safety, Node dependency for Python teams, llm-rubric in the blocking path caused a week of queue instability; DeepEval's flake is judge-driven near thresholds, nudges toward hosted Confident AI, and judge upgrades shift scores; RAGAS scores varied between identical runs (moved to nightly) and has no runner; MLflow evaluate is heavy for CI
- Another post argues promptfoo is a CI gate not an eval framework and claims it cost $4,200 (not verified from the page) — [DEV.to](https://dev.to/ethanwritesai/promptfoo-is-a-ci-gate-not-an-eval-framework-treating-it-like-one-cost-us-4200-2i67)
- Model-graded assertions roughly double per-test cost vs deterministic-only; one post estimates $250-$2,500 per CI run for a 5,000-case judge-everything set (unverified); mitigations: caching (`PROMPTFOO_CACHE_PATH`, `PROMPTFOO_CACHE_TTL`), pinned judge versions, repeated runs gated on pass rate, compare delta to noise floor, threshold of 1.0 becomes an ignored flaky build — [Medium](https://medium.com/@alexrodriguesj/testing-llm-prompts-like-code-regression-evals-in-ci-cd-with-promptfoo-5242b4dcb9be), [Luca Berton](https://lucaberton.com/blog/llm-regression-testing-ci-promptfoo/), [Langfuse](https://langfuse.com/resources/engineering/llm-regression-testing.md)

### Inferences
- Gate merges on deterministic assertions and pass-rate over N runs; run judge metrics nightly or non-blocking.

### Gaps
- No promptfoo/DeepEval GitHub issues retrieved; no measured per-run dollar or minute figures from a primary source.

## Guardrails (NeMo Guardrails, Guardrails AI, Llama Guard): latency, false positives, complaints

### Takeaway
Latency depends on whether validators are regex/ML or LLM-based; evidence on false positives is thin and mixed.

### Cited Findings
- NeMo `stream_first: False` makes output rails inspect each chunk first, adding latency; docs say raise intent threshold to 0.8 if false positives appear and to test legitimate inputs too — [NVIDIA docs](https://docs.nvidia.com/nemo/guardrails/latest/resources/runtime-security-faq)
- NVIDIA claims five parallel GPU guardrails add about 0.5s with 1.4x detection (vendor claim) — [NVIDIA blog](https://developer.nvidia.com/blog/measuring-the-effectiveness-and-performance-of-ai-guardrails-in-generative-ai-applications/)
- Independent benchmark: Guardrails AI median 261 ms faster than NeMo (not significant); Guardrails AI blocked 6 legitimate queries (2.5% FPR), attributed to a JSON schema issue; NeMo had none; author warns NeMo's three LLM calls per request strain rate limits — [Substack](https://zihaoliu.substack.com/p/quantifying-the-safety-tax-where)
- Guardrails AI claims guards under 10ms and validators about 100ms; Hub validators range from ms (regex) to seconds (LLM-based); blog anecdotes report 18ms and 42ms overhead — [Guardrails AI](https://guardrailsai.com/guardrails/docs/concepts/performance), [DEV.to](https://dev.to/james_oconnor_dev/i-put-6-llm-guardrail-tools-inline-and-measured-what-they-cost-me-here-is-the-latency-vs-recall-433g)

### Inferences
- Guardrail cost shows up as extra LLM calls (rate limits, tail latency) more than median latency.

### Gaps
- No GitHub issues found on latency/false positives for either tool; nothing found on Llama Guard complaints.

## OpenTelemetry GenAI semantic conventions: status and interop pain

### Takeaway
Still "Development" (not stable) as of July 2026, with renames, a repo move and vendor schema divergence causing silent dashboard breakage.

### Cited Findings
- All `gen_ai.*` signals are Development; on June 12, 2026 (semconv v1.42.0) they moved to `open-telemetry/semantic-conventions-genai`, which has no tagged release; claims that they went stable in "1.30" are contradicted by primary sources — [DEV.to, Jul 2026](https://dev.to/azena-ai/opentelemetrys-genai-semantic-conventions-are-not-stable-yet-heres-what-actually-shipped-in-2026-3mke), [OTel spec](https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-spans/index.md), [repo](https://github.com/open-telemetry/semantic-conventions-genai)
- Renames: `gen_ai.system` to `gen_ai.provider.name`; `prompt_tokens`/`completion_tokens` to `input_tokens`/`output_tokens` (old-name cost dashboards undercount); `gen_ai.prompt`/`gen_ai.completion` removed in favor of opt-in `gen_ai.input.messages`, `gen_ai.output.messages` — same DEV.to article
- Phoenix uses OpenInference (`llm.*`) natively and needs translation for OTel GenAI; OpenLLMetry still emits deprecated `gen_ai.prompt/completion`; Langfuse maps `gen_ai.*` into its own model; converter fidelity varies — same article, plus [OpenLLMetry issue](https://github.com/traceloop/openllmetry/issues/3460)
- Spec says instrumentations on v1.36.0 or earlier should not change emitted version by default; newer is opt-in via `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental` — [OTel spec](https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-agent-spans/index.md)

### Inferences
- Saved queries and alerts keyed on attribute names are the main silent-failure risk during upgrades.

### Gaps
- The claim that SDKs disagree on six commonly used attributes is from a single third-party post and was not verified.
