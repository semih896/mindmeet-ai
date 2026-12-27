"""Toplantılar, tekrarlı oluşumlar, gündem/oylamalar, notlar, yer imleri, Bugün ve Takvim."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import (
    AuthContext,
    accessible_meeting_ids_subquery,
    check_etag,
    check_meeting_access,
    log_audit,
    require_auth,
    require_min_role,
)
from app.models import (
    AgendaItem,
    Attendee,
    Bookmark,
    Decision,
    Device,
    Meeting,
    MeetingACL,
    Note,
    Occurrence,
    Organization,
    Project,
    Proposal,
    Question,
    Segment,
    Task,
    Vote,
)
from app.services.ai_service import generate_prep_brief
from app.services.calendar_utils import (
    detect_conflicts,
    expand_occurrences,
    safe_meeting_link_info,
    timezone_diff_info,
    validate_timezone,
)
from app.services.device_protocol import bump_workspace_device_revisions
from app.services.worker_engine import enqueue_outbox

router = APIRouter(prefix="/api/v1", tags=["meetings-calendar"])


class AttendeeIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=200)
    email: Optional[str] = None
    user_id: Optional[uuid.UUID] = None
    role: str = "participant"
    is_external: bool = False


class AgendaItemIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    details: str = ""
    duration_minutes: int = Field(default=10, ge=1, le=240)
    owner_user_id: Optional[uuid.UUID] = None
    source_type: Optional[str] = None
    source_ref_id: Optional[uuid.UUID] = None


class MeetingCreateIn(BaseModel):
    title: str = Field(min_length=2, max_length=240)
    lcd_alias: Optional[str] = Field(default=None, max_length=32)
    organization_id: Optional[uuid.UUID] = None
    project_id: Optional[uuid.UUID] = None
    meeting_type: str = Field(default="genel", max_length=48)
    location_type: Literal["online", "physical", "hybrid"] = "online"
    meeting_url: Optional[str] = Field(default=None, max_length=500)
    room_name: Optional[str] = Field(default=None, max_length=120)
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    visibility: Literal["workspace", "private", "hr_interview"] = "workspace"
    is_hr_interview: bool = False
    recurrence_rule: Optional[str] = None
    timezone: str = "Europe/Istanbul"
    local_start: str  # YYYY-MM-DDTHH:MM veya YYYY-MM-DDTHH:MM:SS
    duration_minutes: int = Field(default=30, ge=5, le=720)
    default_alerts: Optional[list[dict[str, Any]]] = None
    attendees: list[AttendeeIn] = Field(default_factory=list)
    acl_user_ids: list[uuid.UUID] = Field(default_factory=list)
    agenda_items: list[AgendaItemIn] = Field(default_factory=list)


class ConflictCheckIn(BaseModel):
    local_start: str
    timezone: str = "Europe/Istanbul"
    duration_minutes: int = Field(default=30, ge=5, le=720)
    recurrence_rule: Optional[str] = None
    exclude_occurrence_id: Optional[uuid.UUID] = None


class MeetingUpdateIn(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2, max_length=240)
    lcd_alias: Optional[str] = None
    organization_id: Optional[uuid.UUID] = None
    project_id: Optional[uuid.UUID] = None
    meeting_type: Optional[str] = None
    location_type: Optional[Literal["online", "physical", "hybrid"]] = None
    meeting_url: Optional[str] = None
    room_name: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[list[str]] = None
    local_start: Optional[str] = None
    timezone: Optional[str] = None
    duration_minutes: Optional[int] = Field(default=None, ge=5, le=720)
    default_alerts: Optional[list[dict[str, Any]]] = None
    scope: Literal["single", "this_and_following", "all"] = "single"
    occurrence_id: Optional[uuid.UUID] = None


class NoteIn(BaseModel):
    content: str = Field(min_length=1, max_length=10000)
    is_private: bool = True
    occurrence_id: Optional[uuid.UUID] = None


class BookmarkIn(BaseModel):
    at_ms: int = Field(ge=0)
    label: str = Field(default="Önemli an", max_length=240)
    occurrence_id: Optional[uuid.UUID] = None


def _serialize_meeting(
    db: Session,
    mtg: Meeting,
    occs: list[Occurrence],
    *,
    include_details: bool = False,
    ctx: Optional[AuthContext] = None,
) -> dict[str, Any]:
    org = db.get(Organization, mtg.organization_id) if mtg.organization_id else None
    proj = db.get(Project, mtg.project_id) if mtg.project_id else None
    attendees = db.execute(select(Attendee).where(Attendee.meeting_id == mtg.id)).scalars().all()
    agenda = db.execute(select(AgendaItem).where(AgendaItem.meeting_id == mtg.id).order_by(AgendaItem.sort_order.asc())).scalars().all()
    open_tasks_cnt = len(
        db.execute(
            select(Task.id).where(and_(Task.meeting_id == mtg.id, Task.status.in_(["pending_acceptance", "todo", "in_progress"])))
        ).all()
    )
    decisions_cnt = len(db.execute(select(Decision.id).where(Decision.meeting_id == mtg.id)).all())

    data: dict[str, Any] = {
        "id": str(mtg.id),
        "workspace_id": str(mtg.workspace_id),
        "organization_id": str(mtg.organization_id) if mtg.organization_id else None,
        "organization_name": org.name if org else None,
        "project_id": str(mtg.project_id) if mtg.project_id else None,
        "project_name": proj.name if proj else None,
        "title": mtg.title,
        "lcd_alias": mtg.lcd_alias,
        "meeting_type": mtg.meeting_type,
        "location_type": mtg.location_type,
        "meeting_url": mtg.meeting_url,
        "meeting_link_info": safe_meeting_link_info(mtg.meeting_url),
        "room_name": mtg.room_name,
        "description": mtg.description,
        "tags": mtg.tags or [],
        "visibility": mtg.visibility,
        "is_hr_interview": mtg.is_hr_interview,
        "recurrence_rule": mtg.recurrence_rule,
        "timezone": mtg.timezone,
        "local_start": mtg.local_start,
        "duration_minutes": mtg.duration_minutes,
        "status": mtg.status,
        "default_alerts": mtg.default_alerts,
        "version": mtg.version,
        "etag": f'"v{mtg.version}"',
        "attendee_count": len(attendees),
        "agenda_count": len(agenda),
        "open_task_count": open_tasks_cnt,
        "decision_count": decisions_cnt,
        "created_at": mtg.created_at.isoformat(),
        "occurrences": [
            {
                "id": str(o.id),
                "recurrence_index": o.recurrence_index,
                "start_at": o.start_at.isoformat(),
                "end_at": o.end_at.isoformat(),
                "timezone": o.timezone,
                "local_start": o.local_start,
                "title_override": o.title_override,
                "status": o.status,
                "version": o.version,
                "prep_generated_at": o.prep_generated_at.isoformat() if o.prep_generated_at else None,
            }
            for o in occs
        ],
    }

    if include_details:
        votes_by_item: dict[uuid.UUID, list[uuid.UUID]] = {}
        if agenda:
            vs = db.execute(select(Vote).where(Vote.agenda_item_id.in_([a.id for a in agenda]))).scalars().all()
            for v in vs:
                votes_by_item.setdefault(v.agenda_item_id, []).append(v.user_id)
        data["attendees"] = [
            {
                "id": str(a.id),
                "display_name": a.display_name,
                "email": a.email,
                "user_id": str(a.user_id) if a.user_id else None,
                "role": a.role,
                "rsvp_status": a.rsvp_status,
                "is_external": a.is_external,
            }
            for a in attendees
        ]
        data["agenda_items"] = [
            {
                "id": str(a.id),
                "title": a.title,
                "details": a.details,
                "duration_minutes": a.duration_minutes,
                "owner_user_id": str(a.owner_user_id) if a.owner_user_id else None,
                "sort_order": a.sort_order,
                "status": a.status,
                "source_type": a.source_type,
                "vote_count": len(votes_by_item.get(a.id, [])),
                "voted_by_me": bool(ctx and ctx.user.id in votes_by_item.get(a.id, [])),
            }
            for a in agenda
        ]
    return data


@router.post("/meetings/check-conflicts")
def check_meeting_conflicts(
    body: ConflictCheckIn,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Kaydetmeden önce çakışmaları ve saat dilimi farkını döndürür (URUN.md)."""
    try:
        slots = expand_occurrences(
            local_start_str=body.local_start,
            tz_name=body.timezone,
            duration_minutes=body.duration_minutes,
            recurrence_rule=body.recurrence_rule,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SCHEDULE", "message": str(exc)}) from exc

    all_conflicts = []
    for slot in slots[:10]:
        c = detect_conflicts(
            db,
            workspace_id=ctx.workspace.id,
            start_at=slot.start_at,
            end_at=slot.end_at,
            exclude_occurrence_id=body.exclude_occurrence_id,
        )
        if c:
            all_conflicts.append({"recurrence_index": slot.recurrence_index, "slot_start": slot.start_at.isoformat(), "conflicts": c})

    tz_info = timezone_diff_info(
        meeting_tz=body.timezone,
        user_tz=ctx.user.timezone or "Europe/Istanbul",
        reference_utc=slots[0].start_at,
    )
    return {
        "occurrence_count": len(slots),
        "first_start_utc": slots[0].start_at.isoformat(),
        "first_end_utc": slots[0].end_at.isoformat(),
        "has_conflicts": len(all_conflicts) > 0,
        "conflicts": all_conflicts,
        "timezone_diff": tz_info,
    }


@router.post("/meetings", status_code=201)
def create_meeting(
    body: MeetingCreateIn,
    response: Response,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    is_hr = bool(body.is_hr_interview or body.visibility == "hr_interview")
    visibility = "hr_interview" if is_hr else body.visibility
    if is_hr and not ctx.is_hr:
        raise HTTPException(status_code=403, detail={"code": "HR_ACCESS_REQUIRED", "message": "Mülakat toplantısı oluşturmak için İK yetkisi gerekir."})

    try:
        slots = expand_occurrences(
            local_start_str=body.local_start,
            tz_name=body.timezone,
            duration_minutes=body.duration_minutes,
            recurrence_rule=body.recurrence_rule,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SCHEDULE", "message": str(exc), "field": "local_start"}) from exc

    # Kurum ve proje gerçekten aynı çalışma alanına mı ait?
    if body.organization_id:
        if db.execute(select(Organization).where(and_(Organization.id == body.organization_id, Organization.workspace_id == ctx.workspace.id))).scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail={"code": "ORG_NOT_FOUND", "message": "Seçilen kurum bu çalışma alanında bulunamadı."})
    if body.project_id:
        if db.execute(select(Project).where(and_(Project.id == body.project_id, Project.workspace_id == ctx.workspace.id))).scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail={"code": "PROJECT_NOT_FOUND", "message": "Seçilen proje bu çalışma alanında bulunamadı."})

    alerts = body.default_alerts or [
        {"minutes_before": 15, "type": "prep"},
        {"minutes_before": 5, "type": "soon"},
        {"minutes_before": 1, "type": "urgent"},
        {"minutes_before": 0, "type": "start"},
    ]

    mtg = Meeting(
        workspace_id=ctx.workspace.id,
        organization_id=body.organization_id,
        project_id=body.project_id,
        title=body.title.strip(),
        lcd_alias=body.lcd_alias.strip()[:32] if body.lcd_alias else None,
        meeting_type=body.meeting_type.strip(),
        location_type=body.location_type,
        meeting_url=body.meeting_url.strip() if body.meeting_url else None,
        room_name=body.room_name.strip() if body.room_name else None,
        description=body.description.strip(),
        tags=body.tags,
        visibility=visibility,
        is_hr_interview=is_hr,
        recurrence_rule=body.recurrence_rule,
        timezone=body.timezone,
        local_start=slots[0].local_start,
        duration_minutes=body.duration_minutes,
        default_alerts=alerts,
        created_by=ctx.user.id,
    )
    db.add(mtg)
    db.flush()

    # Özel toplantı ACL: oluşturan + açıkça belirtilen kullanıcılar
    if visibility == "private":
        acl_uids = {ctx.user.id} | set(body.acl_user_ids)
        for uid in acl_uids:
            db.add(
                MeetingACL(
                    workspace_id=ctx.workspace.id,
                    meeting_id=mtg.id,
                    user_id=uid,
                    access_level="owner" if uid == ctx.user.id else "edit",
                )
            )

    occs: list[Occurrence] = []
    for slot in slots:
        occ = Occurrence(
            workspace_id=ctx.workspace.id,
            meeting_id=mtg.id,
            recurrence_index=slot.recurrence_index,
            start_at=slot.start_at,
            end_at=slot.end_at,
            timezone=slot.timezone,
            local_start=slot.local_start,
            alerts_config=alerts,
        )
        db.add(occ)
        occs.append(occ)
    db.flush()

    # Katılımcılar
    for att in body.attendees:
        db.add(
            Attendee(
                workspace_id=ctx.workspace.id,
                meeting_id=mtg.id,
                user_id=att.user_id,
                display_name=att.display_name.strip(),
                email=att.email,
                role=att.role,
                is_external=att.is_external,
            )
        )

    # Gündem maddeleri
    for idx, ag in enumerate(body.agenda_items):
        db.add(
            AgendaItem(
                workspace_id=ctx.workspace.id,
                meeting_id=mtg.id,
                occurrence_id=occs[0].id if occs else None,
                title=ag.title.strip(),
                details=ag.details.strip(),
                duration_minutes=ag.duration_minutes,
                owner_user_id=ag.owner_user_id,
                sort_order=idx,
                source_type=ag.source_type,
                source_ref_id=ag.source_ref_id,
                created_by=ctx.user.id,
            )
        )

    # Sonradan/yakın eklenmiş toplantıda hazırlığı hemen üret (URUN.md)
    acc_ids = list(db.execute(accessible_meeting_ids_subquery(ctx)).scalars().all())
    if occs and not is_hr:
        occs[0].prep_brief = generate_prep_brief(db, meeting=mtg, occurrence=occs[0], accessible_meeting_ids=acc_ids)
        occs[0].prep_generated_at = datetime.now(timezone.utc)

    # Cihaz revizyonunu artır + transactional outbox kaydet
    bump_workspace_device_revisions(db, ctx.workspace.id)
    enqueue_outbox(
        db,
        workspace_id=ctx.workspace.id,
        topic="meeting.changed",
        payload={"meeting_id": str(mtg.id), "action": "created"},
        dedup_key=f"mtg:created:{mtg.id}",
    )
    log_audit(db, action="meeting.created", entity_type="meeting", entity_id=str(mtg.id), workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id)
    db.commit()

    response.headers["ETag"] = f'"v{mtg.version}"'
    return _serialize_meeting(db, mtg, occs, include_details=True, ctx=ctx)


@router.get("/meetings")
def list_meetings(
    q: Optional[str] = Query(default=None),
    organization_id: Optional[uuid.UUID] = Query(default=None),
    project_id: Optional[uuid.UUID] = Query(default=None),
    meeting_type: Optional[str] = Query(default=None),
    tag: Optional[str] = Query(default=None),
    person: Optional[str] = Query(default=None),
    has_open_tasks: Optional[bool] = Query(default=None),
    has_decisions: Optional[bool] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    include_cancelled: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    acc_sq = accessible_meeting_ids_subquery(ctx)
    stmt = select(Meeting).where(Meeting.id.in_(acc_sq))
    if not include_cancelled:
        stmt = stmt.where(Meeting.status != "cancelled")
    if organization_id:
        stmt = stmt.where(Meeting.organization_id == organization_id)
    if project_id:
        stmt = stmt.where(Meeting.project_id == project_id)
    if meeting_type:
        stmt = stmt.where(Meeting.meeting_type == meeting_type)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Meeting.title.ilike(like), Meeting.description.ilike(like)))

    meetings = db.execute(stmt.order_by(Meeting.created_at.desc())).scalars().all()
    items = []
    for mtg in meetings:
        if tag and tag not in (mtg.tags or []):
            continue
        occs = db.execute(select(Occurrence).where(Occurrence.meeting_id == mtg.id).order_by(Occurrence.start_at.asc())).scalars().all()
        if date_from and not any(o.end_at >= date_from for o in occs):
            continue
        if date_to and not any(o.start_at <= date_to for o in occs):
            continue
        if person:
            atts = db.execute(select(Attendee).where(Attendee.meeting_id == mtg.id)).scalars().all()
            if not any(person.lower() in a.display_name.lower() for a in atts):
                continue
        ser = _serialize_meeting(db, mtg, occs, include_details=False, ctx=ctx)
        if has_open_tasks is True and ser["open_task_count"] == 0:
            continue
        if has_decisions is True and ser["decision_count"] == 0:
            continue
        items.append(ser)

    total = len(items)
    return {"total": total, "limit": limit, "offset": offset, "items": items[offset : offset + limit]}


