"""Neon ve BYPASSRLS sahip rollerinde gerçek FORCE RLS için mindmeet_app rolü.

Revision ID: 0002_neon_rls_app_role
Revises: 0001_initial_schema_and_rls
Create Date: 2026-12-27
"""
from __future__ import annotations

from alembic import op
from sqlalchemy import text

revision = "0002_neon_rls_app_role"
down_revision = "0001_initial_schema_and_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        text(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mindmeet_app') THEN
                    CREATE ROLE mindmeet_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
                ELSE
                    ALTER ROLE mindmeet_app NOSUPERUSER NOBYPASSRLS;
                END IF;

                GRANT USAGE ON SCHEMA public TO mindmeet_app;
                GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO mindmeet_app;
                GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO mindmeet_app;
                ALTER DEFAULT PRIVILEGES IN SCHEMA public
                    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO mindmeet_app;
                ALTER DEFAULT PRIVILEGES IN SCHEMA public
                    GRANT USAGE, SELECT ON SEQUENCES TO mindmeet_app;

                IF current_user <> 'mindmeet_app' THEN
                    EXECUTE format('GRANT mindmeet_app TO %I', current_user);
                END IF;
            END
            $$;
            """
        )
    )


def downgrade() -> None:
    op.execute(
        text(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mindmeet_app') THEN
                    IF current_user <> 'mindmeet_app' THEN
                        EXECUTE format('REVOKE mindmeet_app FROM %I', current_user);
                    END IF;
                END IF;
            END
            $$;
            """
        )
    )
