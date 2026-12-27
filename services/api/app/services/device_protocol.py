"""Deneyap Kart masaüstü toplantı saati haberleşme protokolü ve program üretici."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    AlertEvent,
    Device,
    DeviceReceipt,
    DeviceSchedule,
    Meeting,
    Occurrence,
    Workspace,
)
from app.security import to_lcd_ascii


MAX_PAYLOAD_BYTES = 14000


def _quiet_windows_utc(
    quiet_hours: list[dict[str, Any]],
    tz_name: str,
    now_utc: datetime,
    horizon_utc: datetime,
) -> list[list[int]]:
    """Kullanıcının yerel sessiz saat aralıklarını UTC Unix saniye çiftlerine dönüştürür."""
    if not quiet_hours:
        return []
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("Europe/Istanbul")

    windows: list[list[int]] = []
    local_now = now_utc.astimezone(tz)
    for day_offset in (-1, 0, 1, 2):
        base_day = (local_now + timedelta(days=day_offset)).date()
        for q in quiet_hours:
            start_s = q.get("start")
            end_s = q.get("end")
            if not start_s or not end_s or ":" not in start_s or ":" not in end_s:
                continue
            sh, sm = [int(x) for x in start_s.split(":")[:2]]
            eh, em = [int(x) for x in end_s.split(":")[:2]]
            s_local = datetime(base_day.year, base_day.month, base_day.day, sh, sm, tzinfo=tz)
            e_local = datetime(base_day.year, base_day.month, base_day.day, eh, em, tzinfo=tz)
            if e_local <= s_local:
                e_local += timedelta(days=1)
            s_utc = s_local.astimezone(timezone.utc)
            e_utc = e_local.astimezone(timezone.utc)
            if e_utc > now_utc and s_utc < horizon_utc:
                windows.append([int(s_utc.timestamp()), int(e_utc.timestamp())])
    windows.sort()
    return windows


def is_in_quiet_window(now_ts: int, quiet_windows: list[list[int]]) -> bool:
    return any(s <= now_ts < e for s, e in quiet_windows)


def _stable_alert_id(occ_id: uuid.UUID, start_ts: int, alert_type: str, minutes_before: int) -> str:
    """Saat değişmedikçe etiket düzenlemesinde değişmeyen deterministik alarm kimliği.

    DENEYAP.md: 'Saat değişmedikçe etiket düzenlemesi alarm kimliklerini yenilemesin.'
    """
    raw = f"{occ_id}:{start_ts}:{alert_type}:{minutes_before}"
    short = hashlib.sha1(raw.encode("ascii")).hexdigest()[:8]
    prefix = {"prep": "a15", "soon": "a05", "urgent": "a01", "start": "a00"}.get(alert_type, "al")
    return f"{prefix}_{short}"


def _privacy_safe_label(device: Device, meeting: Meeting, occ: Occurrence) -> str:
    """LCD başlığı gizlilik kuralı:

    DENEYAP.md:
    - Varsayılan 'Toplanti'.
    - Açık tercihle (lcd_show_alias=True) kısa güvenli rumuz ver.
    - Mülakat ve özel olayda DAİMA genel başlık ('Toplanti').
    - Kartta ses, katılımcı, transkript, davet bağlantısı veya şirket sırları bulunmaz.
    """
    if meeting.is_hr_interview or meeting.visibility in ("private", "hr_interview"):
        return "Toplanti"
    if not device.lcd_show_alias:
        return "Toplanti"
    alias = occ.lcd_alias_override or meeting.lcd_alias or occ.title_override or meeting.title
    return to_lcd_ascii(alias, 16)


def build_device_schedule_payload(
    db: Session,
    device: Device,
    *,
    now_utc: Optional[datetime] = None,
) -> tuple[dict[str, Any], str, int]:
    """Cihaz için tam 24 saatlik (en fazla 32 olay, boyut kontrollü) program üretir.

    Returns: (payload_dict, etag, effective_window_hours)
    """
    settings = get_settings()
    now = now_utc or datetime.now(timezone.utc)
    now_ts = int(now.timestamp())
    ws = db.get(Workspace, device.workspace_id)
    tz_name = ws.default_timezone if ws else "Europe/Istanbul"

    window_hours = settings.device_schedule_window_hours
    max_events = settings.device_schedule_max_events
    horizon = now + timedelta(hours=window_hours)

    # Cihazın kapsamındaki yaklaşan / devam eden / yeni biten (15 dk içinde) olayları getir
    q = (
        select(Occurrence, Meeting)
        .join(Meeting, Occurrence.meeting_id == Meeting.id)
        .where(
            and_(
                Occurrence.workspace_id == device.workspace_id,
                Occurrence.end_at >= now - timedelta(minutes=15),
                Occurrence.start_at <= horizon,
                Occurrence.status != "cancelled",
                Meeting.status != "cancelled",
            )
        )
        .order_by(Occurrence.start_at.asc())
        .limit(max_events)
    )
    rows = db.execute(q).all()

    # Cihazın aktif mute/snooze/dismiss durumlarını al
    recent_cmds = (
        db.execute(
            select(AlertEvent)
            .where(
                and_(
                    AlertEvent.device_id == device.id,
                    AlertEvent.expires_at > now,
                    AlertEvent.status.in_(["pending", "sent", "applied"]),
                )
            )
            .order_by(AlertEvent.created_at.asc())
        )
        .scalars()
        .all()
    )

    dismissed_occs: set[uuid.UUID] = set()
    snooze_by_occ: dict[uuid.UUID, int] = {}
    commands_out: list[dict[str, Any]] = []

    quiet_windows = _quiet_windows_utc(device.quiet_hours or [], tz_name, now, horizon)
    in_quiet_now = is_in_quiet_window(now_ts, quiet_windows)

    for cmd in recent_cmds:
        if cmd.command_type == "dismiss" and cmd.occurrence_id:
            dismissed_occs.add(cmd.occurrence_id)
        elif cmd.command_type == "snooze" and cmd.occurrence_id:
            until_ts = int(cmd.payload_json.get("snooze_until", 0))
            if until_ts > now_ts:
                snooze_by_occ[cmd.occurrence_id] = max(snooze_by_occ.get(cmd.occurrence_id, 0), until_ts)

        if cmd.status in ("pending", "sent"):
            # Sessiz saat veya iptal test komutunu engeller (DENEYAP.md)
            if cmd.command_type == "test" and (in_quiet_now or device.muted):
                cmd.status = "blocked_quiet"
                continue
            commands_out.append(
                {
                    "id": str(cmd.id),
                    "type": cmd.command_type,
                    "occurrence_id": str(cmd.occurrence_id) if cmd.occurrence_id else None,
                    "expires_at": int(cmd.expires_at.timestamp()),
                    "payload": cmd.payload_json or {},
                }
            )
            cmd.status = "sent"

    # Cihazdan gelen makbuzlarda dismiss/snooze varsa onları da yansıt
    receipts = (
        db.execute(
            select(DeviceReceipt)
            .where(
                and_(
                    DeviceReceipt.device_id == device.id,
                    DeviceReceipt.received_at >= now - timedelta(hours=24),
                    DeviceReceipt.kind.in_(["dismissed", "snoozed"]),
                )
            )
            .order_by(DeviceReceipt.received_at.asc())
        )
        .scalars()
        .all()
    )
    for rec in receipts:
        if not rec.occurrence_id:
            continue
        try:
            oid = uuid.UUID(rec.occurrence_id)
        except ValueError:
            continue
        if rec.kind == "dismissed":
            dismissed_occs.add(oid)
        elif rec.kind == "snoozed":
            snooze_by_occ[oid] = max(snooze_by_occ.get(oid, 0), rec.device_at + 300)

    enabled_alerts = [a for a in (device.alerts_config or []) if a.get("enabled", True)]
    if not enabled_alerts:
        enabled_alerts = [
            {"minutes_before": 15, "type": "prep"},
            {"minutes_before": 5, "type": "soon"},
            {"minutes_before": 1, "type": "urgent"},
            {"minutes_before": 0, "type": "start"},
        ]

    events_out: list[dict[str, Any]] = []
    for occ, mtg in rows:
        if device.shared_scope == "own" and mtg.created_by != device.owner_user_id:
            continue
        if device.shared_scope == "selected" and str(mtg.id) not in (device.selected_meeting_ids or []):
            continue

        start_ts = int(occ.start_at.timestamp())
        end_ts = int(occ.end_at.timestamp())
        occ_alerts_src = occ.alerts_config if occ.alerts_config else enabled_alerts
        alerts_list = []
        for a in occ_alerts_src:
            mb = int(a.get("minutes_before", 0))
            atype = str(a.get("type", "start"))
            at_ts = start_ts - mb * 60
            alerts_list.append(
                {
                    "id": _stable_alert_id(occ.id, start_ts, atype, mb),
                    "at": at_ts,
                    "type": atype,
                }
            )
        alerts_list.sort(key=lambda x: x["at"])

        snooze_u = snooze_by_occ.get(occ.id)
        if snooze_u and snooze_u >= end_ts:
            snooze_u = None

        events_out.append(
            {
                "id": str(occ.id),
                "rev": occ.version,
                "label": _privacy_safe_label(device, mtg, occ),
                "start": start_ts,
                "end": end_ts,
                "state": occ.status,  # scheduled | live | ended
                "dismissed": occ.id in dismissed_occs,
                "snooze_until": snooze_u,
                "alerts": alerts_list,
            }
        )

    # Yükü ölç, aşım varsa pencereyi kısalt (DENEYAP.md)
    effective_hours = window_hours
    valid_until_ts = int((now + timedelta(hours=effective_hours)).timestamp())

    def make_payload(ev_slice: list[dict[str, Any]], vu_ts: int) -> dict[str, Any]:
        return {
            "v": 1,
            "revision": device.schedule_revision,
            "server_time": now_ts,
            "valid_until": vu_ts,
            "quiet": quiet_windows,
            "muted": bool(device.muted),
            "events": ev_slice,
            "commands": commands_out,
        }

    payload = make_payload(events_out, valid_until_ts)
    while len(json.dumps(payload, separators=(",", ":")).encode("utf-8")) > MAX_PAYLOAD_BYTES and len(events_out) > 1:
        events_out = events_out[:-1]
        effective_hours = max(4, effective_hours // 2)
        valid_until_ts = int((now + timedelta(hours=effective_hours)).timestamp())
        payload = make_payload(events_out, valid_until_ts)

    # ETag: server_time ve valid_until hariç içerik + revizyon özeti -> aynı program 304 döndürür
    etag_basis = {
        "v": 1,
        "revision": device.schedule_revision,
        "quiet": quiet_windows,
        "muted": bool(device.muted),
        "events": events_out,
        "commands": commands_out,
    }
    etag_hash = hashlib.sha256(
        json.dumps(etag_basis, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:20]
    etag = f'"{device.schedule_revision}-{etag_hash}"'
    return payload, etag, effective_hours


def bump_workspace_device_revisions(db: Session, workspace_id: uuid.UUID) -> int:
    """Toplantı oluşturma/düzenleme/iptalinde çalışma alanındaki cihazların program revizyonunu artırır."""
    devices = (
        db.execute(
            select(Device).where(
                and_(Device.workspace_id == workspace_id, Device.revoked_at.is_(None))
            )
        )
        .scalars()
        .all()
    )
    for d in devices:
        d.schedule_revision += 1
        d.version += 1
    return len(devices)


def snapshot_device_schedule(
    db: Session,
    device: Device,
    payload: dict[str, Any],
    etag: str,
    effective_hours: int,
) -> DeviceSchedule:
    sched = DeviceSchedule(
        workspace_id=device.workspace_id,
        device_id=device.id,
        revision=device.schedule_revision,
        etag=etag,
        payload_json=payload,
        valid_until=datetime.fromtimestamp(payload["valid_until"], tz=timezone.utc),
        truncated_window_hours=effective_hours,
        event_count=len(payload.get("events", [])),
    )
    db.add(sched)
    return sched
