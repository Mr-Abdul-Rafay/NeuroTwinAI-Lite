/**
 * ============================================================================
 * NeuroTwinAI-Lite — ESP32 Live Telemetry Firmware (Research Prototype)
 * File: firmware/neurotwin_esp32/neurotwin_esp32.ino
 * Board: ESP32 DevKit V1 (30-pin)
 * ============================================================================
 *
 * DISCLAIMER:
 *   Research prototype only — NOT a medical device and NOT for clinical use.
 *   The AD8232 is a single-lead heart-rate / ECG analog front-end; forehead
 *   EEG acquisition with AD8232 modules is strictly an experiment.
 *
 * FIXED HARDWARE PIN MAP (DO NOT CHANGE):
 *   - Status LED:
 *       GPIO2  (onboard LED on ESP32 DevKit V1)
 *   - DS18B20 Temperature Sensor:
 *       DATA   -> GPIO4  (with external 4.7 kOhm pull-up resistor to 3V3)
 *   - MAX30105 Pulse Oximeter / Heart-Rate Sensor (I2C address 0x57):
 *       SDA    -> GPIO21
 *       SCL    -> GPIO22
 *   - AD8232 Module #1 (Channel 1 = LEFT Forehead or ECG Check Lead 1):
 *       OUTPUT -> GPIO34 (ADC1_CH6, input-only)
 *       LO+    -> GPIO32
 *       LO-    -> GPIO33
 *   - AD8232 Module #2 (Channel 2 = RIGHT Forehead or ECG Check Lead 2):
 *       OUTPUT -> GPIO35 (ADC1_CH7, input-only)
 *       LO+    -> GPIO25
 *       LO-    -> GPIO26
 *   - ADC Configuration:
 *       Internal ESP32 12-bit SAR ADC only (no ADS1115), ADC_11db attenuation,
 *       analogReadMilliVolts() with 8x oversampling at 250 Hz per channel
 *       (auto-falls back to 4x oversampling with Serial warning if loop lags).
 *
 * EXPECTED ARDUINO CORE & LIBRARY VERSIONS:
 *   - esp32 by Espressif Systems (Board Manager): v2.0.14 – v3.3.12
 *   - WebSockets by Markus Sattler (Links2004):   v2.4.1 – v2.7.2
 *   - OneWire by Paul Stoffregen:                 v2.3.8
 *   - DallasTemperature by Miles Burton:          v3.9.1 – v4.0.6
 *   - SparkFun MAX3010x Pulse and Proximity Sensor Library: v1.1.2
 *
 * SETUP:
 *   1. Copy `secrets.example.h` to `secrets.h` and fill in WIFI_SSID,
 *      WIFI_PASS, SERVER_IP, SERVER_PORT, PATIENT_ID, and DEVICE_KEY.
 *   2. Ensure FastAPI backend has matching `NEUROTWIN_DEVICE_KEY` in .env.
 * ============================================================================
 */

#include <Arduino.h>
#include <WiFi.h>
#include <Wire.h>
#include <WebSocketsClient.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <MAX30105.h>
#include <heartRate.h>
#include <spo2_algorithm.h>
#include <math.h>

#if __has_include("secrets.h")
  #include "secrets.h"
#else
  #error "Missing secrets.h! Copy firmware/neurotwin_esp32/secrets.example.h to secrets.h and set your credentials."
#endif

// Diagnostics toggle: set to 0 to disable Serial DIAG lines every 2 s
#ifndef DIAG
  #define DIAG 1
#endif

// ---------------------------------------------------------------------------
// Fixed Hardware Pin Definitions
// ---------------------------------------------------------------------------
static constexpr uint8_t PIN_LED          = 2;  // Onboard blue LED (GPIO2)
static constexpr uint8_t PIN_DS18B20      = 4;

static constexpr uint8_t PIN_I2C_SDA      = 21;
static constexpr uint8_t PIN_I2C_SCL      = 22;
static constexpr uint8_t MAX30105_I2C_ADDR = 0x57;

static constexpr uint8_t PIN_AD1_OUT      = 34; // Channel 1 = LEFT forehead
static constexpr uint8_t PIN_AD1_LO_PLUS  = 32;
static constexpr uint8_t PIN_AD1_LO_MINUS = 33;

