"""Deterministic citation checking.

The language model proposes findings and the passages that support them. Nothing
it proposes is trusted until this module has checked it:

* the cited chunk must be one the agent actually retrieved (the *evidence pool*),
* the quote must appear verbatim in that chunk (whitespace may differ, wording may not),
* at least one valid citation must be to the policy: the rejection letter is in
  the evidence pool so that facts can be read from it, but a point that rests
  only on the insurer's own letter has no policy behind it,
* the claim must not carry a link, email address, phone number, UPI ID or bank
  detail unless the same detail is in one of its valid policy quotes (a letter
  can be written to trick the model into adding a scam payment link),
* the claim must share enough vocabulary with its valid quotes to rule out an
  obviously unrelated citation.

A finding that fails any of these is dropped from the output and reported as
unsupported. If nothing survives, the system answers "insufficient evidence".
Dropped claims are still listed for the reviewer, so any contact detail in them
is masked.

The model's other free text ("open points" and "documents to gather") goes
through `check_suggestions`: an entry with a contact detail is dropped whole.

What this does NOT do: prove that a quote *entails* a claim. The overlap test is
a cheap sanity check, so the human review step still matters, and the rendered
appeal always prints the quote next to the claim so a reviewer can judge it.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Mapping

from .models import Chunk
from .retrieval import tokenize

MIN_QUOTE_CHARS = 12
MAX_CLAIM_CHARS = 600
MAX_SUGGESTION_CHARS = 300
MAX_SUGGESTIONS = 8
DEFAULT_MIN_OVERLAP = 0.2
LETTER_DOC_PREFIX = "letter-"  # chunks cut from the rejection letter, as opposed to the policy


# --------------------------------------------------------------------------- contact and payment details
# What a scam needs to reach the policyholder: somewhere to go, someone to call, or somewhere to pay.
# Claim numbers (NHA/CL/2026/00417), policy numbers (FFP-889120), amounts (Rs. 1,25,000), dates and
# clause numbers must never match; tests/test_verify.py lists both sides.
_TLDS = "com|in|org|net|co|io|info|biz|app|link|xyz|online|site|me|ly|gov|edu|example|top|club|live|shop"
_CONTACT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("link", re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>\"']+")),
    ("email", re.compile(r"(?i)\b[\w.+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b")),
    # name@bank with no dot after the @ (an email address always has one)
    ("payment_id", re.compile(r"(?i)(?<![\w.+-])[\w.-]{2,}@[a-z][a-z0-9]{1,}\b(?![.\w@-])")),
    # bare domains, lower-case ending only, so "admission.In this policy" is not a link
    ("link", re.compile(rf"(?<![\w@/.-])(?:[a-z0-9-]{{2,}}\.)+(?:{_TLDS})\b(?:/[^\s<>\"']*)?")),
    ("payment_id", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")),  # IFSC
    ("account_number", re.compile(r"(?i)\b(?:a/c|acct|account)\.?\s*(?:no\.?|number|#)?\s*[:#-]?\s*\d[\d -]{7,20}\d")),
    # Indian mobile (6-9 then 9 digits), with +91 / 0091 / 0 and spaces, dots or dashes
    ("phone", re.compile(r"(?<![\w/.-])(?:(?:\+|00)91[\s.-]?|0[\s.-]?)?[6-9]\d(?:[\s.-]?\d){8}(?![\w/-])")),
    # toll-free and other international numbers
    ("phone", re.compile(r"(?<![\w/.-])(?:1800|1860)[\s.-]?\d{3}[\s.-]?\d{3,4}(?![\w/-])")),
    ("phone", re.compile(r"(?<![\w/.-])\+(?!91)\d{1,3}(?:[\s.-]?\d){7,12}(?![\w/-])")),
)
_MASKS = {
    "link": "[link removed]",
    "email": "[email removed]",
    "payment_id": "[payment ID removed]",
    "account_number": "[account number removed]",
    "phone": "[phone number removed]",
}


@dataclass(frozen=True)
class ContactDetail:
    kind: str
    text: str
    start: int
    end: int

    @property
    def key(self) -> str:
        """The same detail written another way gets the same key (spaces in numbers, case in links)."""
        if self.kind in ("phone", "account_number"):
            digits = re.sub(r"\D", "", self.text)
            return digits[-10:] if self.kind == "phone" else digits
        value = self.text.lower().rstrip(".,;:!?)]}'\"")
        return re.sub(r"^(?:https?://)?(?:www\.)?", "", value).rstrip("/")


def find_contact_details(text: Any) -> list[ContactDetail]:
    """Links, email addresses, phone numbers, UPI IDs and bank details in `text`, without overlaps."""
    if not isinstance(text, str) or not text:
        return []
    found: list[ContactDetail] = []
    for kind, pattern in _CONTACT_PATTERNS:
        for m in pattern.finditer(text):
            if any(m.start() < d.end and d.start < m.end() for d in found):
                continue
            found.append(ContactDetail(kind, m.group(0), m.start(), m.end()))
    return sorted(found, key=lambda d: d.start)


def mask_contact_details(text: str) -> str:
    """Replace every contact or payment detail with a plain label, for text shown as 'removed'."""
    out, last = [], 0
    for d in find_contact_details(text):
        out += [text[last : d.start], _MASKS[d.kind]]
        last = d.end
    return "".join(out) + text[last:]


@dataclass
class SuggestionCheck:
    kept: list[str] = field(default_factory=list)
    dropped_contact_detail: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def check_suggestions(items: Any) -> SuggestionCheck:
    """The model's open points or documents to gather, as they may be shown to the user.

    These have no citations, so they can't be checked against the policy. What can be checked: an entry
    with a link, email, phone number or payment detail is dropped whole (blanking only the detail would
    still leave "pay the fee at ..."), entries are trimmed to a sane length, and non-text is ignored.
    """
    result = SuggestionCheck()
    if not isinstance(items, list):
        return result
    for item in items:
        if not isinstance(item, str) or not item.strip():
            continue
        text = " ".join(item.split())
        if find_contact_details(text):
            result.dropped_contact_detail += 1
            continue
        if len(result.kept) < MAX_SUGGESTIONS:
            result.kept.append(text if len(text) <= MAX_SUGGESTION_CHARS else text[: MAX_SUGGESTION_CHARS - 3].rstrip() + "...")
    return result


@dataclass(frozen=True)
class CheckedCitation:
    chunk_id: str
    quote: str
    valid: bool
    reason: str | None = None
    doc_id: str | None = None
    page: int | None = None
    clause_id: str | None = None
    section: str | None = None
    # Offsets into the text of `page`, so the quote can be located in the source PDF.
    start_char: int | None = None
    end_char: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CheckedFinding:
    claim: str
    supported: bool
    citations: tuple[CheckedCitation, ...] = ()
    reason: str | None = None
    overlap: float = 0.0

    @property
    def valid_citations(self) -> list[CheckedCitation]:
        return [c for c in self.citations if c.valid]

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim": self.claim,
            "supported": self.supported,
            "reason": self.reason,
            "overlap": round(self.overlap, 3),
            "citations": [c.to_dict() for c in self.citations],
        }


@dataclass
class VerificationResult:
    supported: list[CheckedFinding] = field(default_factory=list)
    unsupported: list[CheckedFinding] = field(default_factory=list)

    @property
    def outcome(self) -> str:
        return "draft_ready" if self.supported else "insufficient_evidence"

    def to_dict(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "supported": [f.to_dict() for f in self.supported],
            "unsupported": [f.to_dict() for f in self.unsupported],
        }


def _quote_pattern(quote: str) -> re.Pattern[str]:
    """Match the quote token by token, letting any run of whitespace stand for a line break."""
    tokens = quote.split()
    return re.compile(r"\s+".join(re.escape(t) for t in tokens))


def check_citation(chunk_id: Any, quote: Any, pool: Mapping[str, Chunk]) -> CheckedCitation:
    """Check one citation against the evidence pool. Never raises on bad model output."""
    cid = chunk_id if isinstance(chunk_id, str) else repr(chunk_id)
    q = quote if isinstance(quote, str) else ""

    if not isinstance(chunk_id, str) or chunk_id not in pool:
        return CheckedCitation(cid, q, False, "unknown_chunk")
    if len(" ".join(q.split())) < MIN_QUOTE_CHARS:
        return CheckedCitation(cid, q, False, "quote_too_short")

    chunk = pool[chunk_id]
    match = _quote_pattern(q).search(chunk.text)
    if match is None:
        return CheckedCitation(cid, q, False, "quote_not_in_chunk")

    return CheckedCitation(
        chunk_id=cid,
        quote=chunk.text[match.start() : match.end()],  # canonical wording from the source
        valid=True,
        doc_id=chunk.doc_id,
        page=chunk.page,
        clause_id=chunk.clause_id,
        section=chunk.section,
        start_char=chunk.start_char + match.start(),
        end_char=chunk.start_char + match.end(),
    )


def _overlap(claim: str, quotes: list[str]) -> float:
    claim_tokens = set(tokenize(claim))
    if not claim_tokens:
        return 0.0
    quote_tokens = set(tokenize(" ".join(quotes)))
    return len(claim_tokens & quote_tokens) / len(claim_tokens)


def verify_finding(
    finding: Any, pool: Mapping[str, Chunk], min_overlap: float = DEFAULT_MIN_OVERLAP
) -> CheckedFinding:
    checked = _verify_finding(finding, pool, min_overlap)
    if checked.supported or not find_contact_details(checked.claim):
        return checked
    # Dropped points are still listed for the reviewer, so they must not carry a scam link either.
    return CheckedFinding(
        claim=mask_contact_details(checked.claim), supported=False, citations=checked.citations,
        reason=checked.reason, overlap=checked.overlap,
    )


def _contact_details_not_in_quotes(claim: str, valid: list[CheckedCitation]) -> list[ContactDetail]:
    """Details in the claim that no valid *policy* quote contains. The letter doesn't count: it is what an attacker writes."""
    allowed = {d.key for c in valid if not str(c.doc_id).startswith(LETTER_DOC_PREFIX) for d in find_contact_details(c.quote)}
    return [d for d in find_contact_details(claim) if d.key not in allowed]


