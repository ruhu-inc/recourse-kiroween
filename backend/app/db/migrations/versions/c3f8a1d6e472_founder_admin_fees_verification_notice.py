"""founders get Admin, structured firm fees, verification decision notices

Revision ID: c3f8a1d6e472
Revises: a6c4e2f8b915
Create Date: 2026-12-03 18:00:00.000000

Three decisions from the 2 December manual test:

* Founders of existing firms get the Admin bundle that new firms already give
  their creator (firm_service.ADMIN_PERMISSIONS). Permissions a founder already
  holds beyond it (for example "intake") are kept.
* A firm's agent configuration carries its confirmed fees as structured data
  (`agent_configurations.fees`, a JSON array of {amount, currency, label}).
  Existing configurations get an empty list, which leaves their content hash
  unchanged (services/professional_service.compute_base_content_hash).
* When an operator approves or rejects a practice's verification, the people
  who can publish or manage the team get an in-app notice
  (`verification_decided` on a `verification` object).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'c3f8a1d6e472'
down_revision: str | Sequence[str] | None = 'a6c4e2f8b915'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Fixed here rather than imported, so the migration means the same thing later.
_ADMIN = ("conflict_screen", "connect", "edit", "manage_budget", "manage_team", "publish",
          "review")

_TYPES = ("'screening_requested','screening_updated','exact_consent_requested',"
          "'request_held','review_needed','consultation_update'")
_OBJECTS = ("'matter','task','screening','disclosure_request','review','thread',"
            "'consultation','referral','billing'")


def upgrade() -> None:
    bind = op.get_bind()
    founders = bind.execute(sa.text(
        "SELECT id, permissions FROM memberships WHERE role = 'founder'"
    )).all()
    for member_id, raw in founders:
        have = {p.strip() for p in str(raw or "").split(",") if p.strip()}
        merged = have | set(_ADMIN)
        if merged != have:
            bind.execute(sa.text(
                "UPDATE memberships SET permissions = :p, revision = revision + 1,"
                " updated_at = now() WHERE id = :id"
            ), {"p": ",".join(sorted(merged)), "id": member_id})

    op.add_column('agent_configurations',
                  sa.Column('fees', sa.Text(), server_default='[]', nullable=False))

    op.drop_constraint("ck_in_app_notifications_type", "in_app_notifications", type_="check")
    op.create_check_constraint(
        "ck_in_app_notifications_type", "in_app_notifications",
        f"notification_type IN ({_TYPES},'verification_decided')",
    )
    op.drop_constraint("ck_in_app_notifications_object_type", "in_app_notifications",
                       type_="check")
    op.create_check_constraint(
        "ck_in_app_notifications_object_type", "in_app_notifications",
        f"object_type IN ({_OBJECTS},'verification')",
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM in_app_notifications WHERE notification_type = 'verification_decided'"
        " OR object_type = 'verification'"
    )
    op.drop_constraint("ck_in_app_notifications_object_type", "in_app_notifications",
                       type_="check")
    op.create_check_constraint(
        "ck_in_app_notifications_object_type", "in_app_notifications",
        f"object_type IN ({_OBJECTS})",
    )
    op.drop_constraint("ck_in_app_notifications_type", "in_app_notifications", type_="check")
    op.create_check_constraint(
        "ck_in_app_notifications_type", "in_app_notifications",
        f"notification_type IN ({_TYPES})",
    )
    op.drop_column('agent_configurations', 'fees')
    # The founders' Admin permissions are left as they are: which of them a
    # founder held before the upgrade isn't recorded, so removing them could
    # take away permissions that were granted on purpose. Narrow them in Team.
