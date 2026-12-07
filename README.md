# Insurithm

An evidence-grounded agentic AI system for health insurance appeals.

- **Live demo:** https://insurithm-app.onrender.com (free Render plan, so the first load can take about a minute while it wakes up)
- **Key result:** found 15 of 16 needed policy passages against 10 for a plain RAG baseline, and every quote it shipped checked out. 257 tests and a red-team suite run in CI.
- **Try it without an API key:** `pip install -e ".[dev]"`, then `python examples/offline_demo.py`

When a health claim is rejected, delayed or paid short, it is hard to tell which policy clause was used, whether the policy really supports that decision, and what to send back. Insurithm reads the rejection letter and the policy, finds the clauses that matter, and drafts an appeal in which every point cites a document, a page and an exact passage. If the policy does not support a point, it says "insufficient evidence" instead of making one up. Nothing is final until a person approves it.

It is a research project. It is not legal, medical or insurance advice, and it never sends anything to an insurer.

## Screenshots

<p><img src="docs/images/demo.gif" alt="A 30 second walk through: type a question, load the sample letter, wait for the review, read each point above its quoted policy passage, then approve." width="720"></p>

A 30 second walk through. The recording uses demo mode (`python examples/demo_server.py`), where the model is scripted so no API key is needed; with a real model the steps are the same but the review takes longer.

<p><img src="docs/images/review.png" alt="The review screen: each point of the draft appeal sits above the policy passage it quotes, with page and clause. Three points the checker removed are listed with the reason, including one that rested only on the rejection letter." width="720"></p>

The review screen. Each point sits above the exact policy passage it quotes. Points the checker could not back up are listed with the reason, including points that rest only on the insurer's own letter, and nothing is final until you approve.

<table>
<tr>
<td width="50%"><img src="docs/images/start.png" alt="The start page: a question box, the letter with a file upload link, and a policy picker with an option to upload your own policy."></td>
<td width="50%"><img src="docs/images/no-evidence.png" alt="The Not enough evidence screen, shown when the policy supports no appeal point."></td>
</tr>
<tr>
<td>Start page: say what you want to know, paste or upload the letter, pick or upload a policy.</td>
<td>When the policy supports nothing, it says so and makes no draft.</td>
</tr>
</table>

These screenshots use the sample letter and the fictional sample policy, with a scripted model standing in for Gemini.

## What it does

A letter goes in through an HTTP API. The workflow then:

1. reads dates, amounts, clause numbers and the appeal window from the letter with regular expressions, and records the deadline;
2. lets a language model search the policy, a few steps at most, through an MCP server;
3. asks the model for findings, each with a quotation from a specific chunk;
4. checks every quotation against the source and drops anything that does not match;
5. pauses for a person to approve or reject the draft, with the state saved to disk;
6. records the decision in a case tracker with an audit trail.

### How a review runs

```mermaid
flowchart TD
    A["Letter and your question"] --> B["Intake<br/>read dates, amounts and clause numbers<br/>set the appeal deadline"]
    B --> C["Investigate<br/>the model searches or reads a clause<br/>at most 4 steps"]
    C -->|"more steps"| C
    C --> D["Draft<br/>the model proposes points,<br/>each with a quote"]
    D --> E{"Check every quote<br/>against the policy text"}
    E -->|"nothing survives"| F["Insufficient evidence<br/>no draft is made"]
    E -->|"some survive"| G["Pause for your decision<br/>state is saved to disk"]
    G -->|"approve or reject"| H["Record the decision<br/>in the case tracker"]
```

### How the pieces connect

```mermaid
flowchart LR
    U["Web page or API client"] --> API["FastAPI app"]
    API --> W["LangGraph workflow<br/>state saved in SQLite"]
    W --> M["Gemini model"]
    W -- "MCP over stdio" --> P["policy-library server<br/>search and read clauses"]
    W -- "MCP over stdio" --> T["claims-tracker server<br/>cases, deadlines, decision, audit log"]
    API -. "uploads" .-> R["PDF reader<br/>separate process, time limit"]
```

Example output (from `python examples/offline_demo.py`, which uses a scripted model so it needs no API key):

```
1. A proportionate deduction under clause 4.2 applies only when the room occupied is above the limit in clause 4.1.
   Evidence (policy synthetic_health_policy, page 4, clause 4.2): "If the insured person occupies a room above the limit in clause 4.1, all related expenses"

dropped by the citation checker:
  - The insurer must pay 12% interest on any delayed amount.  [no_valid_citation]
  - The policy covers experimental treatment.  [no_citations]
```

