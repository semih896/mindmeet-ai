"""Deneyap Kart masaüstü toplantı saati eşleştirme, program teslimi, makbuz ve web kontrolleri."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db, set_rls_context
from app.deps import AuthContext, log_audit, require_auth, require_min_role
from app.models import (
    AlertEvent,
    Bookmark,
    Device,
    DeviceReceipt,
    DeviceSchedule,
    Meeting,
    Notification,
    Occurrence,
    PairingRequest,
)
from app.security import (
    check_rate_limit,
    decrypt_secret,
    encrypt_secret,
    generate_token,
    generate_user_code,
    hash_device_token,
    hash_token,
)
from app.services.device_protocol import (
    build_device_schedule_payload,
    is_in_quiet_window,
    snapshot_device_schedule,
    _quiet_windows_utc,
)

router = APIRouter(prefix="/api/v1", tags=["devices"])


# --- Şemalar ---


class PairPollIn(BaseModel):
    device_code: str = Field(min_length=8, max_length=256)


class DeviceClaimIn(BaseModel):
    user_code: str = Field(min_length=4, max_length=16)
    name: str = Field(default="Çalışma masası", min_length=2, max_length=120)
    shared_scope: Literal["own", "workspace", "selected"] = "workspace"
    selected_meeting_ids: list[str] = Field(default_factory=list)
    lcd_show_alias: bool = False


class DeviceUpdateIn(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    shared_scope: Optional[Literal["own", "workspace", "selected"]] = None
    selected_meeting_ids: Optional[list[str]] = None
    lcd_show_alias: Optional[bool] = None
    quiet_hours: Optional[list[dict[str, str]]] = None
    muted: Optional[bool] = None
    alerts_config: Optional[list[dict[str, Any]]] = None


class DeviceEventIn(BaseModel):
    event_id: str = Field(min_length=2, max_length=80)
    occurrence_id: Optional[str] = None
    alert_id: Optional[str] = None
    command_id: Optional[str] = None
    revision: int = 0
    kind: Literal["received", "played", "muted", "dismissed", "snoozed", "marked", "failed"]
    at: int = Field(ge=0)


class DeviceCommandIn(BaseModel):
    occurrence_id: Optional[uuid.UUID] = None
    minutes: int = Field(default=5, ge=1, le=30)


def _resolve_device_from_bearer(db: Session, authorization: Optional[str]) -> Device:
    """Cihazı YALNIZ Bearer belirtecinden çözer; istemcinin ilettiği ID'ye güvenmez (DENEYAP.md)."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "DEVICE_TOKEN_REQUIRED", "message": "Cihaz kimlik doğrulama belirteci gerekli."},
        )
    raw = authorization.split(" ", 1)[1].strip()
    if not raw:
        raise HTTPException(status_code=401, detail={"code": "DEVICE_TOKEN_EMPTY", "message": "Boş cihaz belirteci."})

    # Cihaz token doğrulaması için transaction-local device scope
    set_rls_context(db, bypass_mode="device")
    th = hash_device_token(raw)
    dev = db.execute(select(Device).where(Device.token_hash == th)).scalar_one_or_none()
    if dev is None or dev.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "DEVICE_REVOKED_OR_INVALID", "message": "Cihaz belirteci geçersiz veya iptal edilmiş; yeniden eşleştirme gerekli."},
        )
    set_rls_context(db, workspace_id=dev.workspace_id, bypass_mode="device")
    return dev


# =============================================================================
# 1. CİHAZ TARAFI UÇ NOKTALARI (Deneyap Kart & Python Simülatör aynı sözleşme)
# =============================================================================


