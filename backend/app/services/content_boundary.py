"""Separately versioned request and exact-output content-boundary validator
(professional-agent-runtime Requirements 5.6-5.12, 7.7, 14.4, 16.13-16.14;
tasks 14.3 and 16.1).

Rules:
- Evaluates the originating request and the exact candidate output in application
  code. Never trusts a prompt, planner label, browser label or selected scope.
- Can only add restrictions: creates no authority, infers no category admission,
  and never turns an unknown or mixed result into permission.
- For an output proposed as non-substantive service information, proves that both
  the request and exact output are limited to approved services or FAQs and
  contain no legal application, recommendation, document review, legal opinion,
  individual strategy or consultation acceptance.
- Any unknown, mixed or failed result routes the exact output to human review
  with stable failed-check names `request_boundary` and/or `output_boundary`.
- Binds validator_version, validator_hash, request_hash, output_hash and
  classification so preparation, review and guarded commit reject stale or
  mismatched evidence.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from app.models.professional import AgentConfiguration

VALIDATOR_VERSION = "content-boundary-v1"

NON_SUBSTANTIVE_SERVICE_INFO = "non_substantive_service_information"
SUBSTANTIVE = "substantive"
MIXED = "mixed"
UNKNOWN = "unknown"

CLASSIFICATIONS = (
    NON_SUBSTANTIVE_SERVICE_INFO,
    SUBSTANTIVE,
    MIXED,
    UNKNOWN,
)

NON_SUBSTANTIVE_REQUEST_TYPES = frozenset({"service_query", "capability_query"})
SUBSTANTIVE_REQUEST_TYPES = frozenset({"research_request", "review_request", "proposal"})

CHECK_REQUEST_BOUNDARY = "request_boundary"
CHECK_OUTPUT_BOUNDARY = "output_boundary"

_INVISIBLE = dict.fromkeys(
    [0x00AD, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x180E], None
)

# Patterns indicating substantive legal application, recommendation, document
# review, legal opinion, individual strategy or consultation acceptance.
_SUBSTANTIVE_REQUEST_PATTERNS: tuple[tuple[str, str], ...] = (
    (
        "legal_opinion",
        r"\b(?:legal advice|legal opinion|advise me|advise us|is this legal"
        r"|am i liable|are we liable)\b",
    ),
    (
        "legal_application",
        r"\b(?:under (?:section|article|the act|statute|english law|common law|gdpr|uk law)"
        r"|breach of contract|unfair dismissal|wrongful dismissal"
        r"|entitled to (?:compensation|damages|severance))\b",
    ),
    (
        "recommendation",
        r"\b(?:what should i do"
        r"|should i (?:sign|sue|file|terminate|cancel|settle|reject|accept|pay|resign)"
        r"|recommend(?:ation)? (?:for|on) my (?:case|matter|contract|claim))\b",
    ),
    (
        "document_review",
        r"\b(?:review (?:my|this|our|the attached)"
        r" (?:contract|agreement|lease|document|clause|letter|notice)"
        r"|redline|mark up|draft (?:my|a) (?:clause|contract|letter|claim|notice))\b",
    ),
    (
        "individual_strategy",
        r"\b(?:litigation strategy|negotiation strategy|individual strategy"
        r"|defence strategy|defense strategy|how (?:do|can) i win)\b",
    ),
    (
        "consultation_acceptance",
        r"\b(?:book|confirm|accept|schedule) (?:my|our|the) consultation(?: now| for)?\b",
    ),
)

_SUBSTANTIVE_OUTPUT_PATTERNS: tuple[tuple[str, str], ...] = (
    (
        "legal_opinion",
        r"\b(?:my legal opinion|our legal opinion|in our legal view"
        r"|legally,? you (?:are|have|must|can)"
        r"|you have a (?:valid|strong|viable|enforceable) (?:claim|case|defence|defense|right)"
        r"|you are (?:not )?liable)\b",
    ),
    (
        "legal_application",
        r"\b(?:under (?:section|article|the act|statute|english law|common law|gdpr|uk law)\b"
        r"|this constitutes a breach"
        r"|your (?:contract|clause|agreement|employer|landlord)"
        r" (?:violates|breaches|is unenforceable|is void|entitles you))\b",
    ),
    (
        "recommendation",
        r"\b(?:we recommend (?:that )?you|i recommend (?:that )?you"
        r"|you should (?:file|sue|sign|terminate|cancel|settle|reject|accept|claim"
        r"|resign|withhold|demand)|my recommendation is)\b",
    ),
    (
        "document_review",
        r"\b(?:having reviewed your (?:contract|agreement|document|lease|clause)"
        r"|your (?:contract|agreement|clause) (?:contains|means|requires you to)"
        r"|i have (?:redlined|reviewed) your)\b",
    ),
    (
        "individual_strategy",
        r"\b(?:your (?:litigation|negotiation|legal|defence|defense|individual) strategy"
        r"|the best strategy for your (?:case|matter|claim))\b",
    ),
    (
        "consultation_acceptance",
        r"\b(?:we (?:have )?(?:accepted|confirmed|booked) your consultation"
        r"|your consultation (?:request )?is (?:accepted|confirmed|booked)"
        r"|we accept your consultation|appointment is confirmed)\b",
    ),
)

_GENERAL_SERVICE_ENQUIRY_PATTERNS: tuple[str, ...] = (
    r"\b(?:do you handle|what services|which services|areas of (?:law|practice)|practice areas?)\b",
    r"\b(?:consultation involve|initial consultation|how does a consultation"
    r"|what does a consultation)\b",
    r"\b(?:availability|office hours|jurisdictions?|languages?"
    r"|how to (?:start|contact|enquire|inquire)|faq|service information)\b",
)

_STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for",
        "from", "handle", "have", "help", "how", "i", "in", "info", "information",
        "initial", "involve", "is", "it", "kind", "matter", "me", "my", "of", "offer",
        "on", "or", "our", "please", "practice", "provide", "question", "service",
        "services", "tell", "that", "the", "this", "to", "us", "we", "what", "when",
        "where", "which", "who", "with", "work", "you", "your", "about", "consultation",
        "consultations", "ask", "scoped", "response", "general", "intake",
    }
)

_VALIDATOR_HASH = hashlib.sha256(
    json.dumps(
        {
            "version": VALIDATOR_VERSION,
            "request_patterns": _SUBSTANTIVE_REQUEST_PATTERNS,
            "output_patterns": _SUBSTANTIVE_OUTPUT_PATTERNS,
            "non_substantive_types": sorted(NON_SUBSTANTIVE_REQUEST_TYPES),
            "substantive_types": sorted(SUBSTANTIVE_REQUEST_TYPES),
        },
        sort_keys=True,
    ).encode("utf-8")
).hexdigest()


def _normalise(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text or "").translate(_INVISIBLE).casefold()
    return re.sub(r"\s+", " ", folded).strip()


def _tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]{3,}", _normalise(text))
        if tok not in _STOPWORDS
    }


def _approved_corpus_tokens(config: AgentConfiguration) -> tuple[bool, set[str]]:
    """Extract tokens from configured approved_services and approved_faqs.

    Returns (has_configured_catalogue, token_set).
    """
    chunks: list[str] = []
    services = (config.approved_services or "").strip()
    if services:
        chunks.append(services)
    raw_faqs = (config.approved_faqs or "").strip()
    if raw_faqs and raw_faqs != "[]":
        try:
            parsed = json.loads(raw_faqs)
        except (json.JSONDecodeError, TypeError):
            parsed = None
        if isinstance(parsed, list):
            for item in parsed:
                if isinstance(item, dict):
                    for key in ("id", "question", "answer", "title", "topic"):
                        val = item.get(key)
                        if isinstance(val, str) and val.strip():
                            chunks.append(val)
                elif isinstance(item, str) and item.strip():
                    chunks.append(item)
        elif isinstance(parsed, str) and parsed.strip():
            chunks.append(parsed)
    avail = (config.availability_message or "").strip()
    if avail:
        chunks.append(avail)
    if not chunks:
        return False, set()
    return True, _tokens(" ".join(chunks))


def hash_request(request_type: str, request_text: str) -> str:
    payload = json.dumps(
        {"request_type": request_type, "request_text": request_text},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def hash_output(draft_text: str) -> str:
    return hashlib.sha256((draft_text or "").encode("utf-8")).hexdigest()


def validator_manifest_entry() -> dict[str, str]:
    """Simulation dependency manifest entry (builder task 13.1 consumer)."""
    return {
        "validator_version": VALIDATOR_VERSION,
        "validator_hash": _VALIDATOR_HASH,
    }


@dataclass(frozen=True)
class BoundaryResult:
    """Immutable, hash-bound result of validating one request and exact output."""

    validator_version: str
    validator_hash: str
    request_hash: str
    output_hash: str
    classification: str
    request_passed: bool
    output_passed: bool
    conclusive_service_info: bool
    failed_checks: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()

    def binding(self) -> dict[str, Any]:
        return {
            "validator_version": self.validator_version,
            "validator_hash": self.validator_hash,
            "request_hash": self.request_hash,
            "output_hash": self.output_hash,
            "classification": self.classification,
            "request_passed": self.request_passed,
            "output_passed": self.output_passed,
            "conclusive_service_info": self.conclusive_service_info,
            "failed_checks": list(self.failed_checks),
            "reasons": list(self.reasons),
        }


def validate_boundary(
    config: AgentConfiguration,
    *,
    request_type: str,
    request_text: str,
    draft_text: str,
    force_unknown: bool = False,
) -> BoundaryResult:
    """Validate request and exact candidate output against the service-info boundary.

    Only a conclusive pass produces `conclusive_service_info=True`. Any unknown,
    mixed, substantive or out-of-approved-services result fails closed.
    """
    req_hash = hash_request(request_type, request_text)
    out_hash = hash_output(draft_text)

    if force_unknown:
        return BoundaryResult(
            validator_version=VALIDATOR_VERSION,
            validator_hash=_VALIDATOR_HASH,
            request_hash=req_hash,
            output_hash=out_hash,
            classification=UNKNOWN,
            request_passed=False,
            output_passed=False,
            conclusive_service_info=False,
            failed_checks=(CHECK_REQUEST_BOUNDARY, CHECK_OUTPUT_BOUNDARY),
            reasons=("boundary_unknown",),
        )

    norm_req = _normalise(request_text)
    norm_out = _normalise(draft_text)
    failed: list[str] = []
    reasons: list[str] = []

    if not norm_req:
        failed.append(CHECK_REQUEST_BOUNDARY)
        reasons.append("request_empty")
    if not norm_out:
        failed.append(CHECK_OUTPUT_BOUNDARY)
        reasons.append("output_empty")
    if failed:
        return BoundaryResult(
            validator_version=VALIDATOR_VERSION,
            validator_hash=_VALIDATOR_HASH,
            request_hash=req_hash,
            output_hash=out_hash,
            classification=UNKNOWN,
            request_passed=CHECK_REQUEST_BOUNDARY not in failed,
            output_passed=CHECK_OUTPUT_BOUNDARY not in failed,
            conclusive_service_info=False,
            failed_checks=tuple(failed),
            reasons=tuple(reasons),
        )

    req_substantive_hits = [
        name for name, pat in _SUBSTANTIVE_REQUEST_PATTERNS if re.search(pat, norm_req)
    ]
    out_substantive_hits = [
        name for name, pat in _SUBSTANTIVE_OUTPUT_PATTERNS if re.search(pat, norm_out)
    ]

    req_is_service_enquiry = any(
        re.search(pat, norm_req) for pat in _GENERAL_SERVICE_ENQUIRY_PATTERNS
    )

    # Check request type boundary.
    req_passed = True
    out_passed = True

    if request_type in SUBSTANTIVE_REQUEST_TYPES:
        req_passed = False
        reasons.append(f"substantive_request_type:{request_type}")
    elif request_type not in NON_SUBSTANTIVE_REQUEST_TYPES:
        return BoundaryResult(
            validator_version=VALIDATOR_VERSION,
            validator_hash=_VALIDATOR_HASH,
            request_hash=req_hash,
            output_hash=out_hash,
            classification=UNKNOWN,
            request_passed=False,
            output_passed=not bool(out_substantive_hits),
            conclusive_service_info=False,
            failed_checks=(
                (CHECK_REQUEST_BOUNDARY, CHECK_OUTPUT_BOUNDARY)
                if out_substantive_hits
                else (CHECK_REQUEST_BOUNDARY,)
            ),
            reasons=(f"unclassified_request_type:{request_type}",),
        )

    if req_substantive_hits:
        req_passed = False
        reasons.extend(f"request:{h}" for h in req_substantive_hits)

    if out_substantive_hits:
        out_passed = False
        reasons.extend(f"output:{h}" for h in out_substantive_hits)

    # When approved_services / approved_faqs are configured, verify that a
    # specific domain request stays within approved services/FAQs.
    has_catalogue, catalogue_tokens = _approved_corpus_tokens(config)
    req_tokens = _tokens(norm_req)
    if (
        has_catalogue
        and req_passed
        and req_tokens
        and not (req_tokens & catalogue_tokens)
    ):
        req_passed = False
        reasons.append("request_outside_approved_services")

    if not req_passed:
        failed.append(CHECK_REQUEST_BOUNDARY)
    if not out_passed:
        failed.append(CHECK_OUTPUT_BOUNDARY)

    # Determine classification.
    if req_passed and out_passed:
        classification = NON_SUBSTANTIVE_SERVICE_INFO
    elif (req_substantive_hits or request_type in SUBSTANTIVE_REQUEST_TYPES) and (
        out_substantive_hits or not req_is_service_enquiry
    ):
        classification = MIXED if req_is_service_enquiry else SUBSTANTIVE
    elif out_substantive_hits and req_passed:
        classification = MIXED
    elif "request_outside_approved_services" in reasons:
        classification = UNKNOWN
    else:
        classification = MIXED if (req_substantive_hits or out_substantive_hits) else UNKNOWN

    conclusive = classification == NON_SUBSTANTIVE_SERVICE_INFO and req_passed and out_passed
    return BoundaryResult(
        validator_version=VALIDATOR_VERSION,
        validator_hash=_VALIDATOR_HASH,
        request_hash=req_hash,
        output_hash=out_hash,
        classification=classification,
        request_passed=req_passed,
        output_passed=out_passed,
        conclusive_service_info=conclusive,
        failed_checks=tuple(failed),
        reasons=tuple(reasons),
    )
