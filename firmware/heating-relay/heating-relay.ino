// ESP32-C3 heating relay: asks Puca every 5 s whether the boiler should be on.
#include <WiFi.h>
#include <ESPmDNS.h>
#include <HTTPClient.h>
#include <DHT.h>  // Library Manager: "DHT sensor library" by Adafruit
#include "secrets.h"  // WIFI_SSID, WIFI_PASS (copy secrets.example.h)

const int RELAY_PIN = 5;
const int RELAY_ON = HIGH;  // set to LOW if your relay module is active-low
const int RELAY_OFF = !RELAY_ON;
const unsigned long FAILSAFE_MS = 120000;  // no answer from Puca for 2 min = off

IPAddress puca;
DHT dht(10, DHT22);  // temperature/humidity sensor, data on GPIO 10
float temp = NAN, humidity = NAN;  // NAN = no reading
// 96x64 colour OLED (SSD1331), driven directly: no display libraries
const int SCL_PIN = 4, SDA_PIN = 6, RES_PIN = 7, DC_PIN = 3, CS_PIN = 8;
struct Colour { uint8_t r, g, b; };
const Colour WHITE = {63, 63, 63}, ORANGE = {63, 28, 0}, GREY = {24, 24, 24},
             BLACK = {0, 0, 0};
bool heatOn = false;
String mode = "-";
unsigned long lastOk = 0;

void relay(bool on) {
  heatOn = on;
  digitalWrite(RELAY_PIN, on ? RELAY_ON : RELAY_OFF);
}

// ---- screen ----
void sendByte(uint8_t b) {
  for (int i = 7; i >= 0; i--) {
    digitalWrite(SCL_PIN, LOW);
    digitalWrite(SDA_PIN, (b >> i) & 1);
    delayMicroseconds(4);
    digitalWrite(SCL_PIN, HIGH);
    delayMicroseconds(4);
  }
}

void command(uint8_t c) {
  digitalWrite(DC_PIN, LOW);
  digitalWrite(CS_PIN, LOW);
  sendByte(c);
  digitalWrite(CS_PIN, HIGH);
}


// filled rectangle drawn by the screen itself
void box(int x, int y, int w, int h, Colour c) {
  const uint8_t cmd[] = {0x26, 0x01, 0x22,
                         (uint8_t)x, (uint8_t)y,
                         (uint8_t)(x + w - 1), (uint8_t)(y + h - 1),
                         c.r, c.g, c.b, c.r, c.g, c.b};
  for (uint8_t v : cmd) command(v);
  delayMicroseconds(800);
}

void clearScreen() {
  const uint8_t cmd[] = {0x25, 0, 0, 95, 63};
  for (uint8_t v : cmd) command(v);
  delay(10);
}

// 5x7 letters, only the ones this screen uses
const char LETTERS[] = "ABCDEFGHIKLNOPRSTUW-0123456789.%";
const uint8_t FONT[][5] = {
  {0x7E,0x11,0x11,0x11,0x7E}, {0x7F,0x49,0x49,0x49,0x36},
  {0x3E,0x41,0x41,0x41,0x22}, {0x7F,0x41,0x41,0x22,0x1C},
  {0x7F,0x49,0x49,0x49,0x41}, {0x7F,0x09,0x09,0x09,0x01},
  {0x3E,0x41,0x49,0x49,0x7A}, {0x7F,0x08,0x08,0x08,0x7F},
  {0x00,0x41,0x7F,0x41,0x00}, {0x7F,0x08,0x14,0x22,0x41},
  {0x7F,0x40,0x40,0x40,0x40}, {0x7F,0x04,0x08,0x10,0x7F},
  {0x3E,0x41,0x41,0x41,0x3E}, {0x7F,0x09,0x09,0x09,0x06},
  {0x7F,0x09,0x19,0x29,0x46}, {0x46,0x49,0x49,0x49,0x31}, {0x01,0x01,0x7F,0x01,0x01},
  {0x3F,0x40,0x40,0x40,0x3F}, {0x3F,0x40,0x38,0x40,0x3F},
  {0x08,0x08,0x08,0x08,0x08},
  {0x3E,0x51,0x49,0x45,0x3E}, {0x00,0x42,0x7F,0x40,0x00},
  {0x42,0x61,0x51,0x49,0x46}, {0x21,0x41,0x45,0x4B,0x31},
  {0x18,0x14,0x12,0x7F,0x10}, {0x27,0x45,0x45,0x45,0x39},
  {0x3C,0x4A,0x49,0x49,0x30}, {0x01,0x71,0x09,0x05,0x03},
  {0x36,0x49,0x49,0x49,0x36}, {0x06,0x49,0x49,0x29,0x1E},
  {0x00,0x60,0x60,0x00,0x00}, {0x23,0x13,0x08,0x64,0x62}};

void text(int x, int y, const char *s, int size, Colour c) {
  for (; *s; s++, x += 6 * size) {
    const char *f = strchr(LETTERS, *s);
    if (!f) continue;  // space
    for (int col = 0; col < 5; col++)
      for (int row = 0; row < 7; row++)
        if (FONT[f - LETTERS][col] & (1 << row))
          box(x + col * size, y + row * size, size, size, c);
  }
}

