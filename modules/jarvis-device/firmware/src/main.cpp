// Jarvis device. Four modes: Sleep (screen off), Working (clock and today's tasks), Assistant (robot face and a
// voice session with the gateway) and Aquarium (readings and buttons, a control page, a system page). See setMode,
// pollModes and pollButton.
// Serial commands: "stat" prints loop, clock and DHT22 health; "c" calibrates the touch panel; for testing, "s", "say <text>", "mode <name>" (also "mode control"), "face <name>", "away".
#include <Arduino.h>
#include <ArduinoJson.h>
#include <DHT.h>
#include <Preferences.h>
#include <PubSubClient.h>
#include <SPI.h>
#include <U8g2lib.h>
#include <WebSocketsClient.h>
#include <WiFi.h>
#include <driver/i2s.h>
#include <esp_sntp.h>
#include <sys/time.h>
#include <freertos/semphr.h>
#include <stdarg.h>
#include <time.h>
#include <vector>
#include <LovyanGFX.hpp>
#include "face.h"
#include "gateway_token.h"
#include "screens.h"
#include "alarm.h"
// Wi-Fi, gateway and broker settings: include/secrets.h (copy secrets.example.h; gitignored).
#include "secrets.h"

const int MIC_WS = 4, MIC_SCK = 5, MIC_SD = 6;
const int AMP_DIN = 7, AMP_BCLK = 15, AMP_LRC = 16;
const int LCD_CS = 41, LCD_RST = 39, LCD_DC = 40, LCD_MOSI = 47, LCD_SCK = 21, LCD_LED = 42, LCD_MISO = 14;
const int TOUCH_CLK = 9, TOUCH_CS = 10, TOUCH_DIN = 8, TOUCH_DO = 12, TOUCH_IRQ = 11;
const int BUTTON = 17;
const int DHT_DATA = 18;
const int PIR_OUT = 13;

const char *const GATEWAY_HOST = settings::GATEWAY_HOST;
const int GATEWAY_PORT = 8765;
const uint32_t CONNECT_TIMEOUT_MS = 10000;
const uint32_t IDLE_CLOSE_MS = 5 * 60000;
const uint32_t MUTE_TAIL_MS = 300;  // the mic stays muted after playback, to skip room echo
const char *const GREETING =
    "Hãy chào người dùng đúng một câu, nguyên văn: Hello, tôi là Jarvis, tôi có thể hỗ trợ gì cho bạn hôm nay ta.";

const uint32_t PRESENCE_TIMEOUT_MS = 5 * 60000;
const uint32_t AQUARIUM_TIMEOUT_MS = 5 * 60000;
const uint32_t PIR_SETTLE_MS = 60000;
const uint32_t PERSON_POPUP_MS = 3000;
const uint32_t FAILED_SHOW_MS = 6000;
const uint32_t DOUBLE_CLICK_MS = 350;
const uint32_t TOUCH_HOLD_MS = 1000;
const uint32_t WAKE_MS = 1500;
const uint32_t FACE_TEST_MS = 10000;
const uint32_t PANEL_REFRESH_MS = 5000;
const uint32_t WORKING_REFRESH_MS = 60000;
const uint32_t PENDING_MS = 6000;  // how long a pressed button waits for Home Assistant to agree
const uint32_t PENDING_CHECK_FIRST_MS = 1000, PENDING_CHECK_SECOND_MS = 3000;
const float WATER_MIN_C = 25, WATER_MAX_C = 29;
const uint32_t PANEL_RETRY_MS = 5000;
const uint32_t PANEL_PING_MS = 15000, PANEL_PONG_TIMEOUT_MS = 3000;
const uint32_t NET_STALL_LOG_MS = 1000;
const uint32_t SLOW_SEND_MS = 1000;
const uint8_t PANEL_MISSED_PONGS = 2;
const uint32_t TODAY_REFRESH_MS = 60000;  // a task ticked off in the To Do app should leave the screen soon

const int SAMPLE_RATE = 24000;
const int MIC_FRAME_SAMPLES = SAMPLE_RATE / 50;  // 20 ms, like the PC client
const int MIC_FRAME_BYTES = MIC_FRAME_SAMPLES * 2;
const int MIC_SHIFT = 15;      // 32-bit slot to 16 bits, doubled: the INMP441 is quiet at desk distance
const int SPEAKER_GAIN = 2;    // speech is quiet at unity; lower this if the voice distorts with the amp on 5 V
const size_t SPEAKER_RING_BYTES = 4 * 1024 * 1024;  // about 80 s: Gemini sends faster than it plays
const size_t MIC_RING_BYTES = 96000;                // 2 s: words said while the session opens
const int CUE_HZ = 880, CUE_MS = 120, CUE_AMPLITUDE = 6000;

const uint32_t DHT_INTERVAL_MS = 5000;  // the DHT22 cannot be read more often than every 2 s
const uint32_t DHT_WARMUP_MS = 2500;    // after power-up the DHT22 answers nothing for 1-2 s
const uint32_t DHT_KEEP_MS = 90000;     // a good reading stays on screen through this many seconds of failures
const uint8_t DHT_REINIT_AFTER = 3;     // failed reads in a row before the data pin is set up again
// Clock: SNTP is (re)started once Wi-Fi has an address, and again every NTP_RETRY_MS until it has synced.
// The gateway's "panel" answer carries the Pi's time ("epoch"), which sets the clock if NTP has not.
const char *const TIME_ZONE = "ICT-7";
const char *const NTP_SERVERS[] = {"time.google.com", "vn.pool.ntp.org", "pool.ntp.org"};
const uint32_t NTP_RETRY_MS = 60000;
const time_t CLOCK_VALID_AFTER = 1704067200;  // 2024-01-01: anything earlier is the unset clock
const uint32_t BUTTON_DEBOUNCE_MS = 30;
const uint32_t TOGGLE_GUARD_MS = 500;  // one press or tap, one toggle

// Panel readings at the targets, inset from the screen edges; the serial command "c" measures and saves new ones.
// The default is the upright bring-up measurement turned to this screen; "swap" means panel Y runs across.
struct TouchMap {
  bool swap;
  int left, right, top, bottom;
};
TouchMap touchMap = {true, 3683, 595, 3494, 443};
const int TOUCH_TARGET_INSET = 20;
const int TOUCH_SAMPLES = 5;
const int TOUCH_MIN_PRESSURE = 400;  // below this the X and Y readings are not a real position

// This board reports the room under its own topic names, separate from the aquarium node.
const char *const TELEMETRY_TOPIC = "aquarium/v1/tank_01/telemetry/room_environment";
const char *const STATUS_TOPIC = "aquarium/v1/tank_01/nodes/jarvis/status";
const uint32_t MQTT_PUBLISH_MS = 60000;
const uint32_t MQTT_RETRY_MS = 10000;
const int MQTT_EXPIRE_SECONDS = 300;  // Home Assistant shows "unavailable" after five missed readings
const int MQTT_BUFFER_BYTES = 1024;

const int PANEL_W = 240, PANEL_H = 320;  // the glass, before rotation
const int SCREEN_ROTATION = 3;           // 90 degrees counter-clockwise
const int SCREEN_W = 320, SCREEN_H = 240;
const int TRANSCRIPT_Y = 180, TRANSCRIPT_LINE = 18;
const int TRANSCRIPT_MARGIN = 8;
const int TRANSCRIPT_MAX_BYTES = 800;
const int FACE_H = TRANSCRIPT_Y - 6;
const uint32_t RENDER_MS = 40;
const uint32_t REACTION_MS = 4000;
const uint32_t FACE_REQUEST_MS = 15000;  // a face asked for on purpose stays long enough to look at

enum Mode { SLEEP, WORKING, ASSISTANT, AQUARIUM };
enum Phase { IDLE, CONNECTING, LISTENING, THINKING, SPEAKING, ENDING, FAILED };

class Panel : public lgfx::LGFX_Device {
  lgfx::Panel_ILI9341 panel;  // the module does not answer an ID read; this driver matched the test bars
  lgfx::Bus_SPI bus;

 public:
  Panel() {
    auto b = bus.config();
    b.spi_host = SPI2_HOST;
    b.spi_mode = 0;
    b.freq_write = 27000000;  // as fast as the face needs; jumper wires do not hold the 40 MHz these chips allow
    b.freq_read = 5000000;
    b.pin_sclk = LCD_SCK;
    b.pin_mosi = LCD_MOSI;
    b.pin_miso = LCD_MISO;
    b.pin_dc = LCD_DC;
    bus.config(b);
    panel.setBus(&bus);
    auto p = panel.config();
    p.pin_cs = LCD_CS;
    p.pin_rst = LCD_RST;
    p.panel_width = PANEL_W;
    p.panel_height = PANEL_H;
    p.readable = true;
    p.bus_shared = false;
    panel.config(p);
    setPanel(&panel);
  }
};

// One writer task and one reader task; the counters only ever grow.
struct AudioRing {
  uint8_t *data = nullptr;
  size_t capacity = 0;
  volatile size_t written = 0, consumed = 0;

