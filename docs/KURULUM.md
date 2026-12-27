# MindMeet AI • Kurulum, Test ve İlk Kullanıcı Kılavuzu

Bu kılavuz MindMeet AI web uygulamasını, FastAPI sunucusunu, arka plan çalışanını (worker), PostgreSQL veritabanını ve Deneyap simülatörünü temiz bir makinede çalıştırmayı açıklar.

## 1. Gereksinimler

- **Python 3.12+**
- **Node.js 22 LTS** ve `npm`
- **PostgreSQL 17 veya 18** (`pgcrypto` eklentisi; vektör için isteğe bağlı `pgvector`)
- **FFmpeg** (ses dosyası doğrulama ve 16 kHz mono WAV dönüştürme için)
- **G++** (C++11 alarm mantığı testleri için)
- **Arduino IDE / `arduino-cli`** (yalnız Deneyap Kart firmware derlemesi için)
- *(Alternatif)* **Docker Desktop / Docker Engine + Compose v2**

## 2. Hızlı Kurulum (Yerel — Docker'sız Windows / Linux / macOS)

### Adım 1 — Yerel sırları üretin
```bash
python scripts/gen_secrets.py
```
Bu komut `.env.example` dosyasından kriptografik sırlarla `.env` oluşturur; sırları ekrana basmaz.

### Adım 2 — PostgreSQL'i başlatın ve `mindmeet_app` (NOBYPASSRLS) rolünü kurun
Windows'ta proje içi izole PostgreSQL 18 kümesi için:
```powershell
powershell -ExecutionPolicy Bypass -File scripts/dev_pg.ps1 start
```
Linux/macOS'ta mevcut PostgreSQL üzerinde `mindmeet_admin` (tablo sahibi) ve `mindmeet_app` (`NOSUPERUSER NOBYPASSRLS`) rollerini `infra/init-app-role.sql` örneğindeki gibi oluşturun.

### Adım 3 — Python bağımlılıkları ve Alembic migrasyonu
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install -r services/api/requirements.txt
cd services/api
alembic upgrade head
cd ..
```

### Adım 4 — İsteğe bağlı: Yalnız geliştirme için örnek veri (Atlas Teknik)
```bash
python scripts/seed_demo.py
```
> Üretim ortamında (`APP_ENV=production`) bu betik kilitlidir ve örnek veri yüklenmez.

### Adım 5 — API, Worker ve Web uygulamasını başlatın
Üç ayrı terminalde:
```bash
# 1) API
PYTHONPATH=services/api uvicorn app.main:app --host 127.0.0.1 --port 8000

# 2) Arka plan çalışanı (iş kuyruğu + zamanlayıcı + outbox)
python services/worker/main.py

# 3) Web uygulaması
cd apps/web
npm install
npm run dev
```
Tarayıcıda `http://127.0.0.1:5173` adresini açın.

## 3. Docker Compose ile Tek Komut Kurulum (Docker kurulu makinelerde)

```bash
python scripts/gen_secrets.py
# .env içinde POSTGRES_ADMIN_PASSWORD ve POSTGRES_APP_PASSWORD değerlerini ayarlayın
docker compose -f infra/compose.yaml up --build
```
Uygulama `http://localhost:8080`, yerel geliştirme posta yakalayıcısı (Mailpit) `http://127.0.0.1:8025` üzerinden açılır.

## 4. İlk Kullanıcı ve Çalışma Alanı Oluşturma

1. Tarayıcıda `/kayit` sayfasını açın.
2. Ad Soyad, e-posta, en az 8 karakterli parola ve çalışma alanı adını girin; **Ekip alanı** veya **Kişisel özel alan** seçin.
3. İlk kurulum adımında ofis saatleri, saat dilimi (`Europe/Istanbul`), görünüm profili ve toplantı türlerini seçin veya **Şimdi atla** deyin.
4. İK mülakat ekranını (`/mulakatlar`) kullanacak üyelere **Ayarlar → Üyeler** veya API üzerinden `is_hr_authorized=true` yetkisi verin.

## 5. Tüm Test Komutları

```bash
# 1. Arka uç + RLS güvenlik + 12 toplantı AI ölçümü (pytest)
pytest tests/backend -v

# 2. Python lint (ruff)
ruff check services/api/app services/worker tools/device-sim --ignore E501,F401

# 3. C++ referans ve 16 donanım senaryosu testi
g++ -std=c++11 -Wall -Wextra -Werror -pedantic referans/test_alarm.cpp -o test_alarm && ./test_alarm
g++ -std=c++11 -Wall -Wextra -Werror -pedantic tests/firmware/test_device_scenarios.cpp -o test_device && ./test_device

# 4. Web tip kontrolü, Vitest ve üretim derlemesi
cd apps/web && npm run typecheck && npm test && npm run build

# 5. Deneyap simülatörü 60 sn izole demo
python tools/device-sim/sim.py --demo-60s

# 6. Playwright + axe erişilebilirlik ve duyarlılık E2E (API + Web açıkken)
cd tests/e2e && npx playwright test
```
