# Spec: Know what a review costs, and cite what was found
Intent: [intent/usage-and-citations.md](../intent/usage-and-citations.md). Author: Lakshay. Status: draft.

- **R1.** `GeminiLLM` tells an `on_call` hook the stage, seconds, attempts and tokens of each answered call. The default hook writes one log line with numbers only.
- **R2.** The comparison reports median and 95th percentile model time, mean tokens and mean cost per case. If any case in the set was saved before this was measured, those rows are n/a. Cost is n/a unless both prices are set.
- **R3.** `gold_cases_more.json` holds 35 cases. `tests/test_gold_cases.py` checks them the same way as the first 15. `--cases` takes several files.
- **R4.** Two new drafting rules: check the insurer's reason against the clause's own numbers and exceptions, and cite every clause a point depends on. The baseline uses the same prompt, so the comparison stays fair.

Limits: the new cases are synthetic and use the same fictional policy. More cases reduce noise. They don't show accuracy on real letters.
