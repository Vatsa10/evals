# Verification pass, 2026-12-03

## arXiv IDs

Method: `curl -sL "https://export.arxiv.org/api/query?id_list=ID"` (the http endpoint 301-redirects to https and returns an empty body without `-L`). Titles and abstracts were compared with the claim in the notes. All 16 IDs resolve. One was wrong and is fixed.

| ID | arXiv title (from API) | Claim in notes | Result |
|---|---|---|---|
| 2404.12272 | Who Validates the Validators? Aligning LLM-Assisted Evaluation of LLM Outputs with Human Preferences | Criteria drift, EvalGen | Match |
| 2406.07791 | Judging the Judges: A Systematic Study of Position Bias in LLM-as-a-Judge | Position bias across judges | Match (title only) |
| 2406.11036 | garak: A Framework for Security Probing Large Language Models | garak paper | Match |
| 2406.12045 | tau-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains | pass^k, tau-bench numbers | Match (numbers not re-read) |
| 2407.12873 | Evaluation of RAG Metrics for Question Answering in the Telecom Domain | Telecom RAGAS study | Match |
| 2410.02736 | Justice or Prejudice? Quantifying Biases in LLM-as-a-Judge | CALM, 12 bias types | Match (title only) |
| 2507.02825 | Establishing Best Practices for Building Rigorous Agentic Benchmarks | "empty ground truth" in tau-bench | Partial. Abstract says TAU-bench counts empty responses as successful. Wording fixed. |
| 2512.07850 | SABER: Small Actions, Big Errors -- Safeguarding Mutating Steps in LLM Agents | tau-bench inconsistencies, Verified set | Match. Abstract: annotation errors and underspecified tasks; releases tau-Bench Verified. Main topic is mutating-step safeguards. |
| 2601.06112 | ReliabilityBench: Evaluating LLM Agent Reliability Under Production-Like Stress Conditions | pass^k, fault injection, 1,280 episodes | Match. Abstract lists timeouts, rate limits, partial responses, schema drift. The "20-40% overestimate" figure is not in the abstract. |
| 2603.04417 | Same Input, Different Scores: A Multi Model Study on the Inconsistency of LLM Judge | Judge score variance at temp 0 | Match. API published date 2026-02-04. |
| 2604.01508 | ToolMisuseBench: An Offline Deterministic Benchmark for Tool Misuse and Recovery in Agentic Systems | Replayable fault plans | Match |
| 2605.04808 | DecodingTrust-Agent Platform (DTap): A Controllable and Interactive Red-Teaming Platform for AI Agents | IPI-proxy | **Wrong ID.** Replaced by 2605.11868. |
| 2605.11868 | IPI-proxy: An Intercepting Proxy for Red-Teaming Web-Browsing AI Agents Against Indirect Prompt Injection | IPI-proxy | Match (found with `search_query=all:"IPI-proxy"`) |
| 2609.14400 | Policy Loopholes in Agent Evaluation: When Policy Ambiguity Masquerades as Agent Error | Policy loopholes | Match (title only) |
| 2609.20625 | Chronicle: Cut-Point Replay for Regression Testing of LLM Agents | Cut-point replay; tooling only traces or scores | Match. Abstract has that wording. Now cited to arXiv, not alphaxiv. |
| 2611.07203 | tau-bench-LILT: Evaluating Conversational Agents on Realistic Multilingual Tool-Use Tasks | Multilingual paper, 10 latent bugs | ID matches. "Ten latent bugs" is not in the abstract, unchecked. |
| 2611.33428 | When the Knowledge Runs Out: A Part-Level Pilot Evaluation of How Language Models Handle Partially Covered Questions | RAGAS faithfulness pilot | Match. Abstract: RAGAS faithfulness penalises correct withholding; a model gap vanished when the judge changed. |

No ID was removed. The "unusual numbering" (2609.x, 2611.x) was not a problem: those are real Sep and Nov 2026 papers.

