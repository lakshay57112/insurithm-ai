"""File upload through the API: letters (PDF, text or photo) and the uploader's own policy PDFs."""

import io
import re

import pytest
from fastapi.testclient import TestClient
from PIL import ImageFilter

from insurithm import api
from insurithm.agent.llm import FunctionLLM, ScriptedLLM
from insurithm.api import create_app
from insurithm import image_text
from insurithm.evals.letter_images import render_photo, render_scan, to_bytes
from pdfs import blank_pdf, make_pdf, policy_pdf

ASHA = {"X-Owner-Id": "asha"}
MALLORY = {"X-Owner-Id": "mallory"}
LETTER_TEXT = "Your claim for hospitalisation is rejected because of the waiting period. Date: 12 September 2026."


@pytest.fixture()
def client(tmp_path):
    with TestClient(create_app(ScriptedLLM([]), tmp_path)) as c:
        yield c


# ---- letters ---------------------------------------------------------------------------------------
def test_a_text_letter_is_read(client):
    r = client.post("/extract-letter", content=LETTER_TEXT.encode(), headers=ASHA)
    assert r.status_code == 200
    assert r.json() == {
        "text": LETTER_TEXT, "kind": "text", "pages": None, "truncated": False,
        "source": "text", "confidence": None, "pages_read_by_ocr": 0,
    }


def test_windows_text_files_are_read_too(client):
    letter = "Café Assurance regrets that your claim is rejected. Date: 12 September 2026."
    r = client.post("/extract-letter", content=letter.encode("cp1252"), headers=ASHA)
    assert r.status_code == 200 and r.json()["text"] == letter


def test_a_pdf_letter_is_read(client):
    pdf = make_pdf([["Dear Policyholder,", "Your claim is rejected under clause 2.1 of the policy."], ["Appeal within 30 days of this letter."]])
    r = client.post("/extract-letter", content=pdf, headers=ASHA).json()
    assert r["kind"] == "pdf" and r["pages"] == 2
    assert "rejected under clause 2.1" in r["text"] and "Appeal within 30 days" in r["text"]


def test_bad_letter_files_get_a_plain_explanation(client):
    assert client.post("/extract-letter", content=b"", headers=ASHA).status_code == 422
    assert client.post("/extract-letter", content=b"\x00\x01\x02binary", headers=ASHA).status_code == 415
    assert client.post("/extract-letter", content=b"too short", headers=ASHA).status_code == 422
    assert client.post("/extract-letter", content=b"%PDF-1.4 not a pdf", headers=ASHA).status_code == 422


def test_letter_upload_needs_a_name_and_has_a_size_limit(client, monkeypatch):
    assert client.post("/extract-letter", content=LETTER_TEXT.encode()).status_code == 401
    monkeypatch.setattr(api, "MAX_LETTER_BYTES", 50)
    r = client.post("/extract-letter", content=LETTER_TEXT.encode(), headers=ASHA)
    assert r.status_code == 413


def test_a_very_long_letter_is_cut_and_flagged(client):
    r = client.post("/extract-letter", content=("word " * 6000).encode(), headers=ASHA).json()
    assert r["truncated"] is True and len(r["text"]) == 20000


# ---- letters from photos and scans (spec: photo-and-scanned-letters) -----------------------------
OCR_LETTER = (
    "Dear Policyholder,\n"
    "Claim No: CLM-2026-01101   Policy No: HP-778812\n"
    "Date: 12 September 2026\n"
    "Your claim of Rs. 1,25,000 has been settled at Rs. 70,000 under clause 2.1 of the policy.\n"
    "You may appeal within 30 days of this letter."
)
needs_tesseract = pytest.mark.skipif(image_text.tesseract_path() is None, reason="Tesseract is not installed")


def image_only_pdf(*texts: str) -> bytes:
    first, *rest = [render_scan(t) for t in texts]
    return to_bytes(first, "PDF", resolution=150, save_all=True, append_images=rest)


@needs_tesseract
@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "HEIC"])
def test_a_photo_of_the_letter_is_read(client, fmt):
    r = client.post("/extract-letter", content=to_bytes(render_photo(OCR_LETTER, seed=5), fmt), headers=ASHA)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["kind"], body["source"], body["pages"], body["pages_read_by_ocr"]) == ("image", "photo", 1, 1)
    assert body["confidence"] > 80
    assert "12 September 2026" in body["text"] and "Rs. 70,000" in body["text"] and "clause 2.1" in body["text"]


