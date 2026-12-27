"""Onaylar (consent), kayıt oturumları, ses/metin yükleme, WebSocket PCM akışı ve segment yönetimi."""
from __future__ import annotations

import base64
import hashlib
import tempfile
import uuid
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import BaseModel, Field
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import db_session_scope, get_db, set_rls_context
from app.deps import AuthContext, SESSION_COOKIE_NAME, check_meeting_access, log_audit, require_auth, require_min_role
from app.models import (
    AudioChunk,
    Consent,
    Evidence,
    Meeting,
    MeetingACL,
    Membership,
    Occurrence,
    Proposal,
    Recording,
    Segment,
    UserSession,
)
from app.security import hash_token
from app.services.memory_service import upsert_segment_embedding
from app.services.stt_service import (
    ALLOWED_AUDIO_EXTS,
    ALLOWED_TEXT_EXTS,
    delete_storage_key,
    get_stt_status,
    parse_srt_vtt_txt,
    probe_audio_duration_ms,
    read_storage_bytes,
    sanitize_filename,
    save_storage_bytes,
    transcribe_audio_file,
    validate_magic_bytes,
)

router = APIRouter(prefix="/api/v1", tags=["recordings-stt"])


class ConsentCreateIn(BaseModel):
    occurrence_id: Optional[uuid.UUID] = None
    participant_notice_shown: bool = True
    processing_mode: Literal["local", "external_ai", "manual_only"] = "local"
    retain_audio: bool = False
    retention_days: int = Field(default=30, ge=1, le=365)
    consent_status: Literal["granted", "denied", "paused_participant_change"] = "granted"
    participants_snapshot: list[str] = Field(default_factory=list)


class RecordingStartIn(BaseModel):
    consent_id: uuid.UUID
    occurrence_id: Optional[uuid.UUID] = None
    source_type: Literal["live_pcm", "mediarecorder"] = "live_pcm"
    sample_rate: int = Field(default=16000, ge=8000, le=48000)


class RecordingActionIn(BaseModel):
    action: Literal["pause", "resume", "stop", "participant_changed"]
    duration_ms: Optional[int] = Field(default=None, ge=0)
    lost_ranges: Optional[list[dict[str, Any]]] = None


class SegmentCreateIn(BaseModel):
    speaker_label: str = Field(default="Konuşmacı 1", max_length=120)
    start_ms: int = Field(default=0, ge=0)
    end_ms: int = Field(default=5000, ge=0)
    text: str = Field(min_length=1, max_length=8000)
    occurrence_id: Optional[uuid.UUID] = None
    recording_id: Optional[uuid.UUID] = None
    is_provisional: bool = False


class SegmentUpdateIn(BaseModel):
    speaker_label: Optional[str] = Field(default=None, max_length=120)
    text: Optional[str] = Field(default=None, min_length=1, max_length=8000)


@router.get("/stt/status")
def stt_status(ctx: AuthContext = Depends(require_auth)):
    return get_stt_status()


@router.post("/meetings/{meeting_id}/consents", status_code=201)
def create_consent(
    meeting_id: uuid.UUID,
    body: ConsentCreateIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    check_meeting_access(db, ctx, meeting_id, require_edit=True)
    settings = get_settings()
    if body.processing_mode == "external_ai" and not settings.allow_external_ai:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "EXTERNAL_AI_DISABLED",
                "message": "Sunucuda dış AI işleme kapalıdır. Yerel işleme ('local') veya elle not ('manual_only') seçin.",
            },
        )
    c = Consent(
        workspace_id=ctx.workspace.id,
        meeting_id=meeting_id,
        occurrence_id=body.occurrence_id,
        participant_notice_shown=body.participant_notice_shown,
        processing_mode=body.processing_mode,
        retain_audio=body.retain_audio,
        retention_days=body.retention_days,
        consent_status=body.consent_status,
        participants_snapshot=body.participants_snapshot,
        recorded_by=ctx.user.id,
    )
    db.add(c)
    log_audit(
        db,
        action="consent.recorded",
        entity_type="consent",
        entity_id=str(c.id),
        workspace_id=ctx.workspace.id,
        actor_user_id=ctx.user.id,
        metadata={"status": c.consent_status, "mode": c.processing_mode, "retain_audio": c.retain_audio},
    )
    db.commit()
    return {
        "id": str(c.id),
        "consent_status": c.consent_status,
        "processing_mode": c.processing_mode,
        "retain_audio": c.retain_audio,
        "retention_days": c.retention_days,
        "created_at": c.created_at.isoformat(),
    }


