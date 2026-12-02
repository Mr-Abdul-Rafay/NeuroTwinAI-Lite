# Live Telemetry & Digital Twin Pipeline (`docs/live_telemetry.md`)

> **Standing Notice:** NeuroTwinAI-Lite is an academic **research prototype — not a medical device and not for clinical use**. All biopotential, heart-rate, temperature, and spectral asymmetry outputs exist solely to demonstrate end-to-end streaming signal processing and Digital Twin data integration.

---

## 1. End-to-End Architecture

```
+-------------------------------------------------------------------+
| ESP32 DevKit V1 (30-pin)  OR  tools/fake_device.py / replay_eeg.py|
|  - AD8232 #1 -> GPIO34 (LO+ 32, LO- 33), 250 Hz, 8x oversampling  |
|  - AD8232 #2 -> GPIO35 (LO+ 25, LO- 26), 250 Hz, 8x oversampling  |
|  - MAX30105  -> I2C GPIO21/22 (0x57), IR heart-rate beat detector |
|  - DS18B20   -> GPIO4 (4.7k pull-up), non-blocking 1 Hz temp read |
+---------------------------------+---------------------------------+
                                  | JSON text frame every ~100 ms (25 samples/ch)
                                  | WS /ws/device/{patient_id}?key=<NEUROTWIN_DEVICE_KEY>
                                  v
+-------------------------------------------------------------------+
| FastAPI Backend (backend/app/routes/live.py)                      |
|  - Fails closed if NEUROTWIN_DEVICE_KEY unset or mismatched       |
|  - 8 KB frame cap; strict Pydantic validation; drops @ 20 bad     |
|  - Single active device per patient_id (new replaces old)         |
|  - Stamps server_ts, source, and active acquisition mode          |
|  - 3 s staleness monitor -> broadcasts {"type":"status","offline"}|
|                                                                   |
|  +---------------------------+   +------------------------------+ |
|  | Streaming DSP             |   | SQLite WAL Storage           | |
|  | (services/eeg_features.py)|   | (backend/app/telemetry.db)   | |
|  | - Running median DC strip |   | - Process-wide RLock         | |
|  | - 50 Hz notch (Q=30)      |   | - asyncio.to_thread writes   | |
|  | - 1-40 Hz Butterworth SOS |   | - vitals @ 1 Hz              | |
|  | - 2 s Welch PSD (trapezoid|   | - eeg_bands @ 0.5 Hz (2 s)   | |
|  | - Spike & leads-off reject|   | - 14-day startup retention   | |
|  | - 5-window ln(ch2)-ln(ch1)|   | - Raw 250 Hz NOT stored      | |
|  +---------------------------+   +------------------------------+ |
+---------------------------------+---------------------------------+
                                  | Bounded per-viewer Queue (drop oldest)
                                  | WS /ws/live/{patient_id}?token=<JWT>
                                  | REST /api/live/* & /api/twin/state/{patient_id}
                                  v
+-------------------------------------------------------------------+
| React 19 + Vite Frontend (frontend/src)                           |
|  - hooks/useLiveTelemetry.js (StrictMode-safe hub, 4s Float32 ref)|
|  - IoTMonitoringPage.jsx (LiveTrace, VitalsCards, BandPowerPanel, |
|    SourceBadge, Mode Selector, opt-in SIMULATED fallback)         |
|  - TwinViewerPage.jsx (MRI v2 tumour hemisphere + alpha asymmetry,|
|    vitals, source badge, and rule-based alerts side panel)        |
+-------------------------------------------------------------------+
```

---

## 2. Fixed Hardware Pin Map

| Subsystem | Module | ESP32 DevKit V1 Pin(s) | Notes |
| :--- | :--- | :--- | :--- |
| **Temperature** | DS18B20 | `DATA = GPIO4` | External `4.7 kΩ` pull-up to `3.3V`; non-blocking `setWaitForConversion(false)` (`1 s` cycle) |
| **Pulse / HR** | MAX30105 (`0x57`) | `SDA = GPIO21`, `SCL = GPIO22` | I2C `400 kHz`; `checkForBeat(ir)`; reports `hr = 0` when `IR < 50000` (no finger) |
| **Channel 1 = LEFT forehead** | AD8232 #1 | `OUTPUT = GPIO34`, `LO+ = GPIO32`, `LO- = GPIO33` | Internal 12-bit SAR ADC (`ADC_11db`), `analogReadMilliVolts`, `8x` oversampling @ `250 Hz` (use `ECG check` mode for chest-lead tests) |
| **Channel 2 = RIGHT forehead** | AD8232 #2 | `OUTPUT = GPIO35`, `LO+ = GPIO25`, `LO- = GPIO26` | Internal 12-bit SAR ADC (`ADC_11db`), `analogReadMilliVolts`, `8x` oversampling @ `250 Hz` (use `ECG check` mode for chest-lead tests) |

