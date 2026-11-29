/*
  LoadShedding Sync - ESP8266 outage node
  ---------------------------------------
  What it does
    * Every HEARTBEAT_MS it POSTs /api/device/heartbeat  ({"mains_ok":true,"voltage":..,"battery_v":..}).
    * The moment mains power disappears it POSTs /api/device/mains_lost once, from backup power
      (a small battery / power bank on the node), then keeps sending heartbeats with mains_ok=false.
      The server therefore tells a real outage ("mains_lost") apart from ambiguous silence
      (Wi-Fi or ISP down while power is fine).
    * Optional: mains voltage from a ZMPT101B module -> the server flags low voltage.

  SAFETY - READ hardware/wiring.md FIRST
    Never connect an ESP8266 pin to mains (220 V). Detect mains ONLY through
      (a) a certified 5 V USB phone adapter plugged into the mains socket (its 5 V output is isolated), or
      (b) a ready-made ISOLATED ZMPT101B voltage module.
    A mains-powered build must be enclosed, fused, and assembled by someone qualified.

  Board: NodeMCU / Wemos D1 mini (ESP8266). Arduino IDE -> Boards Manager: "esp8266 by ESP8266 Community".
  Libraries: only those bundled with the ESP8266 core (ESP8266WiFi, ESP8266HTTPClient, WiFiClientSecure).
*/
#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <WiFiClientSecure.h>
#include <WiFiClient.h>

// ---------- EDIT THESE ----------
const char* WIFI_SSID = "YOUR_WIFI_NAME";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
const char* SERVER_BASE = "https://your-backend.onrender.com";   // no trailing slash; http:// works for a LAN server
const char* DEVICE_API_KEY = "PASTE_KEY_FROM_ADMIN_PAGE";        // shown once when the device is created in Admin
// --------------------------------

// Pin D5 (GPIO14) reads the isolated "mains present" signal from the 5 V adapter through a divider
// (see wiring.md): HIGH = mains present. A0 reads the ZMPT101B module (0..1 V after the divider).
const uint8_t PIN_MAINS_SENSE = D5;
const bool    USE_ZMPT = false;           // set true if a ZMPT101B module is wired to A0
const float   ZMPT_CALIBRATION = 1.0f;    // measure with a trusted meter, adjust until the reading matches
const float   BATTERY_DIVIDER = 0.0f;     // >0 if the battery is wired to A0 through a divider (volts per ADC volt)

const uint32_t HEARTBEAT_MS = 60UL * 1000UL;   // must match HEARTBEAT_INTERVAL_S on the server (default 60 s)
const uint32_t DEBOUNCE_MS  = 1500;            // mains must be stable this long before we believe it
const uint32_t HTTP_TIMEOUT_MS = 8000;

bool mainsOk = true;
bool lostSent = false;
uint32_t lastBeat = 0;
uint32_t changedAt = 0;
bool lastRaw = true;

bool readMainsRaw() { return digitalRead(PIN_MAINS_SENSE) == HIGH; }

// RMS of the AC waveform seen by the ZMPT101B module (sampled for ~100 ms = 5 mains cycles at 50 Hz).
float readVoltageRms() {
  if (!USE_ZMPT) return -1.0f;
  const int N = 400;
  float mean = 0, sq = 0;
  int v[N];
  uint32_t t = micros();
  for (int i = 0; i < N; i++) { v[i] = analogRead(A0); mean += v[i]; while (micros() - t < 250UL * (i + 1)) { yield(); } }
  mean /= N;
  for (int i = 0; i < N; i++) { float d = v[i] - mean; sq += d * d; }
  return sqrtf(sq / N) * ZMPT_CALIBRATION;
}

bool connectWifi(uint32_t timeoutMs) {
  if (WiFi.status() == WL_CONNECTED) return true;
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < timeoutMs) { delay(200); }
  return WiFi.status() == WL_CONNECTED;
}

// Returns the HTTP status code (or <0 on a transport error).
int postJson(const char* path, const String& body) {
  if (!connectWifi(6000)) return -1;
  String url = String(SERVER_BASE) + path;
  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  int code;
  if (url.startsWith("https://")) {
    WiFiClientSecure client;
    client.setInsecure();   // saves flash/RAM; the API key is the secret. For stricter TLS pin a fingerprint/CA instead.
    http.begin(client, url);
    http.addHeader("Content-Type", "application/json");
    http.addHeader("X-API-Key", DEVICE_API_KEY);
    code = http.POST(body);
    http.end();
  } else {
    WiFiClient client;
    http.begin(client, url);
    http.addHeader("Content-Type", "application/json");
    http.addHeader("X-API-Key", DEVICE_API_KEY);
    code = http.POST(body);
    http.end();
  }
  return code;
}

String payload(bool withMains) {
  String s = "{";
  bool first = true;
  float v = readVoltageRms();
  if (v >= 0) { s += "\"voltage\":" + String(v, 1); first = false; }
  if (BATTERY_DIVIDER > 0) { if (!first) s += ","; s += "\"battery_v\":" + String(analogRead(A0) / 1023.0f * BATTERY_DIVIDER, 2); first = false; }
  if (withMains) { if (!first) s += ","; s += String("\"mains_ok\":") + (mainsOk ? "true" : "false"); first = false; }
  s += "}";
  return s;
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_MAINS_SENSE, INPUT);
  mainsOk = lastRaw = readMainsRaw();
  connectWifi(15000);
  Serial.println(WiFi.status() == WL_CONNECTED ? "wifi ok" : "wifi not connected yet (will retry)");
}

void loop() {
  uint32_t now = millis();

  // 1) debounce the mains-present signal
  bool raw = readMainsRaw();
  if (raw != lastRaw) { lastRaw = raw; changedAt = now; }
  if (raw != mainsOk && now - changedAt >= DEBOUNCE_MS) {
    mainsOk = raw;
    Serial.println(mainsOk ? "mains RESTORED" : "mains LOST");
    if (!mainsOk) {
      // last-gasp packet; retry a few times because Wi-Fi may need a moment on backup power
      lostSent = false;
      for (int i = 0; i < 4 && !lostSent; i++) {
        int c = postJson("/api/device/mains_lost", payload(false));
        lostSent = (c >= 200 && c < 300);
        Serial.printf("mains_lost -> %d\n", c);
        if (!lostSent) delay(1500);
      }
    }
    lastBeat = 0;   // send a heartbeat immediately (it also reports the restore)
  }

  // 2) periodic heartbeat
  if (lastBeat == 0 || now - lastBeat >= HEARTBEAT_MS) {
    lastBeat = now == 0 ? 1 : now;
    int c = postJson("/api/device/heartbeat", payload(true));
    Serial.printf("heartbeat -> %d\n", c);
    if (c == 401) Serial.println("API key rejected: create the device in Admin and paste its key.");
  }
  delay(100);
}
