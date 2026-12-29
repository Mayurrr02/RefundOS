"""Phase 1 multi-tenancy tables, app role, and PostgreSQL RLS.

Revision ID: 0002_phase1_multitenancy_rls
Revises: 0001_initial_baseline
Create Date: 2026-12-14 01:00:00.000000
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_phase1_multitenancy_rls"
down_revision: str | Sequence[str] | None = "0001_initial_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _quote_ident(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def _quote_literal(val: str) -> str:
    return "'" + val.replace("'", "''") + "'"


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default="active",
            nullable=False,
        ),
        sa.Column(
            "settings",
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
        sa.CheckConstraint(
            "status IN ('active', 'suspended', 'disabled')",
            name=op.f("ck_tenants_valid_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tenants")),
    )
    op.create_index(op.f("ix_tenants_slug"), "tenants", ["slug"], unique=True)

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=512), nullable=False),
        sa.Column("full_name", sa.String(length=200), nullable=False),
        sa.Column(
            "is_platform_admin",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)

    op.create_table(
        "tenant_memberships",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default="active",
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
            "role IN ('owner', 'admin', 'refund_reviewer', 'customer')",
            name=op.f("ck_tenant_memberships_valid_role"),
        ),
        sa.CheckConstraint(
            "status IN ('invited', 'active', 'suspended')",
            name=op.f("ck_tenant_memberships_valid_status"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_tenant_memberships_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_tenant_memberships_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tenant_memberships")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_tenant_memberships_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "user_id",
            name="uq_tenant_memberships_tenant_id_user_id",
        ),
    )
    op.create_index(
        op.f("ix_tenant_memberships_tenant_id"),
        "tenant_memberships",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_tenant_memberships_user_id"),
        "tenant_memberships",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_tenant_memberships_single_active_owner",
        "tenant_memberships",
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text("role = 'owner' AND status = 'active'"),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("resource_id", sa.String(length=128), nullable=True),
        sa.Column(
            "details",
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
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_audit_logs_actor_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_audit_logs_tenant_id_tenants"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_logs")),
    )
    op.create_index(op.f("ix_audit_logs_action"), "audit_logs", ["action"], unique=False)
    op.create_index(
        op.f("ix_audit_logs_actor_user_id"),
        "audit_logs",
        ["actor_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_logs_created_at"),
        "audit_logs",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_logs_tenant_id"),
        "audit_logs",
        ["tenant_id"],
        unique=False,
    )

    app_user = os.environ.get("POSTGRES_APP_USER", "refundos_app")
    app_password = os.environ.get("POSTGRES_APP_PASSWORD", "refundos_app_local_dev_password")
    app_user_ident = _quote_ident(app_user)
    app_user_lit = _quote_literal(app_user)
    app_password_lit = _quote_literal(app_password)

    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = {app_user_lit}) THEN
                CREATE ROLE {app_user_ident}
                    WITH NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS LOGIN
                    PASSWORD {app_password_lit};
            ELSE
                ALTER ROLE {app_user_ident}
                    WITH NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS LOGIN
                    PASSWORD {app_password_lit};
            END IF;
        END
        $$;
        """
    )

    op.execute(f"GRANT USAGE ON SCHEMA public TO {app_user_ident};")
    op.execute(
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON tenants, users, tenant_memberships, audit_logs "
        f"TO {app_user_ident};"
    )

    # Strict PostgreSQL Row-Level Security on tenant-scoped tables
    op.execute("ALTER TABLE tenant_memberships ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE tenant_memberships FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY tenant_isolation_tenant_memberships ON tenant_memberships
            USING (
                tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
            )
            WITH CHECK (
                tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
            );
        """
    )

    op.execute("ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE audit_logs FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY tenant_isolation_audit_logs ON audit_logs
            USING (
                tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
            )
            WITH CHECK (
                tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
            );
        """
    )

    # Narrowly scoped SECURITY DEFINER functions for pre-tenant / cross-tenant-self operations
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

    op.execute(
        """
        CREATE OR REPLACE FUNCTION list_user_memberships(p_user_id uuid)
        RETURNS TABLE (
            membership_id uuid,
            tenant_id uuid,
            tenant_name text,
            tenant_slug text,
            tenant_status text,
            role text,
            status text,
            created_at timestamptz
        )
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT
                m.id AS membership_id,
                t.id AS tenant_id,
                t.name::text AS tenant_name,
                t.slug::text AS tenant_slug,
                t.status::text AS tenant_status,
                m.role::text AS role,
                m.status::text AS status,
                m.created_at AS created_at
            FROM tenant_memberships m
            JOIN tenants t ON t.id = m.tenant_id
            WHERE m.user_id = p_user_id
            ORDER BY m.created_at ASC;
        $$;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION get_user_membership_for_tenant(
            p_user_id uuid,
            p_tenant_id uuid
        )
        RETURNS TABLE (
            membership_id uuid,
            tenant_id uuid,
            tenant_name text,
            tenant_slug text,
            tenant_status text,
            role text,
            status text
        )
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            SELECT
                m.id AS membership_id,
                t.id AS tenant_id,
                t.name::text AS tenant_name,
                t.slug::text AS tenant_slug,
                t.status::text AS tenant_status,
                m.role::text AS role,
                m.status::text AS status
            FROM tenant_memberships m
            JOIN tenants t ON t.id = m.tenant_id
            WHERE m.user_id = p_user_id AND m.tenant_id = p_tenant_id
            LIMIT 1;
        $$;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION write_platform_audit_log(
            p_id uuid,
            p_actor_user_id uuid,
            p_action text,
            p_resource_type text,
            p_resource_id text,
            p_details jsonb
        )
        RETURNS void
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            INSERT INTO audit_logs (
                id, tenant_id, actor_user_id, action, resource_type, resource_id, details
            )
            VALUES (
                p_id, NULL, p_actor_user_id, p_action, p_resource_type, p_resource_id, p_details
            );
        $$;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION list_platform_tenants(p_actor_user_id uuid)
        RETURNS TABLE (
            id uuid,
            name text,
            slug text,
            status text,
            created_at timestamptz
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM users
                WHERE users.id = p_actor_user_id
                  AND users.is_platform_admin = true
                  AND users.is_active = true
            ) THEN
                RAISE EXCEPTION 'Platform admin privileges required'
                    USING ERRCODE = '42501';
            END IF;

            RETURN QUERY
            SELECT
                t.id,
                t.name::text,
                t.slug::text,
                t.status::text,
                t.created_at
            FROM tenants t
            ORDER BY t.created_at ASC;
        END;
        $$;
        """
    )

    for fn_sig in (
        "create_tenant_with_owner(uuid, text, text, uuid, uuid)",
        "list_user_memberships(uuid)",
        "get_user_membership_for_tenant(uuid, uuid)",
        "write_platform_audit_log(uuid, uuid, text, text, text, jsonb)",
        "list_platform_tenants(uuid)",
    ):
        op.execute(f"REVOKE ALL ON FUNCTION {fn_sig} FROM PUBLIC;")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn_sig} TO {app_user_ident};")


