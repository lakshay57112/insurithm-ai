# Plan: Know what a review costs, and cite what was found
From the [intent](../intent/usage-and-citations.md) and [spec](../spec/usage-and-citations.md). Author: Lakshay. Status: draft.

1. `agent/usage.py`, the hook in `agent/llm.py`, the new rows in `evals/compare.py`, `tests/test_usage.py`.
2. `data/gold/gold_cases_more.json` and the wider `tests/test_gold_cases.py`.
3. Run all 50 cases with the old prompt. Keep the report as the "before".
4. On a separate branch, the two drafting rules in `agent/prompts.py`. Run all 50 again.
5. Compare. Merge the prompt change only if it meets the bar in the intent, then update the README table.
