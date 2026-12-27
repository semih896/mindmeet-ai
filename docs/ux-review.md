# MindMeet AI • Beş Arayüz Kontrolü ve UX İnceleme Raporu (`ux-review.md`)

Bu belge `DESIGN.md` içindeki **Beş Arayüz Kontrolü** yöntemine göre hazırlanmış; gerçek masaüstü (`1440×900`) ve mobil (`390×844`, `320×640`) Playwright + axe-core ekran görüntüleri incelenerek güncellenmiştir.

## Kontrol 1 — Ekranların Kullanıcısı, İlk Sorusu, Ana Eylemi ve Geri Dönüşü

| Ekran | Kullanıcı | İlk Soru | Ana Eylem | Geri Dönüş |
|---|---|---|---|---|
| `/` | Ziyaretçi | MindMeet ne işe yarar, verim nasıl işlenir? | `Örneği dene` / `Giriş yap` | Oturum varsa `/bugun` |
| `/bugun` | Ekip üyesi / Yönetici | Sıradaki toplantım ne zaman, neyi kaçırmamalıyım? | `Hazırlığı aç →` | `Takvimi aç`, `Cihazı aç`, `Tüm görevlere git` |
| `/toplantilar/:id/hazirlik` | Katılımcı | Geçen sefer neye karar verdik, bugün neyi sormalıyım? | `Toplantıyı başlat →` | `← Bugün`, `Kaynağa git ↗` |
| `/toplantilar/:id/canli` | Toplantı yürütücüsü | Kayıt izni alındı mı, süre ve önemli anlar nerede? | `Kaydı başlat` / `Kaydı bitir` | `← Hazırlık`, kapanış → `/ozet` |
| `/toplantilar/:id/ozet` | Karar verici / Editör | AI neleri önerdi, dayanağı ne, hangisini onaylayayım? | `Görevi onayla` / `Onayla` | Sekmeler, `Metinde göster` |
| `/cihazlar` | Masa saati sahibi | Kart bağlı mı, sıradaki alarm ve son makbuz ne? | `5 dk ertele` / `Cihaz eşleştir` | `Son programı incele →`, izole simülatör |
| `/hafiza` | Ekip üyesi | İlk sipariş kaç adetti / ne zaman değiştirdik? | `Sor` | Tıklanabilir kaynak alıntı → `/ozet?segment=...` |
| `/karsilastir` | Tedarik / Yönetici | Hangi teklif ölçütlere göre önde, ağırlık değişince ne olur? | Duyarlılık kaydırıcısı | Formül ve eksik veri blokajı |
| `/mulakatlar` | Yetkili İK uzmanı | Adayın somut beyanları ve sorulmamış konular neler? | `Görüşmeci kaydı ekle` | Yetkisiz kullanıcıda net 403 ekranı |

## Kontrol 2 — Akış ve Kurtarma Denetimi

