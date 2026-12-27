#pragma once
/*
 * MindMeet AI • HTTPS Ağ, Eşleştirme, Program Önbelleği ve Çevrimdışı Makbuz Kuyruğu (net_client.h)
 *
 * - Dışarı doğru HTTPS bağlantısı kurar (port açma yok, setInsecure YOK!).
 * - Belirteç NVS (Preferences) içinde saklanır; 401/403 yanıtında belirteç ve önbellek temizlenir.
 * - 5xx ve ağ hatasında mevcut geçerli program korunur, artan gecikme + rastgele sapma uygulanır.
 * - Kısmi/bozuk JSON asla etkinleştirilmez; doğrulama sonrası atomik değiştirilir.
 */

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <ArduinoJson.h>
#include <time.h>

#include "board_config.h"
#include "alarm_logic.h"
#include "certs.h"

struct ReceiptItem {
  char event_id[40];
  char occurrence_id[40];
  char alert_id[28];
  char command_id[40];
  int32_t revision;
  char kind[16];
  int64_t at;
};

struct PendingCommand {
  char id[40];
  char type[16];
  int64_t expires_at;
};

class MindMeetNetClient {
 public:
  String apiBaseUrl;
  String wifiSsid;
  String wifiPass;
  String deviceToken;
  String etag;
  String pendingUserCode;
  String pendingDeviceCode;
  bool liveBookmarkMode = false;

  void loadConfig() {
    prefs_.begin("mindmeet", true);
    apiBaseUrl = prefs_.getString("api_url", "");
    wifiSsid = prefs_.getString("wifi_ssid", "");
    wifiPass = prefs_.getString("wifi_pass", "");
    deviceToken = prefs_.getString("dev_token", "");
    liveBookmarkMode = prefs_.getBool("bm_mode", false);
    prefs_.end();
  }

  void saveWifiAndApi(const String& ssid, const String& pass, const String& url) {
    prefs_.begin("mindmeet", false);
    prefs_.putString("wifi_ssid", ssid);
    prefs_.putString("wifi_pass", pass);
    prefs_.putString("api_url", url);
    prefs_.end();
    wifiSsid = ssid;
    wifiPass = pass;
    apiBaseUrl = url;
  }

  void saveDeviceToken(const String& token) {
    prefs_.begin("mindmeet", false);
    prefs_.putString("dev_token", token);
    prefs_.end();
    deviceToken = token;
  }

  void clearCredentialsAndCache() {
    prefs_.begin("mindmeet", false);
    prefs_.remove("dev_token");
    prefs_.remove("cached_sched");
    prefs_.end();
    deviceToken = "";
    etag = "";
    pendingUserCode = "";
    pendingDeviceCode = "";
  }

  void saveConsumed(const mindmeet_fw::ConsumedStore& store) {
    // NVS aşınmasını önlemek için yalnız değişiklik olduğunda yazılır
    prefs_.begin("mindmeet", false);
    prefs_.putBytes("consumed", &store, sizeof(store));
    prefs_.end();
  }

  void loadConsumed(mindmeet_fw::ConsumedStore& store) {
    store.clear();
    prefs_.begin("mindmeet", true);
    if (prefs_.getBytesLength("consumed") == sizeof(store)) {
      prefs_.getBytes("consumed", &store, sizeof(store));
    }
    prefs_.end();
  }

  bool startPairing() {
    if (apiBaseUrl.length() < 8) return false;
    WiFiClientSecure client;
    client.setCACert(MINDMEET_ROOT_CA);
    HTTPClient http;
    if (!http.begin(client, apiBaseUrl + "/api/v1/device/pair/start")) return false;
    http.setTimeout(10000);
    int code = http.POST("");
    if (code == 201 || code == 200) {
      JsonDocument doc;
      if (deserializeJson(doc, http.getString()) == DeserializationError::Ok) {
        pendingUserCode = doc["user_code"].as<String>();
        pendingDeviceCode = doc["device_code"].as<String>();
        http.end();
        return pendingUserCode.length() > 0 && pendingDeviceCode.length() > 0;
      }
    }
    http.end();
    return false;
  }