static constexpr uint8_t PIN_AD2_OUT      = 35; // Channel 2 = RIGHT forehead
static constexpr uint8_t PIN_AD2_LO_PLUS  = 25;
static constexpr uint8_t PIN_AD2_LO_MINUS = 26;

// ---------------------------------------------------------------------------
// Sampling & Framing Constants
// ---------------------------------------------------------------------------
static constexpr uint32_t SAMPLE_RATE_HZ       = 250;
static constexpr uint32_t SAMPLE_PERIOD_US     = 1000000UL / SAMPLE_RATE_HZ; // 4000 us (250 Hz)
static constexpr size_t   SAMPLES_PER_FRAME    = 25;                         // ~100 ms per frame
static constexpr long     IR_FINGER_THRESHOLD  = 50000L;
static constexpr uint32_t TEMP_READ_INTERVAL_MS = 1000UL;
static constexpr uint32_t WIFI_RETRY_INTERVAL_MS = 5000UL;
static constexpr uint32_t DIAG_INTERVAL_MS     = 2000UL;

// Buffer at most 2 s of unsent frames (20 frames @ 10 Hz) then drop oldest
static constexpr size_t   MAX_QUEUED_FRAMES    = 20;
static constexpr size_t   FRAME_BUF_SIZE       = 768;

struct QueuedFrame {
  char data[FRAME_BUF_SIZE];
  uint16_t len;
};

// ---------------------------------------------------------------------------
// Peripherals & State
// ---------------------------------------------------------------------------
OneWire oneWire(PIN_DS18B20);
DallasTemperature tempSensor(&oneWire);
MAX30105 particleSensor;
WebSocketsClient webSocket;

hw_timer_t* g_sampleTimer = nullptr;
portMUX_TYPE g_timerMux = portMUX_INITIALIZER_UNLOCKED;
volatile uint32_t g_pendingSampleTicks = 0;

uint8_t  g_oversampleCount = 8;
bool     g_droppedOversampling = false;
uint16_t g_laggingTickStreak = 0;

float    g_ch1Buf[SAMPLES_PER_FRAME];
float    g_ch2Buf[SAMPLES_PER_FRAME];
size_t   g_frameSampleIdx = 0;
uint8_t  g_frameOff1 = 0;
uint8_t  g_frameOff2 = 0;

// Ring buffer for unsent frames during temporary network drops (up to 2 s)
QueuedFrame g_frameQueue[MAX_QUEUED_FRAMES];
size_t   g_queueHead = 0;
size_t   g_queueTail = 0;
size_t   g_queueCount = 0;
uint32_t g_totalFramesSent = 0;

// Heart-rate state (MAX30105)
bool     g_maxSensorReady = false;
uint8_t  g_beatRates[4] = {0, 0, 0, 0};
uint8_t  g_beatRateSpot = 0;
uint32_t g_lastBeatMs   = 0;
long     g_latestIr     = 0;
float    g_heartRateBpm = 0.0f;

// SpO2 (experimental, UNCALIBRATED): Maxim algorithm over a 100-sample window
// (sensor runs at 25 effective samples/s: 100 Hz / 4x averaging).
static constexpr int32_t SPO2_WINDOW = 100;
static constexpr int32_t SPO2_STRIDE = 25;   // recompute every ~1 s
uint32_t g_spoIr[SPO2_WINDOW];
uint32_t g_spoRed[SPO2_WINDOW];
int32_t  g_spoCount = 0;
int32_t  g_spoSince = 0;
float    g_spo2Pct = 0.0f;       // 0 = unknown / no finger
uint32_t g_spo2LastOkMs = 0;

// Temperature state (DS18B20 non-blocking)
bool     g_tempSensorReady = false;
bool     g_hasValidTemp    = false;
float    g_latestTempC     = 0.0f;
uint32_t g_lastTempReqMs   = 0;

// Connectivity state
bool     g_wsConnected     = false;
uint32_t g_lastWifiCheckMs = 0;