def _verify_finding(finding: Any, pool: Mapping[str, Chunk], min_overlap: float) -> CheckedFinding:
    if not isinstance(finding, dict):
        return CheckedFinding(claim=repr(finding)[:MAX_CLAIM_CHARS], supported=False, reason="malformed_finding")

    claim = finding.get("claim")
    if not isinstance(claim, str) or not claim.strip():
        return CheckedFinding(claim="", supported=False, reason="missing_claim")
    claim = " ".join(claim.split())[:MAX_CLAIM_CHARS]

    raw = finding.get("citations")
    if not isinstance(raw, list) or not raw:
        return CheckedFinding(claim=claim, supported=False, reason="no_citations")

    checked = tuple(
        check_citation(c.get("chunk_id") if isinstance(c, dict) else None,
                       c.get("quote") if isinstance(c, dict) else None,
                       pool)
        for c in raw
    )
    valid = [c for c in checked if c.valid]
    if not valid:
        return CheckedFinding(claim=claim, supported=False, citations=checked, reason="no_valid_citation")

    if all(str(c.doc_id).startswith(LETTER_DOC_PREFIX) for c in valid):
        return CheckedFinding(claim=claim, supported=False, citations=checked, reason="cites_only_the_letter")

    if _contact_details_not_in_quotes(claim, valid):
        return CheckedFinding(claim=claim, supported=False, citations=checked, reason="contact_detail_not_in_quote")

    overlap = _overlap(claim, [c.quote for c in valid])
    if overlap < min_overlap:
        return CheckedFinding(
            claim=claim,
            supported=False,
            citations=checked,
            reason="claim_not_supported_by_quote",
            overlap=overlap,
        )
    return CheckedFinding(claim=claim, supported=True, citations=checked, overlap=overlap)


def verify_findings(
    findings: Any, pool: Mapping[str, Chunk], min_overlap: float = DEFAULT_MIN_OVERLAP
) -> VerificationResult:
    """Split proposed findings into supported and unsupported ones."""
    result = VerificationResult()
    if not isinstance(findings, list):
        return result
    for f in findings:
        checked = verify_finding(f, pool, min_overlap)
        (result.supported if checked.supported else result.unsupported).append(checked)
    return result
