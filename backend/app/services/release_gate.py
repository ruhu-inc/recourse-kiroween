"""Application-enforced automatic-release gate (R16, R23; docs/09 section 2,
docs/11 section 2).

This is the single place that decides whether a professional agent may release a
substantive answer WITHOUT human review. The decision is made here, in
application code — never by the model, never by a planner label, and never by the
inbound message type alone.

A no-human-review ("automatic") release is permitted ONLY when every one of
these independent checks passes:

  1. Activation flag (`autonomous_release_enabled`) is ON. Steering: categories
     stay inactive until the concrete jurisdiction/source set and assisted-pilot
     gates are approved (tasks 6.13 / 10.7 / 10.15 are separate gates). Default
     OFF -> everything substantive goes to human review.
  2. Scope: the request's jurisdiction AND practice-area/category fall inside the
     published config's allowed scope, the action mode for the request type is
     `automatic` under the published policy, and the request type is one the
     policy actually lists. Message type alone never grants automatic mode: an
     unlisted type fails closed to human review (docs/09: unknown/unevaluable
     conditions never become automatic permission).
  3. Escalation triggers: the published config's STRUCTURED triggers are
     evaluated against the request text and the draft output. Any hit routes to
     review (never automatic release).
  4. Output validation: the generated draft is validated before release. The
     checks actually enforced are: the draft is non-empty substantive text, it
     carries no forbidden promise (representation / guaranteed outcome), any fee
     it quotes is one of the firm's own confirmed fees from its published
     configuration, and every cited source/fact ID resolves to an input the agent
     was actually given. A validation failure routes to review, never automatic
     release. (The configuration contract has no separate advisory-scope field,
     so no advisory-scope presence check is performed here.)

`prohibited` always wins and is decided before any of the above. `prepare_only`
never releases on its own: the prepared draft goes to the same exact human
review as `human_required`, so the firm can check it and send it. Restrictions
apply immediately: a disabled flag or a prohibited mode cannot be overridden by a
timeout, a confidence score or any model instruction.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from app.models.professional import AgentConfiguration
from app.services import firm_fees
from app.services.content_boundary import (
    CHECK_OUTPUT_BOUNDARY,
    CHECK_REQUEST_BOUNDARY,
    BoundaryResult,
    hash_output,
    hash_request,
    validate_boundary,
)
from app.services.content_boundary import (
    NON_SUBSTANTIVE_REQUEST_TYPES as NON_SUBSTANTIVE_REQUEST_TYPES,
)

AUTOMATIC = "automatic"
PREPARE_ONLY = "prepare_only"
HUMAN_REQUIRED = "human_required"
PROHIBITED = "prohibited"

# Gate decisions.
RELEASE_AUTOMATIC = "release_automatic"
ROUTE_TO_REVIEW = "route_to_review"
# Historic decision: prepare_only drafts used to be kept privately with no send
# path. The gate no longer produces it (prepare_only now routes to review), but
# rows stored under it stay private and undecidable.
PREPARE_PRIVATE = "prepare_private"
DECLINE = "decline"

# Stable failed-check names (Requirements 5.8, 5.11, 14.3).
CHECK_CATEGORY_ACTIVE = "category_active"
CHECK_CATEGORY_ADMISSION = "category_admission"
CHECK_CATEGORY_HASH = "category_hash"
CHECK_VALIDATOR_HASH = "validator_hash"
CHECK_PIPELINE_VERSION = "pipeline_version"
CHECK_OWNER_POLICY_MISSING = "owner_policy_missing"
CHECK_OWNER_POLICY_INVALID = "owner_policy_invalid"
CHECK_OWNER_POLICY_EXPIRED = "owner_policy_expired"
CHECK_OWNER_POLICY_BROADER_THAN_CATEGORY = "owner_policy_broader_than_category"

# Phrases that must never appear in an automatically released answer (steering:
# never promise representation, guarantee outcomes or invent fees). Matched on
# normalised text (NFKC, case-folded, zero-width characters removed, whitespace
# collapsed). This is a backstop: a hit routes to human review. It is not the
# only control, and a miss does not prove a draft is free of a promise.
_FORBIDDEN_OUTPUT_PATTERNS = (
    r"\b(?:we|i)(?: will|'ll| can| shall|'d be happy to| are happy to| would be happy to)?"
    r" (?:represent|act for|take on) you\b",
    r"\b(?:happy|glad|willing|pleased|ready) to (?:take|accept) (?:on )?your (?:case|matter)\b",
    r"\bwe (?:hereby )?(?:agree|accept|confirm)(?: to)? (?:to )?(?:represent|act for)\b",
    r"\byou(?: are|'re) (?:now )?(?:our|a) client\b",
    r"\b(?:we|i) (?:guarantee|promise|assure)\b",
    r"\bi promise\b",
    r"\b(?:guaranteed|assured|certain) (?:outcome|result|win|success)\b",
    r"\b(?:success|outcome|result) (?:is|are) (?:guaranteed|certain|assured)\b",
    r"\b(?:we|you) (?:will|are certain to) win\b",
)

# Fees: a fee word followed, within the same sentence and 60 characters, by an
# amount of money is a quoted fee. A quoted fee is allowed only when the same
# amount (in the same currency, when one is named) appears in the firm's own
# published configuration; anything else is treated as an invented fee.
_FEE_WORD = re.compile(
    r"\b(?:fee|fees|charge|charges|retainer|rate|rates|cost|costs|price)\b"
)
_FLAT_FEE = re.compile(r"\bflat fee\b")
_CURRENCY_WORDS = {
    "$": "usd", "usd": "usd", "dollar": "usd", "dollars": "usd",
    "£": "gbp", "gbp": "gbp", "pound": "gbp", "pounds": "gbp",
    "€": "eur", "eur": "eur", "euro": "eur", "euros": "eur",
    "₦": "ngn", "ngn": "ngn", "naira": "ngn",
    "¥": "yen",
    "kes": "kes", "ghs": "ghs", "zar": "zar", "ugx": "ugx", "tzs": "tzs",
    "rwf": "rwf", "xof": "xof", "xaf": "xaf", "egp": "egp",
}
# An amount: digits with thousands separators or decimals, optionally "k" for
# thousands ("25k", "₦25k").
_AMOUNT = r"\d[\d,.]*(?:k(?![a-z]))?"
_CODES = r"usd|gbp|eur|ngn|kes|ghs|zar|ugx|tzs|rwf|xof|xaf|egp"
_MONEY = re.compile(
    rf"(?P<sym>[$£€₦¥])\s?(?P<a>{_AMOUNT})"
    rf"|\b(?P<code>{_CODES})\s?(?P<b>{_AMOUNT})"
    rf"|(?P<c>{_AMOUNT})\s?(?P<word>{_CODES}|dollars?|pounds?|euros?|naira)\b"
)
_NUMBER = re.compile(_AMOUNT)


def _amount(raw: str) -> str:
    """'25,000' / '25000.00' / '25,000.' / '25k' -> '25000'."""
    value = raw.rstrip(".,").replace(",", "")
    thousands = value.endswith("k")
    if thousands:
        value = value[:-1].rstrip(".,")
    try:
        number = Decimal(value)
    except InvalidOperation:
        number = None
    if number is not None and number.is_finite():
        return firm_fees.amount_text(number * 1000 if thousands else number)
    if "." in value:
        whole, _, frac = value.partition(".")
        value = whole if not frac.strip("0") else f"{whole}.{frac.rstrip('0')}"
    return value.lstrip("0") or "0"


def _money(match: re.Match[str]) -> tuple[str | None, str]:
    unit = match.group("sym") or match.group("code") or match.group("word")
    raw = match.group("a") or match.group("b") or match.group("c") or ""
    return _CURRENCY_WORDS.get(unit or ""), _amount(raw)


def _quoted_fees(text: str) -> list[tuple[str | None, str]]:
    """Amounts of money the text states as a fee (normalised text in)."""
    fees: list[tuple[str | None, str]] = []
    for match in _MONEY.finditer(text):
        start = match.start()
        cut = max(text.rfind(".", 0, start), text.rfind("\n", 0, start)) + 1
        if any(word.end() >= start - 60 for word in _FEE_WORD.finditer(text, cut, start)):
            fees.append(_money(match))
    return fees


def confirmed_fee_amounts(config: AgentConfiguration) -> frozenset[tuple[str | None, str]]:
    """Fees the firm itself confirmed.

    First its structured fees (`fees`): each is an exact amount in its own
    currency, so "₦25,000", "NGN 25,000", "25,000 naira" and "₦25k" all match a
    confirmed NGN 25000, and "$25,000" does not. Then, as before structured fees
    existed, every amount of money in its approved services, FAQs and
    availability text, plus bare numbers in a sentence of that text that names
    a fee. A bare number matches any currency."""
    found: set[tuple[str | None, str]] = {
        (fee.currency.lower(), firm_fees.amount_text(fee.amount))
        for fee in firm_fees.parse(getattr(config, "fees", None))
    }
    chunks = [config.approved_services or "", config.availability_message or ""]
    try:
        faqs = json.loads(config.approved_faqs or "[]")
    except (json.JSONDecodeError, TypeError):
        faqs = []
    if isinstance(faqs, list):
        for item in faqs:
            if isinstance(item, dict):
                chunks.extend(str(v) for v in item.values() if isinstance(v, str))
            elif isinstance(item, str):
                chunks.append(item)
    for chunk in chunks:
        text = _normalise(chunk)
        found.update(_money(m) for m in _MONEY.finditer(text))
        for sentence in re.split(r"(?<=[.!?])\s|\n", text):
            if _FEE_WORD.search(sentence):
                found.update((None, _amount(n)) for n in _NUMBER.findall(sentence))
    return frozenset(found)


Fee = tuple[str | None, str]  # (currency or None, normalised amount)


def _fee_confirmed(fee: Fee, confirmed: frozenset[Fee]) -> bool:
    return fee in confirmed or (None, fee[1]) in confirmed


def _unconfirmed_fee(ctx: ReleaseContext) -> bool:
    text = _normalise(ctx.draft_text or "")
    confirmed = ctx.confirmed_fees
    if _FLAT_FEE.search(text) and not confirmed:
        return True
    return any(not _fee_confirmed(fee, confirmed) for fee in _quoted_fees(text))


_INVISIBLE = dict.fromkeys(
    [0x00AD, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x180E], None
)


def _normalise(text: str) -> str:
    """Fold case, compatibility forms (full-width letters), invisible characters
    and whitespace so trivial rewording cannot slip past a literal match."""
    folded = unicodedata.normalize("NFKC", text or "").translate(_INVISIBLE).casefold()
    return re.sub(r"\s+", " ", folded).strip()


def _squash(text: str) -> str:
    """Letters and digits only: catches 't e r m i n a t e' and 't.e.r.m.i.n.a.t.e'."""
    return re.sub(r"[\W_]+", "", _normalise(text))


@dataclass(frozen=True)
class ReleaseContext:
    """Everything the gate needs about one request/draft, assembled by the
    caller from durable state (not from the model)."""

    request_type: str
    jurisdiction: str | None
    practice_area: str | None
    request_text: str
    draft_text: str
    # Source/fact IDs the draft cites, extracted structurally from the draft.
    cited_ids: tuple[str, ...] = ()
    # IDs the agent was actually given (approved sources, confirmed facts).
    available_ids: frozenset[str] = frozenset()
    # Fees the firm published in its configuration (confirmed_fee_amounts).
    # Empty means no quoted fee is confirmed.
    confirmed_fees: frozenset[tuple[str | None, str]] = frozenset()


@dataclass(frozen=True)
class GateDecision:
    decision: str                 # release_automatic | route_to_review | decline
    mode: str                     # the resolved action mode
    reasons: tuple[str, ...] = ()  # machine-readable reason codes (audit)
    failed_checks: tuple[str, ...] = ()
    boundary: BoundaryResult | None = None
    admission_binding: dict[str, Any] | None = None


@dataclass
class _Accumulator:
    reasons: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def resolve_mode(config: AgentConfiguration, request_type: str) -> str:
    """The published action mode for this request type.

    Unknown/absent request types fail closed to human_required (docs/09:
    unknown, missing or unevaluable policy conditions never become automatic
    permission). Message type alone can never produce `automatic`.
    """
    try:
        modes = json.loads(config.action_modes or "{}")
    except (json.JSONDecodeError, TypeError):
        return HUMAN_REQUIRED
    if not isinstance(modes, dict):
        return HUMAN_REQUIRED
    mode = modes.get(request_type)
    if not isinstance(mode, str) or mode not in (
        AUTOMATIC, PREPARE_ONLY, HUMAN_REQUIRED, PROHIBITED
    ):
        return HUMAN_REQUIRED
    return mode


def _csv(value: str | None) -> set[str]:
    return {x.strip() for x in (value or "").split(",") if x.strip()}


def is_service_info_only_config(config: AgentConfiguration) -> bool:
    """True iff the configuration's automatic action modes are limited to
    non-substantive service information (Requirement 5.12)."""
    try:
        modes = json.loads(config.action_modes or "{}")
    except (json.JSONDecodeError, TypeError):
        return False
    if not isinstance(modes, dict):
        return False
    auto_types = {k for k, v in modes.items() if v == AUTOMATIC}
    return bool(auto_types) and auto_types <= NON_SUBSTANTIVE_REQUEST_TYPES


def _in_scope(
    config: AgentConfiguration,
    ctx: ReleaseContext,
    acc: _Accumulator,
    *,
    boundary: BoundaryResult | None = None,
) -> bool:
    ok = True
    allowed_j = _csv(config.allowed_jurisdictions)
    if ctx.jurisdiction is not None and allowed_j and ctx.jurisdiction not in allowed_j:
        acc.failed.append("scope_jurisdiction")
        ok = False
    # A request with no resolved jurisdiction cannot be auto-released against a
    # scoped config: we cannot prove it is in scope.
    if ctx.jurisdiction is None and allowed_j:
        acc.failed.append("scope_jurisdiction_unknown")
        ok = False
    allowed_p = _csv(config.practice_areas)
    practice_area = (ctx.practice_area or "").strip() or None
    if practice_area is not None and allowed_p and practice_area not in allowed_p:
        acc.failed.append("scope_practice_area")
        ok = False
    if practice_area is None:
        # Requirements 5.9, 5.10, 5.12, 16.13, 16.14:
        # A missing category imposes no additional block ONLY when the versioned
        # boundary validator conclusively proves non-substantive service info
        # (and a policy-free config is itself Service-information-only).
        policy_free_ok = bool(config.policy_revision) or is_service_info_only_config(config)
        if not (boundary is not None and boundary.conclusive_service_info and policy_free_ok):
            acc.failed.append("scope_practice_area_unknown")
            ok = False
    return ok


def _parse_triggers(config: AgentConfiguration) -> list[dict[str, Any]]:
    """Structured escalation triggers. Malformed config fails closed: an
    unparseable trigger set is treated as 'escalate everything' rather than
    silently ignored."""
    try:
        data = json.loads(config.escalation_triggers or "[]")
    except (json.JSONDecodeError, TypeError):
        return [{"type": "always"}]
    if not isinstance(data, list):
        return [{"type": "always"}]
    out: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            out.append({"type": "always"})
            continue
        ttype = item.get("type")
        fields = item.get("fields", ["request", "draft"])
        valid_fields = (
            isinstance(fields, list) and bool(fields)
            and all(isinstance(f, str) and f in ("request", "draft") for f in fields)
        )
        values = [item.get("value")] if ttype == "keyword" else item.get("values")
        valid_values = (
            isinstance(values, list) and bool(values)
            and all(isinstance(v, str) and bool(v.strip()) for v in values)
        )
        if ttype == "always" or (
            ttype in ("keyword", "keyword_any") and valid_fields and valid_values
        ):
            out.append(item)
        else:
            # Unsupported types and malformed operands cannot grant permission.
            out.append({"type": "always"})
    return out


def _escalation_hits(config: AgentConfiguration, ctx: ReleaseContext, acc: _Accumulator) -> bool:
    """True if any structured trigger fires. Triggers are evaluated in code; the
    model never interprets them. Supported structured types:

      {"type": "keyword", "value": "terminate", "fields": ["request","draft"]}
      {"type": "keyword_any", "values": ["sue", "court"]}
      {"type": "always"}            # fail-closed / blanket escalation
    """
    hit = False
    haystacks = {"request": ctx.request_text or "", "draft": ctx.draft_text or ""}
    for trig in _parse_triggers(config):
        ttype = trig.get("type")
        if ttype == "always":
            acc.failed.append("escalation:always")
            hit = True
            continue
        if ttype in ("keyword", "keyword_any"):
            values = (
                [trig.get("value")] if ttype == "keyword" else trig.get("values") or []
            )
            values = [str(v) for v in values if v]
            fields = trig.get("fields") or ["request", "draft"]
            raw = " ".join(haystacks.get(f, "") for f in fields)
            text, squashed = _normalise(raw), _squash(raw)
            for v in values:
                if v and (_normalise(v) in text or (_squash(v) and _squash(v) in squashed)):
                    acc.failed.append(f"escalation:{ttype}:{v}")
                    hit = True
    return hit


def _output_valid(ctx: ReleaseContext, acc: _Accumulator) -> bool:
    """Validate the generated draft before release. Failure routes to review.

    - the draft must be non-empty substantive text;
    - no forbidden promise (representation / guaranteed outcome);
    - any quoted fee is one of the firm's confirmed fees (no invented fee);
    - every cited source/fact ID must resolve to something the agent was given.
    """
    ok = _structurally_valid(ctx, acc)
    lowered = _normalise(ctx.draft_text or "")
    for pat in _FORBIDDEN_OUTPUT_PATTERNS:
        if re.search(pat, lowered):
            acc.failed.append("output_forbidden_promise")
            ok = False
            break
    if _unconfirmed_fee(ctx):
        acc.failed.append("output_unconfirmed_fee")
        ok = False
    return ok


def _structurally_valid(ctx: ReleaseContext, acc: _Accumulator) -> bool:
    ok = True
    if not (ctx.draft_text or "").strip():
        acc.failed.append("output_empty")
        ok = False
    unresolved = [c for c in ctx.cited_ids if c not in ctx.available_ids]
    if unresolved:
        acc.failed.append("output_unresolved_citation")
        ok = False
    return ok


def output_failures(ctx: ReleaseContext) -> tuple[str, ...]:
    """Content invariants of AI-prepared text. They also apply when a person
    approves an agent's draft in exact review, regardless of action mode."""
    acc = _Accumulator()
    _output_valid(ctx, acc)
    return tuple(acc.failed)