// Diagnostics tracking
uint32_t g_lastDiagMs = 0;
uint32_t g_diagSampleTicks = 0;
float    g_diagCh1Min = 9999.0f;
float    g_diagCh1Max = -9999.0f;
float    g_diagCh1Sum = 0.0f;
uint32_t g_diagCh1Count = 0;
float    g_diagCh2Min = 9999.0f;
float    g_diagCh2Max = -9999.0f;
float    g_diagCh2Sum = 0.0f;
uint32_t g_diagCh2Count = 0;

// ---------------------------------------------------------------------------
// 250 Hz Hardware Timer ISR
// ---------------------------------------------------------------------------
void IRAM_ATTR onSampleTimer() {
  portENTER_CRITICAL_ISR(&g_timerMux);
  g_pendingSampleTicks++;
  portEXIT_CRITICAL_ISR(&g_timerMux);
}

// ---------------------------------------------------------------------------
// ADC Oversampled Millivolt Read with Range and NaN/Inf Safety
// ---------------------------------------------------------------------------
static inline float readChannelMilliVoltsSafe(uint8_t pin, uint8_t oversamples) {
  uint32_t accMv = 0;
  for (uint8_t i = 0; i < oversamples; ++i) {
    accMv += analogReadMilliVolts(pin);
  }
  float mv = static_cast<float>(accMv) / static_cast<float>(oversamples);
  if (isnan(mv) || isinf(mv) || mv < 0.0f) {
    mv = 0.0f;
  } else if (mv > 3300.0f) {
    mv = 3300.0f; // ESP32 3.3V rail maximum
  }
  return mv;
}

// ---------------------------------------------------------------------------
// Status LED State Machine (Non-Blocking)
// - Slow blink (500 ms on / 500 ms off) = Connecting to Wi-Fi
// - Fast blink (125 ms on / 125 ms off) = Wi-Fi OK but WebSocket down
// - Solid ON                            = Streaming to backend
// ---------------------------------------------------------------------------
void updateStatusLed() {
  const uint32_t nowMs = millis();
  if (WiFi.status() != WL_CONNECTED) {
    // Slow blink: 1000 ms period
    digitalWrite(PIN_LED, ((nowMs / 500) % 2) ? HIGH : LOW);
  } else if (!g_wsConnected) {
    // Fast blink: 250 ms period
    digitalWrite(PIN_LED, ((nowMs / 125) % 2) ? HIGH : LOW);
  } else {
    // Solid on when streaming
    digitalWrite(PIN_LED, HIGH);
  }
}

// ---------------------------------------------------------------------------
// WebSocket Event Callback
// ---------------------------------------------------------------------------
void onWebSocketEvent(WStype_t type, uint8_t* payload, size_t length) {
  switch (type) {
    case WStype_DISCONNECTED:
      if (g_wsConnected) {
        Serial.println(F("[WS] Disconnected from backend."));
      }
      g_wsConnected = false;
      break;

    case WStype_CONNECTED:
      g_wsConnected = true;
      Serial.printf("[WS] Connected to /ws/device: %s\n", reinterpret_cast<const char*>(payload));
      break;

    case WStype_TEXT:
      Serial.printf("[WS] Server msg (%u B): %.*s\n",
                    static_cast<unsigned>(length),
                    static_cast<int>(length),
                    reinterpret_cast<const char*>(payload));
      break;

    default:
      break;
  }
}

// ---------------------------------------------------------------------------
// Unsent Frame Bounded Queue Helpers (Max 2 s / 20 frames)
// ---------------------------------------------------------------------------
void enqueueUnsentFrame(const char* frameJson, uint16_t len) {
  if (len >= FRAME_BUF_SIZE) return;

  if (g_queueCount == MAX_QUEUED_FRAMES) {
    // Drop oldest frame to preserve strictly bounded 2-second memory
    g_queueHead = (g_queueHead + 1) % MAX_QUEUED_FRAMES;
    g_queueCount--;
  }

  memcpy(g_frameQueue[g_queueTail].data, frameJson, len);
  g_frameQueue[g_queueTail].data[len] = '\0';
  g_frameQueue[g_queueTail].len = len;
  g_queueTail = (g_queueTail + 1) % MAX_QUEUED_FRAMES;
  g_queueCount++;
}

