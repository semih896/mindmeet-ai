"""PostgreSQL veritabanı oturumu ve transaction-local FORCE RLS bağlamı."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Generator, Optional
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


_engine = None
_SessionLocal = None
_use_local_app_role: Optional[bool] = None


def normalize_sqlalchemy_url(url: str) -> str:
    """Neon/Standart postgresql:// URL'lerini SQLAlchemy psycopg3 sürücüsüne uyarlar."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def get_engine():
    global _engine
    if _engine is None:
        settings = get_settings()
        db_url = normalize_sqlalchemy_url(settings.database_url)
        connect_args = {"prepare_threshold": None} if "-pooler." in db_url else {}
        _engine = create_engine(
            db_url,
            pool_pre_ping=True,
            pool_recycle=300,
            pool_size=10,
            max_overflow=20,
            connect_args=connect_args,
            future=True,
        )
    return _engine


def _should_use_local_app_role(db: Session) -> bool:
    """BYPASSRLS rolüyle (örn. Neon neondb_owner) bağlanıldığında işlem içinde mindmeet_app'e düşer."""
    global _use_local_app_role
    if _use_local_app_role is None:
        row = db.execute(
            text(
                "SELECT r.rolbypassrls, "
                "EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mindmeet_app') "
                "AND pg_has_role(current_user, 'mindmeet_app', 'MEMBER') "
                "FROM pg_roles r WHERE r.rolname = current_user"
            )
        ).first()
        _use_local_app_role = bool(row and row[0] and row[1])
    return _use_local_app_role


def get_session_factory():
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(
            bind=get_engine(),
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
        )
    return _SessionLocal


def reset_db_engine() -> None:
    global _engine, _SessionLocal, _use_local_app_role
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None
    _use_local_app_role = None


def set_rls_context(
    db: Session,
    *,
    user_id: Optional[UUID | str] = None,
    workspace_id: Optional[UUID | str] = None,
    is_hr: bool = False,
    bypass_mode: str = "",
) -> None:
    """Transaction-local PostgreSQL RLS değişkenlerini güvenli biçimde ayarlar.

    set_config(..., is_local=true) sayesinde işlem (transaction) sonlandığında
    değerler sıfırlanır ve bağlantı havuzunda bir sonraki isteğe asla taşınmaz.
    """
    if _should_use_local_app_role(db):
        db.execute(text("SET LOCAL ROLE mindmeet_app"))
    uid = str(user_id) if user_id else ""
    wid = str(workspace_id) if workspace_id else ""
    hr = "true" if is_hr else "false"
    db.execute(text("SELECT set_config('app.user_id', :v, true)"), {"v": uid})
    db.execute(text("SELECT set_config('app.workspace_id', :v, true)"), {"v": wid})
    db.execute(text("SELECT set_config('app.is_hr', :v, true)"), {"v": hr})
    db.execute(text("SELECT set_config('app.system_scope', :v, true)"), {"v": bypass_mode})


def get_db() -> Generator[Session, None, None]:
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        # Her yeni istekte temiz transaction-local RLS bağlamı başlat
        set_rls_context(db)
        yield db
    finally:
        db.close()


@contextmanager
def db_session_scope(
    *,
    user_id: Optional[UUID | str] = None,
    workspace_id: Optional[UUID | str] = None,
    is_hr: bool = False,
    system_scope: str = "",
) -> Generator[Session, None, None]:
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        set_rls_context(
            db,
            user_id=user_id,
            workspace_id=workspace_id,
            is_hr=is_hr,
            bypass_mode=system_scope,
        )
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
