"""PostgreSQL kalıcı iş kuyruğu (FOR UPDATE SKIP LOCKED), outbox, lease/heartbeat ve zamanlayıcı."""
from __future__ import annotations

import logging
import socket
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import db_session_scope
from app.models import (
    AnalysisRun,
    Evidence,
    Job,
    Meeting,
    Membership,
    Notification,
    Occurrence,
    Outbox,
    Proposal,
    Segment,
    User,
    WorkerHeartbeat,
)
from app.services.ai_service import generate_prep_brief, run_meeting_extraction
from app.services.device_protocol import bump_workspace_device_revisions
from app.services.memory_service import upsert_segment_embedding


logger = logging.getLogger("mindmeet.worker")


def enqueue_job(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    job_type: str,
    payload: dict[str, Any],
    dedup_key: Optional[str] = None,
    created_by: Optional[uuid.UUID] = None,
    run_after: Optional[datetime] = None,
    max_attempts: int = 5,
) -> Job:
    """Anahtar bazında tekilleştirilmiş (idempotent) kalıcı iş kuyruğa ekler."""
    if dedup_key:
        existing = db.execute(select(Job).where(Job.dedup_key == dedup_key)).scalar_one_or_none()
        if existing is not None:
            return existing

    job = Job(
        workspace_id=workspace_id,
        job_type=job_type,
        dedup_key=dedup_key,
        payload_json=payload,
        status="queued",
        max_attempts=max_attempts,
        run_after=run_after or datetime.now(timezone.utc),
        created_by=created_by,
    )
    db.add(job)
    db.flush()
    return job


def enqueue_outbox(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    topic: str,
    payload: dict[str, Any],
    dedup_key: Optional[str] = None,
) -> Optional[Outbox]:
    """Transactional outbox — aynı işlem içinde olay kaydı, iki worker tekrar üretmez."""
    if dedup_key:
        existing = db.execute(select(Outbox).where(Outbox.dedup_key == dedup_key)).scalar_one_or_none()
        if existing is not None:
            return existing
    ob = Outbox(
        workspace_id=workspace_id,
        topic=topic,
        dedup_key=dedup_key,
        payload_json=payload,
    )
    db.add(ob)
    db.flush()
    return ob


def reclaim_expired_leases(db: Session, now: Optional[datetime] = None) -> int:
    """Lease süresi dolmuş (çökmüş worker) işlerini geri kuyruğa alır."""
    ts = now or datetime.now(timezone.utc)
    res = db.execute(
        update(Job)
        .where(and_(Job.status == "running", Job.lease_until < ts))
        .values(status="queued", lease_owner=None, lease_until=None)
    )
    return res.rowcount or 0


