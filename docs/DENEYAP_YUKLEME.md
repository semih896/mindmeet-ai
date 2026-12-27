# MindMeet AI • Deneyap Kart Donanım ve Yükleme Kılavuzu

## 1. Doğrulanmış Yazılım Sürümleri

Bu proje aşağıdaki kilitli sürümlerle `arduino-cli` üzerinden gerçek hedef için derlenerek doğrulanmıştır:

| Bileşen | Değer / Sürüm |
|---|---|
| Hedef Kart | Klasik Deneyap Kart (DYDK) |
| FQBN | `deneyap:esp32:deneyapkart` |
| Kart Çekirdeği | `deneyap:esp32` **2.0.1** (Arduino-ESP32 2.x kanal tabanlı LEDC API) |
| Kütüphane 1 | `LiquidCrystal I2C` **1.1.2** |
| Kütüphane 2 | `ArduinoJson` **7.3.1** |
| Firmware | `firmware/MindMeetClock/MindMeetClock.ino` (`1.0.0-dydk`) |

> **Önemli:** Fiziksel Deneyap Kart bu oturumda bağlı olmadığı için gerçek kart üzerinde yükleme ve fiziksel ses/LCD gözlemi **elde test bekliyor** olarak işaretlenmiştir. Derleme çıktısı (`Sketch uses 1002069 bytes (76%)`) ve 16 donanım senaryosu C++ birim testleri geçmiştir.

## 2. Kablolama ve Elektriksel Güvenlik (Besleme Kesikken Bağlayın!)

Deneyap Kart pinleri **5 V toleranslı DEĞİLDİR.**

| Kart Etiketi | Donanım | Bağlantı Kuralı |
|---|---|---|
| `D0` (`PWM0`, GPIO23) | Pasif buzzer sürücüsü | 3,3 V uyumlu sürücü modülünün sinyal pini. Akımı bilinmeyen buzzer'ı doğrudan GPIO'dan beslemeyin. |
| `D1` (GPIO22) | Kırmızı LED | `D1 → 330 Ω direnç → LED anot`, `katot → GND` |
| `D4` (GPIO21) | Yeşil LED | `D4 → ayrı 330 Ω direnç → LED anot`, `katot → GND` |
| `SDA` (`D10`, GPIO4) | 16×2 I²C LCD SDA | 3,3 V uyumlu hat; LCD 5 V pull-up kullanıyorsa çift yönlü I²C seviye dönüştürücü (LV=3,3 V, HV=5 V, ortak GND) |
| `SCL` (`D11`, GPIO15) | 16×2 I²C LCD SCL | Seviye dönüştürücünün ayrı kanalı |
| `GND` | Ortak toprak | Kart, LCD, seviye dönüştürücü ve buzzer sürücüsünün GND hatlarını birleştirin |
| `GPKEY` (`D8`, GPIO0) | Dahili buton | Çalışma sırasında aktif düşük. **Açılışta basılı tutmayın.** |

- Dahili IMU `0x6A` adresindedir; `lcd_ui.h` I²C taramasında `0x6A`'yı otomatik atlar.
- Dahili mavi LED (`LED_BUILTIN = GPIO4 = SDA`) I²C hattını paylaşır; uyarı için kullanılmaz.
- LCD bağlı değilse veya arızalıysa kart çökmez; seri tanı ve LED/buzzer görevleri sürer.
- 1A, 1A v2, Mini veya G kartı kullanıyorsanız pinleri `firmware/MindMeetClock/board_config.h` dosyasından kartın resmi pin şemasına göre güncelleyin.

## 3. Arduino CLI veya Arduino IDE ile Derleme ve Yükleme

### Derleme (doğrulama)
```bash
arduino-cli compile --fqbn deneyap:esp32:deneyapkart firmware/MindMeetClock
```

### Fiziksel Karta Yükleme (kullanıcı onayı ve bağlı kart ile)
1. Kartı USB ile bağlayın ve portu bulun (`arduino-cli board list`).
2. Yükleyin:
   ```bash
   arduino-cli upload -p <COM_VEYA_TTY_PORT> --fqbn deneyap:esp32:deneyapkart firmware/MindMeetClock
   ```

## 4. İlk Wi-Fi Kurulumu ve Eşleştirme (Repoda Parola Yok!)

İki güvenli kurulum yöntemi vardır:
1. **Seri Port (115200 baud):** Seri monitörden tek satır gönderin:
   ```
   CONFIG|<WIFI_ADI>|<WIFI_PAROLASI>|https://mindmeet.alanadiniz.com
   ```
2. **Geçici Parolalı Kurulum Ağı:** Yapılandırma yokken `GPKEY` düğmesine 1,5 sn uzun basın. Kart 5 dakika süreli `MindMeet-XXXX` erişim noktası ve rastgele parola açar (`192.168.4.1`).

Ağa bağlanınca kart SNTP ile saati doğrular, `POST /api/v1/device/pair/start` çağırır ve LCD'de yalnızca **8 karakterli kullanıcı kodunu** gösterir. Web uygulamasında `/cihazlar → Cihaz eşleştir` ekranına bu kodu girin.

## 5. TLS Sertifika Yenileme ve NVS Şifreleme

- `firmware/MindMeetClock/certs.h` dosyasında `ISRG Root X1` (Let's Encrypt, geçerlilik 2035) bulunur. Özel kurum CA'sı kullanıyorsanız PEM gövdesini `certs.h` içinde güncelleyip yeniden derleyin. `setInsecure()` asla kullanılmaz.
- Fiziksel çalınma/okuma tehdidine karşı ESP-IDF / Arduino ESP32 NVS Encryption (Flash Encryption + `nvs_keys` bölümü) etkinleştirilerek `Preferences` ("mindmeet" ad alanı) içindeki `dev_token` ve Wi-Fi bilgileri şifrelenebilir.

## 6. Terminal Simülatörü (Fiziksel Kart Olmadan Doğrulama)

```bash
# İzole 60 sn hızlandırılmış demo
python tools/device-sim/sim.py --demo-60s

# Canlı yerel API ile gerçek eşleştirme ve makbuz döngüsü
python tools/device-sim/sim.py --api http://127.0.0.1:8000 --pair
```
