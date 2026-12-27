"""Takvim saat dilimi, DST, tekrar kuralı, çakışma denetimi, ICS ve Google/Microsoft adaptörleri."""
from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.relativedelta import relativedelta
from icalendar import Calendar, Event as ICalEvent
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Meeting, Occurrence


@dataclass
class ExpandedSlot:
    recurrence_index: int
    start_at: datetime  # UTC
    end_at: datetime    # UTC
    timezone: str
    local_start: str    # YYYY-MM-DDTHH:MM:SS


def validate_timezone(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ValueError(f"Geçersiz IANA zaman dilimi: {tz_name}") from exc


def parse_local_start(local_start_str: str) -> datetime:
    """Naive yerel ISO tarih-saat metnini çözümler."""
    cleaned = local_start_str.strip().replace("Z", "")
    if "+" in cleaned[10:]:
        cleaned = cleaned.split("+", 1)[0]
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return dt


def expand_occurrences(
    *,
    local_start_str: str,
    tz_name: str,
    duration_minutes: int,
    recurrence_rule: Optional[str] = None,
    max_count: int = 52,
) -> list[ExpandedSlot]:
    """Yerel başlangıç + IANA zaman dilimi + tekrar kuralını DST-doğru UTC dilimlerine açar.

    Örnek: Europe/Istanbul (sabit UTC+3) ile America/New_York (yaz saati değişen) arasında
    yerel saat 10:00 sabit tutulurken UTC karşılığı DST geçişinde otomatik doğru hesaplanır.
    """
    tz = validate_timezone(tz_name)
    base_local = parse_local_start(local_start_str)
    if duration_minutes <= 0 or duration_minutes > 1440:
        raise ValueError("Toplantı süresi 1 ile 1440 dakika arasında olmalıdır.")

    freq = None
    count = 1
    interval = 1
    until_dt: Optional[datetime] = None

    if recurrence_rule:
        parts = {}
        for token in recurrence_rule.strip().upper().split(";"):
            if "=" in token:
                k, v = token.split("=", 1)
                parts[k.strip()] = v.strip()
        freq = parts.get("FREQ")
        if freq not in (None, "DAILY", "WEEKLY", "MONTHLY"):
            raise ValueError(f"Desteklenmeyen tekrar sıklığı: {freq}")
        if "INTERVAL" in parts:
            interval = max(1, min(12, int(parts["INTERVAL"])))
        if "COUNT" in parts:
            count = max(1, min(max_count, int(parts["COUNT"])))
        elif freq:
            count = min(12, max_count)
        if "UNTIL" in parts:
            raw_until = parts["UNTIL"].rstrip("Z")
            until_dt = datetime.strptime(raw_until[:8], "%Y%m%d").replace(tzinfo=timezone.utc) + timedelta(days=1)
            if "COUNT" not in parts:
                count = max_count

    slots: list[ExpandedSlot] = []
    for idx in range(count):
        if idx == 0 or not freq:
            cur_local = base_local
        elif freq == "DAILY":
            cur_local = base_local + timedelta(days=idx * interval)
        elif freq == "WEEKLY":
            cur_local = base_local + timedelta(weeks=idx * interval)
        elif freq == "MONTHLY":
            cur_local = base_local + relativedelta(months=idx * interval)
        else:
            cur_local = base_local

        # Yerel saati IANA zaman dilimiyle bağla -> DST geçişlerini doğru uygula
        aware_start = cur_local.replace(tzinfo=tz)
        utc_start = aware_start.astimezone(timezone.utc)
        if until_dt and utc_start > until_dt:
            break
        utc_end = utc_start + timedelta(minutes=duration_minutes)
        slots.append(
            ExpandedSlot(
                recurrence_index=idx,
                start_at=utc_start,
                end_at=utc_end,
                timezone=tz_name,
                local_start=cur_local.strftime("%Y-%m-%dT%H:%M:%S"),
            )
        )
    return slots


def timezone_diff_info(
    *,
    meeting_tz: str,
    user_tz: str,
    reference_utc: datetime,
) -> dict[str, Any]:
    """Kullanıcı saat dilimi ile toplantı saat dilimi arasındaki farkı hesaplar."""
    mtz = validate_timezone(meeting_tz)
    utz = validate_timezone(user_tz)
    m_local = reference_utc.astimezone(mtz)
    u_local = reference_utc.astimezone(utz)
    m_off = m_local.utcoffset() or timedelta(0)
    u_off = u_local.utcoffset() or timedelta(0)
    diff_minutes = int((m_off - u_off).total_seconds() // 60)
    return {
        "meeting_timezone": meeting_tz,
        "user_timezone": user_tz,
        "meeting_local_time": m_local.isoformat(),
        "user_local_time": u_local.isoformat(),
        "offset_diff_minutes": diff_minutes,
        "has_diff": diff_minutes != 0,
        "dst_active_in_meeting_tz": bool(m_local.dst() and m_local.dst() != timedelta(0)),
        "dst_active_in_user_tz": bool(u_local.dst() and u_local.dst() != timedelta(0)),
    }


def detect_conflicts(
    db: Session,
    *,
    workspace_id,
    start_at: datetime,
    end_at: datetime,
    exclude_occurrence_id=None,
    exclude_meeting_id=None,
) -> list[dict[str, Any]]:
    """Kaydetmeden önce mevcut toplantılarla saat çakışmalarını bulur."""
    q = (
        select(Occurrence, Meeting)
        .join(Meeting, Occurrence.meeting_id == Meeting.id)
        .where(
            and_(
                Occurrence.workspace_id == workspace_id,
                Occurrence.status != "cancelled",
                Meeting.status != "cancelled",
                Occurrence.start_at < end_at,
                Occurrence.end_at > start_at,
            )
        )
        .order_by(Occurrence.start_at.asc())
    )
    if exclude_occurrence_id:
        q = q.where(Occurrence.id != exclude_occurrence_id)
    if exclude_meeting_id:
        q = q.where(Occurrence.meeting_id != exclude_meeting_id)

    rows = db.execute(q).all()
    return [
        {
            "occurrence_id": str(occ.id),
            "meeting_id": str(mtg.id),
            "title": occ.title_override or mtg.title,
            "start_at": occ.start_at.isoformat(),
            "end_at": occ.end_at.isoformat(),
            "timezone": occ.timezone,
        }
        for occ, mtg in rows
    ]


def export_occurrences_to_ics(
    occurrences_with_meetings: list[tuple[Occurrence, Meeting]],
    *,
    calendar_name: str = "MindMeet AI Takvimi",
) -> bytes:
    cal = Calendar()
    cal.add("prodid", "-//MindMeet AI//Sinir Tanimazlar//TR")
    cal.add("version", "2.0")
    cal.add("x-wr-calname", calendar_name)

    for occ, mtg in occurrences_with_meetings:
        ev = ICalEvent()
        ev.add("uid", f"{occ.id}@mindmeet.local")
        ev.add("summary", occ.title_override or mtg.title)
        ev.add("dtstart", occ.start_at.astimezone(timezone.utc))
        ev.add("dtend", occ.end_at.astimezone(timezone.utc))
        ev.add("dtstamp", datetime.now(timezone.utc))
        if mtg.description:
            ev.add("description", mtg.description)
        location = mtg.room_name or mtg.meeting_url or ""
        if location:
            ev.add("location", location)
        ev.add("status", "CANCELLED" if occ.status == "cancelled" else "CONFIRMED")
        cal.add_component(ev)

    return cal.to_ical()


def parse_ics_events(ics_bytes: bytes, default_tz: str = "Europe/Istanbul") -> list[dict[str, Any]]:
    cal = Calendar.from_ical(ics_bytes)
    tz = validate_timezone(default_tz)
    parsed: list[dict[str, Any]] = []
    for comp in cal.walk("VEVENT"):
        uid = str(comp.get("UID", "")).strip() or hashlib.sha256(str(comp).encode()).hexdigest()[:24]
        rec_id = str(comp.get("RECURRENCE-ID", "")).strip()
        summary = str(comp.get("SUMMARY", "İçe Aktarılan Toplantı")).strip()
        description = str(comp.get("DESCRIPTION", "")).strip()
        location = str(comp.get("LOCATION", "")).strip()
        status_raw = str(comp.get("STATUS", "CONFIRMED")).upper()
        dtstart_prop = comp.get("DTSTART")
        if not dtstart_prop:
            continue
        dtstart = dtstart_prop.dt
        if not isinstance(dtstart, datetime):
            dtstart = datetime(dtstart.year, dtstart.month, dtstart.day, 9, 0, tzinfo=tz)
        elif dtstart.tzinfo is None:
            dtstart = dtstart.replace(tzinfo=tz)

        dtend_prop = comp.get("DTEND")
        if dtend_prop:
            dtend = dtend_prop.dt
            if not isinstance(dtend, datetime):
                dtend = dtstart + timedelta(minutes=30)
            elif dtend.tzinfo is None:
                dtend = dtend.replace(tzinfo=tz)
        else:
            dtend = dtstart + timedelta(minutes=30)

        utc_start = dtstart.astimezone(timezone.utc)
        utc_end = dtend.astimezone(timezone.utc)
        if utc_end <= utc_start:
            utc_end = utc_start + timedelta(minutes=30)

        ev_tz = getattr(dtstart.tzinfo, "key", None) or default_tz
        local_dt = utc_start.astimezone(validate_timezone(ev_tz))
        parsed.append(
            {
                "external_id": uid,
                "series_instance_id": rec_id or utc_start.strftime("%Y%m%dT%H%M%SZ"),
                "title": summary[:240],
                "description": description,
                "location": location,
                "start_at": utc_start,
                "end_at": utc_end,
                "duration_minutes": max(5, int((utc_end - utc_start).total_seconds() // 60)),
                "timezone": ev_tz,
                "local_start": local_dt.strftime("%Y-%m-%dT%H:%M:%S"),
                "cancelled": status_raw == "CANCELLED",
            }
        )
    return parsed


# --- Google Calendar & Microsoft Graph OAuth PKCE / Least-Privilege Adaptörleri ---

GOOGLE_READ_SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]
GOOGLE_WRITE_SCOPES = [
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar.events",
]
MICROSOFT_READ_SCOPES = ["offline_access", "Calendars.Read"]
MICROSOFT_WRITE_SCOPES = ["offline_access", "Calendars.ReadWrite"]


def build_oauth_pkce_start(provider: str, *, allow_write: bool = False) -> dict[str, Any]:
    """En az yetki (okuma/yazma ayrı), PKCE (S256) ve CSRF state üretir."""
    settings = get_settings()
    state = secrets.token_urlsafe(24)
    code_verifier = secrets.token_urlsafe(48)
    import base64

    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")

    if provider == "google":
        scopes = GOOGLE_WRITE_SCOPES if allow_write else GOOGLE_READ_SCOPES
        configured = bool(settings.google_client_id and settings.google_client_secret)
        params = {
            "client_id": settings.google_client_id or "NOT_CONFIGURED",
            "redirect_uri": settings.google_redirect_uri or f"{settings.api_url}/api/v1/integrations/google/callback",
            "response_type": "code",
            "scope": " ".join(scopes),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"
    elif provider == "microsoft":
        scopes = MICROSOFT_WRITE_SCOPES if allow_write else MICROSOFT_READ_SCOPES
        configured = bool(settings.microsoft_client_id and settings.microsoft_client_secret)
        params = {
            "client_id": settings.microsoft_client_id or "NOT_CONFIGURED",
            "redirect_uri": settings.microsoft_redirect_uri or f"{settings.api_url}/api/v1/integrations/microsoft/callback",
            "response_type": "code",
            "scope": " ".join(scopes),
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        auth_url = f"https://login.microsoftonline.com/common/oauth2/v2.0/authorize?{urlencode(params)}"
    else:
        raise ValueError("Desteklenen sağlayıcılar: google, microsoft")

    return {
        "provider": provider,
        "configured": configured,
        "allow_write": allow_write,
        "scopes": scopes,
        "state": state,
        "code_verifier": code_verifier,
        "code_challenge": code_challenge,
        "authorize_url": auth_url if configured else None,
        "status_note": (
            "Yetkilendirme hazır."
            if configured
            else f"{provider.capitalize()} OAuth istemci anahtarları (.env) yapılandırılmadı; yerel sözleşme testi ve ICS içe/dışa aktarma aktiftir."
        ),
    }


def safe_meeting_link_info(url: Optional[str]) -> dict[str, Any]:
    """Meet, Teams, Zoom bağlantılarını güvenli şema ve alan adıyla doğrular."""
    if not url:
        return {"url": None, "provider": None, "safe": False, "auto_join_supported": False}
    clean = url.strip()
    lower = clean.lower()
    if not (lower.startswith("https://") or lower.startswith("http://")):
        return {"url": None, "provider": "invalid", "safe": False, "auto_join_supported": False}
    provider = "web"
    if "meet.google.com" in lower:
        provider = "Google Meet"
    elif "teams.microsoft.com" in lower or "teams.live.com" in lower:
        provider = "Microsoft Teams"
    elif "zoom.us" in lower:
        provider = "Zoom"
    return {
        "url": clean,
        "provider": provider,
        "safe": lower.startswith("https://"),
        "auto_join_supported": False,
        "notice": "Bağlantı yeni sekmede güvenle açılır; MindMeet uzak toplantıya otomatik katılmaz.",
    }
