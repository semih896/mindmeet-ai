"""Kurumsal hafıza: yetki filtreli Türkçe FTS + embedding RRF hibrit arama ve kaynaklı yanıt."""
from __future__ import annotations

import hashlib
import math
import re
import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import and_, func, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Decision, DecisionVersion, Embedding, Meeting, Proposal, Segment


def _tr_lower(s: str) -> str:
    return (s or "").replace("İ", "i").replace("I", "ı").lower()


def _tokenize_tr(s: str) -> list[str]:
    return re.findall(r"[a-zçğıöşü0-9]+", _tr_lower(s))


def compute_local_embedding(content: str, dim: Optional[int] = None) -> list[float]:
    """Yerel çok dilli deterministik karakter n-gram + kelime karma vektörü (384 boyut).

    Dış servis anahtarı gerektirmeden Türkçe eklemeli kök ve kelime eşleşmelerini yakalar.
    """
    settings = get_settings()
    d = dim or settings.embedding_dim
    vec = [0.0] * d
    tokens = _tokenize_tr(content)
    if not tokens:
        return vec
    features: list[str] = []
    for tok in tokens:
        features.append(f"w:{tok}")
        if len(tok) >= 4:
            features.append(f"p:{tok[:4]}")
            for i in range(len(tok) - 2):
                features.append(f"g:{tok[i:i+3]}")
    for feat in features:
        h = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % d
        sign = 1.0 if (h[4] & 1) == 0 else -1.0
        vec[idx] += sign

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [round(v / norm, 6) for v in vec]
    return vec


