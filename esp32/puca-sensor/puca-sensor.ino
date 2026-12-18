// Puca room sensor: ESP32-C3 (e.g. C3 Super Mini) + DHT22 (or DHT11) -> POST to the Puca Pi every 30 s.
// Libraries (Arduino IDE > Library Manager): "DHT sensor library" by Adafruit
// (say yes to installing "Adafruit Unified Sensor" with it).
// Board: "ESP32C3 Dev Module", Tools > USB CDC On Boot: Enabled (for Serial Monitor).
// Copy secrets.h.example to secrets.h and fill in your Wi-Fi.

#include <WiFi.h>
#include <HTTPClient.h>
#include <DHT.h>
#include "secrets.h"

#define DHT_PIN   4          // data pin -> GPIO 4 (pin labelled 4); avoid 2, 8, 9 (boot pins)
#define DHT_TYPE  DHT22      // change to DHT11 for the blue one
#define ROOM      "Indoors"  // name shown on the dashboard
#define PUCA_URL  "http://192.168.4.34/api/climate"
#define EVERY_MS  30000

DHT dht(DHT_PIN, DHT_TYPE);

void connectWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  WiFi.setTxPower(WIFI_POWER_8_5dBm);  // C3 Super Mini boards often won't connect at full power
  Serial.print("Wi-Fi");
  for (int i = 0; i < 40 && WiFi.status() != WL_CONNECTED; i++) { delay(500); Serial.print("."); }
  Serial.println(WiFi.status() == WL_CONNECTED ? " ok " + WiFi.localIP().toString() : " failed");
}

void setup() {
  Serial.begin(115200);
  dht.begin();
  connectWifi();
}

void loop() {
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (isnan(t) || isnan(h)) {
    Serial.println("Sensor read failed - check wiring");
  } else {
    Serial.printf("%.1f C  %.0f %%\n", t, h);
    connectWifi();
    if (WiFi.status() == WL_CONNECTED) {
      HTTPClient http;
      http.begin(PUCA_URL);
      http.addHeader("Content-Type", "application/json");
      char body[96];
      snprintf(body, sizeof body, "{\"name\":\"%s\",\"temp\":%.1f,\"hum\":%.0f}", ROOM, t, h);
      int code = http.POST(body);
      Serial.printf("Puca -> %d\n", code);
      http.end();
    }
  }
  delay(EVERY_MS);
}
