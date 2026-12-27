/*
 * MindMeet AI • Masaüstü Toplantı Saati (MindMeetClock.ino)
 * Takım: Sınır Tanımazlar
 *
 * Hedef Kart: Klasik Deneyap Kart (FQBN: deneyap:esp32:deneyapkart, core 2.0.1)
 * Derleme komutu:
 *   arduino-cli compile --fqbn deneyap:esp32:deneyapkart firmware/MindMeetClock
 *
 * Mimari:
 * - Çekirdek 0 (FreeRTOS networkTask): Wi-Fi, SNTP, HTTPS eşleştirme, ETag/304 program yoklaması,
 *   artan geri çekilme (backoff+jitter) ve çevrimdışı makbuz kuyruğu boşaltma.
 * - Çekirdek 1 (loop): millis() ile tamamen bloklamasız LED, pasif buzzer (120ms/140ms),
 *   16x2 I2C LCD güncellemesi ve 35ms debounce GPKEY (kısa=sustur/işaret, 1.5s uzun=5dk ertele).
 */

#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <time.h>

#include "board_config.h"
#include "alarm_logic.h"
#include "lcd_ui.h"
#include "net_client.h"

using namespace mindmeet_fw;

// Paylaşılan durum (FreeRTOS mutex ile korunur)
static SemaphoreHandle_t gMutex = nullptr;
static ScheduleDoc gSchedule;
static ConsumedStore gConsumed;
static MindMeetLcd gLcd;
static MindMeetNetClient gNet;

static ReceiptItem gReceiptQueue[MM_OFFLINE_RECEIPT_QUEUE];
static uint8_t gReceiptHead = 0;
static uint8_t gReceiptTail = 0;
static uint32_t gEventSeq = 1;

// Bloklamasız buzzer durum makinesi
static uint8_t gBeepsRemaining = 0;
static bool gBuzzerOn = false;
static unsigned long gBuzzerNextMs = 0;

// GPKEY debounce & kısa/uzun basış durumu
static bool gBtnLastRaw = false;
static bool gBtnStable = false;
static unsigned long gBtnDebounceMs = 0;
static unsigned long gBtnPressStartMs = 0;
static bool gBtnLongHandled = false;

// Geçici LCD bildirimi ("Not eklendi", "Ertelendi", vb.)
static char gToastL1[17] = {0};
static char gToastL2[17] = {0};
static unsigned long gToastUntilMs = 0;

// Kurulum AP modu (yalnız yapılandırma yokken veya açılış sonrası komutla)
static bool gSetupMode = false;
static unsigned long gSetupStartMs = 0;
static WebServer* gSetupServer = nullptr;

// --- Donanım Yardımcıları ---

static void setLedPin(uint8_t pin, bool on) {
  digitalWrite(pin, MM_LED_ACTIVE_HIGH ? (on ? HIGH : LOW) : (on ? LOW : HIGH));
}

static void applyLedPattern(uint8_t pin, LedPattern p, unsigned long nowMs) {
  switch (p) {
    case LedPattern::Off:
      setLedPin(pin, false);
      break;
    case LedPattern::Solid:
      setLedPin(pin, true);
      break;
    case LedPattern::SlowBlink:
      setLedPin(pin, ((nowMs / MM_LED_BLINK_MS) % 2) == 0);
      break;
    case LedPattern::ShortPulse:
      setLedPin(pin, (nowMs % 3000UL) < 250UL);
      break;
  }
}

static void buzzerTone(bool on) {
#if MM_BUZZER_IS_PASSIVE
#if defined(ESP_ARDUINO_VERSION_MAJOR) && (ESP_ARDUINO_VERSION_MAJOR >= 3)
  if (on) ledcWriteTone(MM_BUZZER_PIN, MM_BUZZER_FREQ_HZ);
  else ledcWriteTone(MM_BUZZER_PIN, 0);
#else
  // Deneyap Core 2.0.1 (Arduino-ESP32 2.x kanal tabanlı LEDC)
  if (on) ledcWriteTone(MM_BUZZER_LEDC_CHANNEL, MM_BUZZER_FREQ_HZ);
  else ledcWriteTone(MM_BUZZER_LEDC_CHANNEL, 0);
#endif
#else
  digitalWrite(MM_BUZZER_PIN, on ? HIGH : LOW);
#endif
}