void flushQueuedFrames() {
  while (g_queueCount > 0 && g_wsConnected) {
    webSocket.sendTXT(g_frameQueue[g_queueHead].data, g_frameQueue[g_queueHead].len);
    g_queueHead = (g_queueHead + 1) % MAX_QUEUED_FRAMES;
    g_queueCount--;
    g_totalFramesSent++;
  }
}

// ---------------------------------------------------------------------------
// Build & Send 25-Sample JSON Frame (snprintf overflow-safe, 1 decimal place)
// ---------------------------------------------------------------------------
void sendTelemetryFrame() {
  char jsonBuf[FRAME_BUF_SIZE];
  int pos = 0;

  // Safe snprintf helper macro with bounds check
  #define SAFE_SNPRINTF(...) do { \
    int rem = static_cast<int>(sizeof(jsonBuf)) - pos; \
    if (rem <= 0) return; \
    int written = snprintf(jsonBuf + pos, rem, __VA_ARGS__); \
    if (written < 0 || written >= rem) return; \
    pos += written; \
  } while (0)

  SAFE_SNPRINTF("{\"fs\":%lu,\"ch1\":[", static_cast<unsigned long>(SAMPLE_RATE_HZ));

  for (size_t i = 0; i < SAMPLES_PER_FRAME; ++i) {
    float v1 = g_ch1Buf[i];
    if (isnan(v1) || isinf(v1) || v1 < 0.0f) v1 = 0.0f;
    SAFE_SNPRINTF((i + 1 < SAMPLES_PER_FRAME) ? "%.1f," : "%.1f", v1);
  }

  SAFE_SNPRINTF("],\"ch2\":[");

  for (size_t i = 0; i < SAMPLES_PER_FRAME; ++i) {
    float v2 = g_ch2Buf[i];
    if (isnan(v2) || isinf(v2) || v2 < 0.0f) v2 = 0.0f;
    SAFE_SNPRINTF((i + 1 < SAMPLES_PER_FRAME) ? "%.1f," : "%.1f", v2);
  }

  // Heart-rate clamping: 0 if no finger or sensor not ready; 0..250 range
  float hrClamped = g_heartRateBpm;
  if (isnan(hrClamped) || isinf(hrClamped) || hrClamped < 0.0f || !g_maxSensorReady) {
    hrClamped = 0.0f;
  } else if (hrClamped > 250.0f) {
    hrClamped = 250.0f;
  }

  uint8_t off1Int = (g_frameOff1 != 0) ? 1 : 0;
  uint8_t off2Int = (g_frameOff2 != 0) ? 1 : 0;

  // Temperature validation: omit when invalid, never output -127 or NaN
  bool tempValid = g_tempSensorReady && g_hasValidTemp &&
                   !isnan(g_latestTempC) && !isinf(g_latestTempC) &&
                   (g_latestTempC >= -10.0f) && (g_latestTempC <= 60.0f);

  if (tempValid) {
    SAFE_SNPRINTF("],\"off1\":%u,\"off2\":%u,\"hr\":%.1f,\"temp\":%.2f",
                  static_cast<unsigned>(off1Int),
                  static_cast<unsigned>(off2Int),
                  hrClamped,
                  g_latestTempC);
  } else {
    SAFE_SNPRINTF("],\"off1\":%u,\"off2\":%u,\"hr\":%.1f",
                  static_cast<unsigned>(off1Int),
                  static_cast<unsigned>(off2Int),
                  hrClamped);
  }
  // SpO2 only when finger present and a valid computation exists (range 70..100)
  if (g_maxSensorReady && hrClamped > 0.0f && g_spo2Pct >= 70.0f && g_spo2Pct <= 100.0f) {
    SAFE_SNPRINTF(",\"spo2\":%.0f", g_spo2Pct);
  }
  SAFE_SNPRINTF("}");

  #undef SAFE_SNPRINTF

  if (pos <= 0 || static_cast<size_t>(pos) >= sizeof(jsonBuf)) {
    return; // Frame formatting error or truncation; drop safely
  }

  // Dispatch frame or buffer if socket temporarily offline
  if (g_wsConnected && WiFi.status() == WL_CONNECTED) {
    flushQueuedFrames();
    webSocket.sendTXT(jsonBuf, static_cast<size_t>(pos));
    g_totalFramesSent++;
  } else {
    enqueueUnsentFrame(jsonBuf, static_cast<uint16_t>(pos));
  }
}