> **Automatic Oversampling Guard:** If the ESP32 main loop ever falls behind the `250 Hz` (`4000 µs`) timer target, the firmware automatically reduces ADC oversampling from `8x` to `4x` and logs a `[WARN]` line to `Serial` (`115200` baud).

---

## 3. Device WebSocket Frame Format

Sent as UTF-8 JSON text over `ws://<SERVER_IP>:8000/ws/device/{patient_id}?key=<NEUROTWIN_DEVICE_KEY>` approximately every `100 ms` (`25` samples per channel at `250 Hz`):

```json
{
  "fs": 250,
  "ch1": [1648.20, 1648.55, "... 25 floats in mV ..."],
  "ch2": [1651.10, 1651.80, "... 25 floats in mV ..."],
  "off1": 0,
  "off2": 0,
  "hr": 74.0,
  "temp": 36.65
}
```

### Validation & Transport Rules
* **Device key (`NEUROTWIN_DEVICE_KEY`):** Read from process environment or git-ignored `backend/.env` (or repo-root `.env`); no hard-coded default exists and the endpoint **fails closed** (`1008`) when unset or mismatched.
* **Registered `patient_id` check:** `/ws/device/{patient_id}` accepts **only patient IDs registered in TinyDB `patients_table`** (created via `POST /api/patients` or seeded clinical records) and immediately rejects unknown patient IDs with WebSocket close code `1008`.
* **Payload size cap:** `8192` bytes (`8 KB`); oversize frames close immediately with WebSocket code `1009`.
* **`ch1` / `ch2`:** Equal-length lists of `1..100` finite floats (`mV`), where **`channel 1 = LEFT forehead`** and **`channel 2 = RIGHT forehead`** in experimental forehead placement (`ECG check` mode is used for chest-lead verification).
* **`off1` / `off2`:** Strict integer `0` (contact OK) or `1` (electrode leads-off; `bool` rejected).
* **`hr`:** Finite number in `0..250` BPM (`0` indicates no finger on MAX30105).
* **`temp`:** Optional finite number in `-10..60` °C.
* **`source`:** Omitted by physical ESP32 firmware (backend stamps `"live"`). Replay and simulator tools pass `"simulated"`, `"replay"`, or `"synthetic_replay"` so synthetic/replayed streams are **never** mislabelled as `"live"`.
* **Bad-frame disconnect:** Invalid frames increment a per-connection counter and return `{"type":"error","code":"invalid_frame"}`; after **20** bad frames the server closes with `1008`.
* **Streaming DSP verification:** Each channel removes DC (running median), applies a `50 Hz` notch (`iirnotch`, `Q=30`) and stateful `1–40 Hz` Butterworth SOS band-pass, and computes `2 s` Welch PSD band powers via `scipy.integrate.trapezoid`. In a controlled synthetic test (`10 Hz` sine + injected `50 Hz` hum), injected `50 Hz` hum was removed and `alpha` (`8–12 Hz`) remained the dominant band.

---

## 4. Acquisition Mode Semantics (`POST /api/live/mode`)

Every stored `vitals` and `eeg_bands` row in `backend/app/telemetry.db` and every viewer broadcast carries one of three explicit modes:

1. **`ecg_check` (Default):**
   * Intended for verifying the two AD8232 analog front-ends with chest/wrist ECG test placement.
   * **UI rule:** Traces and spectral panels explicitly display **`ECG check`** and **never** label chest ECG waveforms as `"EEG"`.
2. **`eeg_attempt`:**
   * Intended for experimental two-channel frontal (**`channel 1 = LEFT forehead`**, **`channel 2 = RIGHT forehead`**) acquisition.
   * **UI rule:** Displays a prominent notice that the signal path uses an **experimental, consumer ECG chip** (AD8232).
3. **`replay`:**
   * Used when streaming recorded PhysioNet frontal EDF data (`source="replay"`) or multi-band synthetic test signals (`source="synthetic_replay"`) via `tools/replay_eeg.py`.
   * **UI rule:** Badge displays **`REPLAY`** or **`SYNTHETIC`** — never **`LIVE`**. The **`LIVE`** badge appears strictly when `source == "live"` **and** a valid frame arrived within the last `3 s`.

### Digital Twin Centroid Coordinate Frames (`GET /api/twin/state/{patient_id}`)

When a patient's latest MRI upload has `orientation_version >= 2` and a detected tumour, `GET /api/twin/state/{patient_id}` labels both physical coordinate frames explicitly (never an unlabelled `centroid_mm`):
* **`centroid_centred_mm` (`centred mm`):** Canonical RAS+ millimetres relative to the `128 × 128 × 128` volume midpoint `[64, 64, 64]`, i.e. `(ras_voxel - 64) * spacing_mm`, matching the Three.js 3D mesh scene origin.
* **`centroid_mm_from_volume_origin` (`mm from volume origin`):** Canonical RAS+ millimetres measured from voxel `[0, 0, 0]`, i.e. `ras_voxel * spacing_mm`, matching the XAI `SaliencyViewer` coordinate readout.