def claim_next_job(
    db: Session,
    *,
    worker_id: str,
    lease_seconds: int = 60,
    only_job_id: Optional[uuid.UUID] = None,
) -> Optional[Job]:
    """FOR UPDATE SKIP LOCKED ile kısa işlemde tek bir işi atomik sahiplenir."""
    now = datetime.now(timezone.utc)
    reclaim_expired_leases(db, now)

    conds = [Job.status == "queued", Job.run_after <= now]
    if only_job_id is not None:
        conds.append(Job.id == only_job_id)

    stmt = (
        select(Job)
        .where(and_(*conds))
        .order_by(Job.run_after.asc(), Job.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    job = db.execute(stmt).scalar_one_or_none()
    if job is None:
        return None

    job.status = "running"
    job.attempts += 1
    job.lease_owner = worker_id
    job.lease_until = now + timedelta(seconds=lease_seconds)
    job.heartbeat_at = now
    db.flush()
    return job


def _execute_analysis_job(db: Session, job: Job) -> dict[str, Any]:
    run_id = uuid.UUID(job.payload_json["analysis_run_id"])
    meeting_id = uuid.UUID(job.payload_json["meeting_id"])
    allow_external = bool(job.payload_json.get("allow_external_ai", False))

    run = db.get(AnalysisRun, run_id)
    meeting = db.get(Meeting, meeting_id)
    if run is None or meeting is None:
        return {"skipped": True, "reason": "analysis_run_or_meeting_missing"}

    # Worker her işte yetkiyi yeniden doğrular (MIMARI.md)
    if job.created_by:
        mem = db.execute(
            select(Membership).where(
                and_(
                    Membership.workspace_id == meeting.workspace_id,
                    Membership.user_id == job.created_by,
                )
            )
        ).scalar_one_or_none()
        if mem is None:
            run.status = "failed"
            run.error_message = "İşi başlatan kullanıcının çalışma alanı yetkisi kaldırılmış."
            return {"error": "membership_revoked"}
        if meeting.is_hr_interview and not mem.is_hr_authorized:
            run.status = "failed"
            run.error_message = "İK yetkisi kaldırıldığı için analiz durduruldu."
            return {"error": "hr_revoked"}

    run.status = "running"
    db.flush()

    segments = (
        db.execute(
            select(Segment)
            .where(Segment.meeting_id == meeting.id)
            .order_by(Segment.start_ms.asc(), Segment.seq.asc())
        )
        .scalars()
        .all()
    )

    # Çalışma alanı kullanıcı adları (yalnız tekil isim eşleştirmesi için)
    members = (
        db.execute(
            select(User)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.workspace_id == meeting.workspace_id)
        )
        .scalars()
        .all()
    )
    ws_users = {u.full_name.replace("İ", "i").replace("I", "ı").lower(): u.id for u in members}

    # Embeddingleri güncelle (İK izolasyon bayrağıyla)
    for seg in segments:
        upsert_segment_embedding(db, meeting, seg)

    out, provider_used, model_used, warnings = run_meeting_extraction(
        segments=segments,
        workspace_users=ws_users,
        meeting_title=meeting.title,
        allow_external_for_meeting=allow_external,
    )

    # Aynı metin sürümü, model ve komut sürümünde tekrarlı öneri yazma!
    existing_props = (
        db.execute(
            select(Proposal).where(
                and_(
                    Proposal.meeting_id == meeting.id,
                    Proposal.analysis_run_id == run.id,
                )
            )
        )
        .scalars()
        .all()
    )
    if not existing_props:
        for p in out.proposals:
            prop = Proposal(
                workspace_id=meeting.workspace_id,
                meeting_id=meeting.id,
                occurrence_id=run.occurrence_id,
                analysis_run_id=run.id,
                kind=p.kind,
                text=p.text,
                owner_id=uuid.UUID(p.owner_id) if p.owner_id else None,
                owner_name_raw=p.owner_name_raw,
                due_at=datetime.fromisoformat(p.due_at) if p.due_at else None,
                status="draft",
                needs_review=p.needs_review,
                metadata_json=p.metadata,
            )
            db.add(prop)
            db.flush()
            for src in p.sources:
                ev = Evidence(
                    workspace_id=meeting.workspace_id,
                    entity_type="proposal",
                    entity_id=prop.id,
                    segment_id=uuid.UUID(src.segment_id),
                    start_ms=src.start_ms,
                    end_ms=src.start_ms + 5000,
                    quote=src.quote,
                )
                db.add(ev)

    run.provider = provider_used
    run.model_name = model_used
    run.executive_summary = out.executive_summary
    run.detailed_minutes = out.detailed_minutes
    run.status = "completed"
    db.flush()

    return {
        "analysis_run_id": str(run.id),
        "provider": provider_used,
        "model": model_used,
        "proposal_count": len(out.proposals),
        "ignored_injections": len(out.ignored_injections),
        "warnings": warnings,
    }


def _execute_prep_refresh_job(db: Session, job: Job) -> dict[str, Any]:
    occ_id = uuid.UUID(job.payload_json["occurrence_id"])
    occ = db.get(Occurrence, occ_id)
    if occ is None:
        return {"skipped": True}
    mtg = db.get(Meeting, occ.meeting_id)
    if mtg is None or occ.status == "cancelled":
        return {"skipped": True}

    # Yalnız ortak (non-private, non-HR) geçmiş üzerinden hazırlık yenilemesi
    acc_ids = list(
        db.execute(
            select(Meeting.id).where(
                and_(
                    Meeting.workspace_id == mtg.workspace_id,
                    Meeting.visibility == "workspace",
                    Meeting.is_hr_interview.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    brief = generate_prep_brief(db, meeting=mtg, occurrence=occ, accessible_meeting_ids=acc_ids)
    occ.prep_brief = brief
    occ.prep_generated_at = datetime.now(timezone.utc)
    db.flush()
    return {"occurrence_id": str(occ.id), "diffs": len(brief.get("since_last_meeting", []))}


def _execute_device_sync_job(db: Session, job: Job) -> dict[str, Any]:
    count = bump_workspace_device_revisions(db, job.workspace_id)
    return {"bumped_devices": count}


def process_one_job(
    worker_id: Optional[str] = None,
    *,
    only_job_id: Optional[uuid.UUID] = None,
) -> Optional[dict[str, Any]]:
    """Tek bir kuyruk işini sahiplenip yürütür. Testlerde ve worker döngüsünde çağrılır."""
    settings = get_settings()
    wid = worker_id or f"worker-{socket.gethostname()}"

    with db_session_scope(system_scope="worker") as db:
        job = claim_next_job(db, worker_id=wid, lease_seconds=settings.worker_lease_seconds, only_job_id=only_job_id)
        if job is None:
            return None
        job_id = job.id
        job_type = job.job_type
        attempts = job.attempts
        max_attempts = job.max_attempts

    # İşi ayrı işlemde çalıştır (kısa claim işlemi + heartbeat)
    try:
        with db_session_scope(system_scope="worker") as db:
            job = db.get(Job, job_id)
            if job is None:
                return None
            if job_type == "analysis_run":
                result = _execute_analysis_job(db, job)
            elif job_type == "prep_refresh":
                result = _execute_prep_refresh_job(db, job)
            elif job_type == "device_revision_bump":
                result = _execute_device_sync_job(db, job)
            elif job_type == "test_fail_once":
                if job.attempts == 1:
                    raise RuntimeError("Simulated transient failure")
                result = {"recovered": True, "attempts": job.attempts}
            elif job_type == "test_always_fail":
                raise RuntimeError("Simulated permanent failure")
            else:
                result = {"noop": True, "job_type": job_type}

            job.status = "completed"
            job.result_json = result
            job.lease_owner = None
            job.lease_until = None
            job.last_error = None
            _record_heartbeat(db, wid, processed_inc=1)
            return {"job_id": str(job_id), "status": "completed", "result": result}
    except Exception as exc:
        with db_session_scope(system_scope="worker") as db:
            job = db.get(Job, job_id)
            if job is not None:
                job.last_error = f"{type(exc).__name__}: {str(exc)[:400]}"
                job.lease_owner = None
                job.lease_until = None
                if attempts >= max_attempts:
                    job.status = "dead_letter"
                else:
                    # Sınırlı üstel geri çekilme (2^attempts sn, maks 300 sn)
                    backoff = min(300, 2 ** attempts)
                    job.status = "queued"
                    job.run_after = datetime.now(timezone.utc) + timedelta(seconds=backoff)
                _record_heartbeat(db, wid, processed_inc=0)
            return {"job_id": str(job_id), "status": job.status if job else "failed", "error": str(exc)}


def process_outbox_and_scheduler(worker_id: Optional[str] = None) -> dict[str, int]:
    """Outbox olaylarını yayınlar ve 24 saat / 15 dk hazırlık zamanlayıcısını tekilleştirerek çalıştırır."""
    wid = worker_id or f"worker-{socket.gethostname()}"
    now = datetime.now(timezone.utc)
    published = 0
    scheduled_prep = 0

    with db_session_scope(system_scope="worker") as db:
        # 1. Transactional outbox -> FOR UPDATE SKIP LOCKED ile iki worker aynı olayı iki kez üretmez!
        outbox_rows = (
            db.execute(
                select(Outbox)
                .where(Outbox.published_at.is_(None))
                .order_by(Outbox.created_at.asc())
                .with_for_update(skip_locked=True)
                .limit(25)
            )
            .scalars()
            .all()
        )
        for ob in outbox_rows:
            if ob.topic == "meeting.changed":
                bump_workspace_device_revisions(db, ob.workspace_id)
            elif ob.topic == "notification.dispatch":
                p = ob.payload_json
                uid = uuid.UUID(p["user_id"])
                stmt = pg_insert(Notification).values(
                    id=uuid.uuid4(),
                    workspace_id=ob.workspace_id,
                    user_id=uid,
                    dedup_key=ob.dedup_key,
                    channel=p.get("channel", "in_app"),
                    title=p.get("title", "Bildirim"),
                    body=p.get("body", ""),
                    entity_type=p.get("entity_type"),
                    entity_id=uuid.UUID(p["entity_id"]) if p.get("entity_id") else None,
                    delivery_status="sent",
                ).on_conflict_do_nothing()
                db.execute(stmt)
            ob.published_at = now
            published += 1

        # 2. Hazırlık yenileme zamanlayıcısı: toplantıdan 24 saat ve 15 dk önce (tekil)
        upcoming = (
            db.execute(
                select(Occurrence)
                .where(
                    and_(
                        Occurrence.status == "scheduled",
                        Occurrence.start_at > now,
                        Occurrence.start_at <= now + timedelta(hours=24, minutes=5),
                    )
                )
                .with_for_update(skip_locked=True)
                .limit(50)
            )
            .scalars()
            .all()
        )
        for occ in upcoming:
            mins_left = (occ.start_at - now).total_seconds() / 60.0
            if mins_left <= 15.5 and not occ.prep_notified_15m:
                occ.prep_notified_15m = True
                enqueue_job(
                    db,
                    workspace_id=occ.workspace_id,
                    job_type="prep_refresh",
                    payload={"occurrence_id": str(occ.id), "window": "15m"},
                    dedup_key=f"prep:15m:{occ.id}:{occ.version}",
                )
                scheduled_prep += 1
            elif mins_left <= 1445 and not occ.prep_notified_24h:
                occ.prep_notified_24h = True
                enqueue_job(
                    db,
                    workspace_id=occ.workspace_id,
                    job_type="prep_refresh",
                    payload={"occurrence_id": str(occ.id), "window": "24h"},
                    dedup_key=f"prep:24h:{occ.id}:{occ.version}",
                )
                scheduled_prep += 1

        _record_heartbeat(db, wid, processed_inc=0)

    return {"published_outbox": published, "scheduled_prep": scheduled_prep}


def _record_heartbeat(db: Session, worker_id: str, processed_inc: int = 0) -> None:
    hb = db.get(WorkerHeartbeat, worker_id)
    now = datetime.now(timezone.utc)
    if hb is None:
        hb = WorkerHeartbeat(worker_id=worker_id, last_seen_at=now, jobs_processed=processed_inc, status="healthy")
        db.add(hb)
    else:
        hb.last_seen_at = now
        hb.jobs_processed += processed_inc
        hb.status = "healthy"