static void triggerBeeps(uint8_t count) {
  if (count == 0) return;
  if (count > 3) count = 3;
  if (gBeepsRemaining == 0 && !gBuzzerOn) {
    gBeepsRemaining = count;
    gBuzzerOn = true;
    buzzerTone(true);
    gBuzzerNextMs = millis() + MM_BEEP_ON_MS;
  }
}

static void tickBuzzer(unsigned long nowMs) {
  if (!gBuzzerOn && gBeepsRemaining == 0) return;
  if ((long)(nowMs - gBuzzerNextMs) < 0) return;

  if (gBuzzerOn) {
    buzzerTone(false);
    gBuzzerOn = false;
    if (gBeepsRemaining > 0) --gBeepsRemaining;
    gBuzzerNextMs = nowMs + MM_BEEP_OFF_MS;
  } else if (gBeepsRemaining > 0) {
    buzzerTone(true);
    gBuzzerOn = true;
    gBuzzerNextMs = nowMs + MM_BEEP_ON_MS;
  }
}

static void showToast(const char* l1, const char* l2, unsigned long durMs = 2500UL) {
  copy16(gToastL1, l1);
  copy16(gToastL2, l2);
  gToastUntilMs = millis() + durMs;
}

static void enqueueReceiptLocked(
    const char* occId,
    const char* alertId,
    const char* cmdId,
    int32_t rev,
    const char* kind,
    int64_t atEpoch) {
  uint8_t nextTail = static_cast<uint8_t>((gReceiptTail + 1) % MM_OFFLINE_RECEIPT_QUEUE);
  if (nextTail == gReceiptHead) {
    // Kuyruk doluysa en eski makbuzu düşür (sınırlı bellek)
    gReceiptHead = static_cast<uint8_t>((gReceiptHead + 1) % MM_OFFLINE_RECEIPT_QUEUE);
  }
  ReceiptItem& r = gReceiptQueue[gReceiptTail];
  memset(&r, 0, sizeof(r));
  snprintf(r.event_id, sizeof(r.event_id), "fw_%lu_%lu", (unsigned long)atEpoch, (unsigned long)(gEventSeq++));
  if (occId) strncpy(r.occurrence_id, occId, sizeof(r.occurrence_id) - 1);
  if (alertId) strncpy(r.alert_id, alertId, sizeof(r.alert_id) - 1);
  if (cmdId) strncpy(r.command_id, cmdId, sizeof(r.command_id) - 1);
  r.revision = rev;
  strncpy(r.kind, kind, sizeof(r.kind) - 1);
  r.at = atEpoch;
  gReceiptTail = nextTail;
}

static int64_t getEpochNow(bool& clockOk) {
  time_t now = time(nullptr);
  clockOk = (now >= 1700000000L);
  return static_cast<int64_t>(now);
}

// --- Yerel Seri Port / Geçici Parolalı Kurulum Ağı ---

static void handleSerialConfig() {
  if (!Serial.available()) return;
  String line = Serial.readStringUntil('\n');
  line.trim();
  // Biçim: CONFIG|WIFI_SSID|WIFI_PASS|https://mindmeet.alanadiniz.com
  if (line.startsWith("CONFIG|")) {
    int p1 = line.indexOf('|', 7);
    int p2 = line.indexOf('|', p1 + 1);
    if (p1 > 7 && p2 > p1) {
      String ssid = line.substring(7, p1);
      String pass = line.substring(p1 + 1, p2);
      String url = line.substring(p2 + 1);
      gNet.saveWifiAndApi(ssid, pass, url);
      Serial.println("[CONFIG] Wi-Fi ve sunucu kaydedildi (sifre loglanmadi). Yeniden baslatiliyor...");
      delay(300);
      ESP.restart();
    }
  } else if (line == "RESET_PAIR") {
    gNet.clearCredentialsAndCache();
    Serial.println("[CONFIG] Cihaz kimligi ve onbellek temizlendi.");
  }
}