@router.post("/device/pair/start", status_code=201)
def device_pair_start(request: Request, db: Session = Depends(get_db)):
    """Kart için tek kullanımlık 8 karakterli kullanıcı kodu, gizli device_code ve 5 dk ömür üretir."""
    ip = request.client.host if request.client else "unknown"
    if not check_rate_limit(f"pair_start:{ip}", max_hits=30, window_seconds=300):
        raise HTTPException(status_code=429, detail={"code": "RATE_LIMITED", "message": "Çok fazla eşleştirme isteği."})

    settings = get_settings()
    user_code = generate_user_code(8)
    device_code = generate_token(32)
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=settings.device_pair_ttl_seconds)

    pr = PairingRequest(
        user_code=user_code,
        device_code_hash=hash_device_token(device_code),
        status="pending",
        max_attempts=settings.device_pair_max_attempts,
        expires_at=expires_at,
    )
    db.add(pr)
    db.commit()
    return {
        "user_code": user_code,
        "device_code": device_code,
        "expires_in": settings.device_pair_ttl_seconds,
        "expires_at": expires_at.isoformat(),
        "poll_interval": 3,
    }


@router.post("/device/pair/poll")
def device_pair_poll(body: PairPollIn, request: Request, db: Session = Depends(get_db)):
    """Kart gizli device_code ile onay sonrası TEK SEFERLİK cihaz belirtecini atomik olarak alır."""
    ip = request.client.host if request.client else "unknown"
    if not check_rate_limit(f"pair_poll:{ip}", max_hits=120, window_seconds=300):
        raise HTTPException(status_code=429, detail={"code": "RATE_LIMITED", "message": "Sorgu sınırı aşıldı."})

    now = datetime.now(timezone.utc)
    dhash = hash_device_token(body.device_code)

    # Yarış koşuluna karşı satır kilidi (FOR UPDATE) ile atomik işlem
    pr = db.execute(
        select(PairingRequest).where(PairingRequest.device_code_hash == dhash).with_for_update()
    ).scalar_one_or_none()
    if pr is None:
        raise HTTPException(status_code=404, detail={"code": "PAIRING_NOT_FOUND", "message": "Eşleştirme isteği bulunamadı."})

    pr.attempts += 1
    if pr.expires_at <= now:
        pr.status = "expired"
        pr.raw_device_token_enc = None
        db.commit()
        raise HTTPException(status_code=410, detail={"code": "PAIRING_EXPIRED", "message": "Eşleştirme kodunun süresi doldu."})

    if pr.attempts > pr.max_attempts * 6:
        db.commit()
        raise HTTPException(status_code=429, detail={"code": "PAIRING_TOO_MANY_POLLS", "message": "Çok fazla yoklama denemesi."})

    if pr.status == "pending":
        db.commit()
        return {"status": "pending", "expires_at": pr.expires_at.isoformat()}

    if pr.status == "claimed" and pr.raw_device_token_enc:
        raw_token = decrypt_secret(pr.raw_device_token_enc)
        # Tek seferlik teslimat: şifreli kopyayı derhal temizle!
        pr.raw_device_token_enc = None
        pr.status = "completed"
        db.commit()
        return {
            "status": "approved",
            "device_id": str(pr.device_id),
            "device_token": raw_token,
        }

    db.commit()
    raise HTTPException(status_code=409, detail={"code": "PAIRING_ALREADY_CONSUMED", "message": "Cihaz belirteci zaten teslim edildi."})


