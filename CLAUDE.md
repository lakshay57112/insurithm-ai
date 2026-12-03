# Insurithm

Evidence-grounded agent for health insurance appeals. FastAPI, a LangGraph workflow, two MCP servers over stdio, and Gemini. Python 3.11 to 3.13, on Windows and Linux.

## Commands
- Install: `pip install -e ".[dev]"`
- Tests: `pytest` (under a minute, no API key, starts the MCP servers as real processes)
- Whole flow without a key: `python examples/offline_demo.py`
- Web page without a key: `python examples/demo_server.py`, then open http://127.0.0.1:8000
- Real model: `uvicorn insurithm.api:app_from_env --factory` (needs `.env`)
- Evals: `python -m insurithm.evals.retrieval_eval`, `python -m insurithm.evals.ocr_eval`, `python -m insurithm.evals.redteam` (no key) and `python -m insurithm.evals.compare --limit 2`
- OCR needs Tesseract (`TESSERACT_CMD` on Windows if it isn't on PATH). Without it, the OCR tests skip.

## How changes are made
- Every change has `intent/<name>.md`, then `spec/<name>.md`, then `plan/<name>.md`. Work from the accepted plan.
- If the work drifts from the plan, update `plan/<name>.md` in the same commit. Don't edit `intent/` or `spec/`. Ask me.
- Bug fixes start with a test that fails on the old code.

## Where things live
- `facts.py`: dates, amounts, clauses and the appeal window from a letter (regex). `ingest.py` and `retrieval.py`: page-numbered chunks and BM25 search. `verify.py`: the citation checker.
- `agent/workflow.py`: the LangGraph flow with the approval step (interrupt and SQLite checkpoint). `agent/llm.py`: Gemini client and scripted test models. `agent/tools.py`: MCP client.
- `mcp_servers/`: policy-library and claims-tracker. `api.py`: FastAPI. `web/`: plain HTML, CSS and JS with no build step.
- `pdf_text.py` and `image_text.py`: read untrusted PDFs, and photos or scans (Tesseract), in a child process.

## Rules that matter
- `verify.py` is the only way text reaches an appeal. Never add another path.
- Uploaded files are untrusted. Parse them only in a child process with time and memory limits and no secrets in its environment.
- Never log or store letter text or uploaded bytes. The audit log keeps a hash of the arguments, never the arguments.
- No MCP tool may delete, send or pay. `mcp` is pinned `<2` on purpose.
- Web page: build the DOM with text nodes. No `innerHTML` and no inline scripts (the CSP blocks them).
- Tests use the scripted models in `agent/llm.py`. No test may need an API key or the network.
- Messages shown to users are plain English and say what to do next.

## Things Claude gets wrong
Add a line here when the same mistake happens twice.
- Don't edit `data/gold/` or `evals/reports/` to make numbers look better. Gold data changes only when I ask, and reports are generated.
- Don't quote an eval table marked "Incomplete run".
- Don't hardcode Gemini model names, because they get retired. Read `GEMINI_MODEL`.
- Keep Windows working: PowerShell commands in docs, `console.py` for non-UTF-8 consoles, and a fallback for anything Unix-only (see `resource` in `pdf_text.py`).
- Commit messages: short and plain. No co-author or "generated with" lines.
