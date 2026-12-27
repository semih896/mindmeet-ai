# DENEYAP.md | Masaüstü toplantı saati

## Varsayılan kart profili

İlk profil klasik Deneyap Kart (DYDK), Arduino IDE, harici kırmızı ve yeşil LED, pasif buzzer ve 16×2 I²C LCD. Etiketleri kullan. D0, GPIO0 anlamına gelmez. Kartı, buzzer türünü, LCD beslemesini ve kart çekirdeğini kullanıcı donanımına göre doğrula. 1A, 1A v2, Mini ve G için aynı pin eşlemesini tahmin etme. Pinleri ve aktif seviyeleri board_config.h içinde değiştirilebilir tut.

| Kart | Parça | Bağlantı ve kontrol |
|---|---|---|
| D0 / PWM0 | Pasif buzzer | Uyumlu 3,3 V girişli sürücü modülünün sinyali. Akımı bilinmeyen buzzer’ı doğrudan GPIO'dan besleme. Pasifte PWM, aktif tipte aç/kapa. |
| D1 | Kırmızı LED | D1 → 330 Ω seri direnç → anot, katot → GND. |
| D4 | Yeşil LED | D4 → ayrı 330 Ω seri direnç → anot, katot → GND. |
| SDA / D10 | LCD SDA | 3,3 V uyumlu I²C veri hattı. |
| SCL / D11 | LCD SCL | 3,3 V uyumlu I²C saat hattı. |
| GND | Ortak referans | Kart, LCD ve sürücünün topraklarını birleştir. |
| GPKEY / D8 | Dahili buton | Çalışma sırasında aktif düşük. Açılışta basılı tutma. Harici buton zorunlu değil. |

Kart pinleri 5 V toleranslı değildir. Beslemeyi keserek bağla. LCD modülünün veri sayfasından VCC ve pull-up gerilimini doğrula. 5 V'a çekilen hatlarda çift yönlü I²C seviye dönüştürücü kullan. LV tarafı kartın 3,3 V hattında, HV tarafı LCD’nin 5 V hattında, ortak GND. SDA ve SCL ayrı kanallardan geçsin. I²C taraması yap. 0x27 ve 0x3F yalnızca adaydır. Dahili IMU 0x6A'yı LCD sanma. Dahili mavi LED SDA'yı paylaşır, uyarıda kullanma. Kamera pinlerinin bazıları bu profille çakışır. LCD çalışmazsa seri tanı ve LED/buzzer görevleri sürsün.