void screenBegin() {
  int pins[] = {SCL_PIN, SDA_PIN, RES_PIN, DC_PIN, CS_PIN};
  for (int p : pins) pinMode(p, OUTPUT);
  digitalWrite(CS_PIN, HIGH);
  digitalWrite(RES_PIN, HIGH);
  delay(20);
  digitalWrite(RES_PIN, LOW);
  delay(20);
  digitalWrite(RES_PIN, HIGH);
  delay(20);
  const uint8_t init[] = {
    0xAE, 0xA0, 0x72, 0xA1, 0x00, 0xA2, 0x00, 0xA4, 0xA8, 0x3F,
    0xAD, 0x8E, 0xB0, 0x0B, 0xB1, 0x31, 0xB3, 0xF0, 0x8A, 0x64,
    0x8B, 0x78, 0x8C, 0x64, 0xBB, 0x3A, 0xBE, 0x3E, 0x87, 0x06,
    0x81, 0x91, 0x82, 0x50, 0x83, 0x7D};
  for (uint8_t v : init) command(v);
  clearScreen();
  command(0xAF);  // screen on only once it is blank
}

// wipe one line and write it again, leaving the rest of the screen alone
void line(int y, int size, const char *s, Colour c) {
  box(0, y, 96, 7 * size, BLACK);
  text(0, y, s, size, c);
}

void show() {
  const char *link = WiFi.status() != WL_CONNECTED ? "NO WI-FI"
                     : (lastOk && millis() - lastOk < 15000) ? "PUCA OK"
                     : "NO PUCA";
  String m = mode;
  m.toUpperCase();
  static bool drawnOn = false;
  static String drawnMode, drawnLink, drawnAir;
  String air = isnan(temp) || isnan(humidity)
                   ? String("NO SENSOR")
                   : String(temp, 1) + "C  " + String(humidity, 0) + "%";
  static unsigned long fullAt = 0;

  // full reset at start, when the relay switches, and every 10 min to clear glitches
  bool full = fullAt == 0 || heatOn != drawnOn || millis() - fullAt >= 600000;
  if (full) {
    delay(300);  // let the relay settle before talking to the screen
    screenBegin();
    fullAt = millis();
    text(0, 0, "HEATING", 1, WHITE);
    text(0, 13, heatOn ? "ON" : "OFF", 4, heatOn ? ORANGE : GREY);
  }
  if (full || m != drawnMode) {  // mode sits to the right of HEATING
    box(48, 0, 48, 7, BLACK);
    text(48, 0, m.c_str(), 1, WHITE);
  }
  if (full || air != drawnAir) line(45, 1, air.c_str(), WHITE);
  if (full || drawnLink != link) line(56, 1, link, WHITE);
  drawnOn = heatOn;
  drawnMode = m;
  drawnLink = link;
  drawnAir = air;
}

void joinWifi() {
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  WiFi.setTxPower(WIFI_POWER_8_5dBm);  // known workaround for Super Mini connection trouble
  WiFi.setSleep(false);                // keep the radio awake
}

void setup() {
  Serial.begin(115200);
  digitalWrite(RELAY_PIN, RELAY_OFF);
  pinMode(RELAY_PIN, OUTPUT);
  relay(false);
  dht.begin();
  screenBegin();
  show();
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  // two access points share the name: join the stronger one
  WiFi.setScanMethod(WIFI_ALL_CHANNEL_SCAN);
  WiFi.setSortMethod(WIFI_CONNECT_AP_BY_SIGNAL);
  joinWifi();
  MDNS.begin("puca-heating");
}

void loop() {
  // still not connected after 30 s: start the connection again from scratch
  static unsigned long seenAt = 0;
  if (WiFi.status() == WL_CONNECTED) {
    seenAt = millis();
  } else if (millis() - seenAt > 30000) {
    seenAt = millis();
    WiFi.disconnect();
    joinWifi();
  }

  temp = dht.readTemperature();
  humidity = dht.readHumidity();

  static bool reported = false;
  if (WiFi.status() == WL_CONNECTED) {
    if (puca == IPAddress()) puca = MDNS.queryHost("puca");
    if (puca != IPAddress()) {
      HTTPClient http;
      http.setTimeout(3000);
      // tell Puca what the relay is set to now, and ask what it should be
      reported = heatOn;
      String url = "http://" + puca.toString() + "/api/heating/relay?actual=" + String(heatOn ? 1 : 0);
      if (!isnan(temp) && !isnan(humidity))
        url += "&temp=" + String(temp, 1) + "&humidity=" + String(humidity, 1);
      http.begin(url);
      if (http.GET() == 200) {
        String body = http.getString();
        lastOk = millis();
        relay(body.indexOf("\"on\": true") >= 0);
        mode = body.indexOf("boost") >= 0      ? "Boost"
               : body.indexOf("schedule") >= 0 ? "Schedule"
                                               : "Off";
        Serial.println(body);
      } else {
        puca = IPAddress();  // look the Pi up again next time
        Serial.println("no answer from Puca");
      }
      http.end();
    }
  }
  if (millis() - lastOk > FAILSAFE_MS) relay(false);
  show();
  // just switched: report back straight away instead of waiting
  delay(heatOn != reported ? 200 : 5000);
}