  bool begin(size_t bytes) {
    data = (uint8_t *)ps_malloc(bytes);
    capacity = bytes;
    return data != nullptr;
  }
  size_t available() const { return written - consumed; }
  size_t write(const uint8_t *source, size_t size) {
    size = min(size, capacity - available());
    size_t at = written % capacity, first = min(size, capacity - at);
    memcpy(data + at, source, first);
    memcpy(data, source + first, size - first);
    written += size;
    return size;
  }
  size_t read(uint8_t *target, size_t size) {
    size = min(size, available());
    size_t at = consumed % capacity, first = min(size, capacity - at);
    memcpy(target, data + at, first);
    memcpy(target + first, data, size - first);
    consumed += size;
    return size;
  }
  void drop() { consumed = written; }  // reader side only
};

Panel tft;
LGFX_Sprite canvas(&tft);
// The face gets its own smaller buffer: pushing only it is what makes the eyes move smoothly.
LGFX_Sprite faceCanvas(&tft), textCanvas(&tft);
lgfx::U8g2font fontVietnamese(u8g2_font_unifont_t_vietnamese2);
SPIClass touchBus(HSPI);
DHT dht(DHT_DATA, DHT22);
// The session socket can also be aborted: drop the TCP link without a close frame, which on a stalled link
// would be one more write blocking netTask.
class SessionSocket : public WebSocketsClient {
 public:
  void abort() {
    if (_client.tcp) _client.tcp->stop();
    clientDisconnect(&_client);
  }
};
SessionSocket gateway;
WebSocketsClient panelSocket;
WiFiClient mqttTransport;
PubSubClient mqtt(mqttTransport);
AudioRing speakerRing, micRing;

volatile Mode mode = WORKING;
volatile Mode nextModeAfterSession = WORKING;
volatile Phase phase = IDLE;
volatile bool sessionWanted = false;  // set by the modes in loop(); netTask follows it
volatile bool sessionEnded = false;   // the session closed itself
volatile bool greetingPending = false;
volatile bool timersWarned = false;
volatile bool panelWanted = false;
volatile bool panelConnected = false;
volatile bool panelRefresh = false;
volatile bool confirmSending = false;
volatile bool resendSet = false;
volatile bool presencePending = false;
volatile bool awayPending = false;
volatile uint32_t personSeenUntil = 0;
volatile uint32_t pendingCheckAt[2] = {0, 0};
volatile float waterTestValue = NAN;
volatile uint32_t lastTodayMs = 0;
volatile uint32_t lastPresenceMs = 0;
volatile uint32_t lastAquariumTouchMs = 0;
volatile uint32_t wakeStartedMs = 0;
volatile uint32_t faceOverrideUntil = 0;
volatile bool sessionOpen = false;  // the mic records and the socket runs
volatile bool speakerDropRequested = false;
volatile bool gatewayConnected = false;
volatile bool connectionLost = false;
volatile uint32_t lastPlayedMs = 0;
volatile uint32_t lastActiveMs = 0;
volatile uint32_t connectStartedMs = 0;
volatile int activeTimers = 0;
volatile bool endRequested = false;
bool abortLink = false;  // the next closeSession() aborts instead of closing cleanly
volatile bool mqttConnected = false;
volatile float roomTemperature = NAN, roomHumidity = NAN;
volatile uint32_t dhtGood = 0, dhtFailed = 0;   // for the serial "stat" command
volatile bool ntpRestartWanted = false;          // set by the Wi-Fi event, acted on in loop()
volatile bool ntpSynced = false;
const char *volatile clockSource = "chua co";    // "NTP" or "gateway" once the clock is set
volatile bool screenDirty = true;
volatile int speakerPeak = 0;  // makes the eyes bounce with the voice
volatile uint32_t loopCount = 0, loopMaxMs = 0;  // for the serial command "stat"
Expression reaction = Expression::Calm;
Expression faceOverride = Expression::Calm;
volatile uint32_t reactionUntil = 0;

SemaphoreHandle_t textLock;  // guards the strings and panel data below
String userText, jarvisText, noticeText, pendingSay;
String pendingSetEntity, pendingSetAction, lastSetEntity, lastSetAction, confirmEntity;
AquariumView aquarium = {};
volatile AquariumPage aquariumPageOnOpen = AquariumPage::Main;  // the gateway's "mode": "control" opens the control page
std::vector<String> piLines;
std::vector<TaskLine> tasks;
bool tasksKnown = false;
int moreTasks = 0;

void say(const char *format, ...) {
  char text[240];
  va_list args;
  va_start(args, format);
  vsnprintf(text, sizeof(text), format, args);
  va_end(args);
  Serial.print(text);
  Serial0.print(text);
}

void setText(String &target, const String &value) {
  xSemaphoreTake(textLock, portMAX_DELAY);
  target = value;
  xSemaphoreGive(textLock);
  screenDirty = true;
}

void setPhase(Phase value) {
  phase = value;
  screenDirty = true;
}

bool speakerBusy() {
  return speakerRing.available() > 0 || millis() - lastPlayedMs < MUTE_TAIL_MS;
}

// ---------- Audio ----------

void setupMicrophone() {
  i2s_config_t config = {};
  config.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX);
  config.sample_rate = SAMPLE_RATE;
  config.bits_per_sample = I2S_BITS_PER_SAMPLE_32BIT;
  config.channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT;  // L/R on GND: the mic answers in the first slot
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

void micTask(void *) {
  static int32_t frames[MIC_FRAME_SAMPLES * 2];
  static int16_t mono[MIC_FRAME_SAMPLES];
  double squares = 0;
  int counted = 0;
  uint32_t lastReport = 0;
  for (;;) {
    size_t bytes = 0;
    i2s_read(I2S_NUM_0, frames, sizeof(frames), &bytes, portMAX_DELAY);
    if (!sessionOpen) continue;
    const bool muted = speakerBusy();
    for (int i = 0; i < MIC_FRAME_SAMPLES; i++) {
      const int16_t sample = constrain(frames[i * 2] >> MIC_SHIFT, -32768, 32767);
      squares += (double)sample * sample;
      mono[i] = muted ? 0 : sample;
    }
    counted += MIC_FRAME_SAMPLES;
    micRing.write((const uint8_t *)mono, MIC_FRAME_BYTES);
    if (millis() - lastReport > 5000) {
      lastReport = millis();
      say("Micro: %.1f dB\n", 20 * log10(max(sqrt(squares / counted), 1.0) / 32768.0));
      squares = 0;
      counted = 0;
    }
  }
}

void speakerTask(void *) {
  static int16_t mono[256];
  static int16_t stereo[256 * 2];
  for (;;) {
    if (speakerDropRequested) {
      speakerRing.drop();
      i2s_zero_dma_buffer(I2S_NUM_1);
      speakerDropRequested = false;
    }
    const size_t got = speakerRing.read((uint8_t *)mono, sizeof(mono)) / 2;
    if (got == 0) {
      speakerPeak = 0;
      vTaskDelay(pdMS_TO_TICKS(5));
      continue;
    }
    int peak = 0;
    for (size_t i = 0; i < got; i++) {
      const int16_t sample = constrain(mono[i] * SPEAKER_GAIN, -32768, 32767);
      stereo[i * 2] = stereo[i * 2 + 1] = sample;
      peak = max(peak, abs((int)sample));
    }
    speakerPeak = peak;
    size_t written;
    i2s_write(I2S_NUM_1, stereo, got * 4, &written, portMAX_DELAY);
    lastPlayedMs = millis();
  }
}

// ---------- Gateway session (everything here runs in netTask) ----------

void closeSession() {
  sessionOpen = false;
  gatewayConnected = false;
  if (abortLink) {
    gateway.abort();
    abortLink = false;
  } else {
    gateway.disconnect();
  }
  speakerDropRequested = true;
  activeTimers = 0;
  endRequested = false;
  setText(userText, "");
  setText(jarvisText, "");
}

// The session ended on its own: tells the mode logic in loop() to move on.
void finishSession() {
  sessionWanted = false;
  sessionEnded = true;
}

void failSession(const char *message) {
  say("Phien: loi: %s\n", message);
  closeSession();
  setText(noticeText, message);
  setPhase(FAILED);
  finishSession();
}

void playCue() {
  static int16_t cue[SAMPLE_RATE * CUE_MS / 1000];
  const int samples = SAMPLE_RATE * CUE_MS / 1000;
  for (int i = 0; i < samples; i++) cue[i] = CUE_AMPLITUDE * sin(2 * PI * CUE_HZ * i / SAMPLE_RATE);
  speakerRing.write((const uint8_t *)cue, samples * 2);
}

