# MindMeet AI • 0 TL / Kredi Kartsız Yayın Kılavuzu (Hugging Face Spaces + Neon Free)

Bu kılavuz **alan adı almadan, kredi kartı girmeden ve GitHub Student Pack kredini harcamadan** MindMeet AI'ı kalıcı bir HTTPS adresinde (`https://<kullanici>-mindmeet-ai.hf.space`) çalıştırmanı sağlar.

- **Barındırma:** Hugging Face Spaces — Docker (2 vCPU, **16 GB RAM**, 48 saat boşta kalana dek uyumaz, otomatik HTTPS)
- **Veritabanı:** Neon Free — PostgreSQL 17 (0.5 GB, `FORCE ROW LEVEL SECURITY` destekli, kredi kartsız)
- **Tek Container:** [Dockerfile.free](file:///c:/Users/Lenovo/Desktop/MindMeet_AI/infra/Dockerfile.free) içinde `Web SPA/PWA + FastAPI (REST/WS/SSE) + Arka Plan Worker` tek port (`7860`) üzerinden aynı kökten çalışır.

---

## Adım 1 — Neon Ücretsiz PostgreSQL Oluştur (2 Dakika)

1. [neon.tech](https://neon.tech) üzerinden ücretsiz hesap aç (GitHub hesabınla tek tıkla giriş yapabilirsin; kredi kartı istemez).
2. **Create Project** → İsim: `mindmeet`, Bölge: `Europe (Frankfurt)` → **Create**.
3. Açılan bağlantı dizesini kopyala ve başındaki `postgresql://` kısmını **`postgresql+psycopg://`** yap:
   ```text
   postgresql+psycopg://neondb_owner:<SIFRE>@ep-xxxx.eu-central-1.aws.neon.tech/neondb?sslmode=require
   ```
   Bu değer **`DATABASE_ADMIN_URL`** olarak kullanılacak.
4. *(Önerilen — En yüksek RLS güvenliği)* Neon **SQL Editor** ekranında aşağıdakini çalıştırıp ayrı `mindmeet_app` (`NOBYPASSRLS`) rolünü aç (`<GUCLU_APP_SIFRE>` yerine kendi şifreni yaz):
   ```sql
   CREATE ROLE mindmeet_app LOGIN PASSWORD '<GUCLU_APP_SIFRE>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
   GRANT CONNECT ON DATABASE neondb TO mindmeet_app;
   GRANT USAGE ON SCHEMA public TO mindmeet_app;
   ALTER DEFAULT PRIVILEGES FOR ROLE neondb_owner IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO mindmeet_app;
   ALTER DEFAULT PRIVILEGES FOR ROLE neondb_owner IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO mindmeet_app;
   ```
   Ardından `DATABASE_URL` için aynı adreste kullanıcı/şifreyi `mindmeet_app:<GUCLU_APP_SIFRE>` olarak kullan:
   ```text
   postgresql+psycopg://mindmeet_app:<GUCLU_APP_SIFRE>@ep-xxxx.eu-central-1.aws.neon.tech/neondb?sslmode=require
   ```
   *(Not: Tek kullanıcıyla hızlı başlamak istersen `DATABASE_URL` ve `DATABASE_ADMIN_URL` alanlarına aynı `neondb_owner` URL'sini de verebilirsin; Neon'da `neondb_owner` süper kullanıcı değildir ve `FORCE ROW LEVEL SECURITY` tablo sahibine de uygulanır.)*

---

## Adım 2 — Güvenli Sırları Bilgisayarında Üret (10 Saniye)

Bilgisayarında tek komutla 3 kriptografik sır üret:
```bash
python -c "import base64, secrets; print('SESSION_SECRET=' + secrets.token_urlsafe(48)); print('TOKEN_ENCRYPTION_KEY=' + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()); print('DEVICE_TOKEN_PEPPER=' + secrets.token_urlsafe(32))"
```

---

## Adım 3 — Hugging Face Space Oluştur ve Yükle (3 Dakika)

1. [huggingface.co/new-space](https://huggingface.co/new-space) sayfasını aç:
   - **Space name:** `mindmeet-ai`
   - **SDK:** **Docker** → **Blank**
   - **Hardware:** **CPU basic · 2 vCPU · 16 GB · FREE**
   - **Visibility:** Public veya Private
   - **Create Space** tıkla.
2. Oluşan Space'te **Settings → Variables and secrets → New secret** bölümüne şu **6 sırrı (Secret)** ekle:

| Secret Adı | Değer |
|---|---|
| `DATABASE_URL` | `postgresql+psycopg://mindmeet_app:...@ep-xxx.neon.tech/neondb?sslmode=require` |
| `DATABASE_ADMIN_URL` | `postgresql+psycopg://neondb_owner:...@ep-xxx.neon.tech/neondb?sslmode=require` |
| `SESSION_SECRET` | Adım 2'de ürettiğin değer |
| `TOKEN_ENCRYPTION_KEY` | Adım 2'de ürettiğin Fernet anahtarı |
| `DEVICE_TOKEN_PEPPER` | Adım 2'de ürettiğin değer |
| `SESSION_COOKIE_SECURE` | `true` |

İsteğe bağlı **Variables (Variable)** ayarları:
- `APP_ENV`: Gerçek kullanım için `production` (`ENABLE_DEMO_SEED=false`); **“Örneği dene (Atlas Teknik)”** düğmesinin de açık olmasını istediğin bir sunum/demo kurulumu yapıyorsan `APP_ENV=development` ve `ENABLE_DEMO_SEED=true` verebilirsin.
- `AI_PROVIDER`: Varsayılan `local_extractor` (anahtar gerektirmez). Gemini API anahtarın varsa `AI_PROVIDER=gemini`, `ALLOW_EXTERNAL_AI=true` ve Secret olarak `GEMINI_API_KEY` ekleyebilirsin.

3. Proje dosyalarını Space deposuna gönder:
   Hugging Face Space kökü `Dockerfile` ve YAML başlıklı `README.md` arar. Hazır dosyaları kopyalayıp push etmek için:
   ```bash
   # Proje klasöründe:
   cp infra/Dockerfile.free Dockerfile
   cp infra/hf-space-README.md README.md

   git init
   git add .
   git commit -m "MindMeet AI ilk Hugging Face Space yayını"
   git remote add hf https://huggingface.co/spaces/<KULLANICI_ADIN>/mindmeet-ai
   git push hf main
   ```
   *(Hugging Face push sırasında parola yerine [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens) adresinden alacağın **Write** erişimli Access Token'ı kullan.)*

---

## Adım 4 — Canlı Doğrulama

Build bitince (~2–3 dk) uygulaman şu doğrudan HTTPS adresinde yayına girer:
- **Doğrudan tam ekran adres:** `https://<KULLANICI_ADIN>-mindmeet-ai.hf.space`
- **Sağlık kontrolü:** `https://<KULLANICI_ADIN>-mindmeet-ai.hf.space/health/ready`
- **İlk hesap:** `https://<KULLANICI_ADIN>-mindmeet-ai.hf.space/kayit`
- **Deneyap Simülatörüyle Canlı Test:**
  ```bash
  python tools/device-sim/sim.py --api https://<KULLANICI_ADIN>-mindmeet-ai.hf.space --pair
  ```

> **Notlar:**
> - Hugging Face Spaces ücretsiz katmanda dosya sistemi container yeniden başlayınca sıfırlanır; tüm toplantı, karar, görev, metin ve cihaz verileri **Neon PostgreSQL'de kalıcı** saklanır. Ham ses saklama zaten varsayılan olarak kapalıdır (istersen ücretsiz Cloudflare R2 bağlayıp `STORAGE_MODE=s3` yapabilirsin).
> - Aynı `infra/Dockerfile.free` dosyası **Render Free (Docker Web Service)** üzerinde de birebir çalışır; Render `PORT` değişkenini otomatik verir.
