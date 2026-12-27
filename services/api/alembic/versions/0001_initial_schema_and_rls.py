"""İlk MindMeet AI şeması, Türkçe tam metin indeksi ve FORCE RLS politikaları.

Revision ID: 0001_initial_schema_and_rls
Revises:
Create Date: 2026-12-26
"""
from __future__ import annotations

from alembic import op
from sqlalchemy import text

from app.database import Base
import app.models  # noqa: F401

revision = "0001_initial_schema_and_rls"
down_revision = None
branch_labels = None
depends_on = None

SIMPLE_TENANT_TABLES = [
    "preferences",
    "organizations",
    "contacts",
    "projects",
    "occurrences",
    "attendees",
    "meeting_acl",
    "agenda_items",
    "votes",
    "consents",
    "recordings",
    "audio_chunks",
    "segments",
    "bookmarks",
    "attachments",
    "analysis_runs",
    "proposals",
    "evidence",
    "decisions",
    "decision_versions",
    "tasks",
    "task_events",
    "questions",
    "risks",
    "comparisons",
    "criteria",
    "devices",
    "device_schedules",
    "alert_events",
    "device_receipts",
    "notification_preferences",
    "notifications",
    "jobs",
    "outbox",
    "calendar_accounts",
    "external_events",
    "shares",
    "deletion_jobs",
]


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)

    # Türkçe tam metin arama (FTS) indeksi
    op.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_segments_text_fts ON segments "
            "USING gin (to_tsvector('turkish', coalesce(text, '')))"
        )
    )

    # Uygulama rolüne (NOSUPERUSER NOBYPASSRLS) gerekli DML izinleri
    op.execute(
        text(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mindmeet_app') THEN
                    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO mindmeet_app;
                    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO mindmeet_app;
                END IF;
            END $$;
            """
        )
    )

    # 1. Standart workspace_id izolasyonlu tablolar — ENABLE + FORCE RLS
    for tbl in SIMPLE_TENANT_TABLES:
        op.execute(text(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY"))
        op.execute(text(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY"))
        op.execute(
            text(
                f"""
                CREATE POLICY {tbl}_tenant_isolation ON {tbl}
                USING (
                    current_setting('app.system_scope', true) IN ('worker', 'device', 'share', 'admin_bootstrap')
                    OR workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
                )
                WITH CHECK (
                    current_setting('app.system_scope', true) IN ('worker', 'device', 'share', 'admin_bootstrap')
                    OR workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
                );
                """
            )
        )

    # 2. meetings — workspace + özel toplantı ACL + İK izolasyonu
    op.execute(text("ALTER TABLE meetings ENABLE ROW LEVEL SECURITY"))
    op.execute(text("ALTER TABLE meetings FORCE ROW LEVEL SECURITY"))
    op.execute(
        text(
            """
            CREATE POLICY meetings_select_update_delete ON meetings
            FOR ALL
            USING (
                current_setting('app.system_scope', true) IN ('worker', 'device', 'share', 'admin_bootstrap')
                OR (
                    workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
                    AND (
                        (visibility = 'workspace' AND NOT is_hr_interview)
                        OR (is_hr_interview AND current_setting('app.is_hr', true) = 'true')
                        OR (
                            visibility = 'private'
                            AND NOT is_hr_interview
                            AND (
                                created_by = NULLIF(current_setting('app.user_id', true), '')::uuid
                                OR EXISTS (
                                    SELECT 1 FROM meeting_acl ma
                                    WHERE ma.meeting_id = meetings.id
                                      AND ma.user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
                                )
                            )
                        )
                    )
                )
            )
            WITH CHECK (
                current_setting('app.system_scope', true) IN ('worker', 'admin_bootstrap')
                OR (
                    workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
                    AND (NOT is_hr_interview OR current_setting('app.is_hr', true) = 'true')
                )
            );
            """
        )
    )

    # 3. notes — özel notlar yalnız yazar tarafından görülebilir (alan yöneticisi dahil başkası göremez!)
    op.execute(text("ALTER TABLE notes ENABLE ROW LEVEL SECURITY"))
    op.execute(text("ALTER TABLE notes FORCE ROW LEVEL SECURITY"))
    op.execute(
        text(
            """
            CREATE POLICY notes_privacy_isolation ON notes
            FOR ALL
            USING (
                current_setting('app.system_scope', true) IN ('worker', 'admin_bootstrap')
                OR (
                    workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
                    AND (
                        NOT is_private
                        OR author_id = NULLIF(current_setting('app.user_id', true), '')::uuid
                    )
                )
            )
            WITH CHECK (
                current_setting('app.system_scope', true) IN ('worker', 'admin_bootstrap')
                OR (
                    workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
                    AND author_id = NULLIF(current_setting('app.user_id', true), '')::uuid
                )
            );
            """
        )
    )

    # 4. interview_reviews — yalnız yetkili İK grubu erişebilir
    op.execute(text("ALTER TABLE interview_reviews ENABLE ROW LEVEL SECURITY"))
    op.execute(text("ALTER TABLE interview_reviews FORCE ROW LEVEL SECURITY"))
    op.execute(
        text(
            """
            CREATE POLICY interview_reviews_hr_isolation ON interview_reviews
            FOR ALL
            USING (
                current_setting('app.system_scope', true) IN ('worker', 'admin_bootstrap')
                OR (
                    workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
                    AND current_setting('app.is_hr', true) = 'true'
                )
            )
            WITH CHECK (
                current_setting('app.system_scope', true) IN ('worker', 'admin_bootstrap')
                OR (
                    workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
                    AND current_setting('app.is_hr', true) = 'true'
                )
            );
            """
        )
    )

    # 5. embeddings — İK verisini genel aramadan ayır
    op.execute(text("ALTER TABLE embeddings ENABLE ROW LEVEL SECURITY"))
    op.execute(text("ALTER TABLE embeddings FORCE ROW LEVEL SECURITY"))
    op.execute(
        text(
            """
            CREATE POLICY embeddings_isolation ON embeddings
            FOR ALL
            USING (
                current_setting('app.system_scope', true) IN ('worker', 'admin_bootstrap')
                OR (
                    workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
                    AND (NOT is_hr_interview OR current_setting('app.is_hr', true) = 'true')
                )
            )
            WITH CHECK (
                current_setting('app.system_scope', true) IN ('worker', 'admin_bootstrap')
                OR workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
            );
            """
        )
    )

    # 6. pinned_memories — yalnız sabitleyen kullanıcıya özel
    op.execute(text("ALTER TABLE pinned_memories ENABLE ROW LEVEL SECURITY"))
    op.execute(text("ALTER TABLE pinned_memories FORCE ROW LEVEL SECURITY"))
    op.execute(
        text(
            """
            CREATE POLICY pinned_memories_user_only ON pinned_memories
            FOR ALL
            USING (
                current_setting('app.system_scope', true) IN ('worker', 'admin_bootstrap')
                OR (
                    workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
                    AND user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
                )
            )
            WITH CHECK (
                current_setting('app.system_scope', true) IN ('worker', 'admin_bootstrap')
                OR (
                    workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
                    AND user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
                )
            );
            """
        )
    )

    # 7. audit_events — workspace veya sistem kapsamı
    op.execute(text("ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY"))
    op.execute(text("ALTER TABLE audit_events FORCE ROW LEVEL SECURITY"))
    op.execute(
        text(
            """
            CREATE POLICY audit_events_isolation ON audit_events
            FOR ALL
            USING (
                current_setting('app.system_scope', true) IN ('worker', 'device', 'share', 'admin_bootstrap', 'auth')
                OR workspace_id IS NULL
                OR workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
            )
            WITH CHECK (true);
            """
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
