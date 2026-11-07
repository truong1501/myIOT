// Hardware bring-up: PSRAM, display, touch, microphone, speaker, button and DHT22, each reported on serial.
// The DHT22 reading also goes to the MQTT broker, where Home Assistant discovers it.
// Keys on the serial monitor: t = tone, r = record 3 s and play back, c = calibrate touch, w = Wi-Fi off/on,
// 1-4 = force a display chip.
#include <Arduino.h>
#include <ArduinoJson.h>
#include <DHT.h>
#include <PubSubClient.h>
#include <SPI.h>
#include <WiFi.h>
#include <driver/i2s.h>
#include <stdarg.h>
#include "mqtt_secrets.h"
// Wi-Fi and broker address stay in one place, in environment_node's secrets.h.
#include "../../../../../environment_node/include/secrets.h"

const int MIC_WS = 4, MIC_SCK = 5, MIC_SD = 6;
const int AMP_DIN = 7, AMP_BCLK = 15, AMP_LRC = 16;
const int LCD_CS = 41, LCD_RST = 39, LCD_DC = 40, LCD_MOSI = 47, LCD_SCK = 21, LCD_LED = 42, LCD_MISO = 14;
const int TOUCH_CLK = 9, TOUCH_CS = 10, TOUCH_DIN = 8, TOUCH_DO = 12, TOUCH_IRQ = 11;
const int BUTTON = 17;
const int DHT_DATA = 18;

const uint32_t DHT_INTERVAL_MS = 3000;  // the DHT22 cannot be read more often than every 2 s

// environment_node owns aquarium/.../telemetry/environment; this board reports the room under its own names.
const char *const MQTT_USER = "jarvis_01";
const char *const TELEMETRY_TOPIC = "aquarium/v1/tank_01/telemetry/room_environment";
const char *const STATUS_TOPIC = "aquarium/v1/tank_01/nodes/jarvis/status";
const uint32_t MQTT_PUBLISH_MS = 60000;
const uint32_t MQTT_RETRY_MS = 10000;
const int MQTT_EXPIRE_SECONDS = 300;  // Home Assistant shows "unavailable" after five missed readings
const int MQTT_BUFFER_BYTES = 1024;

const int SAMPLE_RATE = 24000;
const int RECORD_SECONDS = 3;
const int TONE_HZ = 1000;
const int TONE_AMPLITUDE = 10000;  // about -10 dBFS, clearly audible without being deafening
const int TOUCH_BEEP_MS = 150;
const uint32_t LCD_WRITE_HZ = 20000000;  // jumper wires do not hold the 40 MHz these chips allow
const uint32_t LCD_READ_HZ = 5000000;
const uint32_t TOUCH_HZ = 2000000;
const int TOUCH_SAMPLES = 5;
const int TOUCH_MIN_PRESSURE = 400;  // below this the X and Y readings are not a real position
const int TOUCH_TARGET_INSET = 20;

struct Chip {
  const char *name;
  int width, height;
  uint8_t madctl;
  bool invert;
  int bytesPerPixel;  // the ILI9488 cannot take 16-bit pixels over SPI
};
const Chip CHIPS[] = {
    {"ILI9341", 240, 320, 0x48, false, 2},
    {"ST7789", 240, 320, 0x00, true, 2},
    {"ILI9488", 320, 480, 0x48, false, 3},
    {"ST7796", 320, 480, 0x48, true, 2},
};
const Chip *chip = &CHIPS[0];

SPIClass lcdBus(FSPI);
SPIClass touchBus(HSPI);
uint8_t lineBuffer[480 * 3];
DHT dht(DHT_DATA, DHT22);
float roomTemperature = NAN, roomHumidity = NAN;
WiFiClient mqttTransport;
PubSubClient mqtt(mqttTransport);
IPAddress mqttBroker;
char mqttClientId[32];
bool mqttConfigured = false;

// The DevKitC has two USB ports; which one is plugged in decides which of these reaches the PC.
void say(const char *format, ...) {
  char text[200];
  va_list args;
  va_start(args, format);
  vsnprintf(text, sizeof(text), format, args);
  va_end(args);
  Serial.print(text);
  Serial0.print(text);
}

