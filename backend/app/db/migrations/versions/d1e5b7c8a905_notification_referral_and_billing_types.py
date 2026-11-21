"""extend in-app notification object types for referrals and billing

Revision ID: d1e5b7c8a905
Revises: c9f3a6d4e204
Create Date: 2026-11-21 10:50:00.000000

"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d1e5b7c8a905"
down_revision: str | Sequence[str] | None = "c9f3a6d4e204"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Allow 'referral' and 'billing' in in_app_notifications.object_type."""
    op.drop_constraint(
        "ck_in_app_notifications_object_type", "in_app_notifications", type_="check"
    )
    op.create_check_constraint(
        "ck_in_app_notifications_object_type",
        "in_app_notifications",
        "object_type IN ('matter','task','screening','disclosure_request',"
        "'review','thread','consultation','referral','billing')",
    )


def downgrade() -> None:
    """Restore previous in_app_notifications.object_type check constraint."""
    op.execute(
        "DELETE FROM in_app_notifications WHERE object_type IN ('referral', 'billing')"
    )
    op.drop_constraint(
        "ck_in_app_notifications_object_type", "in_app_notifications", type_="check"
    )
    op.create_check_constraint(
        "ck_in_app_notifications_object_type",
        "in_app_notifications",
        "object_type IN ('matter','task','screening','disclosure_request',"
        "'review','thread','consultation')",
    )