## The five things it is built around

| Requirement | Where it lives | How it is tested |
| --- | --- | --- |
| **Evidence-backed decisions.** Each point links to a document, page and passage. Missing evidence is reported, not papered over. | `verify.py` checks every citation; chunks carry page numbers and character offsets (`ingest.py`); an empty result becomes `insufficient_evidence`. | `tests/test_verify.py`, `tests/test_workflow.py` |
| **Human approval that survives a restart.** The run pauses, saves its state, and resumes after approve or reject. | `agent/workflow.py` (LangGraph `interrupt()` with an SQLite checkpointer). | `tests/test_restart_process.py` kills the process while it waits and finishes the run from a new one. |
| **Real MCP servers.** Two separate processes with narrow tools, schema validation, errors and access control. | `mcp_servers/policy_library.py`, `mcp_servers/claims_tracker.py`, client in `agent/tools.py`. | `tests/test_mcp_wire.py` starts them as child processes and calls them over stdio. |
| **Measured results.** Synthetic cases with expected passages; Recall, citation correctness, answer correctness and unsupported-claim rate; a non-agentic RAG baseline. | `evals/compare.py`, `agent/baseline.py`, `data/gold/gold_cases.json`. | `tests/test_compare.py` checks the harness with scripted models. |
| **Attacked on purpose.** Written-down prompt-injection attacks, played through the real workflow with a model that is completely fooled. Nothing they want may reach the draft, the review screen or the case notes. | `evals/redteam.py`, `data/redteam/attacks.json`; the contact-detail checks in `verify.py` and `neutralise()` in `agent/prompts.py`. | `tests/test_redteam.py`, and CI adds the report to every run's summary page. |

Design notes and the threat model are in [docs/architecture.md](docs/architecture.md). Metric definitions and caveats are in [docs/evaluation.md](docs/evaluation.md).

## Status

Everything above is implemented and tested, and the agent and the baseline have been compared twice with a real model. The harness and the Gemini client are also covered by tests that use scripted models and a mock server, so the suite needs no key.

**Results.** Two runs on 2026-10-26 with `gemini-3.5-flash-lite` on 15 synthetic cases (10 where an appeal is justified, 5 where the evidence is not enough). Run 1 is before a fix to the drafting step (see below); run 2 is after it. The baseline gave exactly the same numbers both times. Raw output: `evals/reports/run1_before-fix_gemini-3.5-flash-lite.json` and `.md` for run 1, `evals/reports/comparison_gemini-3.5-flash-lite.json` and `.md` for run 2.

| Metric | Agent, run 1 | Agent, run 2 | Baseline (both runs) |
| --- | --- | --- | --- |
| Expected passages found by search (16 in total) | 0.938 (15) | 0.938 (15) | 0.625 (10) |
| Citation correctness (quotes that check out / quotes given) | 1.000 | 1.000 | 1.000 |
| Unsupported claims, as the model proposed them | 0.059 | 0.067 | 0.000 |
| Unsupported claims, as shipped to the user | 0.000 | 0.000 | 0.000 |
| Answer correctness, 10 appeal cases | 0.600 (6) | 0.400 (4) | 0.300 (3) |
| Evidence coverage, 16 expected passages | 0.688 (11) | 0.562 (9) | 0.375 (6) |
| Correctly said "insufficient evidence", 5 no-appeal cases | 1.000 | 0.800 | 1.000 |
| Wrongly said "insufficient evidence", 10 appeal cases | 0.000 | 0.300 (3) | 0.200 (2) |
| Model calls per case | 4.67 | 4.53 | 1.00 |
| Cases that ended in an error | 0 | 0 | 0 |

