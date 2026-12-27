#!/usr/bin/env python3
"""MindMeet AI geliştirme ortamı örnek veri yükleyici (yalnız development / ENABLE_DEMO_SEED=true).

Kurgusal Sınır Tanımazlar çalışma alanı, Atlas Teknik iki görüşme senaryosu (ornekler/*.srt),
yaklaşan 15 dk toplantısı, masa saati kaydı, teklif karşılaştırması ve İK kaydını oluşturur.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "services" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from sqlalchemy import and_, select  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.database import db_session_scope  # noqa: E402
from app.models import (  # noqa: E402
    AgendaItem,
    AnalysisRun,
    Attendee,
    Comparison,
    Criterion,
    Decision,
    DecisionVersion,
    Device,
    DeviceReceipt,
    Evidence,
    InterviewReview,
    Meeting,
    Membership,
    Notification,
    NotificationPreference,
    Occurrence,
    Organization,
    Preference,
    Project,
    Proposal,
    Question,
    Segment,
    Task,
    User,
    Workspace,
)
from app.security import generate_token, hash_device_token, hash_password  # noqa: E402
from app.services.ai_service import generate_prep_brief  # noqa: E402
from app.services.memory_service import upsert_segment_embedding  # noqa: E402
from app.services.stt_service import parse_srt_vtt_txt  # noqa: E402
from app.services.worker_engine import enqueue_job, process_one_job  # noqa: E402


def seed_demo() -> int:
    settings = get_settings()
    if settings.app_env == "production" or not settings.enable_demo_seed:
        print("HATA: Örnek veri yükleyici yalnızca geliştirme ortamında (ENABLE_DEMO_SEED=true) çalışır.")
        return 1

    now = datetime.now(timezone.utc)
    tz_tr = ZoneInfo("Europe/Istanbul")

    with db_session_scope(system_scope="admin_bootstrap") as db:
        existing_ws = db.execute(select(Workspace).where(Workspace.slug == "sinir-tanimazlar-demo")).scalar_one_or_none()
        if existing_ws is not None:
            print(f"Örnek çalışma alanı zaten yüklü: {existing_ws.name} ({existing_ws.id})")
            return 0

        # 1. Kurgusal kullanıcılar (Sınır Tanımazlar ekibi)
        selin = db.execute(select(User).where(User.email == "selin.yilmaz@sinirtanimazlar.example")).scalar_one_or_none()
        if selin is None:
            selin = User(
                email="selin.yilmaz@sinirtanimazlar.example",
                full_name="Selin Yılmaz",
                password_hash=hash_password("MindMeetDemo2026!"),
                is_verified=True,
                onboarding_completed=True,
            )
            db.add(selin)

        kerem = db.execute(select(User).where(User.email == "kerem.demir@sinirtanimazlar.example")).scalar_one_or_none()
        if kerem is None:
            kerem = User(
                email="kerem.demir@sinirtanimazlar.example",
                full_name="Kerem Demir",
                password_hash=hash_password("MindMeetDemo2026!"),
                is_verified=True,
                onboarding_completed=True,
            )
            db.add(kerem)
        db.flush()

        # 2. İzole örnek çalışma alanı (gerçek e-posta ve fiziksel cihaz çıkışı kapalı)
        ws = Workspace(
            name="Sınır Tanımazlar • Örnek Alan",
            slug="sinir-tanimazlar-demo",
            kind="team",
            is_demo=True,
            default_timezone="Europe/Istanbul",
            hourly_cost_rate=Decimal("1250.00"),
            hourly_cost_currency="TRY",
            created_by=selin.id,
        )
        db.add(ws)
        db.flush()

        db.add(Membership(workspace_id=ws.id, user_id=selin.id, role="owner", is_hr_authorized=True))
        db.add(Membership(workspace_id=ws.id, user_id=kerem.id, role="editor", is_hr_authorized=False))
        db.add(Preference(workspace_id=ws.id, user_id=selin.id, view_profile="manager", opt_in_ranking=True))
        db.add(Preference(workspace_id=ws.id, user_id=kerem.id, view_profile="member"))
        db.add(NotificationPreference(workspace_id=ws.id, user_id=selin.id))
        db.add(NotificationPreference(workspace_id=ws.id, user_id=kerem.id))

        # 3. Kurgusal kurumlar ve proje (Atlas Teknik)
        atlas_org = Organization(
            workspace_id=ws.id,
            name="Atlas Teknik",
            domain="atlasteknik.example",
            notes="Kurgusal tedarik ortağı. İlk sipariş 500 adet onaylandı.",
            follow_up_date=now + timedelta(days=2),
            latest_proposal_summary="Revize teklifte teslim süresi 45 gün önerildi (henüz onay yok).",
        )
        nova_org = Organization(
            workspace_id=ws.id,
            name="Kuzey Komponent",
            domain="kuzeykomponent.example",
            notes="Alternatif tedarikçi adayı.",
        )
        db.add_all([atlas_org, nova_org])
        db.flush()

        atlas_proj = Project(
            workspace_id=ws.id,
            organization_id=atlas_org.id,
            name="Tedarik ve İlk Seri Üretim",
            description="500 adetlik ilk sipariş ve teslimat koşulları.",
        )
        db.add(atlas_proj)
        db.flush()

        # 4. İlk görüşme (ornekler/01-ilk-gorusme.srt) — 14 gün önce, kararlar ONAYLANMIŞ
        m1_start = (now - timedelta(days=14)).replace(second=0, microsecond=0)
        m1 = Meeting(
            workspace_id=ws.id,
            organization_id=atlas_org.id,
            project_id=atlas_proj.id,
            title="Atlas Teknik · İlk Tedarik Görüşmesi",
            lcd_alias="Atlas Ilk",
            meeting_type="tedarik",
            location_type="online",
            meeting_url="https://meet.google.com/abc-defg-hij",
            description="İlk sipariş adedi ve teslim süresinin netleştirilmesi.",
            tags=["tedarik", "atlas-teknik"],
            timezone="Europe/Istanbul",
            local_start=m1_start.astimezone(tz_tr).strftime("%Y-%m-%dT%H:%M:%S"),
            duration_minutes=30,
            status="ended",
            created_by=selin.id,
        )
        db.add(m1)
        db.flush()
        o1 = Occurrence(
            workspace_id=ws.id,
            meeting_id=m1.id,
            start_at=m1_start,
            end_at=m1_start + timedelta(minutes=30),
            timezone="Europe/Istanbul",
            local_start=m1.local_start,
            status="ended",
            started_at=m1_start,
            ended_at=m1_start + timedelta(minutes=30),
        )
        db.add(o1)
        db.flush()

        srt1 = (ROOT / "ornekler" / "01-ilk-gorusme.srt").read_bytes()
        segs1 = []
        for p in parse_srt_vtt_txt(".srt", srt1):
            s = Segment(
                workspace_id=ws.id,
                meeting_id=m1.id,
                occurrence_id=o1.id,
                seq=p.seq,
                speaker_label="Konuşmacı 1",
                start_ms=p.start_ms,
                end_ms=p.end_ms,
                text=p.text,
            )
            db.add(s)
            db.flush()
            upsert_segment_embedding(db, m1, s)
            segs1.append(s)

        # İlk görüşme kararlarını onayla (500 adet, 30 gün) + açık nakliye sorusu
        d_qty = Decision(
            workspace_id=ws.id,
            organization_id=atlas_org.id,
            project_id=atlas_proj.id,
            meeting_id=m1.id,
            occurrence_id=o1.id,
            title="İlk siparişi 500 adet olarak onayladık.",
            topic_key="siparis_miktari",
            metric_value="500 adet",
            current_version=1,
            owner_id=selin.id,
            approver_id=selin.id,
            review_date=now + timedelta(days=16),
            expected_impact="İlk parti üretim planının başlaması",
        )
        d_del = Decision(
            workspace_id=ws.id,
            organization_id=atlas_org.id,
            project_id=atlas_proj.id,
            meeting_id=m1.id,
            occurrence_id=o1.id,
            title="Teslim süresi 30 gün olacak.",
            topic_key="teslim_suresi",
            metric_value="30 gün",
            current_version=1,
            owner_id=selin.id,
            approver_id=selin.id,
            review_date=now + timedelta(days=16),
            expected_impact="Proje takvimine uyum",
        )
        db.add_all([d_qty, d_del])
        db.flush()
        db.add(
            DecisionVersion(
                workspace_id=ws.id,
                decision_id=d_qty.id,
                version_num=1,
                what_decided="İlk siparişi 500 adet olarak onayladık.",
                why_decided="İlk parti talep tahmini doğrulandı.",
                owner_id=selin.id,
                approver_id=selin.id,
                source_segment_id=segs1[0].id,
                source_quote=segs1[0].text,
            )
        )
        db.add(
            DecisionVersion(
                workspace_id=ws.id,
                decision_id=d_del.id,
                version_num=1,
                what_decided="Teslim süresi 30 gün olacak.",
                why_decided="Lansman tarihine yetişmek için 30 gün şartı konuldu.",
                owner_id=selin.id,
                approver_id=selin.id,
                source_segment_id=segs1[1].id,
                source_quote=segs1[1].text,
            )
        )
        db.add(
            Question(
                workspace_id=ws.id,
                organization_id=atlas_org.id,
                project_id=atlas_proj.id,
                meeting_id=m1.id,
                occurrence_id=o1.id,
                text="Nakliye fiyata dahil mi?",
                status="open",
                ask_count=2,
                first_asked_at=m1_start,
                source_segment_id=segs1[2].id,
                source_quote=segs1[2].text,
                created_by=selin.id,
            )
        )

        # 5. İkinci görüşme (ornekler/02-revize-teklif.srt) — 3 gün önce, 45 gün TEKLİF (taslak), Selin görevi TARİHSİZ taslak
        m2_start = (now - timedelta(days=3)).replace(second=0, microsecond=0)
        m2 = Meeting(
            workspace_id=ws.id,
            organization_id=atlas_org.id,
            project_id=atlas_proj.id,
            title="Atlas Teknik · Revize Teklif Görüşmesi",
            lcd_alias="Atlas Revize",
            meeting_type="tedarik",
            location_type="online",
            description="Teslim süresi revizyon teklifi değerlendirmesi.",
            tags=["tedarik", "teklif"],
            timezone="Europe/Istanbul",
            local_start=m2_start.astimezone(tz_tr).strftime("%Y-%m-%dT%H:%M:%S"),
            duration_minutes=30,
            status="ended",
            created_by=selin.id,
        )
        db.add(m2)
        db.flush()
        o2 = Occurrence(
            workspace_id=ws.id,
            meeting_id=m2.id,
            start_at=m2_start,
            end_at=m2_start + timedelta(minutes=30),
            timezone="Europe/Istanbul",
            local_start=m2.local_start,
            status="ended",
        )
        db.add(o2)
        db.flush()

        srt2 = (ROOT / "ornekler" / "02-revize-teklif.srt").read_bytes()
        for p in parse_srt_vtt_txt(".srt", srt2):
            s = Segment(
                workspace_id=ws.id,
                meeting_id=m2.id,
                occurrence_id=o2.id,
                seq=p.seq,
                speaker_label="Konuşmacı 1",
                start_ms=p.start_ms,
                end_ms=p.end_ms,
                text=p.text,
            )
            db.add(s)
            db.flush()
            upsert_segment_embedding(db, m2, s)

        run2 = AnalysisRun(
            workspace_id=ws.id,
            meeting_id=m2.id,
            occurrence_id=o2.id,
            provider="local_extractor",
            model_name="turkish-rule-v1",
            status="queued",
            created_by=selin.id,
        )
        db.add(run2)
        db.flush()
        j2 = enqueue_job(
            db,
            workspace_id=ws.id,
            job_type="analysis_run",
            payload={"analysis_run_id": str(run2.id), "meeting_id": str(m2.id)},
            dedup_key=f"demo-seed-m2-{m2.id}",
            created_by=selin.id,
        )
        run2.job_id = j2.id

        # 6. Bugünkü toplantılar (MindMeet_Tasarim.pdf Sayfa 1 ile uyumlu!)
        m3_start = (now + timedelta(minutes=15)).replace(second=0, microsecond=0)
        m3 = Meeting(
            workspace_id=ws.id,
            organization_id=atlas_org.id,
            project_id=atlas_proj.id,
            title="Atlas Teknik · Tedarik görüşmesi",
            lcd_alias="Tedarik",
            meeting_type="tedarik",
            location_type="online",
            meeting_url="https://meet.google.com/atlas-tedarik-demo",
            description="Teslim süresi farkını ve nakliye koşullarını netleştirme.",
            tags=["tedarik", "atlas-teknik"],
            timezone="Europe/Istanbul",
            local_start=m3_start.astimezone(tz_tr).strftime("%Y-%m-%dT%H:%M:%S"),
            duration_minutes=30,
            status="scheduled",
            created_by=selin.id,
        )
        db.add(m3)
        db.flush()
        o3 = Occurrence(
            workspace_id=ws.id,
            meeting_id=m3.id,
            start_at=m3_start,
            end_at=m3_start + timedelta(minutes=30),
            timezone="Europe/Istanbul",
            local_start=m3.local_start,
            status="scheduled",
        )
        db.add(o3)
        for nm in ("Selin Yılmaz", "Kerem Demir", "Mert Kaya (Atlas Teknik)", "Deniz Aydın (Atlas Teknik)"):
            db.add(Attendee(workspace_id=ws.id, meeting_id=m3.id, display_name=nm, is_external="Atlas" in nm))
        db.add(AgendaItem(workspace_id=ws.id, meeting_id=m3.id, occurrence_id=o3.id, title="Teslim süresi neden 45 güne çıkıyor?", duration_minutes=10, owner_user_id=selin.id, sort_order=0, created_by=selin.id))
        db.add(AgendaItem(workspace_id=ws.id, meeting_id=m3.id, occurrence_id=o3.id, title="Nakliye bedeli fiyata dahil mi?", duration_minutes=10, owner_user_id=kerem.id, sort_order=1, created_by=selin.id))

        # Günün diğer iki toplantısı
        m4_start = (now + timedelta(hours=3, minutes=30)).replace(second=0, microsecond=0)
        m4 = Meeting(
            workspace_id=ws.id,
            title="Yazılım ekibi · Haftalık plan",
            lcd_alias="Haftalik",
            meeting_type="haftalik",
            location_type="physical",
            room_name="Toplantı odası 2",
            description="Haftalık sprint hedefleri ve entegrasyon testi.",
            timezone="Europe/Istanbul",
            local_start=m4_start.astimezone(tz_tr).strftime("%Y-%m-%dT%H:%M:%S"),
            duration_minutes=45,
            status="scheduled",
            created_by=selin.id,
        )
        db.add(m4)
        db.flush()
        db.add(Occurrence(workspace_id=ws.id, meeting_id=m4.id, start_at=m4_start, end_at=m4_start + timedelta(minutes=45), timezone="Europe/Istanbul", local_start=m4.local_start))
        db.add(AgendaItem(workspace_id=ws.id, meeting_id=m4.id, title="Test planını ekiple paylaş", duration_minutes=15, created_by=selin.id))

        m5_start = (now + timedelta(hours=6)).replace(second=0, microsecond=0)
        m5 = Meeting(
            workspace_id=ws.id,
            title="Ürün tasarımı · Prototip inceleme",
            lcd_alias="Prototip",
            meeting_type="genel",
            location_type="online",
            description="",
            timezone="Europe/Istanbul",
            local_start=m5_start.astimezone(tz_tr).strftime("%Y-%m-%dT%H:%M:%S"),
            duration_minutes=30,
            status="scheduled",
            created_by=selin.id,
        )
        db.add(m5)
        db.flush()
        db.add(Occurrence(workspace_id=ws.id, meeting_id=m5.id, start_at=m5_start, end_at=m5_start + timedelta(minutes=30), timezone="Europe/Istanbul", local_start=m5.local_start))

        # 7. Takip görevleri (MindMeet_Tasarim.pdf ile uyumlu)
        db.add_all([
            Task(workspace_id=ws.id, organization_id=atlas_org.id, project_id=atlas_proj.id, meeting_id=m3.id, title="Nakliye bedelini sor", owner_id=selin.id, due_at=m3_start, priority="high", status="todo", created_by=selin.id),
            Task(workspace_id=ws.id, meeting_id=m4.id, title="Test planını ekiple paylaş", owner_id=kerem.id, due_at=m4_start, priority="medium", status="todo", created_by=selin.id),
            Task(workspace_id=ws.id, meeting_id=m5.id, title="LCD bağlantısını doğrula", owner_id=selin.id, due_at=m5_start, priority="medium", status="in_progress", created_by=selin.id),
        ])

        # 8. Örnek Deneyap Kart cihazı ve makbuz geçmişi
        dev = Device(
            workspace_id=ws.id,
            owner_user_id=selin.id,
            name="Çalışma masası",
            token_hash=hash_device_token(generate_token(32)),
            shared_scope="workspace",
            lcd_show_alias=True,
            quiet_hours=[{"start": "22:00", "end": "07:00"}],
            firmware_version="MindMeetClock-1.0.0-dydk",
            rssi=-58,
            clock_valid=True,
            lcd_present=True,
            last_seen_at=now - timedelta(seconds=15),
            last_schedule_delivered_at=now - timedelta(seconds=20),
            last_applied_revision=42,
            schedule_revision=42,
        )
        db.add(dev)
        db.flush()
        db.add_all([
            DeviceReceipt(workspace_id=ws.id, device_id=dev.id, event_id="demo_evt_1", occurrence_id=str(o3.id), alert_id="a15", revision=42, kind="received", device_at=int((now - timedelta(seconds=20)).timestamp())),
            DeviceReceipt(workspace_id=ws.id, device_id=dev.id, event_id="demo_evt_2", occurrence_id=str(o3.id), alert_id="a05", revision=42, kind="played", device_at=int((now - timedelta(seconds=10)).timestamp())),
        ])

        # 9. Örnek tedarikçi karşılaştırması (tarihli kurlu)
        comp = Comparison(
            workspace_id=ws.id,
            organization_id=atlas_org.id,
            title="İlk Parti Üretim Tedarikçi Karşılaştırması",
            category="supplier",
            base_currency="TRY",
            fx_rates={"USD": {"rate": 35.5, "date": "2026-12-26"}},
            options=[
                {"id": "atlas", "name": "Atlas Teknik"},
                {"id": "kuzey", "name": "Kuzey Komponent"},
            ],
            created_by=selin.id,
        )
        db.add(comp)
        db.flush()
        db.add_all([
            Criterion(
                workspace_id=ws.id,
                comparison_id=comp.id,
                name="Birim Fiyat (500 adet)",
                metric_type="price",
                unit="TRY",
                direction="lower_better",
                min_val=Decimal("200"),
                max_val=Decimal("600"),
                weight=Decimal("40"),
                is_critical=True,
                options_values={
                    "atlas": {"value": 340, "currency": "TRY", "source_quote": "İlk teklif 340 TL/adet"},
                    "kuzey": {"value": 11, "currency": "USD", "source_quote": "Kuzey teklifi 11 USD/adet"},
                },
            ),
            Criterion(
                workspace_id=ws.id,
                comparison_id=comp.id,
                name="Teslim Süresi",
                metric_type="delivery_days",
                unit="gün",
                direction="lower_better",
                min_val=Decimal("15"),
                max_val=Decimal("60"),
                weight=Decimal("35"),
                is_critical=True,
                options_values={
                    "atlas": {"value": 30, "source_quote": "Teslim süresi 30 gün olacak."},
                    "kuzey": {"value": 42, "source_quote": "42 gün teslim önerisi"},
                },
            ),
            Criterion(
                workspace_id=ws.id,
                comparison_id=comp.id,
                name="Garanti Süresi",
                metric_type="warranty_months",
                unit="ay",
                direction="higher_better",
                min_val=Decimal("6"),
                max_val=Decimal("36"),
                weight=Decimal("25"),
                is_critical=False,
                options_values={
                    "atlas": {"value": 24, "source_quote": "24 ay parça garantisi"},
                    "kuzey": {"value": 18, "source_quote": "18 ay standart garanti"},
                },
            ),
        ])

        # 10. İzole İK mülakat örneği (yalnız İK yetkili Selin görebilir; Kerem ve genel arama göremez!)
        db.add(
            InterviewReview(
                workspace_id=ws.id,
                candidate_label="Aday #A-14 (Gömülü Yazılım)",
                role_title="Gömülü Sistem Mühendisi",
                role_requirements=[{"requirement": "ESP32 / FreeRTOS tecrübesi", "met_evidence": True}, {"requirement": "I²C sürücü hata ayıklama", "met_evidence": True}],
                stated_experiences=[{"topic": "FreeRTOS görev ayrımı", "quote": "Ağ işlerini ayrı çekirdekte çalıştırıp sensör döngüsünü millis() ile yönettim."}],
                unasked_topics=["OTA sertifika yenileme stratejisi"],
                technical_followups=["NVS aşınma önleme ve güç kesintisi dayanıklılığı nasıl kurgulanır?"],
                interviewer_notes="İnsan değerlendirmesi: Donanım protokolü açıklamaları netti.",
                created_by=selin.id,
            )
        )

        # 11. Örnek bildirimler
        db.add(
            Notification(
                workspace_id=ws.id,
                user_id=selin.id,
                dedup_key="demo:prep:m3",
                channel="in_app",
                title="Atlas Teknik hazırlığı hazır",
                body="Onaylı 30 gün kararı ile 45 gün teklif farkı brifinge eklendi.",
                entity_type="meeting",
                entity_id=m3.id,
                delivery_status="sent",
            )
        )

    # İkinci görüşme analiz işini yürüt ve üçüncü görüşmenin brifingini oluştur
    process_one_job(worker_id="demo-seeder")
    with db_session_scope(system_scope="admin_bootstrap") as db:
        ws = db.execute(select(Workspace).where(Workspace.slug == "sinir-tanimazlar-demo")).scalar_one()
        m3 = db.execute(select(Meeting).where(and_(Meeting.workspace_id == ws.id, Meeting.title == "Atlas Teknik · Tedarik görüşmesi"))).scalar_one()
        o3 = db.execute(select(Occurrence).where(Occurrence.meeting_id == m3.id)).scalar_one()
        all_ws_mtgs = list(db.execute(select(Meeting.id).where(and_(Meeting.workspace_id == ws.id, Meeting.is_hr_interview.is_(False)))).scalars().all())
        o3.prep_brief = generate_prep_brief(db, meeting=m3, occurrence=o3, accessible_meeting_ids=all_ws_mtgs)
        o3.prep_generated_at = now

    print("Örnek veri başarıyla yüklendi: Sınır Tanımazlar • Örnek Alan (Atlas Teknik tam senaryosu hazır).")
    return 0


if __name__ == "__main__":
    raise SystemExit(seed_demo())
