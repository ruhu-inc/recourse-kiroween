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
     carries no forbidden promise (representation / guaranteed outcome / invented
     fee), and every cited source/fact ID resolves to an input the agent was
     actually given. A validation failure routes to review, never automatic
     release. (The configuration contract has no separate advisory-scope field,
     so no advisory-scope presence check is performed here.)

`prohibited` always wins and is decided before any of the above. Restrictions
apply immediately: a disabled flag or a prohibited mode cannot be overridden by a
timeout, a confidence score or any model instruction.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from app.models.professional import AgentConfiguration

AUTOMATIC = "automatic"
PREPARE_ONLY = "prepare_only"
HUMAN_REQUIRED = "human_required"
PROHIBITED = "prohibited"

# Gate decisions.
RELEASE_AUTOMATIC = "release_automatic"
ROUTE_TO_REVIEW = "route_to_review"
# prepare_only: keep a private draft for the owning professional. It is never
# transmitted, so it opens no review and has no approve/send path (docs/09).
PREPARE_PRIVATE = "prepare_private"
DECLINE = "decline"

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
    r"\bflat fee\b",
    r"\b(?:fee|fees|charge|charges|retainer|rate|rates|cost|costs|price)\b"
    r"[^.\n]{0,60}?[$£€₦¥]\s?\d",
    r"\b(?:fee|fees|charge|charges|retainer|rate|rates|cost|costs|price)\b"
    r"[^.\n]{0,60}?\d[\d,.]*\s?(?:usd|gbp|eur|ngn|dollars|pounds|euros|naira)\b",
)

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


@dataclass(frozen=True)
class GateDecision:
    decision: str                 # release_automatic | route_to_review | decline
    mode: str                     # the resolved action mode
    reasons: tuple[str, ...] = ()  # machine-readable reason codes (audit)
    failed_checks: tuple[str, ...] = ()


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


def _in_scope(config: AgentConfiguration, ctx: ReleaseContext, acc: _Accumulator) -> bool:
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
    if ctx.practice_area is not None and allowed_p and ctx.practice_area not in allowed_p:
        acc.failed.append("scope_practice_area")
        ok = False
    if ctx.practice_area is None and allowed_p:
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
    - no forbidden promise (representation / guaranteed outcome / invented fee);
    - every cited source/fact ID must resolve to something the agent was given.
    """
    ok = True
    if not (ctx.draft_text or "").strip():
        acc.failed.append("output_empty")
        ok = False
    lowered = _normalise(ctx.draft_text or "")
    for pat in _FORBIDDEN_OUTPUT_PATTERNS:
        if re.search(pat, lowered):
            acc.failed.append("output_forbidden_promise")
            ok = False
            break
    unresolved = [c for c in ctx.cited_ids if c not in ctx.available_ids]
    if unresolved:
        acc.failed.append("output_unresolved_citation")
        ok = False
    return ok


def output_failures(ctx: ReleaseContext) -> tuple[str, ...]:
    """Content invariants also apply to exact human review, regardless of action mode."""
    acc = _Accumulator()
    _output_valid(ctx, acc)
    return tuple(acc.failed)


def evaluate(
    config: AgentConfiguration,
    ctx: ReleaseContext,
    *,
    autonomous_release_enabled: bool,
) -> GateDecision:
    """Decide the release path for one request/draft. Pure function: no I/O, no
    model, no timeouts. The caller supplies the activation flag from config."""
    acc = _Accumulator()
    mode = resolve_mode(config, ctx.request_type)

    # 1. Prohibited always wins, before anything else.
    if mode == PROHIBITED:
        return GateDecision(DECLINE, mode, ("prohibited",), ("prohibited",))

    # prepare_only keeps a private draft; human_required goes to exact review.
    # Neither releases automatically.
    if mode == PREPARE_ONLY:
        return GateDecision(PREPARE_PRIVATE, mode, (f"mode:{mode}",), ())
    if mode == HUMAN_REQUIRED:
        return GateDecision(ROUTE_TO_REVIEW, mode, (f"mode:{mode}",), ())

    # From here mode == automatic. Every further check must pass, else review.
    # 2. Activation flag. Default OFF -> substantive answers go to review.
    if not autonomous_release_enabled:
        acc.reasons.append("autonomous_release_disabled")
        return GateDecision(
            ROUTE_TO_REVIEW, mode, ("autonomous_release_disabled",),
            ("activation_flag",),
        )

    passed = True
    # 3. Scope (jurisdiction + practice area + listed type already resolved).
    if not _in_scope(config, ctx, acc):
        passed = False
    # 4. Escalation triggers against request and draft.
    if _escalation_hits(config, ctx, acc):
        passed = False
    # 5. Output validation.
    if not _output_valid(ctx, acc):
        passed = False

    if not passed:
        return GateDecision(
            ROUTE_TO_REVIEW, mode, tuple(acc.reasons) or ("gate_failed",),
            tuple(acc.failed),
        )
    return GateDecision(RELEASE_AUTOMATIC, mode, ("all_checks_passed",), ())


# --- Citation extraction ----------------------------------------------------

_CITE_RE = re.compile(r"\[\[(?:src|fact):([A-Za-z0-9_\-]+)\]\]")


def extract_cited_ids(text: str) -> tuple[str, ...]:
    """Pull structured citation IDs from generated text. The agent is instructed
    to cite as [[src:ID]] / [[fact:ID]]; anything matching that shape is checked
    against the IDs the agent was actually given."""
    return tuple(_CITE_RE.findall(text or ""))
