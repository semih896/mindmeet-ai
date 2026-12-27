"""Kurumlar, Teklif Karşılaştırma, İK Mülakatları, Raporlar, Dışa Aktarma, Paylaşım, Entegrasyonlar, Bildirimler ve Gizlilik."""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db, set_rls_context
from app.deps import (
    AuthContext,
    accessible_meeting_ids_subquery,
    check_meeting_access,
    log_audit,
    require_auth,
    require_hr,
    require_min_role,
)
from app.models import (
    AnalysisRun,
    Attachment,
    CalendarAccount,
    Comparison,
    Contact,
    Criterion,
    Decision,
    DecisionVersion,
    DeletionJob,
    Embedding,
    Evidence,
    ExternalEvent,
    InterviewReview,
    Meeting,
    Note,
    Notification,
    NotificationPreference,
    Occurrence,
    Organization,
    Preference,
    Project,
    Proposal,
    Question,
    Recording,
    Risk,
    Segment,
    Share,
    Task,
    User,
)
from app.security import generate_token, hash_token
from app.services.calendar_utils import (
    build_oauth_pkce_start,
    export_occurrences_to_ics,
    parse_ics_events,
)
from app.services.comparison_service import evaluate_comparison
from app.services.device_protocol import bump_workspace_device_revisions
from app.services.export_service import (
    render_meeting_csv,
    render_meeting_docx,
    render_meeting_markdown,
    render_meeting_pdf,
)
from app.services.stt_service import delete_storage_key

router = APIRouter(prefix="/api/v1", tags=["specialists-exports-integrations"])


# =============================================================================
# 1. KURUMLAR, KİŞİLER VE PROJELER (/kurumlar, /kurumlar/:id)
# =============================================================================


class OrganizationIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    domain: Optional[str] = None
    notes: str = ""
    follow_up_date: Optional[datetime] = None
    latest_proposal_summary: Optional[str] = None


class ContactIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: Optional[str] = None
    title: Optional[str] = None
    phone: Optional[str] = None


class ProjectIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    organization_id: Optional[uuid.UUID] = None
    description: str = ""


