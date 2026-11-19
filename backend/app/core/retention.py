"""Canonical retention-class registry and disclosure policy
(operations task 13.1 / Requirement 29; conflict C12).

This is the single retention-class registry referenced by `matters-and-memory`,
`private-documents`, `screening-and-consultation`, `professional-presence` and
`operations`. No fixed keep duration is invented before owner and counsel
approval (Requirement 29.2); every class is marked provisional until approved.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

PROVISIONAL_STATUS = "provisional_pending_owner_and_counsel_approval"
PROVISIONAL_KEEP_PERIOD = "provisional: pending owner and counsel approval"
POLICY_REFERENCE = "platform_current_matter_v1"


@dataclass(frozen=True)
class RetentionClass:
    key: str
    label: str
    keep_period: str
    deletion_trigger: str
    exception: str
    applies_to: tuple[str, ...]
    approval_status: str = PROVISIONAL_STATUS
    automated_purge_enabled: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "keep_period": self.keep_period,
            "deletion_trigger": self.deletion_trigger,
            "exception": self.exception,
            "applies_to": list(self.applies_to),
            "approval_status": self.approval_status,
            "automated_purge_enabled": self.automated_purge_enabled,
        }


RETENTION_CLASSES: tuple[RetentionClass, ...] = (
    RetentionClass(
        key="abandoned_drafts",
        label="Abandoned drafts",
        keep_period=PROVISIONAL_KEEP_PERIOD,
        deletion_trigger="Client deletion or approved expiry after inactivity",
        exception="None unless converted into a submitted inquiry or active matter",
        applies_to=("matters", "personal"),
    ),
    RetentionClass(
        key="submitted_inquiries",
        label="Submitted inquiries and matters",
        keep_period=PROVISIONAL_KEEP_PERIOD,
        deletion_trigger="Client whole-matter deletion request or approved retention expiry",
        exception=(
            "Content-free deletion tombstone and professional-side legal/regulatory "
            "retention obligations where already disclosed"
        ),
        applies_to=("matters", "screening"),
    ),
    RetentionClass(
        key="documents_and_extractions",
        label="Private documents and extractions",
        keep_period=PROVISIONAL_KEEP_PERIOD,
        deletion_trigger=(
            "Client document deletion or whole-matter deletion; every stored generation "
            "purged after commit and retried on reconcile sweep"
        ),
        exception=(
            "Bucket 7-day soft-delete window and database backups until backup expiry; "
            "no bucket lifecycle purge rule added before owner approval"
        ),
        applies_to=("documents", "matters"),
    ),
    RetentionClass(
        key="consent_and_authority_receipts",
        label="Consent, mandate and authority receipts",
        keep_period=PROVISIONAL_KEEP_PERIOD,
        deletion_trigger="Approved retention expiry after matter/mandate closure",
        exception=(
            "Retained as content-free audit proof of grant, refusal or revocation "
            "under legal/compliance requirements"
        ),
        applies_to=("screening", "matters", "operations"),
    ),
    RetentionClass(
        key="audit_and_operational_logs",
        label="Audit and operational logs",
        keep_period=PROVISIONAL_KEEP_PERIOD,
        deletion_trigger="Log-sink retention expiry under approved operations policy",
        exception=(
            "Content-free operational and operator-action records retained for "
            "security, incident response and regulatory audit"
        ),
        applies_to=("operations", "presence"),
    ),
    RetentionClass(
        key="professional_records",
        label="Professional profiles, configurations and review records",
        keep_period=PROVISIONAL_KEEP_PERIOD,
        deletion_trigger="Profile/practice closure after approved retention period",
        exception=(
            "Regulatory, indemnity and professional-conduct retention obligations "
            "for verified practitioners and firms"
        ),
        applies_to=("presence", "builder", "runtime"),
    ),
    RetentionClass(
        key="matter_work_memory",
        label="Matter work memory and confirmed facts",
        keep_period=PROVISIONAL_KEEP_PERIOD,
        deletion_trigger="Client forgetting request, correction supersession or matter deletion",
        exception=(
            "Content-free tombstone retained to prevent stale-worker resurrection; "
            "backup window applies until backup expiry"
        ),
        applies_to=("matters", "personal"),
    ),
    RetentionClass(
        key="backups",
        label="Database backups and object-storage soft-delete windows",
        keep_period=PROVISIONAL_KEEP_PERIOD,
        deletion_trigger="Automated rolling expiry of Cloud SQL backups and GCS soft-delete",
        exception=(
            "Deleted active records remain in encrypted backups until the backup "
            "window expires; restore verification required before claiming verified"
        ),
        applies_to=("operations", "documents", "matters"),
    ),
)

_BY_KEY: dict[str, RetentionClass] = {rc.key: rc for rc in RETENTION_CLASSES}

BACKUP_WINDOWS: dict[str, Any] = {
    "cloud_sql_backup_retention": "provisional: Cloud SQL automated backup window",
    "gcs_soft_delete_days": 7,
    "gcs_noncurrent_versions": (
        "purged by generation number on document deletion; no unapproved lifecycle rule"
    ),
    "restore_verified": False,
}


def get_retention_class(key: str) -> RetentionClass:
    if key not in _BY_KEY:
        raise KeyError(f"unknown retention class: {key}")
    return _BY_KEY[key]


def retention_classes_for(feature: str) -> tuple[RetentionClass, ...]:
    return tuple(rc for rc in RETENTION_CLASSES if feature in rc.applies_to)


def disclose_retention_summary() -> dict[str, Any]:
    return {
        "policy_reference": POLICY_REFERENCE,
        "approval_status": PROVISIONAL_STATUS,
        "classes": [rc.as_dict() for rc in RETENTION_CLASSES],
        "backup_windows": dict(BACKUP_WINDOWS),
    }
