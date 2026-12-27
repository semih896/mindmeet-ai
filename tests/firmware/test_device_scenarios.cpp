/*
 * MindMeet AI • Deneyap Kart Donanım Karar Motoru 16 Senaryo Otomatik Testi
 *
 * Derleme & Çalıştırma:
 *   g++ -std=c++11 -Wall -Wextra -Werror -pedantic tests/firmware/test_device_scenarios.cpp -o test_device_scenarios
 *   ./test_device_scenarios
 */
#include <cassert>
#include <cstring>
#include <iostream>

#include "../../firmware/MindMeetClock/alarm_logic.h"

using namespace mindmeet_fw;

static ScheduleEvent makeEvent(const char* id, const char* label, int64_t start, int64_t end) {
  ScheduleEvent ev;
  memset(&ev, 0, sizeof(ev));
  strncpy(ev.id, id, sizeof(ev.id) - 1);
  ev.rev = 1;
  strncpy(ev.label, label, sizeof(ev.label) - 1);
  ev.start = start;
  ev.end = end;
  ev.state = EventState::Scheduled;
  ev.alert_count = 4;
  snprintf(ev.alerts[0].id, sizeof(ev.alerts[0].id), "%s_a15", id);
  ev.alerts[0].at = start - 900;
  ev.alerts[0].type = AlertType::Prep;
  snprintf(ev.alerts[1].id, sizeof(ev.alerts[1].id), "%s_a05", id);
  ev.alerts[1].at = start - 300;
  ev.alerts[1].type = AlertType::Soon;
  snprintf(ev.alerts[2].id, sizeof(ev.alerts[2].id), "%s_a01", id);
  ev.alerts[2].at = start - 60;
  ev.alerts[2].type = AlertType::Urgent;
  snprintf(ev.alerts[3].id, sizeof(ev.alerts[3].id), "%s_a00", id);
  ev.alerts[3].at = start;
  ev.alerts[3].type = AlertType::Start;
  return ev;
}