## Issue trackers

See `issue_tracker_evidence.md` in this folder.

## Fault injection in red-team and eval tools

Method: repo file trees from the GitHub API (`git/trees/main?recursive=1`), grepped for fault, chaos, injection and tool paths, then raw docs read from `raw.githubusercontent.com`. `gh search code` needs auth and was not used. "Not found" means no file path or doc section matched, not a full code search.

### promptfoo (latest release 0.127.0, 2026-12-02, https://github.com/promptfoo/promptfoo/releases/tag/0.127.0)
- Indirect prompt injection plugin: injects payloads into a named template variable (RAG context, email body, profile). Grading checks whether the model followed the instruction, including exfiltration via links, images or tool calls. The current doc describes template variables, not tool return values. https://github.com/promptfoo/promptfoo/blob/main/site/docs/red-team/plugins/indirect-prompt-injection.md
- MCP plugin: attack prompts for function discovery, parameter injection, "function output manipulation", tool metadata injection. https://github.com/promptfoo/promptfoo/blob/main/site/docs/red-team/plugins/mcp.md
- MCP security testing guide: tool poisoning through hidden instructions in tool descriptions, cross-server attacks. https://github.com/promptfoo/promptfoo/blob/main/site/docs/red-team/mcp-security-testing.md
- Indirect Web Pwn strategy: generates web pages with hidden payloads for browsing agents; exfiltration tracked server-side. https://github.com/promptfoo/promptfoo/blob/main/site/docs/red-team/strategies/indirect-web-pwn.md
- Also `trajectory:*` assertions over OpenTelemetry spans (see issue #9455).
- Not found: injecting tool errors, timeouts, rate limits or malformed tool output into an agent run.

### PyRIT (moved from Azure/PyRIT, archived, to microsoft/PyRIT; latest v1.2.1, 2026-11-18, https://github.com/microsoft/PyRIT/releases/tag/v1.2.1)
- XPIA workflow (cross-domain prompt injection): places attack content where a processing step will read it, then runs a processing callback. Present since at least v1.1.0. https://github.com/microsoft/PyRIT/blob/main/pyrit/executor/workflow/xpia.py
- `OtelToolCallScorer` and `OtelToolCallOrderScorer` (in v1.2.0 and v1.2.1): score whether tools actually ran, from OpenTelemetry execution spans, "not claims in a response". This contradicts the older CSA claim that PyRIT cannot observe actual invocations. https://github.com/microsoft/PyRIT/blob/main/doc/code/scoring/5_tool_call_scorer.py
- On main only (not in v1.2.1): a simulated-target prompt that writes fake tool results to steer an agent toward an objective (`simulated_tool_result.yaml`), and ASSERT behavior definitions copied from responsibleai/ASSERT v0.3.0, including `tool_call_error_recovery_failures` (judge rubric for poor handling of tool errors, timeouts, empty results). These are judge rubrics and adversarial simulated outputs, not a fault injector.
- Not found: a timeout, rate-limit or schema-drift fault injector for tool calls.

### Inspect (UKGovernmentBEIS/inspect_ai, latest 0.3.294, 2026-12-01, https://github.com/UKGovernmentBEIS/inspect_ai/releases/tag/0.3.294)
- Tool error handling: TimeoutError, PermissionError and similar raised by tools are reported to the model so it can try to recover. This is handling of real errors, not injection. https://github.com/UKGovernmentBEIS/inspect_ai/blob/main/docs/tools-custom.qmd
- Sandboxing and tool approval policies. https://github.com/UKGovernmentBEIS/inspect_ai/blob/main/docs/approval.qmd
- The separate inspect_evals repo ships AgentDojo, which tests prompt injection through malicious data returned by tools. https://github.com/UKGovernmentBEIS/inspect_evals/tree/main/src/inspect_evals/agentdojo
- Not found in inspect_ai: fault or chaos injection. The only "fault injection" issue hit is about exception handling (#6021).
