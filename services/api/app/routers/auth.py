"""Kimlik doğrulama, oturumlar, TOTP, çalışma alanları, üyelikler ve davetler."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db, set_rls_context
from app.deps import (
    AuthContext,
    CSRF_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    log_audit,
    require_auth,
    require_min_role,
)
from app.models import (
    DeletionJob,
    Device,
    Invitation,
    Membership,
    NotificationPreference,
    Preference,
    Share,
    User,
    UserSession,
    Workspace,
)
from app.security import (
    check_rate_limit,
    create_totp_secret,
    decrypt_secret,
    encrypt_secret,
    generate_token,
    hash_password,
    hash_token,
    needs_rehash,
    redact_email,
    totp_provisioning_uri,
    verify_password,
    verify_totp_code,
)

router = APIRouter(prefix="/api/v1", tags=["auth-workspaces"])


# --- Şemalar ---


class RegisterIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=8, max_length=128)
    workspace_name: Optional[str] = Field(default=None, max_length=200)
    workspace_kind: str = Field(default="team")
    timezone: str = Field(default="Europe/Istanbul")


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    totp_code: Optional[str] = None


class VerifyEmailIn(BaseModel):
    token: str


class PasswordResetRequestIn(BaseModel):
    email: EmailStr


class PasswordResetConfirmIn(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)


class TotpVerifyIn(BaseModel):
    code: str = Field(min_length=6, max_length=10)


class OnboardingUpdateIn(BaseModel):
    locale: Optional[str] = None
    theme: Optional[str] = None
    timezone: Optional[str] = None
    office_hours_start: Optional[str] = None
    office_hours_end: Optional[str] = None
    preferred_meeting_types: Optional[list[str]] = None
    view_profile: Optional[str] = None
    onboarding_completed: Optional[bool] = True


class WorkspaceCreateIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    kind: str = Field(default="team")
    default_timezone: str = Field(default="Europe/Istanbul")
    hourly_cost_rate: Optional[Decimal] = None
    hourly_cost_currency: str = Field(default="TRY", max_length=3)


class WorkspaceUpdateIn(BaseModel):
    name: Optional[str] = None
    default_timezone: Optional[str] = None
    hourly_cost_rate: Optional[Decimal] = None
    hourly_cost_currency: Optional[str] = None


class InvitationCreateIn(BaseModel):
    email: EmailStr
    role: str = Field(default="editor")
    is_hr_authorized: bool = False


class InvitationAcceptIn(BaseModel):
    token: str


class MembershipUpdateIn(BaseModel):
    role: Optional[str] = None
    is_hr_authorized: Optional[bool] = None


def _slugify(name: str) -> str:
    tr = name.replace("İ", "i").replace("I", "i").lower()
    tr = tr.translate(str.maketrans("çğıöşü", "cgiosu"))
    base = re.sub(r"[^a-z0-9]+", "-", tr).strip("-")[:48] or "alan"
    return f"{base}-{uuid.uuid4().hex[:6]}"


def _set_session_cookies(response: Response, raw_token: str, csrf_token: str) -> None:
    settings = get_settings()
    samesite_mode = "none" if (settings.allow_hf_iframe and settings.session_cookie_secure) else "lax"
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite=samesite_mode,
        path="/",
        max_age=60 * 60 * 24 * 14,
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        secure=settings.session_cookie_secure,
        samesite=samesite_mode,
        path="/",
        max_age=60 * 60 * 24 * 14,
    )


def _create_session_for_user(
    db: Session,
    response: Response,
    request: Request,
    user: User,
    workspace_id: uuid.UUID,
) -> tuple[UserSession, str]:
    raw_token = generate_token(32)
    csrf_token = generate_token(24)
    sess = UserSession(
        user_id=user.id,
        active_workspace_id=workspace_id,
        token_hash=hash_token(raw_token),
        csrf_token=csrf_token,
        user_agent=(request.headers.get("user-agent") or "")[:280],
        ip_address=request.client.host if request.client else "",
        expires_at=datetime.now(timezone.utc) + timedelta(days=14),
    )
    db.add(sess)
    db.flush()
    _set_session_cookies(response, raw_token, csrf_token)
    return sess, csrf_token


def _serialize_auth_state(db: Session, user: User, workspace: Workspace, membership: Membership, csrf_token: str) -> dict:
    memberships = db.execute(
        select(Membership, Workspace)
        .join(Workspace, Workspace.id == Membership.workspace_id)
        .where(Membership.user_id == user.id)
        .order_by(Workspace.created_at.asc())
    ).all()
    return {
        "user": {
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "is_verified": user.is_verified,
            "totp_enabled": user.totp_enabled,
            "locale": user.locale,
            "theme": user.theme,
            "timezone": user.timezone,
            "office_hours_start": user.office_hours_start,
            "office_hours_end": user.office_hours_end,
            "onboarding_completed": user.onboarding_completed,
        },
        "active_workspace": {
            "id": str(workspace.id),
            "name": workspace.name,
            "slug": workspace.slug,
            "kind": workspace.kind,
            "is_demo": workspace.is_demo,
            "default_timezone": workspace.default_timezone,
            "hourly_cost_rate": float(workspace.hourly_cost_rate) if workspace.hourly_cost_rate is not None else None,
            "hourly_cost_currency": workspace.hourly_cost_currency,
            "role": membership.role,
            "is_hr_authorized": membership.is_hr_authorized,
        },
        "workspaces": [
            {
                "id": str(ws.id),
                "name": ws.name,
                "slug": ws.slug,
                "kind": ws.kind,
                "is_demo": ws.is_demo,
                "role": mem.role,
                "is_hr_authorized": mem.is_hr_authorized,
            }
            for mem, ws in memberships
        ],
        "csrf_token": csrf_token,
    }


@router.post("/auth/register", status_code=201)
def register(
    body: RegisterIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    ip = request.client.host if request.client else "unknown"
    if not check_rate_limit(f"register:{ip}", max_hits=20, window_seconds=300):
        raise HTTPException(status_code=429, detail={"code": "RATE_LIMITED", "message": "Çok fazla kayıt denemesi. Lütfen biraz bekleyin."})

    email_norm = body.email.strip().lower()
    existing = db.execute(select(User).where(User.email == email_norm)).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "EMAIL_EXISTS", "message": "Bu e-posta adresiyle kayıtlı bir hesap zaten var.", "field": "email"},
        )

    verify_raw = generate_token(24)
    user = User(
        email=email_norm,
        full_name=body.full_name.strip(),
        password_hash=hash_password(body.password),
        is_verified=False,
        verify_token_hash=hash_token(verify_raw),
        timezone=body.timezone or "Europe/Istanbul",
    )
    db.add(user)
    db.flush()

    ws_kind = body.workspace_kind if body.workspace_kind in ("team", "private") else "team"
    ws_name = (body.workspace_name or "").strip() or (
        f"{user.full_name} • Özel Alan" if ws_kind == "private" else f"{user.full_name} Ekibi"
    )
    ws = Workspace(
        name=ws_name,
        slug=_slugify(ws_name),
        kind=ws_kind,
        default_timezone=body.timezone or "Europe/Istanbul",
        created_by=user.id,
    )
    db.add(ws)
    db.flush()

    mem = Membership(workspace_id=ws.id, user_id=user.id, role="owner", is_hr_authorized=False)
    db.add(mem)
    db.flush()

    # RLS bağlamını ayarla ve varsayılan tercih kayıtlarını oluştur
    set_rls_context(db, user_id=user.id, workspace_id=ws.id, is_hr=False)
    db.add(Preference(workspace_id=ws.id, user_id=user.id, view_profile="member"))
    db.add(NotificationPreference(workspace_id=ws.id, user_id=user.id))

    _sess, csrf = _create_session_for_user(db, response, request, user, ws.id)
    log_audit(
        db,
        action="auth.register",
        entity_type="user",
        entity_id=str(user.id),
        workspace_id=ws.id,
        actor_user_id=user.id,
        metadata={"email_redacted": redact_email(email_norm)},
    )
    db.commit()

    settings = get_settings()
    result = _serialize_auth_state(db, user, ws, mem, csrf)
    if settings.app_env != "production":
        result["dev_verify_token"] = verify_raw
    return result


@router.post("/auth/verify-email")
def verify_email(body: VerifyEmailIn, db: Session = Depends(get_db)):
    th = hash_token(body.token)
    user = db.execute(select(User).where(User.verify_token_hash == th)).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=400, detail={"code": "INVALID_VERIFY_TOKEN", "message": "Doğrulama bağlantısı geçersiz veya kullanılmış."})
    user.is_verified = True
    user.verify_token_hash = None
    db.commit()
    return {"verified": True, "message": "E-posta adresiniz doğrulandı."}


@router.post("/auth/login")
def login(
    body: LoginIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    ip = request.client.host if request.client else "unknown"
    email_norm = body.email.strip().lower()
    if not check_rate_limit(f"login:{ip}:{email_norm}", max_hits=15, window_seconds=300):
        raise HTTPException(status_code=429, detail={"code": "RATE_LIMITED", "message": "Çok fazla giriş denemesi. 5 dakika sonra tekrar deneyin."})

    user = db.execute(select(User).where(User.email == email_norm)).scalar_one_or_none()
    if user is None or not verify_password(user.password_hash, body.password):
        set_rls_context(db, bypass_mode="auth")
        log_audit(db, action="auth.login_failed", entity_type="user", metadata={"email_redacted": redact_email(email_norm)})
        db.commit()
        raise HTTPException(status_code=401, detail={"code": "INVALID_CREDENTIALS", "message": "E-posta veya parola hatalı."})

    if user.totp_enabled:
        secret = decrypt_secret(user.totp_secret_enc or "")
        if not body.totp_code:
            raise HTTPException(
                status_code=401,
                detail={"code": "TOTP_REQUIRED", "message": "İki adımlı doğrulama (TOTP) kodu gerekli."},
            )
        if not secret or not verify_totp_code(secret, body.totp_code):
            raise HTTPException(
                status_code=401,
                detail={"code": "TOTP_INVALID", "message": "Doğrulama kodu geçersiz."},
            )

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)

    mem = db.execute(
        select(Membership).where(Membership.user_id == user.id).order_by(Membership.created_at.asc())
    ).scalars().first()
    if mem is None:
        # Otomatik özel alan oluştur
        ws = Workspace(name=f"{user.full_name} • Özel Alan", slug=_slugify(user.full_name), kind="private", created_by=user.id)
        db.add(ws)
        db.flush()
        mem = Membership(workspace_id=ws.id, user_id=user.id, role="owner", is_hr_authorized=False)
        db.add(mem)
        db.flush()
    else:
        ws = db.get(Workspace, mem.workspace_id)

    set_rls_context(db, user_id=user.id, workspace_id=ws.id, is_hr=bool(mem.is_hr_authorized))
    _sess, csrf = _create_session_for_user(db, response, request, user, ws.id)
    log_audit(
        db,
        action="auth.login",
        entity_type="user",
        entity_id=str(user.id),
        workspace_id=ws.id,
        actor_user_id=user.id,
    )
    db.commit()
    return _serialize_auth_state(db, user, ws, mem, csrf)


@router.post("/auth/logout")
def logout(
    response: Response,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    ctx.session.revoked_at = datetime.now(timezone.utc)
    log_audit(db, action="auth.logout", entity_type="session", entity_id=str(ctx.session.id), workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id)
    db.commit()
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/")
    return {"logged_out": True}


@router.post("/auth/password-reset/request")
def password_reset_request(body: PasswordResetRequestIn, db: Session = Depends(get_db)):
    email_norm = body.email.strip().lower()
    user = db.execute(select(User).where(User.email == email_norm)).scalar_one_or_none()
    out: dict = {"sent": True, "message": "Hesap mevcutsa tek kullanımlık parola sıfırlama bağlantısı oluşturuldu."}
    if user is not None:
        raw_reset = generate_token(24)
        user.reset_token_hash = hash_token(raw_reset)
        user.reset_expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
        db.commit()
        if get_settings().app_env != "production":
            out["dev_reset_token"] = raw_reset
    return out


@router.post("/auth/password-reset/confirm")
def password_reset_confirm(body: PasswordResetConfirmIn, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    th = hash_token(body.token)
    user = db.execute(
        select(User).where(and_(User.reset_token_hash == th, User.reset_expires_at > now))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=400, detail={"code": "INVALID_RESET_TOKEN", "message": "Sıfırlama bağlantısı geçersiz veya süresi dolmuş."})
    user.password_hash = hash_password(body.new_password)
    user.reset_token_hash = None
    user.reset_expires_at = None
    # Mevcut tüm oturumları güvenlik için iptal et
    sessions = db.execute(select(UserSession).where(and_(UserSession.user_id == user.id, UserSession.revoked_at.is_(None)))).scalars().all()
    for s in sessions:
        s.revoked_at = now
    db.commit()
    return {"reset": True, "message": "Parolanız güncellendi. Yeni parolanızla giriş yapabilirsiniz."}


@router.get("/auth/me")
def get_me(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    return _serialize_auth_state(db, ctx.user, ctx.workspace, ctx.membership, ctx.session.csrf_token)


@router.patch("/auth/onboarding")
def update_onboarding(
    body: OnboardingUpdateIn,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    u = ctx.user
    if body.locale in ("tr-TR", "en-US"):
        u.locale = body.locale
    if body.theme in ("light", "dark"):
        u.theme = body.theme
    if body.timezone:
        from app.services.calendar_utils import validate_timezone

        try:
            validate_timezone(body.timezone)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"code": "INVALID_TIMEZONE", "message": str(exc), "field": "timezone"}) from exc
        u.timezone = body.timezone
    if body.office_hours_start:
        u.office_hours_start = body.office_hours_start[:5]
    if body.office_hours_end:
        u.office_hours_end = body.office_hours_end[:5]
    if body.onboarding_completed is not None:
        u.onboarding_completed = body.onboarding_completed

    pref = db.execute(
        select(Preference).where(and_(Preference.workspace_id == ctx.workspace.id, Preference.user_id == u.id))
    ).scalar_one_or_none()
    if pref is None:
        pref = Preference(workspace_id=ctx.workspace.id, user_id=u.id)
        db.add(pref)
    if body.view_profile in ("manager", "member", "hr"):
        pref.view_profile = body.view_profile
    if body.preferred_meeting_types is not None:
        pref.preferred_meeting_types = body.preferred_meeting_types

    db.commit()
    return _serialize_auth_state(db, u, ctx.workspace, ctx.membership, ctx.session.csrf_token)


@router.post("/auth/totp/setup")
def totp_setup(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    secret = create_totp_secret()
    ctx.user.totp_secret_enc = encrypt_secret(secret)
    db.commit()
    return {
        "secret": secret,
        "provisioning_uri": totp_provisioning_uri(secret, ctx.user.email),
    }


@router.post("/auth/totp/enable")
def totp_enable(body: TotpVerifyIn, ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    secret = decrypt_secret(ctx.user.totp_secret_enc or "")
    if not secret or not verify_totp_code(secret, body.code):
        raise HTTPException(status_code=400, detail={"code": "TOTP_INVALID", "message": "6 haneli TOTP kodu doğrulanamadı."})
    ctx.user.totp_enabled = True
    db.commit()
    return {"totp_enabled": True}


@router.post("/auth/totp/disable")
def totp_disable(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    ctx.user.totp_enabled = False
    ctx.user.totp_secret_enc = None
    db.commit()
    return {"totp_enabled": False}


@router.get("/auth/sessions")
def list_sessions(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    rows = db.execute(
        select(UserSession).where(and_(UserSession.user_id == ctx.user.id, UserSession.revoked_at.is_(None))).order_by(UserSession.created_at.desc())
    ).scalars().all()
    return {
        "sessions": [
            {
                "id": str(s.id),
                "is_current": s.id == ctx.session.id,
                "user_agent": s.user_agent,
                "ip_address": s.ip_address,
                "created_at": s.created_at.isoformat(),
                "expires_at": s.expires_at.isoformat(),
            }
            for s in rows
        ]
    }


@router.delete("/auth/sessions/{session_id}")
def revoke_session(session_id: uuid.UUID, ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    sess = db.execute(
        select(UserSession).where(and_(UserSession.id == session_id, UserSession.user_id == ctx.user.id))
    ).scalar_one_or_none()
    if sess is None:
        raise HTTPException(status_code=404, detail={"code": "SESSION_NOT_FOUND", "message": "Oturum bulunamadı."})
    sess.revoked_at = datetime.now(timezone.utc)
    db.commit()
    return {"revoked": True}


@router.post("/auth/demo/enter")
def enter_isolated_demo(request: Request, response: Response, db: Session = Depends(get_db)):
    """Gezilebilir izole örnek alan girişi — yalnız ENABLE_DEMO_SEED=true (geliştirme/demo) ortamında çalışır.

    URUN.md: 'Gezilebilir demo yalnızca izole örnek alanda, gerçek e-posta ve cihaz çıktıları kapalı çalışsın.'
    """
    settings = get_settings()
    if settings.app_env == "production" or not settings.enable_demo_seed:
        raise HTTPException(
            status_code=403,
            detail={"code": "DEMO_DISABLED", "message": "Örnek demo alanı bu ortamda kapalıdır."},
        )
    demo_ws = db.execute(select(Workspace).where(Workspace.is_demo.is_(True))).scalars().first()
    if demo_ws is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "DEMO_NOT_SEEDED", "message": "Örnek veri henüz yüklenmedi. Yönetici 'python scripts/seed_demo.py' çalıştırabilir."},
        )
    demo_user = db.execute(select(User).where(User.email == "selin.yilmaz@sinirtanimazlar.example")).scalar_one_or_none()
    if demo_user is None:
        raise HTTPException(status_code=404, detail={"code": "DEMO_USER_MISSING", "message": "Örnek kullanıcı bulunamadı."})
    mem = db.execute(
        select(Membership).where(and_(Membership.workspace_id == demo_ws.id, Membership.user_id == demo_user.id))
    ).scalar_one_or_none()
    if mem is None:
        raise HTTPException(status_code=404, detail={"code": "DEMO_MEMBERSHIP_MISSING", "message": "Örnek üyelik bulunamadı."})

    set_rls_context(db, user_id=demo_user.id, workspace_id=demo_ws.id, is_hr=bool(mem.is_hr_authorized))
    _sess, csrf = _create_session_for_user(db, response, request, demo_user, demo_ws.id)
    db.commit()
    data = _serialize_auth_state(db, demo_user, demo_ws, mem, csrf)
    data["demo_notice"] = "İzole örnek alandasınız. Gerçek e-posta gönderimi ve fiziksel cihaz çıktıları devre dışıdır."
    return data


# --- Çalışma Alanları ve Davetler ---


@router.get("/workspaces")
def list_workspaces(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    rows = db.execute(
        select(Membership, Workspace)
        .join(Workspace, Workspace.id == Membership.workspace_id)
        .where(Membership.user_id == ctx.user.id)
        .order_by(Workspace.created_at.asc())
    ).all()
    return {
        "workspaces": [
            {
                "id": str(ws.id),
                "name": ws.name,
                "slug": ws.slug,
                "kind": ws.kind,
                "is_demo": ws.is_demo,
                "default_timezone": ws.default_timezone,
                "role": mem.role,
                "is_hr_authorized": mem.is_hr_authorized,
            }
            for mem, ws in rows
        ]
    }


@router.post("/workspaces", status_code=201)
def create_workspace(
    body: WorkspaceCreateIn,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    kind = body.kind if body.kind in ("team", "private") else "team"
    ws = Workspace(
        name=body.name.strip(),
        slug=_slugify(body.name),
        kind=kind,
        default_timezone=body.default_timezone,
        hourly_cost_rate=body.hourly_cost_rate,
        hourly_cost_currency=body.hourly_cost_currency.upper(),
        created_by=ctx.user.id,
    )
    db.add(ws)
    db.flush()
    mem = Membership(workspace_id=ws.id, user_id=ctx.user.id, role="owner", is_hr_authorized=False)
    db.add(mem)
    ctx.session.active_workspace_id = ws.id
    set_rls_context(db, user_id=ctx.user.id, workspace_id=ws.id, is_hr=False)
    db.add(Preference(workspace_id=ws.id, user_id=ctx.user.id, view_profile="member"))
    db.add(NotificationPreference(workspace_id=ws.id, user_id=ctx.user.id))
    db.commit()
    return {
        "id": str(ws.id),
        "name": ws.name,
        "slug": ws.slug,
        "kind": ws.kind,
        "role": mem.role,
    }


@router.post("/workspaces/{workspace_id}/switch")
def switch_workspace(
    workspace_id: uuid.UUID,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    mem = db.execute(
        select(Membership).where(and_(Membership.workspace_id == workspace_id, Membership.user_id == ctx.user.id))
    ).scalar_one_or_none()
    if mem is None:
        raise HTTPException(status_code=403, detail={"code": "WORKSPACE_FORBIDDEN", "message": "Bu çalışma alanının üyesi değilsiniz."})
    ws = db.get(Workspace, workspace_id)
    ctx.session.active_workspace_id = workspace_id
    db.commit()
    return _serialize_auth_state(db, ctx.user, ws, mem, ctx.session.csrf_token)


@router.patch("/workspaces/current")
def update_current_workspace(
    body: WorkspaceUpdateIn,
    ctx: AuthContext = Depends(require_min_role("admin")),
    db: Session = Depends(get_db),
):
    ws = ctx.workspace
    if body.name is not None:
        ws.name = body.name.strip()
    if body.default_timezone is not None:
        ws.default_timezone = body.default_timezone
    if body.hourly_cost_rate is not None:
        ws.hourly_cost_rate = body.hourly_cost_rate
    if body.hourly_cost_currency is not None:
        ws.hourly_cost_currency = body.hourly_cost_currency.upper()[:3]
    ws.version += 1
    db.commit()
    return {
        "id": str(ws.id),
        "name": ws.name,
        "default_timezone": ws.default_timezone,
        "hourly_cost_rate": float(ws.hourly_cost_rate) if ws.hourly_cost_rate is not None else None,
        "hourly_cost_currency": ws.hourly_cost_currency,
    }


@router.get("/workspaces/members")
def list_members(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    rows = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.workspace_id == ctx.workspace.id)
        .order_by(Membership.created_at.asc())
    ).all()
    return {
        "members": [
            {
                "membership_id": str(m.id),
                "user_id": str(u.id),
                "full_name": u.full_name,
                "email": u.email,
                "role": m.role,
                "is_hr_authorized": m.is_hr_authorized,
            }
            for m, u in rows
        ]
    }


@router.patch("/workspaces/members/{user_id}")
def update_member_role(
    user_id: uuid.UUID,
    body: MembershipUpdateIn,
    ctx: AuthContext = Depends(require_min_role("admin")),
    db: Session = Depends(get_db),
):
    mem = db.execute(
        select(Membership).where(and_(Membership.workspace_id == ctx.workspace.id, Membership.user_id == user_id))
    ).scalar_one_or_none()
    if mem is None:
        raise HTTPException(status_code=404, detail={"code": "MEMBER_NOT_FOUND", "message": "Üye bulunamadı."})
    if body.role in ("owner", "admin", "editor", "reader", "guest"):
        if body.role == "owner" and ctx.role != "owner":
            raise HTTPException(status_code=403, detail={"code": "OWNER_ONLY", "message": "Sahip rolünü yalnız alan sahibi atayabilir."})
        mem.role = body.role
    if body.is_hr_authorized is not None:
        mem.is_hr_authorized = body.is_hr_authorized
    mem.version += 1
    log_audit(
        db,
        action="membership.updated",
        entity_type="membership",
        entity_id=str(mem.id),
        workspace_id=ctx.workspace.id,
        actor_user_id=ctx.user.id,
        metadata={"role": mem.role, "is_hr_authorized": mem.is_hr_authorized},
    )
    db.commit()
    return {"user_id": str(user_id), "role": mem.role, "is_hr_authorized": mem.is_hr_authorized}


@router.post("/workspaces/invitations", status_code=201)
def create_invitation(
    body: InvitationCreateIn,
    ctx: AuthContext = Depends(require_min_role("admin")),
    db: Session = Depends(get_db),
):
    if body.role not in ("admin", "editor", "reader", "guest"):
        raise HTTPException(status_code=400, detail={"code": "INVALID_ROLE", "message": "Geçersiz davet rolü."})
    raw = generate_token(24)
    inv = Invitation(
        workspace_id=ctx.workspace.id,
        email=body.email.strip().lower(),
        role=body.role,
        is_hr_authorized=body.is_hr_authorized,
        token_hash=hash_token(raw),
        invited_by=ctx.user.id,
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
    )
    db.add(inv)
    log_audit(
        db,
        action="invitation.created",
        entity_type="invitation",
        entity_id=str(inv.id),
        workspace_id=ctx.workspace.id,
        actor_user_id=ctx.user.id,
    )
    db.commit()
    return {
        "invitation_id": str(inv.id),
        "role": inv.role,
        "expires_at": inv.expires_at.isoformat(),
        "invite_token": raw,
        "notice": "Harici e-posta gönderimi kullanıcı onayı olmadan otomatik başlatılmaz; davet bağlantısını paylaşabilirsiniz.",
    }


@router.post("/workspaces/invitations/accept")
def accept_invitation(
    body: InvitationAcceptIn,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    inv = db.execute(
        select(Invitation).where(
            and_(
                Invitation.token_hash == hash_token(body.token),
                Invitation.accepted_at.is_(None),
                Invitation.expires_at > now,
            )
        )
    ).scalar_one_or_none()
    if inv is None:
        raise HTTPException(status_code=404, detail={"code": "INVITATION_INVALID", "message": "Davet geçersiz veya süresi dolmuş."})

    existing = db.execute(
        select(Membership).where(and_(Membership.workspace_id == inv.workspace_id, Membership.user_id == ctx.user.id))
    ).scalar_one_or_none()
    if existing is None:
        mem = Membership(
            workspace_id=inv.workspace_id,
            user_id=ctx.user.id,
            role=inv.role,
            is_hr_authorized=inv.is_hr_authorized,
        )
        db.add(mem)
    inv.accepted_at = now
    ctx.session.active_workspace_id = inv.workspace_id
    set_rls_context(db, user_id=ctx.user.id, workspace_id=inv.workspace_id, is_hr=inv.is_hr_authorized)
    if db.execute(select(Preference).where(and_(Preference.workspace_id == inv.workspace_id, Preference.user_id == ctx.user.id))).scalar_one_or_none() is None:
        db.add(Preference(workspace_id=inv.workspace_id, user_id=ctx.user.id))
    if db.execute(select(NotificationPreference).where(and_(NotificationPreference.workspace_id == inv.workspace_id, NotificationPreference.user_id == ctx.user.id))).scalar_one_or_none() is None:
        db.add(NotificationPreference(workspace_id=inv.workspace_id, user_id=ctx.user.id))
    db.commit()
    ws = db.get(Workspace, inv.workspace_id)
    return {"accepted": True, "workspace_id": str(ws.id), "workspace_name": ws.name, "role": inv.role}


@router.delete("/workspaces/{workspace_id}")
def delete_workspace(
    workspace_id: uuid.UUID,
    ctx: AuthContext = Depends(require_min_role("owner")),
    db: Session = Depends(get_db),
):
    """Çalışma alanı silinince cihaz erişimleri ve paylaşımlar anında geçersizleşir (KABUL.md)."""
    if workspace_id != ctx.workspace.id:
        raise HTTPException(status_code=403, detail={"code": "WORKSPACE_MISMATCH", "message": "Yalnız aktif olduğunuz ve sahibi olduğunuz alanı silebilirsiniz."})
    now = datetime.now(timezone.utc)
    # Cihaz ve paylaşımları açıkça iptal et, ardından cascade sil
    devs = db.execute(select(Device).where(Device.workspace_id == workspace_id)).scalars().all()
    for d in devs:
        d.revoked_at = now
    shares = db.execute(select(Share).where(Share.workspace_id == workspace_id)).scalars().all()
    for sh in shares:
        sh.revoked_at = now
    db.add(
        DeletionJob(
            workspace_id=workspace_id,
            target_type="workspace",
            target_id=workspace_id,
            requested_by=ctx.user.id,
            status="completed",
            summary_json={"revoked_devices": len(devs), "revoked_shares": len(shares)},
            completed_at=now,
        )
    )
    ws = db.get(Workspace, workspace_id)
    db.delete(ws)
    db.commit()
    return {"deleted": True, "revoked_devices": len(devs), "revoked_shares": len(shares)}