int main() {
  const int64_t BASE = 1800000000LL;
  ScheduleDoc doc;
  memset(&doc, 0, sizeof(doc));
  doc.v = 1;
  doc.revision = 42;
  doc.server_time = BASE;
  doc.valid_until = BASE + 86400;
  doc.event_count = 1;
  doc.events[0] = makeEvent("occ_a", "Tedarik", BASE + 1200, BASE + 3000);

  ConsumedStore store;
  store.clear();

  // 1. Boş / 15 dk üstü
  EvalOutput r = evaluateSchedule(doc, BASE, true, store);
  assert(r.beeps == 0 && r.green_led == LedPattern::Off && r.red_led == LedPattern::Off);

  // 2. 15 dk kala (Prep): Sabit yeşil, 0 bip
  r = evaluateSchedule(doc, BASE + 300, true, store);
  assert(r.beeps == 0 && r.green_led == LedPattern::Solid && r.red_led == LedPattern::Off);
  assert(strcmp(r.lcd_line1, "Tedarik") == 0);

  // 3. 5 dk kala (Soon): Yavaş yanıp sönen yeşil, 1 bip
  r = evaluateSchedule(doc, BASE + 900, true, store);
  assert(r.beeps == 1 && r.green_led == LedPattern::SlowBlink);
  // Elektrik kesintisi / yeniden başlatma sonrası aynı alarm kimliği tekrarlamamalı!
  r = evaluateSchedule(doc, BASE + 901, true, store);
  assert(r.beeps == 0);

  // 4. Etiket değişimi: aynı alarm kimliği tüketilmiş kalır -> tekrar çalmaz!
  strncpy(doc.events[0].label, "Tedarik Rev", 16);
  r = evaluateSchedule(doc, BASE + 902, true, store);
  assert(r.beeps == 0 && strcmp(r.lcd_line1, "Tedarik Rev") == 0);

  // 5. 1 dk kala (Urgent): Yavaş yanıp sönen kırmızı, 2 bip
  r = evaluateSchedule(doc, BASE + 1140, true, store);
  assert(r.beeps == 2 && r.red_led == LedPattern::SlowBlink);

  // 6. Başlangıç (0 dk): Sabit kırmızı, 3 bip tek sefer
  r = evaluateSchedule(doc, BASE + 1200, true, store);
  assert(r.beeps == 3 && r.red_led == LedPattern::Solid && strcmp(r.lcd_line2, "Basliyor") == 0);
  r = evaluateSchedule(doc, BASE + 1205, true, store);
  assert(r.beeps == 0);
  // Başlangıç uyarısı bitince (>20 sn) plan saatini gösterir, canlıya KENDİLİĞİNDEN geçmez!
  r = evaluateSchedule(doc, BASE + 1225, true, store);
  assert(r.beeps == 0 && !r.any_live && strncmp(r.lcd_line2, "Plan ", 5) == 0);

  // 7. Yanlış / geçersiz saat: 0 bip, "Saat bekleniyor"
  store.clear();
  r = evaluateSchedule(doc, BASE + 1200, false, store);
  assert(r.beeps == 0 && strcmp(r.lcd_line1, "Saat bekleniyor") == 0);

  // 8. Gecikmiş alarm (>20 sn): atlanır, 0 bip
  store.clear();
  r = evaluateSchedule(doc, BASE + 1221, true, store);
  assert(r.beeps == 0);

  // 9. Sessiz saat: 0 bip ve tüketilir -> sessiz saat çıkınca eskiyi çalmaz
  store.clear();
  doc.quiet_count = 1;
  doc.quiet[0] = {BASE + 1000, BASE + 1500};
  r = evaluateSchedule(doc, BASE + 1200, true, store);
  assert(r.beeps == 0);
  doc.quiet_count = 0;
  r = evaluateSchedule(doc, BASE + 1205, true, store);
  assert(r.beeps == 0);

  // 10. İptal edilen olay: 0 bip, "Plan yok"
  store.clear();
  doc.events[0].state = EventState::Cancelled;
  r = evaluateSchedule(doc, BASE + 1200, true, store);
  assert(r.beeps == 0 && strcmp(r.lcd_line2, "Plan yok") == 0);
  doc.events[0].state = EventState::Scheduled;

  // 11. Erteleme (snooze): normal bipleri bastırır, erteleme saatinde 1 bip, bitişi geçerse reddeder!
  store.clear();
  assert(canSnoozeEvent(doc.events[0], BASE + 1200, 300) == true);
  assert(canSnoozeEvent(doc.events[0], BASE + 2800, 300) == false);  // 2800+300=3100 > end(3000) -> RED!
  doc.events[0].snooze_until = BASE + 1500;
  r = evaluateSchedule(doc, BASE + 1200, true, store);
  assert(r.beeps == 0);
  r = evaluateSchedule(doc, BASE + 1500, true, store);
  assert(r.beeps == 1);
  r = evaluateSchedule(doc, BASE + 1502, true, store);
  assert(r.beeps == 0);
  doc.events[0].snooze_until = 0;

  // 12. İki çakışan başlangıç: tek bip dizisi ve "2 toplanti"
  store.clear();
  doc.event_count = 2;
  doc.events[1] = makeEvent("occ_b", "Haftalik", BASE + 1200, BASE + 3600);
  r = evaluateSchedule(doc, BASE + 1200, true, store);
  assert(r.beeps == 3 && strcmp(r.lcd_line1, "2 toplanti") == 0);

  // 13. Canlı görüşmede diğer olayın sesi bastırılır
  store.clear();
  doc.events[0].state = EventState::Live;
  r = evaluateSchedule(doc, BASE + 1200, true, store);
  assert(r.any_live && r.beeps == 0 && strcmp(r.lcd_line1, "Toplanti suruyor") == 0);
  doc.events[0].state = EventState::Scheduled;
  doc.event_count = 1;

  // 14. Süresi dolmuş önbellek (çevrimdışı sınır): eski uyarı çalmaz!
  store.clear();
  doc.valid_until = BASE + 1000;
  r = evaluateSchedule(doc, BASE + 1200, true, store);
  assert(r.schedule_expired && r.beeps == 0);

  // 15. Bozuk / geçersiz şema doğrulama reddi
  ScheduleDoc bad;
  memset(&bad, 0, sizeof(bad));
  bad.v = 99;
  assert(validateScheduleDoc(bad) == false);
  bad.v = 1;
  bad.valid_until = BASE + 100;
  bad.event_count = 1;
  bad.events[0] = makeEvent("x", "Bozuk", BASE + 500, BASE + 400);  // end < start!
  assert(validateScheduleDoc(bad) == false);

  // 16. Biten toplantı ekranı
  doc.valid_until = BASE + 86400;
  doc.events[0].state = EventState::Ended;
  r = evaluateSchedule(doc, BASE + 3010, true, store);
  assert(r.beeps == 0 && strcmp(r.lcd_line1, "Toplanti bitti") == 0 && r.green_led == LedPattern::ShortPulse);

  std::cout << "All 16 Deneyap hardware alarm scenarios PASSED\n";
  return 0;
}