static void startTimedSetupAp() {
  if (gSetupMode) return;
  gSetupMode = true;
  gSetupStartMs = millis();

  // Rastgele 8 karakterli geçici kurulum parolası (repoda sabit parola YOK)
  uint32_t rnd = esp_random();
  char apPass[12];
  snprintf(apPass, sizeof(apPass), "MM%06lX", (unsigned long)(rnd & 0xFFFFFF));
  char apSsid[24];
  snprintf(apSsid, sizeof(apSsid), "MindMeet-%04X", (unsigned int)(rnd & 0xFFFF));

  WiFi.mode(WIFI_AP);
  WiFi.softAP(apSsid, apPass);

  gSetupServer = new WebServer(80);
  gSetupServer->on("/", HTTP_GET, []() {
    gSetupServer->send(
        200,
        "text/html",
        "<html><body><h3>MindMeet Masa Saati Kurulum</h3>"
        "<form method='POST' action='/save'>"
        "Wi-Fi SSID: <input name='ssid'/><br/>"
        "Wi-Fi Sifre: <input name='pass' type='password'/><br/>"
        "HTTPS Sunucu: <input name='url' placeholder='https://mindmeet.example.com'/><br/>"
        "<button type='submit'>Kaydet</button></form></body></html>");
  });
  gSetupServer->on("/save", HTTP_POST, []() {
    String s = gSetupServer->arg("ssid");
    String p = gSetupServer->arg("pass");
    String u = gSetupServer->arg("url");
    if (s.length() > 0 && u.startsWith("https://")) {
      gNet.saveWifiAndApi(s, p, u);
      gSetupServer->send(200, "text/plain", "Kaydedildi. Cihaz yeniden baslatiliyor.");
      delay(400);
      ESP.restart();
    } else {
      gSetupServer->send(400, "text/plain", "Gecerli SSID ve https:// adresi gerekli.");
    }
  });
  gSetupServer->begin();
  gLcd.show(apSsid, apPass);
  Serial.printf("[SETUP-AP] 5 dk kurulum agi acildi: SSID=%s (192.168.4.1)\n", apSsid);
}

// --- Çekirdek 0: Ağ & SNTP & Eşleştirme Görevi ---