// ---------------------------------------------------------------------------
// Non-Blocking DS18B20 Poll (1 s conversion cycle)
// ---------------------------------------------------------------------------
void pollTemperatureNonBlocking() {
  if (!g_tempSensorReady) return;

  const uint32_t nowMs = millis();
  if (nowMs - g_lastTempReqMs < TEMP_READ_INTERVAL_MS) {
    return;
  }

  const float tempC = tempSensor.getTempCByIndex(0);
  // Sensor error codes: -127 (DEVICE_DISCONNECTED_C) or 85 (power-on reset unread)
  if (!isnan(tempC) && !isinf(tempC) && tempC != DEVICE_DISCONNECTED_C && tempC >= -10.0f && tempC <= 60.0f) {
    g_latestTempC = tempC;
    g_hasValidTemp = true;
  } else {
    g_hasValidTemp = false;
  }

  // Kick off next asynchronous conversion immediately (non-blocking)
  tempSensor.requestTemperatures();
  g_lastTempReqMs = nowMs;
}

// ---------------------------------------------------------------------------
// MAX30105 IR Heart-Rate Poll (Heart rate sent as 0 when no finger detected)
// ---------------------------------------------------------------------------
void pollHeartRateSensor() {
  if (!g_maxSensorReady) {
    g_heartRateBpm = 0.0f;
    g_latestIr = 0;
    return;
  }

  particleSensor.check();
  while (particleSensor.available()) {
    const long irValue = static_cast<long>(particleSensor.getFIFOIR());
    const long redValue = static_cast<long>(particleSensor.getFIFORed());
    particleSensor.nextSample();
    g_latestIr = irValue;

    if (irValue < IR_FINGER_THRESHOLD) {
      g_spoCount = 0;
      g_spoSince = 0;
      g_spo2Pct = 0.0f;
    } else {
      if (g_spoCount < SPO2_WINDOW) {
        g_spoIr[g_spoCount] = static_cast<uint32_t>(irValue);
        g_spoRed[g_spoCount] = static_cast<uint32_t>(redValue);
        g_spoCount++;
      } else {
        memmove(g_spoIr, g_spoIr + 1, (SPO2_WINDOW - 1) * sizeof(uint32_t));
        memmove(g_spoRed, g_spoRed + 1, (SPO2_WINDOW - 1) * sizeof(uint32_t));
        g_spoIr[SPO2_WINDOW - 1] = static_cast<uint32_t>(irValue);
        g_spoRed[SPO2_WINDOW - 1] = static_cast<uint32_t>(redValue);
      }
      g_spoSince++;
      if (g_spoCount >= SPO2_WINDOW && g_spoSince >= SPO2_STRIDE) {
        g_spoSince = 0;
        int32_t spo2 = 0, hrAlg = 0;
        int8_t spo2Valid = 0, hrAlgValid = 0;
        maxim_heart_rate_and_oxygen_saturation(g_spoIr, SPO2_WINDOW, g_spoRed,
                                               &spo2, &spo2Valid, &hrAlg, &hrAlgValid);
        if (spo2Valid && spo2 >= 70 && spo2 <= 100) {
          g_spo2Pct = (g_spo2Pct > 0.0f) ? (0.7f * g_spo2Pct + 0.3f * static_cast<float>(spo2))
                                         : static_cast<float>(spo2);
          g_spo2LastOkMs = millis();
        }
      }
    }
    // Drop a stale reading if no valid computation for > 6 s
    if (g_spo2Pct > 0.0f && (millis() - g_spo2LastOkMs) > 6000UL) {
      g_spo2Pct = 0.0f;
    }

    if (irValue < IR_FINGER_THRESHOLD) {
      g_heartRateBpm = 0.0f;
      g_lastBeatMs = 0;
      for (uint8_t i = 0; i < 4; ++i) {
        g_beatRates[i] = 0;
      }
      continue;
    }

    if (checkForBeat(irValue)) {
      const uint32_t nowMs = millis();
      if (g_lastBeatMs > 0) {
        const uint32_t deltaMs = nowMs - g_lastBeatMs;
        if (deltaMs > 250 && deltaMs < 3000) {
          const float instantBpm = 60000.0f / static_cast<float>(deltaMs);
          if (instantBpm >= 30.0f && instantBpm <= 220.0f) {
            g_beatRates[g_beatRateSpot] = static_cast<uint8_t>(instantBpm + 0.5f);
            g_beatRateSpot = (g_beatRateSpot + 1) % 4;

            uint16_t sum = 0;
            uint8_t validCount = 0;
            for (uint8_t i = 0; i < 4; ++i) {
              if (g_beatRates[i] > 0) {
                sum += g_beatRates[i];
                validCount++;
              }
            }
            if (validCount > 0) {
              g_heartRateBpm = static_cast<float>(sum) / static_cast<float>(validCount);
            }
          }
        }
      }
      g_lastBeatMs = nowMs;
    }
  }

  // Timeout if no beat registered for > 3.5 seconds
  if (g_lastBeatMs > 0 && (millis() - g_lastBeatMs) > 3500UL) {
    g_heartRateBpm = 0.0f;
  }
}