---

## 5. Windows Run Commands

All commands below assume PowerShell from the repository root (`c:\Users\HOME\Desktop\Fyp_NeuroTwinAI-Lite`).

### A. Local Development & Demo (Default `127.0.0.1` Binding)

**Terminal 1 — FastAPI Backend:**
```powershell
$env:NEUROTWIN_DEVICE_KEY = "local-dev-device-key-change-me"
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
*(Optional raw `.npy` session recording — disabled by default: set `$env:NEUROTWIN_SAVE_RAW_NPY = "1"` before starting Uvicorn.)*

**Terminal 2 — React + Vite Frontend:**
```powershell
cd frontend
npm run dev
```
Open `http://localhost:5173`, log in as a clinician, select or create a patient (e.g., `PAT-001`), and open **IoT Monitoring** or **3D Twin Viewer**.

**Terminal 3 — Stream with Fake Device (No Hardware Required):**
```powershell
# Default source="simulated" (shows SIMULATED badge):
.venv\Scripts\python.exe tools\fake_device.py --patient PAT-001 --key "local-dev-device-key-change-me" --host ws://127.0.0.1:8000

# Explicit --as-live flag to exercise LIVE badge path:
.venv\Scripts\python.exe tools\fake_device.py --patient PAT-001 --key "local-dev-device-key-change-me" --host ws://127.0.0.1:8000 --as-live
```

**Terminal 3 (Alternative) — Stream Two-Channel EEG Replay:**
```powershell
# With a PhysioNet Motor Movement/Imagery EDF file (Fp1/Fp2 resampled to 250 Hz, source="replay"):
.venv\Scripts\python.exe tools\replay_eeg.py --patient PAT-001 --key "local-dev-device-key-change-me" --host ws://127.0.0.1:8000 --file path\to\S001R01.edf

# Without an EDF file (generates multi-band synthetic EEG with right-dominant alpha, source="synthetic_replay"):
.venv\Scripts\python.exe tools\replay_eeg.py --patient PAT-001 --key "local-dev-device-key-change-me" --host ws://127.0.0.1:8000
```

### B. LAN / Hotspot Mode for Physical ESP32

Keep `127.0.0.1` as the default for everyday work. When connecting a physical ESP32 over Wi-Fi:

1. Connect both the Windows laptop and the ESP32 to a **private home router or personal mobile hotspot** (never public/campus Wi-Fi).
2. Copy `firmware/neurotwin_esp32/secrets.example.h` to `firmware/neurotwin_esp32/secrets.h` (git-ignored) and set `WIFI_SSID`, `WIFI_PASS`, `SERVER_IP` (your Windows PC's LAN IPv4 from `ipconfig`), `SERVER_PORT` (`8000`), `PATIENT_ID`, and `DEVICE_KEY`.
3. Launch Uvicorn bound to `0.0.0.0`:
   ```powershell
   $env:NEUROTWIN_DEVICE_KEY = "<same DEVICE_KEY as secrets.h>"
   cd backend
   ..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```
4. **Windows Firewall Note:** Allow Python/Uvicorn through Windows Defender Firewall on **Private networks ONLY** (uncheck Public networks).
5. **Security Warning:** Binding `--host 0.0.0.0 --port 8000` exposes the **entire FastAPI application** (REST API + WebSockets) to all hosts on that LAN/hotspot. Stop the `0.0.0.0` server as soon as the hardware session finishes.

---

## 6. Scientific & Hardware Limitations

1. **AD8232 is a Single-Lead ECG Front-End, Not an EEG Amplifier:**
   The SparkFun/generic AD8232 IC is engineered for ~`1–3 mV` cardiac QRS waveforms (`~0.5–40 Hz` cardiac passband, fixed instrumentation gain `~100x`). Scalp/forehead EEG amplitudes are typically `10–100 µV` (`20–100x` smaller), meaning forehead recordings on AD8232 + internal ESP32 12-bit SAR ADC are dominated by EMG (frontalis/blink muscle activity), electrode impedance mismatch, and ADC quantization floor.
2. **Internal ESP32 SAR ADC Non-Linearity:**
   No external 16/24-bit sigma-delta ADC (such as ADS1115 or ADS1299) is used. `analogReadMilliVolts()` with `ADC_11db` and `8x` oversampling mitigates white quantization noise by `~9 dB`, but cannot replace a clinical low-noise (`< 1 µVrms`) differential biopotential front-end.
3. **Pipeline Demonstration Only — No Clinical Inference:**
   Frontal alpha asymmetry ($\ln(\alpha_{\text{ch2}}) - \ln(\alpha_{\text{ch1}})$) and MRI tumour hemisphere co-display in the Digital Twin viewer **demonstrate the multi-modal software pipeline only**. Measurements on a healthy volunteer or simulated/replayed streams are **not** clinical evidence that a brain tumour affects a subject's EEG, and NeuroTwinAI-Lite emits no diagnostic claims.