@router.get("/meetings/{meeting_id}/consents")
def list_consents(meeting_id: uuid.UUID, ctx: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    check_meeting_access(db, ctx, meeting_id)
    rows = db.execute(
        select(Consent).where(and_(Consent.meeting_id == meeting_id, Consent.workspace_id == ctx.workspace.id)).order_by(Consent.created_at.desc())
    ).scalars().all()
    return {
        "consents": [
            {
                "id": str(c.id),
                "participant_notice_shown": c.participant_notice_shown,
                "processing_mode": c.processing_mode,
                "retain_audio": c.retain_audio,
                "retention_days": c.retention_days,
                "consent_status": c.consent_status,
                "participants_snapshot": c.participants_snapshot,
                "created_at": c.created_at.isoformat(),
            }
            for c in rows
        ]
    }


@router.post("/meetings/{meeting_id}/recordings", status_code=201)
def start_recording(
    meeting_id: uuid.UUID,
    body: RecordingStartIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Kayıt yalnızca açık onay ('granted') kaydıyla ve kullanıcı eylemiyle başlatılır."""
    check_meeting_access(db, ctx, meeting_id, require_edit=True)
    consent = db.execute(
        select(Consent).where(
            and_(
                Consent.id == body.consent_id,
                Consent.meeting_id == meeting_id,
                Consent.workspace_id == ctx.workspace.id,
            )
        )
    ).scalar_one_or_none()
    if consent is None or consent.consent_status != "granted" or not consent.participant_notice_shown:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "CONSENT_REQUIRED",
                "message": "Kayıt başlatmak için katılımcı bilgilendirmesi ve açık onay gerekir. İzin eksikse elle notla devam edin.",
            },
        )

    rec = Recording(
        workspace_id=ctx.workspace.id,
        meeting_id=meeting_id,
        occurrence_id=body.occurrence_id or consent.occurrence_id,
        consent_id=consent.id,
        source_type=body.source_type,
        mime_type="audio/wav" if body.source_type == "live_pcm" else "audio/webm",
        sample_rate=body.sample_rate,
        retain_audio=consent.retain_audio,
        status="recording",
        created_by=ctx.user.id,
    )
    db.add(rec)
    db.commit()
    return {
        "recording_id": str(rec.id),
        "status": rec.status,
        "retain_audio": rec.retain_audio,
        "ws_url": f"/api/v1/ws/recordings/{rec.id}",
    }


@router.post("/recordings/{recording_id}/action")
def recording_action(
    recording_id: uuid.UUID,
    body: RecordingActionIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Duraklat, devam ettir, katılımcı değişiminde onayı yeniden iste veya bitir."""
    rec = db.execute(select(Recording).where(and_(Recording.id == recording_id, Recording.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if rec is None:
        raise HTTPException(status_code=404, detail={"code": "RECORDING_NOT_FOUND", "message": "Kayıt bulunamadı."})
    check_meeting_access(db, ctx, rec.meeting_id, require_edit=True)

    if body.lost_ranges is not None:
        rec.lost_ranges = body.lost_ranges
    if body.duration_ms is not None:
        rec.duration_ms = max(rec.duration_ms, body.duration_ms)

    if body.action == "pause":
        rec.status = "paused"
    elif body.action == "participant_changed":
        rec.status = "paused"
        if rec.consent_id:
            consent = db.get(Consent, rec.consent_id)
            if consent:
                consent.consent_status = "paused_participant_change"
    elif body.action == "resume":
        if rec.consent_id:
            consent = db.get(Consent, rec.consent_id)
            if consent and consent.consent_status != "granted":
                raise HTTPException(
                    status_code=403,
                    detail={"code": "RECONSENT_REQUIRED", "message": "Katılımcı değişikliği sonrası kayda devam etmek için yeni onay alınmalıdır."},
                )
        rec.status = "recording"
    elif body.action == "stop":
        # PCM parçalarını birleştir; ham ses saklama seçilmediyse geçici ses dosyalarını temizle!
        chunks = db.execute(select(AudioChunk).where(AudioChunk.recording_id == rec.id).order_by(AudioChunk.seq.asc())).scalars().all()
        if chunks:
            # Eksik sıra numarası aralığını işaretle
            seqs = [c.seq for c in chunks]
            missing = []
            for expected in range(min(seqs), max(seqs) + 1):
                if expected not in seqs:
                    missing.append({"missing_seq": expected})
            if missing:
                rec.lost_ranges = list(rec.lost_ranges or []) + missing

            pcm_parts = []
            for ch in chunks:
                if ch.storage_key:
                    b = read_storage_bytes(ch.storage_key)
                    if b:
                        pcm_parts.append(b)
            if pcm_parts:
                raw_pcm = b"".join(pcm_parts)
                with tempfile.TemporaryDirectory(prefix="mm_rec_") as td:
                    wav_path = Path(td) / "combined.wav"
                    with wave.open(str(wav_path), "wb") as wf:
                        wf.setnchannels(1)
                        wf.setsampwidth(2)
                        wf.setframerate(rec.sample_rate or 16000)
                        wf.writeframes(raw_pcm)
                    wav_bytes = wav_path.read_bytes()
                    if rec.retain_audio:
                        key, _sha = save_storage_bytes(ctx.workspace.id, "recordings", f"{rec.id}.wav", wav_bytes)
                        rec.storage_key = key
                    # Çözümlemeyi dene (faster-whisper varsa)
                    parsed, _meta = transcribe_audio_file(wav_path)
                    mtg = db.get(Meeting, rec.meeting_id)
                    if parsed and mtg:
                        for p in parsed:
                            seg = Segment(
                                workspace_id=ctx.workspace.id,
                                meeting_id=mtg.id,
                                occurrence_id=rec.occurrence_id,
                                recording_id=rec.id,
                                seq=p.seq,
                                speaker_label=p.speaker_label,
                                start_ms=p.start_ms,
                                end_ms=p.end_ms,
                                text=p.text,
                            )
                            db.add(seg)
                            db.flush()
                            upsert_segment_embedding(db, mtg, seg)
            # Geçici chunk dosyalarını her durumda temizle (MIMARI.md)
            for ch in chunks:
                if ch.storage_key:
                    delete_storage_key(ch.storage_key)
                    ch.storage_key = None
        rec.status = "completed"

    db.commit()
    return {
        "recording_id": str(rec.id),
        "status": rec.status,
        "retain_audio": rec.retain_audio,
        "lost_ranges": rec.lost_ranges,
    }


@router.post("/meetings/{meeting_id}/import")
async def import_transcript_or_audio(
    meeting_id: uuid.UUID,
    file: UploadFile = File(...),
    retain_audio: bool = Form(default=False),
    occurrence_id: Optional[str] = Form(default=None),
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """WAV, M4A, MP3, WebM, TXT, SRT, VTT dosyalarını gerçek tür, boyut ve süre kontrolüyle içe aktarır."""
    mtg = check_meeting_access(db, ctx, meeting_id, require_edit=True)
    settings = get_settings()
    safe_name = sanitize_filename(file.filename or "dosya.txt")
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTS and ext not in ALLOWED_TEXT_EXTS:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "UNSUPPORTED_FILE_TYPE",
                "message": f"Desteklenmeyen dosya türü ({ext}). İzin verilenler: WAV, M4A, MP3, WebM, OGG, TXT, SRT, VTT.",
            },
        )

    data = await file.read()
    max_bytes = settings.max_upload_mb * 1024 * 1024
    if not data or len(data) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail={"code": "FILE_SIZE_EXCEEDED", "message": f"Dosya boş veya en fazla {settings.max_upload_mb} MB sınırını aşıyor."},
        )

    if not validate_magic_bytes(ext, data):
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_FILE_MAGIC", "message": "Dosya içeriği uzantısıyla uyuşmuyor veya bozuk."},
        )

    occ_uuid = uuid.UUID(occurrence_id) if occurrence_id else None
    if occ_uuid is None:
        first_occ = db.execute(select(Occurrence).where(Occurrence.meeting_id == mtg.id).order_by(Occurrence.start_at.asc())).scalars().first()
        occ_uuid = first_occ.id if first_occ else None

    existing_count = len(db.execute(select(Segment.id).where(Segment.meeting_id == mtg.id)).all())

    if ext in ALLOWED_TEXT_EXTS:
        parsed = parse_srt_vtt_txt(ext, data)
        if not parsed:
            raise HTTPException(status_code=400, detail={"code": "EMPTY_TRANSCRIPT", "message": "Dosyadan konuşma satırı çıkarılamadı."})
        created_segs = []
        for idx, p in enumerate(parsed, start=existing_count + 1):
            seg = Segment(
                workspace_id=ctx.workspace.id,
                meeting_id=mtg.id,
                occurrence_id=occ_uuid,
                seq=idx,
                speaker_label=p.speaker_label,
                start_ms=p.start_ms,
                end_ms=p.end_ms,
                text=p.text,
            )
            db.add(seg)
            db.flush()
            upsert_segment_embedding(db, mtg, seg)
            created_segs.append(seg)
        log_audit(db, action="transcript.imported", entity_type="meeting", entity_id=str(mtg.id), workspace_id=ctx.workspace.id, actor_user_id=ctx.user.id, metadata={"ext": ext, "segments": len(created_segs)})
        db.commit()
        return {
            "imported_type": "transcript",
            "filename": safe_name,
            "segment_count": len(created_segs),
            "segments": [
                {
                    "id": str(s.id),
                    "seq": s.seq,
                    "speaker_label": s.speaker_label,
                    "start_ms": s.start_ms,
                    "end_ms": s.end_ms,
                    "text": s.text,
                }
                for s in created_segs
            ],
        }

    # Ses dosyası yükleme: geçici izole dizinde süre ölç ve STT çalıştır, retain_audio=False ise ham sesi sil!
    with tempfile.TemporaryDirectory(prefix="mm_audio_") as td:
        tmp_path = Path(td) / safe_name
        tmp_path.write_bytes(data)
        dur_ms = probe_audio_duration_ms(tmp_path) or 0
        if dur_ms > settings.max_audio_seconds * 1000:
            raise HTTPException(
                status_code=400,
                detail={"code": "AUDIO_DURATION_EXCEEDED", "message": f"Ses süresi {settings.max_audio_seconds // 60} dakika sınırını aşıyor."},
            )
        storage_key = None
        if retain_audio:
            storage_key, _sha = save_storage_bytes(ctx.workspace.id, "recordings", safe_name, data)

        rec = Recording(
            workspace_id=ctx.workspace.id,
            meeting_id=mtg.id,
            occurrence_id=occ_uuid,
            source_type="upload",
            mime_type=file.content_type or "audio/wav",
            storage_key=storage_key,
            duration_ms=dur_ms,
            retain_audio=retain_audio,
            status="completed",
            created_by=ctx.user.id,
        )
        db.add(rec)
        db.flush()

        parsed, stt_meta = transcribe_audio_file(tmp_path)
        created_segs = []
        for idx, p in enumerate(parsed, start=existing_count + 1):
            seg = Segment(
                workspace_id=ctx.workspace.id,
                meeting_id=mtg.id,
                occurrence_id=occ_uuid,
                recording_id=rec.id,
                seq=idx,
                speaker_label=p.speaker_label,
                start_ms=p.start_ms,
                end_ms=p.end_ms,
                text=p.text,
            )
            db.add(seg)
            db.flush()
            upsert_segment_embedding(db, mtg, seg)
            created_segs.append(seg)

        db.commit()
        return {
            "imported_type": "audio",
            "recording_id": str(rec.id),
            "filename": safe_name,
            "duration_ms": dur_ms,
            "retain_audio": retain_audio,
            "segment_count": len(created_segs),
            "stt": stt_meta,
        }


@router.get("/recordings/{recording_id}/audio")
def download_recording_audio(
    recording_id: uuid.UUID,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Ses indirme/oynatma: her çağrıda ACL ve yetkiyi yeniden doğrular; özel önbelleğe izin vermez."""
    rec = db.execute(select(Recording).where(and_(Recording.id == recording_id, Recording.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if rec is None:
        raise HTTPException(status_code=404, detail={"code": "RECORDING_NOT_FOUND", "message": "Kayıt bulunamadı."})
    check_meeting_access(db, ctx, rec.meeting_id)
    if not rec.retain_audio or not rec.storage_key:
        raise HTTPException(status_code=404, detail={"code": "AUDIO_NOT_RETAINED", "message": "Bu toplantının ham ses kaydı saklanmadı."})
    data = read_storage_bytes(rec.storage_key)
    if data is None:
        raise HTTPException(status_code=404, detail={"code": "AUDIO_FILE_MISSING", "message": "Ses dosyası bulunamadı."})
    return Response(
        content=data,
        media_type=rec.mime_type or "audio/wav",
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/meetings/{meeting_id}/segments")
def list_segments(
    meeting_id: uuid.UUID,
    ctx: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    check_meeting_access(db, ctx, meeting_id)
    segs = db.execute(
        select(Segment)
        .where(and_(Segment.meeting_id == meeting_id, Segment.workspace_id == ctx.workspace.id))
        .order_by(Segment.start_ms.asc(), Segment.seq.asc())
    ).scalars().all()
    recs = db.execute(
        select(Recording).where(and_(Recording.meeting_id == meeting_id, Recording.workspace_id == ctx.workspace.id)).order_by(Recording.created_at.desc())
    ).scalars().all()
    return {
        "segments": [
            {
                "id": str(s.id),
                "seq": s.seq,
                "speaker_label": s.speaker_label,
                "start_ms": s.start_ms,
                "end_ms": s.end_ms,
                "text": s.text,
                "is_provisional": s.is_provisional,
                "recording_id": str(s.recording_id) if s.recording_id else None,
                "transcript_version": s.transcript_version,
                "edited_at": s.edited_at.isoformat() if s.edited_at else None,
            }
            for s in segs
        ],
        "recordings": [
            {
                "id": str(r.id),
                "status": r.status,
                "retain_audio": r.retain_audio,
                "has_audio_file": bool(r.retain_audio and r.storage_key),
                "duration_ms": r.duration_ms,
                "lost_ranges": r.lost_ranges,
            }
            for r in recs
        ],
    }


@router.post("/meetings/{meeting_id}/segments", status_code=201)
def create_segment(
    meeting_id: uuid.UUID,
    body: SegmentCreateIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Elle metin satırı ekleme (mikrofon izni reddedildiğinde tüm akış bu yolla sorunsuz çalışır!)."""
    mtg = check_meeting_access(db, ctx, meeting_id, require_edit=True)
    cnt = len(db.execute(select(Segment.id).where(Segment.meeting_id == mtg.id)).all())
    seg = Segment(
        workspace_id=ctx.workspace.id,
        meeting_id=mtg.id,
        occurrence_id=body.occurrence_id,
        recording_id=body.recording_id,
        seq=cnt + 1,
        speaker_label=body.speaker_label.strip() or "Konuşmacı 1",
        start_ms=body.start_ms,
        end_ms=max(body.end_ms, body.start_ms + 1000),
        text=body.text.strip(),
        is_provisional=body.is_provisional,
    )
    db.add(seg)
    db.flush()
    upsert_segment_embedding(db, mtg, seg)
    db.commit()
    return {
        "id": str(seg.id),
        "seq": seg.seq,
        "speaker_label": seg.speaker_label,
        "start_ms": seg.start_ms,
        "end_ms": seg.end_ms,
        "text": seg.text,
    }


@router.patch("/segments/{segment_id}")
def update_segment(
    segment_id: uuid.UUID,
    body: SegmentUpdateIn,
    ctx: AuthContext = Depends(require_min_role("editor")),
    db: Session = Depends(get_db),
):
    """Konuşmacı düzeltme veya metin düzenleme.

    URUN.md: 'Sonradan metin düzenlenirse etkilenen kaynaklara Yeniden incele ekle.'
    """
    seg = db.execute(select(Segment).where(and_(Segment.id == segment_id, Segment.workspace_id == ctx.workspace.id))).scalar_one_or_none()
    if seg is None:
        raise HTTPException(status_code=404, detail={"code": "SEGMENT_NOT_FOUND", "message": "Konuşma parçası bulunamadı."})
    mtg = check_meeting_access(db, ctx, seg.meeting_id, require_edit=True)

    text_changed = False
    if body.speaker_label is not None:
        seg.speaker_label = body.speaker_label.strip() or "Konuşmacı 1"
    if body.text is not None and body.text.strip() != seg.text:
        seg.text = body.text.strip()
        seg.edited_at = datetime.now(timezone.utc)
        seg.edited_by = ctx.user.id
        seg.transcript_version += 1
        text_changed = True
        upsert_segment_embedding(db, mtg, seg)

        # Etkilenen tüm evidence & proposal kayıtlarını 'Yeniden incele' (stale / needs_review) işaretle!
        evs = db.execute(select(Evidence).where(Evidence.segment_id == seg.id)).scalars().all()
        for ev in evs:
            ev.stale_after_edit = True
            if ev.entity_type == "proposal":
                prop = db.get(Proposal, ev.entity_id)
                if prop:
                    prop.needs_review = True

    db.commit()
    return {
        "id": str(seg.id),
        "speaker_label": seg.speaker_label,
        "text": seg.text,
        "transcript_version": seg.transcript_version,
        "marked_for_review": text_changed,
    }


@router.websocket("/ws/recordings/{recording_id}")
async def live_audio_websocket(websocket: WebSocket, recording_id: uuid.UUID):
    """Kimlik ve ACL kontrollü canlı mono PCM WebSocket akışı.

    - Cookie oturumu doğrular, yetkisiz bağlantıyı 4401/4403 ile kapatır.
    - Sıra numarası (seq), başlangıç zamanı (start_ms), yinelenen paket ve eksik paket tespiti yapar.
    - Her geçerli pakette {"type":"ack","seq":N,"missing_seqs":[...]} döndürür.
    """
    raw_cookie = websocket.cookies.get(SESSION_COOKIE_NAME)
    if not raw_cookie:
        await websocket.close(code=4401)
        return

    token_h = hash_token(raw_cookie)
    now = datetime.now(timezone.utc)
    auth_ok = False
    ws_id = None
    user_id = None
    meeting_id = None

    with db_session_scope(system_scope="admin_bootstrap") as db:
        sess = db.execute(
            select(UserSession).where(
                and_(
                    UserSession.token_hash == token_h,
                    UserSession.revoked_at.is_(None),
                    UserSession.expires_at > now,
                )
            )
        ).scalar_one_or_none()
        if sess is not None:
            rec = db.get(Recording, recording_id)
            if rec is not None:
                mem = db.execute(
                    select(Membership).where(
                        and_(Membership.workspace_id == rec.workspace_id, Membership.user_id == sess.user_id)
                    )
                ).scalar_one_or_none()
                mtg = db.get(Meeting, rec.meeting_id)
                if mem is not None and mtg is not None:
                    allowed = True
                    if mtg.is_hr_interview and not mem.is_hr_authorized:
                        allowed = False
                    if mtg.visibility == "private" and mtg.created_by != sess.user_id:
                        acl = db.execute(
                            select(MeetingACL).where(
                                and_(MeetingACL.meeting_id == mtg.id, MeetingACL.user_id == sess.user_id)
                            )
                        ).scalar_one_or_none()
                        if acl is None:
                            allowed = False
                    if allowed:
                        auth_ok = True
                        ws_id = rec.workspace_id
                        user_id = sess.user_id
                        meeting_id = rec.meeting_id

    if not auth_ok or ws_id is None or user_id is None or meeting_id is None:
        await websocket.close(code=4403)
        return

    await websocket.accept()
    received_seqs: set[int] = set()
    max_seq = -1

    try:
        while True:
            msg = await websocket.receive_json()
            msg_type = msg.get("type", "chunk")
            if msg_type == "ping":
                await websocket.send_json({"type": "pong", "ts": int(datetime.now(timezone.utc).timestamp())})
                continue

            if msg_type == "chunk":
                seq = int(msg.get("seq", 0))
                start_ms = int(msg.get("start_ms", seq * 1000))
                end_ms = int(msg.get("end_ms", start_ms + 1000))
                pcm_b64 = msg.get("pcm_base64", "")
                raw_bytes = base64.b64decode(pcm_b64) if pcm_b64 else b""
                if len(raw_bytes) > 512 * 1024:
                    await websocket.send_json({"type": "error", "code": "CHUNK_TOO_LARGE", "seq": seq})
                    continue

                duplicate = seq in received_seqs
                if not duplicate:
                    received_seqs.add(seq)
                    if seq > max_seq:
                        max_seq = seq
                    key, sha = save_storage_bytes(ws_id, f"tmp_chunks/{recording_id}", f"c_{seq}.pcm", raw_bytes)
                    with db_session_scope(user_id=user_id, workspace_id=ws_id) as db:
                        existing_chunk = db.execute(
                            select(AudioChunk).where(and_(AudioChunk.recording_id == recording_id, AudioChunk.seq == seq))
                        ).scalar_one_or_none()
                        if existing_chunk is None:
                            db.add(
                                AudioChunk(
                                    workspace_id=ws_id,
                                    recording_id=recording_id,
                                    seq=seq,
                                    start_ms=start_ms,
                                    end_ms=end_ms,
                                    storage_key=key,
                                    byte_size=len(raw_bytes),
                                    checksum=sha,
                                    status="received",
                                )
                            )
                        rec = db.get(Recording, recording_id)
                        if rec:
                            rec.duration_ms = max(rec.duration_ms, end_ms)

                missing_seqs = [i for i in range(0, max_seq + 1) if i not in received_seqs]
                await websocket.send_json(
                    {
                        "type": "ack",
                        "seq": seq,
                        "duplicate": duplicate,
                        "received_count": len(received_seqs),
                        "missing_seqs": missing_seqs[:20],
                    }
                )
    except WebSocketDisconnect:
        return
