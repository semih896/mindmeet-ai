#pragma once
/*
 * MindMeet AI • Taşınabilir Çoklu Olay Alarm ve LCD Karar Motoru (alarm_logic.h)
 *
 * referans/AlarmLogic.h kurallarını üretim çoklu-olay sözleşmesine genişletir:
 * - Sunucudan gelen alerts[] dizisini kullanır (etiket değişimi alarm kimliğini yenilemez).
 * - Tüketilen alarm kimliklerini (consumed) kalıcı tutar -> yeniden başlatmada tekrarlamaz.
 * - Çakışan iki başlangıçta tek ses dizisi ve "2 toplanti" gösterir.
 * - Sessiz saat, susturma, canlı toplantı ve geçersiz saatte ses çıkarmaz.
 * - 20 sn gecikme toleransı uygular; daha eski alarmları atlar.
 * - Erteleme toplantı bitişini geçerse reddeder.
 */

#include <stdint.h>
#include <string.h>
#include <stdio.h>

namespace mindmeet_fw {

static const int MAX_EVENTS = 32;
static const int MAX_ALERTS = 6;
static const int MAX_QUIET = 8;
static const int MAX_CONSUMED = 64;
static const int LATE_TOLERANCE_SEC = 20;

enum class EventState : uint8_t { Scheduled = 0, Live = 1, Ended = 2, Cancelled = 3 };
enum class AlertType : uint8_t { Prep = 0, Soon = 1, Urgent = 2, Start = 3 };
enum class LedPattern : uint8_t { Off = 0, Solid = 1, SlowBlink = 2, ShortPulse = 3 };

struct AlertItem {
  char id[24];
  int64_t at;
  AlertType type;
};

struct ScheduleEvent {
  char id[40];
  int32_t rev;
  char label[17];  // 16 karakter + null
  int64_t start;
  int64_t end;
  EventState state;
  bool dismissed;
  int64_t snooze_until;
  uint8_t alert_count;
  AlertItem alerts[MAX_ALERTS];
};

struct QuietWindow {
  int64_t start;
  int64_t end;
};

struct ScheduleDoc {
  uint8_t v;
  int32_t revision;
  int64_t server_time;
  int64_t valid_until;
  bool muted;
  uint8_t quiet_count;
  QuietWindow quiet[MAX_QUIET];
  uint8_t event_count;
  ScheduleEvent events[MAX_EVENTS];
};

struct ConsumedStore {
  char ids[MAX_CONSUMED][28];
  uint8_t count;
  uint8_t head;

  void clear() {
    count = 0;
    head = 0;
    memset(ids, 0, sizeof(ids));
  }

  bool contains(const char* id) const {
    if (!id || !id[0]) return false;
    for (uint8_t i = 0; i < count; ++i) {
      if (strncmp(ids[i], id, sizeof(ids[i]) - 1) == 0) return true;
    }
    return false;
  }

  void add(const char* id) {
    if (!id || !id[0] || contains(id)) return;
    strncpy(ids[head], id, sizeof(ids[head]) - 1);
    ids[head][sizeof(ids[head]) - 1] = '\0';
    head = static_cast<uint8_t>((head + 1) % MAX_CONSUMED);
    if (count < MAX_CONSUMED) ++count;
  }

