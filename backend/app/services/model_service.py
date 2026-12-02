"""
model_service.py
----------------
Singleton service for loading and running the NeuroTwinAI brain-tumour
segmentation model.  The model is loaded lazily on the first inference
call so that the FastAPI process starts instantly.

Public API
----------
process_mri_bytes(file_bytes)              – single-file (FLAIR only) inference
process_mri_multi(flair, t1ce, t2)         – 3-channel multi-modality inference
run_segmentation_single(file_bytes)        – alias kept for back-compat
run_segmentation_multi(flair, t1ce, t2)    – alias kept for clarity
"""

import logging
import os
from pathlib import Path
from typing import Optional
import numpy as np
import tensorflow as tf

# Force float32 mixed precision policy for CPU inference to prevent MaxPool3D half-precision errors
tf.keras.mixed_precision.set_global_policy('float32')

from app.services.volume_utils import preprocess_raw_modality, preprocess_multimodal_mri, compute_mean_tumor_probability, reorient_to_lps, compute_voxel_spacing_and_volume

logger = logging.getLogger(__name__)

# ── Paths ────────────────────────────────────────────────────────────────────
_SERVICE_DIR = Path(__file__).resolve().parent          # app/services/
_APP_DIR     = _SERVICE_DIR.parent                      # app/
_BACKEND_DIR = _APP_DIR.parent                          # backend/
MODEL_PATH   = _BACKEND_DIR / "models" / "best_model_float32.h5"

# ── Model constants ───────────────────────────────────────────────────────────
TARGET_SHAPE  = (128, 128, 128)   # spatial dims the model expects
NUM_CLASSES   = 4                 # 0=Background, 1=Necrotic, 2=Edema, 3=Enhancing
VOXEL_VOL_MM3 = 1.0              # default: assume 1 mm³ per voxel

# ── Lazy singleton ────────────────────────────────────────────────────────────
_model = None


def debug_model_dtype(model):
    """Print model layer dtypes for debugging"""
    logger.info("Model dtype debug:")
    logger.info("   Model dtype policy: %s", getattr(model, 'dtype_policy', 'unknown'))
    for i, layer in enumerate(model.layers[:10]):
        dtype = layer.dtype if hasattr(layer, 'dtype') else 'unknown'
        compute_dtype = layer.compute_dtype if hasattr(layer, 'compute_dtype') else 'unknown'
        logger.info("   Layer %d: %s -> dtype: %s, compute_dtype: %s", i, layer.name, dtype, compute_dtype)


def get_model():
    """
    Return the loaded Keras model, loading it on first call (lazy singleton).

    Returns
    -------
    keras.Model

    Raises
    ------
    FileNotFoundError  if best_model.h5 is not at the expected path.
    RuntimeError       if TensorFlow fails to load the model.
    """
    global _model
    if _model is None:
        if not MODEL_PATH.exists():
            raise FileNotFoundError(
                f"Model file not found at: {MODEL_PATH}\n"
                "Please ensure best_model.h5 is placed in backend/models/"
            )
        try:
            import tensorflow as tf  # type: ignore
            # Force float32 policy
            tf.keras.mixed_precision.set_global_policy('float32')
            
            logger.info("Loading model from %s …", MODEL_PATH)
            _model = tf.keras.models.load_model(str(MODEL_PATH), compile=False)
            
            # Debug model layers
            debug_model_dtype(_model)
            
            logger.info("Model loaded. Input shape: %s", _model.input_shape)
        except Exception as exc:
            logger.exception("Failed to load model")
            raise RuntimeError(f"Model loading failed: {exc}") from exc
    return _model


# ── NIfTI loading helpers ─────────────────────────────────────────────────────

from app.services.volume_utils import (
    reorient_to_lps,
    compute_voxel_spacing_and_volume,
    compute_mean_tumor_probability,
)

def _load_nifti_bytes(file_bytes: bytes, suffix: str = ".nii.gz") -> tuple[np.ndarray, dict]:
    """
    Write raw bytes to a temp file, load with nibabel, convert to LPS training frame
    explicitly using nibabel orientation tools, compute physical voxel spacing and volume
    for target shape (128^3), return (data, meta).

    Parameters
    ----------
    file_bytes : bytes   Raw .nii / .nii.gz content.
    suffix     : str     Extension hint for temp file (default .nii.gz).

    Returns
    -------
    data : np.ndarray  float32, shape (D, H, W)
    meta : dict        orig_shape, orig_spacing, spacing_mm, voxel_vol_mm3, affine
    """
    import tempfile
    import nibabel as nib  # type: ignore

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(file_bytes)
        tmp_path = tmp.name

    try:
        img = nib.load(tmp_path)
        img, lps_data, lps_affine = reorient_to_lps(img)
        data = lps_data
        orig_shape = tuple(int(s) for s in data.shape[:3])
        zooms = tuple(float(z) if z > 0 else 1.0 for z in img.header.get_zooms()[:3])
        spacing_mm, voxel_vol_mm3 = compute_voxel_spacing_and_volume(orig_shape, zooms, TARGET_SHAPE)
        affine = lps_affine.tolist() if lps_affine is not None else None

        meta = {
            "orig_shape": list(orig_shape),
            "orig_spacing": list(zooms),
            "spacing_mm": list(spacing_mm),
            "voxel_vol_mm3": float(voxel_vol_mm3),
            "affine": affine,
        }
    finally:
        os.unlink(tmp_path)

    # Take first volume if 4-D (e.g. fMRI series)
    if data.ndim == 4:
        data = data[..., 0]

    return data, meta


