# MindMeet AI • Render Free + Neon PostgreSQL Canlıya Alma Kılavuzu (0 TL, Kartsız)

Bu kılavuzla MindMeet AI’ı **kredi kartı ve alan adı olmadan**, bilgisayarınız kapalıyken bile telefondan ve masaüstünden açılabilen kalıcı bir `https://<uygulama>.onrender.com` adresine 5 dakikada yayınlayabilirsiniz.

## Mimari ve Ücretsiz Limitler

| Katman | Hizmet | Maliyet / Kart | Önemli Bilgi |
|---|---|---|---|
| **Web + API + Worker** | Render Free Web Service (`render.yaml` + `infra/Dockerfile.free`) | **0 TL, kart gerekmez** | 512 MB RAM, 750 saat/ay, ücretsiz HTTPS + WebSocket + SSE, Frankfurt bölgesi. 15 dk istek gelmezse uyur; ilk istekte ~30–60 sn içinde uyanır. |
| **PostgreSQL 18 + FORCE RLS** | Neon Free (`plain-term-71510055`) | **0 TL, kart gerekmez** | Kalıcı veritabanı (30 günde silinmez!), 52 tablo + 44 `FORCE RLS` + `mindmeet_app` rolü halihazırda kurulu. |

---

## Adım 1 — Projeyi GitHub’a Yükleyin (Özel veya Açık Depo Olabilir)

> **Güvenlik:** `.env`, `.neon`, `.local/` ve `node_modules/` dosyaları `.gitignore` ile engellenmiştir; hiçbir şifre veya bağlantı dizisi GitHub’a gönderilmez.

1. https://github.com/new adresinde boş bir depo oluşturun (ör. `mindmeet-ai`, **Private** seçebilirsiniz; README eklemeyin).
2. Proje klasöründe şu iki komutu çalıştırın (`<KULLANICI_ADINIZ>` kısmını kendi GitHub adınızla değiştirin):
   ```powershell
   git remote add origin https://github.com/<KULLANICI_ADINIZ>/mindmeet-ai.git
   git push -u origin main
   ```

---

## Adım 2 — Render Free Blueprint ile Tek Tıkta Kurun

1. https://dashboard.render.com adresinde **GitHub hesabınızla** giriş yapın (kredi kartı gerekmez).
2. Sağ üstten **New +** → **Blueprint** seçin.
3. GitHub’daki `mindmeet-ai` deponuzu seçin → Render kökteki `render.yaml` dosyasını otomatik tanıyacaktır.
4. Sizden yalnızca **tek bir gizli değer** istenecek:
   - **`DATABASE_URL`**: Neon Konsolunuzdan (https://console.neon.tech/app/projects/plain-term-71510055/ → **Connect** → Pooled connection string) kopyalayıp yapıştırın.
   - *(Diğer 3 güvenlik sırrı `SESSION_SECRET`, `TOKEN_ENCRYPTION_KEY`, `DEVICE_TOKEN_PEPPER` Render tarafından otomatik güvenli olarak üretilir; `APP_URL` ve `ALLOWED_ORIGINS` ise `RENDER_EXTERNAL_URL` üzerinden otomatik bağlanır.)*
5. **Apply / Deploy Blueprint** düğmesine basın.

İlk Docker derlemesi yaklaşık **3–5 dakika** sürer. Loglarda `Application startup complete` ve sağlık kontrolü `Live` yeşil olunca uygulamanız kalıcı HTTPS adresinizde yayındadır!

---

## Adım 3 — İlk Kullanım ve Sunum Demo Seçeneği

- **Üretim Modu (Varsayılan — Önerilen):**
  `https://<servis-adiniz>.onrender.com/kayit` sayfasından ilk gerçek hesabınızı oluşturup hemen kullanmaya başlayabilirsiniz. Gerçek üretimde sahte demo kapalıdır (`APP_ENV=production`, `ENABLE_DEMO_SEED=false`).
- **Okul / Jüri Sunumu İçin “Örneği dene” (Atlas Teknik) Düğmesini Açmak İsterseniz:**
  Render panelinde **Environment** sekmesine girip geçici olarak şu iki ayarı değiştirip **Save & Deploy** yapın:
  - `APP_ENV` = `development`
  - `ENABLE_DEMO_SEED` = `true`
  Sunum bittikten sonra tekrar `APP_ENV=production` ve `ENABLE_DEMO_SEED=false` yapmanız önerilir.

---

## Doğrulama Kontrolleri

1. `https://<servis-adiniz>.onrender.com/health/live` → `{"status":"ok", ...}`
2. `https://<servis-adiniz>.onrender.com/health/ready` → `{"status":"ready","db_ok":true,...}`
3. Telefondan açın:
   - **Android Chrome:** Menü → *Ana ekrana ekle / Uygulamayı yükle* (PWA)
   - **iOS Safari:** Paylaş → *Ana Ekrana Ekle*
   - Canlı toplantı ekranında HTTPS sayesinde **gerçek mikrofon kaydı (AudioWorklet + WSS)** doğrudan çalışır.