def downgrade() -> None:
    app_user = os.environ.get("POSTGRES_APP_USER", "refundos_app")
    app_user_ident = _quote_ident(app_user)

    op.execute("DROP FUNCTION IF EXISTS list_platform_tenants(uuid);")
    op.execute(
        "DROP FUNCTION IF EXISTS write_platform_audit_log(uuid, uuid, text, text, text, jsonb);"
    )
    op.execute("DROP FUNCTION IF EXISTS get_user_membership_for_tenant(uuid, uuid);")
    op.execute("DROP FUNCTION IF EXISTS list_user_memberships(uuid);")
    op.execute("DROP FUNCTION IF EXISTS create_tenant_with_owner(uuid, text, text, uuid, uuid);")

    op.execute("DROP POLICY IF EXISTS tenant_isolation_audit_logs ON audit_logs;")
    op.execute("ALTER TABLE audit_logs DISABLE ROW LEVEL SECURITY;")
    op.execute("DROP POLICY IF EXISTS tenant_isolation_tenant_memberships ON tenant_memberships;")
    op.execute("ALTER TABLE tenant_memberships DISABLE ROW LEVEL SECURITY;")

    op.execute(
        f"REVOKE ALL ON tenants, users, tenant_memberships, audit_logs FROM {app_user_ident};"
    )

    op.drop_index(op.f("ix_audit_logs_tenant_id"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_created_at"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_actor_user_id"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_action"), table_name="audit_logs")
    op.drop_table("audit_logs")

    op.drop_index("ix_tenant_memberships_single_active_owner", table_name="tenant_memberships")
    op.drop_index(op.f("ix_tenant_memberships_user_id"), table_name="tenant_memberships")
    op.drop_index(op.f("ix_tenant_memberships_tenant_id"), table_name="tenant_memberships")
    op.drop_table("tenant_memberships")

    op.drop_index(op.f("ix_users_email"), table_name="users")
    op.drop_table("users")

    op.drop_index(op.f("ix_tenants_slug"), table_name="tenants")
    op.drop_table("tenants")