@needs_tesseract
def test_a_scanned_pdf_letter_is_read(client):
    body = client.post("/extract-letter", content=image_only_pdf(OCR_LETTER), headers=ASHA).json()
    assert (body["kind"], body["source"], body["pages"], body["pages_read_by_ocr"]) == ("pdf", "scanned_pdf", 1, 1)
    assert "within 30 days" in body["text"]


@needs_tesseract
def test_a_mixed_pdf_reads_the_text_page_and_ocrs_only_the_scan(client):
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    for part in (make_pdf([["Page one has a text layer: your claim is rejected under clause 4.2."]]), image_only_pdf(OCR_LETTER)):
        for page in PdfReader(io.BytesIO(part)).pages:
            writer.add_page(page)
    mixed = io.BytesIO()
    writer.write(mixed)
    body = client.post("/extract-letter", content=mixed.getvalue(), headers=ASHA).json()
    assert (body["source"], body["pages"], body["pages_read_by_ocr"]) == ("scanned_pdf", 2, 1)
    assert body["text"].index("clause 4.2") < body["text"].index("12 September 2026")  # pages stay in order


@needs_tesseract
def test_unclear_photos_and_blank_scans_get_a_plain_explanation(client):
    blurry = render_photo(OCR_LETTER).filter(ImageFilter.GaussianBlur(6))
    for content in (to_bytes(blurry), blank_pdf()):
        r = client.post("/extract-letter", content=content, headers=ASHA)
        assert r.status_code == 422 and "good light" in r.json()["detail"]
    broken = client.post("/extract-letter", content=b"\x89PNG\r\n\x1a\n\x00\x00binary", headers=ASHA)
    assert broken.status_code == 422 and "damaged" in broken.json()["detail"]


@needs_tesseract
def test_too_many_scanned_pages_are_refused(client, monkeypatch):
    monkeypatch.setattr(api, "MAX_OCR_PAGES", 1)
    r = client.post("/extract-letter", content=image_only_pdf(OCR_LETTER, OCR_LETTER), headers=ASHA)
    assert r.status_code == 422 and "2 scanned pages" in r.json()["detail"]


@needs_tesseract
def test_a_huge_heic_is_refused_with_advice(client, monkeypatch):
    monkeypatch.setattr(image_text, "MAX_PIXELS_OTHER", 1_000_000)
    r = client.post("/extract-letter", content=to_bytes(render_scan(OCR_LETTER), "HEIC"), headers=ASHA)
    assert r.status_code == 413 and "normal camera setting" in r.json()["detail"]


def test_other_image_formats_are_refused_before_any_ocr(client):
    r = client.post("/extract-letter", content=to_bytes(render_scan(OCR_LETTER), "GIF"), headers=ASHA)
    assert r.status_code == 415 and "JPG, PNG or HEIC" in r.json()["detail"]


def test_without_tesseract_photos_get_a_clear_503(client, monkeypatch):
    monkeypatch.setattr(image_text, "tesseract_path", lambda: None)
    r = client.post("/extract-letter", content=to_bytes(render_scan(OCR_LETTER)), headers=ASHA)
    assert r.status_code == 503 and "Paste the text" in r.json()["detail"]
    text = client.post("/extract-letter", content=LETTER_TEXT.encode(), headers=ASHA)
    assert text.status_code == 200  # text letters don't need OCR


def test_a_letter_checked_after_ocr_gets_a_case_note(client):
    made = client.post("/cases", json={"letter_text": LETTER_TEXT, "letter_from_ocr": True}, headers=ASHA)
    assert made.status_code == 201, made.text
    notes = client.get(f"/cases/{made.json()['case_id']}", headers=ASHA).json()["notes"]
    assert [n["text"] for n in notes] == [api.OCR_NOTE]
    plain = client.post("/cases", json={"letter_text": LETTER_TEXT}, headers=ASHA).json()
    assert client.get(f"/cases/{plain['case_id']}", headers=ASHA).json()["notes"] == []