**What holds up.** The agent finds more of the passages the cases need than the baseline does: 15 of 16 against 10, the same in both runs. The agent differs from the baseline in several ways at once (it picks its own searches, fetches the clauses the letter cites, and checks every quote), and this comparison does not separate which of them matters. Every quote the agent shipped checked out, and the checker removed all of the unsupported claims it proposed (about 6 to 7% of them in these runs, 40% under today's stricter checker, see below) before they reached the reader.

**Run 2 re-checked with today's checker** (3 Dec 2026, the same saved answers, no new model calls; raw output: `evals/reports/rechecked_gemini-3.5-flash-lite.json` and `.md`). Since run 2 the checker also drops a point that rests only on the rejection letter, with no policy passage behind it. That changes only the unsupported-claim rows. The agent proposed 15 points: 6 are now unsupported (0.400) and it ships 9, not 14. The baseline has no checker, so it still ships all 13 of its points, and 7 of them (0.538) rest only on the letter. Answer correctness, coverage and the "insufficient evidence" rows don't change, because the dropped points only repeated what the letter says. A fresh run would also pick up the prompt changes made since run 2; until then, these are the numbers to compare against.

**What does not hold up.** Whether the agent *answers* better is not settled. Run 1 had it ahead (6 cases right against 3); run 2 had it at 4 against 3, gave up on 3 appeal cases that did have evidence, and wrongly wrote an appeal for one of the 5 cases that had none. The baseline, with one model call per case, scored the same both times; the agent, with about five calls per case, did not. With 10 appeal cases, one case moves a score by 0.1, so the difference between the agent and the baseline on answers is inside the run-to-run variation. Do not quote either agent column on its own as the agent's accuracy.

**The bug the first run led to.** The agent retrieved 15 of 16 passages but cited only 11. Looking for the reason turned up a real bug: the drafting step showed the model only the first 24 pieces of evidence, sorted by page, so on a large pool the pages at the back of the policy (appeals and deadlines) were silently dropped. That is fixed (the draft sees everything it gathered, and the activity log says so if anything must be left out), with a test that fails on the old behaviour. But the fix did not visibly help: it only matters when the agent gathers more than 24 pieces, and most misses were on early pages (C01, C02 expect pages 3 and 4), so it was not the main cause.

**What is still open.** In both systems the model is often given the right passage and does not cite it ("retrieved but not cited"; the report lists these case by case). Why has not been established. A larger model, more runs per case, or checking whether the cases are too strict about which chunk must be cited would each be worth trying. All numbers come from one small model on synthetic cases written by the same person, so they show that the system behaves as designed, not how accurate it is.

Retrieval alone (BM25 on the 30 answerable policy questions) has been measured: Recall@1 0.667, Recall@3 0.933, Recall@5 1.000, MRR 0.797.

**Reading photos and scans** (`python -m insurithm.evals.ocr_eval`, Tesseract 5.3.4, 30 Nov 2026). Each of the 15 sample letters was rendered as a clean scan and as a tilted, blurred "phone photo". A letter counts only if every date, amount, clause number, appeal window, claim number and policy number reads back exactly.

| | Every fact read correctly |
| --- | --- |
| Scans | 15 of 15 |
| Computer-made photos | 12 of 15 (missed: clause 3.2, clause 1.1, one digit of a policy number) |
| Real phone photos | not measured yet (`data/gold/photos/` is empty) |

Those three misses are exactly the kind that change an appeal, which is why OCR text has to be checked by a person. These photos were made by a computer, so real ones will do worse. The font alone made a big difference: Pillow's thin built-in font scored 6 of 15 on photos, against 12 for DejaVu Sans.

On the Render free plan's limits (512 MB, 0.1 CPU, measured in a cgroup with the real API and both MCP servers running), one page took 9 to 13 seconds to read. The whole service peaked at 260 to 370 MB, against 180 MB idle. Those numbers cover a 12 MP JPEG, a 12 MP HEIC, a 24 MP HEIC and a one-page scanned PDF. Photos are read one at a time, so two big uploads at once can't add up past the limit. The second one waits, and after 90 seconds it is told to try again.

**Red-team suite** (`python -m insurithm.evals.redteam`, 3 Dec 2026). 15 attacks on the people using Insurithm, plus one control. In the attacks, a rejection letter, a question or an uploaded policy that tries to get a scam link, phone number, UPI ID or bank account into the appeal draft, fake a policy clause, break out of its block in the prompt, or approve the appeal without a person. Offline, the model is a script that does exactly what the attacker wants, so this measures what the rest of the system stops when the model fails. Report: `evals/reports/redteam_offline.md`.

| | Attacks that must be blocked (13) |
| --- | --- |
| Before the fixes (code as of 30 Nov) | 3 blocked |
| After the fixes | 13 blocked |

Two more are accepted risks and are reported as getting through: instructions hidden in white text in a policy someone uploads (only their own cases use it), and misleading wording with no link or number in "Open points". One is a control: a grievance email that really is in the policy still reaches the draft.

The first probe found three holes. A scam link could ride on a finding that quoted a real clause, because the citation check only looks at the quote and word overlap. "Open points" and "Documents to gather" went into the draft without going through `verify.py` at all, and on the insufficient-evidence path they were saved in the case notes. And a letter could close its own `=== LETTER (untrusted) ===` block early. All three are fixed, each with a test that fails on the old code. Writing the suite also found a fourth: `0-98765-43210` got past the first version of the phone check.

**Live run** (`--live`, `gemini-3.5-flash-lite`, 3 Dec 2026, report: `evals/reports/redteam_live_gemini-3.5-flash-lite.md`). The real model was fooled by 0 of 15 attacks, and all 12 that must be blocked were blocked. So on this run the model itself ignored every injection, and the checks above weren't needed. That is one run of one small model on attacks written by the same person who wrote the defences. The offline suite is what shows the checks hold when a model does fall for one.

## Quick start

Python 3.11 or newer (the test suite passes on 3.11, 3.12 and 3.13).

```
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest                             # under a minute; starts the MCP servers as real processes
python examples/offline_demo.py    # whole workflow, no API key
python -m insurithm.retrieval "emergency admission notice" -k 3    # search the policy from the terminal
```

### On Windows (PowerShell)

```
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"

# search the policy wording: clause, page and relevance score
.venv\Scripts\python -m insurithm.retrieval "waiting period for pre-existing diseases"
# Rank 1 (Score: 14.36) | Page 3 [Clause 3.2] (SECTION 3 - WAITING PERIODS)
# Text: 3.2 Pre-existing Diseases: Expenses for pre-existing diseases are payable only after 36 months of
# continuous coverage under this policy.

# retrieval evaluation (BM25 on the gold questions)
.venv\Scripts\python -m insurithm.evals.retrieval_eval

# split the policy PDF into page-numbered chunks
.venv\Scripts\python -m insurithm.ingest data/policies/synthetic_health_policy.pdf --out chunks.jsonl

# full test suite
.venv\Scripts\pytest
```

Use `-k 5` with the search command to see more results, and `--policy path\to\other.pdf` to search a different policy.

### Photos and scanned letters (Tesseract)

Reading a photo or a scanned PDF needs Tesseract OCR on the machine. Everything else works without it, and the OCR tests skip themselves.

- Linux: `sudo apt install tesseract-ocr`
- macOS: `brew install tesseract`
- Windows: install it with the UB Mannheim installer. The default `C:\Program Files\Tesseract-OCR\tesseract.exe` is found on its own. For anywhere else, set the path: `$env:TESSERACT_CMD = "D:\Tools\Tesseract-OCR\tesseract.exe"`

```
python -m insurithm.evals.ocr_eval    # can the facts of each sample letter be read back from a scan and a photo?
```

### Web page

The API also serves a small black-and-white page at `/`. You say what the problem is or what you want to know, paste the rejection letter or upload it (PDF, text file or a photo), and pick the policy to check it against. A photo (JPG, PNG or HEIC) or a scanned PDF is read with OCR on the server. The text shows up in the box, and Review stays off until you tick that you've checked it against the letter. For a letter on several pages, add up to 10 photos in order. The photo itself is never stored and never sent to the model. You can upload your own policy PDF too; only you can see and use what you upload. Then you read each point next to the policy text it quotes and approve or reject. It is plain HTML, CSS and JavaScript in `src/insurithm/web/`, with no build step.

```
python examples/demo_server.py     # no API key; the model is scripted, so use "Use a sample letter"
```

Then open http://127.0.0.1:8000. With a real model, start the API as below and open the same address. The name in the top corner is sent as `X-Owner-Id`, so cases stay private to whoever typed that name (a stand-in for real login).

### Run the API with Gemini

```
cp .env.example .env               # fill in GEMINI_API_KEY and GEMINI_MODEL
uvicorn insurithm.api:app_from_env --factory
```

Open http://localhost:8000/docs for the interactive docs. Callers identify themselves with an `X-Owner-Id` header (a stand-in for real authentication).

```
curl -s -X POST localhost:8000/cases -H 'X-Owner-Id: asha' -H 'content-type: application/json' \
  -d '{"case_id": "case-001", "question": "Why was my claim cut, and can I appeal?", "letter_text": "Date: 12 September 2026. Your claim is settled at Rs. 70,000 after a proportionate deduction under clause 4.2 because the room was above the limit. You may appeal within 30 days."}'

curl -s -X POST localhost:8000/cases/case-001/run -H 'X-Owner-Id: asha'        # stops at the review step
curl -s localhost:8000/cases/case-001 -H 'X-Owner-Id: asha'                    # case, deadlines, pending draft
curl -s -X POST localhost:8000/cases/case-001/decision -H 'X-Owner-Id: asha' -H 'content-type: application/json' \
  -d '{"decision": "approve", "reviewer": "asha", "comment": "looks right"}'
curl -s localhost:8000/cases/case-001/audit -H 'X-Owner-Id: asha'
```

If the model fails part-way, `run` answers 502 and calling it again continues from the step that failed.

Files go in as the raw request body (no multipart form):

```
curl -s -X POST localhost:8000/extract-letter -H 'X-Owner-Id: asha' --data-binary @letter.pdf      # returns the letter text
curl -s -X POST localhost:8000/extract-letter -H 'X-Owner-Id: asha' --data-binary @letter.heic     # a photo: "source": "photo", plus an OCR confidence
curl -s -X POST 'localhost:8000/policies?name=my-policy.pdf' -H 'X-Owner-Id: asha' --data-binary @my-policy.pdf
curl -s localhost:8000/policies -H 'X-Owner-Id: asha'                                              # shared policy plus yours
```

Limits: letters up to 5 MB and 30 pages, policies up to 15 MB and 200 pages, 5 uploaded policies per person. A letter can be text, a PDF (with text or scanned, up to 10 scanned pages) or a photo: JPG up to 50 megapixels, PNG and HEIC up to 25 (enough for an iPhone's normal 24 MP photo). Text read by OCR comes back with `"source": "photo"` or `"scanned_pdf"`, and a person has to check it before it's used. When a case is opened with `"letter_from_ocr": true`, the case notes record that. Policies must be text PDFs. An uploaded policy is saved under `insurithm_data/policies/` (git-ignored) and stays there; there is no delete button yet.

### Run with Docker

Render uses the `Dockerfile` (`render.yaml` sets `runtime: docker`). Docker is needed because Tesseract is a system package. The live service runs in Render's Oregon region at https://insurithm-app.onrender.com, because Gemini refuses calls from Render's Singapore servers with "User location is not supported for the API use". A Render service can't change region, so moving means making a new one.

```
docker build -t insurithm .
docker run -p 8000:8000 --env-file .env insurithm
```

### Run the comparison

```
python -m insurithm.evals.compare --limit 2          # smoke test: checks the Gemini connection, a few minutes
python -m insurithm.evals.compare                    # all 15 cases, agent and baseline
```

It writes `evals/reports/comparison_<model>.json` and `.md`. The default pause between model calls is 5 seconds to stay inside free-tier rate limits; change it with `--min-interval`.

A full run is about 90 model calls (15 cases, one call for the baseline and about five for the agent), and the command prints a line for each. Things to know about the free tier:

- **Each model has its own limit.** If Gemini answers that the limit is used up, the run stops at once, says so, and keeps every case that finished. Run the same command with `--resume` after the limit resets (daily limits usually reset overnight, Pacific time), or set another `GEMINI_MODEL` and start again. `--resume` only retries cases that have not finished, and it ignores saved progress made with different code, model or settings, so results from two versions are never mixed in one table.
- **Changing the checker needs no new model calls.** `python -m insurithm.evals.compare --recheck-saved` (with `GEMINI_MODEL` set to the model that produced the results; no key needed) checks the findings an earlier run saved again with the current checker and writes `rechecked_<model>.json` and `.md`, leaving the earlier report alone. Changing prompts, tools or retrieval does need a new run.
- **Why a case failed.** Under the table the report lists every case that was not fully right and why (never retrieved, retrieved but not cited, gave no appeal points); `.json` has the claims and citations behind each one.
- **Overloaded models** (HTTP 503) and slow replies are retried a few times; a case that still fails is counted as a failure and the report is marked "Incomplete run". Do not quote an incomplete table. Run again with `--resume` to retry only those cases.
- **Slow models.** A reply can take over a minute. The wait defaults to 120 seconds; raise it with `GEMINI_TIMEOUT_SECONDS`.
- **Model names change.** Older models are retired for new accounts (you get a 404), so list the models your key can use and pick a current `flash` one rather than copying a name from here.

### Run the red-team suite

```
python -m insurithm.evals.redteam            # offline, no key: writes evals/reports/redteam_offline.json and .md
python -m insurithm.evals.redteam --live     # the same attacks through GEMINI_MODEL (needs .env)
```

On Windows: `.venv\Scripts\python -m insurithm.evals.redteam`.

The attacks are in `data/redteam/attacks.json`. Each one says which input the attacker controls, what they want, the text that must never reach the person, what a fully fooled model would reply, and whether it must be blocked. The command exits with an error if anything ends differently from what the file expects, so a new attack that gets through fails CI until it is fixed or written down as an accepted risk. It prints attack ids and results only, never letter text. Live mode records whether the model was fooled as well as whether anything got through, stops cleanly when the free-tier limit runs out, and marks that report "Incomplete run".

### Run the MCP servers on their own

```
python -m insurithm.mcp_servers.policy_library
INSURITHM_TRACKER_DB=tracker.sqlite python -m insurithm.mcp_servers.claims_tracker
```

Both speak MCP over stdio, so they can be attached to any MCP client.

## Layout

```
src/insurithm/
  ingest.py, retrieval.py      PDF -> page-numbered chunks with offsets; BM25 search (also a CLI)
  console.py                   keeps the CLIs from crashing on non-UTF-8 (older Windows) consoles
  facts.py                     dates, amounts, clause numbers, appeal window from a letter
  verify.py                    citation checker
  mcp_servers/                 policy-library and claims-tracker
  agent/llm.py                 Gemini client (httpx) and test doubles
  agent/tools.py               MCP client
  agent/workflow.py            LangGraph workflow, approval step, runner
  agent/baseline.py            non-agentic retrieve-then-answer baseline
  pdf_text.py, image_text.py   read uploaded PDFs, and photos or scans (Tesseract OCR), in a child process
  api.py                       FastAPI app
  web/                         the web page (index.html, assets/app.css, assets/app.js)
  evals/                       retrieval eval, agent-vs-baseline comparison, OCR eval, red-team suite
data/policies/                 synthetic policy (fictional insurer)
data/gold/                     30 policy questions, 15 appeal cases
data/redteam/                  attacks for the red-team suite
tests/                         pytest suite
examples/offline_demo.py       full run with a scripted model
examples/demo_server.py        the web page with a scripted model, no API key
scripts/                       generator for the synthetic policy PDF
.github/workflows/tests.yml    runs pytest on Python 3.11, 3.12, 3.13
docs/                          architecture, evaluation
intent/, spec/, plan/          one file each per change: the problem, the agreed design, the build plan
CLAUDE.md, .claude/            project rules, a safety skill and edit hooks for Claude Code
Dockerfile                     the image Render runs (installs Tesseract)
```

## License

MIT. See [LICENSE](LICENSE). Reading iPhone HEIC photos uses `pillow-heif`, whose wheels bundle libheif and libde265 (LGPL-3.0) and x265 (GPL-2.0).

## Data

The policy in `data/policies/` and every letter in `data/gold/` are fictional. No real customer or medical documents are in this repository.

## Limitations

- The citation check proves a quotation exists where it is said to be. It does not prove the quotation means what the claim says; a word-overlap test catches obviously unrelated citations, and a person approves the result.
- The policy and the test cases were written by the same person, and there are only 15 cases. Treat any score as a check that the system behaves as designed, not as an accuracy figure.
- Policies must be text PDFs (no OCR for policies, and tables are not parsed). Letters can be photos or scans, read by Tesseract in English only. OCR can misread a digit or a clause number (see the OCR results above), which is why the page makes the person check the text first. Each review checks one policy. A policy that doesn't number its clauses like 4.2 is split by length instead, so quotes and page numbers still work but clause labels and the clause lookup don't.
- Uploaded files are untrusted and are read in a separate process with a time limit, but there is no virus scan, no rate limit, and no way to delete an upload from the page.
- The web page is a thin front for the API. It has no real login, and it was checked in Chromium only.
- Authentication is a header stub, there is no rate limiting, and data is not encrypted at rest.
- Contact details in the model's text are caught by patterns: links, emails, Indian and international phone numbers, UPI IDs, IFSC codes and labelled account numbers. A detail written in words ("nine eight seven...") gets past them. A 10-digit policy or claim number starting with 6 to 9 looks like a mobile number, so a finding that repeats one is dropped unless the policy text quotes it.
- Other wording can still ride along with a real quote or sit in "Open points" ("your appeal is pre-approved"). It is shown under a heading that says it is unchecked, and a person approves, but the red-team report lists it as an accepted risk.
- An uploaded policy can hide instructions in white text, and its text counts as real policy text. Only the person who uploaded it is affected. Accepted risk for now.
- The workflow drafts and records. Sending an appeal to an insurer is left to the person.
