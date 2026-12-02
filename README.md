# NeuroTwinAI-Lite

**AI-powered 3D Brain Digital Twin Research Prototype combining volumetric MRI tumour segmentation, validated 3D explainability, interactive WebGL anatomy, and real-time biosignal telemetry.**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![TensorFlow](https://img.shields.io/badge/TensorFlow-2.15%2B-FF6F00?style=flat-square&logo=tensorflow&logoColor=white)](https://www.tensorflow.org/)
[![React 19](https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react&logoColor=black)](https://react.dev/)
[![Three.js](https://img.shields.io/badge/Three.js-0.184-111827?style=flat-square&logo=threedotjs&logoColor=white)](https://threejs.org/)
[![ESP32](https://img.shields.io/badge/Hardware-ESP32%20Optional-334155?style=flat-square&logo=espressif&logoColor=white)](firmware/neurotwin_esp32/neurotwin_esp32.ino)

> **Research Prototype Notice:** NeuroTwinAI-Lite is an academic research prototype and is **not** a certified medical device or clinical diagnostic system. Demo views pairing public BraTS MRI cases with PhysioNet EEG recordings are explicitly disclosed in-app as **demo composites** (not the same individual).

---

## Overview

Neuroimaging analysis and physiological monitoring typically operate in disconnected tools, and volumetric deep-learning models rarely expose anatomical coordinate verification, model attribution, or failure-case transparency alongside 3D visualization.

**NeuroTwinAI-Lite** explores how structural brain MRI analysis and functional biosignal streaming can be unified into a single full-stack research workstation. The platform pairs:

- A **structural MRI pipeline** that ingests multi-modal 3D NIfTI scans (`FLAIR`, `T1ce`, `T2`), segments glioblastoma sub-regions with a 77-layer 3D U-Net (`5.65M` parameters), computes full-volume 3D Grad-CAM attribution, enforces canonical **RAS+** anatomical coordinates, and reconstructs smooth 3D GLB tumour and brain meshes.
- A **functional biosignal pipeline** that streams 250 Hz dual-channel biopotentials over WebSockets from an optional **ESP32** hardware node, real **PhysioNet EEGMMIDB** `.edf` recordings, or a deterministic bench simulator — running real-time digital signal processing (DC removal, 50 Hz notch, 1–40 Hz Butterworth band-pass, Welch PSD, artifact rejection, and smoothed frontal alpha asymmetry) into SQLite WAL storage and a throttled React interface.

Both pipelines converge inside a dark radiology-inspired **3D Digital Twin** screen designed for clear visual inspection and strict data-provenance transparency.

---

## Key Features

### AI & Medical Imaging
- **Multi-Modal 3D MRI Processing:** Loads co-registered `FLAIR`, `T1ce`, and `T2` NIfTI volumes (`.nii` / `.nii.gz`) using NiBabel, reorients to the model's native LPS frame, applies foreground Z-score normalization clipped to `[-5, 5]`, and resamples to `128 × 128 × 128`.
- **3D U-Net Volumetric Segmentation:** CPU-compatible Float32 3D U-Net (`5.65M` parameters) classifying voxels into **Necrotic Core (NCR/NET)**, **Peritumoral Edema (ED)**, and **Enhancing Tumour (ET)**.
- **Physical Measurements & Localization:** Computes voxel-spacing-adjusted volume ($\text{cm}^3$), mean predicted tumour probability over segmented voxels, hemisphere lateralization, and dual-frame physical centroids (`centred mm` and `mm from volume origin`).

### Explainable AI (3D Grad-CAM)
- **Pre-Softmax Logits Attribution:** Clones the terminal `conv3d_75` weights into a linear logits layer to avoid softmax gradient saturation during full-volume 3D backpropagation.
- **Validated Target Layer:** Targets decoder layer `conv3d_72` (`64 × 64 × 64 × 32`), selected on a held-out validation cohort (`N = 20`) and benchmarked on a held-out test cohort (`N = 50`).
- **Tri-Planar Saliency Viewer:** Interactive Axial, Coronal, and Sagittal Grad-CAM overlays with physical voxel aspect ratios, RAS+ peak readouts, and brain-mask containment.

### Interactive 3D Digital Twin
- **Per-Class Volumetric Meshing:** Converts each segmented tumour sub-region and the patient-specific MRI brain mask into smooth binary GLB meshes via Gaussian pre-smoothing, Marching Cubes, and `trimesh`.
- **Three.js / React Three Fiber Stage:** Demand-driven WebGL rendering (`frameloop="demand"`, `React.memo`), ACES Filmic tone mapping, Fresnel rim-lit translucent brain shell, softly feathered mid-sagittal (`X = 0`) reference plane with `Midline` label, and an on-screen RAS+ orientation gizmo.
- **Layer & Camera Controls:** Axial, Coronal, Sagittal, and Reset camera presets; Whole Tumor / Tumor Core / Enhancing Tumor presets; individual toggle pills for Brain Outline, NCR, ED, and ET.

### Real-Time Biosignal & IoT Telemetry
- **Multi-Source Streaming:** Supports physical ESP32 hardware (`LIVE`), real PhysioNet `.edf` recordings (`REPLAY`), synthetic fallback (`SYNTHETIC`), and bench simulation (`SIMULATED`) with explicit source badges.
- **Stateful Streaming DSP:** Per-channel running-median DC stripping, 50 Hz IIR notch filter (`Q = 30`), 4th-order `1–40 Hz` Butterworth band-pass (`sosfilt`), 2 s Welch PSD band powers (Delta, Theta, Alpha, Beta), and 5-window smoothed frontal alpha asymmetry (`ln CH2 − ln CH1`).
- **Integrity & Quality Gates:** Automatic leads-off (`LO+`/`LO-`) and spike-artifact rejection, 30 s signal quality tracking, 3 s staleness detection (`NO DEVICE` muted state), and suppression of fabricated vitals during replay.

### Research & Validation Engineering
- **Held-Out Evaluation Artifacts:** Documented segmentation benchmarks on `N = 125` held-out BraTS2021 test cases, `N = 50` 3D Grad-CAM evaluations, orientation comparison audits, and root-cause failure-case analysis.
- **Orientation Version Enforcement:** Legacy `orientation_version < 2` uploads trigger an explicit `re-upload required` warning rather than displaying potentially mirrored hemispheres.
- **Automated Regression Tests:** Backend `pytest` suite and Node.js frontend test suite covering API safety, StrictMode WebSocket pooling, DSP filtering, asymmetry gating, and RAS+ geometry projection.

---

## Visual Showcase

### 3D Digital Twin Workstation — Active EEG Replay (`S001R02.edf`)
Interactive patient-specific Fresnel brain shell, colour-coded NCR/ED/ET tumour meshes, feathered `Midline` reference plane, RAS+ orientation gizmo, anatomical volume/coordinate metrics, and live diverging frontal alpha asymmetry bar with demo-composite disclosure.

![3D Digital Twin Workstation running PhysioNet EEG replay](docs/figures/twin_redesign/after_replay_1920.png)

### Data-Integrity States: Stale Stream Watchdog & Orientation Guard
| Stale / Offline State (`NO DEVICE`, > 3 s without frames) | Legacy Orientation Guard (`orientation_version < 2`) |
| :---: | :---: |
| ![Stale offline EEG state](docs/figures/twin_redesign/after_nodevice_1920.png) | ![Orientation outdated re-upload required state](docs/figures/twin_redesign/after_reupload_1920.png) |
| *Automatically mutes the EEG card, replaces `VALID` and quality percentages with `—`, and displays time since last frame.* | *Flags legacy uploads with `re-upload required` to prevent unverified Left/Right orientation alignment.* |

### 3D Grad-CAM Explainability & Failure-Case Analysis
| Validated Tri-Planar 3D Grad-CAM (`BraTS2021_00593`) | Documented Failure Mode (`BraTS2021_00787`) |
| :---: | :---: |
| ![3D Grad-CAM tri-planar view for BraTS2021_00593](docs/figures/BraTS2021_00593_diagnostic_cam.png) | ![Extracranial false-positive spillover failure case BraTS2021_00787](docs/figures/BraTS2021_00787_prediction_overlay.png) |
| *`conv3d_72` attribution peak inside ground-truth Left Hemisphere lesion with radiological `R/L` and `A/P` labels.* | *Root-cause audit showing `550,271` extracranial false-positive voxels driving WT Dice down to `0.1119`.* |

> Additional UI screenshots (Dashboard, MRI Upload, AI Results slice viewer, AI Explainability page, and IoT Monitoring live waveform traces) can be added to `docs/figures/` to expand the visual walkthrough.

---

## System Architecture

NeuroTwinAI-Lite connects two independent pipelines into a single authenticated workstation:

```mermaid
flowchart LR
    subgraph Structural["Structural Pipeline (MRI -> 3D Anatomy & XAI)"]
        M1["Multi-Modal NIfTI\n(FLAIR, T1ce, T2)"] --> M2["NiBabel LPS Reorient\nZ-Score & 128^3 Resample"]
        M2 --> M3["77-Layer 3D U-Net\n(Float32 CPU, 5.65M params)"]
        M3 --> M4["Segmentation Mask\n(NCR, ED, ET)"]
        M3 --> M5["3D Grad-CAM\n(conv3d_72 Pre-Softmax Logits)"]
        M4 --> M6["LPS -> RAS+ Transform\nMarching Cubes -> GLB"]
    end

    subgraph Functional["Functional Pipeline (Biosignals -> Real-Time Features)"]
        B1["ESP32 Hardware\nor PhysioNet EDF Replay\nor Bench Simulator"] --> B2["WS /ws/device\n(250 Hz, 100 ms JSON Frames)"]
        B2 --> B3["Streaming DSP\n(DC, 50 Hz Notch, 1-40 Hz BP)"]
        B3 --> B4["2 s Welch PSD & Quality\n(Artifact Gate + Alpha Asym)"]
        B4 --> B5["SQLite WAL\n& WS /ws/live Broadcast"]
    end

    M6 --> UI["React 19 + Three.js\nDigital Twin Workstation"]
    M5 --> UI
    B5 --> UI
```

1. **Structural Pipeline:** Uploads are stored and processed asynchronously into `128³` volumes, segmented by the 3D U-Net, converted from native training `LPS` space into canonical `RAS+` space, and exposed as tri-planar 2D slices, 3D Grad-CAM heatmaps, structured reports, and cached per-class GLB meshes.
2. **Functional Pipeline:** Device or replay streams authenticate with `NEUROTWIN_DEVICE_KEY`, pass strict Pydantic schema and size checks (`8 KB` frame cap), feed stateful per-patient DSP processors, persist summary telemetry (`1 Hz` vitals, `0.5 Hz` EEG bands) to SQLite WAL, and broadcast to authenticated browser viewers via bounded drop-oldest queues.

---

## Technology Stack

| Layer | Technologies (Verified from Project Files) |
|---|---|
| **Frontend** | React `19.2`, Vite `8.0`, Zustand `5.0`, TanStack React Query `5.101`, Axios `1.18`, Recharts `3.8`, Framer Motion `12.41`, Lucide React `1.21`, `react-to-print` `3.3`, custom CSS design tokens |
| **3D Graphics** | Three.js `0.184`, `@react-three/fiber` `9.6`, `@react-three/drei` `10.7`, custom GLSL Fresnel & feathered-midline shaders, `GLTFLoader` |
| **Backend API** | Python `3.11+` (tested on `3.12`), FastAPI `>= 0.115`, Uvicorn `>= 0.24`, Pydantic `>= 2.0`, `websockets >= 12.0` |
| **AI & Deep Learning** | TensorFlow / Keras `>= 2.15` (Float32 CPU execution policy, 77-layer 3D U-Net) |
| **Medical Imaging & Geometry** | NiBabel `>= 5.1`, NumPy `>= 1.24`, SciPy `>= 1.11`, scikit-image `>= 0.21` (Marching Cubes), `trimesh` (GLB export) |
| **Signal Processing** | SciPy (`iirnotch`, `butter`, `sosfilt`, `welch`, `trapezoid`, `resample_poly`), NumPy |
| **Databases** | TinyDB `>= 4.8` (thread-safe `RLock` + atomic JSON storage for users/patients/uploads/reports), SQLite3 in WAL mode (`telemetry.db` for vitals & EEG band history) |
| **Authentication** | PyJWT `>= 2.8` (Bearer JWT), `bcrypt >= 4.0` (password hashing), `NEUROTWIN_DEVICE_KEY` device ingestion gate |
| **IoT / Firmware (Optional)** | Arduino / ESP32 DevKit V1 (C++), `WebSocketsClient`, `OneWire`, `DallasTemperature`, SparkFun `MAX30105` library |
| **Testing & Linting** | `pytest` (backend), Node.js native test runner (`node --test`, frontend), ESLint `10.3` |

---

## AI & MRI Workflow

1. **Multi-Modal Input (`POST /api/upload/mri`):** Accepts co-registered `FLAIR`, `T1ce`, and `T2` NIfTI volumes (`.nii` / `.nii.gz`) and extracts original voxel dimensions and affine headers.
2. **Preprocessing & Normalization (`volume_utils.py`):** Reorients input volumes to the model's training orientation (`LPS`), computes per-modality Z-score normalization strictly over non-zero brain voxels, clips intensities to `[-5.0, 5.0]`, and resamples to `(128, 128, 128)` via linear 3D interpolation (`scipy.ndimage.zoom`, `order=1`).
3. **Volumetric Inference (`model_service.py`):** Runs a lazily loaded 77-layer Ronneberger-style 3D U-Net (`best_model_float32.h5`, `5.65M` parameters, 4 encoder/decoder stages with skip connections and `8³ × 256` bottleneck) under a global Float32 policy for CPU compatibility.
4. **Segmentation Classes:** Softmax `argmax` produces 4 labels:
   - `0` — Background
   - `1` — Necrotic / Non-Enhancing Tumour Core (`NCR/NET`, purple)
   - `2` — Peritumoral Edema (`ED`, red/coral)
   - `3` — Enhancing Tumour (`ET`, yellow/amber)
5. **Physical Metrics:** Adjusts voxel spacing for the `128³` resample (`voxel_vol_mm3`), calculates physical volume ($\text{cm}^3$), and computes mean predicted tumour probability over predicted tumour voxels.
6. **Canonical Orientation Conversion:** Maps predicted masks and coordinates from model `LPS` space to canonical **RAS+** (`-X = Left`, `+X = Right`, `-Y = Posterior`, `+Y = Anterior`, `-Z = Inferior`, `+Z = Superior`) via an explicit bijective axis flip (`vol[::-1, ::-1, :]`), labeling hemisphere and dual centroid frames.
7. **2D & 3D Visualization:** Serves radiologically oriented Axial, Coronal, and Sagittal slices (`GET /api/inference/result/{upload_id}/slices`), Grad-CAM heatmaps, and per-class 3D meshes.

---

## Explainable AI (3D Grad-CAM)

The explainability module ([gradcam3d.py](backend/app/services/gradcam3d.py), [xai_service.py](backend/app/services/xai_service.py), [xai.py](backend/app/routes/xai.py)) computes full-volume 3D Grad-CAM attributions for Enhancing Tumour (`target=et`) or Whole Tumour (`target=wt`) without slab chunking:

- **How it works:** Clones `conv3d_75` weights into an un-saturated linear logits layer, sums target-class logits over predicted target voxels, computes 3D global-average-pooled gradients against decoder layer `conv3d_72` (`64³ × 32`), applies ReLU, trilinearly upsamples to `128³`, masks to the intracranial compartment, and normalizes once across the full volume.
- **Validation performed (`docs/xai_eval.md`):** Target layer selection on `N = 20` validation cases (`conv3d_72` selected over `conv3d_70` and `conv3d_74`), pointing-game localization, Euclidean peak-to-GT distance, tumour enrichment ratio, stratified matched-budget block-deletion sensitivity tests, and 3-seed decoder randomization checks.
- **Important interpretation boundary:** Grad-CAM highlights spatial regions and feature channels that drove the model's segmentation logits. It is a **model-inspection tool**, not independent biological or clinical proof that a segmentation boundary is medically correct.

---

## Interactive 3D Digital Twin

The 3D visualization backend ([viz.py](backend/app/routes/viz.py)) and frontend ([TumorMeshViewer.jsx](frontend/src/components/TumorMeshViewer.jsx), [TwinViewerPage.jsx](frontend/src/pages/TwinViewerPage.jsx)) transform volumetric masks into an interactive browser scene:

- **Surface Reconstruction:** Crops each active tumour class mask to its tight bounding box (zero-padded to close boundary surfaces), applies 3D Gaussian smoothing (`sigma = 0.8`), extracts triangle meshes via **Marching Cubes** (`level = 0.5`), converts vertices to centred **RAS+** millimetres, fixes face normals with `trimesh`, and exports compact binary **GLB** payloads cached in an in-process LRU cache keyed by `blake2b` mask digest.
- **Patient-Specific Brain Outline:** Derives a binary brain surface mesh from the uploaded MRI volume via morphological closing, hole filling, and largest-connected-component selection (`sigma = 1.5`), falling back to a procedural RAS+ brain outline when unavailable.
- **WebGL Rendering:** Renders via Three.js (`GLTFLoader`) with `frameloop="demand"`, `dpr={[1, 2]}`, ACES Filmic tone mapping, a custom GLSL Fresnel rim-glow brain shell (`depthWrite: false`, `renderOrder: 0`), ordered translucent/opaque tumour materials (`ED: 1`, `NCR: 2`, `ET: 3`), a softly feathered mid-sagittal reference plane at `X = 0` with a `Midline` label, and an on-screen RAS+ orientation gizmo.
- **UI Note:** The `GLTF`, `OBJ`, and `STL` buttons in the header are currently presentation controls without wired file-download handlers.

---

## Real-Time Biosignal Monitoring

The telemetry subsystem ([live.py](backend/app/routes/live.py), [eeg_features.py](backend/app/services/eeg_features.py), [useLiveTelemetry.js](frontend/src/hooks/useLiveTelemetry.js)) supports three distinct operating paths that are always visually distinguished:

| Source Badge | Input Origin | Auxiliary Vitals (`HR`, `SpO₂`, `Temp`) | Intended Use |
|---|---|---|---|
| `LIVE` | Physical ESP32 hardware (or `fake_device.py --as-live`) | Real sensor readings from MAX30105 & DS18B20 | Hardware streaming (`ECG check` or experimental `EEG attempt`) |
| `REPLAY` | Public PhysioNet EEGMMIDB `.edf` (`S001R01.edf` / `S001R02.edf`, `Fp1`/`Fp2` resampled `160 → 250 Hz`) via `tools/replay_eeg.py` | Suppressed (`Not measured (replay)`) | Repeatable software-only EEG demonstrations |
| `SYNTHETIC` | Deterministic multi-band synthetic fallback in `tools/replay_eeg.py` when no `.edf` is present | Suppressed (`Not measured (replay)`) | Offline fallback testing |
| `SIMULATED` | `tools/fake_device.py` (default) or opt-in IoT page fallback | Labelled simulated values | Deterministic DSP, notch-filter, and leads-off testing |
| `NO DEVICE` | No frame received for `> 3.0 s` | Offline / muted | Explicit staleness indicator |

**Signal Processing Pipeline (`eeg_features.py`):**
1. Running-median DC offset removal (`2 s` buffer).
2. Stateful `50 Hz` IIR notch filter (`Q = 30`, `sosfilt`) and 4th-order `1–40 Hz` Butterworth band-pass (`sosfilt`).
3. Non-overlapping `2 s` (`500`-sample) windows with leads-off (`off1`/`off2`) and peak-to-peak spike rejection (`> 3×` running median).
4. Welch PSD integrated with `scipy.integrate.trapezoid` across Delta (`1–4 Hz`), Theta (`4–8 Hz`), Alpha (`8–12 Hz`), and Beta (`13–30 Hz`).
5. Frontal alpha asymmetry (`ln CH2 − ln CH1`, smoothed over up to `5` recent clean dual-channel windows), strictly gated to `Excluded` if either channel is off, artifacted, below the alpha power floor (`1e-4`), or has `|asym| > 5.0`. Values with `|smoothed| < 0.2` show a neutral note (`difference small — no lateralisation claimed`).

---

## Research Results & Evaluation

All metrics below are **experimental research evaluations** verified directly from repository evaluation artifacts ([docs/model_dice_test.md](docs/model_dice_test.md), [docs/xai_eval.md](docs/xai_eval.md), [docs/failure_cases.md](docs/failure_cases.md)). They do **not** establish clinical safety or diagnostic accuracy.

### 3D U-Net Segmentation — Held-Out BraTS2021 Test Split (`N = 125`)
Split isolation verified with **0 overlap** across `train_patients.npy` (`1,000`), `val_patients.npy` (`125`), and `test_patients.npy` (`125`). Raw-NIfTI pipeline predictions match cached preprocessed arrays within `|ΔDice| <= 0.0004`.

| Tumour Sub-Region | Evaluated Cases (`N`) | Mean Dice ± SD | Median Dice | 95% Bootstrap CI |
|---|:---:|:---:|:---:|:---:|
| **Whole Tumour (WT)** | 125 | `0.8276 ± 0.1950` | `0.8960` | `[0.7913, 0.8603]` |
| **Tumour Core (TC)** *(incl. 2 empty-GT cases)* | 125 | `0.6864 ± 0.2888` | `0.7950` | `[0.6365, 0.7343]` |
| **Tumour Core (TC)** *(excl. empty-GT cases)* | 123 | `0.6894 ± 0.2831` | `0.7950` | `[0.6374, 0.7355]` |
| **Enhancing Tumour (ET)** *(incl. 6 empty-GT cases)* | 125 | `0.6449 ± 0.2700` | `0.7411` | `[0.5974, 0.6927]` |
| **Enhancing Tumour (ET)** *(excl. empty-GT cases)* | 119 | `0.6522 ± 0.2507` | `0.7411` | `[0.6061, 0.6939]` |

### 3D Grad-CAM Validation (`conv3d_72`) — Held-Out Test Cohort (`N = 50`, `49` Positive WT)
| Metric | Result | Notes |
|---|:---:|---|
| **Pointing Game vs. GT WT (Conditional, `N = 49`)** | `97.96%` (`48/49`) | Unconditional (`N = 50`): `96.00%` (`48/50`; 1 case missed by U-Net) |
| **Pointing Game vs. GT TC (Conditional, `N = 49`)** | `79.59%` (`39/49`) | 10 cases peaked inside surrounding edema |
| **Peak-to-GT Nearest Distance** | `0.05 ± 0.32 mm` | Median `0.00 mm` |
| **CAM Mass in GT Tumour / Within 10 mm** | `57.22%` / `77.78%` | Tumour Enrichment Ratio: `11.72× ± 6.34×` (median `9.51×`) |
| **Stratified Deletion Sensitivity (`k = 5`, `N = 48`)** | `20.25%` vs. `12.20%` | `1.66×` larger volume drop for CAM top-k vs. random tumour blocks (`0.49%` random brain) |
| **Decoder Weight Randomization (`N = 25`, 3 seeds)** | Spearman `0.1533 ± 0.1903` | Consistent with learned-weight dependence rather than fixed edge priors |
| **CPU Resource Profile (`psutil`, `N = 49`)** | `4.45 GB` mean peak RSS | `17.29 ± 1.28 s` CAM-only runtime; requires `>= 8 GB` host RAM |

### Documented Failure Modes (`docs/failure_cases.md`)
Severe failure cases are explicitly audited rather than omitted:
- **Missed small / faint lesions** (`BraTS2021_01154`, `00331`, `01637`): WT Dice `0.0000` on faint or non-enhancing tumours.
- **Extracranial false-positive spillover** (`BraTS2021_00787`): WT Dice `0.1119` driven by `550,271` false-positive voxels outside the brain mask despite accurate intracranial boundaries.
- **Vascular false positives** (`BraTS2021_01004`): WT Dice `0.2373` with dural venous sinus enhancement misclassified as tumour.

---

## Security, Integrity & Responsible Research

- **Authentication & Isolation:** Clinician endpoints require Bearer JWTs (`PyJWT`) and `bcrypt`-hashed passwords. Patient, upload, report, XAI, and live viewer routes enforce per-user `user_email` ownership checks.
- **Device Ingestion Gate:** `/ws/device/{patient_id}` fails closed (`1008`) if `NEUROTWIN_DEVICE_KEY` is unset or invalid, rejects unregistered patient IDs, enforces an `8 KB` payload cap (`1009`), validates frames with Pydantic (`extra="forbid"`, finite numeric bounds), and drops connections after `20` invalid frames.
- **Staleness & Signal Honesty:** WebSocket streams auto-expire to `NO DEVICE` after `3 s` without frames; `ECG check` never labels chest ECG as EEG; replay mode disables `ECG check`, suppresses fake vitals, and cites the source dataset (`Goldberger et al. PhysioNet; Schalk et al. BCI2000`).
- **Coordinate Integrity:** Uploads with `orientation_version < 2` are flagged `re-upload required` so legacy coordinate indexing cannot silently misreport tumour hemisphere.
- **Standing Research Disclosures:** Visible disclaimers clarify non-clinical prototype status, demo-composite pairing, and that frontal EEG asymmetry does not demonstrate causal tumour effects.

---

## Getting Started

### Prerequisites
- **Python** `3.11+` (verified on `3.12.10`) with `pip`
- **Node.js** `18+` (verified on `22.21.1`) and `npm`
- **Host RAM:** `>= 8 GB` recommended for 3D U-Net CPU inference and full-volume 3D Grad-CAM

### 1. Clone the Repository
```bash
git clone https://github.com/Mr-Abdul-Rafay/NeuroTwinAI-Lite.git
cd NeuroTwinAI-Lite
```

### 2. Backend Setup
```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r backend/requirements.txt
# trimesh is also required by backend/app/routes/viz.py for GLB mesh export:
pip install trimesh
```

Create a git-ignored `backend/.env` file (never commit secrets) with a device ingestion key for live telemetry or replay:
```env
NEUROTWIN_DEVICE_KEY=replace-with-a-random-local-secret
```

Start the FastAPI backend in loopback-only mode (safe default):
```bash
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
- Interactive OpenAPI docs: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/api/health`

### 3. AI Model & Optional Sample Data
- Place the Float32 3D U-Net weights file at `backend/models/best_model_float32.h5` (loaded lazily on first inference via `backend/app/services/model_service.py`).
- Multi-modal MRI uploads expect co-registered `FLAIR`, `T1ce`, and `T2` NIfTI files (`.nii` / `.nii.gz`) such as public **BraTS2021** cases (raw datasets and `db.json` are excluded from version control via `.gitignore`).
- For real EEG replay, place PhysioNet EEGMMIDB `.edf` files (e.g., `S001R01.edf`, `S001R02.edf`) under `data/replay/`. If no `.edf` file is present, `tools/replay_eeg.py` automatically falls back to deterministic synthetic multi-band waveforms (`SYNTHETIC`).

### 4. Frontend Setup
```bash
cd frontend
npm install
npm run dev
```
- Web application URL: `http://localhost:5173` (configured to call `http://127.0.0.1:8000/api` and `ws://127.0.0.1:8000`).

### 5. Software-Only Telemetry Streams (No Hardware Required)
Register a user and patient (e.g., `PAT-004`) in the UI first, then run either stream from the repository root:

```bash
# Real PhysioNet EDF replay (loops S001R02.edf if present; synthetic fallback otherwise)
python tools/replay_eeg.py --patient PAT-004 --file data/replay/S001R02.edf --loop

# Deterministic bench simulator (10 Hz alpha + optional 50 Hz hum / leads-off testing)
python tools/fake_device.py --patient PAT-004 --amp1 0.22 --amp2 0.31 --hum-mv 0.4
```
On Windows, `.\start_demo_replay.ps1` launches the loopback backend, Vite frontend, and looping replay stream in one step.

---

## Hardware (Optional)

The software platform runs completely without physical hardware using `tools/replay_eeg.py` or `tools/fake_device.py`. For physical streaming, an optional ESP32 prototype firmware is provided in [firmware/neurotwin_esp32/neurotwin_esp32.ino](firmware/neurotwin_esp32/neurotwin_esp32.ino).

| Component | ESP32 DevKit V1 Pins | Role & Status |
|---|---|---|
| **AD8232 #1** (CH1 — Left) | `OUT: GPIO34`, `LO+: GPIO32`, `LO-: GPIO33` | `250 Hz` internal 12-bit SAR ADC (`8×` oversampling); verified for chest ECG check, **experimental** for forehead EEG |
| **AD8232 #2** (CH2 — Right) | `OUT: GPIO35`, `LO+: GPIO25`, `LO-: GPIO26` | Second biopotential channel with hardware leads-off detection |
| **MAX30105** (`0x57`) | `SDA: GPIO21`, `SCL: GPIO22` | Optical heart rate (BPM; `0` when no finger) and experimental SpO₂ |
| **DS18B20** | `DATA: GPIO4` (`4.7 kΩ` pull-up) | Non-blocking `1 Hz` skin/probe temperature (°C) |

**Flashing setup:** Copy [firmware/neurotwin_esp32/secrets.example.h](firmware/neurotwin_esp32/secrets.example.h) to git-ignored `secrets.h`, set your 2.4 GHz private hotspot/LAN credentials and matching `DEVICE_KEY`, and bind Uvicorn to `--host 0.0.0.0 --port 8000` **only on a trusted private network** (Windows helper: `.\start_demo_live.ps1`). Full pinout, framing schema, and troubleshooting details are in [docs/live_telemetry.md](docs/live_telemetry.md).

---

## Testing & Quality Assurance

Automated tests are separated from manual hardware/replay demos:

### Frontend Tests, Lint & Build
```bash
cd frontend
npm test        # 24 / 24 tests verified passing (5 test suites)
npm run lint    # ESLint verified: 0 errors
npm run build   # Vite production bundle verified
```
Covered frontend suites:
- `api_prefix.test.mjs` — prevents duplicate `/api/api` request prefixes
- `component_render.test.mjs` — SSR render smoke tests and prototype-notice enforcement
- `live_telemetry.test.mjs` — React StrictMode single-WebSocket hub, `3 s` staleness timeout, leads-off overlays, asymmetry floor/artifact exclusion, replay integrity (`no ECG check`, `Not measured (replay)`), and RAS+ centroid projection
- `patient_cleanup.test.mjs` — protects patient state against accidental clearing on `401` / `500` / network errors
- `saliency_viewer_render.test.mjs` — tri-planar XAI data integrity and physical voxel aspect ratios

### Backend Tests
```bash
pytest backend/tests -q
```
Covered backend suites (`58` tests across `10` modules in `backend/tests/`): CORS & auth, TinyDB concurrency, EEG DSP filtering & asymmetry gates, SpO₂ frame validation, RAS+ geometry & `BraTS2021_00593` orientation regression, Marching Cubes GLB meshing, and 3D Grad-CAM service checks.

> **Verification note:** In the latest local Windows run, `57 / 57` executed backend tests passed (`test_live_telemetry.py::test_stream_broadcast_mode_history_and_retention` hung under local Starlette `TestClient` and was deselected during that run).

---

## Limitations

- **Not for clinical use:** This is an academic research prototype without regulatory clearance or prospective clinical validation.
- **Experimental EEG front-end:** The AD8232 is a consumer single-lead ECG analog front-end, not a medical-grade low-noise EEG amplifier; forehead biopotential acquisition is strictly experimental and sensitive to motion and EMG artifacts.
- **Demo-composite pairing:** Demonstrating a public BraTS MRI alongside PhysioNet EEGMMIDB recordings combines two unrelated subjects and does not model physiological coupling between tumour anatomy and EEG.
- **Model generalization & failure cases:** The 3D U-Net was trained on BraTS2021 glioma scans resampled to `128³` and exhibits documented failure modes on small/faint non-enhancing lesions and occasional extracranial or vascular false positives (`docs/failure_cases.md`).
- **CPU memory overhead:** Full-volume `128³` 3D Grad-CAM backpropagation peaks around `4.4–4.8 GB` RAM and takes `~17 s` on CPU.
- **UI-only mesh export buttons:** The Digital Twin header includes `GLTF / OBJ / STL` buttons as layout controls, but client-side file download handlers are not yet implemented.

---

## Future Work (Planned)

- **Mesh Pipeline:** Add persistent disk caching for generated GLB meshes, optional volume-preserving Taubin smoothing, and wired client-side `GLTF / OBJ / STL` downloads.
- **Segmentation Robustness:** Address extracranial spillover via inference-time brain masking and evaluate multi-center external cohorts beyond BraTS2021.
- **Explainability:** Extend validation with multi-class attribution benchmarks and lighter-weight gradient computation to lower host RAM requirements.
- **Hardware & Telemetry:** Migrate forehead EEG acquisition from AD8232 modules to a dedicated 24-bit biopotential AFE (e.g., ADS1299) and resolve the Starlette `TestClient` WebSocket hang in `test_stream_broadcast_mode_history_and_retention`.
- **Deployment:** Containerize backend and frontend with Docker and add CI workflows for automated lint and test checks.

---

## Repository Structure

```text
NeuroTwinAI-Lite/
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI entry point, auth, CORS, lifespan monitor
│   │   ├── auth.py                  # JWT signing & bcrypt password hashing
│   │   ├── database.py              # Thread-safe atomic TinyDB store
│   │   ├── routes/                  # upload, inference, viz, xai, live, patients, reports
│   │   └── services/                # model_service, gradcam3d, xai_service, volume_utils,
│   │                                # eeg_features, telemetry_db
│   ├── models/
│   │   └── unet3d.py                # Reconstructed 77-layer 3D U-Net architecture definition
│   ├── scripts/                     # Held-out Dice, XAI, and orientation evaluation scripts
│   ├── tests/                       # 10 pytest suites (58 tests)
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── pages/                   # Dashboard, MRIUpload, UploadHistory, AIResults,
│   │   │                            # XAIPage, TwinViewerPage, IoTMonitoring, Reports, Patients
│   │   ├── components/              # TumorMeshViewer, SaliencyViewer, LiveTrace,
│   │   │   ├── twin/                # TwinCard, AsymmetryBar, OrientationGizmo
│   │   │   └── ui/                  # GlassCard, Sidebar, TopNav
│   │   ├── hooks/                   # useLiveTelemetry, useMeshes, useUpload, usePatientCleanup
│   │   ├── styles/digitalTwin.css   # Digital Twin design tokens & responsive styles
│   │   ├── store/                   # Zustand stores (patient, upload, result, report)
│   │   └── api/                     # Axios client & domain API modules
│   ├── tests/                       # 5 Node.js test suites (24 tests)
│   └── package.json
├── firmware/
│   └── neurotwin_esp32/             # Optional ESP32 DevKit V1 Arduino firmware + secrets.example.h
├── tools/
│   ├── replay_eeg.py                # PhysioNet EDF / synthetic EEG WebSocket transmitter
│   └── fake_device.py               # Controlled bench signal & vitals simulator
├── docs/
│   ├── DESIGN.md                    # Digital Twin design system & stale-state specification
│   ├── live_telemetry.md            # Hardware pinout, framing protocol, and DSP notes
│   ├── model_dice_test.md           # Held-out N=125 BraTS2021 Dice benchmark
│   ├── xai_eval.md                  # Held-out N=50 3D Grad-CAM quantitative evaluation
│   ├── failure_cases.md             # Root-cause audit of worst-case test failures
│   ├── orientation_check.md         # LPS vs. RAS+ orientation evaluation
│   └── figures/                     # Evaluation plots and Digital Twin UI screenshots
├── start_demo_replay.ps1            # Windows loopback replay demo launcher
└── start_demo_live.ps1              # Windows private-hotspot ESP32 demo launcher
```

---

## Author

**Abdul Rafay** — GitHub: [@Mr-Abdul-Rafay](https://github.com/Mr-Abdul-Rafay)

---

## License

No `LICENSE` file has been specified in this repository yet. Please contact the author via [GitHub](https://github.com/Mr-Abdul-Rafay) regarding reuse or distribution permissions.
