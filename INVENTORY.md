# 📋 NeuroTwinAI-Lite — Full Forensic Inventory (INVENTORY.md)

**Generated:** 2026-09-28 (Phase 1 Audit Pass)  
**Branch:** `fix/audit-phase-1`  
**Repository:** `c:/Users/HOME/Desktop/Fyp_NeuroTwinAI-Lite`  

---

## 📁 1. Repository File Tree

```
NeuroTwinAI-Lite/
├── .gitignore
├── INVENTORY.md
├── README.md
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── auth.py
│   │   ├── database.py
│   │   ├── db.json
│   │   ├── db_test.json
│   │   ├── main.py
│   │   ├── test_api.py
│   │   ├── routes/
│   │   │   ├── __init__.py
│   │   │   ├── inference.py
│   │   │   ├── patients.py
│   │   │   ├── reports.py
│   │   │   ├── upload.py
│   │   │   └── viz.py
│   │   └── services/
│   │       ├── __init__.py
│   │       ├── model_service.py
│   │       └── xai_service.py
│   ├── clear_all_uploads.py
│   ├── convert_model_to_float32.py
│   ├── convert_to_float32.py
│   ├── data/ (UP-*_mri.npy, UP-*_mask.npy sample volumes)
│   ├── models/
│   │   ├── best_model.h5 (68.14 MB)
│   │   └── best_model_float32.h5 (22.84 MB)
│   └── requirements.txt
└── frontend/
    ├── eslint.config.js
    ├── index.html
    ├── package.json
    ├── package-lock.json
    ├── vite.config.js
    └── src/
        ├── App.css
        ├── App.jsx
        ├── index.css
        ├── main.jsx
        ├── api/
        │   ├── client.js
        │   ├── health.js
        │   ├── patients.js
        │   ├── reports.js
        │   └── upload.js
        ├── assets/
        │   ├── brain_graphic.jpg
        │   ├── hero.png
        │   └── login_design_ss.png
        ├── components/
        │   ├── ActivityRow.jsx
        │   ├── AddPatientModal.jsx
        │   ├── AppShell.jsx
        │   ├── Brain3D.jsx
        │   ├── BrainVisual.jsx
        │   ├── DeletePatientDialog.jsx
        │   ├── ErrorBoundary.jsx
        │   ├── GradCAMViewer.jsx
        │   ├── MRISliceViewer.jsx
        │   ├── NeuralBackground.jsx
        │   ├── PatientCard.jsx
        │   ├── PrintReport.jsx
        │   └── ui/
        │       ├── GlassCard.jsx
        │       ├── LoadingSpinner.jsx
        │       ├── Sidebar.jsx
        │       ├── StatsCard.jsx
        │       └── StatusBadge.jsx
        ├── context/
        │   └── PatientContext.jsx
        ├── hooks/
        │   ├── usePatientCleanup.js
        │   ├── useSliceData.js
        │   └── useUpload.js
        ├── lib/
        │   └── mockData.js
        ├── pages/
        │   ├── AIResultsPage.jsx
        │   ├── DashboardPage.jsx
        │   ├── IoTMonitoringPage.jsx
        │   ├── LoginPage.jsx
        │   ├── MRIUploadPage.jsx
        │   ├── PatientDirectoryPage.jsx
        │   ├── RegisterPage.jsx
        │   ├── ReportsPage.jsx
        │   ├── TwinViewerPage.jsx
        │   ├── UploadHistoryPage.jsx
        │   └── XAIPage.jsx
        └── store/
            ├── patientStore.js
            ├── reportStore.js
            ├── resultStore.js
            └── uploadStore.js
```

---

## 🔄 2. XAI Call Graph