def cosine_sim(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return float(sum(x * y for x, y in zip(a, b)))


def upsert_segment_embedding(db: Session, meeting: Meeting, seg: Segment) -> Embedding:
    settings = get_settings()
    vec = compute_local_embedding(seg.text, settings.embedding_dim)
    existing = db.execute(
        select(Embedding).where(
            and_(
                Embedding.segment_id == seg.id,
                Embedding.model_name == settings.embedding_model,
            )
        )
    ).scalar_one_or_none()
    if existing:
        existing.vector_json = vec
        existing.content_text = seg.text
        existing.is_hr_interview = bool(meeting.is_hr_interview)
        existing.visibility = meeting.visibility
        return existing
    emb = Embedding(
        workspace_id=meeting.workspace_id,
        meeting_id=meeting.id,
        segment_id=seg.id,
        is_hr_interview=bool(meeting.is_hr_interview),
        visibility=meeting.visibility,
        model_name=settings.embedding_model,
        dimensions=settings.embedding_dim,
        vector_json=vec,
        content_text=seg.text,
    )
    db.add(emb)
    return emb


def hybrid_search_segments(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    accessible_meeting_ids: list[uuid.UUID],
    query: str,
    organization_id: Optional[uuid.UUID] = None,
    project_id: Optional[uuid.UUID] = None,
    speaker: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    include_hr: bool = False,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """Yetki filtresinden SONRA Türkçe tam metin (FTS) + embedding aramasını RRF ile birleştirir.

    İK mülakat kayıtları genel aramaya ASLA dahil edilmez (include_hr=False varsayılan).
    """
    if not accessible_meeting_ids or not query.strip():
        return []

    # 1. İzinli toplantı filtresi
    mq = select(Meeting).where(
        and_(
            Meeting.workspace_id == workspace_id,
            Meeting.id.in_(accessible_meeting_ids),
        )
    )
    if not include_hr:
        mq = mq.where(Meeting.is_hr_interview.is_(False), Meeting.visibility != "hr_interview")
    if organization_id:
        mq = mq.where(Meeting.organization_id == organization_id)
    if project_id:
        mq = mq.where(Meeting.project_id == project_id)
    if date_from:
        mq = mq.where(Meeting.created_at >= date_from)
    if date_to:
        mq = mq.where(Meeting.created_at <= date_to)

    meetings = {m.id: m for m in db.execute(mq).scalars().all()}
    if not meetings:
        return []
    allowed_ids = list(meetings.keys())

    # 2. PostgreSQL Türkçe FTS + ILIKE sıralaması
    fts_ranks: dict[uuid.UUID, int] = {}
    tsq = func.plainto_tsquery("turkish", query)
    tsv = func.to_tsvector("turkish", func.coalesce(Segment.text, ""))
    fts_stmt = (
        select(Segment.id, func.ts_rank_cd(tsv, tsq).label("rank"))
        .where(
            and_(
                Segment.workspace_id == workspace_id,
                Segment.meeting_id.in_(allowed_ids),
                tsv.op("@@")(tsq),
            )
        )
        .order_by(text("rank DESC"))
        .limit(40)
    )
    if speaker:
        fts_stmt = fts_stmt.where(Segment.speaker_label.ilike(f"%{speaker}%"))
    for rank_idx, (seg_id, _score) in enumerate(db.execute(fts_stmt).all(), start=1):
        fts_ranks[seg_id] = rank_idx

    # Ayrıca Türkçe ek/parça kelime eşleşmesi için token bazlı destek
    q_tokens = [t for t in _tokenize_tr(query) if len(t) >= 3]
    seg_q = select(Segment).where(
        and_(
            Segment.workspace_id == workspace_id,
            Segment.meeting_id.in_(allowed_ids),
        )
    )
    if speaker:
        seg_q = seg_q.where(Segment.speaker_label.ilike(f"%{speaker}%"))
    all_segs = db.execute(seg_q).scalars().all()
    segs_by_id = {s.id: s for s in all_segs}

    # 3. Embedding benzerliği
    settings = get_settings()
    q_vec = compute_local_embedding(query, settings.embedding_dim)
    embs = (
        db.execute(
            select(Embedding).where(
                and_(
                    Embedding.workspace_id == workspace_id,
                    Embedding.meeting_id.in_(allowed_ids),
                    Embedding.model_name == settings.embedding_model,
                )
            )
        )
        .scalars()
        .all()
    )
    emb_scores: list[tuple[uuid.UUID, float]] = []
    seen_emb_seg_ids: set[uuid.UUID] = set()
    for e in embs:
        if e.segment_id not in segs_by_id:
            continue
        seen_emb_seg_ids.add(e.segment_id)
        sim = cosine_sim(q_vec, e.vector_json)
        if sim > 0.08:
            emb_scores.append((e.segment_id, sim))
    # Embedding henüz üretilmemiş segmentler için anlık vektör hesapla
    for s in all_segs:
        if s.id not in seen_emb_seg_ids:
            sim = cosine_sim(q_vec, compute_local_embedding(s.text, settings.embedding_dim))
            if sim > 0.08:
                emb_scores.append((s.id, sim))

    emb_scores.sort(key=lambda x: x[1], reverse=True)
    vec_ranks = {sid: idx for idx, (sid, _sim) in enumerate(emb_scores[:40], start=1)}

    # 4. Reciprocal Rank Fusion (k = 60)
    k = 60
    candidate_ids = set(fts_ranks.keys()) | set(vec_ranks.keys())
    scored: list[tuple[uuid.UUID, float, int]] = []
    for sid in candidate_ids:
        seg = segs_by_id.get(sid)
        if seg is None:
            continue
        seg_low = _tr_lower(seg.text)
        # Anlamsal/kelime örtüşmesi doğrulaması (alakasız gürültüyü ele)
        token_hits = sum(1 for t in q_tokens if t[:4] in seg_low or t in seg_low)
        if sid not in fts_ranks and token_hits == 0:
            # Sadece zayıf hash çarpışmasıysa atla
            sim_val = next((sv for s_i, sv in emb_scores if s_i == sid), 0.0)
            if sim_val < 0.25:
                continue
        rrf = 0.0
        if sid in fts_ranks:
            rrf += 1.0 / (k + fts_ranks[sid])
        if sid in vec_ranks:
            rrf += 1.0 / (k + vec_ranks[sid])
        rrf += 0.005 * token_hits
        scored.append((sid, rrf, token_hits))

    scored.sort(key=lambda x: x[1], reverse=True)

    results: list[dict[str, Any]] = []
    for sid, rrf_score, _hits in scored[:limit]:
        seg = segs_by_id[sid]
        mtg = meetings[seg.meeting_id]
        results.append(
            {
                "segment_id": str(seg.id),
                "meeting_id": str(mtg.id),
                "meeting_title": mtg.title,
                "meeting_date": mtg.created_at.isoformat(),
                "organization_id": str(mtg.organization_id) if mtg.organization_id else None,
                "project_id": str(mtg.project_id) if mtg.project_id else None,
                "speaker_label": seg.speaker_label,
                "start_ms": seg.start_ms,
                "end_ms": seg.end_ms,
                "quote": seg.text,
                "score": round(rrf_score, 5),
                "matched_via": (
                    "fts+embedding"
                    if (sid in fts_ranks and sid in vec_ranks)
                    else ("fts" if sid in fts_ranks else "embedding")
                ),
            }
        )
    return results


def answer_memory_query(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    accessible_meeting_ids: list[uuid.UUID],
    query: str,
    organization_id: Optional[uuid.UUID] = None,
    project_id: Optional[uuid.UUID] = None,
    speaker: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
) -> dict[str, Any]:
    """Kurumsal hafıza sohbet yanıtı — kanıtsız yanıtı ENGELLER!

    - 'İlk sipariş kaç adetti?' -> sayı + tıklanabilir alıntı
    - 'Bunu ne zaman değiştirdik?' -> karar sürümleri sıralı
    - Çelişki varsa iki kaynağı da gösterir (ör. 30 gün onaylı vs 45 gün teklif)
    - Bilgi yoksa -> 'Erişebildiğim kayıtlarda bulamadım'
    """
    low_q = _tr_lower(query)
    hits = hybrid_search_segments(
        db,
        workspace_id=workspace_id,
        accessible_meeting_ids=accessible_meeting_ids,
        query=query,
        organization_id=organization_id,
        project_id=project_id,
        speaker=speaker,
        date_from=date_from,
        date_to=date_to,
        include_hr=False,
        limit=8,
    )

    # Karar sürümü geçmişini kontrol et ("ne zaman değiştirdik", "sürüm", "karar", "teslim", "sipariş")
    version_timeline: list[dict[str, Any]] = []
    if accessible_meeting_ids:
        dec_q = select(Decision).where(
            and_(
                Decision.workspace_id == workspace_id,
                Decision.meeting_id.in_(accessible_meeting_ids),
            )
        )
        if organization_id:
            dec_q = dec_q.where(Decision.organization_id == organization_id)
        if project_id:
            dec_q = dec_q.where(Decision.project_id == project_id)
        decs = db.execute(dec_q.order_by(Decision.created_at.asc())).scalars().all()
        q_toks = [t for t in _tokenize_tr(query) if len(t) >= 3]
        for d in decs:
            d_low = _tr_lower(f"{d.title} {d.metric_value or ''} {d.topic_key or ''}")
            if any(t[:4] in d_low for t in q_toks) or any(w in low_q for w in ("değiştirdik", "sürüm", "karar")):
                vers = (
                    db.execute(
                        select(DecisionVersion)
                        .where(DecisionVersion.decision_id == d.id)
                        .order_by(DecisionVersion.version_num.asc())
                    )
                    .scalars()
                    .all()
                )
                for v in vers:
                    version_timeline.append(
                        {
                            "decision_id": str(d.id),
                            "title": d.title,
                            "version_num": v.version_num,
                            "what_decided": v.what_decided,
                            "created_at": v.created_at.isoformat(),
                            "source_segment_id": str(v.source_segment_id) if v.source_segment_id else None,
                            "source_quote": v.source_quote,
                        }
                    )

    # Çelişki denetimi: onaylı karar ile onaysız teklif aynı konuda farklı değer taşıyorsa ikisini de göster
    contradictions: list[dict[str, Any]] = []
    if accessible_meeting_ids:
        props = (
            db.execute(
                select(Proposal).where(
                    and_(
                        Proposal.workspace_id == workspace_id,
                        Proposal.meeting_id.in_(accessible_meeting_ids),
                        Proposal.kind == "proposal",
                        Proposal.status == "draft",
                    )
                )
            )
            .scalars()
            .all()
        )
        for p in props:
            meta = p.metadata_json or {}
            tkey = meta.get("topic_key")
            mval = meta.get("metric_value")
            if not tkey or not mval:
                continue
            p_low = _tr_lower(f"{p.text} {tkey} {mval}")
            if not any(t[:4] in p_low for t in _tokenize_tr(query) if len(t) >= 3):
                continue
            matching_dec = (
                db.execute(
                    select(Decision).where(
                        and_(
                            Decision.workspace_id == workspace_id,
                            Decision.meeting_id.in_(accessible_meeting_ids),
                            Decision.topic_key == tkey,
                            Decision.status == "active",
                        )
                    )
                )
                .scalars()
                .first()
            )
            if matching_dec and matching_dec.metric_value and matching_dec.metric_value != mval:
                contradictions.append(
                    {
                        "topic": tkey,
                        "approved_value": matching_dec.metric_value,
                        "approved_text": matching_dec.title,
                        "proposed_value": mval,
                        "proposed_text": p.text,
                    }
                )

    # Bilgi yoksa ASLA sayı veya yanıt uydurma!
    # Özel kontrol: soru bir konu/metrik soruyorsa (ör. "Garanti kaç yıl?") o anahtar kavram gerçekten eşleşmiş olmalı
    stopwords = {"kaç", "nedir", "nasıl", "kim", "ne", "zaman", "olan", "için", "bir", "bu", "ve", "ile", "mi", "mı", "mu", "mü", "ilk", "son", "bunu"}
    content_tokens = [t for t in _tokenize_tr(query) if len(t) >= 3 and t not in stopwords]
    grounded_hits = []
    for h in hits:
        q_low = _tr_lower(h["quote"])
        if not content_tokens or any(t[:4] in q_low or t in q_low for t in content_tokens):
            grounded_hits.append(h)

    if not grounded_hits and not version_timeline:
        return {
            "found": False,
            "answer": "Erişebildiğim kayıtlarda bulamadım.",
            "citations": [],
            "contradictions": [],
            "versions": [],
            "notice": "Yalnız erişim yetkiniz olan toplantı kayıtları arandı; İK mülakatları ve başkasına ait özel notlar hariç tutuldu.",
        }

    parts: list[str] = []
    if contradictions:
        for c in contradictions:
            parts.append(
                f"İki farklı kayıt bulundu: Onaylı karar '{c['approved_value']}' ({c['approved_text']}), "
                f"ancak sonraki görüşmede henüz onaylanmamış teklif '{c['proposed_value']}' ({c['proposed_text']}) geçiyor."
            )
    elif grounded_hits:
        top = grounded_hits[0]
        parts.append(f"Kayıtlarda şu ifade geçiyor: “{top['quote']}” ({top['meeting_title']}).")
        if len(grounded_hits) > 1:
            parts.append(f"Toplam {len(grounded_hits)} ilgili alıntı bulundu.")

    if version_timeline and any(w in low_q for w in ("değiştir", "sürüm", "ne zaman", "geçmiş")):
        v_summary = " → ".join(f"v{v['version_num']}: {v['what_decided']}" for v in version_timeline[:5])
        parts.append(f"Karar sürüm geçmişi: {v_summary}")

    return {
        "found": True,
        "answer": " ".join(parts),
        "citations": grounded_hits[:5],
        "contradictions": contradictions,
        "versions": version_timeline,
        "notice": "Yanıt yalnızca erişim yetkiniz bulunan kaynak alıntılarına dayanır.",
    }