void handleGatewayMessage(const uint8_t *payload, size_t length) {
  DynamicJsonDocument doc(length + 512);
  if (deserializeJson(doc, payload, length)) return;
  const char *type = doc["type"] | "";
  if (!strcmp(type, "state")) {
    const char *state = doc["state"] | "";
    say("Phien: %s\n", state);
    if (phase == ENDING) return;
    if (!strcmp(state, "listening")) setPhase(LISTENING);
    if (!strcmp(state, "thinking")) setPhase(THINKING);
    if (!strcmp(state, "speaking")) setPhase(SPEAKING);
    if (greetingPending && phase == LISTENING) {
      greetingPending = false;
      xSemaphoreTake(textLock, portMAX_DELAY);
      pendingSay = GREETING;
      xSemaphoreGive(textLock);
    }
  } else if (!strcmp(type, "transcript")) {
    const char *role = doc["role"] | "";
    String text = doc["text"] | "";
    say("%s: %s\n", role, text.c_str());
    if (text.length() > TRANSCRIPT_MAX_BYTES) text = text.substring(text.length() - TRANSCRIPT_MAX_BYTES);
    if (!strcmp(role, "user")) {
      setText(userText, text);
      setText(jarvisText, "");
    } else {
      setText(jarvisText, text);
    }
  } else if (!strcmp(type, "emotion")) {
    Expression expression;
    if (faceExpressionFromName(doc["emotion"] | "", expression)) {
      say("Phien: cam xuc %s\n", (const char *)(doc["emotion"] | ""));
      reaction = expression;
      reactionUntil = millis() + (doc["hold"] | false ? FACE_REQUEST_MS : REACTION_MS);
    }
  } else if (!strcmp(type, "clear")) {
    speakerDropRequested = true;
  } else if (!strcmp(type, "turn_done")) {
    activeTimers = doc["timers"] | 0;
    screenDirty = true;
  } else if (!strcmp(type, "mode")) {
    const char *requested = doc["mode"] | "";
    if (!strcmp(requested, "aquarium") || !strcmp(requested, "control")) {
      nextModeAfterSession = AQUARIUM;
      aquariumPageOnOpen = !strcmp(requested, "control") ? AquariumPage::Control : AquariumPage::Main;
    }
  } else if (!strcmp(type, "end_session")) {
    say("Phien: Jarvis ket thuc\n");
    endRequested = true;
    setPhase(ENDING);
  } else if (!strcmp(type, "alarm")) {
    String reply = alarmHandleCommand(doc);
    gateway.sendTXT(reply);
    lastActiveMs = millis();
  } else if (!strcmp(type, "error")) {
    const char *message = doc["message"] | "Gateway báo lỗi";
    say("Phien: gateway bao loi: %s\n", message);
    setText(noticeText, message);
  }
}

void onGatewayEvent(WStype_t type, uint8_t *payload, size_t length) {
  if (!sessionOpen) return;
  switch (type) {
    case WStype_CONNECTED:
      say("Phien: da ket noi gateway\n");
      gatewayConnected = true;
      lastActiveMs = millis();
      playCue();
      break;
    case WStype_DISCONNECTED:
      // Before the first connection the library is still retrying; the timeout in pollSession covers that.
      // Handled in pollSession, because disconnecting from inside this callback is not safe.
      if (gatewayConnected) connectionLost = true;
      break;
    case WStype_BIN:
      lastActiveMs = millis();
      if (speakerRing.write(payload, length) < length) say("Loa: day bo dem\n");
      break;
    case WStype_TEXT:
      lastActiveMs = millis();
      handleGatewayMessage(payload, length);
      break;
    default:
      break;
  }
}

void openSession() {
  if (WiFi.status() != WL_CONNECTED) {
    failSession("Chưa có Wi-Fi");
    return;
  }
  // X-Jarvis-Features tells the gateway this client can store alarms (manage_alarm).
  static const String headers = "Authorization: Bearer " GATEWAY_TOKEN "\r\nX-Jarvis-Features: alarm";
  say("Phien: dang mo\n");
  setText(noticeText, "");
  setText(userText, "");
  setText(jarvisText, "");
  micRing.drop();
  gatewayConnected = false;
  connectionLost = false;
  endRequested = false;
  greetingPending = true;
  activeTimers = 0;
  connectStartedMs = millis();
  sessionOpen = true;
  setPhase(CONNECTING);
  gateway.setExtraHeaders(headers.c_str());
  gateway.onEvent(onGatewayEvent);
  gateway.setReconnectInterval(2000);
  // A dead session socket is noticed by missing pongs instead of by a write that blocks netTask for seconds.
  gateway.enableHeartbeat(PANEL_PING_MS, PANEL_PONG_TIMEOUT_MS, PANEL_MISSED_PONGS);
  gateway.begin(GATEWAY_HOST, GATEWAY_PORT, "/");
}

void pollSession() {
  if (connectionLost && endRequested) {  // the link closed during the goodbye: a normal end
    say("Phien: gateway dong sau loi chao\n");
    closeSession();
    setPhase(IDLE);
    finishSession();
    return;
  }
  if (connectionLost) {
    failSession("Mất kết nối gateway");
    return;
  }
  if (!gatewayConnected && millis() - connectStartedMs > CONNECT_TIMEOUT_MS) {
    failSession("Không kết nối được gateway");
    return;
  }
  if (gatewayConnected) {
    static uint8_t frame[MIC_FRAME_BYTES];
    if (endRequested) micRing.drop();  // after the goodbye nothing more needs to reach the model
    for (int i = 0; i < 4 && !endRequested && micRing.available() >= MIC_FRAME_BYTES; i++) {
      micRing.read(frame, MIC_FRAME_BYTES);
      const uint32_t sendStart = millis();
      gateway.sendBIN(frame, MIC_FRAME_BYTES);
      const uint32_t sendMs = millis() - sendStart;
      if (sendMs > SLOW_SEND_MS) {
        // WiFiClient keeps retrying a stalled link for minutes; give up at once so the user can try again.
        say("Mang: gui am thanh mat %lu ms (%d dBm), dong phien\n", (unsigned long)sendMs, WiFi.RSSI());
        abortLink = true;
        failSession("Mạng chập chờn, thử lại nhé");
        return;
      }
    }
    xSemaphoreTake(textLock, portMAX_DELAY);
    String text = pendingSay;
    pendingSay = "";
    xSemaphoreGive(textLock);
    if (text.length()) {
      StaticJsonDocument<512> doc;
      doc["type"] = "text";
      doc["text"] = text;
      String message;
      serializeJson(doc, message);
      gateway.sendTXT(message);
      lastActiveMs = millis();
    }
  }
  if (endRequested && !speakerBusy()) {  // let the goodbye finish
    closeSession();
    setPhase(IDLE);
    finishSession();
  } else if (gatewayConnected && activeTimers == 0 && !speakerBusy() && millis() - lastActiveMs > IDLE_CLOSE_MS) {
    say("Phien: dong vi im lang\n");
    closeSession();
    setPhase(IDLE);
    finishSession();
  }
}

// ---------- Panel link: clock and aquarium data, never a billed Gemini session ----------

void sendPanelRequest(const char *type) {
  char message[32];
  snprintf(message, sizeof(message), "{\"type\":\"%s\"}", type);
  panelSocket.sendTXT(message);
}

void setClockFromGateway(JsonDocument &doc);  // in the Clock section below

void handlePanelData(JsonDocument &doc) {
  setClockFromGateway(doc);
  std::vector<AquariumDevice> devices;
  for (JsonObject item : doc["devices"].as<JsonArray>()) {
    AquariumDevice device;
    device.entityId = item["entity_id"] | "";
    device.name = item["name"] | "";
    device.state = item["state"] | "unavailable";
    device.unit = item["unit"] | "";
    device.readonly = item["readonly"] | false;
    device.critical = item["critical"] | false;
    device.confirmOn = item["confirm_on"] | false;
    device.panel = item["panel"] | true;  // an older gateway does not send it: everything was on the aquarium page
    device.control = item["control"] | false;
    JsonObject stepper = item["stepper"];
    device.stepper = !stepper.isNull();
    device.momentary = item["momentary"] | false;
    device.stepMin = stepper["min"] | 0.0f;
    device.stepMax = stepper["max"] | 100.0f;
    device.step = stepper["step"] | 10.0f;
    for (JsonObject option : item["options"].as<JsonArray>()) {
      device.options.push_back({String((const char *)(option["value"] | "")), String((const char *)(option["name"] | ""))});
    }
    device.role = item["role"] | "";
    device.pending = false;
    device.pendingUntil = 0;
    devices.push_back(device);
  }
  xSemaphoreTake(textLock, portMAX_DELAY);
  // A plug takes seconds to report its new state, so an older answer must not undo the press on screen.
  for (AquariumDevice &device : devices) {
    for (const AquariumDevice &old : aquarium.devices) {
      if (old.entityId != device.entityId || !old.pending) continue;
      if (device.state == old.state) {
        say("Panel: %s doi xong sau %lu ms\n", device.entityId.c_str(), millis() - (old.pendingUntil - PENDING_MS));
      } else if ((int32_t)(old.pendingUntil - millis()) > 0) {
        device.state = old.state;
        device.pending = true;
        device.pendingUntil = old.pendingUntil;
      } else {
        aquarium.notice = "Chưa đổi được " + device.name;
      }
    }
  }
  aquarium.devices = devices;
  aquarium.known = true;
  aquarium.levelDelta = doc["level_delta_cm"].isNull() ? NAN : doc["level_delta_cm"].as<float>();
  JsonObject system = doc["system"];
  piLines.clear();
  if (!system["cpu_temp_c"].isNull()) piLines.push_back("Pi: CPU " + String(system["cpu_temp_c"].as<float>(), 1) + "°C");
  if (!system["load"].isNull()) piLines.push_back("Pi: tải " + String(system["load"].as<float>(), 2));
  if (!system["ram_used_pct"].isNull()) piLines.push_back("Pi: RAM " + String(system["ram_used_pct"].as<float>(), 0) + "%");
  xSemaphoreGive(textLock);
  screenDirty = true;
}