  void remove(const char* id) {
    if (!id || !id[0]) return;
    for (uint8_t i = 0; i < count; ++i) {
      if (strncmp(ids[i], id, sizeof(ids[i]) - 1) == 0) {
        ids[i][0] = '\0';
      }
    }
  }
};

struct EvalOutput {
  char lcd_line1[17];
  char lcd_line2[17];
  LedPattern green_led;
  LedPattern red_led;
  uint8_t beeps;              // 0, 1, 2 veya 3 (eşzamanlı çıktılar birleştirilmiş)
  bool fired_alert;
  char fired_occ_id[40];
  char fired_alert_id[28];
  char active_occ_id[40];     // GPKEY kısa/uzun basışı hedefleyen olay
  bool any_live;
  bool schedule_expired;
};

inline void copy16(char dst[17], const char* src) {
  size_t len = src ? strlen(src) : 0;
  if (len > 16) len = 16;
  memcpy(dst, src ? src : "", len);
  dst[len] = '\0';
}

inline bool isQuietAt(const ScheduleDoc& doc, int64_t now) {
  for (uint8_t i = 0; i < doc.quiet_count; ++i) {
    if (now >= doc.quiet[i].start && now < doc.quiet[i].end) return true;
  }
  return false;
}

inline bool validateScheduleDoc(const ScheduleDoc& doc) {
  if (doc.v != 1) return false;
  if (doc.revision < 0 || doc.valid_until <= 0) return false;
  if (doc.event_count > MAX_EVENTS) return false;
  if (doc.quiet_count > MAX_QUIET) return false;
  for (uint8_t i = 0; i < doc.event_count; ++i) {
    if (doc.events[i].id[0] == '\0') return false;
    if (doc.events[i].end <= doc.events[i].start) return false;
    if (doc.events[i].alert_count > MAX_ALERTS) return false;
  }
  return true;
}

inline bool canSnoozeEvent(const ScheduleEvent& ev, int64_t now, int64_t snooze_sec) {
  if (ev.state == EventState::Cancelled || ev.state == EventState::Ended) return false;
  int64_t target = now + snooze_sec;
  // Erteleme toplantı bitişini geçerse REDDEDİLİR (DENEYAP.md)
  return target < ev.end;
}

inline uint8_t beepsForAlertType(AlertType t) {
  switch (t) {
    case AlertType::Prep: return 0;
    case AlertType::Soon: return 1;
    case AlertType::Urgent: return 2;
    case AlertType::Start: return 3;
  }
  return 0;
}

inline EvalOutput evaluateSchedule(
    const ScheduleDoc& doc,
    int64_t now,
    bool clock_ok,
    ConsumedStore& consumed) {
  EvalOutput out;
  memset(&out, 0, sizeof(out));
  copy16(out.lcd_line1, "Bugun");
  copy16(out.lcd_line2, "Plan yok");
  out.green_led = LedPattern::Off;
  out.red_led = LedPattern::Off;

  // 1. Geçersiz saatte ses ASLA verilmez
  if (!clock_ok || now < 1700000000LL) {
    copy16(out.lcd_line1, "Saat bekleniyor");
    copy16(out.lcd_line2, "SNTP baglaniyor");
    return out;
  }

  // 2. Süresi dolmuş programla eski uyarı çalınmaz
  if (doc.v != 1 || now >= doc.valid_until) {
    out.schedule_expired = true;
    copy16(out.lcd_line1, "Program suresi");
    copy16(out.lcd_line2, "doldu / cevrimds");
    return out;
  }

  // Canlı toplantı tespiti (diğer toplantıların sesini bastırır)
  int live_idx = -1;
  for (uint8_t i = 0; i < doc.event_count; ++i) {
    const ScheduleEvent& ev = doc.events[i];
    if (ev.state == EventState::Live && now < ev.end) {
      out.any_live = true;
      if (live_idx < 0) live_idx = i;
    }
  }

  const bool global_silent = doc.muted || isQuietAt(doc, now) || out.any_live;

  // 3. Tüm olayların alarmlarını değerlendir ve eşzamanlı sesleri birleştir
  uint8_t max_beeps = 0;
  int starting_count = 0;
  int primary_idx = -1;
  int64_t best_remain = 999999999LL;
  int recently_ended_idx = -1;

  for (uint8_t i = 0; i < doc.event_count; ++i) {
    const ScheduleEvent& ev = doc.events[i];
    if (ev.state == EventState::Cancelled || ev.end <= ev.start) continue;

    if (ev.state == EventState::Ended || now >= ev.end) {
      if (now - ev.end >= 0 && now - ev.end <= 300 && recently_ended_idx < 0) {
        recently_ended_idx = i;
      }
      continue;
    }

    const int64_t remain = ev.start - now;
    if (remain <= 0 && remain >= -LATE_TOLERANCE_SEC && ev.state == EventState::Scheduled) {
      ++starting_count;
    }

    if (ev.state == EventState::Scheduled && remain < best_remain) {
      best_remain = remain;
      primary_idx = i;
    }

    const bool ev_silent = global_silent || ev.dismissed || (ev.state != EventState::Scheduled);

    // Sunucudan gelen alerts[] eşiklerini değerlendir
    for (uint8_t a = 0; a < ev.alert_count; ++a) {
      const AlertItem& al = ev.alerts[a];
      if (al.at > now) continue;
      if (consumed.contains(al.id)) continue;

      // Zamanı gelmiş alarmı tüket (gecikmiş veya sessiz olsa bile sonradan tekrarlamasın)
      consumed.add(al.id);

      const int64_t lag = now - al.at;
      const bool suppressed_by_snooze = (ev.snooze_until > 0 && al.at <= ev.snooze_until);
      if (!ev_silent && lag <= LATE_TOLERANCE_SEC && !suppressed_by_snooze) {
        uint8_t b = beepsForAlertType(al.type);
        if (b > max_beeps) {
          max_beeps = b;
          out.fired_alert = true;
          strncpy(out.fired_occ_id, ev.id, sizeof(out.fired_occ_id) - 1);
          strncpy(out.fired_alert_id, al.id, sizeof(out.fired_alert_id) - 1);
        }
      }
    }

    // Erteleme zamanı geldiğinde tek bildirim üret
    if (ev.snooze_until > 0 && now >= ev.snooze_until) {
      char sn_key[28];
      snprintf(sn_key, sizeof(sn_key), "sn_%lld", static_cast<long long>(ev.snooze_until));
      if (!consumed.contains(sn_key)) {
        consumed.add(sn_key);
        if (!ev_silent && (now - ev.snooze_until) <= LATE_TOLERANCE_SEC && max_beeps == 0) {
          max_beeps = 1;
          out.fired_alert = true;
          strncpy(out.fired_occ_id, ev.id, sizeof(out.fired_occ_id) - 1);
          strncpy(out.fired_alert_id, sn_key, sizeof(out.fired_alert_id) - 1);
        }
      }
    }
  }

  out.beeps = max_beeps;

  // 4. LCD & LED durumu seçimi (DENEYAP.md varsayılan davranış tablosu)
  if (live_idx >= 0) {
    const ScheduleEvent& lv = doc.events[live_idx];
    strncpy(out.active_occ_id, lv.id, sizeof(out.active_occ_id) - 1);
    int64_t rem_min = (lv.end - now + 59) / 60;
    if (rem_min < 0) rem_min = 0;
    copy16(out.lcd_line1, "Toplanti suruyor");
    char l2[24];
    snprintf(l2, sizeof(l2), "Kalan %02lld dk", static_cast<long long>(rem_min));
    copy16(out.lcd_line2, l2);
    out.green_led = LedPattern::Off;
    out.red_led = LedPattern::Solid;
    return out;
  }

  if (primary_idx >= 0) {
    const ScheduleEvent& ev = doc.events[primary_idx];
    strncpy(out.active_occ_id, ev.id, sizeof(out.active_occ_id) - 1);
    const int64_t remain = ev.start - now;

    if (starting_count >= 2) {
      // Çakışan iki başlangıçta tek ses dizisi ve "2 toplanti"
      char l1[24];
      snprintf(l1, sizeof(l1), "%d toplanti", starting_count);
      copy16(out.lcd_line1, l1);
      copy16(out.lcd_line2, "Basliyor");
      out.green_led = LedPattern::Off;
      out.red_led = LedPattern::Solid;
      return out;
    }

    copy16(out.lcd_line1, ev.label[0] ? ev.label : "Toplanti");

    if (ev.snooze_until > now) {
      int64_t smin = (ev.snooze_until - now + 59) / 60;
      char l2[24];
      snprintf(l2, sizeof(l2), "Ertelendi %02llddk", static_cast<long long>(smin));
      copy16(out.lcd_line2, l2);
      out.green_led = LedPattern::Solid;
      out.red_led = LedPattern::Off;
    } else if (remain > 900) {
      int64_t mins = (remain + 59) / 60;
      char l2[24];
      if (mins >= 60) {
        snprintf(l2, sizeof(l2), "%lld sa %02lld dk", static_cast<long long>(mins / 60), static_cast<long long>(mins % 60));
      } else {
        snprintf(l2, sizeof(l2), "%02lld dk kaldi", static_cast<long long>(mins));
      }
      copy16(out.lcd_line2, l2);
      out.green_led = LedPattern::Off;
      out.red_led = LedPattern::Off;
    } else if (remain > 300) {
      int64_t mins = (remain + 59) / 60;
      char l2[24];
      snprintf(l2, sizeof(l2), "%02lld dk kaldi", static_cast<long long>(mins));
      copy16(out.lcd_line2, l2);
      out.green_led = LedPattern::Solid;
      out.red_led = LedPattern::Off;
    } else if (remain > 60) {
      int64_t mins = (remain + 59) / 60;
      char l2[24];
      snprintf(l2, sizeof(l2), "%02lld dk kaldi", static_cast<long long>(mins));
      copy16(out.lcd_line2, l2);
      out.green_led = LedPattern::SlowBlink;
      out.red_led = LedPattern::Off;
    } else if (remain > 0) {
      copy16(out.lcd_line2, "01 dk kaldi");
      out.green_led = LedPattern::Off;
      out.red_led = LedPattern::SlowBlink;
    } else if (remain >= -LATE_TOLERANCE_SEC) {
      copy16(out.lcd_line2, "Basliyor");
      out.green_led = LedPattern::Off;
      out.red_led = LedPattern::Solid;
    } else {
      // Başlangıç uyarısı bitince plan saatini göster (canlı durumunu kendiliğinden başlatmaz!)
      int64_t hh = (ev.start / 3600) % 24;
      int64_t mm = (ev.start / 60) % 60;
      char l2[24];
      snprintf(l2, sizeof(l2), "Plan %02lld:%02lld UTC", static_cast<long long>(hh), static_cast<long long>(mm));
      copy16(out.lcd_line2, l2);
      out.green_led = LedPattern::Off;
      out.red_led = LedPattern::Solid;
    }
    return out;
  }

  if (recently_ended_idx >= 0) {
    copy16(out.lcd_line1, "Toplanti bitti");
    copy16(out.lcd_line2, "Ozeti incele");
    out.green_led = LedPattern::ShortPulse;
    out.red_led = LedPattern::Off;
    return out;
  }

  return out;
}

}  // namespace mindmeet_fw