# ---- policies --------------------------------------------------------------------------------------
def upload(client, headers=ASHA, name="My Health Plan.pdf", data=None):
    return client.post("/policies", params={"name": name}, content=policy_pdf() if data is None else data, headers=headers)


def test_an_uploaded_policy_is_listed_for_its_owner_only(client):
    made = upload(client)
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["title"] == "my-health-plan" and body["mine"] is True and body["pages"] == 1
    assert re.fullmatch(r"u[0-9a-f]{16}-my-health-plan", body["policy_id"])

    mine = client.get("/policies", headers=ASHA).json()
    assert [(p["title"], p["mine"]) for p in mine] == [("synthetic_health_policy", False), ("my-health-plan", True)]  # shared first, then yours
    for headers in (MALLORY, {}):
        others = client.get("/policies", headers=headers).json()
        assert [p["policy_id"] for p in others] == ["synthetic_health_policy"]


def test_nobody_else_can_open_a_case_against_your_policy(client):
    policy_id = upload(client).json()["policy_id"]
    letter = {"letter_text": LETTER_TEXT, "policy_id": policy_id}
    assert client.post("/cases", json=letter, headers=MALLORY).status_code == 404
    assert client.post("/cases", json={**letter, "case_id": "own-case"}, headers=ASHA).status_code == 201


def test_a_full_review_runs_against_an_uploaded_policy(tmp_path):
    seen = {}

    def model(stage, system, prompt):
        if stage == "investigate":
            return {"action": "search", "query": "waiting period pre-existing diseases"} if "Actions left: 4" in prompt else {"action": "finish"}
        seen["draft_prompt"] = prompt
        chunk = re.search(r"\[(u[0-9a-f]{16}-[^\]]+-p1-c\d+)\] \(policy ([^,]+), page 1, clause 2\.1\)", prompt)
        assert chunk, prompt
        seen["label"] = chunk.group(2)
        return {"findings": [{
            "claim": "Pre-existing diseases are payable after 24 months of continuous coverage.",
            "citations": [{"chunk_id": chunk.group(1), "quote": "payable only after 24 months of"}],
        }], "gaps": [], "documents_to_gather": []}

    with TestClient(create_app(FunctionLLM(model), tmp_path)) as client:
        policy_id = upload(client).json()["policy_id"]
        client.post("/cases", json={"letter_text": LETTER_TEXT, "policy_id": policy_id, "case_id": "up-001", "question": "Is the waiting period 36 months?"}, headers=ASHA)
        run = client.post("/cases/up-001/run", headers=ASHA).json()
        assert run["status"] == "awaiting_review" and run["outcome"] == "draft_ready"
        finding = run["review"]["findings"][0]
        assert finding["citations"][0]["valid"] and finding["citations"][0]["clause_id"] == "2.1"
        # The private owner prefix never reaches the text a person would send to an insurer.
        assert seen["label"] == "my-health-plan"
        assert "policy my-health-plan, page 1, clause 2.1" in run["review"]["appeal_text"]
        assert policy_id not in run["review"]["appeal_text"]
        assert "Is the waiting period 36 months?" in seen["draft_prompt"]


def test_bad_policy_uploads_are_refused_with_a_reason(client, monkeypatch):
    assert upload(client, data=b"just some words").status_code == 415
    scan = upload(client, data=blank_pdf())
    assert scan.status_code == 422 and "almost no readable text" in scan.json()["detail"]
    assert upload(client, data=b"%PDF-1.4 broken").status_code == 422
    assert client.post("/policies", content=policy_pdf()).status_code == 401
    monkeypatch.setattr(api, "MAX_POLICY_BYTES", 100)
    assert upload(client).status_code == 413
    assert [p["policy_id"] for p in client.get("/policies", headers=ASHA).json()] == ["synthetic_health_policy"]


def test_uploading_the_same_name_twice_keeps_both_and_the_count_is_limited(client, monkeypatch):
    first, second = upload(client).json(), upload(client).json()
    assert first["policy_id"] != second["policy_id"] and second["title"] == "my-health-plan-2"
    monkeypatch.setattr(api, "MAX_POLICIES_PER_OWNER", 2)
    refused = upload(client)
    assert refused.status_code == 409 and "up to 2" in refused.json()["detail"]
    assert upload(client, headers=MALLORY).status_code == 201  # the limit is per person
