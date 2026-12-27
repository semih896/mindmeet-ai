# URUN.md | Toplantıdan bir sonraki görüşmeye

**Ürün vaadi** — “Geçen sefer neye karar verdik, kim neyi üstlendi, bugün neyi sormalıyım?” Kullanıcı üç sorunun cevabını tek hazırlık ekranında ve her cevabın dayandığı konuşmayla bulabilsin. Ürün Türkçe başlasın. Dil altyapısını İngilizceye açık tut. Marka MindMeet AI, takım Sınır Tanımazlar. Örnek kurum ve kişiler kurgusaldır.

## 1. İlk giriş ve gün planı

- / sayfasında gerçek ürün önizlemesi, üç adımlık örnek, veri işleme açıklaması ve “Örneği dene” ile “Giriş yap” olsun. Oturum varsa /bugun aç. Gezilebilir demo yalnızca izole örnek alanda, gerçek e-posta ve cihaz çıktıları kapalı çalışsın.
- Kayıt, doğrulama, giriş, parola sıfırlama ve davet kabulü kur. Çalışma alanı oluştur veya katıl. Ofis saatleri, saat dilimi (Europe/Istanbul), toplantı türleri ve kişisel öncelik seçimi atlanabilsin. Özel alan ile ekip alanı ayrı olsun. Mikrofon iznini ilk kayıtta iste.
- /bugun içinde sıradaki toplantıya kalan süre, tek dokunuşla hazırlık, çakışma, geciken işler, günün akışı ve cihazın son eşitlemesi görünsün. Gün boşsa iki eylem sun. “Toplantı planla” ve “Notları içe aktar”. Klavyeyle Ctrl/Cmd+K üzerinden arama ve hızlı eylem sağla.
- /takvim gün, hafta, ay ve liste görünümü içersin. /toplantilar arşivinde başlık, kişi, firma, tür, tarih, etiket, açık görev ve karar ara. /toplantilar/yeni üzerinden çevrim içi veya fiziksel görüşme oluştur. Saat, süre, konu, katılımcı, erişim, toplantı bağlantısı, oda, seri, gündem ve alarmları düzenle. Tekrarlı etkinlikte tek olay / bu ve sonrası / tüm seri ayrımı yap. Çakışmayı ve saat dilimi farkını kaydetmeden göster. İptali ve saat değişimini bildirimlere ve cihaza yansıt.
- ICS içe ve dışa aktarma, Google Calendar ve Microsoft Graph için kullanıcı onaylı takvim bağlantıları kur. En az yetkiyle başla. Okuma ve yazma izinleri ayrı olsun. Harici kimlik + seri örneğiyle tekrarları önle. Saat kayması, silinmiş olay, yinelenen webhook, süresi biten yetki ve eşzamanlı düzenlemeleri ele al. Yayın öncesi farkları ve davet alıcılarını göster. Meet, Teams, Zoom bağlantılarını güvenli aç. Uzak toplantıya otomatik katıldığını iddia etme.

## 2. Görüşmeden önce

- /toplantilar/:id/hazirlik içinde 60 saniyelik brifing üret. Benzer isimli firmaları otomatik birleştirme. Bağlı kurum, proje ve izinli geçmiş üzerinden son kararlar, açık sorular, geciken sözler ve bu görüşmenin hedefini göster. Her satırın kaynağına git. Hiç geçmiş yoksa tür şablonundan başla.
- “Geçen görüşmeden bu yana” görünümü önceki ve güncel değerleri tarihleriyle karşılaştırsın. Örneğin 30 gün onaylanmış, 45 gün yeni teklifse iki bilgiyi ayrı tut. Farkı “Gündeme ekle” ile soruya dönüştür. Kararı yalnız yetkili kişi güncelleyebilsin.
- Öncelikli üç soruyu üret. Her soruda gerekçe, kaynak, gündeme ekleme, düzenleme ve yok sayma olsun. Gündemi katılımcılar önceden oylayabilsin. Maddelere süre ve sorumlu koy. Beklenen çıktı yoksa kullanıcıya asenkron yazılı güncelleme seçeneği sun.
- Hazırlığı toplantıdan 24 saat ve 15 dakika önce yenile. Sonradan eklenmiş toplantıda hemen oluştur, aynı güncellemeyi tekrar gönderme. Özel notları ortak gündeme taşıma.

## 3. Canlı toplantı

- /toplantilar/:id/canli içinde kayıt başlamadan önce katılımcı bilgilendirmesi, işleme seçimi, saklama süresi ve onay durumu göster. İzin eksikse elle notla devam et. Katılımcı değişirse kaydı duraklatıp onayı yeniden değerlendir. Kullanıcı uzaktaki tüm seslerin otomatik alınacağını düşünmesin. Seçili mikrofonu, seviye testini ve erişilebilen kaynağı göster.
- “Toplantıyı başlat” ve “Kaydı başlat” ayrı işlemler. Kalıcı kayıt işareti, süre, ses seviyesi, duraklat, devam, bitir, özel not, zaman damgalı işaret, konuşmacı düzeltme, metin araması ve odak modu ekle. Geri kaydırınca otomatik akışı durdur. “Canlıya dön” ile sürdür.
- Son konuşmaları gecikmeli metne dönüştür. Tanınmayan kişiyi “Konuşmacı 1” gibi etiketle, kimlik uydurma. Gündem süresi dolduğunda kaydı kesmeden uyar. Özel “Asistana sor” paneli açık soruları, değişmiş sayıları, olası karar ve görevleri göstersin. Hassas yanıtlar sunum modunda gizlensin. Kritik noktayı yeni soruya çevir veya daha sonra konuşulacaklar listesine ekle.
- Toplantı bitimine iki dakika kala kısa kapanış ekranı aç. “Karar neydi? Kim yapacak? Hangi tarihe kadar?” Belirsiz alanlar boş kalsın. Tamamını atlayabilsin. Alarmla kaydı asla kendiliğinden başlatma.