static void networkTask(void* /*pv*/) {
  unsigned long backoffMs = 2000UL;
  unsigned long nextPollMs = 0;

  for (;;) {
    if (gSetupMode) {
      vTaskDelay(pdMS_TO_TICKS(500));
      continue;
    }

    if (gNet.wifiSsid.length() == 0 || gNet.apiBaseUrl.length() < 8) {
      vTaskDelay(pdMS_TO_TICKS(1000));
      continue;
    }

    if (WiFi.status() != WL_CONNECTED) {
      WiFi.mode(WIFI_STA);
      WiFi.begin(gNet.wifiSsid.c_str(), gNet.wifiPass.c_str());
      unsigned long waitStart = millis();
      while (WiFi.status() != WL_CONNECTED && (millis() - waitStart) < 15000UL) {
        vTaskDelay(pdMS_TO_TICKS(250));
      }
      if (WiFi.status() == WL_CONNECTED) {
        configTime(0, 0, "pool.ntp.org", "time.nist.gov");
        backoffMs = 2000UL;
      } else {
        uint32_t jitter = esp_random() % 1000UL;
        vTaskDelay(pdMS_TO_TICKS(backoffMs + jitter));
        backoffMs = min(backoffMs * 2UL, 60000UL);
        continue;
      }
    }

    // Eşleştirme akışı (cihaz belirteci yoksa)
    if (gNet.deviceToken.length() == 0) {
      if (gNet.pendingUserCode.length() == 0) {
        gNet.startPairing();
      } else {
        gNet.pollPairing();
      }
      vTaskDelay(pdMS_TO_TICKS(3000));
      continue;
    }

    // Çevrimdışı makbuz kuyruğunu gönder
    while (true) {
      ReceiptItem item;
      bool hasItem = false;
      if (xSemaphoreTake(gMutex, pdMS_TO_TICKS(100)) == pdTRUE) {
        if (gReceiptHead != gReceiptTail) {
          item = gReceiptQueue[gReceiptHead];
          hasItem = true;
        }
        xSemaphoreGive(gMutex);
      }
      if (!hasItem) break;
      if (gNet.sendReceipt(item)) {
        if (xSemaphoreTake(gMutex, pdMS_TO_TICKS(100)) == pdTRUE) {
          gReceiptHead = static_cast<uint8_t>((gReceiptHead + 1) % MM_OFFLINE_RECEIPT_QUEUE);
          xSemaphoreGive(gMutex);
        }
      } else {
        break;
      }
    }

    // Program yoklaması (normal 60 sn, sıradaki olay 15 dk içindeyse 10 sn)
    unsigned long nowMs = millis();
    if ((long)(nowMs - nextPollMs) >= 0) {
      bool clkOk = false;
      int64_t ep = getEpochNow(clkOk);
      ScheduleDoc localCopy;
      int32_t appliedRev = 0;
      if (xSemaphoreTake(gMutex, pdMS_TO_TICKS(100)) == pdTRUE) {
        localCopy = gSchedule;
        appliedRev = gSchedule.revision;
        xSemaphoreGive(gMutex);
      }

      PendingCommand cmd;
      bool hasCmd = false;
      int status = gNet.fetchSchedule(localCopy, cmd, hasCmd, clkOk, gLcd.present, appliedRev);

      if (status == 200 || status == 304) {
        backoffMs = 2000UL;
        if (xSemaphoreTake(gMutex, pdMS_TO_TICKS(200)) == pdTRUE) {
          gSchedule = localCopy;
          if (status == 200) {
            enqueueReceiptLocked("", "", "", gSchedule.revision, "received", ep);
          }
          if (hasCmd && strcmp(cmd.type, "test") == 0 && clkOk && ep <= cmd.expires_at) {
            if (!gSchedule.muted && !isQuietAt(gSchedule, ep)) {
              triggerBeeps(1);
              enqueueReceiptLocked("", "test", cmd.id, gSchedule.revision, "played", ep);
            } else {
              enqueueReceiptLocked("", "test", cmd.id, gSchedule.revision, "muted", ep);
            }
          }
          xSemaphoreGive(gMutex);
        }

        // Sonraki yoklama aralığını hesapla
        unsigned long interval = MM_POLL_NORMAL_MS;
        for (uint8_t i = 0; i < localCopy.event_count; ++i) {
          int64_t rem = localCopy.events[i].start - ep;
          if (rem >= -60 && rem <= 900) {
            interval = MM_POLL_SOON_MS;
            break;
          }
        }
        nextPollMs = millis() + interval;
      } else if (status == 401) {
        if (xSemaphoreTake(gMutex, pdMS_TO_TICKS(200)) == pdTRUE) {
          memset(&gSchedule, 0, sizeof(gSchedule));
          xSemaphoreGive(gMutex);
        }
        nextPollMs = millis() + 3000UL;
      } else {
        // 5xx veya ağ hatası: mevcut geçerli program KORUNUR, üstel geri çekilme + sapma
        uint32_t jitter = esp_random() % 1500UL;
        nextPollMs = millis() + backoffMs + jitter;
        backoffMs = min(backoffMs * 2UL, 60000UL);
      }
    }

    vTaskDelay(pdMS_TO_TICKS(250));
  }
}