void handleTodayData(JsonDocument &doc) {
  xSemaphoreTake(textLock, portMAX_DELAY);
  tasksKnown = doc["ok"] | false;
  tasks.clear();
  moreTasks = doc["more"] | 0;
  for (JsonObject item : doc["items"].as<JsonArray>()) {
    tasks.push_back({String((const char *)(item["title"] | "")), item["overdue"] | false});
  }
  xSemaphoreGive(textLock);
  screenDirty = true;
}

void handleSetResult(JsonDocument &doc) {
  const char *entity = doc["entity_id"] | "";
  if (doc.containsKey("needs_confirmation") && confirmSending) {
    // The person already confirmed on the screen; this repeat is the gateway's second step.
    confirmSending = false;
    resendSet = true;
    say("Panel: xac nhan lan hai cho %s\n", entity);
    return;
  }
  confirmSending = false;
  xSemaphoreTake(textLock, portMAX_DELAY);
  if (doc.containsKey("error")) aquarium.notice = (const char *)(doc["error"] | "Lỗi");
  for (AquariumDevice &device : aquarium.devices) {
    if (doc.containsKey("needs_confirmation") && device.entityId == entity) {
      aquarium.confirmName = device.name;  // not expected: the dialog always comes first
      aquarium.confirmTurnOn = lastSetAction == "on";
      confirmEntity = entity;
    }
    if (!doc.containsKey("ok") && device.entityId == entity) device.pending = false;
  }
  xSemaphoreGive(textLock);
  say("Panel: ket qua %s %s\n", entity, doc.containsKey("ok") ? "ok" : "khong");
  panelRefresh = true;
  screenDirty = true;
}

void onPanelEvent(WStype_t type, uint8_t *payload, size_t length) {
  if (type == WStype_CONNECTED) {
    say("Panel: da ket noi\n");
    panelConnected = true;
    panelRefresh = true;
    lastTodayMs = 0;
    screenDirty = true;
  } else if (type == WStype_DISCONNECTED) {
    panelConnected = false;
    screenDirty = true;
  } else if (type == WStype_TEXT) {
    DynamicJsonDocument doc(length * 2 + 1024);
    if (deserializeJson(doc, payload, length)) return;
    const char *kind = doc["type"] | "";
    if (!strcmp(kind, "panel")) handlePanelData(doc);
    if (!strcmp(kind, "today")) handleTodayData(doc);
    if (!strcmp(kind, "set_result")) handleSetResult(doc);
  }
}

void pollPanel() {
  static bool running = false;
  static uint32_t lastGetMs = 0;
  const bool refreshDue = pendingCheckAt[0] && (int32_t)(millis() - pendingCheckAt[0]) >= 0;
  if (refreshDue) {
    pendingCheckAt[0] = pendingCheckAt[1];
    pendingCheckAt[1] = 0;
    panelRefresh = true;
  }
  if (panelWanted != running) {
    running = panelWanted;
    if (running) {
      static const String headers = "Authorization: Bearer " GATEWAY_TOKEN;
      panelSocket.setExtraHeaders(headers.c_str());
      panelSocket.onEvent(onPanelEvent);
      panelSocket.setReconnectInterval(PANEL_RETRY_MS);
      // Without a heartbeat a link the gateway already closed (restart, NAT timeout) looks alive until the next
      // send, up to a minute later. Ping every 15 s; two missed pongs drop it so it reconnects at once.
      panelSocket.enableHeartbeat(PANEL_PING_MS, PANEL_PONG_TIMEOUT_MS, PANEL_MISSED_PONGS);
      panelSocket.begin(GATEWAY_HOST, GATEWAY_PORT, "/panel");
    } else {
      panelSocket.disconnect();
      panelConnected = false;
    }
  }
  if (!running) return;
  panelSocket.loop();
  if (!panelConnected) return;
  if (awayPending) {
    awayPending = false;
    presencePending = false;
    sendPanelRequest("away");
  }
  if (presencePending) {
    presencePending = false;
    sendPanelRequest("presence");
  }
  if (mode == WORKING && (lastTodayMs == 0 || millis() - lastTodayMs > TODAY_REFRESH_MS)) {
    lastTodayMs = millis() | 1;
    sendPanelRequest("today");
  }
  const uint32_t getEvery = mode == AQUARIUM ? PANEL_REFRESH_MS : WORKING_REFRESH_MS;  // Working only needs the water alert
  if ((mode == AQUARIUM || mode == WORKING) && (panelRefresh || millis() - lastGetMs > getEvery)) {
    panelRefresh = false;
    lastGetMs = millis();
    sendPanelRequest("get");
  }
  xSemaphoreTake(textLock, portMAX_DELAY);
  String entity = pendingSetEntity, action = pendingSetAction;
  if (resendSet) {
    entity = lastSetEntity;
    action = lastSetAction;
    resendSet = false;
  }
  pendingSetEntity = "";
  if (entity.length()) {
    lastSetEntity = entity;
    lastSetAction = action;
  }
  xSemaphoreGive(textLock);
  if (entity.length()) {
    StaticJsonDocument<256> doc;
    doc["type"] = "set";
    doc["entity_id"] = entity;
    doc["action"] = action;
    String message;
    serializeJson(doc, message);
    panelSocket.sendTXT(message);
  }
}

void netTask(void *) {
  uint32_t lastLoopMs = millis();
  for (;;) {
    // A blocking socket write stops pings, the panel and the session at once; log it so drops can be explained.
    const uint32_t gap = millis() - lastLoopMs;
    if (gap > NET_STALL_LOG_MS) say("Mang: netTask bi chan %lu ms (%d dBm)\n", (unsigned long)gap, WiFi.RSSI());
    lastLoopMs = millis();
    if (sessionWanted != sessionOpen) {
      if (sessionWanted) {
        openSession();
      } else {
        say("Phien: nguoi dung dong\n");
        closeSession();
        setPhase(IDLE);
      }
    }
    if (sessionOpen) {
      gateway.loop();
      if (sessionOpen) pollSession();
    }
    vTaskDelay(sessionOpen ? 1 : pdMS_TO_TICKS(10));
  }
}

// The panel link has its own task, so a voice session stuck in a socket write cannot take it down too.
void panelTask(void *) {
  for (;;) {
    pollPanel();
    vTaskDelay(pdMS_TO_TICKS(10));
  }
}

// ---------- Room sensor over MQTT ----------

bool publishDiscovery(const char *clientId, bool humidity) {
  char uniqueId[64], topic[128], payload[MQTT_BUFFER_BYTES - 200];
  const char *kind = humidity ? "humidity" : "temperature";
  snprintf(uniqueId, sizeof(uniqueId), "%s_%s", clientId, kind);
  snprintf(topic, sizeof(topic), "homeassistant/sensor/%s/%s/config", clientId, kind);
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
  device.createNestedArray("identifiers").add(clientId);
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
  doc["device_id"] = settings::MQTT_USER;
  doc["seq"] = seq++;
  doc["uptime_ms"] = (uint64_t)(esp_timer_get_time() / 1000);
  doc["air_temp_c"] = (float)roomTemperature;
  doc["humidity_pct"] = (float)roomHumidity;
  if (doc.overflowed()) return false;
  serializeJson(doc, payload, sizeof(payload));
  return mqtt.publish(TELEMETRY_TOPIC, payload);
}

void mqttTask(void *) {
  IPAddress broker;
  if (!broker.fromString(settings::MQTT_HOST) || !settings::MQTT_PASSWORD[0]) {
    say("MQTT: bo qua, thieu mat khau hoac dia chi broker\n");
    vTaskDelete(nullptr);
  }
  char clientId[32];
  const uint64_t mac = ESP.getEfuseMac();
  snprintf(clientId, sizeof(clientId), "jarvis_%04lx%08lx", (unsigned long)(mac >> 32), (unsigned long)mac);
  mqtt.setServer(broker, settings::MQTT_PORT);
  mqtt.setSocketTimeout(2);
  mqtt.setKeepAlive(60);  // at 15 s the broker kept dropping the board every few minutes
  mqtt.setBufferSize(MQTT_BUFFER_BYTES);
  uint32_t lastPublish = 0;
  bool publishNow = false;
  for (;;) {
    vTaskDelay(pdMS_TO_TICKS(100));
    if (WiFi.status() != WL_CONNECTED) continue;
    if (!mqtt.connected()) {
      mqttConnected = false;
      screenDirty = true;
      if (!mqtt.connect(clientId, settings::MQTT_USER, settings::MQTT_PASSWORD, STATUS_TOPIC, 1, true, "offline")) {
        say("MQTT: khong ket noi duoc, state=%d\n", mqtt.state());
        vTaskDelay(pdMS_TO_TICKS(MQTT_RETRY_MS));
        continue;
      }
      const bool announced =
          mqtt.publish(STATUS_TOPIC, "online", true) && publishDiscovery(clientId, false) && publishDiscovery(clientId, true);
      say(announced ? "MQTT: da ket noi\n" : "MQTT: da ket noi nhung khai bao LOI\n");
      mqttConnected = true;
      screenDirty = true;
      publishNow = true;
    }
    mqtt.loop();
    if (!publishNow && millis() - lastPublish < MQTT_PUBLISH_MS) continue;
    // A failed reading is not sent, so Home Assistant never receives a stale or empty value.
    if (isnan(roomTemperature) || isnan(roomHumidity)) continue;
    publishNow = false;
    lastPublish = millis();
    if (!publishReading()) say("MQTT: gui LOI\n");
  }
}