## 4. Görüşmeden sonra

- /toplantilar/:id/ozet sayfasında kısa yönetici özeti, ayrıntılı tutanak, kararlar, görevler, riskler, açık sorular, metin ve ekler sekmeleri olsun. Her iddiayı kaynağına bağla. Tıklandığında ilgili sözü vurgula, ses saklanmış ve yetki varsa o saniyeden oynat.
- Önerileri tek tek incele, düzelt, reddet veya seçerek onayla. Kabul, görev oluşturma ve karar sürümü ekleme işlemi atomik ve tekrar güvenli olsun. Taslaklar raporda onaylanmış gibi görünmesin. Sonradan metin düzenlenirse etkilenen kaynaklara “Yeniden incele” ekle.
- /gorevler liste ve pano içersin. Sorumlu, son tarih, öncelik, durum, alt görev, bağımlılık, hatırlatma, takipçi, yorum ve kaynak göster. Kullanıcı kabulü, yeniden atama, erteleme, kapatma ve yeniden açmayı destekle. Geciken işleri sonraki ilgili gündeme öner. Sessiz saatler ve bildirim özeti ekle.
- /kararlar geçmişinde ne, neden, alternatifler, itiraz, sahibi, onaylayan, dayanak ve gözden geçirme tarihi tut. Önceki sürümü koru. 7 veya 30 gün sonra hedeflenen ve gerçekleşen sonucu kullanıcıya sor. Beklenen etkisi girilmemiş kararı başarısız sayma.
- PDF, DOCX, Markdown ve CSV üret. Türkçe font göm, uzun içerikte sayfa başlığı ve satır taşmasını test et. Dışa aktarmada kişisel notları çıkar, CSV formül enjeksiyonunu önle. E-posta taslağını alıcı ve içerik önizlemesiyle kullanıcıya onaylat. Paylaşımda varsayılan özel erişim, süre, iptal ve erişim geçmişi olsun. Bağlantı tüm kuruma erişim açmasın.

## 5. Kurumsal hafıza ve uzman ekranları

- /hafiza içindeki arama ve sohbeti kişi, konu, tarih, müşteri ve proje ile daralt. “İlk sipariş kaç adetti?” cevabında sayı ve tıklanabilir alıntı göster. “Bunu ne zaman değiştirdik?” sorusunda sürümleri sırala. Çelişki varsa iki kaynağı da göster. Bilgi yoksa “Erişebildiğim kayıtlarda bulamadım” yaz. Sorguyu veya cevabı sabitleme sadece kullanıcıya özel olsun.
- /kurumlar/:id altında ilişki geçmişi, karşılıklı taahhütler, tekrar açılan sorunlar, ilgili kişiler, son teklif, belgeler ve takip tarihi bulunsun. Birden fazla toplantıda cevapsız kalan soruya adet ve ilk sorulma tarihi ekle. Bir konu başka toplantıda kapanmışsa tekrar hatırlatma.
- /karsilastir ekranında tedarikçi, ortaklık ve yatırım seçeneklerine göre ölçüt seç. Fiyat, para birimi, vergi, nakliye, adet, garanti, teslim, SLA ve risklerin kaynağını sakla. Farklı para birimlerinde tarihli kur olmadan toplam hesaplama. Ağırlıkları kullanıcı belirlesin. Yön ve sabit alt/üst sınırlarla 0–100 ölçeğine getir, ağırlıklı ortalamayı formülle açıkla. Kritik veri eksikse sıralamayı durdur. Duyarlılık kaydırıcısıyla öncelik değişince sonuç nasıl değişiyor göster. Bu hesapları sunucuda yap.
- /mulakatlar erişimi ayrı olsun. Rol gereklilikleri, kişinin kendi anlattığı somut deneyim, dayanak alıntısı, henüz sorulmayan konu, teknik takip sorusu ve insan görüşmeci notları göster. Ayrımcı veya hassas çıkarım, ses/yüzden kişilik ya da dürüstlük analizi, otomatik puan, sıralama, eleme ve işe alım kararı üretme. İK verisini genel arama, LCD ve ekip özetinden ayır.
- /raporlar içinde haftalık toplantı süresi, kararların takibi, vadesi gelen görevlerin zamanında tamamlanma oranı, açık soruların yaşı ve tekrar gündeme gelen başlıklar sun. Her ölçümde dönem, pay/payda ve kaynak listeye geçiş olsun. Payda sıfırsa “Veri yok”. İsteğe bağlı ekip saat maliyetini kullanıcı girdiği toplu oranla hesapla. Kişisel performans sıralaması yapma.
- /ayarlar içinde izinlerden bağımsız tercihler sun. Yönetici maliyet ve riski, ekip üyesi kendi görevlerini, İK uzmanı iş gereklerini önce görsün. Açık katılımla geçmişte onaylanan önerilere göre basit sıralama öğren. “Neden gösterildi?”, düzelt, unut ve sıfırla eylemleri ekle. Tercih değişikliği erişim yetkisini hiçbir zaman genişletmesin.
- /cihazlar üzerinden eşleştir, bağlantıyı denetle, alarm seç, test et, ertele, sustur, cihazı kaldır. /bildirimler içinde okundu, tekilleştirme ve kanal seçimi sun. Web Push, uygulama içi uyarı, e-posta ve cihaz kanallarını bağımsız yönet. Gönderildi, cihaz aldı ve kullanıcı gördü durumlarını ayır.