  bool pollPairing() {
    if (pendingDeviceCode.length() == 0 || apiBaseUrl.length() < 8) return false;
    WiFiClientSecure client;
    client.setCACert(MINDMEET_ROOT_CA);
    HTTPClient http;
    if (!http.begin(client, apiBaseUrl + "/api/v1/device/pair/poll")) return false;
    http.addHeader("Content-Type", "application/json");
    http.setTimeout(10000);

    JsonDocument req;
    req["device_code"] = pendingDeviceCode;
    String body;
    serializeJson(req, body);

    int code = http.POST(body);
    if (code == 200) {
      JsonDocument resp;
      if (deserializeJson(resp, http.getString()) == DeserializationError::Ok) {
        const char* st = resp["status"] | "";
        if (strcmp(st, "approved") == 0) {
          String tok = resp["device_token"].as<String>();
          if (tok.length() > 0) {
            saveDeviceToken(tok);
            pendingUserCode = "";
            pendingDeviceCode = "";
            http.end();
            return true;
          }
        }
      }
    } else if (code == 410 || code == 404 || code == 409) {
      pendingUserCode = "";
      pendingDeviceCode = "";
    }
    http.end();
    return false;
  }

  // Returns: 200 (updated), 304 (unchanged + valid_until renewed), 401 (revoked), -1 (network/parse error)
  int fetchSchedule(
      mindmeet_fw::ScheduleDoc& outDoc,
      PendingCommand& outCmd,
      bool& hasCmd,
      bool clockValid,
      bool lcdPresent,
      int32_t appliedRev) {
    hasCmd = false;
    if (deviceToken.length() == 0 || apiBaseUrl.length() < 8) return -1;

    WiFiClientSecure client;
    client.setCACert(MINDMEET_ROOT_CA);
    HTTPClient http;
    String url = apiBaseUrl + "/api/v1/device/schedule?rssi=" + String(WiFi.RSSI()) +
                 "&firmware=" + MINDMEET_FIRMWARE_VERSION +
                 "&clock_valid=" + (clockValid ? "true" : "false") +
                 "&lcd_present=" + (lcdPresent ? "true" : "false") +
                 "&applied_rev=" + String(appliedRev);

    if (!http.begin(client, url)) return -1;
    http.setTimeout(12000);
    http.addHeader("Authorization", "Bearer " + deviceToken);
    if (etag.length() > 0) http.addHeader("If-None-Match", etag);

    const char* headerKeys[] = {"ETag", "X-Valid-Until"};
    http.collectHeaders(headerKeys, 2);

    int code = http.GET();
    if (code == 401 || code == 403) {
      http.end();
      clearCredentialsAndCache();
      return 401;
    }
    if (code == 304) {
      String vu = http.header("X-Valid-Until");
      if (vu.length() > 0) outDoc.valid_until = vu.toInt();
      http.end();
      return 304;
    }
    if (code != 200) {
      http.end();
      return -1;
    }

    String payload = http.getString();
    String newEtag = http.header("ETag");
    http.end();

    if (payload.length() == 0 || payload.length() > 16384) return -1;

    mindmeet_fw::ScheduleDoc candidate;
    memset(&candidate, 0, sizeof(candidate));
    if (!parseScheduleJson(payload, candidate, outCmd, hasCmd)) return -1;
    if (!mindmeet_fw::validateScheduleDoc(candidate)) return -1;

    // Atomik değişim
    outDoc = candidate;
    if (newEtag.length() > 0) etag = newEtag;
    return 200;
  }

  bool sendReceipt(const ReceiptItem& r) {
    if (deviceToken.length() == 0 || apiBaseUrl.length() < 8) return false;
    WiFiClientSecure client;
    client.setCACert(MINDMEET_ROOT_CA);
    HTTPClient http;
    if (!http.begin(client, apiBaseUrl + "/api/v1/device/events")) return false;
    http.setTimeout(8000);
    http.addHeader("Authorization", "Bearer " + deviceToken);
    http.addHeader("Content-Type", "application/json");

    JsonDocument doc;
    doc["event_id"] = r.event_id;
    if (r.occurrence_id[0]) doc["occurrence_id"] = r.occurrence_id;
    if (r.alert_id[0]) doc["alert_id"] = r.alert_id;
    if (r.command_id[0]) doc["command_id"] = r.command_id;
    doc["revision"] = r.revision;
    doc["kind"] = r.kind;
    doc["at"] = r.at;

    String body;
    serializeJson(doc, body);
    int code = http.POST(body);
    http.end();
    return (code == 200 || code == 201);
  }