// A single failed read no longer blanks the screen: the last good reading stays for DHT_KEEP_MS. After a few
// failures in a row the data pin is set up again, since a sensor that missed its start signal at power-up can stay
// silent otherwise.
void pollDht() {
  static uint32_t lastRead = 0, lastGoodMs = 0;
  static uint8_t failedInRow = 0;
  if (millis() < DHT_WARMUP_MS) return;
  if (lastRead && millis() - lastRead < DHT_INTERVAL_MS) return;
  lastRead = millis();
  const float temperature = dht.readTemperature(false, true);  // force: our own interval already paces it
  const float humidity = dht.readHumidity();                    // from the same read
  if (isnan(temperature) || isnan(humidity)) {
    dhtFailed++;
    failedInRow = failedInRow < 255 ? failedInRow + 1 : 255;
    if (failedInRow == 1 || failedInRow % 12 == 0) say("DHT22: KHONG doc duoc (%u lan lien tiep, GPIO%d muc %d)\n", failedInRow, DHT_DATA, digitalRead(DHT_DATA));
    if (failedInRow % DHT_REINIT_AFTER == 0) {
      pinMode(DHT_DATA, INPUT_PULLUP);
      dht.begin();
      say("DHT22: khoi dong lai chan du lieu\n");
    }
    if (!isnan(roomTemperature) && millis() - lastGoodMs > DHT_KEEP_MS) {
      roomTemperature = NAN;
      roomHumidity = NAN;
      screenDirty = true;
    }
    return;
  }
  if (failedInRow) say("DHT22: doc lai duoc sau %u lan loi\n", failedInRow);
  failedInRow = 0;
  dhtGood++;
  lastGoodMs = millis();
  if (temperature != roomTemperature || humidity != roomHumidity) screenDirty = true;
  roomTemperature = temperature;
  roomHumidity = humidity;
}

// ---------- Clock ----------

bool clockValid() { return time(nullptr) > CLOCK_VALID_AFTER; }

void onNtpSync(struct timeval *) {
  ntpSynced = true;
  clockSource = "NTP";
  screenDirty = true;
}

void startNtp() {
  configTzTime(TIME_ZONE, NTP_SERVERS[0], NTP_SERVERS[1], NTP_SERVERS[2]);
}

// SNTP started before Wi-Fi has an address can fail its first lookups and then wait a long time; so it starts
// at each new address, and again every minute until the first sync.
void pollClock() {
  static uint32_t lastStart = 0;
  static bool started = false;
  if (WiFi.status() != WL_CONNECTED) return;
  const bool retry = !ntpSynced && started && millis() - lastStart > NTP_RETRY_MS;
  if (ntpRestartWanted || retry) {
    if (retry) say("Gio: NTP chua dong bo, thu lai (%s)\n", clockValid() ? "dang dung gio tu gateway" : "chua co gio");
    ntpRestartWanted = false;
    started = true;
    lastStart = millis();
    startNtp();
  }
  static bool announced = false;
  if (ntpSynced && !announced) {
    announced = true;
    say("Gio: da dong bo NTP\n");
  }
}

// The Pi keeps its own clock in sync, so its time is a fallback while NTP has not answered.
void setClockFromGateway(JsonDocument &doc) {
  const int64_t epoch = doc["epoch"] | (int64_t)0;
  if (ntpSynced || epoch <= CLOCK_VALID_AFTER) return;
  const time_t now = time(nullptr);
  if (now > CLOCK_VALID_AFTER && llabs((long long)(now - epoch)) < 5) return;  // already close enough
  struct timeval tv = {(time_t)epoch, 0};
  settimeofday(&tv, nullptr);
  setenv("TZ", TIME_ZONE, 1);
  tzset();
  clockSource = "gateway";
  say("Gio: lay tu gateway (NTP chua dong bo)\n");
  screenDirty = true;
}

// ---------- Modes ----------

const char *modeName(Mode value) {
  switch (value) {
    case SLEEP: return "sleep";
    case ASSISTANT: return "assistant";
    case AQUARIUM: return "aquarium";
    default: return "working";
  }
}

void markPresence() { lastPresenceMs = millis(); }

void setMode(Mode value) {
  if (value == mode) return;
  say("Che do: %s\n", modeName(value));
  if (mode == ASSISTANT) {
    sessionWanted = false;
    timersWarned = false;
    setText(noticeText, "");
  }
  if (mode == AQUARIUM) {
    xSemaphoreTake(textLock, portMAX_DELAY);
    aquarium.page = AquariumPage::Main;
    aquarium.confirmName = "";
    aquarium.notice = "";
    xSemaphoreGive(textLock);
  }
  mode = value;
  digitalWrite(LCD_LED, value == SLEEP ? LOW : HIGH);
  panelWanted = value != ASSISTANT;  // stays up in Sleep, so the gateway hears about arriving and leaving
  if (value == SLEEP) awayPending = true;
  if (value == WORKING) lastTodayMs = 0;
  if (value == WORKING || value == AQUARIUM) panelRefresh = true;
  markPresence();
  if (value == ASSISTANT) {
    wakeStartedMs = millis();
    sessionEnded = false;
    nextModeAfterSession = WORKING;
    setPhase(CONNECTING);
    sessionWanted = true;
  }
  if (value == AQUARIUM) {
    lastAquariumTouchMs = millis();
    xSemaphoreTake(textLock, portMAX_DELAY);
    aquarium.page = aquariumPageOnOpen;
    xSemaphoreGive(textLock);
    aquariumPageOnOpen = AquariumPage::Main;  // the double click always opens the aquarium page
  }
  screenDirty = true;
}

void pollModes() {
  const uint32_t now = millis();
  if (mode == WORKING && now - lastPresenceMs > PRESENCE_TIMEOUT_MS) setMode(SLEEP);
  if (mode == AQUARIUM && now - lastAquariumTouchMs > AQUARIUM_TIMEOUT_MS) setMode(WORKING);
  if (mode == ASSISTANT && sessionEnded) {
    // A failure stays on screen for a moment, so the sad face and the reason can be read.
    if (phase == FAILED) {
      static uint32_t failedAt = 0;
      if (failedAt == 0) failedAt = now | 1;
      if (now - failedAt < FAILED_SHOW_MS) return;
      failedAt = 0;
    }
    sessionEnded = false;
    setMode(nextModeAfterSession);
  }
}

void pollPir() {
  static bool last = false;
  if (millis() < PIR_SETTLE_MS) return;  // the module gives false triggers while it warms up
  const bool seen = digitalRead(PIR_OUT) == HIGH;
  if (seen && !last) {
    say("PIR: co nguoi\n");
    presencePending = true;
  }
  last = seen;
  const bool showing = millis() < personSeenUntil;
  if (seen) personSeenUntil = millis() + PERSON_POPUP_MS;
  if (showing != (millis() < personSeenUntil)) screenDirty = true;
  if (!seen) return;
  markPresence();
  if (mode == SLEEP) setMode(WORKING);
}

// ---------- Touch and button ----------

uint16_t readTouchAxis(uint8_t command) {
  touchBus.transfer(command);
  return touchBus.transfer16(0) >> 3;
}

// False when the panel is not really being pressed; its X and Y are meaningless then.
bool readTouchRaw(int &rawX, int &rawY) {
  int sumX = 0, sumY = 0;
  touchBus.beginTransaction(SPISettings(2000000, MSBFIRST, SPI_MODE0));
  digitalWrite(TOUCH_CS, LOW);
  const int z1 = readTouchAxis(0xB1);
  const int z2 = readTouchAxis(0xC1);
  readTouchAxis(0xD0);  // the panel settles during the first conversion
  readTouchAxis(0x90);
  for (int i = 0; i < TOUCH_SAMPLES; i++) {
    sumX += readTouchAxis(0xD0);
    sumY += readTouchAxis(0x90);
  }
  digitalWrite(TOUCH_CS, HIGH);
  touchBus.endTransaction();
  rawX = sumX / TOUCH_SAMPLES;
  rawY = sumY / TOUCH_SAMPLES;
  return z1 + 4095 - z2 >= TOUCH_MIN_PRESSURE;
}