// ---------------------------------------------------------------------------
// Periodic Serial DIAG Line (Every 2 s)
// ---------------------------------------------------------------------------
void printDiagnosticsEvery2s() {
#if DIAG
  const uint32_t nowMs = millis();
  if (nowMs - g_lastDiagMs < DIAG_INTERVAL_MS) {
    return;
  }

  const float elapsedSec = static_cast<float>(nowMs - g_lastDiagMs) / 1000.0f;
  const float achievedFs = (elapsedSec > 0.0f) ? (static_cast<float>(g_diagSampleTicks) / elapsedSec) : 0.0f;

  float ch1Mean = (g_diagCh1Count > 0) ? (g_diagCh1Sum / static_cast<float>(g_diagCh1Count)) : 0.0f;
  float ch2Mean = (g_diagCh2Count > 0) ? (g_diagCh2Sum / static_cast<float>(g_diagCh2Count)) : 0.0f;
  float ch1Min = (g_diagCh1Count > 0) ? g_diagCh1Min : 0.0f;
  float ch1Max = (g_diagCh1Count > 0) ? g_diagCh1Max : 0.0f;
  float ch2Min = (g_diagCh2Count > 0) ? g_diagCh2Min : 0.0f;
  float ch2Max = (g_diagCh2Count > 0) ? g_diagCh2Max : 0.0f;

  Serial.printf("[DIAG] WiFi: %s (%s, RSSI: %d dBm) | WS: %s | Frames: %lu (Q: %u) | Fs: %.1f Hz | off1/2: %u/%u | CH1 mV: [%.0f/%.0f/%.0f] | CH2 mV: [%.0f/%.0f/%.0f] | Temp: %s | IR/HR: %ld/%.1f\n",
                (WiFi.status() == WL_CONNECTED) ? "CONNECTED" : "DISCONNECTED",
                (WiFi.status() == WL_CONNECTED) ? WiFi.localIP().toString().c_str() : "0.0.0.0",
                (WiFi.status() == WL_CONNECTED) ? WiFi.RSSI() : 0,
                g_wsConnected ? "YES" : "NO",
                static_cast<unsigned long>(g_totalFramesSent),
                static_cast<unsigned>(g_queueCount),
                achievedFs,
                static_cast<unsigned>(g_frameOff1),
                static_cast<unsigned>(g_frameOff2),
                ch1Min, ch1Max, ch1Mean,
                ch2Min, ch2Max, ch2Mean,
                (g_tempSensorReady && g_hasValidTemp) ? String(g_latestTempC, 1).c_str() : "N/A",
                g_latestIr,
                g_heartRateBpm);

  // Reset diagnostic accumulators
  g_lastDiagMs = nowMs;
  g_diagSampleTicks = 0;
  g_diagCh1Min = 9999.0f;
  g_diagCh1Max = -9999.0f;
  g_diagCh1Sum = 0.0f;
  g_diagCh1Count = 0;
  g_diagCh2Min = 9999.0f;
  g_diagCh2Max = -9999.0f;
  g_diagCh2Sum = 0.0f;
  g_diagCh2Count = 0;
#endif
}

