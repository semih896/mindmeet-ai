#!/usr/bin/env python3
"""MindMeet AI bağımsız arka plan çalışanı (worker) ve zamanlayıcısı.

PostgreSQL üzerinde FOR UPDATE SKIP LOCKED ile iş sahiplenir, lease/heartbeat yönetir,
transactional outbox'ı yayınlar ve sekmeden bağımsız 24 sa / 15 dk hazırlık yenilemesi yapar.
"""
from __future__ import annotations

import logging
import os
import signal
import socket
import sys
import time
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1] / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.config import get_settings  # noqa: E402
from app.services.worker_engine import process_one_job, process_outbox_and_scheduler  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("mindmeet.worker.main")

_running = True


def _handle_stop(signum, _frame):
    global _running
    logger.info("Worker durduruluyor (sinyal=%s)...", signum)
    _running = False


def main() -> int:
    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    settings = get_settings()
    worker_id = os.environ.get("WORKER_ID") or f"worker-{socket.gethostname()}-{os.getpid()}"
    logger.info("MindMeet Worker başlatıldı: id=%s poll=%ss", worker_id, settings.worker_poll_interval_seconds)

    once = "--once" in sys.argv
    while _running:
        try:
            sched_res = process_outbox_and_scheduler(worker_id=worker_id)
            if sched_res["published_outbox"] or sched_res["scheduled_prep"]:
                logger.info("Outbox/Zamanlayıcı: %s", sched_res)

            processed = 0
            while _running:
                res = process_one_job(worker_id=worker_id)
                if res is None:
                    break
                processed += 1
                logger.info("İş tamamlandı: %s", res)
                if once:
                    break
        except Exception as exc:
            logger.exception("Worker döngü hatası: %s", type(exc).__name__)

        if once:
            break
        time.sleep(settings.worker_poll_interval_seconds)

    logger.info("MindMeet Worker temiz biçimde kapandı.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