// Shows a red square and returns where the panel felt the press. False after 20 s without one.
bool touchAtTarget(int x, int y, int &rawX, int &rawY) {
  canvas.fillScreen(lgfx::color565(255, 255, 255));
  canvas.fillRect(x - 8, y - 8, 16, 16, lgfx::color565(255, 0, 0));
  canvas.pushSprite(0, 0);
  const uint32_t started = millis();
  for (;;) {
    if (millis() - started > 20000) return false;
    delay(50);  // the first moments of a press read unreliably
    if (digitalRead(TOUCH_IRQ) == LOW && readTouchRaw(rawX, rawY)) break;
  }
  while (digitalRead(TOUCH_IRQ) == LOW) delay(5);
  delay(200);
  return true;
}

// Serial command "c": top-left, top-right, bottom-left are enough to learn which panel axis runs which way.
void calibrateTouch() {
  const int left = TOUCH_TARGET_INSET, right = SCREEN_W - 1 - TOUCH_TARGET_INSET;
  const int top = TOUCH_TARGET_INSET, bottom = SCREEN_H - 1 - TOUCH_TARGET_INSET;
  int ax, ay, bx, by, cx, cy;
  say("Hieu chinh: an lan luot vao o vuong do\n");
  if (touchAtTarget(left, top, ax, ay) && touchAtTarget(right, top, bx, by) && touchAtTarget(left, bottom, cx, cy)) {
    const bool swap = abs(by - ay) > abs(bx - ax);
    touchMap = swap ? TouchMap{true, ay, by, ax, cx} : TouchMap{false, ax, bx, ay, cy};
    Preferences saved;
    saved.begin("touch", false);
    saved.putBytes("map", &touchMap, sizeof(touchMap));
    saved.end();
    say("Hieu chinh xong: swap=%d left=%d right=%d top=%d bottom=%d\n", touchMap.swap, touchMap.left, touchMap.right,
        touchMap.top, touchMap.bottom);
  } else {
    say("Hieu chinh: het thoi gian, giu nguyen cach cu\n");
  }
  screenDirty = true;
}

// Holding textLock. The button shows the new state at once; handlePanelData settles it against Home Assistant.
void askForChange(AquariumDevice &device, const char *action) {
  device.state = action;
  device.pending = true;
  device.pendingUntil = millis() + PENDING_MS;
  pendingSetEntity = device.entityId;
  pendingSetAction = action;
  pendingCheckAt[0] = millis() + PENDING_CHECK_FIRST_MS;
  pendingCheckAt[1] = millis() + PENDING_CHECK_SECOND_MS;
}

void handleAquariumTouch(int x, int y) {
  lastAquariumTouchMs = millis();
  xSemaphoreTake(textLock, portMAX_DELAY);
  const AquariumHit hit = aquariumHitTest(aquarium, x, y);
  aquarium.notice = "";
  const bool goHome = hit.kind == AquariumHitKind::Home;
  if (hit.kind == AquariumHitKind::Title) {
    aquarium.page = aquarium.page == AquariumPage::Main ? AquariumPage::System : AquariumPage::Main;
  } else if (hit.kind == AquariumHitKind::More) {
    aquarium.page = AquariumPage::Control;
  } else if (hit.kind == AquariumHitKind::Back) {
    aquarium.page = AquariumPage::Main;
  } else if (hit.kind == AquariumHitKind::Cancel) {
    aquarium.confirmName = "";  // nothing was sent, so the gateway has nothing to confirm later
  } else if (hit.kind == AquariumHitKind::Confirm) {
    aquarium.confirmName = "";
    confirmSending = true;
    for (AquariumDevice &device : aquarium.devices) {
      if (device.entityId == confirmEntity) askForChange(device, aquarium.confirmTurnOn ? "on" : "off");
    }
  } else if (hit.kind == AquariumHitKind::Device && !panelConnected) {
    aquarium.notice = "Mất gateway, chưa điều khiển được";
  } else if (hit.kind == AquariumHitKind::Device) {
    AquariumDevice &device = aquarium.devices[hit.deviceIndex];
    if (device.pending) {
      // Still waiting for the gateway; a second press must not queue another change.
    } else if (device.momentary) {
      askForChange(device, "off");  // "Tắt bơm": always off, also when it already looks off
    } else if (device.stepper) {
      // The middle of a stepper does nothing; an unknown value starts from the bottom of the range.
      char *end;
      const float now = strtof(device.state.c_str(), &end);
      const bool known = end != device.state.c_str() && *end == '\0' && device.step > 0;
      if (!known) {
        aquarium.notice = device.name + " chưa sẵn sàng";
      } else if (hit.step != 0) {
        // Back onto the grid from wherever Home Assistant left it, then one step; written as the gateway writes it.
        float next = device.stepMin + roundf((now - device.stepMin) / device.step + hit.step) * device.step;
        next = constrain(next, device.stepMin, device.stepMax);
        next = roundf(next * 10) / 10;
        char text[16];
        if (next == (int)next) snprintf(text, sizeof(text), "%d", (int)next);
        else snprintf(text, sizeof(text), "%.1f", next);
        if (fabsf(next - now) > 0.01f) askForChange(device, text);
      }
    } else if (!device.options.empty() && hit.option > 0) {
      // A select row: the option touched; nothing if it is already the current one.
      const DeviceOption &option = device.options[hit.option - 1];
      if (device.state == "unavailable" || device.state == "unknown") aquarium.notice = device.name + " chưa sẵn sàng";
      else if (option.value != device.state) askForChange(device, option.value.c_str());
    } else if (!device.options.empty()) {
      // A select tile steps to the next option; from an unknown state it starts at the first.
      size_t next = 0;
      for (size_t i = 0; i < device.options.size(); i++) {
        if (device.options[i].value == device.state) next = (i + 1) % device.options.size();
      }
      if (device.state == "unavailable" || device.state == "unknown") aquarium.notice = device.name + " chưa sẵn sàng";
      else askForChange(device, device.options[next].value.c_str());
    } else if ((device.state == "on" && device.critical) || (device.state == "off" && device.confirmOn)) {
      aquarium.confirmName = device.name;
      aquarium.confirmTurnOn = device.state == "off";
      confirmEntity = device.entityId;
    } else if (device.state == "on" || device.state == "off") {
      askForChange(device, device.state == "on" ? "off" : "on");
    }
  }
  xSemaphoreGive(textLock);
  screenDirty = true;
  if (goHome) setMode(WORKING);  // outside the lock: setMode redraws
}

void pollTouch() {
  static bool touching = false, holdFired = false;
  static uint32_t touchStartedMs = 0;
  if (digitalRead(TOUCH_IRQ) == HIGH) {
    touching = false;
    holdFired = false;
    return;
  }
  int rawX, rawY;
  if (!readTouchRaw(rawX, rawY)) return;
  markPresence();
  if (alarmRinging()) {  // any touch silences the alarm; the same touch does nothing else
    if (!touching) {
      alarmStop();
      speakerDropRequested = true;
      screenDirty = true;
    }
    touching = true;
    holdFired = true;
    return;
  }
  if (touching) {
    // A long press on the clock also opens the assistant, in case the button's wires come loose.
    if (mode == WORKING && !holdFired && millis() - touchStartedMs > TOUCH_HOLD_MS) {
      holdFired = true;
      setMode(ASSISTANT);
    }
    return;
  }
  touching = true;
  touchStartedMs = millis();
  const int x = map(touchMap.swap ? rawY : rawX, touchMap.left, touchMap.right, TOUCH_TARGET_INSET,
                    SCREEN_W - 1 - TOUCH_TARGET_INSET);
  const int y = map(touchMap.swap ? rawX : rawY, touchMap.top, touchMap.bottom, TOUCH_TARGET_INSET,
                    SCREEN_H - 1 - TOUCH_TARGET_INSET);
  say("Cham: x=%d y=%d\n", x, y);
  if (mode == SLEEP) setMode(WORKING);
  else if (mode == AQUARIUM) handleAquariumTouch(x, y);
}

void onSingleClick() {
  say("Nut: bam mot lan\n");
  markPresence();
  if (alarmRinging() || alarmSnoozed()) {  // a click silences the alarm (or cancels the snooze)
    alarmStop();
    speakerDropRequested = true;
    screenDirty = true;
    return;
  }
  if (mode == SLEEP || mode == WORKING) {
    setMode(ASSISTANT);
  } else if (mode == ASSISTANT && activeTimers > 0 && !timersWarned) {
    // Timers live in the session, so closing it would silently cancel them.
    timersWarned = true;
    setText(noticeText, "Còn hẹn giờ. Bấm lần nữa để hủy và đóng");
  } else {
    setMode(WORKING);
  }
}