// ---------------------------------------------------------------------------
// Setup
// ---------------------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println(F("\n[NeuroTwinAI-Lite] ESP32 Telemetry Node Starting..."));

  // 0. Status LED on GPIO2
  pinMode(PIN_LED, OUTPUT);
  digitalWrite(PIN_LED, LOW);

  // 1. Configure AD8232 Leads-Off inputs & ADC attenuation
  pinMode(PIN_AD1_LO_PLUS, INPUT);
  pinMode(PIN_AD1_LO_MINUS, INPUT);
  pinMode(PIN_AD2_LO_PLUS, INPUT);
  pinMode(PIN_AD2_LO_MINUS, INPUT);

  analogReadResolution(12);
  analogSetPinAttenuation(PIN_AD1_OUT, ADC_11db);
  analogSetPinAttenuation(PIN_AD2_OUT, ADC_11db);

  // 2. Initialize DS18B20 in non-blocking mode (fails gracefully if missing)
  tempSensor.begin();
  if (tempSensor.getDeviceCount() > 0) {
    tempSensor.setResolution(12);
    tempSensor.setWaitForConversion(false);
    tempSensor.requestTemperatures();
    g_lastTempReqMs = millis();
    g_tempSensorReady = true;
    Serial.println(F("[DS18B20] Sensor detected on GPIO4 (non-blocking 1s mode)."));
  } else {
    Serial.println(F("[WARN] DS18B20 not detected on GPIO4; temp field will be omitted until valid."));
  }

  // 3. Initialize MAX30105 on I2C GPIO21/GPIO22 @ 400 kHz (fails gracefully if missing)
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
  if (particleSensor.begin(Wire, I2C_SPEED_FAST, MAX30105_I2C_ADDR)) {
    // ledBrightness=0x1F, sampleAverage=4, ledMode=2 (Red+IR), sampleRate=100, pulseWidth=411, adcRange=4096
    particleSensor.setup(0x1F, 4, 2, 100, 411, 4096);
    particleSensor.setPulseAmplitudeRed(0x24);
    particleSensor.setPulseAmplitudeGreen(0);
    g_maxSensorReady = true;
    Serial.println(F("[MAX30105] Sensor initialized at 0x57 (SDA=21, SCL=22)."));
  } else {
    Serial.println(F("[WARN] MAX30105 not found at 0x57; hr will report 0."));
  }

  // 4. Wi-Fi Station with power-save sleep disabled, 20 s connect timeout, retry forever
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.printf("[WiFi] Connecting to SSID '%s' (20 s timeout)...\n", WIFI_SSID);

  const uint32_t wifiWaitStart = millis();
  while (WiFi.status() != WL_CONNECTED && (millis() - wifiWaitStart) < 20000UL) {
    delay(100);
    digitalWrite(PIN_LED, ((millis() / 500) % 2) ? HIGH : LOW); // slow blink
    Serial.print('.');
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("[WiFi] Connected! IP: %s | RSSI: %d dBm\n",
                  WiFi.localIP().toString().c_str(), WiFi.RSSI());
  } else {
    Serial.println(F("[WiFi] Initial 20 s connect timed out; continuing to sample and retrying in background."));
  }

  // 5. WebSocket client with 2 s auto-reconnect and heartbeat ping
  String wsPath = String("/ws/device/") + PATIENT_ID + "?key=" + DEVICE_KEY;
  webSocket.begin(SERVER_IP, SERVER_PORT, wsPath.c_str());
  webSocket.onEvent(onWebSocketEvent);
  webSocket.setReconnectInterval(2000);
  webSocket.enableHeartbeat(15000, 3000, 2);

  // 6. Start 250 Hz hardware timer (supports ESP32 Arduino Core 2.x and 3.x)
#if defined(ESP_ARDUINO_VERSION_MAJOR) && (ESP_ARDUINO_VERSION_MAJOR >= 3)
  g_sampleTimer = timerBegin(1000000); // 1 MHz timer tick (1 us)
  timerAttachInterrupt(g_sampleTimer, &onSampleTimer);
  timerAlarm(g_sampleTimer, SAMPLE_PERIOD_US, true, 0);
