"""Private refund evidence and merchant rules."""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_evidence"
down_revision: str | Sequence[str] | None = "0005_phase7_notifications_rls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _quote_ident(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def upgrade() -> None:

    for name in ("require_photo", "require_video"):
        op.add_column(
            "refund_policies",
            sa.Column(name, sa.Boolean(), server_default=sa.false(), nullable=False),
        )
    op.create_table(
        "refund_evidence_files",
        sa.Column("id", postgresql.UUID(), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(), nullable=False),
        sa.Column("request_id", postgresql.UUID(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("content_type", sa.String(40), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "request_id"],
            ["refund_requests.tenant_id", "refund_requests.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("tenant_id", "id"),
        sa.UniqueConstraint("tenant_id", "request_id", "digest", name="uq_evidence_request_digest"),
    )
    op.create_index("ix_refund_evidence_files_tenant_id", "refund_evidence_files", ["tenant_id"])
    app_user = os.environ.get("POSTGRES_APP_USER", "refundos_app")
    app_user_ident = _quote_ident(app_user)

    rls_tables = ("refund_evidence_files",)
    op.execute(f"GRANT SELECT, INSERT ON {', '.join(rls_tables)} TO {app_user_ident};")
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


def downgrade() -> None:
    op.drop_table("refund_evidence_files")
    for name in ("require_photo", "require_video"):
        op.drop_column("refund_policies", name)