void pollButton() {
  // Must read released first, so a pin held low by a wiring fault never counts as a press.
  static bool armed = false, stable = false, last = false;
  static uint32_t changedAt = 0, firstClickAt = 0;
  const bool pressed = digitalRead(BUTTON) == LOW;
  if (firstClickAt && millis() - firstClickAt > DOUBLE_CLICK_MS) {
    firstClickAt = 0;
    onSingleClick();
  }
  if (pressed != last) {
    last = pressed;
    changedAt = millis();
  }
  if (millis() - changedAt < BUTTON_DEBOUNCE_MS || pressed == stable) {
    if (!pressed && millis() - changedAt >= BUTTON_DEBOUNCE_MS) armed = true;
    return;
  }
  stable = pressed;
  if (!pressed || !armed) return;
  if (firstClickAt) {
    firstClickAt = 0;
    say("Nut: bam dup\n");
    markPresence();
    if (alarmRinging()) {  // double click: snooze 9 minutes
      alarmSnooze();
      speakerDropRequested = true;
      screenDirty = true;
    } else {
      setMode(AQUARIUM);
    }
  } else {
    firstClickAt = millis() | 1;
  }
}

// ---------- Screen ----------

const uint16_t COLOR_BG = lgfx::color565(0, 0, 0);  // black, so the eyes seem to glow
const uint16_t COLOR_PANEL = lgfx::color565(30, 36, 48);
const uint16_t COLOR_TEXT = lgfx::color565(236, 240, 245);
const uint16_t COLOR_MUTED = lgfx::color565(142, 152, 168);
const uint16_t COLOR_USER = lgfx::color565(255, 190, 80);
const uint16_t COLOR_EYES = lgfx::color565(90, 235, 205);
const uint16_t COLOR_ERROR = lgfx::color565(235, 80, 80);

const char *phaseLabel() {
  switch (phase) {
    case CONNECTING: return "Đang kết nối";
    case LISTENING: return "Đang nghe";
    case THINKING: return "Đang nghĩ";
    case SPEAKING: return "Đang nói";
    case ENDING: return "Tạm biệt";
    case FAILED: return "Có lỗi";
    default: return "";
  }
}

Expression pickExpression() {
  const uint32_t now = millis();
  if (now < faceOverrideUntil) return faceOverride;
  if (now - wakeStartedMs < WAKE_MS) return Expression::Wake;
  const bool reacting = now < reactionUntil;
  switch (phase) {
    case CONNECTING: return Expression::Calm;
    case THINKING: return reacting ? reaction : Expression::Thinking;
    case SPEAKING: return reacting ? reaction : Expression::Talking;
    case ENDING: return Expression::Wink;
    case FAILED: return Expression::Sad;
    default: return reacting ? reaction : Expression::Listening;
  }
}

void wrapText(const String &text, int width, std::vector<String> &lines) {
  String line;
  int start = 0;
  while (start < (int)text.length()) {
    int space = text.indexOf(' ', start);
    if (space < 0) space = text.length();
    const String word = text.substring(start, space);
    const String candidate = line.length() ? line + " " + word : word;
    if (textCanvas.textWidth(candidate) > width && line.length()) {
      lines.push_back(line);
      line = word;
    } else {
      line = candidate;
    }
    start = space + 1;
  }
  if (line.length()) lines.push_back(line);
}

// Draws in textCanvas, which starts at FACE_H on the screen.
void drawTranscript() {
  xSemaphoreTake(textLock, portMAX_DELAY);
  const String user = userText, jarvis = jarvisText, notice = noticeText;
  xSemaphoreGive(textLock);
  const int width = SCREEN_W - TRANSCRIPT_MARGIN * 2;
  const int capacity = (SCREEN_H - TRANSCRIPT_Y) / TRANSCRIPT_LINE;
  const int top = TRANSCRIPT_Y - FACE_H;
  textCanvas.fillScreen(COLOR_BG);
  textCanvas.drawFastHLine(TRANSCRIPT_MARGIN, top - 5, width, COLOR_PANEL);
  if (!notice.length() && !user.length() && !jarvis.length()) {
    textCanvas.setTextColor(COLOR_MUTED);
    textCanvas.setTextDatum(textdatum_t::top_center);
    textCanvas.drawString(phaseLabel(), SCREEN_W / 2, top + TRANSCRIPT_LINE);
    return;
  }
  std::vector<String> userLines, jarvisLines;
  wrapText(notice.length() ? notice : user, width, userLines);
  wrapText(jarvis, width, jarvisLines);
  // The newest words matter most: the user's line keeps its start, Jarvis keeps its end.
  const int userShown = min((int)userLines.size(), jarvisLines.empty() ? capacity : 1);
  const int jarvisShown = min((int)jarvisLines.size(), capacity - userShown);
  textCanvas.setTextDatum(textdatum_t::top_left);
  int y = top;
  textCanvas.setTextColor(notice.length() ? COLOR_ERROR : COLOR_USER);
  for (int i = 0; i < userShown; i++, y += TRANSCRIPT_LINE) textCanvas.drawString(userLines[i], TRANSCRIPT_MARGIN, y);
  textCanvas.setTextColor(COLOR_TEXT);
  for (int i = jarvisLines.size() - jarvisShown; i < (int)jarvisLines.size(); i++, y += TRANSCRIPT_LINE) {
    textCanvas.drawString(jarvisLines[i], TRANSCRIPT_MARGIN, y);
  }
}

void renderAssistant(bool textChanged) {
  static uint32_t frames = 0, lastReport = 0;
  faceCanvas.fillScreen(COLOR_BG);
  faceSetExpression(pickExpression());
  const float level = sqrt(speakerPeak / 32768.0);
  faceDraw(faceCanvas, 0, 0, SCREEN_W, FACE_H, phase == FAILED ? COLOR_ERROR : COLOR_EYES, level, millis());
  faceCanvas.pushSprite(0, 0);
  if (textChanged) {
    drawTranscript();
    textCanvas.pushSprite(0, FACE_H);
  }
  frames++;
  if (millis() - lastReport > 5000) {
    say("Hinh: %.1f khung/giay\n", frames * 1000.0 / (millis() - lastReport));
    frames = 0;
    lastReport = millis();
  }
}

const char *linkWarning() {
  if (WiFi.status() != WL_CONNECTED) return "Mất Wi-Fi";
  if (!panelConnected) return "Mất gateway";
  if (!mqttConnected) return "Mất MQTT";
  return "";
}

// Holding textLock. Empty while the water is in range or has not reported yet.
String waterAlertText() {
  float water = waterTestValue;
  if (isnan(water)) {
    for (const AquariumDevice &device : aquarium.devices) {
      if (device.role != "water") continue;
      char *end;
      const float value = strtof(device.state.c_str(), &end);
      if (end != device.state.c_str() && !*end) water = value;
    }
  }
  if (isnan(water) || (water >= WATER_MIN_C && water <= WATER_MAX_C)) return "";
  return String(water < WATER_MIN_C ? "Nước thấp: " : "Nước cao: ") + String(water, 1) + "°C";
}

void renderClock() {
  ClockView view;
  view.hasTime = getLocalTime(&view.now, 0);
  view.temperature = roomTemperature;
  view.humidity = roomHumidity;
  view.linkWarning = linkWarning();
  view.personSeen = millis() < personSeenUntil;
  view.alarms = alarmScreenLines();
  xSemaphoreTake(textLock, portMAX_DELAY);
  view.alert = waterAlertText();
  view.tasksKnown = tasksKnown;
  view.tasks = tasks;
  view.moreTasks = moreTasks;
  xSemaphoreGive(textLock);
  drawClockScreen(canvas, view);
}

void addBoardLines(std::vector<String> &lines) {
  const uint32_t minutes = millis() / 60000;
  lines.push_back("Wi-Fi: " + (WiFi.status() == WL_CONNECTED ? String(WiFi.RSSI()) + " dBm" : String("mất kết nối")));
  lines.push_back("IP: " + WiFi.localIP().toString());
  lines.push_back("Chạy: " + String(minutes / 60) + " giờ " + String(minutes % 60) + " phút");
  lines.push_back("RAM trống: " + String(ESP.getFreeHeap() / 1024) + " KB, PSRAM " + String(ESP.getFreePsram() / 1024) + " KB");
  lines.push_back(String("MQTT: ") + (mqttConnected ? "có" : "không") + ", gateway: " + (panelConnected ? "có" : "không"));
}

void renderAquarium() {
  xSemaphoreTake(textLock, portMAX_DELAY);
  AquariumView view = aquarium;
  view.systemLines = piLines;
  view.waterAlert = waterAlertText().length() > 0;
  view.offline = !panelConnected;
  view.linkWarning = linkWarning();
  xSemaphoreGive(textLock);
  if (view.page == AquariumPage::System) addBoardLines(view.systemLines);
  drawAquariumScreen(canvas, view);
}