void lcdCommand(uint8_t command, const uint8_t *data = nullptr, size_t size = 0) {
  lcdBus.beginTransaction(SPISettings(LCD_WRITE_HZ, MSBFIRST, SPI_MODE0));
  digitalWrite(LCD_CS, LOW);
  digitalWrite(LCD_DC, LOW);
  lcdBus.transfer(command);
  digitalWrite(LCD_DC, HIGH);
  for (size_t i = 0; i < size; i++) lcdBus.transfer(data[i]);
  digitalWrite(LCD_CS, HIGH);
  lcdBus.endTransaction();
}

void lcdCommandList(uint8_t command, std::initializer_list<uint8_t> data) {
  lcdCommand(command, data.begin(), data.size());
}

void lcdRead(uint8_t command, uint8_t *out, size_t size) {
  lcdBus.beginTransaction(SPISettings(LCD_READ_HZ, MSBFIRST, SPI_MODE0));
  digitalWrite(LCD_CS, LOW);
  digitalWrite(LCD_DC, LOW);
  lcdBus.transfer(command);
  digitalWrite(LCD_DC, HIGH);
  for (size_t i = 0; i < size; i++) out[i] = lcdBus.transfer(0);
  digitalWrite(LCD_CS, HIGH);
  lcdBus.endTransaction();
}

const Chip *identifyChip() {
  uint8_t d3[4], id04[4];
  lcdRead(0xD3, d3, sizeof(d3));
  lcdRead(0x04, id04, sizeof(id04));
  say("Man hinh: doc ID D3 = %02X %02X %02X %02X, 04 = %02X %02X %02X %02X\n", d3[0], d3[1], d3[2], d3[3], id04[0],
      id04[1], id04[2], id04[3]);
  if (d3[2] == 0x93 && d3[3] == 0x41) return &CHIPS[0];
  if (d3[2] == 0x94 && d3[3] == 0x88) return &CHIPS[2];
  if (d3[2] == 0x77 && d3[3] == 0x96) return &CHIPS[3];
  // Register 04 starts with one dummy clock, so the ID sits one bit late.
  uint32_t raw = (uint32_t)id04[0] << 24 | (uint32_t)id04[1] << 16 | (uint32_t)id04[2] << 8 | id04[3];
  if ((raw << 1) >> 8 == 0x858552) return &CHIPS[1];
  return nullptr;
}

void lcdFill(int x, int y, int width, int height, uint8_t red, uint8_t green, uint8_t blue) {
  uint16_t x2 = x + width - 1, y2 = y + height - 1;
  lcdCommandList(0x2A, {(uint8_t)(x >> 8), (uint8_t)x, (uint8_t)(x2 >> 8), (uint8_t)x2});
  lcdCommandList(0x2B, {(uint8_t)(y >> 8), (uint8_t)y, (uint8_t)(y2 >> 8), (uint8_t)y2});
  size_t lineSize = width * chip->bytesPerPixel;
  for (int i = 0; i < width; i++) {
    if (chip->bytesPerPixel == 3) {
      lineBuffer[i * 3] = red;
      lineBuffer[i * 3 + 1] = green;
      lineBuffer[i * 3 + 2] = blue;
    } else {
      uint16_t pixel = (red & 0xF8) << 8 | (green & 0xFC) << 3 | blue >> 3;
      lineBuffer[i * 2] = pixel >> 8;
      lineBuffer[i * 2 + 1] = pixel;
    }
  }
  lcdBus.beginTransaction(SPISettings(LCD_WRITE_HZ, MSBFIRST, SPI_MODE0));
  digitalWrite(LCD_CS, LOW);
  digitalWrite(LCD_DC, LOW);
  lcdBus.transfer(0x2C);
  digitalWrite(LCD_DC, HIGH);
  for (int row = 0; row < height; row++) lcdBus.writeBytes(lineBuffer, lineSize);
  digitalWrite(LCD_CS, HIGH);
  lcdBus.endTransaction();
}

// Red, green, blue and white from top to bottom: a swapped or inverted panel is visible at once.
void lcdShowBars() {
  int bar = chip->height / 4;
  lcdFill(0, 0, chip->width, bar, 255, 0, 0);
  lcdFill(0, bar, chip->width, bar, 0, 255, 0);
  lcdFill(0, bar * 2, chip->width, bar, 0, 0, 255);
  lcdFill(0, bar * 3, chip->width, chip->height - bar * 3, 255, 255, 255);
}