- **İlk giriş ve kurulum:** `/kayit` → `/kurulum` (`Şimdi atla` destekli) → boş `/bugun` ekranında iki eylem (`Toplantı planla` ve `Notları içe aktar`) Playwright E2E ile doğrulandı.
- **Kayıt izni reddi:** `/toplantilar/:id/canli` ekranında mikrofon reddedildiğinde eyleme dönük hata (*“Mikrofona erişemedik. Tarayıcı iznini kontrol et veya aşağıdan elle notlarla / dosya yükleyerek devam et.”*) gösterilir; elle metin satırı ekleme ve SRT/WAV yükleme tam akışı kesintisiz çalıştırır (Playwright Test #3 ile doğrulandı).
- **Yanlış tarih / saat dilimi çakışması:** `/toplantilar/yeni` kaydetmeden önce `/api/v1/meetings/check-conflicts` çağırarak çakışma ve saat dilimi farkını gösterir; API tarafında `If-Match` / `ETag` 412 uyuşmazlığında form verisi korunur.
- **Cihaz kopması:** `/cihazlar` ekranında son görülme ve son program teslimi ayrı gösterilir; `Bağlantı kesilirse` kartında çevrimdışı sınır açıkça belirtilir.

## Kontrol 3 — Öncelik Yarışı, İkon ve Geri Alınabilirlik

- `/bugun` ekranında yalnızca `Hazırlığı aç →` ana vurgu (`#2854DA`) taşır; `+ Toplantı planla` ve `Toplantıya katıl` ikinci düzey düğmedir.
- Görev tamamlama eyleminde `Geri al` düğmeli `aria-live="polite"` bildirim (toast) bulunur.
- Tüm metin etiketi olmayan simge düğmelerine (`Menüyü aç`, `Koyu temaya geç`, `Bildirimler`, `Oturumu kapat`, `Görevi tamamla`) açıklayıcı `aria-label` eklendi.

## Kontrol 4 — AI Şeffaflık Denetimi

- **Hangi veri kullanıldı:** Her brifing ve hafıza yanıtı yalnızca erişim yetkili toplantı segmentlerini kullanır; İK mülakatları ve başkasının özel notları hariç tutulur.
- **Nerede işlendi:** Özet ekranında sağlayıcı ve model (`local_extractor / turkish-rule-v1`, `ollama` veya izinli `gemini`) açıkça yazar; dış AI kapalıyken buluta geçilmez.
- **Kanıt ne:** Her AI iddiası zaman damgası (`00:34 ↗`, `01:14 ↗`) ve gerçek alıntı gösterir; yapay kesinlik yüzdeleri gösterilmez.
- **Nasıl düzeltilir / kapatılır:** Her taslak kartında düzenleme, `Reddet` ve atomik `Onayla` bulunur; transkript sonradan değişirse `Yeniden incele` rozeti açılır.

## Kontrol 5 — Ekran Görüntüsü İncelemesi, Bulunan Sorunlar ve Tekrar Test Sonuçları

İncelenen ekran görüntüleri: `docs/screenshots/01-landing-1440.png`, `02-bugun-1440.png`, `03-hazirlik-1440.png`, `04-canli-1440.png`, `05-hafiza-1440.png`, `06-cihazlar-1440.png`, `07-bugun-mobile-390.png`.

| Ekran | Bulunan Sorun | Önem | Uygulanan Düzeltme | Tekrar Test Sonucu |
|---|---|---|---|---|
| `/bugun` (Mobil `390×844`) | Üst çubukta mobil logo + tam genişlik arama çubuğu, sağdaki tema ve bildirim simgeleriyle çakışıyordu. | Yüksek | `AppShell.tsx` üst çubuğunda gereksiz ikinci logo kaldırıldı, arama çubuğu `flex-1 min-w-0` ile sınırlandı. | **Geçti** (`07-bugun-mobile-390.png` yeniden incelendi; çakışma = 0, yatay taşma = 0 @ 320/390/430 px). |
| `/bugun`, `/hazirlik`, `/cihazlar` (Masaüstü `1440×900`) | Tailwind v4 `divide-y` satır ayırıcıları ebeveyn inline stil yerine varsayılan koyu çizgi üretiyordu. | Orta | `tokens.css` içine `.divide-y > :not(:first-child)` kuralı eklenerek ince `#DDE4EF` / `#2C3C59` ayırıcı sağlandı. | **Geçti** (`02-bugun-1440.png` tekrar doğrulandı). |
| `/toplantilar/:id/canli` (`1440×900`) | "Ham sesi kalıcı saklama (varsayılan)" seçimi 3 sütunlu alanda hafif kırpılıyordu. | Düşük | Etiket `"Saklama (varsayılan)"` olarak kısaltıldı. | **Geçti** (tam okunur). |
| `/` ve `/bugun` (WCAG 2.1/2.2 AA) | `@axe-core/playwright` otomatik erişilebilirlik taraması. | Kritik | Tüm başlıklar, etiketler, kontrast oranları ve odak halkaları (`3px`, `2px` boşluk) doğrulandı. | **Geçti** (0 kritik, 0 ciddi ihlal). |