@router.get("/device/schedule")
async def device_get_schedule(
    request: Request,
    response: Response,
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    if_none_match: Optional[str] = Header(default=None, alias="If-None-Match"),
    wait: int = Query(default=0, ge=0, le=25),
    rssi: Optional[int] = Query(default=None),
    firmware: Optional[str] = Query(default=None, max_length=48),
    clock_valid: Optional[bool] = Query(default=None),
    lcd_present: Optional[bool] = Query(default=None),
    applied_rev: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Cihaz tam 24 saatlik programını ETag/304 ve en fazla 25 sn uzun yoklama (long-poll) ile alır."""
    settings = get_settings()
    wait_sec = min(wait, settings.device_long_poll_max_seconds)
    dev = _resolve_device_from_bearer(db, authorization)

    now = datetime.now(timezone.utc)
    dev.last_seen_at = now
    if rssi is not None:
        dev.rssi = rssi
    if firmware:
        dev.firmware_version = firmware[:48]
    if clock_valid is not None:
        dev.clock_valid = clock_valid
    if lcd_present is not None:
        dev.lcd_present = lcd_present
    if applied_rev is not None:
        dev.last_applied_revision = applied_rev

    payload, etag, eff_hours = build_device_schedule_payload(db, dev, now_utc=now)

    # Uzun yoklama: içerik değişmemişse en fazla 25 sn bekle, değişiklik gelirse hemen dön
    if if_none_match and if_none_match.strip() == etag and wait_sec > 0:
        db.commit()
        deadline = asyncio.get_event_loop().time() + wait_sec
        while asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(1.0)
            db.expire_all()
            set_rls_context(db, workspace_id=dev.workspace_id, bypass_mode="device")
            dev = db.get(Device, dev.id)
            if dev is None or dev.revoked_at is not None:
                raise HTTPException(status_code=401, detail={"code": "DEVICE_REVOKED", "message": "Cihaz iptal edildi."})
            now = datetime.now(timezone.utc)
            payload, etag, eff_hours = build_device_schedule_payload(db, dev, now_utc=now)
            if etag != if_none_match.strip():
                break

    # 304 Not Modified: yenilenmiş X-Valid-Until başlığı ile
    if if_none_match and if_none_match.strip() == etag:
        dev.last_seen_at = datetime.now(timezone.utc)
        db.commit()
        return Response(
            status_code=status.HTTP_304_NOT_MODIFIED,
            headers={
                "ETag": etag,
                "X-Valid-Until": str(payload["valid_until"]),
                "X-Server-Time": str(payload["server_time"]),
                "Cache-Control": "no-store",
            },
        )

    dev.last_schedule_delivered_at = datetime.now(timezone.utc)
    snapshot_device_schedule(db, dev, payload, etag, eff_hours)
    db.commit()

    response.headers["ETag"] = etag
    response.headers["X-Valid-Until"] = str(payload["valid_until"])
    response.headers["X-Server-Time"] = str(payload["server_time"])
    response.headers["Cache-Control"] = "no-store"
    return payload


@router.post("/device/events")
def device_post_event(
    body: DeviceEventIn,
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    db: Session = Depends(get_db),
):
    """Cihaz makbuzlarını (received, played, muted, dismissed, snoozed, marked, failed) tekilleştirerek kaydeder."""
    dev = _resolve_device_from_bearer(db, authorization)
    now = datetime.now(timezone.utc)
    dev.last_seen_at = now
    if body.revision > dev.last_applied_revision:
        dev.last_applied_revision = body.revision

    # event_id ile tekilleştirme (ON CONFLICT DO NOTHING RETURNING id)
    stmt = (
        pg_insert(DeviceReceipt)
        .values(
            id=uuid.uuid4(),
            workspace_id=dev.workspace_id,
            device_id=dev.id,
            event_id=body.event_id,
            occurrence_id=body.occurrence_id,
            alert_id=body.alert_id,
            revision=body.revision,
            kind=body.kind,
            device_at=body.at,
            received_at=now,
        )
        .on_conflict_do_nothing(index_elements=["device_id", "event_id"])
        .returning(DeviceReceipt.id)
    )
    inserted_id = db.execute(stmt).scalar_one_or_none()
    deduped = inserted_id is None

    # Komut makbuzuysa ilgili AlertEvent durumunu 'applied' yap
    if body.command_id:
        try:
            cid = uuid.UUID(body.command_id)
            cmd = db.execute(select(AlertEvent).where(and_(AlertEvent.id == cid, AlertEvent.device_id == dev.id))).scalar_one_or_none()
            if cmd:
                cmd.status = "applied" if body.kind != "failed" else "expired"
        except ValueError:
            pass

    # 'received' makbuzu ilgili bildirimleri 'device_received' durumuna yükseltir
    if body.kind == "received" and body.occurrence_id:
        notifs = db.execute(
            select(Notification).where(
                and_(
                    Notification.workspace_id == dev.workspace_id,
                    Notification.channel == "device",
                    Notification.delivery_status == "sent",
                )
            )
        ).scalars().all()
        for n in notifs:
            n.delivery_status = "device_received"

    # Canlı görüşmede GPKEY ile zaman damgalı işaret ('marked') geldiyse Bookmark ekle (kayıt başlatmaz!)
    if body.kind == "marked" and body.occurrence_id and not deduped:
        try:
            oid = uuid.UUID(body.occurrence_id)
            occ = db.get(Occurrence, oid)
            if occ and occ.workspace_id == dev.workspace_id:
                start_ref = occ.started_at or occ.start_at
                at_ms = max(0, int((body.at - int(start_ref.timestamp())) * 1000))
                db.add(
                    Bookmark(
                        workspace_id=dev.workspace_id,
                        meeting_id=occ.meeting_id,
                        occurrence_id=occ.id,
                        user_id=dev.owner_user_id,
                        at_ms=at_ms,
                        label="Masa saati GPKEY işareti",
                        source="device",
                    )
                )
        except ValueError:
            pass

    # Cihaz üzerinden erteleme/susturma geldiyse revizyonu güncel tut
    if body.kind in ("dismissed", "snoozed") and not deduped:
        dev.schedule_revision += 1

    db.commit()
    return {
        "accepted": True,
        "deduplicated": deduped,
        "event_id": body.event_id,
        "disclaimer": "Kartın yanıtı fiziksel çıkışın çalıştığını gösterir, sesi insanın duyduğunu doğrulamaz.",
    }


# =============================================================================
# 2. WEB TARAFI CİHAZ YÖNETİMİ (/cihazlar ekranı)
# =============================================================================


@router.post("/devices/claim", status_code=201)
def claim_device(
    body: DeviceClaimIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Yetkili kullanıcı 8 karakterli LCD kodunu girerek cihazı çalışma alanına bağlar."""
    now = datetime.now(timezone.utc)
    code_norm = body.user_code.strip().upper().replace("-", "").replace(" ", "")

    pr = db.execute(
        select(PairingRequest).where(PairingRequest.user_code == code_norm).with_for_update()
    ).scalar_one_or_none()
    if pr is None:
        raise HTTPException(status_code=404, detail={"code": "USER_CODE_NOT_FOUND", "message": "Eşleştirme kodu bulunamadı. LCD'deki 8 karakterli kodu kontrol edin."})
    if pr.expires_at <= now:
        pr.status = "expired"
        db.commit()
        raise HTTPException(status_code=410, detail={"code": "USER_CODE_EXPIRED", "message": "Eşleştirme kodunun 5 dakikalık süresi doldu. Karttan yeni kod üretin."})
    if pr.status != "pending":
        raise HTTPException(status_code=409, detail={"code": "USER_CODE_USED", "message": "Bu eşleştirme kodu zaten kullanılmış."})

    raw_device_token = generate_token(36)
    dev = Device(
        workspace_id=ctx.workspace.id,
        owner_user_id=ctx.user.id,
        name=body.name.strip(),
        token_hash=hash_device_token(raw_device_token),
        shared_scope=body.shared_scope,
        selected_meeting_ids=body.selected_meeting_ids,
        lcd_show_alias=body.lcd_show_alias,
    )
    db.add(dev)
    db.flush()

    pr.status = "claimed"
    pr.device_id = dev.id
    pr.workspace_id = ctx.workspace.id
    pr.claimed_by = ctx.user.id
    pr.raw_device_token_enc = encrypt_secret(raw_device_token)

    log_audit(db, action="device.claimed", entity_type="device", entity_id=str(dev.id), workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id)
    db.commit()
    return {
        "device_id": str(dev.id),
        "name": dev.name,
        "status": "claimed",
        "message": "Cihaz onaylandı. Deneyap Kart sonraki yoklamada kimliğini otomatik alacak.",
    }


@router.get("/devices")
def list_devices(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    devs = db.execute(
        select(Device)
        .where(and_(Device.workspace_id == ctx.workspace.id, Device.revoked_at.is_(None)))
        .order_by(Device.created_at.asc())
    ).scalars().all()

    out = []
    for d in devs:
        receipts = db.execute(
            select(DeviceReceipt)
            .where(DeviceReceipt.device_id == d.id)
            .order_by(DeviceReceipt.received_at.desc())
            .limit(20)
        ).scalars().all()
        cmds = db.execute(
            select(AlertEvent)
            .where(AlertEvent.device_id == d.id)
            .order_by(AlertEvent.created_at.desc())
            .limit(15)
        ).scalars().all()
        # Süresi geçmiş bekleyen komutları işaretle
        for c in cmds:
            if c.status in ("pending", "sent") and c.expires_at <= now:
                c.status = "expired"
        last_sched = db.execute(
            select(DeviceSchedule)
            .where(DeviceSchedule.device_id == d.id)
            .order_by(DeviceSchedule.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        preview_payload, _etag, eff_hours = build_device_schedule_payload(db, d, now_utc=now)
        online = bool(d.last_seen_at and (now - d.last_seen_at).total_seconds() < 180)
        out.append(
            {
                "id": str(d.id),
                "name": d.name,
                "owner_user_id": str(d.owner_user_id),
                "shared_scope": d.shared_scope,
                "lcd_show_alias": d.lcd_show_alias,
                "quiet_hours": d.quiet_hours,
                "muted": d.muted,
                "alerts_config": d.alerts_config,
                "firmware_version": d.firmware_version,
                "rssi": d.rssi,
                "clock_valid": d.clock_valid,
                "lcd_present": d.lcd_present,
                "online": online,
                "last_seen_at": d.last_seen_at.isoformat() if d.last_seen_at else None,
                "last_schedule_delivered_at": d.last_schedule_delivered_at.isoformat() if d.last_schedule_delivered_at else None,
                "schedule_revision": d.schedule_revision,
                "last_applied_revision": d.last_applied_revision,
                "effective_window_hours": eff_hours,
                "current_schedule_preview": preview_payload,
                "last_delivered_schedule": last_sched.payload_json if last_sched else None,
                "commands": [
                    {
                        "id": str(c.id),
                        "command_type": c.command_type,
                        "status": c.status,
                        "occurrence_id": str(c.occurrence_id) if c.occurrence_id else None,
                        "expires_at": c.expires_at.isoformat(),
                        "created_at": c.created_at.isoformat(),
                    }
                    for c in cmds
                ],
                "receipts": [
                    {
                        "id": str(r.id),
                        "event_id": r.event_id,
                        "occurrence_id": r.occurrence_id,
                        "alert_id": r.alert_id,
                        "revision": r.revision,
                        "kind": r.kind,
                        "device_at": r.device_at,
                        "received_at": r.received_at.isoformat(),
                    }
                    for r in receipts
                ],
                "offline_limitation_notice": (
                    "Saat geçerliyse kart son aldığı programı çevrimdışı uygular; "
                    "yeni iptaller, ertelemeler ve erişim iptalleri ancak bağlantı yeniden kurulunca karta ulaşır."
                ),
                "receipt_disclaimer": "Kartın yanıtı, alarmı duyduğunu doğrulamaz.",
            }
        )
    db.commit()
    return {"devices": out}


@router.patch("/devices/{device_id}")
def update_device(
    device_id: uuid.UUID,
    body: DeviceUpdateIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    dev = db.execute(select(Device).where(and_(Device.id == device_id, Device.workspace_id == ctx.workspace.id, Device.revoked_at.is_(None)))).scalar_one_or_none()
    if dev is None:
        raise HTTPException(status_code=404, detail={"code": "DEVICE_NOT_FOUND", "message": "Cihaz bulunamadı."})
    if body.name is not None:
        dev.name = body.name.strip()
    if body.shared_scope is not None:
        dev.shared_scope = body.shared_scope
    if body.selected_meeting_ids is not None:
        dev.selected_meeting_ids = body.selected_meeting_ids
    if body.lcd_show_alias is not None:
        dev.lcd_show_alias = body.lcd_show_alias
    if body.quiet_hours is not None:
        dev.quiet_hours = body.quiet_hours
    if body.muted is not None:
        dev.muted = body.muted
    if body.alerts_config is not None:
        dev.alerts_config = body.alerts_config
    dev.schedule_revision += 1
    dev.version += 1
    db.commit()
    return {"updated": True, "device_id": str(dev.id), "schedule_revision": dev.schedule_revision}


@router.post("/devices/{device_id}/test")
def test_device(
    device_id: uuid.UUID,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """En fazla 1 kısa bip, 30 sn ömürlü test komutu. Sessiz saatte veya susturmada engellenir!"""
    if ctx.workspace.is_demo:
        raise HTTPException(
            status_code=403,
            detail={"code": "DEMO_HARDWARE_DISABLED", "message": "Örnek alanda fiziksel cihaz testi kapalıdır; hızlandırılmış simülasyonu kullanabilirsiniz."},
        )
    dev = db.execute(select(Device).where(and_(Device.id == device_id, Device.workspace_id == ctx.workspace.id, Device.revoked_at.is_(None)))).scalar_one_or_none()
    if dev is None:
        raise HTTPException(status_code=404, detail={"code": "DEVICE_NOT_FOUND", "message": "Cihaz bulunamadı."})

    now = datetime.now(timezone.utc)
    now_ts = int(now.timestamp())
    q_wins = _quiet_windows_utc(dev.quiet_hours or [], ctx.workspace.default_timezone, now, now + timedelta(hours=1))
    if dev.muted or is_in_quiet_window(now_ts, q_wins):
        cmd = AlertEvent(
            workspace_id=ctx.workspace.id,
            device_id=dev.id,
            alert_id="test_blocked",
            command_type="test",
            scheduled_at=now,
            expires_at=now + timedelta(seconds=30),
            status="blocked_quiet",
            payload_json={"beeps": 1, "max_duration_ms": 120},
        )
        db.add(cmd)
        db.commit()
        raise HTTPException(
            status_code=409,
            detail={"code": "TEST_BLOCKED_QUIET_OR_MUTED", "message": "Cihaz susturulmuş veya sessiz saat içinde; test biplemesi engellendi."},
        )

    cmd = AlertEvent(
        workspace_id=ctx.workspace.id,
        device_id=dev.id,
        alert_id=f"test_{uuid.uuid4().hex[:8]}",
        command_type="test",
        scheduled_at=now,
        expires_at=now + timedelta(seconds=30),
        status="pending",
        payload_json={"beeps": 1, "max_duration_ms": 120},
    )
    db.add(cmd)
    dev.schedule_revision += 1
    db.commit()
    return {
        "command_id": str(cmd.id),
        "status": cmd.status,
        "expires_at": cmd.expires_at.isoformat(),
        "message": "1 kısa biplik test komutu (30 sn geçerli) sıraya alındı.",
    }


@router.post("/devices/{device_id}/snooze")
def snooze_device_occurrence(
    device_id: uuid.UUID,
    body: DeviceCommandIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Mevcut olayı 5 dk erteler — toplantı bitişini geçerse reddeder (DENEYAP.md)."""
    dev = db.execute(select(Device).where(and_(Device.id == device_id, Device.workspace_id == ctx.workspace.id, Device.revoked_at.is_(None)))).scalar_one_or_none()
    if dev is None:
        raise HTTPException(status_code=404, detail={"code": "DEVICE_NOT_FOUND", "message": "Cihaz bulunamadı."})

    now = datetime.now(timezone.utc)
    occ = (
        db.get(Occurrence, body.occurrence_id)
        if body.occurrence_id
        else db.execute(
            select(Occurrence)
            .where(and_(Occurrence.workspace_id == ctx.workspace.id, Occurrence.status == "scheduled", Occurrence.end_at > now))
            .order_by(Occurrence.start_at.asc())
        ).scalars().first()
    )
    if occ is None:
        raise HTTPException(status_code=404, detail={"code": "NO_ACTIVE_OCCURRENCE", "message": "Ertelenecek aktif toplantı bulunamadı."})

    snooze_until = now + timedelta(minutes=body.minutes)
    if snooze_until >= occ.end_at:
        raise HTTPException(
            status_code=409,
            detail={"code": "SNOOZE_EXCEEDS_MEETING_END", "message": "Erteleme zamanı toplantı bitişini geçtiği için reddedildi."},
        )

    cmd = AlertEvent(
        workspace_id=ctx.workspace.id,
        device_id=dev.id,
        occurrence_id=occ.id,
        alert_id=f"snooze_{uuid.uuid4().hex[:8]}",
        command_type="snooze",
        scheduled_at=now,
        expires_at=occ.end_at,
        status="pending",
        payload_json={"snooze_until": int(snooze_until.timestamp()), "minutes": body.minutes},
    )
    db.add(cmd)
    dev.schedule_revision += 1
    db.commit()
    return {"command_id": str(cmd.id), "snooze_until": snooze_until.isoformat(), "status": "pending"}


@router.post("/devices/{device_id}/dismiss")
def dismiss_device_occurrence(
    device_id: uuid.UUID,
    body: DeviceCommandIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    dev = db.execute(select(Device).where(and_(Device.id == device_id, Device.workspace_id == ctx.workspace.id, Device.revoked_at.is_(None)))).scalar_one_or_none()
    if dev is None:
        raise HTTPException(status_code=404, detail={"code": "DEVICE_NOT_FOUND", "message": "Cihaz bulunamadı."})

    now = datetime.now(timezone.utc)
    occ = (
        db.get(Occurrence, body.occurrence_id)
        if body.occurrence_id
        else db.execute(
            select(Occurrence)
            .where(and_(Occurrence.workspace_id == ctx.workspace.id, Occurrence.status == "scheduled", Occurrence.end_at > now))
            .order_by(Occurrence.start_at.asc())
        ).scalars().first()
    )
    if occ is None:
        raise HTTPException(status_code=404, detail={"code": "NO_ACTIVE_OCCURRENCE", "message": "Susturulacak toplantı bulunamadı."})

    cmd = AlertEvent(
        workspace_id=ctx.workspace.id,
        device_id=dev.id,
        occurrence_id=occ.id,
        alert_id=f"dismiss_{uuid.uuid4().hex[:8]}",
        command_type="dismiss",
        scheduled_at=now,
        expires_at=occ.end_at,
        status="pending",
        payload_json={"dismissed": True},
    )
    db.add(cmd)
    dev.schedule_revision += 1
    db.commit()
    return {"command_id": str(cmd.id), "occurrence_id": str(occ.id), "status": "pending"}


@router.post("/devices/{device_id}/mute")
def toggle_device_mute(
    device_id: uuid.UUID,
    muted: bool = Query(...),
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    dev = db.execute(select(Device).where(and_(Device.id == device_id, Device.workspace_id == ctx.workspace.id, Device.revoked_at.is_(None)))).scalar_one_or_none()
    if dev is None:
        raise HTTPException(status_code=404, detail={"code": "DEVICE_NOT_FOUND", "message": "Cihaz bulunamadı."})
    dev.muted = muted
    dev.schedule_revision += 1
    db.commit()
    return {"device_id": str(dev.id), "muted": dev.muted, "schedule_revision": dev.schedule_revision}


@router.delete("/devices/{device_id}")
def revoke_device(
    device_id: uuid.UUID,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Cihazı iptal eder; kart bir sonraki 401/403 yanıtında NVS önbelleğini ve kimliğini temizler."""
    dev = db.execute(select(Device).where(and_(Device.id == device_id, Device.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if dev is None:
        raise HTTPException(status_code=404, detail={"code": "DEVICE_NOT_FOUND", "message": "Cihaz bulunamadı."})
    dev.revoked_at = datetime.now(timezone.utc)
    log_audit(db, action="device.revoked", entity_type="device", entity_id=str(dev.id), workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id)
    db.commit()
    return {"revoked": True, "device_id": str(dev.id)}
