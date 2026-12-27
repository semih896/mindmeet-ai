#!/usr/bin/env bash
# MindMeet AI • Tek Komut Linux VPS Üretim Kurulum Betiği (DigitalOcean / Ubuntu 24.04)
# Kullanım: sudo bash scripts/deploy_vps.sh mindmeet.alanadiniz.me
set -euo pipefail

DOMAIN="${1:-}"
if [[ -z "$DOMAIN" ]]; then
  read -rp "Alan adınızı girin (örn. mindmeet.ornek.me): " DOMAIN
fi
DOMAIN="$(echo "$DOMAIN" | tr '[:upper:]' '[:lower:]' | sed 's|^https\?://||; s|/.*$||')"
if [[ -z "$DOMAIN" || "$DOMAIN" != *.* ]]; then
  echo "HATA: Geçerli bir alan adı gerekli (örn. mindmeet.ornek.me)." >&2
  exit 1
fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "=== 1/6 Sistem paketleri, Docker ve güvenlik duvarı (yalnız 22, 80, 443) ==="
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
fi
systemctl enable --now docker

if command -v ufw >/dev/null 2>&1; then
  ufw allow OpenSSH
  ufw allow 80/tcp
  ufw allow 443/tcp
  ufw --force enable
fi

echo "=== 2/6 2 GB takas alanı (swap) kontrolü (2 GB RAM Droplet derleme güvenliği) ==="
if [[ ! -f /swapfile ]] && [[ "$(free -m | awk '/Mem:/ {print $2}')" -lt 3500 ]]; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "=== 3/6 Üretim .env ve kriptografik sırların üretimi ==="
chmod +x infra/init-app-role.sh
if [[ ! -f .env ]]; then
  python3 - "$DOMAIN" <<'PY'
import base64, pathlib, secrets, sys

domain = sys.argv[1]
admin_pass = secrets.token_urlsafe(24)
app_pass = secrets.token_urlsafe(24)
session_secret = secrets.token_urlsafe(48)
fernet_key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
device_pepper = secrets.token_urlsafe(32)

tpl = pathlib.Path(".env.example").read_text(encoding="utf-8")
lines = []
overrides = {
    "APP_ENV": "production",
    "APP_URL": f"https://{domain}",
    "API_URL": f"https://{domain}",
    "ALLOWED_ORIGINS": f"https://{domain}",
    "SESSION_SECRET": session_secret,
    "TOKEN_ENCRYPTION_KEY": fernet_key,
    "SESSION_COOKIE_SECURE": "true",
    "ENABLE_DEMO_SEED": "false",
    "DATABASE_URL": f"postgresql+psycopg://mindmeet_app:{app_pass}@db:5432/mindmeet",
    "DATABASE_ADMIN_URL": f"postgresql+psycopg://mindmeet_admin:{admin_pass}@db:5432/mindmeet",
    "STORAGE_MODE": "local",
    "STORAGE_LOCAL_DIR": "/var/lib/mindmeet/storage",
    "DEVICE_TOKEN_PEPPER": device_pepper,
    "SMTP_HOST": "",
}
seen = set()
for ln in tpl.splitlines():
    if "=" in ln and not ln.lstrip().startswith("#"):
        k = ln.split("=", 1)[0].strip()
        if k in overrides:
            lines.append(f"{k}={overrides[k]}")
            seen.add(k)
            continue
    lines.append(ln)

lines.extend([
    "",
    "# --- Docker Compose Üretim Değişkenleri ---",
    f"APP_DOMAIN={domain}",
    "POSTGRES_ADMIN_USER=mindmeet_admin",
    f"POSTGRES_ADMIN_PASSWORD={admin_pass}",
    f"POSTGRES_APP_PASSWORD={app_pass}",
])
pathlib.Path(".env").write_text("\n".join(lines) + "\n", encoding="utf-8")
print(".env üretim yapılandırmasıyla oluşturuldu (sırlar ekrana yazdırılmadı).")
PY
  chmod 600 .env
else
  echo ".env zaten mevcut; mevcut sırlar korundu."
fi

echo "=== 4/6 Docker üretim imajlarını derle ve başlat (Caddy otomatik HTTPS) ==="
docker compose -f infra/compose.yaml -f infra/compose.prod.yaml up -d --build

echo "=== 5/6 Sağlık kontrolü bekleniyor ==="
for i in $(seq 1 30); do
  if curl -fsS "https://${DOMAIN}/health/ready" >/dev/null 2>&1; then
    echo "HAZIR! https://${DOMAIN}/health/ready yanıt verdi."
    break
  fi
  sleep 3
done

echo "=== 6/6 Günlük PostgreSQL yedeği (cron) ==="
mkdir -p /var/backups/mindmeet
cat >/etc/cron.daily/mindmeet-backup <<CRON
#!/usr/bin/env bash
set -euo pipefail
STAMP=\$(date -u +%Y%m%dT%H%M%SZ)
cd "${ROOT_DIR}"
docker compose -f infra/compose.yaml -f infra/compose.prod.yaml exec -T db \
  pg_dump -U mindmeet_admin -Fc mindmeet > "/var/backups/mindmeet/db_\${STAMP}.dump"
find /var/backups/mindmeet -type f -mtime +30 -delete
CRON
chmod +x /etc/cron.daily/mindmeet-backup

echo ""
echo "=========================================================="
echo "MindMeet AI CANLI: https://${DOMAIN}"
echo "İlk yönetici kaydı: https://${DOMAIN}/kayit"
echo "Deneyap Kart Sunucu URL: https://${DOMAIN}"
echo "=========================================================="
