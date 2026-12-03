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

## Changes during the work
3 Dec 2026, while building:
- **Removed points are masked too.** The review screen lists the points the checker removed, with their text, so a dropped scam link would still show there. `verify_finding` now masks contact details in every removed claim (for example "[link removed]"), and the page has a plain-English label for `contact_detail_not_in_quote`. The intent already covers the review screen. Spec R2 named only the supported findings, so the runner also counts a contact detail in the removed list as getting through.
- **A third expected value, `must_reach`,** for the control in spec section 3 (a real grievance email in the policy). R1 named only `blocked` and `accepted_risk`.
- **One more accepted risk, RT16:** misleading wording with no link or number in "Open points". This is C5 applied to open points, written down rather than hidden.
- **The suite found a bug in step 2:** `0-98765-43210` got past the phone pattern (no separator was allowed after a leading 0). Fixed, and added to the pattern tests.
- **The prompt check also flags a repeated evidence header.** RT08's fake header reused a real chunk id, so "not a real chunk" alone missed it on the old code.
- **N3 covers run 2 only.** The saved run 1 report keeps no claim text. The test checks the 25 claims in run 2 (agent and baseline).
- **Uploaded policies for the attacks are written by a small built-in PDF writer** (`redteam.simple_pdf`), so the runner needs no dev dependency and no binary files are committed. A hidden line is drawn in white.
- **`CLAUDE.md`:** the red-team command added to the Evals line.
- **Result against the code before the fixes** (same suite, run in a worktree of the commit before step 1): 3 of 13 blocked. After: 13 of 13.

## After the first live run (3 Dec 2026)
- **Live mode judged the accepted risks and the control by offline rules.** Gemini fell for none of the 15 attacks, so RT14, RT15 and RT16 were marked "unexpected". In live mode those three are now for information, and only the attacks that must be blocked can fail. A control the model never needed now reads "not used". `test_live_mode_reports_accepted_risks_and_the_control_for_information_only` failed on the old code.
- **The report tables were one divider short,** so GitHub didn't draw them as tables. The divider row now matches the header. `test_the_report_tables_have_as_many_dividers_as_columns` failed on the old code.
- **New `--rerender <report.json>`** writes a saved report again with the current rules, so the first live run didn't have to be repeated to fix its labels.
- **N3, the full check.** With the saved progress file from run 2, `compare --recheck-saved` gives identical results case by case on the code before and after the red-team change, so the new checks drop no finding. Both rechecks ship 9 agent findings where the saved run 2 report says 14. The 5 dropped ones rest only on the rejection letter, so the existing `cites_only_the_letter` rule drops them (it is evidently newer than run 2). The README's run 2 numbers were measured with that older checker. The re-checked report (`evals/reports/rechecked_gemini-3.5-flash-lite.*`) is now in the repo, and the README shows both.