```mermaid
sequenceDiagram
    autonumber
    participant UI as XAIPage.jsx / GradCAMViewer.jsx
    participant API as inference.py (POST /api/inference/xai/gradcam/{upload_id})
    participant SVC as xai_service.py (generate_gradcam_volume)
    participant MDL as model_service.py (get_model -> best_model_float32.h5)

    UI->>API: POST /api/inference/xai/gradcam/{upload_id}
    API->>SVC: Check get_cached_xai(upload_id)
    alt Cache Hit
        SVC-->>API: Return cached XAI dict
    else Cache Miss
        API->>API: Acquire _xai_semaphore (max 1 concurrent CPU job)
        API->>SVC: run_in_threadpool(generate_gradcam_volume, upload_id)
        SVC->>MDL: load_mri_and_mask(upload_id)
        SVC->>MDL: get_model() -> load best_model_float32.h5
        SVC->>SVC: XAIService.generate_gradcam(model, mri_input, target_class=3, steps=10)
        Note over SVC: Executes Perturbation-Based Masking Saliency (Forward Passes Only, No Gradients!)
        SVC->>SVC: _encode_figure_to_b64() slice PNGs & generate_explanations()
        SVC->>SVC: set_cached_xai(upload_id, result)
        SVC-->>API: Return complete XAI JSON payload
    end
    API-->>UI: Return HTTP 200 { status: "success", xai_heatmap_data, xai_explanation, ... }
```

---

## 🧩 3. Frontend Component Graph

```mermaid
graph TD
    App[App.jsx] --> Dashboard[DashboardPage.jsx]
    App --> TwinViewer[TwinViewerPage.jsx]
    App --> AIResults[AIResultsPage.jsx]
    App --> MRIUpload[MRIUploadPage.jsx]
    App --> XAI[XAIPage.jsx]
    App --> PatientDir[PatientDirectoryPage.jsx]
    App --> Reports[ReportsPage.jsx]

    TwinViewer --> Brain3D[Brain3D.jsx]
    TwinViewer --> UploadStore[store/uploadStore.js]

    AIResults --> MRISliceViewer[MRISliceViewer.jsx]
    AIResults --> UploadStore

    XAI --> GradCAMViewer[GradCAMViewer.jsx]
    XAI --> UploadStore
    XAI --> APIClient[api/client.js -> POST /api/inference/xai/gradcam/{upload_id}]
```

---

## 🧠 4. Layer Names & Architecture Summary (`best_model_float32.h5`)

Total Parameters: **5,651,716** (21.56 MB)  
Trainable Parameters: **5,648,772** (21.55 MB)  
Non-trainable Parameters: **2,944** (11.50 KB)  

