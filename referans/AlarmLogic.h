#pragma once
#include <stdint.h>

// One invocation per occurrence. All input times are UTC seconds.
// Caller persists consumed alert IDs and combines simultaneous outputs.
namespace mindmeet {
enum class Mode { Hidden, ClockInvalid, Idle, Prep, Soon, Urgent, Start, Planned, Live, Ended, Snoozed };
struct Input {
  int64_t now, validUntil, start, end, snoozeUntil;
  bool clockOk, cancelled, live, ended, dismissed, quiet, muted, otherLive;
  uint8_t consumed; // bits 0..3: prep/soon/urgent/start, bit 4: current snooze
};
struct Result {
  Mode mode;
  uint8_t beeps;
  uint8_t consumed;
};
inline Result evaluate(const Input& in) {
  Result out{Mode::Hidden,0,in.consumed};
  if (!in.clockOk) { out.mode=Mode::ClockInvalid; return out; }
  if (in.cancelled || in.now>=in.validUntil || in.start>=in.end) return out;
  if (in.ended || in.now>=in.end) {out.mode=Mode::Ended; out.consumed=31; return out;}
  const int64_t remain=in.start-in.now;
  out.mode = in.live ? Mode::Live : in.snoozeUntil>in.now ? Mode::Snoozed :
    remain>900 ? Mode::Idle : remain>300 ? Mode::Prep : remain>60 ? Mode::Soon :
    remain>0 ? Mode::Urgent : remain>=-20 ? Mode::Start : Mode::Planned;
  const bool silent=in.quiet || in.muted || in.live || in.otherLive || in.dismissed;
  const int offsets[]={900,300,60,0};
  for (int i=0;i<4;i++) {
    const int64_t at=in.start-offsets[i];
    if (at>in.now || (in.consumed & (1u<<i))) continue;
    out.consumed |= static_cast<uint8_t>(1u<<i);
    if (!silent && in.now-at<=20 && at>in.snoozeUntil) out.beeps=static_cast<uint8_t>(i);
  }
  if (in.snoozeUntil>0 && in.now>=in.snoozeUntil && !(in.consumed & 16)) {
    out.consumed |= 16;
    if (!silent && in.now-in.snoozeUntil<=20 && !out.beeps) out.beeps=1;
  }
  return out;
}
}