// --- GPKEY Kısa & Uzun Basış ---

static void handleButton(unsigned long nowMs, const EvalOutput& evOut, int64_t epNow, bool clkOk) {
  bool rawPressed = (digitalRead(MM_BTN_PIN) == (MM_BTN_ACTIVE_LOW ? LOW : HIGH));
  if (rawPressed != gBtnLastRaw) {
    gBtnLastRaw = rawPressed;
    gBtnDebounceMs = nowMs;
  }
  if ((nowMs - gBtnDebounceMs) < MM_BTN_DEBOUNCE_MS) return;

  if (rawPressed != gBtnStable) {
    gBtnStable = rawPressed;
    if (gBtnStable) {
      gBtnPressStartMs = nowMs;
      gBtnLongHandled = false;
    } else if (!gBtnLongHandled) {
      // KISA BASIŞ: Canlı görüşmede işaret veya aktif olayı sustur
      if (xSemaphoreTake(gMutex, pdMS_TO_TICKS(100)) == pdTRUE) {
        if (evOut.any_live && gNet.liveBookmarkMode) {
          enqueueReceiptLocked(evOut.active_occ_id, "", "", gSchedule.revision, "marked", epNow);
          showToast(WiFi.status() == WL_CONNECTED ? "Not eklendi" : "Not bekliyor", "Zaman damgasi");
        } else if (evOut.active_occ_id[0]) {
          for (uint8_t i = 0; i < gSchedule.event_count; ++i) {
            if (strcmp(gSchedule.events[i].id, evOut.active_occ_id) == 0) {
              gSchedule.events[i].dismissed = true;
              break;
            }
          }
          enqueueReceiptLocked(evOut.active_occ_id, "", "", gSchedule.revision, "dismissed", epNow);
          showToast("Olay susturuldu", "GPKEY kisa basis");
        }
        xSemaphoreGive(gMutex);
      }
    }
  } else if (gBtnStable && !gBtnLongHandled && (nowMs - gBtnPressStartMs) >= MM_BTN_LONG_PRESS_MS) {
    gBtnLongHandled = true;
    // UZUN BASIŞ (1.5s): 5 dk ertele (bitişi geçerse reddet); yapılandırma yoksa kurulum ağı aç
    if (gNet.wifiSsid.length() == 0) {
      startTimedSetupAp();
      return;
    }
    if (clkOk && evOut.active_occ_id[0] && xSemaphoreTake(gMutex, pdMS_TO_TICKS(100)) == pdTRUE) {
      for (uint8_t i = 0; i < gSchedule.event_count; ++i) {
        if (strcmp(gSchedule.events[i].id, evOut.active_occ_id) == 0) {
          if (canSnoozeEvent(gSchedule.events[i], epNow, MM_SNOOZE_DURATION_SEC)) {
            gSchedule.events[i].snooze_until = epNow + MM_SNOOZE_DURATION_SEC;
            enqueueReceiptLocked(evOut.active_occ_id, "", "", gSchedule.revision, "snoozed", epNow);
            showToast("5 dk ertelendi", gSchedule.events[i].label);
          } else {
            showToast("Erteleme reddi", "Bitis saati yakin");
          }
          break;
        }
      }
      xSemaphoreGive(gMutex);
    }
  }
}