[DYDK pinleri](https://www.deneyapkart.org/docs/pin-tanimlamalari-dydk) · [Resmî pin tablosu](https://cdn.deneyapkart.org/media-v2/cke-uploads/2024/05/30/dydk_detaylpinozellikleritablosu.pdf) · [LEDC](https://docs.espressif.com/projects/arduino-esp32/en/latest/api/ledc.html). Kart paketinin desteklediği çekirdek sürümünü sabitle. Eski kanal tabanlı ve yeni pin tabanlı PWM çağrılarını karıştırma. Arduino CLI ile hedef kart tanımında derle, gerçek FQBN ve kütüphane sürümlerini kaydet.

## Haberleşme

1. Akış tarayıcı → aynı kökendeki API → veritabanındaki program → dışarı doğru HTTPS bağlantısı kuran kart şeklinde olsun. Kart için port açma. Telefonun yakın olması gerekmesin. Wi-Fi ilk kurulumunu yerel seri port veya fiziksel düğmeyle açılan süreli, parolalı kurulum ağı üzerinden yap. Kodu ve Wi-Fi parolasını repoya alma.
2. Kart saatini SNTP ile doğrulasın. Sunucu TLS sertifika zincirini ve alan adını kontrol et. setInsecure kullanma. Sertifika yenileme ve güven kökü güncellemesini belgele. Saat geçersizse ses verme, LCD'de “Saat bekleniyor” göster. Ağ yokken güç kesintisi sonrası saatin korunması gerekiyorsa yedek pilli RTC'yi opsiyonel profil olarak ekle.
3. POST /api/v1/device/pair/start kart için tek kullanımlık 8 karakterli kullanıcı kodu, gizli rastgele device_code ve 5 dk ömür döndürsün. LCD yalnız kullanıcı kodunu gösterir. Yetkili kullanıcı /cihazlar üzerinden kodu girip cihaz adını, sahibi ve paylaşılacak takvimleri seçer. POST /api/v1/devices/claim oturum gerektirir. Kart gizli device_code ile /device/pair/poll çağırarak yalnız onaydan sonra tek seferlik cihaz belirtecini alır. Yarış koşuluna karşı işlemi atomik yap. Denemeleri sınırla, sırları loglama. Belirteci sunucuda özet, kartta NVS içinde tut. İptal ve yenileme sağla. Fiziksel erişime karşı NVS şifreleme seçeneğini belgele.
4. Kart Authorization Bearer ile GET /api/v1/device/schedule çağırır. Cihazı belirteçten çöz. İstemcinin ilettiği kimliğe güvenme. Başarılı 200 tam program ve ETag döndürür. Aynı program 304, iptal veya düzenleme yeni revizyon üretir. Normalde 60 sn, sonraki olay 15 dk içindeyse 10 sn aralıkla sorgula. Test veya hızlı çevrim içi kontrol için en fazla 25 sn bekleyen değişiklik isteği ekle. Hata halinde artan gecikme ve rastgele sapma kullan. 401/403 iptalinde önbelleği ve kimliği temizle, yeniden eşleşmeye geç. 5xx ve ağ hatasında geçerli programı koru.
5. Sözleşme örneğinde Unix zamanı saniyedir. Saatler kurgusaldır, canlı denemede sunucu saatine göre üret. scheduled, live, ended durumlarını ve takvimden çıkarılmış olayları destekle.

```json
{
  "v":1, "revision":42, "server_time":1800000000, "valid_until":1800086400,
  "quiet":[[1800036000,1800064800]], "muted":false,
  "events":[{"id":"occ_a","rev":3,"label":"Tedarik","start":1800000900,"end":1800002700,
  "state":"scheduled","dismissed":false,"snooze_until":null,
  "alerts":[{"id":"a15","at":1800000000,"type":"prep"},{"id":"a05","at":1800000600,"type":"soon"},{"id":"a01","at":1800000840,"type":"urgent"},{"id":"a00","at":1800000900,"type":"start"}]}],
  "commands":[]
}
```

- Program en çok 24 saat, kapasite örneğin 32 olay. Yükü ölç, aşım varsa sayfalama veya sunucuda pencereyi kısalt ve kapsamı webde göster. Yeni tam programı uzunluk, şema, sürüm, zaman, olası yinelenme açısından doğrula ve atomik değiştir. Kısmi yanıtı etkinleştirme. 304'te sunucunun yenilenmiş geçerlilik başlığını kullan. NVS'ye her sorguda yazma. Süre dolunca eski uyarı çalma. Son başarılı eşitleme zamanı ve çevrimdışı olma riskini iki tarafta göster. Erişim kaldırıldığında çevrimdışı kart bunu ilk bağlantıda öğrenebilir.
- LCD başlığı varsayılan “Toplanti”. Açık tercihle kısa güvenli rumuz ver. Mülakat ve özel olayda daima genel başlık. Kartta ses, katılımcı, transkript, davet bağlantısı veya şirket sırları bulunmasın. Sunucu Türkçe karakterleri ASCII'ye çevirsin, satır başına 16 karakter sınırı ve boşlukla temizleme uygula.
- POST /api/v1/device/events gövdesi örneği {"event_id":"evt_7","occurrence_id":"occ_a","alert_id":"a05","revision":42,"kind":"played","at":1800000600}. Türler received, played, muted, dismissed, snoozed, marked, failed. Fiziksel çıkışı çalıştıran kodun bildirimi, sesi insanın duyduğunun kanıtı değildir. Kimlik ile tekilleştir. Cevap kaybolursa aynı kimlikle yeniden gönder. Çevrimdışı makbuzları sınırlı kuyrukta sakla. GET veya heartbeat ile RSSI, firmware, saat geçerliliği, son uygulanan revizyon ve LCD durumu ilet. Webde son görülme ve son program teslimi ayrı olsun.
- Webdeki “Test et”, “Sustur” ve “5 dk ertele” eylemleri hedef cihaza, olaya ve son kullanma zamanına bağlı kimlikli komut üretsin. Keyfî frekans, sınırsız süre veya uzaktan kod çalıştırma yok. Test en fazla bir kısa bip, süre 30 sn. Bekleyen, uygulandı, zaman aşımı durumlarını açık göster. İptal ve sessiz saatler kuyruğa alınmış testi de engellesin.

## Varsayılan davranış

| An | LCD örneği | Yeşil / kırmızı | Ses |
|---|---|---|---|
| Boş | Bugun / Plan yok | Kapalı / kapalı | Yok |
| 15 dk kala | Tedarik / 15 dk kaldi | Sabit / kapalı | Yok |
| 5 dk kala | Tedarik / 05 dk kaldi | Yavaş yanıp söner / kapalı | 1 kısa bip |
| 1 dk kala | Tedarik / 01 dk kaldi | Kapalı / yavaş yanıp söner | 2 kısa bip |
| Başlangıç | Tedarik / Basliyor | Kapalı / sabit | 3 kısa bip, tek sefer |
| Canlı | Toplanti suruyor / Kalan 18 dk | Kapalı / sabit | Yok |
| Bitti | Toplanti bitti / Ozeti incele | Kısa yeşil / kapalı | Yok |

- Çıkış döngüsünü millis() ile bloklamadan kur. Ağ işini ayrı görevde çalıştır. Ses dizisi örneğin 120 ms açık, 140 ms kapalı. Sessiz saat, webden susturma ve canlı görüşme sesleri bastırsın. Çakışan iki başlangıçta bir dizi ve “2 toplanti” göster. Toplantı zamanı gelmesi canlı durumunu kendiliğinden başlatmaz. Başlangıç uyarısı bitince plan saatini göster.
- Kısa GPKEY basışı mevcut olayı susturur. 1,5 saniye uzun basış beş dakika erteler, toplantı bitişini geçerse reddeder. 35 ms debounce ve basış başına tek eylem uygula. Erteleme boyunca normal bipleri bastır. Erteleme zamanı geldiğinde tek bildirim üret. Canlı görüşmede kullanıcının seçimiyle kısa basış özel zaman damgası ekleyebilir. Bu durumda LCD “Not eklendi” veya çevrimdışıyken “Not bekliyor” yazsın. Zaman damgası kayıt başlatmaz.
- Kimliği gerçekleşmiş alarmı yeniden başlatmada tekrarlama. Saat değişmedikçe etiket düzenlemesi alarm kimliklerini yenilemesin. Gecikmede en fazla 20 saniye tolerans uygula. Daha eski alarmı atla. İnternetsizken önbellekte geçerli program ve geçerli saat varsa çalış. İptal bilgisi ulaşmadıysa eski alarm çalabilir. Cihaz ekranında bu sınırı açıkla.
- İlk geliştirmede terminal simülatörüyle aynı eşleştirme, program ve makbuz akışını test et. Webde 60 saniyelik hızlandırılmış demo sun. Gerçek zamanlı cihazlardan izole et, simülasyon etiketini her zaman göster. Fiziksel ses testi yalnız açık kullanıcı eylemiyle mümkün olsun.