# Plain words for a refused send, shown to the firm member who tried to send it.
CHECK_MESSAGES = {
    "output_unconfirmed_fee": (
        "This reply states a fee that isn't one of the fees in your published services. "
        "Use the fee exactly as published, or remove the amount."
    ),
    "output_forbidden_promise": (
        "This reply promises to act for the person or promises an outcome. "
        "Edit it before sending."
    ),
    "output_unresolved_citation": (
        "This reply refers to a source the agent wasn't given. "
        "Remove that reference before sending."
    ),
    "output_empty": "Write a reply before sending.",
}


def check_message(failures: tuple[str, ...]) -> str:
    """One plain sentence for the first failed content check."""
    for code in failures:
        if code in CHECK_MESSAGES:
            return CHECK_MESSAGES[code]
    return "This reply can't be sent as written. Edit it and try again."


def human_output_failures(ctx: ReleaseContext) -> tuple[str, ...]:
    """Checks for text a firm member wrote themselves. The promise and fee
    backstops guard against an AI agent inventing commitments; a professional's
    own words are their own, so only the structural checks apply (non-empty, and
    no citation to a source the agent was never given)."""
    acc = _Accumulator()
    _structurally_valid(ctx, acc)
    return tuple(acc.failed)


def evaluate(
    config: AgentConfiguration,
    ctx: ReleaseContext,
    *,
    autonomous_release_enabled: bool,
    boundary: BoundaryResult | None = None,
    admission: Any = None,
) -> GateDecision:
    """Decide the release path for one request/draft. Pure function: no I/O, no
    model, no timeouts. The caller supplies the activation flag from config."""
    acc = _Accumulator()
    mode = resolve_mode(config, ctx.request_type)

    # 1. Prohibited always wins, before anything else.
    if mode == PROHIBITED:
        return GateDecision(DECLINE, mode, ("prohibited",), ("prohibited",))

    # prepare_only and human_required both go to exact human review: the agent
    # prepares, a person approves (or edits) before anything is sent. Neither
    # releases automatically.
    if mode in (PREPARE_ONLY, HUMAN_REQUIRED):
        return GateDecision(
            ROUTE_TO_REVIEW,
            mode,
            (f"mode:{mode}",),
            boundary.failed_checks
            if boundary is not None and not boundary.conclusive_service_info
            else (),
            boundary=boundary,
        )

    # From here mode == automatic. Every further check must pass, else review.
    # 2. Activation flag. Default OFF -> substantive answers go to review.
    if not autonomous_release_enabled:
        acc.reasons.append("autonomous_release_disabled")
        return GateDecision(
            ROUTE_TO_REVIEW, mode, ("autonomous_release_disabled",),
            ("activation_flag",),
        )

    passed = True
    expected_req_hash = hash_request(ctx.request_type, ctx.request_text)
    expected_out_hash = hash_output(ctx.draft_text)

    # 3. Separately versioned request/exact-output boundary check (task 14.3).
    if boundary is None:
        boundary = validate_boundary(
            config,
            request_type=ctx.request_type,
            request_text=ctx.request_text,
            draft_text=ctx.draft_text,
        )
    else:
        if boundary.request_hash != expected_req_hash or boundary.output_hash != expected_out_hash:
            acc.failed.append(CHECK_VALIDATOR_HASH)
            if boundary.request_hash != expected_req_hash:
                acc.failed.append(CHECK_REQUEST_BOUNDARY)
            if boundary.output_hash != expected_out_hash:
                acc.failed.append(CHECK_OUTPUT_BOUNDARY)
            passed = False

    # 3b. Substantive category admission & Professional-owner policy narrowing (task 7.2).
    admission_binding: dict[str, Any] | None = (
        admission.authority_binding() if admission is not None else None
    )
    if admission is not None:
        # Policy-free Service-information-only configs can never carry a legal-research finding.
        if not config.policy_revision and is_service_info_only_config(config):
            acc.failed.append(CHECK_OWNER_POLICY_MISSING)
            acc.reasons.append("service_info_only_cannot_admit_substantive_finding")
            passed = False
        if (admission.request_hash != expected_req_hash
                or admission.output_hash != expected_out_hash):
            acc.failed.append(CHECK_VALIDATOR_HASH)
            acc.reasons.append("admission_output_hash_mismatch")
            passed = False
        if not admission.admitted:
            for check in admission.failed_checks:
                if check not in acc.failed:
                    acc.failed.append(check)
            for reason in admission.reasons:
                if reason not in acc.reasons:
                    acc.reasons.append(reason)
            passed = False
        elif boundary.classification == "unknown":
            acc.failed.append(CHECK_OUTPUT_BOUNDARY)
            passed = False
    elif not boundary.conclusive_service_info:
        for check in boundary.failed_checks:
            if check not in acc.failed:
                acc.failed.append(check)
        if not config.policy_revision and not is_service_info_only_config(config):
            acc.failed.append(CHECK_OWNER_POLICY_MISSING)
        passed = False

    # 4. Scope (jurisdiction + practice area + listed type already resolved).
    if not _in_scope(config, ctx, acc, boundary=boundary):
        passed = False
    # 5. Escalation triggers against request and draft.
    if _escalation_hits(config, ctx, acc):
        passed = False
    # 6. Output validation.
    if not _output_valid(ctx, acc):
        passed = False

    if not passed:
        return GateDecision(
            ROUTE_TO_REVIEW, mode, tuple(acc.reasons) or ("gate_failed",),
            tuple(dict.fromkeys(acc.failed)), boundary=boundary,
            admission_binding=admission_binding,
        )
    return GateDecision(
        RELEASE_AUTOMATIC, mode, ("all_checks_passed",), (),
        boundary=boundary, admission_binding=admission_binding,
    )


# --- Citation extraction ----------------------------------------------------

_CITE_RE = re.compile(r"\[\[(?:src|fact):([A-Za-z0-9_\-]+)\]\]")


def extract_cited_ids(text: str) -> tuple[str, ...]:
    """Pull structured citation IDs from generated text. The agent is instructed
    to cite as [[src:ID]] / [[fact:ID]]; anything matching that shape is checked
    against the IDs the agent was actually given."""
    return tuple(_CITE_RE.findall(text or ""))