| # | Layer Name | Layer Type | Output / Filter Shape | Kernel / Pool Size | Rate |
|---|---|---|---|---|---|
| 0 | `input_layer_3` | InputLayer | `(None, 128, 128, 128, 3)` | — | — |
| 1 | `conv3d_57` | Conv3D | `(None, 128, 128, 128, 16)` | `3x3x3` | — |
| 2 | `batch_normalization_54` | BatchNormalization | `(None, 128, 128, 128, 16)` | — | — |
| 3 | `re_lu_54` | ReLU | `(None, 128, 128, 128, 16)` | — | — |
| 4 | `dropout_27` | Dropout | `(None, 128, 128, 128, 16)` | — | 0.1 |
| 5 | `conv3d_58` | Conv3D | `(None, 128, 128, 128, 16)` | `3x3x3` | — |
| 6 | `batch_normalization_55` | BatchNormalization | `(None, 128, 128, 128, 16)` | — | — |
| 7 | `re_lu_55` | ReLU | `(None, 128, 128, 128, 16)` | — | — |
| 8 | `max_pooling3d_12` | MaxPooling3D | `(None, 64, 64, 64, 16)` | `2x2x2` | — |
| 9 | `conv3d_59` | Conv3D | `(None, 64, 64, 64, 32)` | `3x3x3` | — |
| 10 | `batch_normalization_56` | BatchNormalization | `(None, 64, 64, 64, 32)` | — | — |
| 11 | `re_lu_56` | ReLU | `(None, 64, 64, 64, 32)` | — | — |
| 12 | `dropout_28` | Dropout | `(None, 64, 64, 64, 32)` | — | 0.1 |
| 13 | `conv3d_60` | Conv3D | `(None, 64, 64, 64, 32)` | `3x3x3` | — |
| 14 | `batch_normalization_57` | BatchNormalization | `(None, 64, 64, 64, 32)` | — | — |
| 15 | `re_lu_57` | ReLU | `(None, 64, 64, 64, 32)` | — | — |
| 16 | `max_pooling3d_13` | MaxPooling3D | `(None, 32, 32, 32, 32)` | `2x2x2` | — |
| 17 | `conv3d_61` | Conv3D | `(None, 32, 32, 32, 64)` | `3x3x3` | — |
| 18 | `batch_normalization_58` | BatchNormalization | `(None, 32, 32, 32, 64)` | — | — |
| 19 | `re_lu_58` | ReLU | `(None, 32, 32, 32, 64)` | — | — |
| 20 | `dropout_29` | Dropout | `(None, 32, 32, 32, 64)` | — | 0.2 |
| 21 | `conv3d_62` | Conv3D | `(None, 32, 32, 32, 64)` | `3x3x3` | — |
| 22 | `batch_normalization_59` | BatchNormalization | `(None, 32, 32, 32, 64)` | — | — |
| 23 | `re_lu_59` | ReLU | `(None, 32, 32, 32, 64)` | — | — |
| 24 | `max_pooling3d_14` | MaxPooling3D | `(None, 16, 16, 16, 64)` | `2x2x2` | — |
| 25 | `conv3d_63` | Conv3D | `(None, 16, 16, 16, 128)` | `3x3x3` | — |
| 26 | `batch_normalization_60` | BatchNormalization | `(None, 16, 16, 16, 128)` | — | — |
| 27 | `re_lu_60` | ReLU | `(None, 16, 16, 16, 128)` | — | — |
| 28 | `dropout_30` | Dropout | `(None, 16, 16, 16, 128)` | — | 0.2 |
| 29 | `conv3d_64` | Conv3D | `(None, 16, 16, 16, 128)` | `3x3x3` | — |
| 30 | `batch_normalization_61` | BatchNormalization | `(None, 16, 16, 16, 128)` | — | — |
| 31 | `re_lu_61` | ReLU | `(None, 16, 16, 16, 128)` | — | — |
| 32 | `max_pooling3d_15` | MaxPooling3D | `(None, 8, 8, 8, 128)` | `2x2x2` | — |
| 33 | `conv3d_65` | Conv3D | `(None, 8, 8, 8, 256)` | `3x3x3` | — |
| 34 | `batch_normalization_62` | BatchNormalization | `(None, 8, 8, 8, 256)` | — | — |
| 35 | `re_lu_62` | ReLU | `(None, 8, 8, 8, 256)` | — | — |
| 36 | `dropout_31` | Dropout | `(None, 8, 8, 8, 256)` | — | 0.3 |
| 37 | `conv3d_66` | Conv3D | `(None, 8, 8, 8, 256)` | `3x3x3` | — |
| 38 | `batch_normalization_63` | BatchNormalization | `(None, 8, 8, 8, 256)` | — | — |
| 39 | `re_lu_63` | ReLU | `(None, 8, 8, 8, 256)` | — | — |
| 40 | `conv3d_transpose_12` | Conv3DTranspose | `(None, 16, 16, 16, 128)` | `2x2x2` | — |
| 41 | `concatenate_12` | Concatenate | `(None, 16, 16, 16, 256)` | — | — |
| 42 | `conv3d_67` | Conv3D | `(None, 16, 16, 16, 128)` | `3x3x3` | — |
| 43 | `batch_normalization_64` | BatchNormalization | `(None, 16, 16, 16, 128)` | — | — |
| 44 | `re_lu_64` | ReLU | `(None, 16, 16, 16, 128)` | — | — |
| 45 | `dropout_32` | Dropout | `(None, 16, 16, 16, 128)` | — | 0.2 |
| 46 | `conv3d_68` | Conv3D | `(None, 16, 16, 16, 128)` | `3x3x3` | — |
| 47 | `batch_normalization_65` | BatchNormalization | `(None, 16, 16, 16, 128)` | — | — |
| 48 | `re_lu_65` | ReLU | `(None, 16, 16, 16, 128)` | — | — |
| 49 | `conv3d_transpose_13` | Conv3DTranspose | `(None, 32, 32, 32, 64)` | `2x2x2` | — |
| 50 | `concatenate_13` | Concatenate | `(None, 32, 32, 32, 128)` | — | — |
| 51 | `conv3d_69` | Conv3D | `(None, 32, 32, 32, 64)` | `3x3x3` | — |
| 52 | `batch_normalization_66` | BatchNormalization | `(None, 32, 32, 32, 64)` | — | — |
| 53 | `re_lu_66` | ReLU | `(None, 32, 32, 32, 64)` | — | — |
| 54 | `dropout_33` | Dropout | `(None, 32, 32, 32, 64)` | — | 0.2 |
| 55 | `conv3d_70` | Conv3D | `(None, 32, 32, 32, 64)` | `3x3x3` | — |
| 56 | `batch_normalization_67` | BatchNormalization | `(None, 32, 32, 32, 64)` | — | — |
| 57 | `re_lu_67` | ReLU | `(None, 32, 32, 32, 64)` | — | — |
| 58 | `conv3d_transpose_14` | Conv3DTranspose | `(None, 64, 64, 64, 32)` | `2x2x2` | — |
| 59 | `concatenate_14` | Concatenate | `(None, 64, 64, 64, 64)` | — | — |
| 60 | `conv3d_71` | Conv3D | `(None, 64, 64, 64, 32)` | `3x3x3` | — |
| 61 | `batch_normalization_68` | BatchNormalization | `(None, 64, 64, 64, 32)` | — | — |
| 62 | `re_lu_68` | ReLU | `(None, 64, 64, 64, 32)` | — | — |
| 63 | `dropout_34` | Dropout | `(None, 64, 64, 64, 32)` | — | 0.1 |
| 64 | `conv3d_72` | Conv3D | `(None, 64, 64, 64, 32)` | `3x3x3` | — |
| 65 | `batch_normalization_69` | BatchNormalization | `(None, 64, 64, 64, 32)` | — | — |
| 66 | `re_lu_69` | ReLU | `(None, 64, 64, 64, 32)` | — | — |
| 67 | `conv3d_transpose_15` | Conv3DTranspose | `(None, 128, 128, 128, 16)` | `2x2x2` | — |
| 68 | `concatenate_15` | Concatenate | `(None, 128, 128, 128, 32)` | — | — |
| 69 | `conv3d_73` | Conv3D | `(None, 128, 128, 128, 16)` | `3x3x3` | — |
| 70 | `batch_normalization_70` | BatchNormalization | `(None, 128, 128, 128, 16)` | — | — |
| 71 | `re_lu_70` | ReLU | `(None, 128, 128, 128, 16)` | — | — |
| 72 | `dropout_35` | Dropout | `(None, 128, 128, 128, 16)` | — | 0.1 |
| 73 | `conv3d_74` | Conv3D (Target Layer for Grad-CAM3D) | `(None, 128, 128, 128, 16)` | `3x3x3` | — |
| 74 | `batch_normalization_71` | BatchNormalization | `(None, 128, 128, 128, 16)` | — | — |
| 75 | `re_lu_71` | ReLU | `(None, 128, 128, 128, 16)` | — | — |
| 76 | `conv3d_75` | Conv3D (Output Voxel Classification) | `(None, 128, 128, 128, 4)` | `1x1x1` | — |