def _normalize(volume: np.ndarray) -> np.ndarray:
    """Delegate to canonical preprocessing module."""
    return preprocess_raw_modality(volume, TARGET_SHAPE)


def _resize_volume(volume: np.ndarray, target: tuple) -> np.ndarray:
    from scipy.ndimage import zoom  # type: ignore
    factors = tuple(t / s for t, s in zip(target, volume.shape))
    return zoom(volume, factors, order=1).astype(np.float32)


def _to_target_shape(volume: np.ndarray) -> np.ndarray:
    if volume.shape[:3] != TARGET_SHAPE:
        volume = _resize_volume(volume, TARGET_SHAPE)
    return volume


# ── Shared inference engine ───────────────────────────────────────────────────

def _run_inference(tensor: np.ndarray, meta: Optional[dict] = None) -> dict:
    """
    Run model.predict on *tensor* and return tumour metrics dict.

    Parameters
    ----------
    tensor : np.ndarray  shape (1, 128, 128, 128, C)   float32
    meta   : dict, optional  Metadata containing voxel_vol_mm3, spacing_mm, etc.

    Returns
    -------
    dict  with tumor_detected, volumes, confidence, mask_shape, mask(ndarray).
    """
    model = get_model()
    voxel_vol_mm3 = float(meta.get("voxel_vol_mm3", 1.0)) if meta else 1.0
    spacing_mm = list(meta.get("spacing_mm", [1.0, 1.0, 1.0])) if meta else [1.0, 1.0, 1.0]

    logger.info("Running inference on tensor shape %s (voxel_vol=%.4f mm³) …", tensor.shape, voxel_vol_mm3)
    raw_output = model.predict(tensor, verbose=0)   # (1, 128, 128, 128, 4)

    probs = raw_output[0]                                    # (128, 128, 128, 4)
    mask  = np.argmax(probs, axis=-1).astype(np.uint8)       # (128, 128, 128)

    # Per-class voxel counts
    necrotic_vox  = int(np.sum(mask == 1))
    edema_vox     = int(np.sum(mask == 2))
    enhancing_vox = int(np.sum(mask == 3))
    tumour_vox    = necrotic_vox + edema_vox + enhancing_vox
    tumour_detected = tumour_vox > 0

    necrotic_vol_mm3  = round(necrotic_vox  * voxel_vol_mm3, 2)
    edema_vol_mm3     = round(edema_vox     * voxel_vol_mm3, 2)
    enhancing_vol_mm3 = round(enhancing_vox * voxel_vol_mm3, 2)
    tumour_vol_mm3    = necrotic_vol_mm3 + edema_vol_mm3 + enhancing_vol_mm3
    tumour_vol_cm3    = round(tumour_vol_mm3 / 1000.0, 3)

    mean_prob = compute_mean_tumor_probability(probs, mask)

    logger.info(
        "Segmentation complete — detected=%s vol=%.3f cm³ mean_prob=%.4f",
        tumour_detected, tumour_vol_cm3, mean_prob,
    )

    result = {
        "tumor_detected":       tumour_detected,
        "tumor_volume_cm3":     tumour_vol_cm3,
        "tumor_volume_mm3":     tumour_vol_mm3,
        "confidence":           mean_prob,
        "mean_tumor_probability": mean_prob,
        "necrotic_volume_mm3":  necrotic_vol_mm3,
        "edema_volume_mm3":     edema_vol_mm3,
        "enhancing_volume_mm3": enhancing_vol_mm3,
        "voxel_vol_mm3":        voxel_vol_mm3,
        "spacing_mm":           spacing_mm,
        "mask_shape":           list(mask.shape),
        "mask":                 mask,
        "mri_vol":              tensor[0] if tensor.shape[-1] > 1 else tensor[0, ..., 0],
    }
    if meta:
        result["meta"] = {
            "orig_shape": meta.get("orig_shape"),
            "orig_spacing": meta.get("orig_spacing"),
            "spacing_mm": spacing_mm,
            "voxel_vol_mm3": voxel_vol_mm3,
            "affine": meta.get("affine"),
        }
    return result



# ── Single-modality pipeline ──────────────────────────────────────────────────

def preprocess_nifti(file_bytes: bytes) -> tuple[np.ndarray, dict]:
    """
    Load a NIfTI from raw bytes, normalise, resize, add batch/channel dims.

    Returns
    -------
    tensor : np.ndarray  shape (1, 128, 128, 128, 1)  float32
    meta   : dict        voxel_vol_mm3, original_shape
    """
    data, meta = _load_nifti_bytes(file_bytes)
    data = _normalize(data)
    data = _to_target_shape(data)
    tensor = data[np.newaxis, ..., np.newaxis].astype(np.float32)
    return tensor, meta