@router.get("/meetings/{meeting_id}")
def get_meeting(
    meeting_id: uuid.UUID,
    response: Response,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    mtg = check_meeting_access(db, ctx, meeting_id)
    occs = db.execute(select(Occurrence).where(Occurrence.meeting_id == mtg.id).order_by(Occurrence.start_at.asc())).scalars().all()
    response.headers["ETag"] = f'"v{mtg.version}"'
    return _serialize_meeting(db, mtg, occs, include_details=True, ctx=ctx)


@router.patch("/meetings/{meeting_id}")
def update_meeting(
    meeting_id: uuid.UUID,
    body: MeetingUpdateIn,
    response: Response,
    if_match: Optional[str] = Header(default=None, alias="If-Match"),
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Tekrarlı etkinlikte tek olay / bu ve sonrası / tüm seri ayrımı ile düzenleme + ETag 412 koruması."""
    mtg = check_meeting_access(db, ctx, meeting_id, require_edit=True)
    check_etag(mtg.version, if_match)

    occs = db.execute(select(Occurrence).where(Occurrence.meeting_id == mtg.id).order_by(Occurrence.recurrence_index.asc())).scalars().all()
    target_occ = next((o for o in occs if body.occurrence_id and o.id == body.occurrence_id), occs[0] if occs else None)

    if body.scope == "single" and target_occ is not None:
        if body.title is not None:
            target_occ.title_override = body.title.strip()
            if len(occs) == 1:
                mtg.title = body.title.strip()
        if body.lcd_alias is not None:
            target_occ.lcd_alias_override = body.lcd_alias.strip()[:32]
            if len(occs) == 1:
                mtg.lcd_alias = body.lcd_alias.strip()[:32]
        if body.local_start is not None or body.timezone is not None or body.duration_minutes is not None:
            tz_name = body.timezone or target_occ.timezone
            l_start = body.local_start or target_occ.local_start
            dur = body.duration_minutes or mtg.duration_minutes
            slot = expand_occurrences(local_start_str=l_start, tz_name=tz_name, duration_minutes=dur)[0]
            target_occ.start_at = slot.start_at
            target_occ.end_at = slot.end_at
            target_occ.timezone = slot.timezone
            target_occ.local_start = slot.local_start
            if len(occs) == 1:
                mtg.local_start = slot.local_start
                mtg.timezone = slot.timezone
                mtg.duration_minutes = dur
        if body.default_alerts is not None:
            target_occ.alerts_config = body.default_alerts
        target_occ.version += 1
    else:
        # this_and_following veya all
        min_idx = target_occ.recurrence_index if (body.scope == "this_and_following" and target_occ) else 0
        if body.title is not None:
            mtg.title = body.title.strip()
        if body.lcd_alias is not None:
            mtg.lcd_alias = body.lcd_alias.strip()[:32]
        if body.organization_id is not None:
            mtg.organization_id = body.organization_id
        if body.project_id is not None:
            mtg.project_id = body.project_id
        if body.meeting_type is not None:
            mtg.meeting_type = body.meeting_type
        if body.location_type is not None:
            mtg.location_type = body.location_type
        if body.meeting_url is not None:
            mtg.meeting_url = body.meeting_url
        if body.room_name is not None:
            mtg.room_name = body.room_name
        if body.description is not None:
            mtg.description = body.description
        if body.tags is not None:
            mtg.tags = body.tags
        if body.default_alerts is not None:
            mtg.default_alerts = body.default_alerts

        if body.local_start is not None or body.timezone is not None or body.duration_minutes is not None:
            tz_name = body.timezone or mtg.timezone
            dur = body.duration_minutes or mtg.duration_minutes
            affected = [o for o in occs if o.recurrence_index >= min_idx]
            if affected and body.local_start:
                slots = expand_occurrences(
                    local_start_str=body.local_start,
                    tz_name=tz_name,
                    duration_minutes=dur,
                    recurrence_rule=mtg.recurrence_rule,
                    max_count=len(affected),
                )
                for o, sl in zip(affected, slots):
                    o.start_at = sl.start_at
                    o.end_at = sl.end_at
                    o.timezone = sl.timezone
                    o.local_start = sl.local_start
                    o.version += 1
            elif affected:
                for o in affected:
                    sl = expand_occurrences(local_start_str=o.local_start, tz_name=tz_name, duration_minutes=dur)[0]
                    o.start_at = sl.start_at
                    o.end_at = sl.end_at
                    o.timezone = sl.timezone
                    o.version += 1
            mtg.timezone = tz_name
            mtg.duration_minutes = dur

    mtg.version += 1
    bump_workspace_device_revisions(db, ctx.workspace.id)
    enqueue_outbox(
        db,
        workspace_id=ctx.workspace.id,
        topic="meeting.changed",
        payload={"meeting_id": str(mtg.id), "action": "updated", "scope": body.scope},
        dedup_key=f"mtg:updated:{mtg.id}:v{mtg.version}",
    )
    db.commit()
    from app.database import set_rls_context

    set_rls_context(db, user_id=ctx.user.id, workspace_id=ctx.workspace.id, is_hr=ctx.is_hr)
    response.headers["ETag"] = f'"v{mtg.version}"'
    occs = db.execute(select(Occurrence).where(Occurrence.meeting_id == mtg.id).order_by(Occurrence.start_at.asc())).scalars().all()
    return _serialize_meeting(db, mtg, occs, include_details=True, ctx=ctx)


@router.post("/meetings/{meeting_id}/cancel")
def cancel_meeting(
    meeting_id: uuid.UUID,
    scope: Literal["single", "this_and_following", "all"] = Query(default="all"),
    occurrence_id: Optional[uuid.UUID] = Query(default=None),
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Tekrarlı etkinlikte tek olay, bu ve sonrası veya tüm seriyi iptal edip cihaza yansıtır."""
    mtg = check_meeting_access(db, ctx, meeting_id, require_edit=True)
    occs = db.execute(select(Occurrence).where(Occurrence.meeting_id == mtg.id).order_by(Occurrence.recurrence_index.asc())).scalars().all()
    target = next((o for o in occs if occurrence_id and o.id == occurrence_id), occs[0] if occs else None)

    cancelled_ids = []
    if scope == "single" and target:
        target.status = "cancelled"
        target.version += 1
        cancelled_ids.append(str(target.id))
        if all(o.status == "cancelled" for o in occs):
            mtg.status = "cancelled"
    elif scope == "this_and_following" and target:
        for o in occs:
            if o.recurrence_index >= target.recurrence_index:
                o.status = "cancelled"
                o.version += 1
                cancelled_ids.append(str(o.id))
        if all(o.status == "cancelled" for o in occs):
            mtg.status = "cancelled"
    else:
        mtg.status = "cancelled"
        for o in occs:
            o.status = "cancelled"
            o.version += 1
            cancelled_ids.append(str(o.id))

    mtg.version += 1
    bump_workspace_device_revisions(db, ctx.workspace.id)
    enqueue_outbox(
        db,
        workspace_id=ctx.workspace.id,
        topic="meeting.changed",
        payload={"meeting_id": str(mtg.id), "action": "cancelled", "cancelled_occurrences": cancelled_ids},
        dedup_key=f"mtg:cancelled:{mtg.id}:v{mtg.version}",
    )
    log_audit(db, action="meeting.cancelled", entity_type="meeting", entity_id=str(mtg.id), workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id)
    db.commit()
    return {"cancelled": True, "meeting_id": str(mtg.id), "cancelled_occurrences": cancelled_ids}


@router.post("/meetings/{meeting_id}/start")
def start_meeting_session(
    meeting_id: uuid.UUID,
    occurrence_id: Optional[uuid.UUID] = Query(default=None),
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Toplantıyı canlı duruma alır — KAYDI ASLA KENDİLİĞİNDEN BAŞLATMAZ (URUN.md)."""
    mtg = check_meeting_access(db, ctx, meeting_id, require_edit=True)
    now = datetime.now(timezone.utc)
    occ = (
        db.get(Occurrence, occurrence_id)
        if occurrence_id
        else db.execute(select(Occurrence).where(Occurrence.meeting_id == mtg.id).order_by(Occurrence.start_at.asc())).scalars().first()
    )
    mtg.status = "live"
    mtg.version += 1
    if occ:
        occ.status = "live"
        occ.started_at = now
        occ.version += 1
    bump_workspace_device_revisions(db, ctx.workspace.id)
    db.commit()
    return {
        "meeting_id": str(mtg.id),
        "occurrence_id": str(occ.id) if occ else None,
        "status": "live",
        "recording_started": False,
        "notice": "Toplantı başlatıldı. Ses kaydı yalnızca onay ve açık 'Kaydı başlat' eylemiyle başlar.",
    }


@router.post("/meetings/{meeting_id}/end")
def end_meeting_session(
    meeting_id: uuid.UUID,
    occurrence_id: Optional[uuid.UUID] = Query(default=None),
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    mtg = check_meeting_access(db, ctx, meeting_id, require_edit=True)
    now = datetime.now(timezone.utc)
    occ = (
        db.get(Occurrence, occurrence_id)
        if occurrence_id
        else db.execute(select(Occurrence).where(Occurrence.meeting_id == mtg.id).order_by(Occurrence.start_at.asc())).scalars().first()
    )
    mtg.status = "ended"
    mtg.version += 1
    if occ:
        occ.status = "ended"
        occ.ended_at = now
        occ.version += 1
    bump_workspace_device_revisions(db, ctx.workspace.id)
    db.commit()
    return {"meeting_id": str(mtg.id), "status": "ended"}


@router.get("/meetings/{meeting_id}/prep")
def get_meeting_prep(
    meeting_id: uuid.UUID,
    refresh: bool = Query(default=False),
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """60 saniyelik hazırlık brifingi ve 'Geçen görüşmeden bu yana' fark görünümü."""
    mtg = check_meeting_access(db, ctx, meeting_id)
    occ = db.execute(select(Occurrence).where(Occurrence.meeting_id == mtg.id).order_by(Occurrence.start_at.asc())).scalars().first()
    if occ is None:
        raise HTTPException(status_code=404, detail={"code": "OCCURRENCE_NOT_FOUND", "message": "Toplantı oturumu bulunamadı."})

    if refresh or not occ.prep_brief:
        acc_ids = list(db.execute(accessible_meeting_ids_subquery(ctx)).scalars().all())
        brief = generate_prep_brief(db, meeting=mtg, occurrence=occ, accessible_meeting_ids=acc_ids)
        occ.prep_brief = brief
        occ.prep_generated_at = datetime.now(timezone.utc)
        db.commit()

    agenda = db.execute(select(AgendaItem).where(AgendaItem.meeting_id == mtg.id).order_by(AgendaItem.sort_order.asc())).scalars().all()
    votes = db.execute(select(Vote).where(Vote.agenda_item_id.in_([a.id for a in agenda]))).scalars().all() if agenda else []
    vote_map: dict[uuid.UUID, list[uuid.UUID]] = {}
    for v in votes:
        vote_map.setdefault(v.agenda_item_id, []).append(v.user_id)

    return {
        "meeting": _serialize_meeting(db, mtg, [occ], include_details=False, ctx=ctx),
        "occurrence_id": str(occ.id),
        "brief": occ.prep_brief,
        "agenda_items": [
            {
                "id": str(a.id),
                "title": a.title,
                "details": a.details,
                "duration_minutes": a.duration_minutes,
                "owner_user_id": str(a.owner_user_id) if a.owner_user_id else None,
                "status": a.status,
                "source_type": a.source_type,
                "vote_count": len(vote_map.get(a.id, [])),
                "voted_by_me": ctx.user.id in vote_map.get(a.id, []),
            }
            for a in agenda
        ],
    }


# --- Gündem ve Oylama ---


@router.post("/meetings/{meeting_id}/agenda", status_code=201)
def add_agenda_item(
    meeting_id: uuid.UUID,
    body: AgendaItemIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    mtg = check_meeting_access(db, ctx, meeting_id, require_edit=True)
    occ = db.execute(select(Occurrence).where(Occurrence.meeting_id == mtg.id).order_by(Occurrence.start_at.asc())).scalars().first()
    existing_cnt = len(db.execute(select(AgendaItem.id).where(AgendaItem.meeting_id == mtg.id)).all())
    item = AgendaItem(
        workspace_id=ctx.workspace.id,
        meeting_id=mtg.id,
        occurrence_id=occ.id if occ else None,
        title=body.title.strip(),
        details=body.details.strip(),
        duration_minutes=body.duration_minutes,
        owner_user_id=body.owner_user_id,
        sort_order=existing_cnt,
        source_type=body.source_type,
        source_ref_id=body.source_ref_id,
        created_by=ctx.user.id,
    )
    db.add(item)
    db.commit()
    return {
        "id": str(item.id),
        "title": item.title,
        "details": item.details,
        "duration_minutes": item.duration_minutes,
        "owner_user_id": str(item.owner_user_id) if item.owner_user_id else None,
        "status": item.status,
        "vote_count": 0,
        "voted_by_me": False,
    }


@router.post("/agenda/{item_id}/vote")
def toggle_agenda_vote(
    item_id: uuid.UUID,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    item = db.execute(select(AgendaItem).where(and_(AgendaItem.id == item_id, AgendaItem.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "AGENDA_NOT_FOUND", "message": "Gündem maddesi bulunamadı."})
    check_meeting_access(db, ctx, item.meeting_id)
    existing = db.execute(select(Vote).where(and_(Vote.agenda_item_id == item.id, Vote.user_id == ctx.user.id))).scalar_one_or_none()
    if existing:
        db.delete(existing)
        voted = False
    else:
        db.add(Vote(workspace_id=ctx.workspace.id, agenda_item_id=item.id, user_id=ctx.user.id, weight=1))
        voted = True
    db.commit()
    cnt = len(db.execute(select(Vote.id).where(Vote.agenda_item_id == item.id)).all())
    return {"agenda_item_id": str(item.id), "voted_by_me": voted, "vote_count": cnt}


@router.delete("/agenda/{item_id}")
def delete_agenda_item(
    item_id: uuid.UUID,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    item = db.execute(select(AgendaItem).where(and_(AgendaItem.id == item_id, AgendaItem.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "AGENDA_NOT_FOUND", "message": "Gündem maddesi bulunamadı."})
    check_meeting_access(db, ctx, item.meeting_id, require_edit=True)
    db.delete(item)
    db.commit()
    return {"deleted": True}


# --- Özel ve Ortak Notlar + Zaman Damgalı İşaretler ---


@router.get("/meetings/{meeting_id}/notes")
def list_notes(
    meeting_id: uuid.UUID,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    check_meeting_access(db, ctx, meeting_id)
    # PostgreSQL FORCE RLS zaten başkasının özel notunu gizler; uygulama da çift kontrol yapar!
    notes = db.execute(
        select(Note)
        .where(
            and_(
                Note.meeting_id == meeting_id,
                Note.workspace_id == ctx.workspace.id,
                or_(Note.is_private.is_(False), Note.author_id == ctx.user.id),
            )
        )
        .order_by(Note.created_at.desc())
    ).scalars().all()
    return {
        "notes": [
            {
                "id": str(n.id),
                "author_id": str(n.author_id),
                "is_private": n.is_private,
                "content": n.content,
                "created_at": n.created_at.isoformat(),
            }
            for n in notes
        ]
    }


@router.post("/meetings/{meeting_id}/notes", status_code=201)
def create_note(
    meeting_id: uuid.UUID,
    body: NoteIn,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    check_meeting_access(db, ctx, meeting_id)
    note = Note(
        workspace_id=ctx.workspace.id,
        meeting_id=meeting_id,
        occurrence_id=body.occurrence_id,
        author_id=ctx.user.id,
        is_private=body.is_private,
        content=body.content.strip(),
    )
    db.add(note)
    db.commit()
    return {
        "id": str(note.id),
        "is_private": note.is_private,
        "content": note.content,
        "created_at": note.created_at.isoformat(),
    }


@router.get("/meetings/{meeting_id}/bookmarks")
def list_bookmarks(meeting_id: uuid.UUID, ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    check_meeting_access(db, ctx, meeting_id)
    bms = db.execute(
        select(Bookmark).where(and_(Bookmark.meeting_id == meeting_id, Bookmark.workspace_id == ctx.workspace.id)).order_by(Bookmark.at_ms.asc())
    ).scalars().all()
    return {
        "bookmarks": [
            {
                "id": str(b.id),
                "at_ms": b.at_ms,
                "label": b.label,
                "source": b.source,
                "created_at": b.created_at.isoformat(),
            }
            for b in bms
        ]
    }


@router.post("/meetings/{meeting_id}/bookmarks", status_code=201)
def create_bookmark(
    meeting_id: uuid.UUID,
    body: BookmarkIn,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    check_meeting_access(db, ctx, meeting_id)
    bm = Bookmark(
        workspace_id=ctx.workspace.id,
        meeting_id=meeting_id,
        occurrence_id=body.occurrence_id,
        user_id=ctx.user.id,
        at_ms=body.at_ms,
        label=body.label.strip(),
        source="web",
    )
    db.add(bm)
    db.commit()
    return {"id": str(bm.id), "at_ms": bm.at_ms, "label": bm.label, "source": bm.source}


# --- Bugün ve Takvim Görünümleri ---


@router.get("/today")
def get_today_dashboard(
    date: Optional[str] = Query(default=None),
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """/bugun ekranı için sıradaki toplantı, çakışmalar, geciken işler, gün akışı ve masa cihazı özeti."""
    tz = validate_timezone(ctx.user.timezone or "Europe/Istanbul")
    now_utc = datetime.now(timezone.utc)
    now_local = now_utc.astimezone(tz)
    if date:
        target_day = datetime.strptime(date, "%Y-%m-%d").date()
    else:
        target_day = now_local.date()

    day_start = datetime(target_day.year, target_day.month, target_day.day, 0, 0, tzinfo=tz).astimezone(timezone.utc)
    day_end = day_start + timedelta(days=1)

    acc_ids = list(db.execute(accessible_meeting_ids_subquery(ctx)).scalars().all())
    day_rows = []
    upcoming_rows = []
    if acc_ids:
        day_rows = db.execute(
            select(Occurrence, Meeting)
            .join(Meeting, Meeting.id == Occurrence.meeting_id)
            .where(
                and_(
                    Occurrence.workspace_id == ctx.workspace.id,
                    Occurrence.meeting_id.in_(acc_ids),
                    Occurrence.status != "cancelled",
                    Meeting.status != "cancelled",
                    Occurrence.start_at < day_end,
                    Occurrence.end_at > day_start,
                )
            )
            .order_by(Occurrence.start_at.asc())
        ).all()

        upcoming_rows = db.execute(
            select(Occurrence, Meeting)
            .join(Meeting, Meeting.id == Occurrence.meeting_id)
            .where(
                and_(
                    Occurrence.workspace_id == ctx.workspace.id,
                    Occurrence.meeting_id.in_(acc_ids),
                    Occurrence.status.in_(["scheduled", "live"]),
                    Meeting.status != "cancelled",
                    Occurrence.end_at > now_utc,
                )
            )
            .order_by(Occurrence.start_at.asc())
            .limit(10)
        ).all()

    # Çakışmaları tespit et
    conflicts: list[dict[str, Any]] = []
    for i in range(len(day_rows)):
        occ_a, mtg_a = day_rows[i]
        for j in range(i + 1, len(day_rows)):
            occ_b, mtg_b = day_rows[j]
            if occ_a.start_at < occ_b.end_at and occ_b.start_at < occ_a.end_at:
                conflicts.append(
                    {
                        "occurrence_a": str(occ_a.id),
                        "title_a": occ_a.title_override or mtg_a.title,
                        "occurrence_b": str(occ_b.id),
                        "title_b": occ_b.title_override or mtg_b.title,
                    }
                )

    next_meeting = None
    if upcoming_rows:
        occ, mtg = upcoming_rows[0]
        if not occ.prep_brief and not mtg.is_hr_interview:
            occ.prep_brief = generate_prep_brief(db, meeting=mtg, occurrence=occ, accessible_meeting_ids=acc_ids)
            occ.prep_generated_at = now_utc
            db.commit()
        mins_until = int((occ.start_at - now_utc).total_seconds() // 60)
        atts_cnt = len(db.execute(select(Attendee.id).where(Attendee.meeting_id == mtg.id)).all())
        highlight = None
        if occ.prep_brief:
            diffs = occ.prep_brief.get("since_last_meeting") or []
            oqs = occ.prep_brief.get("open_questions") or []
            if diffs:
                d0 = diffs[0]
                highlight = {
                    "title": f"{d0['label']} hâlâ açık",
                    "body": f"Onaylanan değer {d0['previous_value']}. Son teklifte {d0['current_value']} önerildi."
                    + (f" Ayrıca '{oqs[0]['text']}' sorusunu sor." if oqs else ""),
                }
            elif oqs:
                highlight = {"title": "Önceki görüşmeden açık soru", "body": oqs[0]["text"]}
        next_meeting = {
            "occurrence_id": str(occ.id),
            "meeting_id": str(mtg.id),
            "title": occ.title_override or mtg.title,
            "start_at": occ.start_at.isoformat(),
            "end_at": occ.end_at.isoformat(),
            "local_start": occ.local_start,
            "timezone": occ.timezone,
            "duration_minutes": mtg.duration_minutes,
            "location_type": mtg.location_type,
            "meeting_url": mtg.meeting_url,
            "room_name": mtg.room_name,
            "attendee_count": atts_cnt,
            "status": occ.status,
            "minutes_until": mins_until,
            "highlight": highlight,
        }

    # Takip listesi ve geciken işler
    open_tasks = db.execute(
        select(Task)
        .where(
            and_(
                Task.workspace_id == ctx.workspace.id,
                Task.status.in_(["pending_acceptance", "todo", "in_progress"]),
            )
        )
        .order_by(Task.due_at.asc().nullslast(), Task.created_at.desc())
        .limit(12)
    ).scalars().all()

    overdue_tasks = [t for t in open_tasks if t.due_at and t.due_at < now_utc]

    # Masa saati cihazı özeti
    dev = db.execute(
        select(Device)
        .where(and_(Device.workspace_id == ctx.workspace.id, Device.revoked_at.is_(None)))
        .order_by(Device.created_at.asc())
    ).scalars().first()
    device_summary = None
    if dev:
        online = bool(dev.last_seen_at and (now_utc - dev.last_seen_at).total_seconds() < 180)
        device_summary = {
            "id": str(dev.id),
            "name": dev.name,
            "online": online,
            "muted": dev.muted,
            "last_seen_at": dev.last_seen_at.isoformat() if dev.last_seen_at else None,
            "last_schedule_delivered_at": dev.last_schedule_delivered_at.isoformat() if dev.last_schedule_delivered_at else None,
            "schedule_revision": dev.schedule_revision,
            "last_applied_revision": dev.last_applied_revision,
            "clock_valid": dev.clock_valid,
            "lcd_present": dev.lcd_present,
        }

    schedule_items = []
    for occ, mtg in day_rows:
        ag_cnt = len(db.execute(select(AgendaItem.id).where(AgendaItem.meeting_id == mtg.id)).all())
        schedule_items.append(
            {
                "occurrence_id": str(occ.id),
                "meeting_id": str(mtg.id),
                "title": occ.title_override or mtg.title,
                "start_at": occ.start_at.isoformat(),
                "end_at": occ.end_at.isoformat(),
                "local_start": occ.local_start,
                "timezone": occ.timezone,
                "duration_minutes": mtg.duration_minutes,
                "location_type": mtg.location_type,
                "room_name": mtg.room_name,
                "status": occ.status,
                "has_agenda": ag_cnt > 0,
                "is_next": bool(next_meeting and next_meeting["occurrence_id"] == str(occ.id)),
            }
        )

    return {
        "date": target_day.isoformat(),
        "timezone": ctx.user.timezone or "Europe/Istanbul",
        "now_utc": now_utc.isoformat(),
        "next_meeting": next_meeting,
        "conflicts": conflicts,
        "schedule": schedule_items,
        "tasks": [
            {
                "id": str(t.id),
                "title": t.title,
                "due_at": t.due_at.isoformat() if t.due_at else None,
                "overdue": bool(t.due_at and t.due_at < now_utc),
                "priority": t.priority,
                "status": t.status,
                "meeting_id": str(t.meeting_id) if t.meeting_id else None,
            }
            for t in open_tasks
        ],
        "overdue_count": len(overdue_tasks),
        "device": device_summary,
    }


@router.get("/calendar/occurrences")
def list_calendar_occurrences(
    start: datetime = Query(...),
    end: datetime = Query(...),
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    acc_ids = list(db.execute(accessible_meeting_ids_subquery(ctx)).scalars().all())
    if not acc_ids:
        return {"items": []}
    rows = db.execute(
        select(Occurrence, Meeting)
        .join(Meeting, Meeting.id == Occurrence.meeting_id)
        .where(
            and_(
                Occurrence.workspace_id == ctx.workspace.id,
                Occurrence.meeting_id.in_(acc_ids),
                Occurrence.start_at < end,
                Occurrence.end_at > start,
            )
        )
        .order_by(Occurrence.start_at.asc())
    ).all()
    return {
        "items": [
            {
                "occurrence_id": str(o.id),
                "meeting_id": str(m.id),
                "title": o.title_override or m.title,
                "meeting_type": m.meeting_type,
                "location_type": m.location_type,
                "meeting_url": m.meeting_url,
                "room_name": m.room_name,
                "start_at": o.start_at.isoformat(),
                "end_at": o.end_at.isoformat(),
                "timezone": o.timezone,
                "local_start": o.local_start,
                "status": o.status,
                "recurrence_index": o.recurrence_index,
                "is_recurring": bool(m.recurrence_rule),
                "organization_id": str(m.organization_id) if m.organization_id else None,
            }
            for o, m in rows
        ]
    }
