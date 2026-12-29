"""Phase 3 refund domain tables, RLS, default policy seeding, and auto-creation.

Revision ID: 0004_phase3_refund_domain_rls
Revises: 0003_phase2_commerce_rls
Create Date: 2026-12-14 03:00:00.000000
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_phase3_refund_domain_rls"
down_revision: str | Sequence[str] | None = "0003_phase2_commerce_rls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _quote_ident(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_order_items_tenant_id_id",
        "order_items",
        ["tenant_id", "id"],
    )
    op.create_unique_constraint(
        "uq_payment_attempts_tenant_id_id",
        "payment_attempts",
        ["tenant_id", "id"],
    )

    op.create_table(
        "refund_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "auto_refund_threshold_minor",
            sa.Integer(),
            server_default=sa.text("500000"),
            nullable=False,
        ),
        sa.Column(
            "return_window_days",
            sa.Integer(),
            server_default=sa.text("30"),
            nullable=False,
        ),
        sa.Column("require_evidence_above_minor", sa.Integer(), nullable=True),
        sa.Column(
            "refund_tax_proportionally",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "refund_shipping",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "allow_partial_refunds",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "max_prior_refund_ratio_pct",
            sa.Integer(),
            server_default=sa.text("80"),
            nullable=False,
        ),
        sa.Column(
            "restricted_product_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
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
        sa.CheckConstraint(
            "auto_refund_threshold_minor >= 0",
            name=op.f("ck_refund_policies_non_negative_threshold"),
        ),
        sa.CheckConstraint(
            "return_window_days >= 0",
            name=op.f("ck_refund_policies_non_negative_window"),
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_refund_policies_positive_version")),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_refund_policies_created_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_refund_policies_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refund_policies")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_refund_policies_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "version", name="uq_refund_policies_tenant_id_version"),
    )
    op.create_index(
        op.f("ix_refund_policies_tenant_id"),
        "refund_policies",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_refund_policies_single_active",
        "refund_policies",
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text("is_active = true"),
    )

    op.create_table(
        "return_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="requested", nullable=False),
        sa.Column(
            "evidence_urls",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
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
        sa.CheckConstraint(
            "status IN ('requested', 'approved', 'rejected', 'cancelled')",
            name=op.f("ck_return_requests_valid_status"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "customer_id"],
            ["customers.tenant_id", "customers.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "order_id"],
            ["orders.tenant_id", "orders.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_return_requests_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_return_requests")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_return_requests_tenant_id_id"),
    )
    op.create_index(
        op.f("ix_return_requests_customer_id"),
        "return_requests",
        ["customer_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_return_requests_order_id"),
        "return_requests",
        ["order_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_return_requests_tenant_id"),
        "return_requests",
        ["tenant_id"],
        unique=False,
    )

    op.create_table(
        "return_request_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("return_request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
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
        sa.CheckConstraint("quantity > 0", name=op.f("ck_return_request_items_positive_quantity")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "order_item_id"],
            ["order_items.tenant_id", "order_items.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "return_request_id"],
            ["return_requests.tenant_id", "return_requests.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_return_request_items_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_return_request_items")),
        sa.UniqueConstraint(
            "tenant_id",
            "return_request_id",
            "order_item_id",
            name="uq_return_request_items_tenant_ret_item",
        ),
    )
    op.create_index(
        op.f("ix_return_request_items_order_item_id"),
        "return_request_items",
        ["order_item_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_return_request_items_return_request_id"),
        "return_request_items",
        ["return_request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_return_request_items_tenant_id"),
        "return_request_items",
        ["tenant_id"],
        unique=False,
    )

    op.create_table(
        "refund_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("return_request_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("requested_amount_minor", sa.Integer(), nullable=True),
        sa.Column("approved_amount_minor", sa.Integer(), nullable=True),
        sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "evidence",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), server_default="submitted", nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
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
        sa.CheckConstraint(
            "char_length(currency) = 3",
            name=op.f("ck_refund_requests_valid_currency"),
        ),
        sa.CheckConstraint(
            "status IN ("
            "'submitted', 'needs_information', 'awaiting_human_approval', "
            "'risk_review', 'approved', 'rejected', 'cancelled', "
            "'processing', 'succeeded', 'failed', 'reconciliation_required'"
            ")",
            name=op.f("ck_refund_requests_valid_status"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "customer_id"],
            ["customers.tenant_id", "customers.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "order_id"],
            ["orders.tenant_id", "orders.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "policy_id"],
            ["refund_policies.tenant_id", "refund_policies.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "return_request_id"],
            ["return_requests.tenant_id", "return_requests.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_refund_requests_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refund_requests")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_refund_requests_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_refund_requests_tenant_id_idempotency_key",
        ),
    )
    op.create_index(
        op.f("ix_refund_requests_customer_id"),
        "refund_requests",
        ["customer_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refund_requests_order_id"),
        "refund_requests",
        ["order_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refund_requests_return_request_id"),
        "refund_requests",
        ["return_request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refund_requests_tenant_id"),
        "refund_requests",
        ["tenant_id"],
        unique=False,
    )

    op.create_table(
        "refund_decision_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("refund_request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("eligible", sa.Boolean(), nullable=False),
        sa.Column("calculated_amount_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("requires_human_approval", sa.Boolean(), nullable=False),
        sa.Column("risk_score", sa.Integer(), nullable=False),
        sa.Column(
            "risk_signals",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "reasons",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "rule_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "evaluation_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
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
        sa.ForeignKeyConstraint(
            ["tenant_id", "policy_id"],
            ["refund_policies.tenant_id", "refund_policies.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "refund_request_id"],
            ["refund_requests.tenant_id", "refund_requests.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_refund_decision_records_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refund_decision_records")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_refund_decision_records_tenant_id_id"),
    )
    op.create_index(
        op.f("ix_refund_decision_records_refund_request_id"),
        "refund_decision_records",
        ["refund_request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refund_decision_records_tenant_id"),
        "refund_decision_records",
        ["tenant_id"],
        unique=False,
    )

    op.create_table(
        "refund_approvals",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("refund_request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reviewer_membership_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reviewer_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.CheckConstraint(
            "decision IN ('approved', 'rejected')",
            name=op.f("ck_refund_approvals_valid_decision"),
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_user_id"],
            ["users.id"],
            name=op.f("fk_refund_approvals_reviewer_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "refund_request_id"],
            ["refund_requests.tenant_id", "refund_requests.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "reviewer_membership_id"],
            ["tenant_memberships.tenant_id", "tenant_memberships.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_refund_approvals_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refund_approvals")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_refund_approvals_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "refund_request_id",
            name="uq_refund_approvals_tenant_request",
        ),
    )
    op.create_index(
        op.f("ix_refund_approvals_refund_request_id"),
        "refund_approvals",
        ["refund_request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refund_approvals_reviewer_membership_id"),
        "refund_approvals",
        ["reviewer_membership_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refund_approvals_tenant_id"),
        "refund_approvals",
        ["tenant_id"],
        unique=False,
    )

    op.create_table(
        "refund_authorizations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("refund_request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("payment_attempt_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("authorized_amount_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("approval_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=32), server_default="active", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "authorized_amount_minor > 0",
            name=op.f("ck_refund_authorizations_positive_amount"),
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3",
            name=op.f("ck_refund_authorizations_valid_currency"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'consumed', 'expired', 'revoked')",
            name=op.f("ck_refund_authorizations_valid_status"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "approval_id"],
            ["refund_approvals.tenant_id", "refund_approvals.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "payment_attempt_id"],
            ["payment_attempts.tenant_id", "payment_attempts.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "refund_request_id"],
            ["refund_requests.tenant_id", "refund_requests.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_refund_authorizations_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refund_authorizations")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_refund_authorizations_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "refund_request_id",
            name="uq_refund_authorizations_tenant_request",
        ),
    )
    op.create_index(
        op.f("ix_refund_authorizations_payment_attempt_id"),
        "refund_authorizations",
        ["payment_attempt_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refund_authorizations_refund_request_id"),
        "refund_authorizations",
        ["refund_request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refund_authorizations_tenant_id"),
        "refund_authorizations",
        ["tenant_id"],
        unique=False,
    )

    op.create_table(
        "refund_executions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("refund_request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("authorization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("payment_attempt_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("provider_refund_id", sa.String(length=128), nullable=True),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "reconciliation_status",
            sa.String(length=32),
            server_default="not_needed",
            nullable=False,
        ),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
        sa.Column("last_error_detail", sa.Text(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "amount_minor > 0",
            name=op.f("ck_refund_executions_positive_amount"),
        ),
        sa.CheckConstraint(
            "reconciliation_status IN ('not_needed', 'pending', 'reconciled', 'discrepancy')",
            name=op.f("ck_refund_executions_valid_reconciliation_status"),
        ),
        sa.CheckConstraint(
            "status IN ('submitted', 'processing', 'succeeded', "
            "'failed', 'reconciliation_required')",
            name=op.f("ck_refund_executions_valid_status"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "authorization_id"],
            ["refund_authorizations.tenant_id", "refund_authorizations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "payment_attempt_id"],
            ["payment_attempts.tenant_id", "payment_attempts.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "refund_request_id"],
            ["refund_requests.tenant_id", "refund_requests.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_refund_executions_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refund_executions")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_refund_executions_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_refund_executions_tenant_id_idempotency_key",
        ),
    )
    op.create_index(
        op.f("ix_refund_executions_authorization_id"),
        "refund_executions",
        ["authorization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refund_executions_payment_attempt_id"),
        "refund_executions",
        ["payment_attempt_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refund_executions_provider_refund_id"),
        "refund_executions",
        ["provider_refund_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refund_executions_refund_request_id"),
        "refund_executions",
        ["refund_request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refund_executions_tenant_id"),
        "refund_executions",
        ["tenant_id"],
        unique=False,
    )

    app_user = os.environ.get("POSTGRES_APP_USER", "refundos_app")
    app_user_ident = _quote_ident(app_user)

    rls_tables = (
        "refund_policies",
        "return_requests",
        "return_request_items",
        "refund_requests",
        "refund_decision_records",
        "refund_approvals",
        "refund_authorizations",
        "refund_executions",
    )
    op.execute(
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(rls_tables)} TO {app_user_ident};"
    )

    for tbl in rls_tables:
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation_{tbl} ON {tbl}
                USING (
                    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                )
                WITH CHECK (
                    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                );
            """
        )

    # Seed default active v1 RefundPolicy (INR 5,000 = 500000 paise) for existing tenants
    op.execute(
        """
        INSERT INTO refund_policies (
            id, tenant_id, version, is_active, auto_refund_threshold_minor,
            return_window_days, refund_tax_proportionally, refund_shipping,
            allow_partial_refunds, max_prior_refund_ratio_pct, restricted_product_ids
        )
        SELECT
            gen_random_uuid(),
            t.id,
            1,
            true,
            500000,
            30,
            true,
            false,
            true,
            80,
            '[]'::jsonb
        FROM tenants t
        WHERE NOT EXISTS (
            SELECT 1 FROM refund_policies rp WHERE rp.tenant_id = t.id
        );
        """
    )

    # Update create_tenant_with_owner to also auto-create default v1 RefundPolicy
    op.execute(
        """
        CREATE OR REPLACE FUNCTION create_tenant_with_owner(
            p_tenant_id uuid,
            p_name text,
            p_slug text,
            p_owner_user_id uuid,
            p_membership_id uuid
        )
        RETURNS TABLE (
            tenant_id uuid,
            tenant_name text,
            tenant_slug text,
            tenant_status text,
            tenant_created_at timestamptz,
            membership_id uuid,
            membership_role text,
            membership_status text,
            membership_created_at timestamptz
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
        BEGIN
            INSERT INTO tenants (id, name, slug, status, settings)
            VALUES (p_tenant_id, p_name, p_slug, 'active', '{}'::jsonb);

            INSERT INTO tenant_memberships (id, tenant_id, user_id, role, status)
            VALUES (p_membership_id, p_tenant_id, p_owner_user_id, 'owner', 'active');

            INSERT INTO refund_policies (
                id, tenant_id, version, is_active, auto_refund_threshold_minor,
                return_window_days, refund_tax_proportionally, refund_shipping,
                allow_partial_refunds, max_prior_refund_ratio_pct, restricted_product_ids
            )
            VALUES (
                gen_random_uuid(), p_tenant_id, 1, true, 500000,
                30, true, false, true, 80, '[]'::jsonb
            );

            RETURN QUERY
            SELECT
                t.id,
                t.name::text,
                t.slug::text,
                t.status::text,
                t.created_at,
                m.id,
                m.role::text,
                m.status::text,
                m.created_at
            FROM tenants t
            JOIN tenant_memberships m ON m.tenant_id = t.id
            WHERE t.id = p_tenant_id AND m.id = p_membership_id;
        END;
        $$;
        """
    )


def downgrade() -> None:
    app_user = os.environ.get("POSTGRES_APP_USER", "refundos_app")
    app_user_ident = _quote_ident(app_user)

    rls_tables = (
        "refund_executions",
        "refund_authorizations",
        "refund_approvals",
        "refund_decision_records",
        "refund_requests",
        "return_request_items",
        "return_requests",
        "refund_policies",
    )
    for tbl in rls_tables:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{tbl} ON {tbl};")
        op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY;")

    op.execute(f"REVOKE ALL ON {', '.join(rls_tables)} FROM {app_user_ident};")

    for tbl in rls_tables:
        op.drop_table(tbl)

    op.drop_constraint("uq_payment_attempts_tenant_id_id", "payment_attempts", type_="unique")
    op.drop_constraint("uq_order_items_tenant_id_id", "order_items", type_="unique")
