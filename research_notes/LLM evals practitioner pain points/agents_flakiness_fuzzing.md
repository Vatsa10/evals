# Agentic system evaluation pain points: tool-call/trajectory eval, flakiness, red-teaming/fuzzing, replay

Method note: about 9 web searches, all via search-result summaries. I did not open any page in full. I found no Reddit, HN or GitHub-issue threads directly, so "practitioner complaints" below are mostly inferred from tool docs, papers and blogs. Treat all arXiv items as preprints, and all as unverified beyond the snippets.

## How do people struggle to evaluate tool-calling and trajectories (order, argument correctness, partial credit)?

### Takeaway
Tooling exposes a strict-to-loose menu (ordered, unordered, subset, superset, per-tool argument matchers, LLM judge). Each choice trades precision for flexibility, and the docs show no principled partial-credit scoring. Nothing I found resolves the tension.

### Cited Findings
- AgentEvals (LangChain) offers trajectory match modes: strict, unordered (same calls in any order), subset (no extra or unnecessary tools, enforces efficiency) and superset (key tools must appear, extras allowed). Argument matching can be ignored per tool, matched on exact fields, or use custom comparators. — [LangChain trajectory evals](https://docs.langchain.com/langsmith/trajectory-evals), [agentevals](https://github.com/langchain-ai/agentevals)
- Pydantic AI evals count duplicates as significant (['search','search'] requires two calls), lets users choose whether errored tool-call attempts count, and counts spans from nested sub-agents too, so expectations must account for them. — [Pydantic evals docs](https://pydantic.dev/docs/ai/evals/evaluators/agentic/index.md)
- Apple's evaluations framework checks expectations in sequence, so a wrong order fails an ordered step, with per-argument matcher strictness. — [Apple docs](https://developer.apple.com/documentation/evaluations/evaluating-tool-calling-behavior.md)
- LLM-judge alternative can assess efficiency and appropriateness but costs an LLM call and is less deterministic. — [LangChain trajectory evals](https://docs.langchain.com/langsmith/trajectory-evals)
- Benchmark ground truth itself is faulty. For tau-bench: SABER reports annotation errors and underspecified tasks that cap tau-bench scores, and released a revised "tau-Bench Verified" set (abstract checked 2026-12-03). — [SABER arXiv 2512.07850](https://arxiv.org/html/2512.07850). Another assessment reports that TAU-bench counts empty responses as successful (abstract wording, checked 2026-12-03). — [Agentic benchmark best practices, arXiv 2507.02825](https://arxiv.org/pdf/2507.02825). An Amazon repo documents ground truth that violates policy (for example reusing the same item ID in an exchange). — [tau2-bench-verified](https://github.com/amazon-agi/tau2-bench-verified)
- "Policy Loopholes" paper argues ambiguous policy clauses make some tasks unanswerable, and that fixes in the tau3 revisions gave opposite answers to two tasks sharing one clause. — [arXiv 2609.14400](https://arxiv.org/pdf/2609.14400)
- Sierra's tau2-bench ships 75+ task fixes, and a v1.0.1 grading change made banking_knowledge scores incomparable with earlier versions. — [sierra-research/tau2-bench](https://github.com/sierra-research/tau2-bench). A multilingual paper reports ten latent bugs in the English airline and retail tasks still unfixed as of v2.0.0. — [arXiv 2611.07203](https://arxiv.org/pdf/2611.07203)

### Inferences
- Order-sensitive scoring penalizes valid alternative paths, while loose modes miss wasteful or harmful extra calls. The documented modes are binary-ish, and I found no standard partial-credit metric (for example, fraction of required calls with correct arguments).
- Outcome/state-based grading (as in tau-bench) avoids path matching but moves the problem into ground-truth quality, which audits show is shaky.

### Gaps
- No direct practitioner threads (Reddit, HN, GitHub issues of agentevals or promptfoo) were retrieved, so the complaint frequency is unknown.
- I did not verify which tools support graded partial credit.

## What do they report about flaky/non-deterministic results and repeated-run reliability (pass@k vs pass^k, tau-bench)?

### Takeaway
tau-bench introduced pass^k (all k trials succeed), which shows steep reliability decay that pass@1 hides. Newer work extends this to perturbation and faults, and says single-run metrics overstate reliability.

### Cited Findings
- pass^k is the chance that all k i.i.d. trials succeed, averaged across tasks. In the original paper, function-calling agents reached roughly 61% pass^1 on retail and 35% on airline, and about 25% pass^8 on retail for the same model. — [tau-bench, arXiv 2406.12045](https://arxiv.org/pdf/2406.12045) (2024; ICLR 2025 version)
- ReliabilityBench (Jan 2026 preprint) says tau-bench covers only consistency under repeated execution, and reports pass@1 overestimates reliability by 20-40%. — [arXiv 2601.06112](https://arxiv.org/html/2601.06112)
- Commentary on Anthropic's "Demystifying evals for AI agents": pass@k suits best-of-n use, pass^k suits autonomous agents. An example: 80% per-trial success at k=5 gives pass@5 near 99.9% but all-five success only about a third of the time. I could not confirm this wording in Anthropic's own text. — [Anthropic post](https://www.anthropic.com/research/demystifying-evals-for-ai-agents); [secondary summary](https://idlirshkurti.github.io/tutorials/agent_evals.html)
- Simplified pass@k and pass^k formulas assume independent, identically distributed attempts, which agent runs with shared state may violate. — secondary summary, same link
- Inspect AI handles variance with epochs plus a score reducer (default mean). Retries (default 10 in eval_set) recover from errors, not from flaky pass/fail scores. — [Inspect reference](https://inspect.aisi.org.uk/reference/inspect_ai.html), [METR Hawk config](https://hawk.metr.org/user-guide/eval-set-config-reference/)

### Inferences
- Benchmark noise (bad tasks) and model noise are conflated: a low pass^k can come from broken tasks, not only from an unreliable agent.
- Cost scales linearly with k, which is a practical barrier to routine pass^k use. This is my inference, with no source.

### Gaps
- No Reddit or HN complaints on flakiness were found. Confidence intervals and k-selection guidance were not found.

## What red-teaming/fuzzing approaches exist and what are the complaints? Is tool-fault injection covered?

### Takeaway
The mainstream red-team tools are model/prompt-level. Agent-specific coverage (real tool invocation, poisoned tool outputs) is thin, partly filled by promptfoo plugins and by new academic benchmarks that inject tool faults.

### Cited Findings
- Promptfoo's indirect-prompt-injection plugin tests via RAG context or tool outputs and checks the LLM output for signs of influence (a heuristic). The web-browsing variant needs a Promptfoo Cloud account plus a browsing-capable target, and fails the test deterministically if the agent hits an exfil endpoint. — [promptfoo plugin](https://promptfoo.dev/docs/red-team/plugins/indirect-prompt-injection), [promptfoo blog](https://promptfoo.dev/blog/indirect-prompt-injection-web-agents)
- Promptfoo advises architectural mitigation: deterministic non-LLM permission systems, and treat all LLM tool APIs as public. — [promptfoo agents guide](https://www.promptfoo.dev/docs/red-team/agents)
- PyRIT can score what an agent claims about tools but cannot observe actual invocations, and does not natively model agent state, authorization or tool execution (CSA evaluation). — [CSA article](https://cloudsecurityalliance.org/blog/2026/06/29/agentic-ai-red-teaming-tool-misuse-is-the-test-that-matters), [CSA PyRIT evaluation](https://cloudsecurityalliance.org/artifacts/evaluating-pyrit-for-agentic-ai-red-teaming)
- garak runs a fixed library of probes against a model/endpoint, so model-level results do not directly measure agentic workflow safety. — [garak paper](https://arxiv.org/html/2406.11036v1), [comparison blog](https://www.beri.net/article/garak-vs-pyrit-vs-promptfoo-ai-red-teaming-tools-agents-2026) (secondary, vendor-flavored)
- Microsoft's AI Red Teaming Agent wraps PyRIT. One comparison claims non-Foundry agents, function tool calls, browser automation and computer use are unsupported. Microsoft docs say it now also checks tool outputs. — [MS docs](https://learn.microsoft.com/en-us/azure/foundry/concepts/ai-red-teaming-agent)
- IPI-proxy (May 2026 preprint) argues benchmarks ship pre-built adversarial pages that whitelisted agents cannot reach, and generic scanners probe the model API rather than retrieved content. — [arXiv 2605.11868](https://arxiv.org/abs/2605.11868) (ID corrected 2026-12-03: the earlier 2605.04808 is the unrelated DTap red-teaming platform; claim matches the 2605.11868 abstract)
- Tool-fault injection exists mainly in academic work:
  - ReliabilityBench (Jan 2026) injects timeouts, rate limits, partial responses and schema drift (1,280 episodes). — [arXiv 2601.06112](https://arxiv.org/html/2601.06112)
  - ToolMisuseBench (Apr 2026) uses deterministic simulators and declarative fault plans, replayable under a fixed seed. — [arXiv 2604.01508](https://arxiv.org/pdf/2604.01508)
  - MCP-Injector (NeurIPS 2026 poster) injects permanent, transient and intermittent faults into the MCP path with seedable schedules, arguing existing benchmarks assume tools respond correctly. — [NeurIPS poster](https://neurips.cc/virtual/2026/poster/151564)
  - "Beyond Success Rate" (AAAI 2026 workshop) injects HTTP errors and malformed outputs. — [PDF](https://trustagenticai.github.io/AAAI2026/AAAI-Workshop/17.pdf)

### Inferences
- Fault injection is a research artifact, not a feature in promptfoo, garak or PyRIT as far as I found. The gap is a drop-in harness that wraps a user's own tools with failing or poisoned outputs and scores recovery.
- Poisoned-output injection (security) and failing-output injection (reliability) are treated in separate communities and tools.

### Gaps
- I did not check Inspect's red-team coverage or garak and PyRIT GitHub issues. No user complaints (Reddit, HN, issues) were retrieved. The DEV.to PyRIT-vs-garak benchmark had unsourced statistics and was excluded.

## What do people say about sandboxing/replaying agent runs?

### Takeaway
Record/replay (VCR-style) is the common fix for non-determinism, but HTTP-level cassettes can bypass real tool code, and most tools are small or early-stage. Sandboxing is mature in Inspect.

### Cited Findings
- Inspect's sandboxing toolkit runs the harness outside the sandbox and issues the model's requested commands into it. Checkpointing saves state and restores into a fresh sandbox, which is resume rather than replay. — [AISI blog](https://aisi.gov.uk/blog/the-inspect-sandboxing-toolkit-scalable-and-secure-ai-agent-evaluations), [Inspect checkpointing](https://inspect.aisi.org.uk/checkpointing.html)
- langchain-replay argues VCR.py-style HTTP cassettes never let tool code run, so tests stop reflecting reality. It replays LLM calls and keeps real tools. It is pre-1.0. — [langchain-replay](https://github.com/sixty-north/langchain-replay)
- agent-replay (archived) records traces for pytest with budget assertions. coding-agent-vcr proxies and matches requests by SHA-256 for deterministic replay of Claude Code and Codex. — [coding-agent-vcr](https://pypi.org/project/coding-agent-vcr/), [agent-replay](https://pypi.org/project/replay-agent/)
- Docker's cagent adds session recording for deterministic testing. — [Docker blog](https://www.docker.com/blog/deterministic-ai-testing-with-session-recording-in-cagent/)
- Chronicle (2026 preprint) proposes cut-point replay to test code changes against recorded runs, and says existing tooling records runs only to trace or score them. — [arXiv 2609.20625](https://arxiv.org/abs/2609.20625) (verified 2026-12-03)
- A DEV.to post describes stateful agent replay from a captured trace. — [DEV](https://dev.to/gabrielanhaia/stateful-agent-replay-deterministic-reruns-from-a-captured-trace-e9d)

### Inferences
- Replaying a recorded trajectory after changing the prompt or code diverges once the agent issues a different call, so cassette matching breaks. Chronicle's motivation suggests this is an open problem.

### Gaps
- No practitioner-forum evidence; the tools above are mostly small projects of unknown adoption.
