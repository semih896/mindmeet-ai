#pragma once
/*
 * MindMeet AI • Deneyap Kart Donanım Profili (board_config.h)
 *
 * Varsayılan hedef: Klasik Deneyap Kart (DYDK)
 * FQBN: deneyap:esp32:deneyapkart
 * Çekirdek sürümü: deneyap:esp32 2.0.1 (Arduino-ESP32 2.x LEDC kanal API'si)
 *
 * GÜVENLİK UYARISI:
 * - Deneyap Kart pinleri 5 V toleranslı DEĞİLDİR. Tüm bağlantıları besleme kesikken yapın.
 * - D1 (kırmızı LED) ve D4 (yeşil LED) için ayrı 330 Ohm seri direnç kullanın (anot -> direnç -> pin, katot -> GND).
 * - Pasif buzzer'ı doğrudan GPIO'dan değil, 3,3 V uyumlu sürücü modülü üzerinden D0/PWM0 pinine bağlayın.
 * - 5 V pull-up kullanan 16x2 I2C LCD modüllerinde mutlaka çift yönlü I2C seviye dönüştürücü kullanın
 *   (LV = 3,3 V, HV = 5 V, ortak GND).
 * - Dahili IMU 0x6A adresindedir; I2C taramasında 0x6A LCD olarak kabul edilmez.
 * - Dahili mavi LED (LED_BUILTIN = GPIO4 = SDA) I2C veri hattını paylaşır; uyarı için kullanılmaz.
 * - 1A, 1A v2, Mini ve G kartları için pin eşlemesini kendi kart şemanıza göre aşağıdan güncelleyin.
 */

#include <Arduino.h>

#define MINDMEET_FIRMWARE_VERSION "1.0.0-dydk"
#define MINDMEET_BOARD_PROFILE "DYDK"

// Pin etiketleri (D0 = GPIO23, GPIO0 DEĞİLDİR! D8/GPKEY = GPIO0)
#ifndef MM_BUZZER_PIN
#define MM_BUZZER_PIN D0
#endif

#ifndef MM_BUZZER_IS_PASSIVE
#define MM_BUZZER_IS_PASSIVE 1  // 1: Pasif buzzer (PWM), 0: Aktif buzzer (HIGH/LOW)
#endif

#ifndef MM_BUZZER_FREQ_HZ
#define MM_BUZZER_FREQ_HZ 2400
#endif

#ifndef MM_BUZZER_LEDC_CHANNEL
#define MM_BUZZER_LEDC_CHANNEL 0
#endif

#ifndef MM_LED_RED_PIN
#define MM_LED_RED_PIN D1
#endif

#ifndef MM_LED_GREEN_PIN
#define MM_LED_GREEN_PIN D4
#endif

#ifndef MM_LED_ACTIVE_HIGH
#define MM_LED_ACTIVE_HIGH 1
#endif

#ifndef MM_BTN_PIN
#define MM_BTN_PIN GPKEY  // D8 (aktif düşük; açılışta basılı tutmayın)
#endif

#ifndef MM_BTN_ACTIVE_LOW
#define MM_BTN_ACTIVE_LOW 1
#endif

#ifndef MM_I2C_SDA_PIN
#define MM_I2C_SDA_PIN SDA  // D10
#endif

#ifndef MM_I2C_SCL_PIN
#define MM_I2C_SCL_PIN SCL  // D11
#endif

// Dahili IMU adresi (LSM6DSM) — LCD taramasında daima atlanır
#define MM_BUILTIN_IMU_ADDR 0x6A

// Opsiyonel harici pilli RTC (DS3231) profili — varsayılan 0 (SNTP kullanır)
#ifndef MM_ENABLE_EXTERNAL_RTC
#define MM_ENABLE_EXTERNAL_RTC 0
#endif

// Zamanlama ve limitler (DENEYAP.md)
#define MM_MAX_EVENTS 32
#define MM_MAX_ALERTS_PER_EVENT 6
#define MM_MAX_QUIET_WINDOWS 8
#define MM_MAX_COMMANDS 4
#define MM_OFFLINE_RECEIPT_QUEUE 32
#define MM_MAX_CONSUMED_IDS 64

#define MM_BTN_DEBOUNCE_MS 35UL
#define MM_BTN_LONG_PRESS_MS 1500UL
#define MM_BEEP_ON_MS 120UL
#define MM_BEEP_OFF_MS 140UL
#define MM_LED_BLINK_MS 500UL
#define MM_LATE_TOLERANCE_SEC 20
#define MM_SNOOZE_DURATION_SEC 300
#define MM_POLL_NORMAL_MS 60000UL
#define MM_POLL_SOON_MS 10000UL
#define MM_SETUP_AP_TIMEOUT_MS 300000UL  // 5 dk süreli kurulum ağı
