"""legal agents m8 core tables and draft task-type catalogue seed

Revision ID: e8a2c4f1b703
Revises: a9c4e7f2b801
Create Date: 2026-11-21 04:50:00.000000

"""
from collections.abc import Sequence
import hashlib
import json

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e8a2c4f1b703"
down_revision: str | Sequence[str] | None = "a9c4e7f2b801"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _default_component_hash() -> str:
    payload = {
        "extraction_version": "extractor-v1",
        "model_version": "legal-model-v1",
        "orchestration_version": "orchestrator-v1",
        "prompts_version": "prompts-v1",
        "retrieval_version": "retrieval-v1",
        "validators_version": "validators-v1",
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def upgrade() -> None:
    """Create legal agent M8 core tables and seed draft capability & task types."""
    op.create_table(
        "legal_agent_capability_versions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("version_key", sa.String(length=64), nullable=False),
        sa.Column("supplier", sa.String(length=32), nullable=False),
        sa.Column("model_version", sa.String(length=128), nullable=False),
        sa.Column("prompts_version", sa.String(length=128), nullable=False),
        sa.Column("validators_version", sa.String(length=128), nullable=False),
        sa.Column("retrieval_version", sa.String(length=128), nullable=False),
        sa.Column("extraction_version", sa.String(length=128), nullable=False),
        sa.Column("orchestration_version", sa.String(length=128), nullable=False),
        sa.Column("component_hash", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column(
            "evaluation_evidence_refs",
            postgresql.JSONB,
            server_default="[]",
            nullable=False,
        ),
        sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("suspended_by_subject", sa.String(length=255), nullable=True),
        sa.Column("suspension_reason", sa.Text(), nullable=True),
        sa.CheckConstraint("supplier = 'platform'", name="ck_legal_cap_platform_supplier"),
        sa.CheckConstraint(
            "state IN ('draft','evaluated','enabled','suspended')",
            name="ck_legal_cap_state",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version_key"),
    )
    op.create_index(
        "ix_legal_agent_capability_versions_component_hash",
        "legal_agent_capability_versions",
        ["component_hash"],
    )

    op.create_table(
        "legal_task_type_versions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("task_type", sa.String(length=64), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("capability_version_id", sa.String(length=32), nullable=True),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column(
            "enabled_scopes",
            postgresql.JSONB,
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "required_inputs",
            postgresql.JSONB,
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "allowed_tools",
            postgresql.JSONB,
            server_default="[]",
            nullable=False,
        ),
        sa.Column("output_schema", sa.String(length=128), nullable=False),
        sa.Column(
            "validators",
            postgresql.JSONB,
            server_default="[]",
            nullable=False,
        ),
        sa.Column("default_max_tokens", sa.BigInteger(), nullable=False),
        sa.Column("max_tokens_ceiling", sa.BigInteger(), nullable=False),
        sa.Column("default_max_cost_usd_nanos", sa.BigInteger(), nullable=False),
        sa.Column("max_cost_usd_nanos_ceiling", sa.BigInteger(), nullable=False),
        sa.Column("default_max_clarification_rounds", sa.Integer(), nullable=False),
        sa.Column("max_clarification_rounds_ceiling", sa.Integer(), nullable=False),
        sa.Column("evaluation_suite_ref", sa.String(length=128), nullable=True),
        sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("suspended_by_subject", sa.String(length=255), nullable=True),
        sa.Column("suspension_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "state IN ('draft','evaluated','enabled','suspended')",
            name="ck_legal_task_type_state",
        ),
        sa.ForeignKeyConstraint(
            ["capability_version_id"], ["legal_agent_capability_versions.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_type", "version", name="uq_legal_task_type_version"),
    )
    op.create_index(
        "ix_legal_task_type_versions_task_type",
        "legal_task_type_versions",
        ["task_type"],
    )

    op.create_table(
        "legal_agent_instances",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("agent_id", sa.String(length=32), nullable=False),
        sa.Column("agent_type", sa.String(length=16), nullable=False),
        sa.Column("owner_principal_id", sa.String(length=96), nullable=False),
        sa.Column("owner_user_id", sa.String(length=32), nullable=True),
        sa.Column("owner_org_id", sa.String(length=32), nullable=True),
        sa.Column("profile_id", sa.String(length=32), nullable=False),
        sa.Column("professional_agent_id", sa.String(length=32), nullable=False),
        sa.Column("task_type", sa.String(length=64), nullable=False),
        sa.Column("capability_version_id", sa.String(length=32), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column("client_attribution", sa.String(length=255), nullable=False),
        sa.Column("inbox_key", sa.String(length=128), nullable=False),
        sa.Column(
            "client_facing_channel",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column(
            "public_discoverable",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column("card_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paused_by_user_id", sa.String(length=32), nullable=True),
        sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("suspended_by_subject", sa.String(length=255), nullable=True),
        sa.Column("suspension_reason", sa.Text(), nullable=True),
        sa.CheckConstraint("agent_type = 'legal'", name="ck_legal_agent_type"),
        sa.CheckConstraint(
            "client_facing_channel = false", name="ck_legal_agent_no_client_channel"
        ),
        sa.CheckConstraint("public_discoverable = false", name="ck_legal_agent_not_public"),
        sa.CheckConstraint(
            "status IN ('active','paused','suspended')",
            name="ck_legal_agent_instance_status",
        ),
        sa.ForeignKeyConstraint(["agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(
            ["capability_version_id"], ["legal_agent_capability_versions.id"]
        ),
        sa.ForeignKeyConstraint(["owner_org_id"], ["organisations.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["paused_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["professional_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["profile_id"], ["lawyer_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("agent_id"),
        sa.UniqueConstraint("inbox_key"),
        sa.UniqueConstraint(
            "owner_principal_id", "task_type", name="uq_legal_agent_owner_task_type"
        ),
    )
    op.create_index(
        "ix_legal_agent_instances_owner_principal_id",
        "legal_agent_instances",
        ["owner_principal_id"],
    )
    op.create_index(
        "ix_legal_agent_instances_owner_user_id",
        "legal_agent_instances",
        ["owner_user_id"],
    )
    op.create_index(
        "ix_legal_agent_instances_owner_org_id",
        "legal_agent_instances",
        ["owner_org_id"],
    )
    op.create_index(
        "ix_legal_agent_instances_profile_id",
        "legal_agent_instances",
        ["profile_id"],
    )
    op.create_index(
        "ix_legal_agent_instances_professional_agent_id",
        "legal_agent_instances",
        ["professional_agent_id"],
    )
    op.create_index(
        "ix_legal_agent_instances_task_type",
        "legal_agent_instances",
        ["task_type"],
    )

    op.create_table(
        "legal_work_orders",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("owner_principal_id", sa.String(length=96), nullable=False),
        sa.Column("instructing_agent_id", sa.String(length=32), nullable=False),
        sa.Column("instructing_user_id", sa.String(length=32), nullable=False),
        sa.Column("legal_agent_instance_id", sa.String(length=32), nullable=False),
        sa.Column("legal_agent_id", sa.String(length=32), nullable=False),
        sa.Column("task_type", sa.String(length=64), nullable=False),
        sa.Column("task_type_version_id", sa.String(length=32), nullable=False),
        sa.Column("capability_version_id", sa.String(length=32), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("instruction", sa.Text(), nullable=False),
        sa.Column("represented_party", sa.String(length=255), nullable=False),
        sa.Column("jurisdiction", sa.String(length=64), nullable=False),
        sa.Column("source_scope", sa.String(length=128), nullable=False),
        sa.Column(
            "relevant_dates",
            postgresql.JSONB,
            server_default="{}",
            nullable=False,
        ),
        sa.Column("desired_output", sa.String(length=128), nullable=False),
        sa.Column(
            "input_scope_refs",
            postgresql.JSONB,
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "resolved_manifest",
            postgresql.JSONB,
            server_default="{}",
            nullable=False,
        ),
        sa.Column("policy_config_id", sa.String(length=32), nullable=False),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("policy_hash", sa.String(length=64), nullable=False),
        sa.Column("screening_id", sa.String(length=32), nullable=False),
        sa.Column("screening_revision", sa.Integer(), nullable=False),
        sa.Column("substantive_consent_id", sa.String(length=32), nullable=False),
        sa.Column("substantive_consent_revision", sa.Integer(), nullable=False),
        sa.Column("mandate_id", sa.String(length=32), nullable=True),
        sa.Column(
            "authority_snapshot",
            postgresql.JSONB,
            server_default="{}",
            nullable=False,
        ),
        sa.Column("authority_hash", sa.String(length=64), nullable=False),
        sa.Column("durable_task_id", sa.String(length=32), nullable=False),
        sa.Column("parent_task_id", sa.String(length=32), nullable=True),
        sa.Column("max_delegation_depth", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_clarification_rounds", sa.Integer(), nullable=False),
        sa.Column("clarification_rounds_used", sa.Integer(), nullable=False),
        sa.Column(
            "clarifications",
            postgresql.JSONB,
            server_default="[]",
            nullable=False,
        ),
        sa.Column("budget_max_tokens", sa.BigInteger(), nullable=False),
        sa.Column("budget_max_cost_usd_nanos", sa.BigInteger(), nullable=False),
        sa.Column("budget_reserved_tokens", sa.BigInteger(), nullable=False),
        sa.Column("budget_reserved_cost_usd_nanos", sa.BigInteger(), nullable=False),
        sa.Column("budget_used_tokens", sa.BigInteger(), nullable=False),
        sa.Column("budget_used_cost_usd_nanos", sa.BigInteger(), nullable=False),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("state_reason", sa.String(length=128), nullable=True),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "late_results",
            postgresql.JSONB,
            server_default="[]",
            nullable=False,
        ),
        sa.CheckConstraint("max_delegation_depth = 0", name="ck_legal_work_order_no_delegation"),
        sa.CheckConstraint(
            "state IN ('proposed','submitted','refused','working','waiting_clarification',"
            "'delivered','returned','cancelled','expired','failed','invalidated')",
            name="ck_legal_work_order_state",
        ),
        sa.ForeignKeyConstraint(
            ["capability_version_id"], ["legal_agent_capability_versions.id"]
        ),
        sa.ForeignKeyConstraint(["durable_task_id"], ["durable_tasks.id"]),
        sa.ForeignKeyConstraint(["instructing_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["instructing_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["legal_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["legal_agent_instance_id"], ["legal_agent_instances.id"]),
        sa.ForeignKeyConstraint(["mandate_id"], ["agent_mandates.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["parent_task_id"], ["durable_tasks.id"]),
        sa.ForeignKeyConstraint(["policy_config_id"], ["agent_configurations.id"]),
        sa.ForeignKeyConstraint(["screening_id"], ["conflict_screenings.id"]),
        sa.ForeignKeyConstraint(["substantive_consent_id"], ["substantive_consents.id"]),
        sa.ForeignKeyConstraint(["task_type_version_id"], ["legal_task_type_versions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("durable_task_id"),
        sa.UniqueConstraint(
            "owner_principal_id", "idempotency_key", name="uq_legal_work_order_idem"
        ),
    )
    op.create_index(
        "ix_legal_work_orders_owner_principal_id",
        "legal_work_orders",
        ["owner_principal_id"],
    )
    op.create_index(
        "ix_legal_work_orders_legal_agent_instance_id",
        "legal_work_orders",
        ["legal_agent_instance_id"],
    )
    op.create_index("ix_legal_work_orders_matter_id", "legal_work_orders", ["matter_id"])
    op.create_index(
        "ix_legal_work_orders_parent_task_id", "legal_work_orders", ["parent_task_id"]
    )
    op.create_index(
        "ix_legal_work_orders_matter_owner",
        "legal_work_orders",
        ["matter_id", "owner_principal_id"],
    )

    op.create_table(
        "legal_work_order_revisions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("work_order_id", sa.String(length=32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("change_kind", sa.String(length=48), nullable=False),
        sa.Column("actor_user_id", sa.String(length=32), nullable=True),
        sa.Column("actor_agent_id", sa.String(length=32), nullable=True),
        sa.Column(
            "input_scope_refs",
            postgresql.JSONB,
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "resolved_manifest",
            postgresql.JSONB,
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "authority_decision",
            postgresql.JSONB,
            server_default="{}",
            nullable=False,
        ),
        sa.Column("authority_hash", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["actor_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["work_order_id"], ["legal_work_orders.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("work_order_id", "revision", name="uq_legal_work_order_revision"),
    )
    op.create_index(
        "ix_legal_work_order_revisions_work_order_id",
        "legal_work_order_revisions",
        ["work_order_id"],
    )

    op.create_table(
        "legal_work_products",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("work_order_id", sa.String(length=32), nullable=False),
        sa.Column("work_order_revision", sa.Integer(), nullable=False),
        sa.Column("product_version", sa.Integer(), nullable=False),
        sa.Column("owner_principal_id", sa.String(length=96), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("legal_agent_instance_id", sa.String(length=32), nullable=False),
        sa.Column("task_type", sa.String(length=64), nullable=False),
        sa.Column("capability_version_id", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("is_private", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("ai_prepared", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("human_reviewed", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("archived_inert", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "body",
            postgresql.JSONB,
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "evidence",
            postgresql.JSONB,
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "validation_results",
            postgresql.JSONB,
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "limits",
            postgresql.JSONB,
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "unresolved_issues",
            postgresql.JSONB,
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "usage",
            postgresql.JSONB,
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "resolved_input_manifest",
            postgresql.JSONB,
            server_default="{}",
            nullable=False,
        ),
        sa.Column("manifest_hash", sa.String(length=64), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invalidation_reason", sa.String(length=128), nullable=True),
        sa.Column("docx_diff_payload", postgresql.JSONB, nullable=True),
        sa.CheckConstraint("is_private = true", name="ck_legal_work_product_private"),
        sa.CheckConstraint(
            "status IN ('complete','partial','no_supported_result')",
            name="ck_legal_work_product_status",
        ),
        sa.ForeignKeyConstraint(
            ["capability_version_id"], ["legal_agent_capability_versions.id"]
        ),
        sa.ForeignKeyConstraint(["legal_agent_instance_id"], ["legal_agent_instances.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["work_order_id"], ["legal_work_orders.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "work_order_id", "product_version", name="uq_legal_work_product_version"
        ),
    )
    op.create_index(
        "ix_legal_work_products_work_order_id",
        "legal_work_products",
        ["work_order_id"],
    )
    op.create_index(
        "ix_legal_work_products_owner_principal_id",
        "legal_work_products",
        ["owner_principal_id"],
    )
    op.create_index("ix_legal_work_products_matter_id", "legal_work_products", ["matter_id"])
    op.create_index(
        "ix_legal_work_products_matter_owner",
        "legal_work_products",
        ["matter_id", "owner_principal_id"],
    )

    # Seed the default platform capability and all 6 initial task types as DRAFT (never enabled).
    cap_id = "00000000000000000000000000000001"
    cap_table = sa.table(
        "legal_agent_capability_versions",
        sa.column("id", sa.String),
        sa.column("revision", sa.Integer),
        sa.column("version_key", sa.String),
        sa.column("supplier", sa.String),
        sa.column("model_version", sa.String),
        sa.column("prompts_version", sa.String),
        sa.column("validators_version", sa.String),
        sa.column("retrieval_version", sa.String),
        sa.column("extraction_version", sa.String),
        sa.column("orchestration_version", sa.String),
        sa.column("component_hash", sa.String),
        sa.column("state", sa.String),
    )
    op.bulk_insert(
        cap_table,
        [
            {
                "id": cap_id,
                "revision": 1,
                "version_key": "platform-legal-v1",
                "supplier": "platform",
                "model_version": "legal-model-v1",
                "prompts_version": "prompts-v1",
                "validators_version": "validators-v1",
                "retrieval_version": "retrieval-v1",
                "extraction_version": "extractor-v1",
                "orchestration_version": "orchestrator-v1",
                "component_hash": _default_component_hash(),
                "state": "draft",
            }
        ],
    )

    tt_table = sa.table(
        "legal_task_type_versions",
        sa.column("id", sa.String),
        sa.column("revision", sa.Integer),
        sa.column("task_type", sa.String),
        sa.column("version", sa.String),
        sa.column("capability_version_id", sa.String),
        sa.column("state", sa.String),
        sa.column("output_schema", sa.String),
        sa.column("default_max_tokens", sa.BigInteger),
        sa.column("max_tokens_ceiling", sa.BigInteger),
        sa.column("default_max_cost_usd_nanos", sa.BigInteger),
        sa.column("max_cost_usd_nanos_ceiling", sa.BigInteger),
        sa.column("default_max_clarification_rounds", sa.Integer),
        sa.column("max_clarification_rounds_ceiling", sa.Integer),
        sa.column("evaluation_suite_ref", sa.String),
    )
    initial_types = [
        ("00000000000000000000000000000101", "legal_research", "LA-suite-legal-research-v1"),
        ("00000000000000000000000000000102", "contract_review", "LA-suite-contract-review-v1"),
        ("00000000000000000000000000000103", "document_summary", "LA-suite-document-summary-v1"),
        (
            "00000000000000000000000000000104",
            "document_comparison",
            "LA-suite-document-comparison-v1",
        ),
        ("00000000000000000000000000000105", "legal_drafting", "LA-suite-legal-drafting-v1"),
        ("00000000000000000000000000000106", "citation_check", "LA-suite-citation-check-v1"),
    ]
    op.bulk_insert(
        tt_table,
        [
            {
                "id": row_id,
                "revision": 1,
                "task_type": task_type,
                "version": "1",
                "capability_version_id": cap_id,
                "state": "draft",
                "output_schema": "legal-assessment-2",
                "default_max_tokens": 100000,
                "max_tokens_ceiling": 400000,
                "default_max_cost_usd_nanos": 500000000,
                "max_cost_usd_nanos_ceiling": 2000000000,
                "default_max_clarification_rounds": 3,
                "max_clarification_rounds_ceiling": 6,
                "evaluation_suite_ref": suite_ref,
            }
            for row_id, task_type, suite_ref in initial_types
        ],
    )


def downgrade() -> None:
    """Drop legal agent M8 core tables."""
    op.drop_table("legal_work_products")
    op.drop_table("legal_work_order_revisions")
    op.drop_table("legal_work_orders")
    op.drop_table("legal_agent_instances")
    op.drop_table("legal_task_type_versions")
    op.drop_table("legal_agent_capability_versions")