  static bool parseScheduleJson(
      const String& jsonStr,
      mindmeet_fw::ScheduleDoc& docOut,
      PendingCommand& cmdOut,
      bool& hasCmd) {
    hasCmd = false;
    JsonDocument j;
    if (deserializeJson(j, jsonStr) != DeserializationError::Ok) return false;
    if (!j["v"].is<int>() || !j["valid_until"].is<int64_t>()) return false;

    docOut.v = j["v"].as<uint8_t>();
    docOut.revision = j["revision"] | 0;
    docOut.server_time = j["server_time"] | 0LL;
    docOut.valid_until = j["valid_until"] | 0LL;
    docOut.muted = j["muted"] | false;

    JsonArray qArr = j["quiet"].as<JsonArray>();
    docOut.quiet_count = 0;
    for (JsonArray pair : qArr) {
      if (docOut.quiet_count >= mindmeet_fw::MAX_QUIET) break;
      if (pair.size() >= 2) {
        docOut.quiet[docOut.quiet_count].start = pair[0].as<int64_t>();
        docOut.quiet[docOut.quiet_count].end = pair[1].as<int64_t>();
        docOut.quiet_count++;
      }
    }

    JsonArray evArr = j["events"].as<JsonArray>();
    docOut.event_count = 0;
    for (JsonObject eo : evArr) {
      if (docOut.event_count >= mindmeet_fw::MAX_EVENTS) break;
      mindmeet_fw::ScheduleEvent& ev = docOut.events[docOut.event_count];
      memset(&ev, 0, sizeof(ev));
      strncpy(ev.id, eo["id"] | "", sizeof(ev.id) - 1);
      ev.rev = eo["rev"] | 1;
      strncpy(ev.label, eo["label"] | "Toplanti", sizeof(ev.label) - 1);
      ev.start = eo["start"] | 0LL;
      ev.end = eo["end"] | 0LL;
      const char* st = eo["state"] | "scheduled";
      if (strcmp(st, "live") == 0) ev.state = mindmeet_fw::EventState::Live;
      else if (strcmp(st, "ended") == 0) ev.state = mindmeet_fw::EventState::Ended;
      else if (strcmp(st, "cancelled") == 0) ev.state = mindmeet_fw::EventState::Cancelled;
      else ev.state = mindmeet_fw::EventState::Scheduled;
      ev.dismissed = eo["dismissed"] | false;
      ev.snooze_until = eo["snooze_until"].isNull() ? 0LL : eo["snooze_until"].as<int64_t>();

      JsonArray alArr = eo["alerts"].as<JsonArray>();
      ev.alert_count = 0;
      for (JsonObject ao : alArr) {
        if (ev.alert_count >= mindmeet_fw::MAX_ALERTS) break;
        mindmeet_fw::AlertItem& al = ev.alerts[ev.alert_count];
        strncpy(al.id, ao["id"] | "", sizeof(al.id) - 1);
        al.at = ao["at"] | 0LL;
        const char* t = ao["type"] | "start";
        if (strcmp(t, "prep") == 0) al.type = mindmeet_fw::AlertType::Prep;
        else if (strcmp(t, "soon") == 0) al.type = mindmeet_fw::AlertType::Soon;
        else if (strcmp(t, "urgent") == 0) al.type = mindmeet_fw::AlertType::Urgent;
        else al.type = mindmeet_fw::AlertType::Start;
        ev.alert_count++;
      }
      docOut.event_count++;
    }

    JsonArray cmds = j["commands"].as<JsonArray>();
    if (cmds.size() > 0) {
      JsonObject c0 = cmds[0];
      strncpy(cmdOut.id, c0["id"] | "", sizeof(cmdOut.id) - 1);
      strncpy(cmdOut.type, c0["type"] | "", sizeof(cmdOut.type) - 1);
      cmdOut.expires_at = c0["expires_at"] | 0LL;
      hasCmd = (cmdOut.id[0] != '\0');
    }
    return true;
  }

 private:
  Preferences prefs_;
};
