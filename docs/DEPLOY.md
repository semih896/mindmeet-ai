# MindMeet AI • Linux VPS Üretim Canlıya Alma Kılavuzu (`DEPLOY.md`)

> Not: Gerçek alan adı ve VPS erişimi bu oturumda verilmediği için canlı yayın adımları bu belgede sıralanmıştır; üretim yapılandırması yerel olarak hazırlanmış ve doğrulanmıştır.

## 0. GitHub Student Developer Pack ile 0 TL Hızlı Kurulum (DigitalOcean + Ücretsiz Alan Adı)

GitHub Student Developer Pack ile **1+ yıl boyunca kuruş ödemeden** gerçek 7/24 üretim kurulumu yapabilirsiniz:

1. **Ücretsiz Alan Adı (1 yıl 0 TL):**
   - [education.github.com/pack](https://education.github.com/pack) içinden **Namecheap** (`.me` 1 yıl ücretsiz) veya **Name.com** (`.live`/`.software`/`.studio` ücretsiz) kuponuyla bir alan adı alın (örn. `mindmeet.ornek.me`).
2. **Ücretsiz Linux VPS (\$200 DigitalOcean Kredisi):**
   - Student Pack içinden **DigitalOcean \$200** kredisini etkinleştirin.
   - **Create → Droplets** seçin:
     - **Bölge:** Frankfurt (`FRA1` — Türkiye'ye en düşük gecikme)
     - **İşletim Sistemi:** `Ubuntu 24.04 (LTS) x64`
     - **Boyut:** Basic Regular **2 GB RAM / 1 vCPU (\$12/ay — krediyle 12+ ay 0 TL)** *(yerel CPU `faster-whisper` de çalıştıracaksanız **4 GB RAM / 2 vCPU — \$24/ay** seçin)*
     - **Kimlik Doğrulama:** SSH anahtarı ekleyin ve Droplet'ı oluşturun.
3. **DNS A Kaydı:**
   - Alan adı panelinde (Namecheap / Name.com → Advanced DNS) `A` kaydı ekleyin:
     - **Host:** `@` (veya `mindmeet`) · **Value:** `<DROPLET_IP_ADRESINIZ>` · **TTL:** Automatic
   - 2–5 dakika içinde DNS yönlenir (`ping mindmeet.ornek.me` ile doğrulayın).
4. **Tek Komutla Kurulum (SSH üzerinden):**
   ```bash
   ssh root@<DROPLET_IP_ADRESINIZ>
   git clone <GITHUB_REPO_ADRESINIZ> /opt/mindmeet
   cd /opt/mindmeet
   sudo bash scripts/deploy_vps.sh mindmeet.ornek.me
   ```
   Bu betik otomatik olarak Docker'ı kurar, UFW güvenlik duvarını yalnız `22/80/443` olarak kilitler, 2 GB swap açar, `.env` sırlarını üretir, `mindmeet_app` (`NOBYPASSRLS`) rolünü ve Alembic `FORCE RLS` migrasyonunu uygular, Caddy ile otomatik Let's Encrypt HTTPS (`ISRG Root X1`) sertifikası alır ve günlük PostgreSQL yedeğini `/etc/cron.daily/mindmeet-backup` içine ekler.

---

## 1. Sunucu ve DNS Ön Koşulları (Manuel Kurulum İçin)

- Ubuntu 24.04 LTS (en az 2 vCPU, 4 GB RAM, 40 GB disk — yerel CPU `faster-whisper` için 8 GB RAM önerilir).
- DNS `A` (ve varsa `AAAA`) kaydını sunucunun genel IP adresine yönlendirin:
  - Örnek: `mindmeet.alanadiniz.com -> <VPS_IP>`
- Güvenlik duvarında (UFW) **yalnız 22 (SSH), 80 (HTTP) ve 443 (HTTPS)** portlarını açın. PostgreSQL (`5432`), dosya alanı ve worker portlarını dışarıya ASLA açmayın:
  ```bash
  sudo ufw allow OpenSSH
  sudo ufw allow 80/tcp
  sudo ufw allow 443/tcp
  sudo ufw enable
  ```

## 2. Sıralı Kurulum Komutları

```bash
# 1. Docker Engine ve Compose v2 kurulumu
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER

# 2. Depoyu çekin
git clone <DEPO_URL> /opt/mindmeet
cd /opt/mindmeet

# 3. Güvenli sırları üretin ve üretim değerlerini düzenleyin
python3 scripts/gen_secrets.py
```

`.env` dosyasında üretim için zorunlu ayarları doğrulayın:
- `APP_ENV=production`
- `APP_DOMAIN=mindmeet.alanadiniz.com`
- `APP_URL=https://mindmeet.alanadiniz.com`
- `API_URL=https://mindmeet.alanadiniz.com`
- `ALLOWED_ORIGINS=https://mindmeet.alanadiniz.com`
- `SESSION_COOKIE_SECURE=true`
- `ENABLE_DEMO_SEED=false`
- `POSTGRES_ADMIN_PASSWORD=<güçlü-parola>`
- `POSTGRES_APP_PASSWORD=<güçlü-parola>`
- `STORAGE_MODE=s3` (veya kalıcı volume ile `local`) + S3 bilgileri
- İsteğe bağlı harici anahtarlar: `GEMINI_API_KEY`, `ALLOW_EXTERNAL_AI`, `SMTP_*`, `GOOGLE_CLIENT_*`, `MICROSOFT_CLIENT_*`, `VAPID_*`.

## 3. Veritabanı Rol Şifresi, Volume İzinleri ve Migration

```bash
# Üretim yığınını ayağa kaldır (yalnız 80/443 dışa açık, Mailpit kapalı)
docker compose -f infra/compose.yaml -f infra/compose.prod.yaml up -d --build

# mindmeet_app şifresini .env ile senkronla (NOBYPASSRLS doğrula)
docker compose -f infra/compose.yaml -f infra/compose.prod.yaml exec db \
  psql -U mindmeet_admin -d mindmeet -c \
  "ALTER ROLE mindmeet_app WITH PASSWORD '${POSTGRES_APP_PASSWORD}' NOSUPERUSER NOBYPASSRLS;"

# Migrasyon durumunu doğrula
docker compose -f infra/compose.yaml -f infra/compose.prod.yaml run --rm migrate
```

## 4. İlk Yönetici ve Sağlık Doğrulaması

```bash
# HTTPS (Caddy otomatik Let's Encrypt sertifikası) ve sağlık kontrolleri
curl -fsS https://mindmeet.alanadiniz.com/health/live
curl -fsS https://mindmeet.alanadiniz.com/health/ready
```
`/health/ready` yanıtında `db_ok: true`, `worker_last_seen`, `queue_queued`, `queue_dead_letter`, `queue_oldest_seconds` ve `storage_free_mb` izlenir.

İlk yönetici hesabını `https://mindmeet.alanadiniz.com/kayit` üzerinden oluşturun; ekip üyelerini **Ayarlar → Davet** üzerinden davet edin.

## 5. Gerçek Deneyap Kartın Bağlanacağı Kök URL

Deneyap Kart kurulumunda sunucu adresi olarak ters vekilin HTTPS kök adresini girin:
```
https://mindmeet.alanadiniz.com
```
Caddy, Let's Encrypt (ISRG Root X1) sertifikasını otomatik alır ve yeniler; karttaki `certs.h` içindeki `ISRG Root X1` kök sertifikası ile doğrudan doğrulanır (`setInsecure` kullanılmaz).

## 6. Sürüm Geri Alma (Rollback) Prosedürü

```bash
git checkout <onceki_stabil_etiket>
docker compose -f infra/compose.yaml -f infra/compose.prod.yaml up -d --build
# Gerekirse tek adım şema geri alımı (önce yedek alın!):
# docker compose exec api sh -c "cd /app/services/api && alembic downgrade -1"
```