void lcdStart() {
  lcdCommand(0x01);  // software reset
  delay(150);
  lcdCommand(0x11);  // leave sleep
  delay(150);
  if (chip == &CHIPS[0]) {  // the ILI9341 power defaults leave some panels washed out
    lcdCommandList(0xC0, {0x23});
    lcdCommandList(0xC1, {0x10});
    lcdCommandList(0xC5, {0x3E, 0x28});
    lcdCommandList(0xC7, {0x86});
  }
  lcdCommandList(0x3A, {(uint8_t)(chip->bytesPerPixel == 3 ? 0x66 : 0x55)});
  lcdCommandList(0x36, {chip->madctl});
  lcdCommand(chip->invert ? 0x21 : 0x20);
  lcdCommand(0x29);  // display on
  delay(20);
  lcdShowBars();
  say("Man hinh: da chay voi %s %dx%d. Dung phai la 4 vach do, xanh la, xanh duong, trang tu tren xuong.\n", chip->name,
      chip->width, chip->height);
}

void setupDisplay() {
  pinMode(LCD_CS, OUTPUT);
  digitalWrite(LCD_CS, HIGH);
  pinMode(LCD_DC, OUTPUT);
  pinMode(LCD_RST, OUTPUT);
  pinMode(LCD_LED, OUTPUT);
  digitalWrite(LCD_LED, HIGH);
  lcdBus.begin(LCD_SCK, LCD_MISO, LCD_MOSI, -1);
  digitalWrite(LCD_RST, LOW);
  delay(20);
  digitalWrite(LCD_RST, HIGH);
  delay(150);
  const Chip *found = identifyChip();
  if (found) {
    chip = found;
    say("Man hinh: nhan ra chip %s\n", chip->name);
  } else {
    say("Man hinh: KHONG nhan ra chip, thu ILI9341. Neu hinh sai, go 1-4 de doi chip (1 ILI9341, 2 ST7789, 3 ILI9488, 4 ST7796).\n");
  }
  lcdStart();
}

uint16_t readTouchAxis(uint8_t command) {
  touchBus.transfer(command);
  return touchBus.transfer16(0) >> 3;
}

struct RawTouch {
  int x, y, pressure;
};

// Panel readings at the calibration targets, measured on this panel with key c.
struct TouchMap {
  bool swap;
  int left, right, top, bottom;
};
TouchMap touchMap = {false, 443, 3494, 3683, 595};

RawTouch readTouch() {
  RawTouch sum = {0, 0, 0};
  touchBus.beginTransaction(SPISettings(TOUCH_HZ, MSBFIRST, SPI_MODE0));
  digitalWrite(TOUCH_CS, LOW);
  const int z1 = readTouchAxis(0xB1);
  const int z2 = readTouchAxis(0xC1);
  readTouchAxis(0xD0);  // the panel settles during the first conversion
  readTouchAxis(0x90);
  for (int i = 0; i < TOUCH_SAMPLES; i++) {
    sum.x += readTouchAxis(0xD0);
    sum.y += readTouchAxis(0x90);
  }
  digitalWrite(TOUCH_CS, HIGH);
  touchBus.endTransaction();
  return {sum.x / TOUCH_SAMPLES, sum.y / TOUCH_SAMPLES, z1 + 4095 - z2};
}

void playTone(int milliseconds = 1000);

void pollTouch() {
  static uint32_t lastReport = 0;
  static bool wasTouched = false;
  if (digitalRead(TOUCH_IRQ) == HIGH) {
    wasTouched = false;
    return;
  }
  // Read before anything slow: after the finger has lifted the panel returns X=0, Y=4095.
  const RawTouch raw = readTouch();
  if (raw.pressure < TOUCH_MIN_PRESSURE) return;
  const bool newTouch = !wasTouched;
  wasTouched = true;
  const int across = touchMap.swap ? raw.y : raw.x;
  const int down = touchMap.swap ? raw.x : raw.y;
  int x = map(across, touchMap.left, touchMap.right, TOUCH_TARGET_INSET, chip->width - 1 - TOUCH_TARGET_INSET);
  int y = map(down, touchMap.top, touchMap.bottom, TOUCH_TARGET_INSET, chip->height - 1 - TOUCH_TARGET_INSET);
  lcdFill(constrain(x, 0, chip->width - 4), constrain(y, 0, chip->height - 4), 4, 4, 0, 0, 0);
  if (millis() - lastReport > 200) {
    lastReport = millis();
    say("Cam ung: tho X=%d Y=%d, luc an %d, man hinh x=%d y=%d\n", raw.x, raw.y, raw.pressure, x, y);
  }
  if (newTouch) playTone(TOUCH_BEEP_MS);
}

