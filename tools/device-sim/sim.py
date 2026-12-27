#!/usr/bin/env python3
"""MindMeet AI • Deneyap Masa Saati Terminal Simülatörü (tools/device-sim/sim.py).

Deneyap Kart firmware'i ile BİREBİR AYNI HTTP/HTTPS sözleşmesini kullanır:
- POST /api/v1/device/pair/start -> 8 karakterli kodu LCD'de gösterir
- POST /api/v1/device/pair/poll  -> onay sonrası tek seferlik cihaz belirteci alır
- GET  /api/v1/device/schedule   -> ETag / 304 + X-Valid-Until + telemetri
- POST /api/v1/device/events     -> received / played / snoozed / dismissed / marked makbuzları
- --demo-60s                     -> 60 saniyelik hızlandırılmış simülasyon (izole etiketli)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Optional

import httpx


STATE_FILE = Path.home() / ".mindmeet_device_sim_state.json"


def render_lcd(line1: str, line2: str, green: str = "KAPALI", red: str = "KAPALI", beeps: int = 0) -> None:
    l1 = (line1 or "")[:16].ljust(16)
    l2 = (line2 or "")[:16].ljust(16)
    beep_str = f"  🔊 {beeps}x BIP (120ms/140ms)" if beeps else ""
    print("\n+------------------+")
    print(f"| {l1} |")
    print(f"| {l2} |")
    print("+------------------+")
    print(f"  Yeşil LED: {green} | Kırmızı LED: {red}{beep_str}")


def run_demo_60s() -> int:
    """DENEYAP.md: 60 saniyelik hızlandırılmış izole simülasyon (gerçek cihazlardan ayrı)."""
    steps = [
        (0, "Tedarik", "15 dk kaldi", "SABIT", "KAPALI", 0),
        (12, "Tedarik", "05 dk kaldi", "YANIP SONER", "KAPALI", 1),
        (24, "Tedarik", "01 dk kaldi", "KAPALI", "YANIP SONER", 2),
        (36, "Tedarik", "Basliyor", "KAPALI", "SABIT", 3),
        (46, "Toplanti suruyor", "Kalan 18 dk", "KAPALI", "SABIT", 0),
        (55, "Toplanti bitti", "Ozeti incele", "KISA YESIL", "KAPALI", 0),
    ]
    print("=== [SİMÜLASYON] MindMeet Masa Saati 60 sn Hızlandırılmış Demo ===")
    print("Not: Bu mod gerçek zamanlı cihazlardan izoledir.\n")
    for idx, (sec, l1, l2, g, r, b) in enumerate(steps):
        print(f"[SİMÜLASYON t={sec:02d}s]")
        render_lcd(l1, l2, g, r, b)
        if idx < len(steps) - 1:
            time.sleep(1.0)
    print("\n[SİMÜLASYON] Tamamlandı.")
    return 0


class DeviceSimulator:
    def __init__(self, api_url: str, token: Optional[str] = None, state_path: Path = STATE_FILE):
        self.api_url = api_url.rstrip("/")
        self.state_path = state_path
        self.token = token
        self.etag: Optional[str] = None
        self.schedule: Optional[dict[str, Any]] = None
        self.consumed_ids: set[str] = set()
        self.offline_queue: list[dict[str, Any]] = []
        self._load_state()

    def _load_state(self) -> None:
        if self.state_path.exists():
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                if not self.token:
                    self.token = data.get("token")
                self.consumed_ids = set(data.get("consumed_ids", []))
            except Exception:
                pass

    def _save_state(self) -> None:
        self.state_path.write_text(
            json.dumps({"token": self.token, "consumed_ids": sorted(self.consumed_ids)[-64:]}, indent=2),
            encoding="utf-8",
        )

    def pair_interactive(self, client: httpx.Client) -> str:
        r = client.post(f"{self.api_url}/api/v1/device/pair/start")
        r.raise_for_status()
        data = r.json()
        user_code = data["user_code"]
        device_code = data["device_code"]
        render_lcd("Eslestirme kodu:", user_code, green="YANIP SONER")
        print(f"Web'de /cihazlar sayfasından şu kodu girin: {user_code} (5 dk geçerli)")

        while True:
            time.sleep(2)
            pr = client.post(f"{self.api_url}/api/v1/device/pair/poll", json={"device_code": device_code})
            if pr.status_code == 200:
                pj = pr.json()
                if pj.get("status") == "approved":
                    self.token = pj["device_token"]
                    self._save_state()
                    render_lcd("Eslestirme OK", "Program aliniyor", green="SABIT")
                    return self.token
            elif pr.status_code in (404, 409, 410):
                raise RuntimeError(f"Eşleştirme sonlandı: {pr.status_code} {pr.text}")

    def sync_once(self, client: httpx.Client, *, wait: int = 0) -> int:
        if not self.token:
            raise RuntimeError("Cihaz belirteci yok; önce --pair çalıştırın.")
        headers = {"Authorization": f"Bearer {self.token}"}
        if self.etag:
            headers["If-None-Match"] = self.etag
        rev = self.schedule.get("revision", 0) if self.schedule else 0
        r = client.get(
            f"{self.api_url}/api/v1/device/schedule",
            params={
                "wait": wait,
                "rssi": -54,
                "firmware": "MindMeetSim-1.0.0",
                "clock_valid": "true",
                "lcd_present": "true",
                "applied_rev": rev,
            },
            headers=headers,
            timeout=35.0,
        )
        if r.status_code in (401, 403):
            self.token = None
            self.etag = None
            self.schedule = None
            self._save_state()
            render_lcd("Erisim iptal", "Yeniden eslestir", red="YANIP SONER")
            return r.status_code

        if r.status_code == 304:
            vu = r.headers.get("X-Valid-Until")
            if self.schedule and vu:
                self.schedule["valid_until"] = int(vu)
            return 304

        r.raise_for_status()
        self.schedule = r.json()
        self.etag = r.headers.get("ETag")
        self.send_receipt(client, kind="received", revision=self.schedule["revision"])
        self._process_commands(client)
        self.evaluate_and_render(client)
        return 200

    def _process_commands(self, client: httpx.Client) -> None:
        if not self.schedule:
            return
        now = int(time.time())
        for cmd in self.schedule.get("commands", []):
            if cmd.get("type") == "test" and now <= int(cmd.get("expires_at", 0)):
                render_lcd("Cihaz testi", "1 kisa bip", green="SABIT", beeps=1)
                self.send_receipt(
                    client,
                    kind="played",
                    alert_id="test",
                    command_id=cmd["id"],
                    revision=self.schedule["revision"],
                )

    def send_receipt(
        self,
        client: httpx.Client,
        *,
        kind: str,
        occurrence_id: Optional[str] = None,
        alert_id: Optional[str] = None,
        command_id: Optional[str] = None,
        revision: int = 0,
    ) -> bool:
        ev = {
            "event_id": f"sim_{uuid.uuid4().hex[:12]}",
            "occurrence_id": occurrence_id,
            "alert_id": alert_id,
            "command_id": command_id,
            "revision": revision,
            "kind": kind,
            "at": int(time.time()),
        }
        self.offline_queue.append(ev)
        self.offline_queue = self.offline_queue[-32:]
        return self.flush_receipts(client)

    def flush_receipts(self, client: httpx.Client) -> bool:
        if not self.token:
            return False
        headers = {"Authorization": f"Bearer {self.token}"}
        remaining = []
        ok = True
        for ev in self.offline_queue:
            try:
                r = client.post(f"{self.api_url}/api/v1/device/events", json=ev, headers=headers, timeout=10.0)
                if r.status_code not in (200, 201):
                    remaining.append(ev)
                    ok = False
            except Exception:
                remaining.append(ev)
                ok = False
        self.offline_queue = remaining
        return ok

    def evaluate_and_render(self, client: httpx.Client) -> None:
        if not self.schedule:
            render_lcd("Bugun", "Plan yok")
            return
        now = int(time.time())
        events = [e for e in self.schedule.get("events", []) if e.get("state") != "cancelled"]
        if not events:
            render_lcd("Bugun", "Plan yok")
            return
        ev = events[0]
        label = ev.get("label", "Toplanti")
        rem = int(ev["start"]) - now
        beeps = 0
        green, red = "KAPALI", "KAPALI"
        line2 = f"{max(0, (rem + 59) // 60):02d} dk kaldi"

        for al in ev.get("alerts", []):
            aid = al["id"]
            if int(al["at"]) <= now and aid not in self.consumed_ids:
                self.consumed_ids.add(aid)
                self._save_state()
                if now - int(al["at"]) <= 20 and not self.schedule.get("muted") and not ev.get("dismissed"):
                    beeps = {"prep": 0, "soon": 1, "urgent": 2, "start": 3}.get(al["type"], 0)
                    if beeps > 0:
                        self.send_receipt(client, kind="played", occurrence_id=ev["id"], alert_id=aid, revision=self.schedule["revision"])

        if ev.get("state") == "live":
            render_lcd("Toplanti suruyor", f"Kalan {max(0, (int(ev['end']) - now) // 60):02d} dk", "KAPALI", "SABIT", 0)
            return
        if rem > 900:
            pass
        elif rem > 300:
            green = "SABIT"
        elif rem > 60:
            green = "YANIP SONER"
        elif rem > 0:
            red = "YANIP SONER"
            line2 = "01 dk kaldi"
        else:
            red = "SABIT"
            line2 = "Basliyor"
        render_lcd(label, line2, green, red, beeps)


def main() -> int:
    parser = argparse.ArgumentParser(description="MindMeet AI Deneyap Kart Terminal Simülatörü")
    parser.add_argument("--api", default="http://127.0.0.1:8000", help="MindMeet API kök adresi")
    parser.add_argument("--token", default=None, help="Mevcut cihaz Bearer belirteci")
    parser.add_argument("--pair", action="store_true", help="Eşleştirme başlat")
    parser.add_argument("--once", action="store_true", help="Tek eşitleme yap ve çık")
    parser.add_argument("--demo-60s", action="store_true", help="İzole 60 sn hızlandırılmış demo çalıştır")
    args = parser.parse_args()

    if args.demo_60s:
        return run_demo_60s()

    sim = DeviceSimulator(api_url=args.api, token=args.token)
    with httpx.Client() as client:
        if args.pair or not sim.token:
            sim.pair_interactive(client)
        if args.once:
            code = sim.sync_once(client)
            print(f"Eşitleme HTTP sonucu: {code}")
            return 0
        print("Canlı simülatör döngüsü başladı (çıkmak için Ctrl+C)...")
        try:
            while True:
                sim.sync_once(client, wait=5)
                time.sleep(5)
        except KeyboardInterrupt:
            print("\nSimülatör durduruldu.")
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