def run_segmentation(tensor: np.ndarray, meta: dict) -> dict:
    """Run inference on a single-channel (1, 128, 128, 128, 1) tensor."""
    return _run_inference(tensor, meta.get("voxel_vol_mm3", 1.0))


def process_mri_bytes(file_bytes: bytes) -> dict:
    """
    End-to-end helper: single NIfTI bytes → segmentation results dict.
    Kept as the primary single-file entry point (FLAIR channel replicated to 3).
    """
    data, meta = _load_nifti_bytes(file_bytes)
    data = _normalize(data)
    data = _to_target_shape(data)

    # The trained model may expect 1-channel OR 3-channel input.
    # Detect dynamically from the model's input spec.
    model = get_model()
    model_channels = model.input_shape[-1]   # last dim of (batch, D, H, W, C)

    if model_channels == 1:
        tensor = data[np.newaxis, ..., np.newaxis].astype(np.float32)
    else:
        # Replicate single FLAIR channel to match expected number of channels
        tensor = np.stack([data] * model_channels, axis=-1)[np.newaxis].astype(np.float32)

    return _run_inference(tensor, meta)


# ── Back-compat alias ─────────────────────────────────────────────────────────
run_segmentation_single = process_mri_bytes


# ── Multi-modality pipeline ───────────────────────────────────────────────────

def process_mri_multi(
    flair_bytes: bytes,
    t1ce_bytes: Optional[bytes] = None,
    t2_bytes:   Optional[bytes] = None,
) -> dict:
    """
    Run segmentation using up to 3 MRI modalities (FLAIR, T1ce, T2).

    Each modality is:
        1. Loaded from raw NIfTI bytes
        2. Reoriented to canonical RAS+
        3. Z-score normalised (brain voxels only)
        4. Resized to TARGET_SHAPE (128×128×128)

    The three volumes are then stacked along the channel axis:
        shape (1, 128, 128, 128, 3)
    """
    # ── Load & preprocess FLAIR (always present) ──────────────────────────────
    flair, meta = _load_nifti_bytes(flair_bytes)
    flair = _normalize(flair)
    flair = _to_target_shape(flair)          # (128, 128, 128) float32

    # ── Load & preprocess T1ce ────────────────────────────────────────────────
    if t1ce_bytes:
        t1ce, _ = _load_nifti_bytes(t1ce_bytes)
        t1ce = _normalize(t1ce)
        t1ce = _to_target_shape(t1ce)
    else:
        logger.warning("T1ce not provided — replicating FLAIR channel.")
        t1ce = flair.copy()

    # ── Load & preprocess T2 ──────────────────────────────────────────────────
    if t2_bytes:
        t2, _ = _load_nifti_bytes(t2_bytes)
        t2 = _normalize(t2)
        t2 = _to_target_shape(t2)
    else:
        logger.warning("T2 not provided — replicating FLAIR channel.")
        t2 = flair.copy()

    # ── Detect model channel count and build tensor ───────────────────────────
    model = get_model()
    model_channels = model.input_shape[-1]

    if model_channels == 1:
        # 1-channel model: use only FLAIR
        logger.info("1-channel model detected — using FLAIR channel only.")
        tensor = flair[np.newaxis, ..., np.newaxis].astype(np.float32)
    elif model_channels == 3:
        # 3-channel model: stack FLAIR, T1ce, T2
        logger.info("3-channel model detected — stacking FLAIR + T1ce + T2.")
        tensor = np.stack([flair, t1ce, t2], axis=-1)[np.newaxis].astype(np.float32)
    else:
        # Generic fallback: replicate flair to fill all channels
        logger.warning("Unexpected channel count %d — replicating FLAIR.", model_channels)
        tensor = np.stack([flair] * model_channels, axis=-1)[np.newaxis].astype(np.float32)

    logger.info("Multi-modal tensor shape: %s", tensor.shape)
    return _run_inference(tensor, meta)


# Back-compat alias
run_segmentation_multi = process_mri_multi

_DATA_DIR = _BACKEND_DIR / "data"

def save_mri_and_mask(upload_id: str, mri_vol: np.ndarray, mask_vol: np.ndarray):
    os.makedirs(_DATA_DIR, exist_ok=True)
    np.save(str(_DATA_DIR / f"{upload_id}_mri.npy"), mri_vol)
    np.save(str(_DATA_DIR / f"{upload_id}_mask.npy"), mask_vol)


def load_mri_and_mask(upload_id: str) -> tuple[np.ndarray | None, np.ndarray | None]:
    mri_path = _DATA_DIR / f"{upload_id}_mri.npy"
    mask_path = _DATA_DIR / f"{upload_id}_mask.npy"
    if mri_path.exists() and mask_path.exists():
        try:
            return np.load(str(mri_path)), np.load(str(mask_path))
        except Exception:
            return None, None
    return None, None

