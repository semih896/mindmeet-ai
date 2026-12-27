"""AI analiz çalıştırma, iş/SSE izleme, atomik öneri onayı, görevler, kararlar, sorular ve kurumsal hafıza."""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import db_session_scope, get_db
from app.deps import (
    AuthContext,
    accessible_meeting_ids_subquery,
    check_meeting_access,
    log_audit,
    require_auth,
    require_min_role,
)
from app.models import (
    AgendaItem,
    AnalysisRun,
    Consent,
    Decision,
    DecisionVersion,
    Evidence,
    Job,
    Meeting,
    Occurrence,
    PinnedMemory,
    Proposal,
    Question,
    Risk,
    Segment,
    Task,
    TaskEvent,
    User,
)
from app.services.ai_service import _extract_topic_and_value, is_prompt_injection
from app.services.memory_service import answer_memory_query, hybrid_search_segments
from app.services.worker_engine import enqueue_job, process_one_job

router = APIRouter(prefix="/api/v1", tags=["intelligence-memory"])


# --- Şemalar ---


class AnalysisRunCreateIn(BaseModel):
    occurrence_id: Optional[uuid.UUID] = None
    allow_external_ai: bool = False
    run_inline_if_dev: bool = True


class ProposalUpdateIn(BaseModel):
    text: Optional[str] = Field(default=None, min_length=2, max_length=600)
    kind: Optional[Literal["decision", "proposal", "task", "question", "risk", "change"]] = None
    owner_id: Optional[uuid.UUID] = None
    due_at: Optional[datetime] = None


class ProposalApproveIn(BaseModel):
    text: Optional[str] = None
    owner_id: Optional[uuid.UUID] = None
    due_at: Optional[datetime] = None
    why_decided: str = ""
    alternatives: str = ""
    objections: str = ""
    review_days: Optional[int] = Field(default=30, ge=1, le=365)


class TaskCreateIn(BaseModel):
    title: str = Field(min_length=2, max_length=300)
    description: str = ""
    meeting_id: Optional[uuid.UUID] = None
    organization_id: Optional[uuid.UUID] = None
    project_id: Optional[uuid.UUID] = None
    parent_task_id: Optional[uuid.UUID] = None
    depends_on_task_id: Optional[uuid.UUID] = None
    owner_id: Optional[uuid.UUID] = None
    due_at: Optional[datetime] = None
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    reminder_at: Optional[datetime] = None
    followers: list[str] = Field(default_factory=list)