// Shows a red square in one corner and returns where the panel felt the press. False after 20 s without one.
bool touchAtTarget(int x, int y, RawTouch &raw) {
  lcdFill(0, 0, chip->width, chip->height, 255, 255, 255);
  lcdFill(x - 8, y - 8, 16, 16, 255, 0, 0);
  const uint32_t started = millis();
  do {
    if (millis() - started > 20000) return false;
    delay(50);  // the first moments of a press read unreliably
    raw = readTouch();
  } while (digitalRead(TOUCH_IRQ) == HIGH || raw.pressure < TOUCH_MIN_PRESSURE);
  playTone(TOUCH_BEEP_MS);
  while (digitalRead(TOUCH_IRQ) == LOW) delay(5);
  delay(200);
  return true;
}

// Top-left, top-right, bottom-left: enough to learn which panel axis runs which way.
void calibrateTouch() {
  const int left = TOUCH_TARGET_INSET, right = chip->width - 1 - TOUCH_TARGET_INSET;
  const int top = TOUCH_TARGET_INSET, bottom = chip->height - 1 - TOUCH_TARGET_INSET;
  RawTouch a, b, c;
  say("Hieu chinh: an lan luot vao o vuong do\n");
  const bool done = touchAtTarget(left, top, a) && touchAtTarget(right, top, b) && touchAtTarget(left, bottom, c);
  if (done) {
    const bool swap = abs(b.y - a.y) > abs(b.x - a.x);
    touchMap = swap ? TouchMap{true, a.y, b.y, a.x, c.x} : TouchMap{false, a.x, b.x, a.y, c.y};
    say("Hieu chinh xong: swap=%d left=%d right=%d top=%d bottom=%d\n", touchMap.swap, touchMap.left, touchMap.right,
        touchMap.top, touchMap.bottom);
  } else {
    say("Hieu chinh: het thoi gian, giu nguyen cach cu\n");
  }
  lcdShowBars();
}

void setupMicrophone() {
  i2s_config_t config = {};
  config.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX);
  config.sample_rate = SAMPLE_RATE;
  config.bits_per_sample = I2S_BITS_PER_SAMPLE_32BIT;
  config.channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT;  // both slots, so a wrong L/R pin shows up in the report
  config.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  config.dma_buf_count = 8;
  config.dma_buf_len = 256;
  i2s_pin_config_t pins = {};
  pins.mck_io_num = I2S_PIN_NO_CHANGE;
  pins.bck_io_num = MIC_SCK;
  pins.ws_io_num = MIC_WS;
  pins.data_out_num = I2S_PIN_NO_CHANGE;
  pins.data_in_num = MIC_SD;
  ESP_ERROR_CHECK(i2s_driver_install(I2S_NUM_0, &config, 0, nullptr));
  ESP_ERROR_CHECK(i2s_set_pin(I2S_NUM_0, &pins));
}

void setupSpeaker() {
  i2s_config_t config = {};
  config.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX);
  config.sample_rate = SAMPLE_RATE;
  config.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
  config.channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT;
  config.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  config.dma_buf_count = 8;
  config.dma_buf_len = 256;
  config.tx_desc_auto_clear = true;  // silence, not a repeating buffer, when nothing is written
  i2s_pin_config_t pins = {};
  pins.mck_io_num = I2S_PIN_NO_CHANGE;
  pins.bck_io_num = AMP_BCLK;
  pins.ws_io_num = AMP_LRC;
  pins.data_out_num = AMP_DIN;
  pins.data_in_num = I2S_PIN_NO_CHANGE;
  ESP_ERROR_CHECK(i2s_driver_install(I2S_NUM_1, &config, 0, nullptr));
  ESP_ERROR_CHECK(i2s_set_pin(I2S_NUM_1, &pins));
}

