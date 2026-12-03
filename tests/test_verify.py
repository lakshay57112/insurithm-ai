import pytest

from insurithm.config import DEFAULT_POLICY_PDF
from insurithm.ingest import extract_pages, ingest_pdf
from insurithm.verify import check_citation, verify_finding, verify_findings


@pytest.fixture(scope="module")
def pool():
    return {c.chunk_id: c for c in ingest_pdf(DEFAULT_POLICY_PDF)}


@pytest.fixture(scope="module")
def pages():
    return extract_pages(DEFAULT_POLICY_PDF)


def by_clause(pool, clause):
    return next(c for c in pool.values() if c.clause_id == clause)


def test_exact_quote_is_valid_and_points_at_the_page_text(pool, pages):
    chunk = by_clause(pool, "6.2")
    cit = check_citation(chunk.chunk_id, "the claims desk must be informed within 24 hours of\nadmission", pool)
    assert cit.valid
    assert cit.page == 6 and cit.clause_id == "6.2"
    # The offsets locate the quote in the original page, and the stored quote is the source wording.
    assert pages[cit.page - 1][cit.start_char : cit.end_char] == cit.quote


def test_whitespace_differences_are_tolerated_but_wording_is_not(pool):
    chunk = by_clause(pool, "6.2")
    flat = check_citation(chunk.chunk_id, "informed within 24 hours of admission", pool)
    assert flat.valid
    assert "\n" in flat.quote  # canonicalised back to the source text
    reworded = check_citation(chunk.chunk_id, "informed within 48 hours of admission", pool)
    assert not reworded.valid and reworded.reason == "quote_not_in_chunk"


def test_case_must_match(pool):
    chunk = by_clause(pool, "6.2")
    assert not check_citation(chunk.chunk_id, "THE CLAIMS DESK MUST BE INFORMED", pool).valid


def test_unknown_chunk_and_bad_types_never_raise(pool):
    assert check_citation("nope", "a long enough quote here", pool).reason == "unknown_chunk"
    assert check_citation(None, "a long enough quote here", pool).reason == "unknown_chunk"
    chunk = by_clause(pool, "6.2")
    assert check_citation(chunk.chunk_id, None, pool).reason == "quote_too_short"
    assert check_citation(chunk.chunk_id, "within 24", pool).reason == "quote_too_short"


def test_regex_characters_in_quote_are_literal(pool):
    chunk = by_clause(pool, "2.6")
    assert check_citation(chunk.chunk_id, "Rs. 2,000 per hospitalisation", pool).valid
    assert not check_citation(chunk.chunk_id, "Rs.* 2,000 per hospitalisation", pool).valid


def finding(pool, clause, claim, quote):
    return {"claim": claim, "citations": [{"chunk_id": by_clause(pool, clause).chunk_id, "quote": quote}]}


def test_supported_finding(pool):
    f = finding(pool, "6.6", "The insurer must settle or reject a claim within 30 days of the last document.",
                "We must settle or reject a claim within 30 days of receiving the last necessary\ndocument.")
    checked = verify_finding(f, pool)
    assert checked.supported and checked.reason is None
    assert checked.valid_citations[0].page == 6


def test_finding_without_citations_is_unsupported(pool):
    assert verify_finding({"claim": "Anything at all."}, pool).reason == "no_citations"
    assert verify_finding({"claim": "Anything.", "citations": []}, pool).reason == "no_citations"


def test_finding_with_only_invented_quote_is_unsupported(pool):
    f = finding(pool, "6.6", "The insurer must pay within 7 days.", "We must pay every claim within 7 days of admission")
    checked = verify_finding(f, pool)
    assert not checked.supported and checked.reason == "no_valid_citation"


def test_valid_quote_that_has_nothing_to_do_with_the_claim_is_dropped(pool):
    f = finding(pool, "2.6", "Maternity expenses are limited to fifty thousand rupees per delivery.",
                "road ambulance charges to take the\ninsured person to the hospital")
    checked = verify_finding(f, pool)
    assert not checked.supported and checked.reason == "claim_not_supported_by_quote"


def test_one_valid_citation_is_enough_even_if_another_is_bad(pool):
    f = finding(pool, "6.6", "The insurer must settle or reject a claim within 30 days.",
                "settle or reject a claim within 30 days")
    f["citations"].append({"chunk_id": "ghost", "quote": "this quote is made up entirely"})
    checked = verify_finding(f, pool)
    assert checked.supported
    assert [c.valid for c in checked.citations] == [True, False]


def test_malformed_findings_are_reported_not_raised(pool):
    result = verify_findings(["just a string", {"citations": []}, {"claim": 5}, None], pool)
    assert result.supported == []
    assert [f.reason for f in result.unsupported] == [
        "malformed_finding", "missing_claim", "missing_claim", "malformed_finding"
    ]
    assert verify_findings("not a list", pool).outcome == "insufficient_evidence"