---

## 🚨 5. Places "Grad-CAM" Is Used Incorrectly

1. `backend/app/services/xai_service.py` L72-L77:
   Method named `generate_gradcam`, but docstring explicitly states `"PERTURBATION-BASED METHOD - NO GRADIENTS!"` and executes forward perturbation passes rather than computing gradients.
2. `backend/app/routes/inference.py` L260:
   Endpoint route `@router.post("/xai/gradcam/{upload_id}")` returns perturbation-based saliency.
3. `backend/app/routes/viz.py` L318:
   Endpoint `@router.post("/gradcam/{patient_id}")` returns perturbation-based saliency.
4. `frontend/src/components/GradCAMViewer.jsx`:
   Component named `GradCAMViewer` rendering perturbation saliency maps.
5. `frontend/src/pages/XAIPage.jsx`:
   Page titles and headings use "Grad-CAM" while displaying perturbation-saliency results.

---

## 🔁 6. Duplicate Implementations

1. **Float32 Model Converter Script:**  
   - `backend/convert_to_float32.py`
   - `backend/convert_model_to_float32.py`
2. **XAI Routes:**  
   - Primary: `backend/app/routes/inference.py` (`/xai/gradcam/{upload_id}`)
   - Legacy: `backend/app/routes/viz.py` (`/gradcam/{patient_id}`)

---

## ⚰️ 7. Dead / Orphan Files

1. `backend/convert_model_to_float32.py` (redundant duplicate)
2. `backend/app/db_test.json` (untracked test database output)