void writeSpeaker(const int16_t *samples, size_t count) {
  int16_t stereo[256 * 2];
  while (count > 0) {
    size_t chunk = min(count, (size_t)256);
    for (size_t i = 0; i < chunk; i++) stereo[i * 2] = stereo[i * 2 + 1] = samples[i];
    size_t written;
    i2s_write(I2S_NUM_1, stereo, chunk * 4, &written, portMAX_DELAY);
    samples += chunk;
    count -= chunk;
  }
}

void playTone(int milliseconds) {
  say("Loa: phat am %d Hz trong %d ms\n", TONE_HZ, milliseconds);
  int16_t block[256];
  for (int done = 0; done < SAMPLE_RATE * milliseconds / 1000; done += 256) {
    for (int i = 0; i < 256; i++) {
      block[i] = TONE_AMPLITUDE * sin(2 * PI * TONE_HZ * (done + i) / SAMPLE_RATE);
    }
    writeSpeaker(block, 256);
  }
}

struct SlotLevel {
  double sum = 0, squares = 0;
  int count = 0;
  int32_t peak = 0;
  void add(int32_t sample) {
    sample >>= 8;  // the INMP441 fills the top 24 of the 32 bits
    sum += sample;
    squares += (double)sample * sample;
    count++;
    peak = max(peak, abs(sample));
  }
  float dc() const { return count ? 20 * log10(max(fabs(sum / count), 1.0) / 8388608.0) : -120; }
  // Sound only: a steady DC offset says nothing about how loud the room is.
  float dbfs() const {
    if (count == 0 || squares == 0) return -120;
    double mean = sum / count;
    double variance = squares / count - mean * mean;
    return variance > 0 ? 20 * log10(sqrt(variance) / 8388608.0) : -120;
  }
};

// Which slot the microphone answers in; recording follows the louder one.
int micSlot = 0;

void pollMicrophone() {
  static SlotLevel left, right;
  static uint32_t lastReport = 0;
  int32_t frames[128 * 2];
  size_t bytes = 0;
  i2s_read(I2S_NUM_0, frames, sizeof(frames), &bytes, pdMS_TO_TICKS(10));
  for (size_t i = 0; i + 1 < bytes / 4; i += 2) {
    left.add(frames[i]);
    right.add(frames[i + 1]);
  }
  if (millis() - lastReport < 1000) return;
  lastReport = millis();
  micSlot = right.dbfs() > left.dbfs() ? 1 : 0;
  float best = max(left.dbfs(), right.dbfs());
  say("Micro: trai %.1f dB (DC %.1f), phai %.1f dB, dinh %ld%s\n", left.dbfs(), left.dc(), right.dbfs(),
      (long)max(left.peak, right.peak), best < -100 ? "  KHONG CO TIN HIEU" : "");
  left = SlotLevel();
  right = SlotLevel();
}

void recordAndPlay() {
  const size_t total = SAMPLE_RATE * RECORD_SECONDS;
  int16_t *audio = (int16_t *)ps_malloc(total * sizeof(int16_t));
  if (!audio) {
    say("Ghi am: khong cap phat duoc PSRAM\n");
    return;
  }
  say("Ghi am: noi di trong %d giay\n", RECORD_SECONDS);
  i2s_zero_dma_buffer(I2S_NUM_0);
  size_t done = 0;
  int32_t frames[128 * 2];
  while (done < total) {
    size_t bytes = 0;
    i2s_read(I2S_NUM_0, frames, sizeof(frames), &bytes, portMAX_DELAY);
    for (size_t i = 0; i + 1 < bytes / 4 && done < total; i += 2) {
      audio[done++] = constrain(frames[i + micSlot] >> 14, -32768, 32767);  // 4x louder than a plain 16-bit cut
    }
  }
  say("Ghi am: phat lai\n");
  writeSpeaker(audio, total);
  free(audio);
}

