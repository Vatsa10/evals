# Issue-tracker evidence, 2026-12-03

## Method and limits

- `gh` was not authenticated on this machine (`gh auth status`: "You are not logged into any GitHub hosts"). I used the public GitHub REST API with `curl` instead. Unauthenticated limits are 10 searches a minute and 60 core calls an hour, and the search limit was hit partway through.
- `explodinggradients/ragas` now redirects to `vibrantlabsai/ragas`. Search needs the new name.
- Counts are `total_count` from `/search/issues?q=repo:X is:issue <terms>`. Keyword search matches title, body and comments, so counts are rough upper bounds and include unrelated hits (for example "trace" matches stack traces).
- I read titles for the top 8 hits per query, sorted by comment count, and read bodies for about 10 issues. I did not read comment threads.

## Rough counts (issues only)

| Repo | Query | Count |
|---|---|---|
| ragas | nan | 156 |
| ragas | different scores | 47 |
| ragas | inconsistent | 37 |
| ragas | deterministic | 14 |
| ragas | testset | 327 |
| deepeval | flaky | 8 |
| deepeval | inconsistent | 7 (mostly unrelated) |
| deepeval | deterministic | 40 |
| deepeval | synthesizer | 69 |
| deepeval | golden | 93 |
| promptfoo | flaky | 5 |
| promptfoo | non-deterministic | 9 |
| promptfoo | trajectory | 14 |
| promptfoo | tool output injection | 5 |
| promptfoo | repeat | 48 (mostly unrelated) |
| agentevals | trajectory | 24 |
| agentevals | order | 3 |
| inspect_ai | fault injection | 1 (unrelated: exception handling) |

## Evidence by pain point

### Judge or metric instability in CI (supported)
- Ragas, 2023: "Some metrics are giving different results each time they are ran even with temperature set to 0", for Faithfulness and AnswerCorrectness. https://github.com/vibrantlabsai/ragas/issues/240
- Ragas, 2024: users report metric scores that look inconsistent with each other. https://github.com/vibrantlabsai/ragas/issues/452 (10 comments)
- Ragas NaN is the largest cluster (156 hits). Example: faithfulness NaN "most of the times", reproduced on the docs dataset, 19 comments. https://github.com/vibrantlabsai/ragas/issues/580 . Also https://github.com/vibrantlabsai/ragas/issues/1274 (NaN with a local LLM, 19 comments) and https://github.com/vibrantlabsai/ragas/issues/1150 (parse failure, open).
- Ragas, Sep 2026, open: faithfulness and context recall divide by the verdicts the judge emitted, not the inputs; errors become NaN and `np.nanmean` hides them, "A 90 percent junk dataset prints a perfect score". https://github.com/vibrantlabsai/ragas/issues/2992
- DeepEval, Aug 2026, open: re-running an unchanged case gives 0.62 / 0.58 / 0.61 against threshold 0.6, and asks what the canonical verdict is and whether per-run variance is recorded so "a flaky CI gate can be audited". https://github.com/confident-ai/deepeval/issues/3110 (7 comments)
- Promptfoo, Mar 2026: request to default judge temperature to 0 for repeatability. https://github.com/promptfoo/promptfoo/issues/8175 . Related bug: `temperature: 0` silently fell back to the default in two providers. https://github.com/promptfoo/promptfoo/issues/8161
- Promptfoo, Sep 2026: a grader outage turned `not-classifier` into `pass: true`. https://github.com/promptfoo/promptfoo/issues/10870 (closed)
- Against: promptfoo has only 5 "flaky" issues and deepeval 8. Most instability reports are in Ragas and are old (2023-2024).

### Single-run reliability and pass^k (supported, as feature requests)
- Promptfoo, Oct 2025, open: "Agent evals are non-deterministic", wants each test to pass 8 of 10 repeats as the CI exit criterion. https://github.com/promptfoo/promptfoo/issues/5847
- Promptfoo, Jun 2026: per-test `repeat` option. https://github.com/promptfoo/promptfoo/issues/9700 (closed)
- DeepEval: `pytest.mark.flaky` reruns report cases multiple times. https://github.com/confident-ai/deepeval/issues/1992
- No issue asked for pass^k by name in the hits I read.

### Golden dataset cold start or staleness (weak support)
- Issues about synthetic test generation are many (ragas "testset" 327, deepeval "synthesizer" 69, "golden" 93), but the top hits are setup bugs and provider errors, not staleness.
- Ragas: "How does RAGAS generate ground_truth in TestSetGenerator class", 23 comments, open. https://github.com/vibrantlabsai/ragas/issues/1322 . Ragas maintainers asked for feedback on the future of testset generation. https://github.com/vibrantlabsai/ragas/issues/2231
- DeepEval: request for a user-defined prompt builder for the synthesizer, 15 comments. https://github.com/confident-ai/deepeval/issues/2396
- I found no issue about datasets going stale. Criteria drift stays a paper-and-blog claim.

### Trace-to-test bridge (weak support)
- Promptfoo: requests to expose executed MCP tool calls and tool-call metadata for assertions. https://github.com/promptfoo/promptfoo/issues/10300 , https://github.com/promptfoo/promptfoo/issues/12192 , https://github.com/promptfoo/promptfoo/issues/12747
- DeepEval: proposal to localize the divergence point between two agent traces. https://github.com/confident-ai/deepeval/issues/3019
- Ragas: traces in results keep only the last prompt per trace name. https://github.com/vibrantlabsai/ragas/issues/1871
- No issue asked for "turn this production trace into a regression test" directly. Search for "traces dataset" in promptfoo found 1 unrelated hit.

### Trajectory grading rigidity (supported, small numbers)
- agentevals, 2 Dec 2026, open: the `unordered` matcher changes pass to fail when only the reference order changes and argument matches overlap. https://github.com/langchain-ai/agentevals/issues/118
- agentevals: request for useful error messages on failed trajectories. https://github.com/langchain-ai/agentevals/issues/66
- Promptfoo: `trajectory:tool-sequence` flattens spans, so it cannot tell parallel from sequential calls. https://github.com/promptfoo/promptfoo/issues/9455
- agentevals has only 32 open issues in total. Most trajectory hits are integration bugs (message formats, LangGraph extraction).

### Tool fault injection (no user demand found)
- Inspect "fault injection": 1 hit, about exception handling, not agent faults. https://github.com/UKGovernmentBEIS/inspect_ai/issues/6021
- Promptfoo "tool output injection": proposals for a cross-agent injection plugin and AgentThreatBench. https://github.com/promptfoo/promptfoo/issues/9119 , https://github.com/promptfoo/promptfoo/issues/9296
- Promptfoo "chaos" search was rate-limited and not run.

## Caveat on 2026 issues
Several 2026 issues (deepeval #3110, #3019, #3433; ragas #2992; promptfoo #10870, #12236) share a structured audit style ("Semantics question", "Community metric proposal", pinned commit). They may come from a few authors or automated audits, not a broad user base. Authors were not checked for most.