#else
  g_sampleTimer = timerBegin(0, 80, true); // 80 MHz / 80 = 1 MHz (1 us)
  timerAttachInterrupt(g_sampleTimer, &onSampleTimer, true);
  timerAlarmWrite(g_sampleTimer, SAMPLE_PERIOD_US, true);
  timerAlarmEnable(g_sampleTimer);
#endif

  Serial.println(F("[ADC] 250 Hz hardware timer started (GPIO34 & GPIO35, 8x oversampling)."));
}

// ---------------------------------------------------------------------------
// Main Loop
// ---------------------------------------------------------------------------
void loop() {
  updateStatusLed();

  // Maintain Wi-Fi station connection if dropped (non-blocking retry)
  const uint32_t nowMs = millis();
  if (WiFi.status() != WL_CONNECTED && (nowMs - g_lastWifiCheckMs) >= WIFI_RETRY_INTERVAL_MS) {
    g_lastWifiCheckMs = nowMs;
    WiFi.reconnect();
  }

  // Service WebSocket state machine
  webSocket.loop();

  // Drain pending 250 Hz ADC sample ticks
  uint32_t ticks = 0;
  portENTER_CRITICAL(&g_timerMux);
  ticks = g_pendingSampleTicks;
  if (ticks > 0) {
    g_pendingSampleTicks = 0;
  }
  portEXIT_CRITICAL(&g_timerMux);

  if (ticks > 0) {
    // Detect if the loop cannot hold 250 Hz and drop oversampling from 8x to 4x once
    if (ticks > 2 && !g_droppedOversampling) {
      g_laggingTickStreak++;
      if (g_laggingTickStreak >= 5) {
        g_oversampleCount = 4;
        g_droppedOversampling = true;
        Serial.printf("[WARN] Loop fell behind 250 Hz (%lu ticks queued); dropping ADC oversampling from 8x to 4x.\n",
                      static_cast<unsigned long>(ticks));
      }
    } else if (ticks == 1) {
      g_laggingTickStreak = 0;
    }

    // Cap burst catch-up to avoid starving WebSocket loop if Wi-Fi briefly blocked
    const uint32_t toProcess = (ticks > 10) ? 10 : ticks;
    for (uint32_t t = 0; t < toProcess; ++t) {
      const uint8_t off1Now =
          (digitalRead(PIN_AD1_LO_PLUS) == HIGH || digitalRead(PIN_AD1_LO_MINUS) == HIGH) ? 1 : 0;
      const uint8_t off2Now =
          (digitalRead(PIN_AD2_LO_PLUS) == HIGH || digitalRead(PIN_AD2_LO_MINUS) == HIGH) ? 1 : 0;

      if (off1Now) g_frameOff1 = 1;
      if (off2Now) g_frameOff2 = 1;

      float rawMv1 = off1Now ? 0.0f : readChannelMilliVoltsSafe(PIN_AD1_OUT, g_oversampleCount);
      float rawMv2 = off2Now ? 0.0f : readChannelMilliVoltsSafe(PIN_AD2_OUT, g_oversampleCount);

      g_ch1Buf[g_frameSampleIdx] = rawMv1;
      g_ch2Buf[g_frameSampleIdx] = rawMv2;
      g_frameSampleIdx++;

      // Accumulate diagnostics
      g_diagSampleTicks++;
      if (rawMv1 < g_diagCh1Min) g_diagCh1Min = rawMv1;
      if (rawMv1 > g_diagCh1Max) g_diagCh1Max = rawMv1;
      g_diagCh1Sum += rawMv1;
      g_diagCh1Count++;

      if (rawMv2 < g_diagCh2Min) g_diagCh2Min = rawMv2;
      if (rawMv2 > g_diagCh2Max) g_diagCh2Max = rawMv2;
      g_diagCh2Sum += rawMv2;
      g_diagCh2Count++;

      if (g_frameSampleIdx >= SAMPLES_PER_FRAME) {
        sendTelemetryFrame();
        g_frameSampleIdx = 0;
        g_frameOff1 = 0;
        g_frameOff2 = 0;
      }
    }
  }

  // Non-blocking sensor polls between 4 ms ADC ticks
  pollHeartRateSensor();
  pollTemperatureNonBlocking();

  // Print periodic diagnostics line
  printDiagnosticsEvery2s();
}