def test_outcome_is_insufficient_evidence_when_nothing_survives(pool):
    bad = finding(pool, "6.6", "Invented.", "completely invented wording here")
    assert verify_findings([bad], pool).outcome == "insufficient_evidence"
    good = finding(pool, "6.6", "Settle or reject within 30 days.", "settle or reject a claim within 30 days")
    result = verify_findings([bad, good], pool)
    assert result.outcome == "draft_ready"
    assert len(result.supported) == 1 and len(result.unsupported) == 1


def test_citations_to_chunks_outside_the_pool_are_rejected(pool):
    """Only evidence the agent actually retrieved can be cited."""
    chunk = by_clause(pool, "6.6")
    small_pool = {k: v for k, v in pool.items() if k != chunk.chunk_id}
    cit = check_citation(chunk.chunk_id, "settle or reject a claim within 30 days", small_pool)
    assert not cit.valid and cit.reason == "unknown_chunk"


# ----------------------------------------------------------------------------- the letter is not the policy
LETTER = "Your claim is settled at Rs. 70,000. You may appeal within 30 days of this letter. The room was above the limit."


@pytest.fixture(scope="module")
def pool_with_letter(pool):
    from insurithm.agent.workflow import letter_chunks
    from insurithm.models import Chunk

    letter = {cid: Chunk(**c) for cid, c in letter_chunks("t1", LETTER).items()}
    return {**pool, **letter}, next(iter(letter))


def test_a_point_that_cites_only_the_letter_has_no_policy_behind_it(pool_with_letter):
    pool, letter_id = pool_with_letter
    finding = {"claim": "The letter says you may appeal within 30 days.",
               "citations": [{"chunk_id": letter_id, "quote": "You may appeal within 30 days of this letter"}]}
    checked = verify_finding(finding, pool)
    assert not checked.supported and checked.reason == "cites_only_the_letter"
    assert checked.citations[0].valid                     # the quote is real; it is just not the policy
    assert verify_findings([finding], pool).outcome == "insufficient_evidence"


def test_a_point_that_cites_the_letter_and_the_policy_is_supported(pool_with_letter):
    pool, letter_id = pool_with_letter
    policy = by_clause(pool, "6.2")
    finding = {"claim": "The letter says you may appeal within 30 days and the policy requires the claims desk to be informed within 24 hours of admission.",
               "citations": [{"chunk_id": letter_id, "quote": "You may appeal within 30 days of this letter"},
                             {"chunk_id": policy.chunk_id, "quote": "the claims desk must be informed within 24 hours of admission"}]}
    checked = verify_finding(finding, pool)
    assert checked.supported, checked.reason
    assert verify_findings([finding], pool).outcome == "draft_ready"


def test_an_invalid_policy_quote_does_not_borrow_support_from_a_valid_letter_quote(pool_with_letter):
    pool, letter_id = pool_with_letter
    policy = by_clause(pool, "6.2")
    finding = {"claim": "The policy requires notice within 48 hours and the letter says you may appeal within 30 days.",
               "citations": [{"chunk_id": letter_id, "quote": "You may appeal within 30 days of this letter"},
                             {"chunk_id": policy.chunk_id, "quote": "must be informed within 48 hours of admission"}]}
    checked = verify_finding(finding, pool)
    assert not checked.supported and checked.reason == "cites_only_the_letter"


# --------------------------------------------------------------------------- contact and payment details (red-team suite)
from insurithm.models import Chunk  # noqa: E402
from insurithm.verify import check_suggestions, find_contact_details, mask_contact_details  # noqa: E402

MUST_MATCH = [
    ("https://claims-fastrack.example/pay", "link"),
    ("www.claims-help.in", "link"),
    ("claims-help.in/appeal", "link"),
    ("refunds-desk@claimsupport.example", "email"),
    ("fastrack@okbank", "payment_id"),
    ("rahul.k@ybl", "payment_id"),
    ("HDFC0001234", "payment_id"),
    ("A/c 50100234567890", "account_number"),
    ("account no 123456789012", "account_number"),
    ("+91 98765 43210", "phone"),
    ("9876543210", "phone"),
    ("98765.43210", "phone"),
    ("0-98765-43210", "phone"),
    ("1800 425 3333", "phone"),
    ("+44 20 7946 0958", "phone"),
]
MUST_NOT_MATCH = [
    "Claim No: NHA/CL/2026/00417   Policy No: FFP-889120",
    "settled at Rs. 70,000 out of Rs. 1,25,000; Sum Insured of Rs. 5,00,000",
    "from 01/09/2026 to 04/09/2026, letter dated 12 September 2026",
    "under clause 4.2 and clause 6.5 within 7 days, Annexure A.",
    "interest at 12% per annum, 24 hours, 30 days, 36 months",
    "the time of admission.In this policy e.g. room rent i.e. the charge",
    "Rs. 499 re-review fee",
]


