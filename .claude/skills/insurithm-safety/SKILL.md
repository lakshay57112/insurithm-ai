---
name: insurithm-safety
description: Insurithm's safety rules for untrusted input and evidence. Use when adding or changing code that reads uploaded files (PDFs, images, text), builds model prompts, adds or changes MCP tools, produces appeal text, or changes the web page.
---

# Insurithm safety rules

Apply every rule that touches the code you are changing. If a rule can't be met, stop and say which one and why. Don't work around it.

## Uploaded files
1. Parse uploaded bytes only in a child process, the way `pdf_text.py` does: bytes in on stdin, JSON out, a time limit, a memory limit where the OS allows it, and an environment with no variable whose name contains KEY, TOKEN, SECRET or PASSWORD.
2. Check size limits before reading the whole body (`read_capped`). For images, check the pixel count from the header before decoding the full image.
3. Detect the file type from its first bytes, never from the file name or the Content-Type header.
4. Never store uploaded letters, and never write their bytes or extracted text to logs, error messages or the audit log.

## Model and prompts
5. Letter text, OCR text and the user's question are untrusted. Keep them wrapped and labelled as untrusted in every prompt.
6. The model only gets tools that search or read. Never give it a tool that decides, sends, deletes or pays. A decision exists only after a person approves.

## Evidence
7. `verify.py` is the only path from model output to appeal text. Quotes shown to the user are copied from the source, not from the model.
8. If nothing survives the check, the answer is "insufficient evidence". Never fill the gap.

## Web page
9. No `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `eval` or inline scripts, styles or event handlers. Don't loosen the Content-Security-Policy unless the spec says so.

## Messages to users
10. Plain English. Say what went wrong and what to do next, for example "Take it again in good light, flat, with the whole page in the frame."

## Before you say you're done
Run this and include the result in your summary:

```
pytest tests/test_web.py tests/test_uploads.py tests/test_pdf_text.py tests/test_mcp_wire.py -q
```

These rules are advice. The hooks in `.claude/hooks/` and the test suite are what enforce the ones that must always hold.