@router.get("/organizations")
def list_organizations(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    """Benzer isimli kurumlar ASLA otomatik birleştirilmez; ayrı kayıtlar olarak döner."""
    orgs = db.execute(
        select(Organization).where(Organization.workspace_id == ctx.workspace.id).order_by(Organization.name.asc(), Organization.created_at.asc())
    ).scalars().all()
    items = []
    for o in orgs:
        projs = db.execute(select(Project).where(Project.organization_id == o.id)).scalars().all()
        open_qs = len(db.execute(select(Question.id).where(and_(Question.organization_id == o.id, Question.status == "open"))).all())
        open_tasks = len(db.execute(select(Task.id).where(and_(Task.organization_id == o.id, Task.status.in_(["pending_acceptance", "todo", "in_progress"])))).all())
        items.append(
            {
                "id": str(o.id),
                "name": o.name,
                "domain": o.domain,
                "follow_up_date": o.follow_up_date.isoformat() if o.follow_up_date else None,
                "latest_proposal_summary": o.latest_proposal_summary,
                "project_count": len(projs),
                "open_question_count": open_qs,
                "open_task_count": open_tasks,
                "projects": [{"id": str(p.id), "name": p.name, "status": p.status} for p in projs],
            }
        )
    return {"items": items}


@router.post("/organizations", status_code=201)
def create_organization(
    body: OrganizationIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    org = Organization(
        workspace_id=ctx.workspace.id,
        name=body.name.strip(),
        domain=body.domain,
        notes=body.notes.strip(),
        follow_up_date=body.follow_up_date,
        latest_proposal_summary=body.latest_proposal_summary,
    )
    db.add(org)
    db.commit()
    return {"id": str(org.id), "name": org.name}


@router.get("/organizations/{org_id}")
def get_organization_detail(
    org_id: uuid.UUID,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """İlişki geçmişi, karşılıklı taahhütler, tekrar açılan sorunlar, kişiler, son teklif, belgeler, takip tarihi."""
    org = db.execute(select(Organization).where(and_(Organization.id == org_id, Organization.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if org is None:
        raise HTTPException(status_code=404, detail={"code": "ORG_NOT_FOUND", "message": "Kurum bulunamadı."})

    acc_ids = list(db.execute(accessible_meeting_ids_subquery(ctx)).scalars().all())
    meetings = (
        db.execute(
            select(Meeting)
            .where(and_(Meeting.organization_id == org.id, Meeting.id.in_(acc_ids), Meeting.is_hr_interview.is_(False)))
            .order_by(Meeting.created_at.desc())
        ).scalars().all()
        if acc_ids
        else []
    )
    contacts = db.execute(select(Contact).where(Contact.organization_id == org.id)).scalars().all()
    projects = db.execute(select(Project).where(Project.organization_id == org.id)).scalars().all()
    decisions = db.execute(select(Decision).where(Decision.organization_id == org.id).order_by(Decision.created_at.desc())).scalars().all()
    tasks = db.execute(select(Task).where(Task.organization_id == org.id).order_by(Task.due_at.asc().nullslast())).scalars().all()
    # Başka toplantıda kapanmış (answered) sorular hatırlatma listesinden düşer
    open_questions = db.execute(
        select(Question).where(and_(Question.organization_id == org.id, Question.status == "open")).order_by(Question.ask_count.desc())
    ).scalars().all()
    latest_proposals = (
        db.execute(
            select(Proposal)
            .where(and_(Proposal.meeting_id.in_([m.id for m in meetings]), Proposal.kind == "proposal"))
            .order_by(Proposal.created_at.desc())
            .limit(5)
        ).scalars().all()
        if meetings
        else []
    )
    attachments = db.execute(select(Attachment).where(Attachment.organization_id == org.id)).scalars().all()

    return {
        "organization": {
            "id": str(org.id),
            "name": org.name,
            "domain": org.domain,
            "notes": org.notes,
            "follow_up_date": org.follow_up_date.isoformat() if org.follow_up_date else None,
            "latest_proposal_summary": org.latest_proposal_summary or (latest_proposals[0].text if latest_proposals else None),
        },
        "contacts": [
            {"id": str(c.id), "full_name": c.full_name, "email": c.email, "title": c.title, "phone": c.phone}
            for c in contacts
        ],
        "projects": [{"id": str(p.id), "name": p.name, "description": p.description, "status": p.status} for p in projects],
        "meetings": [
            {"id": str(m.id), "title": m.title, "local_start": m.local_start, "status": m.status}
            for m in meetings
        ],
        "decisions": [
            {"id": str(d.id), "title": d.title, "metric_value": d.metric_value, "current_version": d.current_version}
            for d in decisions
        ],
        "commitments": [
            {"id": str(t.id), "title": t.title, "status": t.status, "due_at": t.due_at.isoformat() if t.due_at else None}
            for t in tasks
        ],
        "unanswered_questions": [
            {
                "id": str(q.id),
                "text": q.text,
                "ask_count": q.ask_count,
                "first_asked_at": q.first_asked_at.isoformat(),
                "recurring_warning": q.ask_count > 1,
            }
            for q in open_questions
        ],
        "latest_proposals": [{"id": str(p.id), "text": p.text, "status": p.status, "created_at": p.created_at.isoformat()} for p in latest_proposals],
        "attachments": [{"id": str(a.id), "filename": a.filename, "byte_size": a.byte_size} for a in attachments],
    }


@router.post("/organizations/{org_id}/contacts", status_code=201)
def add_org_contact(
    org_id: uuid.UUID,
    body: ContactIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    c = Contact(
        workspace_id=ctx.workspace.id,
        organization_id=org_id,
        full_name=body.full_name.strip(),
        email=body.email,
        title=body.title,
        phone=body.phone,
    )
    db.add(c)
    db.commit()
    return {"id": str(c.id), "full_name": c.full_name}


@router.post("/projects", status_code=201)
def create_project(
    body: ProjectIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    p = Project(
        workspace_id=ctx.workspace.id,
        organization_id=body.organization_id,
        name=body.name.strip(),
        description=body.description.strip(),
    )
    db.add(p)
    db.commit()
    return {"id": str(p.id), "name": p.name, "organization_id": str(p.organization_id) if p.organization_id else None}


# =============================================================================
# 2. TEKLİF KARŞILAŞTIRMA (/karsilastir) — SUNUCU TARAFI HESAPLAMA
# =============================================================================


class CriterionIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    metric_type: Literal["price", "delivery_days", "warranty_months", "sla", "risk", "number"] = "number"
    unit: str = ""
    direction: Literal["higher_better", "lower_better"] = "higher_better"
    min_val: Decimal
    max_val: Decimal
    weight: Decimal = Decimal("20")
    is_critical: bool = False
    options_values: dict[str, Any] = Field(default_factory=dict)


class ComparisonCreateIn(BaseModel):
    title: str = Field(min_length=2, max_length=240)
    category: Literal["supplier", "partnership", "investment"] = "supplier"
    base_currency: str = Field(default="TRY", max_length=3)
    fx_rates: dict[str, Any] = Field(default_factory=dict)
    options: list[dict[str, Any]] = Field(min_length=1)
    criteria: list[CriterionIn] = Field(default_factory=list)


class ComparisonEvaluateIn(BaseModel):
    weight_overrides: dict[str, float] = Field(default_factory=dict)
    fx_rates: Optional[dict[str, Any]] = None


@router.get("/comparisons")
def list_comparisons(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    comps = db.execute(select(Comparison).where(Comparison.workspace_id == ctx.workspace.id).order_by(Comparison.created_at.desc())).scalars().all()
    items = []
    for c in comps:
        crits = db.execute(select(Criterion).where(Criterion.comparison_id == c.id).order_by(Criterion.created_at.asc())).scalars().all()
        ev = evaluate_comparison(c, crits)
        ev["options"] = c.options
        ev["criteria"] = [
            {
                "id": str(cr.id),
                "name": cr.name,
                "metric_type": cr.metric_type,
                "unit": cr.unit,
                "direction": cr.direction,
                "min_val": float(cr.min_val),
                "max_val": float(cr.max_val),
                "weight": float(cr.weight),
                "is_critical": cr.is_critical,
                "options_values": cr.options_values,
            }
            for cr in crits
        ]
        items.append(ev)
    return {"items": items}


@router.post("/comparisons", status_code=201)
def create_comparison(
    body: ComparisonCreateIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    comp = Comparison(
        workspace_id=ctx.workspace.id,
        title=body.title.strip(),
        category=body.category,
        base_currency=body.base_currency.upper()[:3],
        fx_rates=body.fx_rates,
        options=body.options,
        created_by=ctx.user.id,
    )
    db.add(comp)
    db.flush()
    crits = []
    for cr in body.criteria:
        c = Criterion(
            workspace_id=ctx.workspace.id,
            comparison_id=comp.id,
            name=cr.name.strip(),
            metric_type=cr.metric_type,
            unit=cr.unit,
            direction=cr.direction,
            min_val=cr.min_val,
            max_val=cr.max_val,
            weight=cr.weight,
            is_critical=cr.is_critical,
            options_values=cr.options_values,
        )
        db.add(c)
        crits.append(c)
    db.commit()
    return evaluate_comparison(comp, crits)


@router.post("/comparisons/{comparison_id}/evaluate")
def evaluate_comparison_endpoint(
    comparison_id: uuid.UUID,
    body: ComparisonEvaluateIn,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Duyarlılık kaydırıcısı veya tarihli kur güncellemesiyle sunucu tarafında yeniden hesaplar."""
    comp = db.execute(select(Comparison).where(and_(Comparison.id == comparison_id, Comparison.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if comp is None:
        raise HTTPException(status_code=404, detail={"code": "COMPARISON_NOT_FOUND", "message": "Karşılaştırma bulunamadı."})
    if body.fx_rates is not None:
        comp.fx_rates = body.fx_rates
        db.commit()
    crits = db.execute(select(Criterion).where(Criterion.comparison_id == comp.id)).scalars().all()
    return evaluate_comparison(comp, crits, weight_overrides=body.weight_overrides)


# =============================================================================
# 3. İK MÜLAKATLARI (/mulakatlar) — YALNIZ YETKİLİ İK GRUBU, SIFIR OTOMATİK PUANLAMA
# =============================================================================


class InterviewReviewIn(BaseModel):
    meeting_id: Optional[uuid.UUID] = None
    candidate_label: str = Field(min_length=2, max_length=200)
    role_title: str = Field(min_length=2, max_length=200)
    role_requirements: list[dict[str, Any]] = Field(default_factory=list)
    stated_experiences: list[dict[str, Any]] = Field(default_factory=list)
    unasked_topics: list[str] = Field(default_factory=list)
    technical_followups: list[str] = Field(default_factory=list)
    interviewer_notes: str = ""


@router.get("/interviews")
def list_interviews(ctx: AuthContext = Depends(require_hr), db: Session = Depends(get_db)):
    rows = db.execute(
        select(InterviewReview).where(InterviewReview.workspace_id == ctx.workspace.id).order_by(InterviewReview.created_at.desc())
    ).scalars().all()
    return {
        "policy_notice": (
            "MindMeet İK görünümü ayrımcı çıkarım, ses/yüz kişilik veya dürüstlük analizi, "
            "otomatik aday puanı, sıralama, eleme ya da işe alım kararı ÜRETMEZ. "
            "Yalnızca adayın kendi beyanlarına dayalı teknik kanıtlar ve insan görüşmeci notları tutulur."
        ),
        "items": [
            {
                "id": str(r.id),
                "meeting_id": str(r.meeting_id) if r.meeting_id else None,
                "candidate_label": r.candidate_label,
                "role_title": r.role_title,
                "role_requirements": r.role_requirements,
                "stated_experiences": r.stated_experiences,
                "unasked_topics": r.unasked_topics,
                "technical_followups": r.technical_followups,
                "interviewer_notes": r.interviewer_notes,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
    }


@router.post("/interviews", status_code=201)
def create_interview_review(
    body: InterviewReviewIn,
    ctx: AuthContext = Depends(require_hr),
    db: Session = Depends(get_db),
):
    r = InterviewReview(
        workspace_id=ctx.workspace.id,
        meeting_id=body.meeting_id,
        candidate_label=body.candidate_label.strip(),
        role_title=body.role_title.strip(),
        role_requirements=body.role_requirements,
        stated_experiences=body.stated_experiences,
        unasked_topics=body.unasked_topics,
        technical_followups=body.technical_followups,
        interviewer_notes=body.interviewer_notes,
        created_by=ctx.user.id,
    )
    db.add(r)
    db.commit()
    return {"id": str(r.id), "candidate_label": r.candidate_label, "role_title": r.role_title}


# =============================================================================
# 4. RAPORLAR (/raporlar) — PAY/PAYDA, KAYNAK LİSTE, "VERİ YOK", KİŞİSEL SIRALAMA YOK
# =============================================================================


@router.get("/reports/overview")
def get_reports_overview(
    days: int = Query(default=7, ge=1, le=90),
    team_hourly_rate: Optional[float] = Query(default=None, ge=0),
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    acc_ids = list(db.execute(accessible_meeting_ids_subquery(ctx)).scalars().all())

    # 1. Haftalık toplantı süresi (İK hariç ekip özetleri)
    occs = (
        db.execute(
            select(Occurrence, Meeting)
            .join(Meeting, Meeting.id == Occurrence.meeting_id)
            .where(
                and_(
                    Occurrence.workspace_id == ctx.workspace.id,
                    Occurrence.meeting_id.in_(acc_ids),
                    Meeting.is_hr_interview.is_(False),
                    Occurrence.status != "cancelled",
                    Occurrence.start_at >= since,
                    Occurrence.start_at <= now + timedelta(days=1),
                )
            )
        ).all()
        if acc_ids
        else []
    )
    total_minutes = sum(int((o.end_at - o.start_at).total_seconds() // 60) for o, _m in occs)
    total_hours = round(total_minutes / 60.0, 2)

    # 2. Vadesi gelen görevlerin zamanında tamamlanma oranı (payda 0 -> "Veri yok")
    due_tasks = db.execute(
        select(Task).where(
            and_(
                Task.workspace_id == ctx.workspace.id,
                Task.due_at.is_not(None),
                Task.due_at >= since,
                Task.due_at <= now,
            )
        )
    ).scalars().all()
    on_time_tasks = [t for t in due_tasks if t.status == "done" and t.completed_at and t.completed_at <= t.due_at]
    task_denom = len(due_tasks)
    task_num = len(on_time_tasks)
    on_time_display = f"%{round((task_num / task_denom) * 100)}" if task_denom > 0 else "Veri yok"

    # 3. Kararların takibi (beklenen etkisi girilmemiş karar başarısız sayılmaz!)
    decs = db.execute(
        select(Decision).where(and_(Decision.workspace_id == ctx.workspace.id, Decision.created_at >= since))
    ).scalars().all()
    tracked_decs = [d for d in decs if d.expected_impact]
    evaluated_decs = [d for d in tracked_decs if d.actual_outcome]
    dec_display = f"%{round((len(evaluated_decs) / len(tracked_decs)) * 100)}" if len(tracked_decs) > 0 else "Veri yok"

    # 4. Açık soruların yaşı ve tekrar gündeme gelen başlıklar
    open_qs = db.execute(
        select(Question).where(and_(Question.workspace_id == ctx.workspace.id, Question.status == "open"))
    ).scalars().all()
    avg_q_age_days = (
        round(sum((now - q.first_asked_at).total_seconds() / 86400.0 for q in open_qs) / len(open_qs), 1)
        if open_qs
        else None
    )
    recurring_topics = [
        {"question_id": str(q.id), "text": q.text, "ask_count": q.ask_count, "first_asked_at": q.first_asked_at.isoformat()}
        for q in open_qs
        if q.ask_count > 1
    ]

    # İsteğe bağlı toplu ekip saat maliyeti (kişisel sıralama YOK!)
    effective_rate = team_hourly_rate if team_hourly_rate is not None else (
        float(ctx.workspace.hourly_cost_rate) if ctx.workspace.hourly_cost_rate is not None else None
    )
    estimated_cost = round(total_hours * effective_rate, 2) if effective_rate is not None else None

    return {
        "period_days": days,
        "period_start": since.isoformat(),
        "period_end": now.isoformat(),
        "policy_notice": "Raporlar yalnızca takım düzeyinde toplu ölçüm sunar; bireysel performans sıralaması yapılmaz.",
        "metrics": {
            "meeting_duration": {
                "label": "Toplantı süresi",
                "total_minutes": total_minutes,
                "total_hours": total_hours,
                "numerator": len(occs),
                "denominator": len(occs),
                "display": f"{total_hours} saat ({len(occs)} oturum)" if occs else "Veri yok",
                "sources": [{"meeting_id": str(m.id), "title": m.title, "start_at": o.start_at.isoformat()} for o, m in occs],
            },
            "on_time_tasks": {
                "label": "Zamanında tamamlanan görev oranı",
                "numerator": task_num,
                "denominator": task_denom,
                "display": on_time_display,
                "sources": [{"task_id": str(t.id), "title": t.title, "status": t.status, "due_at": t.due_at.isoformat()} for t in due_tasks],
            },
            "decision_follow_up": {
                "label": "Etkisi ölçülen karar oranı",
                "numerator": len(evaluated_decs),
                "denominator": len(tracked_decs),
                "total_decisions": len(decs),
                "display": dec_display,
                "note": "Beklenen etkisi girilmemiş kararlar başarısız sayılmaz ve paydaya eklenmez.",
                "sources": [{"decision_id": str(d.id), "title": d.title, "actual_outcome": d.actual_outcome} for d in decs],
            },
            "open_question_age": {
                "label": "Açık soruların ortalama yaşı",
                "numerator": len(open_qs),
                "denominator": len(open_qs),
                "avg_days": avg_q_age_days,
                "display": f"{avg_q_age_days} gün ({len(open_qs)} soru)" if avg_q_age_days is not None else "Veri yok",
                "sources": [{"question_id": str(q.id), "text": q.text, "ask_count": q.ask_count, "first_asked_at": q.first_asked_at.isoformat()} for q in open_qs],
            },
            "recurring_topics": recurring_topics,
            "team_cost_estimate": {
                "hourly_rate": effective_rate,
                "currency": ctx.workspace.hourly_cost_currency,
                "estimated_total": estimated_cost,
                "display": f"{estimated_cost:,.2f} {ctx.workspace.hourly_cost_currency}" if estimated_cost is not None else "Oran girilmedi",
            },
        },
    }


# =============================================================================
# 5. DIŞA AKTARMA (PDF/DOCX/MD/CSV), E-POSTA TASLAĞI VE SÜRELİ PAYLAŞIM
# =============================================================================


def _build_export_bundle(db: Session, mtg: Meeting) -> dict[str, Any]:
    """Özel notları KESİNLİKLE dahil etmeden toplantı paketi hazırlar."""
    run = db.execute(select(AnalysisRun).where(AnalysisRun.meeting_id == mtg.id).order_by(AnalysisRun.created_at.desc())).scalars().first()
    decs = db.execute(select(Decision).where(Decision.meeting_id == mtg.id)).scalars().all()
    props = db.execute(select(Proposal).where(Proposal.meeting_id == mtg.id)).scalars().all()
    tasks = db.execute(select(Task).where(Task.meeting_id == mtg.id)).scalars().all()
    qs = db.execute(select(Question).where(Question.meeting_id == mtg.id)).scalars().all()
    risks = db.execute(select(Risk).where(Risk.meeting_id == mtg.id)).scalars().all()
    segs = db.execute(select(Segment).where(Segment.meeting_id == mtg.id).order_by(Segment.start_ms.asc())).scalars().all()
    users_map = {u.id: u.full_name for u in db.execute(select(User)).scalars().all()}

    dec_list = []
    for d in decs:
        dv = db.execute(
            select(DecisionVersion).where(and_(DecisionVersion.decision_id == d.id, DecisionVersion.version_num == d.current_version))
        ).scalar_one_or_none()
        dec_list.append(
            {
                "title": d.title,
                "current_version": d.current_version,
                "owner_name": users_map.get(d.owner_id) if d.owner_id else "",
                "review_date": d.review_date.isoformat() if d.review_date else "",
                "source_quote": dv.source_quote if dv else "",
            }
        )

    prop_list = []
    for p in props:
        ev = db.execute(select(Evidence).where(and_(Evidence.entity_type == "proposal", Evidence.entity_id == p.id))).scalars().first()
        prop_list.append(
            {
                "kind": p.kind,
                "status": p.status,
                "text": p.text,
                "owner_name_raw": p.owner_name_raw,
                "due_at": p.due_at.isoformat() if p.due_at else "",
                "source_quote": ev.quote if ev else "",
            }
        )

    return {
        "meeting": {
            "id": str(mtg.id),
            "title": mtg.title,
            "local_start": mtg.local_start,
            "timezone": mtg.timezone,
            "meeting_type": mtg.meeting_type,
            "status": mtg.status,
        },
        "executive_summary": run.executive_summary if run else "",
        "decisions": dec_list,
        "proposals": prop_list,
        "tasks": [
            {
                "title": t.title,
                "status": t.status,
                "owner_name": users_map.get(t.owner_id) if t.owner_id else (t.owner_name_raw or ""),
                "due_at": t.due_at.isoformat() if t.due_at else "",
                "source_quote": t.source_quote or "",
            }
            for t in tasks
        ],
        "questions": [
            {"text": q.text, "status": q.status, "source_quote": q.source_quote or ""}
            for q in qs
        ],
        "risks": [{"title": r.title, "severity": r.severity} for r in risks],
        "segments": [
            {"speaker_label": s.speaker_label, "start_ms": s.start_ms, "text": s.text}
            for s in segs
        ],
    }


@router.get("/meetings/{meeting_id}/export")
def export_meeting(
    meeting_id: uuid.UUID,
    format: Literal["pdf", "docx", "md", "csv"] = Query(default="pdf"),
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    mtg = check_meeting_access(db, ctx, meeting_id)
    bundle = _build_export_bundle(db, mtg)
    safe_base = f"mindmeet_{str(mtg.id)[:8]}"
    headers = {"Cache-Control": "private, no-store"}

    if format == "md":
        content = render_meeting_markdown(bundle).encode("utf-8")
        headers["Content-Disposition"] = f'attachment; filename="{safe_base}.md"'
        return Response(content=content, media_type="text/markdown; charset=utf-8", headers=headers)
    if format == "csv":
        content = render_meeting_csv(bundle)
        headers["Content-Disposition"] = f'attachment; filename="{safe_base}.csv"'
        return Response(content=content, media_type="text/csv; charset=utf-8", headers=headers)
    if format == "docx":
        content = render_meeting_docx(bundle)
        headers["Content-Disposition"] = f'attachment; filename="{safe_base}.docx"'
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers=headers,
        )
    content = render_meeting_pdf(bundle)
    headers["Content-Disposition"] = f'attachment; filename="{safe_base}.pdf"'
    return Response(content=content, media_type="application/pdf", headers=headers)


class EmailDraftIn(BaseModel):
    recipients: list[str] = Field(min_length=1)
    subject: Optional[str] = None
    confirmed: bool = False


@router.post("/meetings/{meeting_id}/email-draft")
def meeting_email_draft(
    meeting_id: uuid.UUID,
    body: EmailDraftIn,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Alıcı ve içerik önizlemesi sunar; açık kullanıcı onayı olmadan gerçek e-posta göndermez."""
    mtg = check_meeting_access(db, ctx, meeting_id)
    bundle = _build_export_bundle(db, mtg)
    md_body = render_meeting_markdown(bundle)
    subject = body.subject or f"MindMeet Özeti: {mtg.title}"

    if not body.confirmed:
        return {
            "status": "preview",
            "recipients": body.recipients,
            "subject": subject,
            "body_preview": md_body,
            "requires_confirmation": True,
            "notice": "Alıcı listesini ve özel notların hariç tutulduğunu doğrulayıp 'Gönderimi onayla' seçin.",
        }

    if ctx.workspace.is_demo:
        return {
            "status": "blocked_demo",
            "message": "Örnek alanda gerçek e-posta çıkışı kapalıdır; taslak önizlemesi doğrulandı.",
        }

    settings = get_settings()
    if not settings.smtp_host:
        return {
            "status": "smtp_not_configured",
            "message": "SMTP sunucusu yapılandırılmadı (.env -> SMTP_HOST). Taslak hazırlandı ancak gerçek gönderim yapılmadı.",
        }

    return {
        "status": "queued_preview",
        "recipients": body.recipients,
        "subject": subject,
        "message": "E-posta gönderim taslağı onaylandı (harici SMTP teslimi ortam yapılandırmasına bağlıdır).",
    }


class ShareCreateIn(BaseModel):
    expires_hours: int = Field(default=72, ge=1, le=720)


@router.post("/meetings/{meeting_id}/shares", status_code=201)
def create_share_link(
    meeting_id: uuid.UUID,
    body: ShareCreateIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Süreli, iptal edilebilir ve erişim günlükli toplantı paylaşım bağlantısı (tüm kuruma erişim açmaz!)."""
    mtg = check_meeting_access(db, ctx, meeting_id)
    if mtg.is_hr_interview:
        raise HTTPException(status_code=403, detail={"code": "HR_SHARE_FORBIDDEN", "message": "İK mülakat kayıtları harici bağlantıyla paylaşılamaz."})
    raw = generate_token(28)
    now = datetime.now(timezone.utc)
    sh = Share(
        workspace_id=ctx.workspace.id,
        meeting_id=mtg.id,
        token_hash=hash_token(raw),
        created_by=ctx.user.id,
        expires_at=now + timedelta(hours=body.expires_hours),
    )
    db.add(sh)
    db.commit()
    return {
        "share_id": str(sh.id),
        "token": raw,
        "share_url": f"/api/v1/shares/public/{raw}",
        "expires_at": sh.expires_at.isoformat(),
        "scope_notice": "Bu bağlantı yalnızca bu toplantının özel notlar hariç özetini gösterir; kuruma veya diğer toplantılara erişim açmaz.",
    }


@router.get("/meetings/{meeting_id}/shares")
def list_shares(meeting_id: uuid.UUID, ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    check_meeting_access(db, ctx, meeting_id)
    rows = db.execute(select(Share).where(Share.meeting_id == meeting_id).order_by(Share.created_at.desc())).scalars().all()
    return {
        "shares": [
            {
                "id": str(s.id),
                "expires_at": s.expires_at.isoformat(),
                "revoked_at": s.revoked_at.isoformat() if s.revoked_at else None,
                "access_count": s.access_count,
                "last_accessed_at": s.last_accessed_at.isoformat() if s.last_accessed_at else None,
                "access_log": s.access_log[-10:],
            }
            for s in rows
        ]
    }


@router.delete("/shares/{share_id}")
def revoke_share(share_id: uuid.UUID, ctx: AuthContext = Depends(require_min_role("editor")), db: Session = Depends(get_db)):
    sh = db.execute(select(Share).where(and_(Share.id == share_id, Share.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if sh is None:
        raise HTTPException(status_code=404, detail={"code": "SHARE_NOT_FOUND", "message": "Paylaşım bağlantısı bulunamadı."})
    sh.revoked_at = datetime.now(timezone.utc)
    db.commit()
    return {"revoked": True}


@router.get("/shares/public/{token}")
def view_public_share(token: str, response: Response, db: Session = Depends(get_db)):
    """Sadece bu tek toplantının özel notlar hariç özetini döner; süresi dolmuş veya iptal edilmişse 410/404."""
    set_rls_context(db, bypass_mode="share")
    now = datetime.now(timezone.utc)
    sh = db.execute(select(Share).where(Share.token_hash == hash_token(token))).scalar_one_or_none()
    if sh is None or sh.revoked_at is not None:
        raise HTTPException(status_code=404, detail={"code": "SHARE_INVALID", "message": "Paylaşım bağlantısı geçersiz veya iptal edilmiş."})
    if sh.expires_at <= now:
        raise HTTPException(status_code=410, detail={"code": "SHARE_EXPIRED", "message": "Paylaşım bağlantısının süresi dolmuş."})

    mtg = db.get(Meeting, sh.meeting_id)
    if mtg is None or mtg.is_hr_interview:
        raise HTTPException(status_code=404, detail={"code": "SHARE_UNAVAILABLE", "message": "Paylaşılan içerik artık mevcut değil."})

    sh.access_count += 1
    sh.last_accessed_at = now
    sh.access_log = list(sh.access_log or [])[-29:] + [{"at": now.isoformat()}]
    bundle = _build_export_bundle(db, mtg)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"share_id": str(sh.id), "expires_at": sh.expires_at.isoformat(), "bundle": bundle}


# =============================================================================
# 6. TAKVİM ENTEGRASYONLARI (ICS, GOOGLE CALENDAR, MICROSOFT GRAPH)
# =============================================================================


@router.get("/integrations/calendars")
def list_calendar_integrations(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    accs = db.execute(select(CalendarAccount).where(CalendarAccount.workspace_id == ctx.workspace.id)).scalars().all()
    return {
        "accounts": [
            {
                "id": str(a.id),
                "provider": a.provider,
                "account_email": a.account_email,
                "scopes": a.scopes,
                "can_write": a.can_write,
                "status": a.status,
                "last_sync_at": a.last_sync_at.isoformat() if a.last_sync_at else None,
                "last_error": a.last_error,
            }
            for a in accs
        ],
        "google_oauth": build_oauth_pkce_start("google", allow_write=False),
        "microsoft_oauth": build_oauth_pkce_start("microsoft", allow_write=False),
    }


@router.post("/integrations/calendars/{provider}/oauth-start")
def start_calendar_oauth(
    provider: Literal["google", "microsoft"],
    allow_write: bool = Query(default=False),
    ctx: AuthContext = Depends(require_auth),
):
    """En az yetki (okuma/yazma ayrı) + PKCE + state üretir."""
    return build_oauth_pkce_start(provider, allow_write=allow_write)


@router.get("/integrations/ics/export")
def export_workspace_ics(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    acc_ids = list(db.execute(accessible_meeting_ids_subquery(ctx)).scalars().all())
    rows = (
        db.execute(
            select(Occurrence, Meeting)
            .join(Meeting, Meeting.id == Occurrence.meeting_id)
            .where(and_(Occurrence.workspace_id == ctx.workspace.id, Occurrence.meeting_id.in_(acc_ids), Meeting.is_hr_interview.is_(False)))
            .order_by(Occurrence.start_at.asc())
        ).all()
        if acc_ids
        else []
    )
    ics_bytes = export_occurrences_to_ics(rows, calendar_name=f"MindMeet AI — {ctx.workspace.name}")
    return Response(
        content=ics_bytes,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="mindmeet-takvim.ics"', "Cache-Control": "private, no-store"},
    )


@router.post("/integrations/ics/import")
async def import_ics_calendar(
    file: UploadFile = File(...),
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """ICS içe aktarma — harici kimlik + seri örneği (external_id + series_instance_id) ile tekrarları önler."""
    raw = await file.read()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail={"code": "ICS_TOO_LARGE", "message": "ICS dosyası 5 MB sınırını aşıyor."})
    try:
        events = parse_ics_events(raw, default_tz=ctx.user.timezone or "Europe/Istanbul")
    except Exception as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_ICS", "message": f"ICS dosyası okunamadı: {exc}"}) from exc

    acc = db.execute(
        select(CalendarAccount).where(
            and_(CalendarAccount.workspace_id == ctx.workspace.id, CalendarAccount.user_id == ctx.user.id, CalendarAccount.provider == "ics")
        )
    ).scalar_one_or_none()
    if acc is None:
        acc = CalendarAccount(
            workspace_id=ctx.workspace.id,
            user_id=ctx.user.id,
            provider="ics",
            account_email=ctx.user.email,
            scopes=["ics.import"],
            can_write=False,
        )
        db.add(acc)
        db.flush()

    created = 0
    updated = 0
    cancelled = 0
    for ev in events:
        ext_rec = db.execute(
            select(ExternalEvent).where(
                and_(
                    ExternalEvent.calendar_account_id == acc.id,
                    ExternalEvent.external_id == ev["external_id"],
                    ExternalEvent.series_instance_id == ev["series_instance_id"],
                )
            )
        ).scalar_one_or_none()
        if ext_rec is not None and ext_rec.occurrence_id:
            occ = db.get(Occurrence, ext_rec.occurrence_id)
            if occ:
                if ev["cancelled"]:
                    occ.status = "cancelled"
                    cancelled += 1
                else:
                    occ.start_at = ev["start_at"]
                    occ.end_at = ev["end_at"]
                    occ.local_start = ev["local_start"]
                    occ.title_override = ev["title"]
                    updated += 1
            ext_rec.sync_status = "cancelled" if ev["cancelled"] else "synced"
            continue

        if ev["cancelled"]:
            continue

        mtg = Meeting(
            workspace_id=ctx.workspace.id,
            title=ev["title"],
            description=ev["description"],
            location_type="online" if "http" in ev["location"].lower() else "physical",
            meeting_url=ev["location"] if ev["location"].lower().startswith("http") else None,
            room_name=ev["location"] if ev["location"] and not ev["location"].lower().startswith("http") else None,
            timezone=ev["timezone"],
            local_start=ev["local_start"],
            duration_minutes=ev["duration_minutes"],
            created_by=ctx.user.id,
        )
        db.add(mtg)
        db.flush()
        occ = Occurrence(
            workspace_id=ctx.workspace.id,
            meeting_id=mtg.id,
            start_at=ev["start_at"],
            end_at=ev["end_at"],
            timezone=ev["timezone"],
            local_start=ev["local_start"],
            alerts_config=mtg.default_alerts,
        )
        db.add(occ)
        db.flush()
        db.add(
            ExternalEvent(
                workspace_id=ctx.workspace.id,
                calendar_account_id=acc.id,
                external_id=ev["external_id"],
                series_instance_id=ev["series_instance_id"],
                meeting_id=mtg.id,
                occurrence_id=occ.id,
                raw_summary={"title": ev["title"]},
                sync_status="synced",
            )
        )
        created += 1

    acc.last_sync_at = datetime.now(timezone.utc)
    bump_workspace_device_revisions(db, ctx.workspace.id)
    db.commit()
    return {"created": created, "updated": updated, "cancelled": cancelled, "total_parsed": len(events)}


class WebhookEventIn(BaseModel):
    provider: Literal["google", "microsoft"]
    webhook_delivery_id: str = Field(min_length=4, max_length=160)
    external_id: str
    series_instance_id: str = ""
    action: Literal["upsert", "delete"] = "upsert"
    title: Optional[str] = None
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    etag: Optional[str] = None


@router.post("/integrations/calendars/webhook-sync")
def sync_calendar_webhook_contract(
    body: WebhookEventIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Yinelenen webhook, silinmiş olay, saat kayması ve eşzamanlı düzenleme sözleşme işleyicisi."""
    acc = db.execute(
        select(CalendarAccount).where(
            and_(CalendarAccount.workspace_id == ctx.workspace.id, CalendarAccount.provider == body.provider)
        )
    ).scalars().first()
    if acc is None:
        acc = CalendarAccount(
            workspace_id=ctx.workspace.id,
            user_id=ctx.user.id,
            provider=body.provider,
            account_email=ctx.user.email,
            scopes=["calendar.readonly"],
            can_write=False,
        )
        db.add(acc)
        db.flush()

    if acc.status == "expired":
        raise HTTPException(
            status_code=401,
            detail={"code": "CALENDAR_TOKEN_EXPIRED", "message": "Takvim yetki belirtecinin süresi dolmuş; bağlantıyı yeniden onaylayın."},
        )

    # Yinelenen webhook tekilleştirme
    existing = db.execute(
        select(ExternalEvent).where(
            and_(
                ExternalEvent.calendar_account_id == acc.id,
                ExternalEvent.external_id == body.external_id,
                ExternalEvent.series_instance_id == body.series_instance_id,
            )
        )
    ).scalar_one_or_none()

    if existing and existing.etag and body.etag and existing.etag == body.etag and body.action == "upsert":
        return {"deduplicated": True, "action": "noop", "external_id": body.external_id}

    if body.action == "delete":
        if existing and existing.occurrence_id:
            occ = db.get(Occurrence, existing.occurrence_id)
            if occ:
                occ.status = "cancelled"
            existing.sync_status = "deleted"
            bump_workspace_device_revisions(db, ctx.workspace.id)
            db.commit()
            return {"deduplicated": False, "action": "deleted", "occurrence_id": str(existing.occurrence_id)}
        return {"deduplicated": True, "action": "already_deleted"}

    if not body.start_at or not body.end_at:
        raise HTTPException(status_code=400, detail={"code": "MISSING_TIMES", "message": "start_at ve end_at zorunludur."})

    if existing and existing.occurrence_id:
        occ = db.get(Occurrence, existing.occurrence_id)
        if occ:
            occ.start_at = body.start_at
            occ.end_at = body.end_at
            if body.title:
                occ.title_override = body.title
        existing.etag = body.etag
        existing.sync_status = "synced"
        bump_workspace_device_revisions(db, ctx.workspace.id)
        db.commit()
        return {"deduplicated": False, "action": "updated", "occurrence_id": str(existing.occurrence_id)}

    mtg = Meeting(
        workspace_id=ctx.workspace.id,
        title=(body.title or "Harici Takvim Etkinliği")[:240],
        timezone="UTC",
        local_start=body.start_at.strftime("%Y-%m-%dT%H:%M:%S"),
        duration_minutes=max(5, int((body.end_at - body.start_at).total_seconds() // 60)),
        created_by=ctx.user.id,
    )
    db.add(mtg)
    db.flush()
    occ = Occurrence(
        workspace_id=ctx.workspace.id,
        meeting_id=mtg.id,
        start_at=body.start_at,
        end_at=body.end_at,
        timezone="UTC",
        local_start=body.start_at.strftime("%Y-%m-%dT%H:%M:%S"),
        alerts_config=mtg.default_alerts,
    )
    db.add(occ)
    db.flush()
    db.add(
        ExternalEvent(
            workspace_id=ctx.workspace.id,
            calendar_account_id=acc.id,
            external_id=body.external_id,
            series_instance_id=body.series_instance_id,
            meeting_id=mtg.id,
            occurrence_id=occ.id,
            etag=body.etag,
            sync_status="synced",
        )
    )
    bump_workspace_device_revisions(db, ctx.workspace.id)
    db.commit()
    return {"deduplicated": False, "action": "created", "meeting_id": str(mtg.id), "occurrence_id": str(occ.id)}


# =============================================================================
# 7. BİLDİRİMLER, KİŞİSELLEŞTİRME VE GİZLİLİK / SİLME
# =============================================================================


class NotificationPrefIn(BaseModel):
    in_app_enabled: Optional[bool] = None
    email_enabled: Optional[bool] = None
    web_push_enabled: Optional[bool] = None
    device_enabled: Optional[bool] = None
    quiet_start: Optional[str] = None
    quiet_end: Optional[str] = None
    digest_enabled: Optional[bool] = None
    push_subscription: Optional[dict[str, Any]] = None


@router.get("/notifications")
def list_notifications(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    rows = db.execute(
        select(Notification)
        .where(and_(Notification.workspace_id == ctx.workspace.id, Notification.user_id == ctx.user.id))
        .order_by(Notification.created_at.desc())
        .limit(50)
    ).scalars().all()
    pref = db.execute(
        select(NotificationPreference).where(
            and_(NotificationPreference.workspace_id == ctx.workspace.id, NotificationPreference.user_id == ctx.user.id)
        )
    ).scalar_one_or_none()
    return {
        "vapid_public_key": get_settings().vapid_public_key or None,
        "preferences": (
            {
                "in_app_enabled": pref.in_app_enabled,
                "email_enabled": pref.email_enabled,
                "web_push_enabled": pref.web_push_enabled,
                "device_enabled": pref.device_enabled,
                "quiet_start": pref.quiet_start,
                "quiet_end": pref.quiet_end,
                "digest_enabled": pref.digest_enabled,
                "has_push_subscription": bool(pref.push_subscription),
            }
            if pref
            else None
        ),
        "items": [
            {
                "id": str(n.id),
                "channel": n.channel,
                "title": n.title,
                "body": n.body,
                "delivery_status": n.delivery_status,
                "read_at": n.read_at.isoformat() if n.read_at else None,
                "created_at": n.created_at.isoformat(),
            }
            for n in rows
        ],
    }


@router.patch("/notifications/preferences")
def update_notification_preferences(
    body: NotificationPrefIn,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    pref = db.execute(
        select(NotificationPreference).where(
            and_(NotificationPreference.workspace_id == ctx.workspace.id, NotificationPreference.user_id == ctx.user.id)
        )
    ).scalar_one_or_none()
    if pref is None:
        pref = NotificationPreference(workspace_id=ctx.workspace.id, user_id=ctx.user.id)
        db.add(pref)
    for field in ("in_app_enabled", "email_enabled", "web_push_enabled", "device_enabled", "quiet_start", "quiet_end", "digest_enabled", "push_subscription"):
        val = getattr(body, field)
        if val is not None:
            setattr(pref, field, val)
    db.commit()
    return {"updated": True}


@router.post("/notifications/{notification_id}/read")
def mark_notification_read(
    notification_id: uuid.UUID,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Okundu -> delivery_status='user_seen' (gönderildi / cihaz aldı / kullanıcı gördü ayrımı)."""
    n = db.execute(
        select(Notification).where(and_(Notification.id == notification_id, Notification.user_id == ctx.user.id))
    ).scalar_one_or_none()
    if n is None:
        raise HTTPException(status_code=404, detail={"code": "NOTIFICATION_NOT_FOUND", "message": "Bildirim bulunamadı."})
    n.read_at = datetime.now(timezone.utc)
    n.delivery_status = "user_seen"
    db.commit()
    return {"id": str(n.id), "delivery_status": n.delivery_status}


class PreferenceUpdateIn(BaseModel):
    view_profile: Optional[Literal["manager", "member", "hr"]] = None
    opt_in_ranking: Optional[bool] = None
    priority_weights: Optional[dict[str, float]] = None
    feedback_action: Optional[Literal["correct", "forget", "reset"]] = None
    feedback_topic: Optional[str] = None


@router.get("/preferences")
def get_preferences(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    pref = db.execute(
        select(Preference).where(and_(Preference.workspace_id == ctx.workspace.id, Preference.user_id == ctx.user.id))
    ).scalar_one_or_none()
    if pref is None:
        pref = Preference(workspace_id=ctx.workspace.id, user_id=ctx.user.id, view_profile="member")
        db.add(pref)
        db.commit()
    return {
        "view_profile": pref.view_profile,
        "opt_in_ranking": pref.opt_in_ranking,
        "priority_weights": pref.priority_weights,
        "ranking_history": pref.ranking_history,
        "security_notice": "Görünüm tercihleri yalnızca kart sıralamasını düzenler; erişim yetkilerinizi (ACL veya İK izni) hiçbir zaman genişletmez.",
        "why_shown_explanation": (
            f"Aktif profil '{pref.view_profile}': "
            + (
                "Maliyet, risk ve açık kararlar üstte gösterilir."
                if pref.view_profile == "manager"
                else ("İş gereklilikleri ve yetkili İK özetleri önceliklidir." if pref.view_profile == "hr" else "Kendi görevleriniz ve yaklaşan toplantı hazırlığı üstte gösterilir.")
            )
        ),
    }


@router.patch("/preferences")
def update_preferences(
    body: PreferenceUpdateIn,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    pref = db.execute(
        select(Preference).where(and_(Preference.workspace_id == ctx.workspace.id, Preference.user_id == ctx.user.id))
    ).scalar_one_or_none()
    if pref is None:
        pref = Preference(workspace_id=ctx.workspace.id, user_id=ctx.user.id)
        db.add(pref)
    if body.view_profile is not None:
        # Tercih değişikliği İK veya admin yetkisi VERMEZ!
        pref.view_profile = body.view_profile
    if body.opt_in_ranking is not None:
        pref.opt_in_ranking = body.opt_in_ranking
    if body.priority_weights is not None:
        pref.priority_weights = body.priority_weights
    if body.feedback_action == "reset":
        pref.priority_weights = {}
        pref.ranking_history = []
    elif body.feedback_action == "forget" and body.feedback_topic:
        pw = dict(pref.priority_weights or {})
        pw.pop(body.feedback_topic, None)
        pref.priority_weights = pw
    elif body.feedback_action == "correct" and body.feedback_topic:
        hist = list(pref.ranking_history or [])
        hist.append({"topic": body.feedback_topic, "action": "corrected", "at": datetime.now(timezone.utc).isoformat()})
        pref.ranking_history = hist[-30:]
    db.commit()
    return {"updated": True, "view_profile": pref.view_profile, "opt_in_ranking": pref.opt_in_ranking}


@router.get("/privacy/export")
def export_user_data(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    """Kullanıcının kendi erişebildiği verilerin taşınabilir JSON dışa aktarımı."""
    notes = db.execute(select(Note).where(and_(Note.workspace_id == ctx.workspace.id, Note.author_id == ctx.user.id))).scalars().all()
    tasks = db.execute(select(Task).where(and_(Task.workspace_id == ctx.workspace.id, Task.owner_id == ctx.user.id))).scalars().all()
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "user": {"id": str(ctx.user.id), "email": ctx.user.email, "full_name": ctx.user.full_name},
        "workspace": {"id": str(ctx.workspace.id), "name": ctx.workspace.name},
        "my_notes": [{"id": str(n.id), "is_private": n.is_private, "content": n.content} for n in notes],
        "my_tasks": [{"id": str(t.id), "title": t.title, "status": t.status} for t in tasks],
        "legal_notice": "Kurumsal veri saklama ve KVKK/GDPR uyumu için kurumunuzun hukuk biriminin değerlendirmesi gerekir; araç otomatik mevzuat uyumu iddia etmez.",
    }


@router.delete("/privacy/meetings/{meeting_id}")
def cascade_delete_meeting_data(
    meeting_id: uuid.UUID,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Toplantı silmede metin, ham ses, türetilmiş embedding indeksi, özet ve paylaşımları eksiksiz temizler (MIMARI.md)."""
    mtg = check_meeting_access(db, ctx, meeting_id, require_edit=True)
    recs = db.execute(select(Recording).where(Recording.meeting_id == mtg.id)).scalars().all()
    deleted_files = 0
    for r in recs:
        if r.storage_key and delete_storage_key(r.storage_key):
            deleted_files += 1

    embs_cnt = len(db.execute(select(Embedding.id).where(Embedding.meeting_id == mtg.id)).all())
    segs_cnt = len(db.execute(select(Segment.id).where(Segment.meeting_id == mtg.id)).all())
    shares_cnt = len(db.execute(select(Share.id).where(Share.meeting_id == mtg.id)).all())

    db.add(
        DeletionJob(
            workspace_id=ctx.workspace.id,
            target_type="meeting",
            target_id=mtg.id,
            requested_by=ctx.user.id,
            status="completed",
            summary_json={
                "deleted_audio_files": deleted_files,
                "deleted_segments": segs_cnt,
                "deleted_embeddings": embs_cnt,
                "deleted_shares": shares_cnt,
            },
            completed_at=datetime.now(timezone.utc),
        )
    )
    db.delete(mtg)
    bump_workspace_device_revisions(db, ctx.workspace.id)
    log_audit(db, action="privacy.meeting_deleted", entity_type="meeting", entity_id=str(meeting_id), workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id)
    db.commit()
    return {
        "deleted": True,
        "deleted_audio_files": deleted_files,
        "deleted_segments": segs_cnt,
        "deleted_embeddings": embs_cnt,
        "deleted_shares": shares_cnt,
    }
