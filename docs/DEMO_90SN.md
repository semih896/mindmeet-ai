# MindMeet AI • 90 Saniyelik Sunum Akışı (`DEMO_90SN.md`)

> **İnternet yokken:** Yerel PostgreSQL + `python scripts/seed_demo.py` ile önceden yüklenmiş **Sınır Tanımazlar • Örnek Alan (hazır örnek)** internet bağlantısı olmadan tamamen yerelde çalışır. Ekranda daima *“İzole örnek alandasınız”* ve simülatörde *“Simülasyon (izole)”* etiketi görünür.

| Zaman | Ekran | Adım | Gösterilecek Somut Kanıt |
|---|---|---|---|
| **00 – 20 sn** | `/toplantilar/yeni` → `/bugun` | Toplantı planla | "Atlas Teknik · Yeni Değerlendirme" toplantısını saat dilimi (`Europe/Istanbul`) ve çakışma ön kontrolüyle kaydet; `/bugun` ekranında sıradaki toplantı ve kalan süreyi göster. |
| **20 – 40 sn** | `/cihazlar` (veya terminal `sim.py --demo-60s`) | Masa saatini hızlandırılmış simülatörde göster | "Simülasyonu oynat" düğmesine bas: `15 dk kaldi (yeşil sabit)` → `05 dk kaldi (1 bip)` → `01 dk kaldi (2 bip)` → `Basliyor (3 bip)` → `Toplanti suruyor (sessiz)`. İletim geçmişi ve "Kartın yanıtı, alarmı duyduğunu doğrulamaz." uyarısını vurgula. |
| **40 – 60 sn** | `/toplantilar/:id/hazirlik` & `/toplantilar/:id/ozet` | Hazır metni (`ornekler/02-revize-teklif.srt`) al ve teklif farkını aç | İlk toplantıda **500 adet** ve **30 gün** onaylı iken, ikinci toplantıdaki **45 gün öneriyoruz, henüz onay yok** satırının kesin karara dönüşmediğini; "Geçen görüşmeden bu yana" kartında **30 gün (Onaylı)** ile **45 gün (Yeni teklif)** farkının iki ayrı kaynakla durduğunu göster. |
| **60 – 75 sn** | `/toplantilar/:id/ozet` | Görevi düzeltip onayla | "Selin revize teklifi gönderecek" taslak görevinde tarih uydurulmadığını göster; sorumlu olarak **Selin Yılmaz** ve son tarih ekleyip **Görevi onayla** düğmesine tıkla. |
| **75 – 90 sn** | `/hafiza` → `/toplantilar/:id/hazirlik` | Geçmişi sorgula, kanıta ve yeni hazırlığa dön | **"İlk sipariş kaç adetti?"** → `500 adet` + tıklanabilir kaynak alıntı. **"Garanti kaç yıl?"** → `"Erişebildiğim kayıtlarda bulamadım."` (sıfır halüsinasyon). Kaynak bağlantısından yeni görüşmenin hazırlığına dön. |