class TaskUpdateIn(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    owner_id: Optional[uuid.UUID] = None
    due_at: Optional[datetime] = None
    priority: Optional[Literal["low", "medium", "high", "urgent"]] = None
    status: Optional[Literal["pending_acceptance", "todo", "in_progress", "done", "cancelled"]] = None
    reminder_at: Optional[datetime] = None
    followers: Optional[list[str]] = None
    comment: Optional[str] = None


class DecisionCreateIn(BaseModel):
    title: str = Field(min_length=2, max_length=300)
    what_decided: str = Field(min_length=2)
    why_decided: str = ""
    alternatives: str = ""
    objections: str = ""
    organization_id: Optional[uuid.UUID] = None
    project_id: Optional[uuid.UUID] = None
    meeting_id: Optional[uuid.UUID] = None
    owner_id: Optional[uuid.UUID] = None
    review_date: Optional[datetime] = None
    expected_impact: Optional[str] = None
    source_segment_id: Optional[uuid.UUID] = None
    source_quote: Optional[str] = None


class DecisionVersionIn(BaseModel):
    what_decided: str = Field(min_length=2)
    why_decided: str = ""
    alternatives: str = ""
    objections: str = ""
    source_segment_id: Optional[uuid.UUID] = None
    source_quote: Optional[str] = None


class DecisionOutcomeIn(BaseModel):
    expected_impact: Optional[str] = None
    actual_outcome: str = Field(min_length=2)


class QuestionCreateIn(BaseModel):
    text: str = Field(min_length=2)
    meeting_id: Optional[uuid.UUID] = None
    organization_id: Optional[uuid.UUID] = None
    project_id: Optional[uuid.UUID] = None


class QuestionAnswerIn(BaseModel):
    answer_text: str = Field(min_length=1)
    answered_in_meeting_id: Optional[uuid.UUID] = None


class MemoryQueryIn(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    organization_id: Optional[uuid.UUID] = None
    project_id: Optional[uuid.UUID] = None
    speaker: Optional[str] = None
    date_from: Optional[datetime] = None
    date_to: Optional[datetime] = None


class PinMemoryIn(BaseModel):
    query_text: str = Field(min_length=1, max_length=1000)
    answer_text: str = Field(min_length=1, max_length=4000)
    citations: list[dict[str, Any]] = Field(default_factory=list)


# =============================================================================
# 1. ANALİZ ÇALIŞTIRMA VE İŞ / SSE TAKİBİ
# =============================================================================


@router.post("/meetings/{meeting_id}/analysis-runs", status_code=202)
def create_analysis_run(
    meeting_id: uuid.UUID,
    body: AnalysisRunCreateIn,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """POST /meetings/{id}/analysis-runs -> 202 + job_id (MIMARI.md).

    Aynı metin sürümü, model ve komut sürümünde tekrarlı öneri yazmaz.
    Dış AI işleme yalnız hem sunucu hem toplantı onayı açıksa izin verilir.
    """
    mtg = check_meeting_access(db, ctx, meeting_id, require_edit=True)
    settings = get_settings()

    if body.allow_external_ai:
        if not settings.allow_external_ai:
            raise HTTPException(
                status_code=400,
                detail={"code": "EXTERNAL_AI_BLOCKED", "message": "Dış AI işleme kapalıdır; buluta otomatik geçiş yapılmaz."},
            )
        consent = db.execute(
            select(Consent)
            .where(and_(Consent.meeting_id == mtg.id, Consent.processing_mode == "external_ai", Consent.consent_status == "granted"))
            .order_by(Consent.created_at.desc())
        ).scalars().first()
        if consent is None:
            raise HTTPException(
                status_code=403,
                detail={"code": "EXTERNAL_AI_CONSENT_REQUIRED", "message": "Dış AI işleme için toplantı bazında açık onay gerekir."},
            )

    segs = db.execute(select(Segment).where(Segment.meeting_id == mtg.id)).scalars().all()
    if not segs:
        raise HTTPException(
            status_code=400,
            detail={"code": "NO_SEGMENTS", "message": "Analiz için önce konuşma metni içe aktarın veya canlı not ekleyin."},
        )

    max_tv = max(s.transcript_version for s in segs)
    provider = settings.ai_provider
    model_name = settings.gemini_model if provider == "gemini" else (settings.ollama_model if provider == "ollama" else "turkish-rule-v1")
    prompt_ver = "v1"

    # Aynı metin sürümü + model + prompt için tekrarlı analiz koşusu oluşturma
    existing_run = db.execute(
        select(AnalysisRun).where(
            and_(
                AnalysisRun.meeting_id == mtg.id,
                AnalysisRun.transcript_version == max_tv,
                AnalysisRun.provider == provider,
                AnalysisRun.prompt_version == prompt_ver,
                AnalysisRun.status.in_(["queued", "running", "completed"]),
            )
        )
    ).scalars().first()
    if existing_run is not None:
        return {
            "analysis_run_id": str(existing_run.id),
            "job_id": str(existing_run.job_id) if existing_run.job_id else None,
            "status": existing_run.status,
            "deduplicated": True,
        }

    run = AnalysisRun(
        workspace_id=ctx.workspace.id,
        meeting_id=mtg.id,
        occurrence_id=body.occurrence_id,
        provider=provider,
        model_name=model_name,
        prompt_version=prompt_ver,
        transcript_version=max_tv,
        status="queued",
        created_by=ctx.user.id,
    )
    db.add(run)
    db.flush()

    dedup = idempotency_key or f"analysis:{mtg.id}:tv{max_tv}:{provider}:{prompt_ver}"
    job = enqueue_job(
        db,
        workspace_id=ctx.workspace.id,
        job_type="analysis_run",
        payload={
            "analysis_run_id": str(run.id),
            "meeting_id": str(mtg.id),
            "allow_external_ai": body.allow_external_ai,
        },
        dedup_key=dedup,
        created_by=ctx.user.id,
    )
    run.job_id = job.id
    run_id = run.id
    job_id = job.id
    run_status = run.status
    db.commit()

    # Tek süreçli yerel geliştirme/testte worker ayrıca çalışmıyorsa kuyruğu hemen yürütme seçeneği
    if body.run_inline_if_dev and settings.app_env != "production":
        process_one_job(worker_id="api-inline-worker", only_job_id=job_id)
        from app.database import set_rls_context

        set_rls_context(db, user_id=ctx.user.id, workspace_id=ctx.workspace.id, is_hr=ctx.is_hr)
        refreshed = db.get(AnalysisRun, run_id)
        if refreshed is not None:
            run_status = refreshed.status

    return {
        "analysis_run_id": str(run_id),
        "job_id": str(job_id),
        "status": run_status,
        "deduplicated": False,
    }


@router.get("/jobs/{job_id}")
def get_job_status(job_id: uuid.UUID, ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    job = db.execute(select(Job).where(and_(Job.id == job_id, Job.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND", "message": "İş kaydı bulunamadı."})
    return {
        "id": str(job.id),
        "job_type": job.job_type,
        "status": job.status,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "last_error": job.last_error,
        "result": job.result_json,
        "updated_at": job.updated_at.isoformat(),
    }


@router.post("/jobs/{job_id}/retry")
def retry_dead_letter_job(
    job_id: uuid.UUID,
    ctx: AuthContext = Depends(require_min_role("admin")),
    db: Session = Depends(get_db),
):
    """Yönetici için kalıcı hata kuyruğundaki (dead_letter) işi tekrar deneme."""
    job = db.execute(select(Job).where(and_(Job.id == job_id, Job.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND", "message": "İş kaydı bulunamadı."})
    job.status = "queued"
    job.attempts = 0
    job.run_after = datetime.now(timezone.utc)
    job.last_error = None
    db.commit()
    return {"job_id": str(job.id), "status": "queued"}


@router.get("/jobs/{job_id}/stream")
async def stream_job_sse(
    job_id: uuid.UUID,
    request: Request,
    last_event_id: Optional[str] = Header(default=None, alias="Last-Event-ID"),
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """İlerleme için SSE — yetki kontrollü ve Last-Event-ID ile kopunca sürdürülür."""
    job = db.execute(select(Job).where(and_(Job.id == job_id, Job.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND", "message": "İş kaydı bulunamadı."})

    ws_id = ctx.workspace.id
    uid = ctx.user.id
    start_seq = int(last_event_id) if (last_event_id and last_event_id.isdigit()) else 0

    async def event_gen():
        seq = start_seq
        for _ in range(30):
            if await request.is_disconnected():
                break
            with db_session_scope(user_id=uid, workspace_id=ws_id) as sdb:
                j = sdb.get(Job, job_id)
                if j is None:
                    break
                seq += 1
                payload = json.dumps({"job_id": str(j.id), "status": j.status, "result": j.result_json}, ensure_ascii=False)
                yield f"id: {seq}\nevent: job_status\ndata: {payload}\n\n"
                if j.status in ("completed", "failed", "dead_letter"):
                    break
            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-store", "X-Accel-Buffering": "no"},
    )


# =============================================================================
# 2. TOPLANTI ÖZETİ VE ATOMİK ÖNERİ ONAYI
# =============================================================================


@router.get("/meetings/{meeting_id}/summary")
def get_meeting_summary(
    meeting_id: uuid.UUID,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """/toplantilar/:id/ozet için yönetici özeti, tutanak, kararlar, görevler, taslaklar, riskler, sorular, metin ve ekler."""
    mtg = check_meeting_access(db, ctx, meeting_id)
    latest_run = db.execute(
        select(AnalysisRun).where(AnalysisRun.meeting_id == mtg.id).order_by(AnalysisRun.created_at.desc()).limit(1)
    ).scalar_one_or_none()

    segs = db.execute(
        select(Segment).where(Segment.meeting_id == mtg.id).order_by(Segment.start_ms.asc(), Segment.seq.asc())
    ).scalars().all()
    seg_map = {s.id: s for s in segs}

    props = db.execute(
        select(Proposal).where(Proposal.meeting_id == mtg.id).order_by(Proposal.created_at.asc())
    ).scalars().all()

    prop_ids = [p.id for p in props]
    evs = db.execute(
        select(Evidence).where(and_(Evidence.entity_type == "proposal", Evidence.entity_id.in_(prop_ids)))
    ).scalars().all() if prop_ids else []
    ev_by_prop: dict[uuid.UUID, list[Evidence]] = {}
    for ev in evs:
        ev_by_prop.setdefault(ev.entity_id, []).append(ev)

    decs = db.execute(select(Decision).where(Decision.meeting_id == mtg.id).order_by(Decision.created_at.asc())).scalars().all()
    dec_out = []
    for d in decs:
        dv = db.execute(
            select(DecisionVersion).where(and_(DecisionVersion.decision_id == d.id, DecisionVersion.version_num == d.current_version))
        ).scalar_one_or_none()
        src_seg = seg_map.get(dv.source_segment_id) if dv and dv.source_segment_id else None
        dec_out.append(
            {
                "id": str(d.id),
                "title": d.title,
                "topic_key": d.topic_key,
                "metric_value": d.metric_value,
                "current_version": d.current_version,
                "status": d.status,
                "source_segment_id": str(dv.source_segment_id) if dv and dv.source_segment_id else None,
                "source_start_ms": src_seg.start_ms if src_seg else 0,
                "source_quote": dv.source_quote if dv else None,
                "created_at": d.created_at.isoformat(),
            }
        )

    tasks = db.execute(select(Task).where(Task.meeting_id == mtg.id).order_by(Task.created_at.asc())).scalars().all()
    users_map = {u.id: u.full_name for u in db.execute(select(User)).scalars().all()}
    qs = db.execute(select(Question).where(Question.meeting_id == mtg.id).order_by(Question.created_at.asc())).scalars().all()
    risks = db.execute(select(Risk).where(Risk.meeting_id == mtg.id).order_by(Risk.created_at.asc())).scalars().all()

    return {
        "meeting_id": str(mtg.id),
        "title": mtg.title,
        "status": mtg.status,
        "analysis_run": (
            {
                "id": str(latest_run.id),
                "provider": latest_run.provider,
                "model_name": latest_run.model_name,
                "status": latest_run.status,
                "executive_summary": latest_run.executive_summary,
                "detailed_minutes": latest_run.detailed_minutes,
                "created_at": latest_run.created_at.isoformat(),
            }
            if latest_run
            else None
        ),
        "proposals": [
            {
                "id": str(p.id),
                "kind": p.kind,
                "text": p.text,
                "owner_id": str(p.owner_id) if p.owner_id else None,
                "owner_name": users_map.get(p.owner_id) if p.owner_id else p.owner_name_raw,
                "owner_name_raw": p.owner_name_raw,
                "due_at": p.due_at.isoformat() if p.due_at else None,
                "status": p.status,
                "needs_review": p.needs_review or any(e.stale_after_edit for e in ev_by_prop.get(p.id, [])),
                "metadata": p.metadata_json,
                "sources": [
                    {
                        "segment_id": str(e.segment_id),
                        "start_ms": e.start_ms,
                        "quote": e.quote,
                        "stale_after_edit": e.stale_after_edit,
                    }
                    for e in ev_by_prop.get(p.id, [])
                ],
            }
            for p in props
        ],
        "decisions": dec_out,
        "tasks": [
            {
                "id": str(t.id),
                "title": t.title,
                "owner_id": str(t.owner_id) if t.owner_id else None,
                "owner_name": users_map.get(t.owner_id) if t.owner_id else t.owner_name_raw,
                "due_at": t.due_at.isoformat() if t.due_at else None,
                "priority": t.priority,
                "status": t.status,
                "source_segment_id": str(t.source_segment_id) if t.source_segment_id else None,
                "source_quote": t.source_quote,
            }
            for t in tasks
        ],
        "questions": [
            {
                "id": str(q.id),
                "text": q.text,
                "status": q.status,
                "answer_text": q.answer_text,
                "ask_count": q.ask_count,
                "first_asked_at": q.first_asked_at.isoformat(),
                "source_segment_id": str(q.source_segment_id) if q.source_segment_id else None,
                "source_quote": q.source_quote,
            }
            for q in qs
        ],
        "risks": [
            {
                "id": str(r.id),
                "title": r.title,
                "severity": r.severity,
                "mitigation": r.mitigation,
                "status": r.status,
                "source_segment_id": str(r.source_segment_id) if r.source_segment_id else None,
                "source_quote": r.source_quote,
            }
            for r in risks
        ],
        "segments": [
            {
                "id": str(s.id),
                "seq": s.seq,
                "speaker_label": s.speaker_label,
                "start_ms": s.start_ms,
                "end_ms": s.end_ms,
                "text": s.text,
            }
            for s in segs
        ],
    }


@router.patch("/proposals/{proposal_id}")
def edit_proposal(
    proposal_id: uuid.UUID,
    body: ProposalUpdateIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    prop = db.execute(select(Proposal).where(and_(Proposal.id == proposal_id, Proposal.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if prop is None:
        raise HTTPException(status_code=404, detail={"code": "PROPOSAL_NOT_FOUND", "message": "Öneri bulunamadı."})
    check_meeting_access(db, ctx, prop.meeting_id, require_edit=True)
    if prop.status != "draft":
        raise HTTPException(status_code=409, detail={"code": "PROPOSAL_FINALIZED", "message": "Onaylanmış veya reddedilmiş öneri düzenlenemez."})
    if body.text is not None:
        prop.text = body.text.strip()
    if body.kind is not None:
        prop.kind = body.kind
    if body.owner_id is not None:
        prop.owner_id = body.owner_id
    if body.due_at is not None:
        prop.due_at = body.due_at
    prop.version += 1
    db.commit()
    return {"id": str(prop.id), "text": prop.text, "kind": prop.kind, "owner_id": str(prop.owner_id) if prop.owner_id else None, "due_at": prop.due_at.isoformat() if prop.due_at else None}


@router.post("/proposals/{proposal_id}/reject")
def reject_proposal(
    proposal_id: uuid.UUID,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    prop = db.execute(select(Proposal).where(and_(Proposal.id == proposal_id, Proposal.workspace_id == ctx.workspace.id)).with_for_update()).scalar_one_or_none()
    if prop is None:
        raise HTTPException(status_code=404, detail={"code": "PROPOSAL_NOT_FOUND", "message": "Öneri bulunamadı."})
    check_meeting_access(db, ctx, prop.meeting_id, require_edit=True)
    prop.status = "rejected"
    prop.version += 1
    db.commit()
    return {"id": str(prop.id), "status": "rejected"}


@router.post("/proposals/{proposal_id}/approve")
def approve_proposal(
    proposal_id: uuid.UUID,
    body: ProposalApproveIn = ProposalApproveIn(),
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Öneriyi ATOMİK ve TEKRAR GÜVENLİ (idempotent) biçimde görev/karar/soru/risk kaydına dönüştürür."""
    prop = db.execute(
        select(Proposal).where(and_(Proposal.id == proposal_id, Proposal.workspace_id == ctx.workspace.id)).with_for_update()
    ).scalar_one_or_none()
    if prop is None:
        raise HTTPException(status_code=404, detail={"code": "PROPOSAL_NOT_FOUND", "message": "Öneri bulunamadı."})
    mtg = check_meeting_access(db, ctx, prop.meeting_id, require_edit=True)

    # Tekrar güvenli (idempotent): zaten onaylanmışsa ikinci kayıt oluşturma!
    if prop.status == "approved":
        return {
            "proposal_id": str(prop.id),
            "status": "approved",
            "idempotent_replay": True,
            "target_entity_id": str(prop.target_entity_id) if prop.target_entity_id else None,
        }

    if body.text:
        prop.text = body.text.strip()
    if body.owner_id:
        prop.owner_id = body.owner_id
    if body.due_at:
        prop.due_at = body.due_at

    ev = db.execute(
        select(Evidence).where(and_(Evidence.entity_type == "proposal", Evidence.entity_id == prop.id))
    ).scalars().first()
    seg_id = ev.segment_id if ev else None
    quote = ev.quote if ev else prop.text
    now = datetime.now(timezone.utc)
    created_id: Optional[uuid.UUID] = None
    created_type: str = prop.kind

    if prop.kind in ("decision", "proposal", "change"):
        meta = prop.metadata_json or {}
        tkey = meta.get("topic_key")
        mval = meta.get("metric_value")
        if not tkey or not mval:
            tkey2, mval2 = _extract_topic_and_value(prop.text)
            tkey = tkey or tkey2
            mval = mval or mval2

        # Aynı kurum/proje ve konuda aktif karar varsa yeni sürüm ekle (önceki sürümü koru!)
        existing_dec = None
        if tkey and (mtg.project_id or mtg.organization_id):
            dq = select(Decision).where(
                and_(Decision.workspace_id == ctx.workspace.id, Decision.topic_key == tkey, Decision.status == "active")
            )
            if mtg.project_id:
                dq = dq.where(Decision.project_id == mtg.project_id)
            elif mtg.organization_id:
                dq = dq.where(Decision.organization_id == mtg.organization_id)
            existing_dec = db.execute(dq).scalars().first()

        if existing_dec:
            existing_dec.current_version += 1
            existing_dec.title = prop.text[:300]
            if mval:
                existing_dec.metric_value = mval
            existing_dec.approver_id = ctx.user.id
            existing_dec.version += 1
            dv = DecisionVersion(
                workspace_id=ctx.workspace.id,
                decision_id=existing_dec.id,
                version_num=existing_dec.current_version,
                what_decided=prop.text,
                why_decided=body.why_decided,
                alternatives=body.alternatives,
                objections=body.objections,
                owner_id=prop.owner_id or ctx.user.id,
                approver_id=ctx.user.id,
                source_segment_id=seg_id,
                source_quote=quote,
            )
            db.add(dv)
            created_id = existing_dec.id
        else:
            dec = Decision(
                workspace_id=ctx.workspace.id,
                organization_id=mtg.organization_id,
                project_id=mtg.project_id,
                meeting_id=mtg.id,
                occurrence_id=prop.occurrence_id,
                title=prop.text[:300],
                topic_key=tkey,
                metric_value=mval,
                current_version=1,
                owner_id=prop.owner_id or ctx.user.id,
                approver_id=ctx.user.id,
                review_date=now + timedelta(days=body.review_days or 30),
            )
            db.add(dec)
            db.flush()
            db.add(
                DecisionVersion(
                    workspace_id=ctx.workspace.id,
                    decision_id=dec.id,
                    version_num=1,
                    what_decided=prop.text,
                    why_decided=body.why_decided,
                    alternatives=body.alternatives,
                    objections=body.objections,
                    owner_id=prop.owner_id or ctx.user.id,
                    approver_id=ctx.user.id,
                    source_segment_id=seg_id,
                    source_quote=quote,
                )
            )
            created_id = dec.id
        created_type = "decision"

    elif prop.kind == "task":
        task = Task(
            workspace_id=ctx.workspace.id,
            organization_id=mtg.organization_id,
            project_id=mtg.project_id,
            meeting_id=mtg.id,
            occurrence_id=prop.occurrence_id,
            title=prop.text[:300],
            owner_id=prop.owner_id,
            owner_name_raw=prop.owner_name_raw,
            due_at=prop.due_at,
            status="pending_acceptance" if (prop.owner_id and prop.owner_id != ctx.user.id) else "todo",
            source_segment_id=seg_id,
            source_quote=quote,
            created_by=ctx.user.id,
        )
        db.add(task)
        db.flush()
        db.add(TaskEvent(workspace_id=ctx.workspace.id, task_id=task.id, actor_id=ctx.user.id, event_type="created", payload={"from_proposal": str(prop.id)}))
        created_id = task.id
        created_type = "task"

    elif prop.kind == "question":
        # Aynı kurum/projede benzer açık soru varsa ask_count artır (tekrar açılan soru takibi!)
        existing_q = db.execute(
            select(Question).where(
                and_(
                    Question.workspace_id == ctx.workspace.id,
                    Question.status == "open",
                    Question.text.ilike(prop.text.strip()),
                )
            )
        ).scalars().first()
        if existing_q:
            existing_q.ask_count += 1
            created_id = existing_q.id
        else:
            q_obj = Question(
                workspace_id=ctx.workspace.id,
                organization_id=mtg.organization_id,
                project_id=mtg.project_id,
                meeting_id=mtg.id,
                occurrence_id=prop.occurrence_id,
                text=prop.text,
                status="open",
                ask_count=1,
                first_asked_at=now,
                source_segment_id=seg_id,
                source_quote=quote,
                created_by=ctx.user.id,
            )
            db.add(q_obj)
            db.flush()
            created_id = q_obj.id
        created_type = "question"

    elif prop.kind == "risk":
        rk = Risk(
            workspace_id=ctx.workspace.id,
            organization_id=mtg.organization_id,
            project_id=mtg.project_id,
            meeting_id=mtg.id,
            occurrence_id=prop.occurrence_id,
            title=prop.text[:300],
            severity=(prop.metadata_json or {}).get("severity", "medium"),
            source_segment_id=seg_id,
            source_quote=quote,
        )
        db.add(rk)
        db.flush()
        created_id = rk.id
        created_type = "risk"

    prop.status = "approved"
    prop.approved_by = ctx.user.id
    prop.approved_at = now
    prop.target_entity_id = created_id
    prop.needs_review = False
    prop.version += 1

    log_audit(
        db,
        action="proposal.approved",
        entity_type=created_type,
        entity_id=str(created_id) if created_id else None,
        workspace_id=ctx.workspace.id,
        actor_user_id=ctx.user.id,
    )
    db.commit()
    return {
        "proposal_id": str(prop.id),
        "status": "approved",
        "idempotent_replay": False,
        "target_entity_type": created_type,
        "target_entity_id": str(created_id) if created_id else None,
    }


# =============================================================================
# 3. GÖREVLER (/gorevler)
# =============================================================================


@router.get("/tasks")
def list_tasks(
    status: Optional[str] = Query(default=None),
    owner_id: Optional[uuid.UUID] = Query(default=None),
    organization_id: Optional[uuid.UUID] = Query(default=None),
    overdue_only: bool = Query(default=False),
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    q = select(Task).where(Task.workspace_id == ctx.workspace.id)
    if status:
        q = q.where(Task.status == status)
    if owner_id:
        q = q.where(Task.owner_id == owner_id)
    if organization_id:
        q = q.where(Task.organization_id == organization_id)
    if overdue_only:
        q = q.where(and_(Task.due_at.is_not(None), Task.due_at < now, Task.status.in_(["pending_acceptance", "todo", "in_progress"])))

    tasks = db.execute(q.order_by(Task.due_at.asc().nullslast(), Task.created_at.desc())).scalars().all()
    users_map = {u.id: u.full_name for u in db.execute(select(User)).scalars().all()}
    task_ids = [t.id for t in tasks]
    events = db.execute(select(TaskEvent).where(TaskEvent.task_id.in_(task_ids)).order_by(TaskEvent.created_at.asc())).scalars().all() if task_ids else []
    ev_map: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for ev in events:
        ev_map.setdefault(ev.task_id, []).append(
            {
                "id": str(ev.id),
                "actor_name": users_map.get(ev.actor_id, "Kullanıcı"),
                "event_type": ev.event_type,
                "payload": ev.payload,
                "created_at": ev.created_at.isoformat(),
            }
        )

    return {
        "items": [
            {
                "id": str(t.id),
                "title": t.title,
                "description": t.description,
                "meeting_id": str(t.meeting_id) if t.meeting_id else None,
                "organization_id": str(t.organization_id) if t.organization_id else None,
                "project_id": str(t.project_id) if t.project_id else None,
                "parent_task_id": str(t.parent_task_id) if t.parent_task_id else None,
                "depends_on_task_id": str(t.depends_on_task_id) if t.depends_on_task_id else None,
                "owner_id": str(t.owner_id) if t.owner_id else None,
                "owner_name": users_map.get(t.owner_id) if t.owner_id else t.owner_name_raw,
                "due_at": t.due_at.isoformat() if t.due_at else None,
                "overdue": bool(t.due_at and t.due_at < now and t.status not in ("done", "cancelled")),
                "priority": t.priority,
                "status": t.status,
                "reminder_at": t.reminder_at.isoformat() if t.reminder_at else None,
                "followers": t.followers,
                "source_segment_id": str(t.source_segment_id) if t.source_segment_id else None,
                "source_quote": t.source_quote,
                "events": ev_map.get(t.id, []),
                "created_at": t.created_at.isoformat(),
            }
            for t in tasks
        ]
    }


@router.post("/tasks", status_code=201)
def create_task(
    body: TaskCreateIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    if body.meeting_id:
        check_meeting_access(db, ctx, body.meeting_id)
    t = Task(
        workspace_id=ctx.workspace.id,
        title=body.title.strip(),
        description=body.description.strip(),
        meeting_id=body.meeting_id,
        organization_id=body.organization_id,
        project_id=body.project_id,
        parent_task_id=body.parent_task_id,
        depends_on_task_id=body.depends_on_task_id,
        owner_id=body.owner_id or ctx.user.id,
        due_at=body.due_at,
        priority=body.priority,
        status="pending_acceptance" if (body.owner_id and body.owner_id != ctx.user.id) else "todo",
        reminder_at=body.reminder_at,
        followers=body.followers,
        created_by=ctx.user.id,
    )
    db.add(t)
    db.flush()
    db.add(TaskEvent(workspace_id=ctx.workspace.id, task_id=t.id, actor_id=ctx.user.id, event_type="created", payload={}))
    db.commit()
    return {"id": str(t.id), "title": t.title, "status": t.status}


@router.patch("/tasks/{task_id}")
def update_task(
    task_id: uuid.UUID,
    body: TaskUpdateIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    t = db.execute(select(Task).where(and_(Task.id == task_id, Task.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "TASK_NOT_FOUND", "message": "Görev bulunamadı."})

    now = datetime.now(timezone.utc)
    if body.title is not None:
        t.title = body.title.strip()
    if body.description is not None:
        t.description = body.description
    if body.owner_id is not None and body.owner_id != t.owner_id:
        t.owner_id = body.owner_id
        db.add(TaskEvent(workspace_id=ctx.workspace.id, task_id=t.id, actor_id=ctx.user.id, event_type="reassign", payload={"owner_id": str(body.owner_id)}))
    if body.due_at is not None:
        t.due_at = body.due_at
        db.add(TaskEvent(workspace_id=ctx.workspace.id, task_id=t.id, actor_id=ctx.user.id, event_type="snooze", payload={"due_at": body.due_at.isoformat()}))
    if body.priority is not None:
        t.priority = body.priority
    if body.status is not None and body.status != t.status:
        old = t.status
        t.status = body.status
        if body.status == "done":
            t.completed_at = now
        elif old == "done":
            t.completed_at = None
        db.add(TaskEvent(workspace_id=ctx.workspace.id, task_id=t.id, actor_id=ctx.user.id, event_type="status", payload={"from": old, "to": body.status}))
    if body.reminder_at is not None:
        t.reminder_at = body.reminder_at
    if body.followers is not None:
        t.followers = body.followers
    if body.comment:
        db.add(TaskEvent(workspace_id=ctx.workspace.id, task_id=t.id, actor_id=ctx.user.id, event_type="comment", payload={"text": body.comment.strip()}))

    t.version += 1
    db.commit()
    return {"id": str(t.id), "status": t.status, "due_at": t.due_at.isoformat() if t.due_at else None}


@router.post("/tasks/{task_id}/suggest-to-agenda")
def suggest_task_to_next_agenda(
    task_id: uuid.UUID,
    meeting_id: uuid.UUID = Query(...),
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Geciken işi sonraki ilgili toplantı gündemine ekler."""
    t = db.execute(select(Task).where(and_(Task.id == task_id, Task.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "TASK_NOT_FOUND", "message": "Görev bulunamadı."})
    check_meeting_access(db, ctx, meeting_id, require_edit=True)
    ag = AgendaItem(
        workspace_id=ctx.workspace.id,
        meeting_id=meeting_id,
        title=f"Takip: {t.title}",
        details=f"Önceki taahhüt durumu ({t.status})",
        duration_minutes=5,
        owner_user_id=t.owner_id,
        source_type="task",
        source_ref_id=t.id,
        created_by=ctx.user.id,
    )
    db.add(ag)
    db.commit()
    return {"agenda_item_id": str(ag.id), "title": ag.title}


# =============================================================================
# 4. KARARLAR (/kararlar) VE SORULAR
# =============================================================================


@router.get("/decisions")
def list_decisions(
    organization_id: Optional[uuid.UUID] = Query(default=None),
    project_id: Optional[uuid.UUID] = Query(default=None),
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    q = select(Decision).where(Decision.workspace_id == ctx.workspace.id)
    if organization_id:
        q = q.where(Decision.organization_id == organization_id)
    if project_id:
        q = q.where(Decision.project_id == project_id)
    decs = db.execute(q.order_by(Decision.created_at.desc())).scalars().all()
    users_map = {u.id: u.full_name for u in db.execute(select(User)).scalars().all()}
    now = datetime.now(timezone.utc)

    items = []
    for d in decs:
        vers = db.execute(
            select(DecisionVersion).where(DecisionVersion.decision_id == d.id).order_by(DecisionVersion.version_num.desc())
        ).scalars().all()
        needs_outcome_check = bool(
            d.review_date and d.review_date <= now and not d.actual_outcome and d.expected_impact
        )
        items.append(
            {
                "id": str(d.id),
                "title": d.title,
                "topic_key": d.topic_key,
                "metric_value": d.metric_value,
                "current_version": d.current_version,
                "status": d.status,
                "organization_id": str(d.organization_id) if d.organization_id else None,
                "project_id": str(d.project_id) if d.project_id else None,
                "meeting_id": str(d.meeting_id) if d.meeting_id else None,
                "owner_name": users_map.get(d.owner_id) if d.owner_id else None,
                "approver_name": users_map.get(d.approver_id) if d.approver_id else None,
                "review_date": d.review_date.isoformat() if d.review_date else None,
                "expected_impact": d.expected_impact,
                "actual_outcome": d.actual_outcome,
                "outcome_status": (
                    "evaluated"
                    if d.actual_outcome
                    else ("not_specified" if not d.expected_impact else ("due_for_review" if needs_outcome_check else "pending"))
                ),
                "versions": [
                    {
                        "version_num": v.version_num,
                        "what_decided": v.what_decided,
                        "why_decided": v.why_decided,
                        "alternatives": v.alternatives,
                        "objections": v.objections,
                        "approver_name": users_map.get(v.approver_id) if v.approver_id else None,
                        "source_segment_id": str(v.source_segment_id) if v.source_segment_id else None,
                        "source_quote": v.source_quote,
                        "created_at": v.created_at.isoformat(),
                    }
                    for v in vers
                ],
                "created_at": d.created_at.isoformat(),
            }
        )
    return {"items": items}


@router.post("/decisions", status_code=201)
def create_decision(
    body: DecisionCreateIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    tkey, mval = _extract_topic_and_value(body.what_decided)
    d = Decision(
        workspace_id=ctx.workspace.id,
        organization_id=body.organization_id,
        project_id=body.project_id,
        meeting_id=body.meeting_id,
        title=body.title.strip(),
        topic_key=tkey,
        metric_value=mval,
        current_version=1,
        owner_id=body.owner_id or ctx.user.id,
        approver_id=ctx.user.id,
        review_date=body.review_date or (datetime.now(timezone.utc) + timedelta(days=30)),
        expected_impact=body.expected_impact,
    )
    db.add(d)
    db.flush()
    db.add(
        DecisionVersion(
            workspace_id=ctx.workspace.id,
            decision_id=d.id,
            version_num=1,
            what_decided=body.what_decided.strip(),
            why_decided=body.why_decided.strip(),
            alternatives=body.alternatives.strip(),
            objections=body.objections.strip(),
            owner_id=d.owner_id,
            approver_id=ctx.user.id,
            source_segment_id=body.source_segment_id,
            source_quote=body.source_quote,
        )
    )
    db.commit()
    return {"id": str(d.id), "current_version": 1}


@router.post("/decisions/{decision_id}/versions", status_code=201)
def add_decision_version(
    decision_id: uuid.UUID,
    body: DecisionVersionIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Kararı yalnız yetkili kişi yeni sürüm ekleyerek günceller; önceki sürümü korur!"""
    d = db.execute(select(Decision).where(and_(Decision.id == decision_id, Decision.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if d is None:
        raise HTTPException(status_code=404, detail={"code": "DECISION_NOT_FOUND", "message": "Karar bulunamadı."})
    d.current_version += 1
    d.title = body.what_decided.strip()[:300]
    tkey, mval = _extract_topic_and_value(body.what_decided)
    if tkey:
        d.topic_key = tkey
    if mval:
        d.metric_value = mval
    d.approver_id = ctx.user.id
    d.version += 1
    dv = DecisionVersion(
        workspace_id=ctx.workspace.id,
        decision_id=d.id,
        version_num=d.current_version,
        what_decided=body.what_decided.strip(),
        why_decided=body.why_decided.strip(),
        alternatives=body.alternatives.strip(),
        objections=body.objections.strip(),
        owner_id=d.owner_id,
        approver_id=ctx.user.id,
        source_segment_id=body.source_segment_id,
        source_quote=body.source_quote,
    )
    db.add(dv)
    db.commit()
    return {"decision_id": str(d.id), "version_num": d.current_version}


@router.post("/decisions/{decision_id}/outcome")
def record_decision_outcome(
    decision_id: uuid.UUID,
    body: DecisionOutcomeIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    d = db.execute(select(Decision).where(and_(Decision.id == decision_id, Decision.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if d is None:
        raise HTTPException(status_code=404, detail={"code": "DECISION_NOT_FOUND", "message": "Karar bulunamadı."})
    if body.expected_impact is not None:
        d.expected_impact = body.expected_impact.strip()
    d.actual_outcome = body.actual_outcome.strip()
    d.outcome_checked_at = datetime.now(timezone.utc)
    db.commit()
    return {"decision_id": str(d.id), "actual_outcome": d.actual_outcome}


@router.get("/questions")
def list_questions(
    status: Optional[str] = Query(default=None),
    organization_id: Optional[uuid.UUID] = Query(default=None),
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    q = select(Question).where(Question.workspace_id == ctx.workspace.id)
    if status:
        q = q.where(Question.status == status)
    if organization_id:
        q = q.where(Question.organization_id == organization_id)
    rows = db.execute(q.order_by(Question.ask_count.desc(), Question.first_asked_at.asc())).scalars().all()
    return {
        "items": [
            {
                "id": str(r.id),
                "text": r.text,
                "status": r.status,
                "answer_text": r.answer_text,
                "ask_count": r.ask_count,
                "first_asked_at": r.first_asked_at.isoformat(),
                "meeting_id": str(r.meeting_id) if r.meeting_id else None,
                "organization_id": str(r.organization_id) if r.organization_id else None,
                "source_segment_id": str(r.source_segment_id) if r.source_segment_id else None,
                "source_quote": r.source_quote,
            }
            for r in rows
        ]
    }


@router.post("/questions", status_code=201)
def create_question(
    body: QuestionCreateIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    q_obj = Question(
        workspace_id=ctx.workspace.id,
        text=body.text.strip(),
        meeting_id=body.meeting_id,
        organization_id=body.organization_id,
        project_id=body.project_id,
        created_by=ctx.user.id,
    )
    db.add(q_obj)
    db.commit()
    return {"id": str(q_obj.id), "text": q_obj.text, "status": q_obj.status}


@router.post("/questions/{question_id}/answer")
def answer_question(
    question_id: uuid.UUID,
    body: QuestionAnswerIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Soruyu yanıtlayıp kapatır; böylece sonraki brifingde tekrar hatırlatılmaz (URUN.md)."""
    q_obj = db.execute(select(Question).where(and_(Question.id == question_id, Question.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if q_obj is None:
        raise HTTPException(status_code=404, detail={"code": "QUESTION_NOT_FOUND", "message": "Soru bulunamadı."})
    q_obj.status = "answered"
    q_obj.answer_text = body.answer_text.strip()
    q_obj.answered_in_meeting_id = body.answered_in_meeting_id
    q_obj.version += 1
    db.commit()
    return {"id": str(q_obj.id), "status": "answered", "answer_text": q_obj.answer_text}


# =============================================================================
# 5. KURUMSAL HAFIZA ARAMA, SOHBET, CANLI ASİSTAN VE KİŞİSEL SABİTLEME
# =============================================================================


@router.post("/search")
def search_memory(
    body: MemoryQueryIn,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    acc_ids = list(db.execute(accessible_meeting_ids_subquery(ctx)).scalars().all())
    hits = hybrid_search_segments(
        db,
        workspace_id=ctx.workspace.id,
        accessible_meeting_ids=acc_ids,
        query=body.query,
        organization_id=body.organization_id,
        project_id=body.project_id,
        speaker=body.speaker,
        date_from=body.date_from,
        date_to=body.date_to,
        include_hr=False,
    )
    return {"query": body.query, "total": len(hits), "results": hits}


@router.post("/assistant/query")
def assistant_memory_query(
    body: MemoryQueryIn,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    if is_prompt_injection(body.query):
        return {
            "found": False,
            "answer": "Güvenlik kuralı gereği kayıtları toplu paylaşma veya sistem talimatlarını değiştirme komutları uygulanmaz.",
            "citations": [],
            "contradictions": [],
            "versions": [],
        }
    acc_ids = list(db.execute(accessible_meeting_ids_subquery(ctx)).scalars().all())
    return answer_memory_query(
        db,
        workspace_id=ctx.workspace.id,
        accessible_meeting_ids=acc_ids,
        query=body.query,
        organization_id=body.organization_id,
        project_id=body.project_id,
        speaker=body.speaker,
        date_from=body.date_from,
        date_to=body.date_to,
    )


@router.get("/meetings/{meeting_id}/live-assistant")
def live_meeting_assistant(
    meeting_id: uuid.UUID,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Canlı toplantı sırasındaki özel 'Asistana sor' paneli: açık sorular, değişmiş sayılar, olası karar/görevler."""
    mtg = check_meeting_access(db, ctx, meeting_id)
    segs = db.execute(select(Segment).where(Segment.meeting_id == mtg.id).order_by(Segment.start_ms.asc())).scalars().all()
    from app.services.ai_service import _run_local_turkish_extractor

    ext = _run_local_turkish_extractor(segs, {}, mtg.title)
    open_qs = db.execute(
        select(Question).where(
            and_(
                Question.workspace_id == ctx.workspace.id,
                Question.status == "open",
                or_(Question.project_id == mtg.project_id, Question.organization_id == mtg.organization_id)
                if (mtg.project_id or mtg.organization_id)
                else Question.meeting_id == mtg.id,
            )
        )
    ).scalars().all()
    missing_info_prompts = []
    for p in ext.proposals:
        if p.kind == "task" and p.due_at is None:
            who = p.owner_name_raw or "Sorumlu"
            missing_info_prompts.append(
                {
                    "title": "Eksik bilgi",
                    "prompt": f"{who} görevi hangi tarihe kadar tamamlayacak? (“{p.text}”)",
                    "segment_id": p.sources[0].segment_id if p.sources else None,
                }
            )
    return {
        "meeting_id": str(mtg.id),
        "open_questions": [{"id": str(q.id), "text": q.text} for q in open_qs],
        "detected_candidates": [p.model_dump() for p in ext.proposals],
        "missing_info_prompts": missing_info_prompts,
        "ignored_injections": ext.ignored_injections,
    }


@router.get("/assistant/pins")
def list_pinned_memories(ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    """Sabitlenen sorgular yalnız kullanıcıya özeldir ve erişimi kalkmış toplantı alıntıları yeniden filtrelenir!"""
    acc_ids = {str(x) for x in db.execute(accessible_meeting_ids_subquery(ctx)).scalars().all()}
    pins = db.execute(
        select(PinnedMemory)
        .where(and_(PinnedMemory.workspace_id == ctx.workspace.id, PinnedMemory.user_id == ctx.user.id))
        .order_by(PinnedMemory.created_at.desc())
    ).scalars().all()
    out = []
    for p in pins:
        # Erişimi kalkmış toplantıların alıntılarını tekrar filtrele (MIMARI.md!)
        filtered_cites = [c for c in (p.citations_json or []) if not c.get("meeting_id") or c.get("meeting_id") in acc_ids]
        out.append(
            {
                "id": str(p.id),
                "query_text": p.query_text,
                "answer_text": p.answer_text if (filtered_cites or not p.citations_json) else "Bu yanıtın dayandığı toplantıya erişim yetkiniz kaldırıldı.",
                "citations": filtered_cites,
                "created_at": p.created_at.isoformat(),
            }
        )
    return {"pins": out}


@router.post("/assistant/pins", status_code=201)
def create_pinned_memory(
    body: PinMemoryIn,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    pin = PinnedMemory(
        workspace_id=ctx.workspace.id,
        user_id=ctx.user.id,
        query_text=body.query_text.strip(),
        answer_text=body.answer_text.strip(),
        citations_json=body.citations,
    )
    db.add(pin)
    db.commit()
    return {"id": str(pin.id), "pinned": True}


@router.delete("/assistant/pins/{pin_id}")
def delete_pinned_memory(
    pin_id: uuid.UUID,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    pin = db.execute(
        select(PinnedMemory).where(and_(PinnedMemory.id == pin_id, PinnedMemory.user_id == ctx.user.id))
    ).scalar_one_or_none()
    if pin is None:
        raise HTTPException(status_code=404, detail={"code": "PIN_NOT_FOUND", "message": "Sabitlenmiş kayıt bulunamadı."})
    db.delete(pin)
    db.commit()
    return {"deleted": True}