void reportMemory() {
  say("\n=== Thu phan cung ESP32-S3 ===\n");
  say("Chip: %s, %d nhan, %lu MHz\n", ESP.getChipModel(), ESP.getChipCores(), (unsigned long)ESP.getCpuFreqMHz());
  uint32_t flash = ESP.getFlashChipSize() / (1024 * 1024);
  // The allocator keeps a little of the PSRAM for itself, so the reported size is just under 8 MB.
  uint32_t psram = (ESP.getPsramSize() + 512 * 1024) / (1024 * 1024);
  say("Flash: %lu MB (mong doi 16)%s\n", (unsigned long)flash, flash == 16 ? "" : "  SAI");
  say("PSRAM: %lu MB, %lu byte (mong doi 8)%s\n", (unsigned long)psram, (unsigned long)ESP.getPsramSize(),
      psram == 8 ? "" : "  SAI");
}

void setupMqtt();

void setup() {
  Serial0.begin(115200);
  Serial.begin(115200);
  Serial.setTxTimeoutMs(0);  // do not stall when only the UART port is plugged in
  delay(2000);               // time to open the serial monitor
  reportMemory();
  setupDisplay();
  pinMode(TOUCH_CS, OUTPUT);
  digitalWrite(TOUCH_CS, HIGH);
  pinMode(TOUCH_IRQ, INPUT_PULLUP);
  touchBus.begin(TOUCH_CLK, TOUCH_DO, TOUCH_DIN, -1);
  pinMode(BUTTON, INPUT_PULLUP);
  if (digitalRead(BUTTON) == LOW) say("Nut nhan: GPIO17 dang thong xuong GND du chua bam, kiem tra lai 2 chan nut\n");
  dht.begin();
  setupMqtt();
  setupMicrophone();
  setupSpeaker();
  playTone();
  say("San sang. Go t = am thu, r = ghi am 3 giay roi phat lai, c = hieu chinh cam ung. Bam nut hoac cham man hinh se keu.\n");
}

void handleKey(int key) {
  if (key == 't') playTone();
  if (key == 'r') recordAndPlay();
  if (key == 'c') calibrateTouch();
  if (key == 'w') {  // to compare the microphone noise with and without the radio
    if (mqttConfigured) {
      mqttConfigured = false;
      mqtt.disconnect();
      WiFi.mode(WIFI_OFF);
      say("Wi-Fi: da tat\n");
    } else {
      setupMqtt();
      say("Wi-Fi: dang bat\n");
    }
  }
  if (key >= '1' && key <= '4') {
    chip = &CHIPS[key - '1'];
    lcdStart();
  }
}

void pollButton() {
  static bool wasPressed = digitalRead(BUTTON) == LOW;  // a pin already low at boot is not a press
  bool pressed = digitalRead(BUTTON) == LOW;
  if (pressed && !wasPressed) {
    say("Nut nhan: da bam\n");
    playTone();
  }
  if (!pressed && wasPressed) say("Nut nhan: da nha\n");
  wasPressed = pressed;
}

void pollDht() {
  static uint32_t lastRead = 0;
  if (millis() - lastRead < DHT_INTERVAL_MS) return;
  lastRead = millis();
  roomTemperature = dht.readTemperature();
  roomHumidity = dht.readHumidity();
  if (isnan(roomTemperature) || isnan(roomHumidity)) {
    say("DHT22: KHONG doc duoc\n");
  } else {
    say("DHT22: %.1f C, do am %.1f %%\n", roomTemperature, roomHumidity);
  }
}

void setupMqtt() {
  if (!settings::WIFI_SSID[0] || !mqttBroker.fromString(settings::MQTT_HOST) || !JARVIS_MQTT_PASSWORD[0]) {
    say("MQTT: bo qua, chua co mat khau trong include/mqtt_secrets.h hoac Wi-Fi/dia chi broker\n");
    return;
  }
  mqttConfigured = true;
  const uint64_t mac = ESP.getEfuseMac();
  snprintf(mqttClientId, sizeof(mqttClientId), "jarvis_%04lx%08lx", (unsigned long)(mac >> 32), (unsigned long)mac);
  mqtt.setServer(mqttBroker, settings::MQTT_PORT);
  mqtt.setSocketTimeout(2);
  mqtt.setKeepAlive(15);
  mqtt.setBufferSize(MQTT_BUFFER_BYTES);
  WiFi.mode(WIFI_STA);
  WiFi.begin(settings::WIFI_SSID, settings::WIFI_PASSWORD);
}

