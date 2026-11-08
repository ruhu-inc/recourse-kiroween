"""Version lifecycle: allowed transitions are enforced in code (docs/10 section 3)."""
from __future__ import annotations

UPLOADING = "uploading"
QUARANTINED = "quarantined"
SCANNING = "scanning"
EXTRACTING = "extracting"
NEEDS_CONFIRMATION = "needs_confirmation"
READY = "ready"
PARTIAL = "partial"
REJECTED = "rejected"
FAILED = "failed"

ALLOWED: dict[str, frozenset[str]] = {
    UPLOADING: frozenset({QUARANTINED, REJECTED, FAILED}),
    QUARANTINED: frozenset({SCANNING, REJECTED, FAILED}),
    SCANNING: frozenset({EXTRACTING, REJECTED, FAILED}),
    EXTRACTING: frozenset({NEEDS_CONFIRMATION, READY, PARTIAL, REJECTED, FAILED}),
    NEEDS_CONFIRMATION: frozenset({READY, PARTIAL, REJECTED}),
    READY: frozenset(),
    PARTIAL: frozenset(),
    REJECTED: frozenset(),
    FAILED: frozenset(),
}
ALL_STATES = frozenset(ALLOWED)
# Only these may enter model context.
MODEL_ELIGIBLE = frozenset({READY, PARTIAL})


class IllegalTransition(RuntimeError):
    """The requested lifecycle transition is not allowed."""


def check_transition(current: str, target: str) -> None:
    if current not in ALLOWED or target not in ALLOWED[current]:
        raise IllegalTransition(f"{current} -> {target} is not allowed")
