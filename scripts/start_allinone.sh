#!/usr/bin/env bash
# MindMeet AI • Hugging Face Spaces & Render Free Tek-Container Başlatıcısı
# 1. SPACE_HOST ortam değişkeninden APP_URL / ALLOWED_ORIGINS otomatik türetir.
# 2. Alembic migration (FORCE RLS dahil) çalıştırır.
# 3. İstenirse (ENABLE_DEMO_SEED=true) kurgusal Atlas Teknik örnek verisini tek sefer yükler.
# 4. Bağımsız arka plan worker'ı ve FastAPI (Web + API + WS + SSE) sunucusunu başlatır.
set -euo pipefail

PORT="${PORT:-7860}"

# Hugging Face Spaces veya Render Free dış URL'sinden APP_URL / ALLOWED_ORIGINS otomatik türet
if [[ -n "${RENDER_EXTERNAL_URL:-}" ]]; then
  export APP_URL="${APP_URL:-${RENDER_EXTERNAL_URL}}"
  export API_URL="${API_URL:-${RENDER_EXTERNAL_URL}}"
  export ALLOWED_ORIGINS="${ALLOWED_ORIGINS:-${RENDER_EXTERNAL_URL}}"
elif [[ -n "${SPACE_HOST:-}" ]]; then
  export APP_URL="${APP_URL:-https://${SPACE_HOST}}"
  export API_URL="${API_URL:-https://${SPACE_HOST}}"
  export ALLOWED_ORIGINS="${ALLOWED_ORIGINS:-https://${SPACE_HOST},https://huggingface.co}"
fi

# Neon'da tek URL verildiyse migrasyonlar için önce DATABASE_URL_UNPOOLED, yoksa DATABASE_URL kullan
if [[ -z "${DATABASE_ADMIN_URL:-}" ]]; then
  if [[ -n "${DATABASE_URL_UNPOOLED:-}" ]]; then
    export DATABASE_ADMIN_URL="${DATABASE_URL_UNPOOLED}"
  elif [[ -n "${DATABASE_URL:-}" ]]; then
    export DATABASE_ADMIN_URL="${DATABASE_URL}"
  fi
fi

# Veritabanı şema + FORCE RLS migrasyonu
echo "[MindMeet] Alembic migrasyonu çalıştırılıyor..."
(cd /app/services/api && alembic upgrade head)

# İsteğe bağlı izole demo verisi (yalnız ENABLE_DEMO_SEED=true ve APP_ENV!=production iken)
if [[ "${ENABLE_DEMO_SEED:-false}" == "true" && "${APP_ENV:-development}" != "production" ]]; then
  echo "[MindMeet] Örnek veri (Atlas Teknik) kontrol ediliyor..."
  python /app/scripts/seed_demo.py || true
fi

# Arka plan çalışanını başlat (FOR UPDATE SKIP LOCKED + zamanlayıcı + outbox)
echo "[MindMeet] Worker başlatılıyor..."
python /app/services/worker/main.py &
WORKER_PID=$!

cleanup() {
  echo "[MindMeet] Kapatılıyor..."
  kill "$WORKER_PID" 2>/dev/null || true
}
trap cleanup SIGTERM SIGINT

echo "[MindMeet] FastAPI + Web SPA port ${PORT} üzerinde başlatılıyor..."
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "$PORT" \
  --proxy-headers \
  --forwarded-allow-ips="*"