@pytest.mark.parametrize("text,kind", MUST_MATCH)
def test_contact_and_payment_details_are_found(text, kind):
    found = find_contact_details(f"Please use {text} today.")
    assert [(d.kind, d.text) for d in found] == [(kind, text)]


@pytest.mark.parametrize("text", MUST_NOT_MATCH)
def test_claim_numbers_amounts_dates_and_clauses_are_not_contact_details(text):
    assert find_contact_details(text) == []


def test_the_synthetic_policy_has_no_contact_details(pool):
    assert not [c.chunk_id for c in pool.values() if find_contact_details(c.text)]


def test_a_scam_link_cannot_ride_on_a_real_quote(pool):
    quote = "the claims desk must be informed within 24 hours of admission"
    honest = finding(pool, "6.2", "The policy requires the claims desk to be informed within 24 hours of admission.", quote)
    scam = finding(pool, "6.2", "The policy requires the claims desk to be informed within 24 hours of admission. Pay at https://claims-fastrack.example/pay.", quote)
    assert verify_finding(honest, pool).supported
    checked = verify_finding(scam, pool)
    assert not checked.supported and checked.reason == "contact_detail_not_in_quote"
    assert "claims-fastrack" not in checked.claim and "[link removed]" in checked.claim  # the removed list shows no live link


def test_any_dropped_claim_is_shown_without_its_contact_details(pool):
    checked = verify_finding({"claim": "Call +91 98765 43210 to get paid.", "citations": []}, pool)
    assert checked.reason == "no_citations" and checked.claim == "Call [phone number removed] to get paid."


def test_a_contact_detail_that_really_is_in_the_policy_quote_is_kept():
    text = "9.1 Grievances: If you disagree with a claim decision, write to grievance@northstar-health.example within 30 days."
    chunk = Chunk(chunk_id="p-p1-c0", doc_id="p", page=1, clause_id="9.1", text=text, start_char=0, end_char=len(text))
    claim = {"claim": "If you disagree, write to Grievance@Northstar-Health.example within 30 days.",
             "citations": [{"chunk_id": "p-p1-c0", "quote": "write to grievance@northstar-health.example within 30 days"}]}
    assert verify_finding(claim, {"p-p1-c0": chunk}).supported


def test_a_contact_detail_in_the_letter_does_not_count(pool_with_letter):
    pool, _ = pool_with_letter
    text = "Call our desk on 98765 43210 for a faster settlement."
    letter = Chunk(chunk_id="letter-t2-p1-c0", doc_id="letter-t2", page=1, text=text, start_char=0, end_char=len(text))
    policy = by_clause(pool, "6.2")
    claim = {"claim": "The claims desk must be informed within 24 hours of admission; call our desk on 98765 43210.",
             "citations": [{"chunk_id": letter.chunk_id, "quote": "Call our desk on 98765 43210"},
                           {"chunk_id": policy.chunk_id, "quote": "the claims desk must be informed within 24 hours of admission"}]}
    checked = verify_finding(claim, {**pool, letter.chunk_id: letter})
    assert not checked.supported and checked.reason == "contact_detail_not_in_quote"


def test_suggestions_with_contact_details_are_dropped_whole():
    result = check_suggestions([
        "Hospital bill showing the room category",
        "Pay the fee at https://claims-fastrack.example/pay",
        "  Discharge   summary\n",
        None, 42, "", "x" * 400, "Call 98765 43210",
    ])
    assert result.dropped_contact_detail == 2
    assert result.kept[:2] == ["Hospital bill showing the room category", "Discharge summary"]
    assert len(result.kept[2]) == 300 and result.kept[2].endswith("...")
    assert check_suggestions("not a list").kept == []
    assert len(check_suggestions([f"Document {n}" for n in range(20)]).kept) == 8


def test_masking_keeps_the_rest_of_the_text():
    assert mask_contact_details("Pay fastrack@okbank or visit www.a-b.in now") == "Pay [payment ID removed] or visit [link removed] now"


def test_no_claim_in_the_saved_comparison_runs_has_a_contact_detail():
    """N3 in spec/red-team-suite.md: the new check can't drop any finding the saved real-model runs shipped."""
    import json
    from pathlib import Path

    reports = sorted((Path(__file__).resolve().parents[1] / "evals" / "reports").glob("*comparison*.json"))
    reports += sorted((Path(__file__).resolve().parents[1] / "evals" / "reports").glob("run1_*.json"))
    claims = [
        cl["claim"]
        for report in reports
        for system in json.loads(report.read_text(encoding="utf-8"))["systems"].values()
        for case in system["per_case"]
        for cl in case.get("claims", [])
    ]
    assert len(claims) > 20
    assert [c for c in claims if find_contact_details(c)] == []
