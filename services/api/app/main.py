"""MindMeet AI FastAPI ana uygulama giriş noktası."""
from __future__ import annotations

import logging
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import func, select, text

from app.config import get_settings
from app.database import db_session_scope
from app.models import Job, WorkerHeartbeat
from app.routers import auth, devices, intelligence, meetings, recordings, specialists

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("mindmeet.api")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="MindMeet AI API",
        version="1.0.0",
        description="MindMeet AI • Sınır Tanımazlar — Toplantıdan bir sonraki görüşmeye kurumsal hafıza ve Deneyap Masa Saati API'si",
        docs_url="/api/docs" if settings.app_env != "production" else None,
        openapi_url="/api/openapi.json",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token", "X-Workspace-Id", "Idempotency-Key", "If-Match", "Authorization"],
        expose_headers=["ETag", "X-Valid-Until", "X-Server-Time", "X-Request-Id"],
    )

    @app.middleware("http")
    async def request_id_and_security_headers(request: Request, call_next):
        req_id = request.headers.get("X-Request-Id") or uuid.uuid4().hex[:16]
        request.state.request_id = req_id
        try:
            response = await call_next(request)
        except Exception as exc:
            # Anonim hata kimliği; loglarda içerik/sır/e-posta gizlenir
            logger.exception("Unhandled error request_id=%s type=%s", req_id, type(exc).__name__)
            return JSONResponse(
                status_code=500,
                content={
                    "code": "INTERNAL_ERROR",
                    "message": "Beklenmeyen bir sunucu hatası oluştu. Lütfen tekrar deneyin.",
                    "error_id": req_id,
                },
            )
        response.headers["X-Request-Id"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        if settings.allow_hf_iframe:
            response.headers["Content-Security-Policy"] = "frame-ancestors 'self' https://huggingface.co https://*.hf.space"
        else:
            response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if request.url.path.startswith("/api/v1/"):
            response.headers.setdefault("Cache-Control", "private, no-store")
        return response

    @app.get("/health/live", tags=["health"])
    def health_live():
        return {"status": "ok", "service": "mindmeet-api", "time_utc": datetime.now(timezone.utc).isoformat()}

    @app.get("/health/ready", tags=["health"])
    def health_ready():
        now = datetime.now(timezone.utc)
        db_ok = False
        worker_last_seen = None
        oldest_queued_seconds = 0
        queued_count = 0
        dead_letter_count = 0
        try:
            with db_session_scope(system_scope="worker") as db:
                db.execute(text("SELECT 1"))
                db_ok = True
                hb = db.execute(select(WorkerHeartbeat).order_by(WorkerHeartbeat.last_seen_at.desc()).limit(1)).scalar_one_or_none()
                if hb:
                    worker_last_seen = hb.last_seen_at.isoformat()
                queued_count = db.execute(select(func.count(Job.id)).where(Job.status == "queued")).scalar() or 0
                dead_letter_count = db.execute(select(func.count(Job.id)).where(Job.status == "dead_letter")).scalar() or 0
                oldest = db.execute(select(func.min(Job.created_at)).where(Job.status == "queued")).scalar()
                if oldest:
                    oldest_queued_seconds = max(0, int((now - oldest).total_seconds()))
        except Exception as exc:
            return JSONResponse(
                status_code=503,
                content={"status": "degraded", "db_ok": False, "error_type": type(exc).__name__},
            )

        storage_dir = settings.resolved_storage_dir
        disk = shutil.disk_usage(storage_dir)
        free_mb = int(disk.free // (1024 * 1024))
        return {
            "status": "ready" if db_ok else "degraded",
            "db_ok": db_ok,
            "worker_last_seen": worker_last_seen,
            "queue_queued": queued_count,
            "queue_dead_letter": dead_letter_count,
            "queue_oldest_seconds": oldest_queued_seconds,
            "storage_free_mb": free_mb,
            "ai_provider": settings.ai_provider,
            "time_utc": now.isoformat(),
        }

    app.include_router(auth.router)
    app.include_router(meetings.router)
    app.include_router(devices.router)
    app.include_router(recordings.router)
    app.include_router(intelligence.router)
    app.include_router(specialists.router)

    # Tek-container bulut dağıtımları için (Hugging Face Spaces / Render) isteğe bağlı statik SPA sunumu
    if settings.serve_static_dir:
        static_root = Path(settings.serve_static_dir).resolve()
        index_html = static_root / "index.html"
        if index_html.exists():

            @app.get("/{full_path:path}", include_in_schema=False)
            def serve_spa(full_path: str):
                if full_path.startswith("api/") or full_path.startswith("health/"):
                    raise HTTPException(status_code=404, detail="Not Found")
                if full_path:
                    candidate = (static_root / full_path).resolve()
                    if str(candidate).startswith(str(static_root)) and candidate.is_file():
                        hdrs = {}
                        if full_path.startswith("assets/") or full_path.startswith("fonts/"):
                            hdrs["Cache-Control"] = "public, max-age=31536000, immutable"
                        elif full_path in ("sw.js", "manifest.webmanifest"):
                            hdrs["Cache-Control"] = "no-cache"
                        return FileResponse(candidate, headers=hdrs)
                return FileResponse(index_html, headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