void setup() {
  Serial.begin(115200);
  delay(150);
  Serial.println("\n=== MindMeet AI Masa Saati (" MINDMEET_FIRMWARE_VERSION ") ===");

  pinMode(MM_LED_RED_PIN, OUTPUT);
  pinMode(MM_LED_GREEN_PIN, OUTPUT);
  setLedPin(MM_LED_RED_PIN, false);
  setLedPin(MM_LED_GREEN_PIN, false);
  pinMode(MM_BTN_PIN, MM_BTN_ACTIVE_LOW ? INPUT_PULLUP : INPUT);

#if MM_BUZZER_IS_PASSIVE
#if defined(ESP_ARDUINO_VERSION_MAJOR) && (ESP_ARDUINO_VERSION_MAJOR >= 3)
  ledcAttach(MM_BUZZER_PIN, MM_BUZZER_FREQ_HZ, 8);
  ledcWriteTone(MM_BUZZER_PIN, 0);
#else
  ledcSetup(MM_BUZZER_LEDC_CHANNEL, MM_BUZZER_FREQ_HZ, 8);
  ledcAttachPin(MM_BUZZER_PIN, MM_BUZZER_LEDC_CHANNEL);
  ledcWriteTone(MM_BUZZER_LEDC_CHANNEL, 0);
#endif
#else
  pinMode(MM_BUZZER_PIN, OUTPUT);
  digitalWrite(MM_BUZZER_PIN, LOW);
#endif

  gLcd.begin();
  gLcd.show("MindMeet AI", "Baslatiliyor...");

  gMutex = xSemaphoreCreateMutex();
  memset(&gSchedule, 0, sizeof(gSchedule));
  gNet.loadConfig();
  gNet.loadConsumed(gConsumed);

  if (gNet.wifiSsid.length() == 0) {
    gLcd.show("Kurulum gerekli", "Uzun bas / Seri");
  }

  xTaskCreatePinnedToCore(networkTask, "mm_net", 8192, nullptr, 1, nullptr, 0);
}

void loop() {
  unsigned long nowMs = millis();
  handleSerialConfig();

  if (gSetupMode) {
    if (gSetupServer) gSetupServer->handleClient();
    if ((nowMs - gSetupStartMs) > MM_SETUP_AP_TIMEOUT_MS) {
      WiFi.softAPdisconnect(true);
      gSetupMode = false;
      ESP.restart();
    }
    return;
  }

  tickBuzzer(nowMs);

  bool clkOk = false;
  int64_t epNow = getEpochNow(clkOk);

  EvalOutput evalOut;
  memset(&evalOut, 0, sizeof(evalOut));
  bool consumedChanged = false;

  if (gNet.deviceToken.length() == 0 && gNet.pendingUserCode.length() > 0) {
    // Eşleştirme bekleniyor — LCD YALNIZ 8 karakterli kullanıcı kodunu gösterir!
    gLcd.show("Eslestirme kodu:", gNet.pendingUserCode.c_str());
    applyLedPattern(MM_LED_GREEN_PIN, LedPattern::SlowBlink, nowMs);
    applyLedPattern(MM_LED_RED_PIN, LedPattern::Off, nowMs);
    return;
  }

  if (xSemaphoreTake(gMutex, pdMS_TO_TICKS(50)) == pdTRUE) {
    uint8_t prevCount = gConsumed.count;
    uint8_t prevHead = gConsumed.head;
    evalOut = evaluateSchedule(gSchedule, epNow, clkOk, gConsumed);
    consumedChanged = (gConsumed.count != prevCount || gConsumed.head != prevHead);
    if (evalOut.fired_alert && evalOut.beeps > 0) {
      triggerBeeps(evalOut.beeps);
      enqueueReceiptLocked(evalOut.fired_occ_id, evalOut.fired_alert_id, "", gSchedule.revision, "played", epNow);
    }
    xSemaphoreGive(gMutex);
  }

  if (consumedChanged) {
    gNet.saveConsumed(gConsumed);
  }

  handleButton(nowMs, evalOut, epNow, clkOk);

  applyLedPattern(MM_LED_GREEN_PIN, evalOut.green_led, nowMs);
  applyLedPattern(MM_LED_RED_PIN, evalOut.red_led, nowMs);

  if ((long)(gToastUntilMs - nowMs) > 0) {
    gLcd.show(gToastL1, gToastL2);
  } else {
    gLcd.show(evalOut.lcd_line1, evalOut.lcd_line2);
  }
}