void pollScreen() {
  static uint32_t lastRender = 0;
  static int lastMinute = -1;
  if (mode == SLEEP) return;
  struct tm now;
  if (getLocalTime(&now, 0) && now.tm_min != lastMinute) {
    lastMinute = now.tm_min;
    if (mode == WORKING) screenDirty = true;
  }
  const bool animated = mode == ASSISTANT;
  if (millis() - lastRender < RENDER_MS || !(screenDirty || animated)) return;
  lastRender = millis();
  const bool changed = screenDirty;
  screenDirty = false;
  if (mode == ASSISTANT) {
    renderAssistant(changed);
    return;
  }
  if (mode == WORKING) renderClock();
  if (mode == WORKING && (alarmRinging() || alarmSnoozed())) {
    const AlarmOverlay overlay = {alarmSnoozed(), alarmLabel(), alarmResumeAt(), alarmSnoozesLeft()};
    drawAlarmOverlay(canvas, overlay);
  }
  if (mode == AQUARIUM) renderAquarium();
  canvas.pushSprite(0, 0);
}

// ---------- Startup ----------

void handleSerialLine(const String &line) {
  if (line == "s") {
    setMode(mode == ASSISTANT ? WORKING : ASSISTANT);
  } else if (line.startsWith("say ")) {
    xSemaphoreTake(textLock, portMAX_DELAY);
    pendingSay = line.substring(4);
    xSemaphoreGive(textLock);
  } else if (line.startsWith("mode ")) {
    const String name = line.substring(5);
    if (name == "control") {  // the aquarium mode on its control page, as the voice command opens it
      setMode(WORKING);
      aquariumPageOnOpen = AquariumPage::Control;
      setMode(AQUARIUM);
    }
    for (Mode value : {SLEEP, WORKING, ASSISTANT, AQUARIUM}) {
      if (name == modeName(value)) setMode(value);
    }
  } else if (line.startsWith("face ")) {
    Expression expression;
    if (faceExpressionFromName(line.substring(5).c_str(), expression)) {
      faceOverride = expression;
      faceOverrideUntil = millis() + FACE_TEST_MS;
    }
  } else if (line == "stat") {  // loop speed, mode, alarm and raw button level, for debugging input problems
    static uint32_t lastCount = 0, lastMs = 0;
    const uint32_t now = millis();
    say("Stat: loop %.0f/s, cham nhat %lu ms, mode %s, bao thuc %s, nut=%s, mic=%u, loa=%u, wifi %d dBm\n",
        (loopCount - lastCount) * 1000.0 / max<uint32_t>(1, now - lastMs), (unsigned long)loopMaxMs, modeName(mode),
        alarmRinging() ? "reo" : alarmSnoozed() ? "bao lai" : "tat", digitalRead(BUTTON) == LOW ? "an" : "nha",
        (unsigned)micRing.available(), (unsigned)speakerRing.available(), WiFi.RSSI());
    struct tm local;
    char clock[24] = "--:--:--";
    if (clockValid() && getLocalTime(&local, 0)) strftime(clock, sizeof(clock), "%d/%m %H:%M:%S", &local);
    say("Stat: gio %s (nguon %s), DHT22 %.1f C %.0f%% (tot %lu, loi %lu)\n", clock, (const char *)clockSource,
        (float)roomTemperature, (float)roomHumidity, (unsigned long)dhtGood, (unsigned long)dhtFailed);
    lastCount = loopCount;
    lastMs = now;
    loopMaxMs = 0;
  } else if (line == "ring") {  // test the alarm tone without waiting for an alarm
    alarmTestRing();
  } else if (line == "c") {
    calibrateTouch();
  } else if (line.startsWith("warn ")) {  // shows a water temperature on screen; "warn off" returns to the real one
    waterTestValue = line.endsWith("off") ? NAN : line.substring(5).toFloat();
    screenDirty = true;
  } else if (line == "away") {  // tests the 45 minute rule without waiting for it
    lastPresenceMs = millis() - PRESENCE_TIMEOUT_MS - 1;
  }
}

void pollSerial() {
  static String line;
  for (Stream *port : {(Stream *)&Serial, (Stream *)&Serial0}) {
    while (port->available()) {
      const char c = port->read();
      if (c != '\n' && c != '\r') {
        line += c;
        continue;
      }
      if (line.length()) handleSerialLine(line);
      line = "";
    }
  }
}

void setup() {
  Serial0.begin(115200);
  Serial.begin(115200);
  Serial.setTxTimeoutMs(0);  // do not stall when only the UART port is plugged in
  textLock = xSemaphoreCreateMutex();
  say("\n=== Jarvis ===\nPSRAM: %lu byte\n", (unsigned long)ESP.getPsramSize());

  pinMode(LCD_LED, OUTPUT);
  digitalWrite(LCD_LED, HIGH);
  tft.init();
  tft.setRotation(SCREEN_ROTATION);
  canvas.setPsram(true);
  canvas.setColorDepth(16);
  if (!canvas.createSprite(SCREEN_W, SCREEN_H)) say("Man hinh: khong du bo nho\n");
  canvas.setFont(&fontVietnamese);
  for (LGFX_Sprite *sprite : {&faceCanvas, &textCanvas}) {
    sprite->setPsram(true);
    sprite->setColorDepth(16);
  }
  if (!faceCanvas.createSprite(SCREEN_W, FACE_H) || !textCanvas.createSprite(SCREEN_W, SCREEN_H - FACE_H)) say("Man hinh: khong du bo nho\n");
  textCanvas.setFont(&fontVietnamese);

  pinMode(TOUCH_CS, OUTPUT);
  digitalWrite(TOUCH_CS, HIGH);
  pinMode(TOUCH_IRQ, INPUT_PULLUP);
  touchBus.begin(TOUCH_CLK, TOUCH_DO, TOUCH_DIN, -1);
  Preferences saved;
  saved.begin("touch", true);
  if (saved.getBytesLength("map") == sizeof(touchMap)) saved.getBytes("map", &touchMap, sizeof(touchMap));
  saved.end();
  pinMode(BUTTON, INPUT_PULLUP);
  if (digitalRead(BUTTON) == LOW) say("Nut: GPIO17 dang thong xuong GND du chua bam, kiem tra lai 2 chan nut\n");
  pinMode(PIR_OUT, INPUT_PULLDOWN);
  dht.begin();
  alarmBegin();

  if (!speakerRing.begin(SPEAKER_RING_BYTES) || !micRing.begin(MIC_RING_BYTES)) say("Am thanh: khong du PSRAM\n");
  setupMicrophone();
  setupSpeaker();

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);  // power saving adds delays that break up the audio
  WiFi.onEvent([](WiFiEvent_t, WiFiEventInfo_t info) {
    say("WiFi: mat ket noi, ly do %u\n", info.wifi_sta_disconnected.reason);
  }, ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
  WiFi.onEvent([](WiFiEvent_t, WiFiEventInfo_t) {
    say("WiFi: da ket noi lai, %d dBm\n", WiFi.RSSI());
    ntpRestartWanted = true;  // a new address: (re)start SNTP from loop()
  }, ARDUINO_EVENT_WIFI_STA_GOT_IP);
  sntp_set_time_sync_notification_cb(onNtpSync);
  setenv("TZ", TIME_ZONE, 1);
  tzset();
  WiFi.begin(settings::WIFI_SSID, settings::WIFI_PASSWORD);

  markPresence();
  panelWanted = true;  // boots into Working

  xTaskCreatePinnedToCore(micTask, "mic", 4096, nullptr, 5, nullptr, 1);
  xTaskCreatePinnedToCore(speakerTask, "speaker", 4096, nullptr, 5, nullptr, 1);
  xTaskCreatePinnedToCore(netTask, "net", 10240, nullptr, 3, nullptr, 0);
  xTaskCreatePinnedToCore(panelTask, "panel", 8192, nullptr, 2, nullptr, 0);
  xTaskCreatePinnedToCore(mqttTask, "mqtt", 6144, nullptr, 1, nullptr, 0);
  say("San sang. Che do: working\n");
}

// Alarm: due check, wake the clock screen, and keep about 200 ms of beeps queued for the speaker.
void pollAlarm() {
  const AlarmEvent event = alarmPoll();
  if (event == AlarmEvent::Started) {
    say("Bao thuc: dang reo\n");
    if (mode != WORKING) setMode(WORKING);  // closes an open session and turns the screen on
    screenDirty = true;
  } else if (event == AlarmEvent::Stopped) {
    speakerDropRequested = true;
    screenDirty = true;
  }
  if (alarmListChanged()) screenDirty = true;  // added, removed or rung: redraw the alarm column
  if (alarmRinging() || alarmSnoozed()) markPresence();  // keeps the screen from sleeping
  // A session writes the speaker ring from netTask; never add a second writer while it is open.
  if (alarmRinging() && !sessionOpen) {
    static int16_t chunk[480];
    while (speakerRing.available() < (size_t)SAMPLE_RATE / 5 * 2) {
      alarmRenderTone(chunk, 480, SAMPLE_RATE);
      speakerRing.write((const uint8_t *)chunk, sizeof(chunk));
    }
  }
}

void loop() {
  static uint32_t lastLoopMs = millis();
  const uint32_t loopGap = millis() - lastLoopMs;
  if (loopGap > loopMaxMs) loopMaxMs = loopGap;
  lastLoopMs = millis();
  loopCount++;
  pollAlarm();
  pollButton();
  pollTouch();
  pollPir();
  pollDht();
  pollClock();
  pollSerial();
  pollModes();
  pollScreen();
  delay(5);
}
