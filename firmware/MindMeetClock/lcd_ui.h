#pragma once
/*
 * MindMeet AI • 16x2 I2C LCD Yöneticisi (lcd_ui.h)
 *
 * - I2C taraması yapar; 0x6A dahili IMU adresini asla LCD sanmaz.
 * - 0x27 ve 0x3F adaylarını öncelikli tarar, diğer PCF8574 adreslerini de yoklar.
 * - LCD bağlı değilse çökmeden seri tanı ve LED/buzzer çalışmasını sürdürür.
 * - Satırları 16 karaktere boşlukla doldurur; ekranda eski karakter kalmaz.
 */

#include <Arduino.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include "board_config.h"

class MindMeetLcd {
 public:
  bool present = false;
  uint8_t address = 0;

  bool begin() {
    Wire.begin(MM_I2C_SDA_PIN, MM_I2C_SCL_PIN);
    Wire.setClock(100000);
    address = scanForLcd();
    if (address == 0) {
      present = false;
      Serial.println("[LCD] 16x2 I2C LCD bulunamadi (0x6A IMU atlandi). LED ve buzzer gorevleri suruyor.");
      return false;
    }
    lcd_ = new LiquidCrystal_I2C(address, 16, 2);
    lcd_->init();
    lcd_->backlight();
    lcd_->clear();
    present = true;
    Serial.printf("[LCD] Bulundu: 0x%02X\n", address);
    return true;
  }

  void show(const char* line1, const char* line2) {
    char p1[17];
    char p2[17];
    pad16(p1, line1);
    pad16(p2, line2);
    if (strcmp(p1, last_l1_) == 0 && strcmp(p2, last_l2_) == 0) return;
    strcpy(last_l1_, p1);
    strcpy(last_l2_, p2);

    if (!present || !lcd_) {
      Serial.printf("[LCD-SIM] |%s| / |%s|\n", p1, p2);
      return;
    }
    lcd_->setCursor(0, 0);
    lcd_->print(p1);
    lcd_->setCursor(0, 1);
    lcd_->print(p2);
  }

 private:
  LiquidCrystal_I2C* lcd_ = nullptr;
  char last_l1_[17] = {0};
  char last_l2_[17] = {0};

  static bool probeAddr(uint8_t addr) {
    if (addr == MM_BUILTIN_IMU_ADDR) return false;
    Wire.beginTransmission(addr);
    return (Wire.endTransmission() == 0);
  }

  static uint8_t scanForLcd() {
    const uint8_t priority[] = {0x27, 0x3F, 0x26, 0x3E, 0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x38, 0x39, 0x3A, 0x3B, 0x3C, 0x3D};
    for (size_t i = 0; i < sizeof(priority); ++i) {
      if (probeAddr(priority[i])) return priority[i];
    }
    return 0;
  }

  static void pad16(char dst[17], const char* src) {
    size_t i = 0;
    if (src) {
      while (i < 16 && src[i] != '\0') {
        char c = src[i];
        dst[i] = (c >= 32 && c <= 126) ? c : ' ';
        ++i;
      }
    }
    while (i < 16) dst[i++] = ' ';
    dst[16] = '\0';
  }
};
