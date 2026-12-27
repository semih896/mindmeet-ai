"""Kimlik doğrulama, CSRF/Origin kontrolü, çalışma alanı yetkisi ve ACL bağımlılıkları."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db, set_rls_context
from app.models import (
    AuditEvent,
    Meeting,
    MeetingACL,
    Membership,
    User,
    UserSession,
    Workspace,
)
from app.security import hash_token


SESSION_COOKIE_NAME = "mm_session"
CSRF_COOKIE_NAME = "mm_csrf"
ROLE_RANK = {"guest": 1, "reader": 2, "editor": 3, "admin": 4, "owner": 5}


@dataclass
class AuthContext:
    user: User
    session: UserSession
    workspace: Workspace
    membership: Membership
    request_id: str

    @property
    def role(self) -> str:
        return self.membership.role

    @property
    def is_hr(self) -> bool:
        return bool(self.membership.is_hr_authorized)

    def has_min_role(self, min_role: str) -> bool:
        return ROLE_RANK.get(self.role, 0) >= ROLE_RANK.get(min_role, 99)


def verify_origin_and_csrf(request: Request, session: UserSession, x_csrf_token: Optional[str]) -> None:
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    settings = get_settings()
    origin = request.headers.get("origin")
    if origin:
        allowed = set(settings.origins_list) | {settings.app_url.rstrip("/"), settings.api_url.rstrip("/")}
        if origin.rstrip("/") not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "ORIGIN_DENIED", "message": "İstek kaynağı (Origin) izin verilen listede değil."},
            )
    if not x_csrf_token or x_csrf_token != session.csrf_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "CSRF_INVALID", "message": "Güvenlik belirteci (CSRF) doğrulanamadı. Sayfayı yenileyip tekrar deneyin."},
        )


def get_optional_session(
    request: Request,
    db: Session = Depends(get_db),
    mm_session: Optional[str] = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    x_workspace_id: Optional[str] = Header(default=None, alias="X-Workspace-Id"),
    x_csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> Optional[AuthContext]:
    raw_token = mm_session
    if not raw_token:
        return None

    token_h = hash_token(raw_token)
    now = datetime.now(timezone.utc)
    sess = db.execute(
        select(UserSession).where(
            and_(
                UserSession.token_hash == token_h,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > now,
            )
        )
    ).scalar_one_or_none()
    if sess is None:
        return None

    verify_origin_and_csrf(request, sess, x_csrf_token)

    user = db.get(User, sess.user_id)
    if user is None:
        return None

    # Çalışma alanını belirle: X-Workspace-Id başlığı -> oturumun aktif alanı -> ilk üyelik
    target_ws_id: Optional[uuid.UUID] = None
    if x_workspace_id:
        try:
            target_ws_id = uuid.UUID(x_workspace_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_WORKSPACE_ID", "message": "Geçersiz çalışma alanı kimliği."},
            ) from exc
    elif sess.active_workspace_id:
        target_ws_id = sess.active_workspace_id

    membership: Optional[Membership] = None
    if target_ws_id:
        membership = db.execute(
            select(Membership).where(
                and_(Membership.workspace_id == target_ws_id, Membership.user_id == user.id)
            )
        ).scalar_one_or_none()
        if membership is None and x_workspace_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "WORKSPACE_FORBIDDEN", "message": "Bu çalışma alanına erişim yetkiniz yok."},
            )

    if membership is None:
        membership = db.execute(
            select(Membership).where(Membership.user_id == user.id).order_by(Membership.created_at.asc())
        ).scalars().first()
        if membership is None:
            return None

    workspace = db.get(Workspace, membership.workspace_id)
    if workspace is None:
        return None

    # Transaction-local PostgreSQL FORCE RLS bağlamını her istekte ayarla
    set_rls_context(
        db,
        user_id=user.id,
        workspace_id=workspace.id,
        is_hr=bool(membership.is_hr_authorized),
    )

    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    return AuthContext(
        user=user,
        session=sess,
        workspace=workspace,
        membership=membership,
        request_id=request_id,
    )


def require_auth(ctx: Optional[AuthContext] = Depends(get_optional_session)) -> AuthContext:
    if ctx is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_REQUIRED", "message": "Devam etmek için giriş yapmalısınız."},
        )
    return ctx


def require_min_role(min_role: str):
    def _checker(ctx: AuthContext = Depends(require_auth)) -> AuthContext:
        if not ctx.has_min_role(min_role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "INSUFFICIENT_ROLE",
                    "message": f"Bu işlem için en az '{min_role}' rolü gerekir.",
                },
            )
        return ctx

    return _checker


def require_hr(ctx: AuthContext = Depends(require_auth)) -> AuthContext:
    if not ctx.is_hr:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "HR_ACCESS_REQUIRED",
                "message": "Mülakat kayıtlarına yalnız yetkili İK grubu üyeleri erişebilir.",
            },
        )
    return ctx


def check_meeting_access(
    db: Session,
    ctx: AuthContext,
    meeting_id: uuid.UUID,
    *,
    require_edit: bool = False,
) -> Meeting:
    """Toplantı erişimini hem RLS hem uygulama katmanında doğrular.

    - Özel toplantılarda yalnız oluşturan veya meeting_acl listesinde açıkça yer alan kullanıcı erişebilir.
      Alan yöneticisi (admin/owner) olmak özel toplantıya otomatik erişim SAĞLAMAZ!
    - İK mülakat toplantılarında mutlaka is_hr_authorized gerekir.
    """
    meeting = db.execute(
        select(Meeting).where(
            and_(Meeting.id == meeting_id, Meeting.workspace_id == ctx.workspace.id)
        )
    ).scalar_one_or_none()
    if meeting is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "MEETING_NOT_FOUND", "message": "Toplantı bulunamadı veya erişim yetkiniz yok."},
        )

    if meeting.is_hr_interview or meeting.visibility == "hr_interview":
        if not ctx.is_hr:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "HR_MEETING_FORBIDDEN", "message": "Bu mülakat kaydına yalnız yetkili İK kullanıcıları erişebilir."},
            )

    if meeting.visibility == "private":
        if meeting.created_by != ctx.user.id:
            acl = db.execute(
                select(MeetingACL).where(
                    and_(
                        MeetingACL.meeting_id == meeting.id,
                        MeetingACL.user_id == ctx.user.id,
                    )
                )
            ).scalar_one_or_none()
            if acl is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"code": "PRIVATE_MEETING_FORBIDDEN", "message": "Bu özel toplantıya erişim izniniz bulunmuyor."},
                )
            if require_edit and acl.access_level not in ("edit", "owner"):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"code": "PRIVATE_MEETING_READONLY", "message": "Bu özel toplantıda düzenleme izniniz yok."},
                )
    elif require_edit and not ctx.has_min_role("editor"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "READONLY_ROLE", "message": "Düzenleme için editör veya üstü yetki gerekir."},
        )

    return meeting


def accessible_meeting_ids_subquery(ctx: AuthContext):
    """Kullanıcının erişebileceği toplantı kimliklerini döndüren alt sorgu."""
    conds = [Meeting.workspace_id == ctx.workspace.id]
    if not ctx.is_hr:
        conds.append(Meeting.is_hr_interview.is_(False))
        conds.append(Meeting.visibility != "hr_interview")

    acl_exists = select(MeetingACL.meeting_id).where(
        and_(MeetingACL.workspace_id == ctx.workspace.id, MeetingACL.user_id == ctx.user.id)
    )
    conds.append(
        or_(
            Meeting.visibility == "workspace",
            Meeting.visibility == "hr_interview",
            and_(
                Meeting.visibility == "private",
                or_(Meeting.created_by == ctx.user.id, Meeting.id.in_(acl_exists)),
            ),
        )
    )
    return select(Meeting.id).where(and_(*conds))


def check_etag(current_version: int, if_match: Optional[str]) -> None:
    if not if_match:
        return
    cleaned = if_match.strip().strip('"').removeprefix("W/").strip('"')
    expected = f"v{current_version}"
    if cleaned not in (expected, str(current_version)):
        raise HTTPException(
            status_code=status.HTTP_412_PRECONDITION_FAILED,
            detail={
                "code": "VERSION_CONFLICT",
                "message": "Kayıt başka bir kullanıcı veya oturum tarafından güncellenmiş. Güncel sürümü yükleyip tekrar deneyin.",
                "current_etag": f'"{expected}"',
                "current_version": current_version,
            },
        )


def log_audit(
    db: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: Optional[str] = None,
    workspace_id: Optional[uuid.UUID] = None,
    actor_user_id: Optional[uuid.UUID] = None,
    request_id: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> None:
    """Hassas içerik/parola/e-posta kaydetmeden denetim olayı yazar."""
    ev = AuditEvent(
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id else None,
        request_id=request_id,
        metadata_json=metadata or {},
    )
    db.add(ev)
