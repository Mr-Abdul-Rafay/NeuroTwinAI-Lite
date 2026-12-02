# 🔬 NeuroTwinAI-Lite — XAI and Volumetric Architecture Audit (`docs/xai_audit.md`)

**Date:** 2026-10-12  
**Auditor:** NeuroTwinAI-Lite System Engineer  
**Scope:** Pipeline audit from MRI upload, preprocessing, 3D inference, XAI attribution, to frontend display.

---

## 1. Executive Summary & Root Cause Analysis

The comprehensive forensic audit revealed six core structural and display bugs in the legacy pipeline:

1. **Jumbled Anatomical Slicing & Axis Swapping:**  
   In `backend/app/routes/inference.py` (lines 382–392), slice projections along array dimensions were incorrectly assigned:
   * Array axis 0 (Sagittal, Left-Right) was projected and labeled as **"Axial"** (`mri_vol[axial_idx, :, :]`), causing a lateral (side) brain profile to appear under the Axial view header.
   * Array axis 1 (Coronal, Posterior-Anterior) was projected as **"Sagittal"** (`mri_vol[:, sagittal_idx, :]`).
   * Array axis 2 (Axial, Inferior-Superior) was projected as **"Coronal"** (`mri_vol[:, :, coronal_idx]`).
   * The slice rendering also had inconsistent vertical flipping and orientation conventions between the 2D viewer and 3D space.

2. **Absence of Canonical RAS Reorientation:**  
   Uploaded NIfTI images were loaded via `nib.load()` without calling `nib.as_closest_canonical(img)` to standardize orientation into the Right-Anterior-Superior (RAS+) reference frame. Varying clinical orientations (LAS, LPI, PIR) caused inconsistent array indexing.

3. **Voxel Spacing & Tumor Volume Calculation Flaw:**  
   In `backend/app/services/model_service.py` (lines 117–118 & 208–212), voxel volume was assumed to be `1.0 mm³` (`VOXEL_VOL_MM3 = 1.0`), or taken directly from the unresized NIfTI header zooms. When volumes were resized from original shape $(D_{\text{orig}}, H_{\text{orig}}, W_{\text{orig}})$ to target shape $(128, 128, 128)$, the physical voxel spacing was not scaled by the zoom factor:
   $$\Delta s_i = \frac{s_{\text{orig}, i} \times N_{\text{orig}, i}}{128}$$
   $$V_{\text{voxel}} = \Delta s_0 \times \Delta s_1 \times \Delta s_2 \quad (\text{mm}^3)$$
   As a result, a count of 8,165 voxels was blindly divided by 1,000 to display $8.165\text{ cm}^3$, treating every voxel as exactly $1\text{ mm}^3$.

4. **Useless Perturbation Saliency & Artificial 8x8 Grid:**  
   `_perturbation_saliency` in `backend/app/services/xai_service.py` (lines 148–150) generated random $8 \times 8 \times 8$ noise masks, repeated them by 16 along each dimension, multiplied them by the MRI volume, and ran 10 forward passes. This produced an uninformative, pixelated 8x8 block grid with red saturation almost everywhere.

5. **Softmax-Saturated Grad-CAM & Slab Artifacts:**  
   `gradcam3d.py` backpropagated through `model.output` which has a **softmax activation** on layer `conv3d_75`. Softmax gradients saturate towards zero for confident predictions. Furthermore, previous slab chunking caused normalization banding, and the loss was computed as a global mean over all 2,097,152 voxels rather than targeting predicted tumor voxels.

6. **Hardcoded Clinical Diagnoses & Unmeasured Performance Claims:**  
   The natural language explanation generator in `xai_service.py` hard-coded diagnoses including "Glioblastoma Multiforme (GBM) Grade IV", "biopsy recommendations", "correlating with active vascularization", and hard-coded `"heatmap_mean": 0.12`. The model is purely a volumetric segmentation network and cannot determine histologic grade or tumor subtype. Memory claims such as "peak RAM under 40 MB" were undocumented rather than measured.

---

## 2. Model Architecture & Layer Audit

Model: `backend/models/best_model_float32.h5`  
Total Layers: **77** | Total Parameters: **5,651,716** (Float32, CPU-optimized)

### Final 5 Layers
| Layer Name | Class Type | Output Shape | Activation |
|:---|:---|:---|:---|
| `dropout_35` | `Dropout` | `(None, 128, 128, 128, 16)` | N/A |
| `conv3d_74` | `Conv3D` | `(None, 128, 128, 128, 16)` | `linear` |
| `batch_normalization_71` | `BatchNormalization` | `(None, 128, 128, 128, 16)` | N/A |
| `re_lu_71` | `ReLU` | `(None, 128, 128, 128, 16)` | N/A |
| `conv3d_75` | `Conv3D` | `(None, 128, 128, 128, 4)` | `softmax` |

*Finding:* The terminal layer `conv3d_75` is a Conv3D layer with `kernel_size=(1, 1, 1)`, 4 filters, and built-in `softmax` activation. To compute un-saturated gradients, a pre-softmax logits sub-model must be constructed by cloning `conv3d_75` with `activation=None` and loading its weights, operating directly on `re_lu_71`.

---

## 3. Decoder Layer Evaluation & Target Layer Selection

Target layer selection was evaluated across $N=20$ held-out cases from `val_patients.npy` (0 overlap with training data):

| Candidate Layer | Stage / Resolution | Channels | Pointing Game (GT WT) | Mean Mass in GT Tumor | Brain Enrichment |
|:---|:---|:---|:---|:---|:---|
| `conv3d_70` | Level 2 ($32^3$) | 64 | 90.0% | 38.5% | 10.07x |
| **`conv3d_72`** | **Level 3 ($64^3$)** | **32** | **100.0%** | **53.7%** | **13.80x** |
| `conv3d_74` | Level 4 ($128^3$) | 16 | 100.0% | 25.4% | 5.15x |

### Target Layer Decision:
**`conv3d_72`** was selected as the optimal target layer:
1. It achieved 100.0% pointing game accuracy vs Ground Truth WT, with 13.80x tumor enrichment and gradient stability across the validation cohort.
2. Its receptive field captures both high-level semantic tumor context and spatial localization at $64^3$ resolution.
3. Execution time averages ~11.85 seconds on standard CPU. Real host memory usage reaches ~4.71 GB peak RSS during graph backpropagation (requires >= 8 GB RAM).

Config constant defined: `GRADCAM_TARGET_LAYER = "conv3d_72"`.

---

## 4. Origin of Display Artifacts

* **Source of Pink Photographic Image:**  
  Found in `frontend/src/components/Brain3D.jsx` (lines 190–205). The `DecorativeBrainFallback` component rendered an HTML `div` with `backgroundImage: url(${brainGraphic})` where `brainGraphic` is a static stock medical illustration (`assets/brain_graphic.jpg`). If an upload failed or was missing meshes, this pink graphic was rendered instead of the true MRI.
* **Coronal/Sagittal Thumbnail Blankness:**  
  Because `axial_sums`, `sagittal_sums`, and `coronal_sums` swapped axes, slices extracted for Sagittal and Coronal were pointing to near-boundary empty axial/coronal indices (e.g. slice 0 or 127) rather than the tumor center.