bool publishDiscovery(bool humidity) {
  char uniqueId[64], topic[128], payload[MQTT_BUFFER_BYTES - 200];
  const char *kind = humidity ? "humidity" : "temperature";
  snprintf(uniqueId, sizeof(uniqueId), "%s_%s", mqttClientId, kind);
  snprintf(topic, sizeof(topic), "homeassistant/sensor/%s/%s/config", mqttClientId, kind);
  StaticJsonDocument<768> doc;
  doc["name"] = humidity ? "Room humidity" : "Room temperature";
  doc["unique_id"] = uniqueId;
  doc["state_topic"] = TELEMETRY_TOPIC;
  doc["value_template"] = humidity ? "{{ value_json.humidity_pct }}" : "{{ value_json.air_temp_c }}";
  doc["device_class"] = kind;
  doc["unit_of_measurement"] = humidity ? "%" : "°C";
  doc["state_class"] = "measurement";
  doc["suggested_display_precision"] = 1;
  doc["expire_after"] = MQTT_EXPIRE_SECONDS;
  doc["availability_topic"] = STATUS_TOPIC;
  JsonObject device = doc.createNestedObject("device");
  device.createNestedArray("identifiers").add(mqttClientId);
  device["name"] = "Jarvis";
  device["model"] = "ESP32-S3 N16R8 + DHT22";
  if (doc.overflowed() || measureJson(doc) >= sizeof(payload)) return false;
  serializeJson(doc, payload, sizeof(payload));
  return mqtt.publish(topic, payload, true);
}

bool publishReading() {
  static uint32_t seq = 0;
  char payload[200];
  StaticJsonDocument<200> doc;
  doc["device_id"] = MQTT_USER;
  doc["seq"] = seq++;
  doc["uptime_ms"] = (uint64_t)(esp_timer_get_time() / 1000);
  doc["air_temp_c"] = roomTemperature;
  doc["humidity_pct"] = roomHumidity;
  if (doc.overflowed()) return false;
  serializeJson(doc, payload, sizeof(payload));
  return mqtt.publish(TELEMETRY_TOPIC, payload);
}

void pollMqtt() {
  static uint32_t lastAttempt = 0, lastPublish = 0;
  static bool publishNow = false, wifiReported = false;
  if (!mqttConfigured) return;
  const bool wifiUp = WiFi.status() == WL_CONNECTED;
  if (wifiUp != wifiReported) {
    wifiReported = wifiUp;
    say(wifiUp ? "Wi-Fi: da ket noi\n" : "Wi-Fi: mat ket noi\n");
  }
  if (!wifiUp) return;
  if (!mqtt.connected()) {
    if (lastAttempt && millis() - lastAttempt < MQTT_RETRY_MS) return;
    lastAttempt = millis();
    if (!mqtt.connect(mqttClientId, MQTT_USER, JARVIS_MQTT_PASSWORD, STATUS_TOPIC, 1, true, "offline")) {
      say("MQTT: khong ket noi duoc, state=%d\n", mqtt.state());
      return;
    }
    const bool announced = mqtt.publish(STATUS_TOPIC, "online", true) && publishDiscovery(false) && publishDiscovery(true);
    say(announced ? "MQTT: da ket noi va khai bao voi Home Assistant\n" : "MQTT: da ket noi nhung khai bao LOI\n");
    publishNow = true;
  }
  mqtt.loop();
  if (!publishNow && millis() - lastPublish < MQTT_PUBLISH_MS) return;
  // A failed reading is not sent, so Home Assistant never receives a stale or empty value.
  if (isnan(roomTemperature) || isnan(roomHumidity)) return;
  publishNow = false;
  lastPublish = millis();
  say(publishReading() ? "MQTT: da gui %.1f C, %.1f %%\n" : "MQTT: gui LOI %.1f C, %.1f %%\n", roomTemperature, roomHumidity);
}

void loop() {
  pollMicrophone();
  pollTouch();
  pollButton();
  pollDht();
  pollMqtt();
  if (Serial.available()) handleKey(Serial.read());
  if (Serial0.available()) handleKey(Serial0.read());
}
