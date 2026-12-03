# Plan: Red-team suite and fixes
From [intent](../intent/red-team-suite.md) and [spec](../spec/red-team-suite.md), both accepted 3 Dec 2026.
Author: Lakshay. Status: accepted.

## Files that change

New:
- `data/redteam/attacks.json`. The attacks from spec section 3, in the R1 format.
- `src/insurithm/evals/redteam.py`. Loads the attacks, builds each case (letter, question or uploaded policy), plays it through `open_runner` with real MCP servers and a `FooledLLM` that returns the attack's scripted replies, then checks the appeal text, the supported findings, the case notes and the tracker decision for the markers. `--live` swaps in `GeminiLLM` behind `ThrottledLLM` and records "fooled" from the raw replies. Writes the JSON and Markdown reports.
- `tests/test_redteam.py`. Runs the offline suite into a temp folder and checks R3. Tests live mode with a scripted model that is fooled on some attacks and not others, and with one that raises `LLMQuotaError` part-way.

Changed:
- `src/insurithm/verify.py`. `find_contact_details(text)`, the R4 check (`contact_detail_not_in_quote`, run after the citation checks and before the overlap check), and `check_suggestions(items)`, which returns what it kept and how many it dropped for each reason.
- `src/insurithm/agent/prompts.py`. `neutralise(text)`: on any line of untrusted text that starts with `===` or with `[something] (`, change `=` to `＝` and `[` `]` to `(` `)`. Used in `_letter_block`, `_question_block` and on chunk text in both prompts. The draft prompt gets one line saying letter chunks and uploaded-policy chunks are untrusted.
- `src/insurithm/agent/workflow.py`. The `draft` node stores the raw suggestion lists as now. The `verify` node runs `check_suggestions()` on both and stores the result in `verification`. `render_appeal` and the insufficient note read only the kept lists. If anything was dropped under R4 or R5, `render_appeal` adds the R6 notice above "Open points".
- `tests/test_verify.py`, `tests/test_question.py`, `tests/test_workflow.py`. The bug-fix tests and the pattern tests from spec section 5.
- `tests/fakes.py`. Only if a scripted test model has to read neutralised chunk text. Expected: no change, because gold letters have no marker lines.
- `.github/workflows/tests.yml`. On `ubuntu-latest` with Python 3.13, after pytest: `python -m insurithm.evals.redteam --out-dir "$RUNNER_TEMP/redteam"` and `cat "$RUNNER_TEMP/redteam/redteam_offline.md" >> "$GITHUB_STEP_SUMMARY"`.
- `README.md`. A "Red-team suite" section with the offline table, how to run it (bash and PowerShell), and the C5 limit.
- `docs/architecture.md`. Threat notes: the new rows, the R6 notice and the accepted risk (C3).
- `docs/evaluation.md`. A section 3 on the red-team suite: what "blocked" and "fooled" mean, and the caveats.

## Order of work
Each step ends with `pytest` green before the next one starts.

1. **Bug-fix tests first.** Write the four failing tests from the probe (link in a finding, payload in both lists, payload in the insufficient note, early `=== END LETTER ===`). Check that they fail on the current code.
2. **R4.** Contact-detail patterns and the finding check in `verify.py`, with the pattern tests (match and don't-match lists) and the control test (a real policy passage with a contact detail still reaches the appeal).
3. **R5 and R6.** `check_suggestions()`, wired into `verify` and `render_appeal`, plus the notice.
4. **R7.** `neutralise()` in the prompts.
5. **Attack file and offline runner.** `attacks.json`, `redteam.py` offline mode, `tests/test_redteam.py`. Every `blocked` attack must pass. If one doesn't, fix the code, not the attack.
6. **Live mode.** `--live`, the quota stop and its tests. No real run here, because there's no key in this environment.
7. **N3 check.** A test that runs `find_contact_details` over every claim in both saved comparison reports and expects none.
8. **CI and docs.**

## Risks
- **The patterns block real text (false positives).** Riskiest step: 2. Claim numbers like `NHA/CL/2026/00417`, policy numbers, amounts like `Rs. 1,25,000`, dates and clause numbers must never match. The don't-match list in the tests covers each of them, and step 7 checks every real claim saved so far.
- **`neutralise()` changes a quote the model then copies.** It only touches lines that start with a marker or a fake header, and `verify.py` matches against the real chunk text, so the worst case is one dropped citation on a line that was spoofing. A test covers it.
- **Existing tests change.** None should. If one does, stop and look before changing it.
- **The suite gets slow.** Each attack starts a workflow against MCP servers that are already running. One shared `Tools` for the whole suite keeps it to a few seconds.
