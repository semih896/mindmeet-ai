# DESIGN.md | MindMeet AI

## Görsel karakter

Afişteki mavi M işareti, açık renk çalışma ekranları ve gece mavisi kayıt ekranını sürdür. Özgün işareti tek çizgide iki tepe yapan ses dalgası olarak SVG çiz. Sözcük markası MindMeet, yanında küçük AI ibaresi. Markada mavi–mor geçişe izin ver. Arka planda büyük gradyan, cam efekti, neon, süs amaçlı grafik, oyuncak robot ve emoji ikon kullanma. Ana sayfayı reklam panosuna dönüştürme. İlk bakışta sıradaki toplantı, kalan süre ve hazırlık eylemi anlaşılsın.

VoltAgent seçkisindeki Cal.com örneğinden takvimde rahat boşlukları ve hızlı okunur tipografiyi, Linear örneğinden düzenli liste satırlarını ve ince ayırıcıları al. Markaların sayfalarını ya da varlıklarını kopyalama. uxuiPrinciples yaklaşımını beş kontrol olarak uygula. Bu dosya tüm cihazlar ve PDF çıktısı için ana tasarım kaynağıdır.

## Tasarım değişkenleri

| Rol | Açık | Koyu |
|---|---|---|
| Sayfa | #F5F7FB | #0B1326 |
| Yüzey | #FFFFFF | #131F36 |
| Ana metin | #121D34 | #F4F7FF |
| İkincil metin | #52627B | #B7C5DC |
| İnce ayırıcı | #DDE4EF | #2C3C59 |
| Bağlantı ve vurgu | #234FD5 | #9DBAFF |
| Seçili yüzey | #EAF0FF | #1B3260 |
| Başarı metni | #087454 | #68E1B1 |
| Uyarı metni | #915000 | #FFD089 |
| Hata metni | #B5273C | #FF9BA8 |

- Ana düğme her iki temada #2854DA zemin, beyaz yazı. Odak halkası 3 px ve 2 px boşluk. İnce ayırıcıyı tek kontrol sınırı yapma. Normal metin kontrastını en az 4,5:1, büyük metin ve anlamlı kontrol sınırlarını en az 3:1 ölç. Rengin yanında metin ve simge kullan.
- Manrope 700 başlık, Inter 400/500/600 gövde, LCD'de eş aralıklı yazı. Türkçe karakterli fontları lisanslarıyla yerelde barındır. Başlık 32/40, mobil 26/34, bölüm 20/28, gövde 16/24, tablo 14/21, yardımcı 13/18 px. Sayı ve saatler aynı hizada. Türkçe büyük/küçük harf dönüşümünde tr-TR kullan.
- Ölçek 4, 8, 12, 16, 24, 32, 48. Alan ve düğme yarıçapı 10, büyük yüzey 16 px. Tek düzey kartlar, 1 px ayırıcı, gölge yalnız geçici menü ve modalda. Çizgi ikonları aynı aileden 20–24 px. Metin etiketi olmayan düğmeye erişilebilir ad koy. Etkileşimler 140–200 ms, azaltılmış harekette anında. Ses dalgası gerçek ses verisinden gelsin.

## Yerleşim sözleşmesi

- ≥1200 px genişlikte 232 px sol menü, 64 px üst çubuk, 32 px sayfa kenarı. İçerik en çok 1480 px. Ana alan 8/12, sağ sütun 4/12. Solda sıradaki toplantı, önceki görüşmeden kalanlar ve program. Sağda masa cihazı ile takip işleri. Geçmişi sayısız kart içine bölme. Hazırlık eylemi ana vurgu olsun, yeni toplantı ikinci düzey düğme olsun.
- 768–1199 px arasında açılır menü, tek veya iki sütun, sağ panel gerektiğinde çekmece. 320–767 px arasında tek sütun, 16 px kenar, erişilebilir alt menüde Bugün, Takvim, Asistan, İşler, Diğer. Etkin sayfanın yazısı ve simgesi değişsin. Diğer altında arşiv, kararlar, kurumlar, uzman ekranları, cihaz ve profil yer alsın. Uzun tabloları etiketli satırlara çevir. Takvim varsayılanı gündem listesi.
- Mobilde önce zaman ve “Hazırlığı aç”, sonra acil uyarı, ardından günün kalanı görünsün. Sticky eylemler klavyeyi ve son form alanını kapatmasın. 100dvh, safe-area, minimum 44×44 px hedef, form yazısı ≥16 px. 320 px, %200 büyütme, yatay cihaz ve uzun Türkçe içerikte taşma olmasın. Hover gerektiren tekil işlem bırakma.
- Kayıtta ana menüyü gizle, süre ve kayıt durumu hep görünsün. Bitir, duraklat ve mikrofon eylemleri kolay ayırt edilsin. Sonuçta her AI iddiası için kaynak zamanı, taslak etiketi, düzelt ve onayla sun. Yapay kesinlik yüzdeleri gösterme. Kayıt yoksa kaynak metin satırına git.
- Her görünümde yükleniyor, boş, kısmi sonuç, yetki yok, çevrimdışı, hata, zaman aşımı ve başarı durumunu tanımla. Hata eyleme dönük olsun. Örneğin “Mikrofona erişemedik. İzni kontrol et veya notlarla devam et.” Form verisini koru. Hata özetinden alana git. Tab sırası, modal odağı, Escape, odak geri yükleme ve aria-live bildirimlerini test et.

## Beş arayüz kontrolü

1. Tasarımdan önce her ekranın kullanıcısını, ilk sorusunu, ana eylemini ve geri dönüşünü yaz.
2. Akış denetiminde ilk giriş, kayıt izninin reddi, yanlış tarih, cihaz kopması ve kurtarma yollarını baştan sona dene.
3. Ekranda öncelik yarışını, tekrarlanan eylemleri, belirsiz ikonları ve geri alınamayan işlemleri işaretle.
4. AI denetiminde hangi veri kullanıldı, nerede işlendi, kanıt ne, nasıl düzeltilir, nasıl kapatılır sorularını yanıtla.
5. Yayın öncesi masaüstü ve telefon ekran görüntülerini incele. docs/ux-review.md dosyasına ekran, sorun, önem, düzeltme ve tekrar test sonucunu kaydet.

Tasarım kaynakları: [VoltAgent seçkisi](https://github.com/voltagent/awesome-design-md), [UX/UI Principles](https://github.com/uxuiprinciples/agent-skills), [erişilebilirlik](https://www.w3.org/TR/WCAG22/). Ücretli bir değerlendirme servisi gerektirme. Bu kuralları proje içinde doğrula.
