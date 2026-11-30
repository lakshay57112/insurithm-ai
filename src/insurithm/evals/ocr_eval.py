"""OCR evaluation: can the facts of a letter be read back from a photo or a scan of it?

For each gold letter, the text is rendered as a clean scan and as a tilted, blurred "phone photo",
read back with the same OCR code the API uses, and the facts are compared. A letter counts as a
match only if every date, amount, clause number, appeal window, claim number and policy number that
`insurithm.facts` finds in the OCR text is the same as in the original text.

Real phone photos go in data/gold/photos/ named after the case: C01.jpg, or C01-1.heic and C01-2.heic
for a letter on two pages. They are scored the same way and reported separately. Strip location data
(EXIF) from your own photos before committing them.

    python -m insurithm.evals.ocr_eval                 # all letters, writes evals/reports/ocr.json
    python -m insurithm.evals.ocr_eval --limit 3
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path

from ..config import GOLD_DIR, REPORT_DIR
from ..console import ensure_utf8_output
from ..facts import extract_facts
from ..image_text import OcrProblem, extract_image_text, tesseract_path
from .letter_images import FONT_NAME, render_photo, render_scan, to_bytes

GOLD_CASES = GOLD_DIR / "gold_cases.json"
PHOTO_DIR = GOLD_DIR / "photos"
_PHOTO_NAME = re.compile(r"^(?P<case>[A-Za-z0-9]+?)(?:-(?P<page>\d+))?\.(?:jpe?g|png|heic|heif)$", re.IGNORECASE)


def facts_of(text: str) -> dict[str, list[str]]:
    found: dict[str, set[str]] = defaultdict(set)
    for fact in extract_facts(text).facts:
        found[fact.kind].add(fact.value)
    return {kind: sorted(values) for kind, values in sorted(found.items())}


def load_cases(path: Path = GOLD_CASES) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else data["cases"]


async def _read(images: list[bytes]) -> tuple[str, float | None, str | None]:
    texts, scores = [], []
    for data in images:
        try:
            result = await extract_image_text(data)
        except OcrProblem as problem:
            return "", None, problem.code
        texts.append(result.text)
        scores.append(result.confidence)
    return "\n\n".join(texts), min(scores), None


async def _score(case_id: str, kind: str, original: str, images: list[bytes]) -> dict:
    text, confidence, refused = await _read(images)
    want, got = facts_of(original), facts_of(text)
    differences = {k: {"want": want.get(k, []), "got": got.get(k, [])} for k in sorted(set(want) | set(got)) if want.get(k) != got.get(k)}
    return {"case": case_id, "kind": kind, "match": refused is None and not differences, "confidence": confidence,
            "refused": refused, "differences": differences}


def real_photos(photo_dir: Path = PHOTO_DIR) -> dict[str, list[Path]]:
    pages: dict[str, list[tuple[int, Path]]] = defaultdict(list)
    if photo_dir.is_dir():
        for path in photo_dir.iterdir():
            found = _PHOTO_NAME.match(path.name)
            if found:
                pages[found["case"]].append((int(found["page"] or 1), path))
    return {case: [p for _, p in sorted(items)] for case, items in sorted(pages.items())}


async def evaluate(cases: list[dict], photo_dir: Path = PHOTO_DIR) -> dict:
    rows = []
    for index, case in enumerate(cases):
        letter = case["letter"]
        rows.append(await _score(case["id"], "scan", letter, [to_bytes(render_scan(letter))]))
        rows.append(await _score(case["id"], "photo", letter, [to_bytes(render_photo(letter, seed=index))]))
    by_id = {c["id"]: c for c in cases}
    for case_id, paths in real_photos(photo_dir).items():
        if case_id in by_id:
            rows.append(await _score(case_id, "real_photo", by_id[case_id]["letter"], [p.read_bytes() for p in paths]))
    summary = {}
    for kind in ("scan", "photo", "real_photo"):
        scored = [r for r in rows if r["kind"] == kind]
        if scored:
            summary[kind] = {"matched": sum(r["match"] for r in scored), "total": len(scored)}
    return {"font": FONT_NAME, "tesseract": _tesseract_version(), "summary": summary, "rows": rows}


def _tesseract_version() -> str | None:
    path = tesseract_path()
    if path is None:
        return None
    done = subprocess.run([path, "--version"], capture_output=True, text=True)
    return (done.stdout or done.stderr).splitlines()[0] if (done.stdout or done.stderr) else None


def main() -> None:
    ensure_utf8_output()
    parser = argparse.ArgumentParser(description="Check that letter facts survive OCR of scans and photos.")
    parser.add_argument("--limit", type=int, default=None, help="only the first N gold letters")
    parser.add_argument("--out", default=str(REPORT_DIR / "ocr.json"))
    args = parser.parse_args()
    if tesseract_path() is None:
        raise SystemExit("Tesseract is not installed. See the README (Windows: set TESSERACT_CMD if it isn't on PATH).")

    report = asyncio.run(evaluate(load_cases()[: args.limit]))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"font: {report['font']}   {report['tesseract']}")
    for kind, s in report["summary"].items():
        print(f"  {kind:<10} every fact read correctly: {s['matched']}/{s['total']}")
    for row in report["rows"]:
        if not row["match"]:
            why = f"refused ({row['refused']})" if row["refused"] else "; ".join(
                f"{k}: want {v['want']} got {v['got']}" for k, v in row["differences"].items())
            print(f"  miss {row['case']} {row['kind']}: {why}")
    print(f"report written to {out}")


if __name__ == "__main__":
    main()
