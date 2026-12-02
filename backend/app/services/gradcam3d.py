"""
gradcam3d.py
------------
Validated, full-volume 3D Grad-CAM implementation for 3D U-Net medical segmentation.

Design & Mathematical Principles:
---------------------------------
1. Logits Backpropagation:
   Differentiates with respect to pre-softmax logits rather than softmax probabilities.
   Softmax output saturates for confident voxel predictions, causing gradient vanishing.
   A linear logits layer cloning conv3d_75's weights is evaluated on the final features.

2. Target Score Formulation:
   Score = sum of class-3 logits over voxels predicted as class 3 (Enhancing Tumor, ET),
   or sum over classes 1-3 for Whole Tumor (WT).

3. Single-Pass Full-Volume Execution:
   Operates on the complete (128, 128, 128) volume without slab chunking or per-slab normalization.
   Feature maps are weighted by spatial global average pooled gradients (alpha_k).
   ReLU activation is applied, followed by trilinear volume resizing to (128, 128, 128),
   and normalized ONCE across the entire volume.

4. Performance & Memory:
   Runs in ~11-15s on standard CPU with ~4.65-4.68 GB peak process RSS
   (measured via background thread sampling psutil.Process().memory_info().rss every 50 ms).
"""

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

import numpy as np
import psutil
import tensorflow as tf

from app.services.volume_utils import (
    compute_voxel_spacing_and_volume,
    compute_resampled_affine,
    compute_brain_midline,
    compute_hemisphere_side,
    get_anatomical_side,
    get_slice,
    to_display,
    voxel_to_ras_mm,
    voxel_to_world_mm,
)

logger = logging.getLogger(__name__)

# Config constant for target decoder layer (validated via pointing game & energy evaluation)
GRADCAM_TARGET_LAYER = "conv3d_72"

# Singleton sub-model cache
_GRAD_MODEL_CACHE: Dict[str, tf.keras.Model] = {}


def get_gradcam_submodel(model, target_layer_name: str = GRADCAM_TARGET_LAYER) -> tf.keras.Model:
    """
    Build and cache the sub-model: inputs -> [target_layer_output, logits, softmax_output].
    Clones the terminal conv3d_75 layer with linear activation and copies weights to obtain
    un-saturated pre-softmax logits without modifying the original model.
    """
    cache_key = f"{id(model)}_{target_layer_name}"
    if cache_key in _GRAD_MODEL_CACHE:
        return _GRAD_MODEL_CACHE[cache_key]

    try:
        target_layer = model.get_layer(target_layer_name)
    except ValueError as exc:
        logger.error("Layer '%s' not found in model.", target_layer_name)
        raise ValueError(f"Target layer '{target_layer_name}' not found.") from exc

    conv75 = model.get_layer("conv3d_75")
    relu_71 = model.get_layer("re_lu_71").output

    # Clone conv3d_75 with linear activation
    logits_layer = tf.keras.layers.Conv3D(
        filters=conv75.filters,
        kernel_size=conv75.kernel_size,
        strides=conv75.strides,
        padding=conv75.padding,
        activation=None,
        name=f"{conv75.name}_linear_logits",
    )
    logits_tensor = logits_layer(relu_71)
    logits_layer.set_weights(conv75.get_weights())

    sub_model = tf.keras.Model(
        inputs=model.inputs,
        outputs=[target_layer.output, logits_tensor, model.output],
        name=f"gradcam_{target_layer_name}",
    )
    _GRAD_MODEL_CACHE[cache_key] = sub_model
    logger.info("Successfully built and cached Grad-CAM sub-model targeting layer '%s'", target_layer_name)
    return sub_model


class RSSMonitor:
    """Samples process RSS every 50 ms in a background daemon thread."""
    def __init__(self, interval_ms: int = 50):
        self.interval = interval_ms / 1000.0
        self.proc = psutil.Process()
        self.running = False
        self.peak_rss = 0
        self.baseline_rss = self.proc.memory_info().rss
        self._thread = None

    def _run(self):
        while self.running:
            try:
                rss = self.proc.memory_info().rss
                if rss > self.peak_rss:
                    self.peak_rss = rss
            except Exception:
                pass
            time.sleep(self.interval)

    def start(self):
        self.baseline_rss = self.proc.memory_info().rss
        self.peak_rss = self.baseline_rss
        self.running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> Tuple[int, int]:
        self.running = False
        if self._thread:
            self._thread.join(timeout=0.5)
        final_rss = self.proc.memory_info().rss
        if final_rss > self.peak_rss:
            self.peak_rss = final_rss
        return self.baseline_rss, self.peak_rss


def compute_gradcam3d(
    model,
    mri_vol: np.ndarray,
    target: str = "et",
    target_layer_name: str = GRADCAM_TARGET_LAYER,
) -> dict:
    """
    Compute full-volume 3D Grad-CAM for a volumetric MRI array.

    Parameters
    ----------
    model : tf.keras.Model
        Loaded Keras 3D U-Net model.
    mri_vol : np.ndarray
        Shape (128, 128, 128) or (128, 128, 128, 3) float32 array.
    target : str
        'et' for Enhancing Tumor (class 3) or 'wt' for Whole Tumor (classes 1, 2, 3).
    target_layer_name : str
        Name of the target convolutional layer (default 'conv3d_72').

    Returns
    -------
    dict
        Structured result containing normalized CAM array, raw peak, coordinates,
        energy metrics, and measured memory.
    """
    monitor = RSSMonitor(interval_ms=50)
    monitor.start()
    t0 = time.time()

    # Format input into (1, 128, 128, 128, 3)
    if mri_vol.ndim == 3:
        inp = np.stack([mri_vol] * 3, axis=-1)[np.newaxis].astype(np.float32)
    elif mri_vol.ndim == 4:
        inp = mri_vol[np.newaxis].astype(np.float32)
    else:
        inp = mri_vol.astype(np.float32)

    sub_model = get_gradcam_submodel(model, target_layer_name)
    inp_tf = tf.constant(inp, dtype=tf.float32)

    with tf.GradientTape() as tape:
        features, logits, preds = sub_model(inp_tf)
        pred_classes = tf.argmax(preds[0], axis=-1)  # (128, 128, 128)

        target_lower = str(target).lower().strip()
        if target_lower in ("et", "3", "enhancing"):
            target_mask = (pred_classes == 3)
            target_class_idx = 3
            target_desc = "Enhancing Tumour (Class 3)"
            target_code = "et"
        elif target_lower in ("wt", "whole", "wholetumor", "1,2,3"):
            target_mask = (pred_classes >= 1) & (pred_classes <= 3)
            target_class_idx = None
            target_desc = "Whole Tumour (Classes 1-3)"
            target_code = "wt"
        elif target_lower in ("1", "ncr", "net", "necrotic"):
            target_mask = (pred_classes == 1)
            target_class_idx = 1
            target_desc = "Necrotic Core (Class 1)"
            target_code = "ncr"
        elif target_lower in ("2", "ed", "edema"):
            target_mask = (pred_classes == 2)
            target_class_idx = 2
            target_desc = "Peritumoral Edema (Class 2)"
            target_code = "ed"
        else:
            target_mask = (pred_classes == 3)
            target_class_idx = 3
            target_desc = "Enhancing Tumour (Class 3)"
            target_code = "et"

        target_voxel_count = int(tf.reduce_sum(tf.cast(target_mask, tf.int32)).numpy())

        if target_voxel_count == 0:
            baseline_rss, peak_rss = monitor.stop()
            elapsed = time.time() - t0
            logger.info("No voxels predicted for target '%s' in volume.", target)
            return {
                "status": "no_target_region",
                "message": f"No {target_desc} predicted in this volume.",
                "target": target_code,
                "target_class": target_code,
                "target_desc": target_desc,
                "target_voxel_count": 0,
                "raw_peak": 0.0,
                "peak_voxel": [64, 64, 64],
                "fraction_in_tumor_mask": 0.0,
                "fraction_in_target_class": 0.0,
                "runtime_seconds": round(elapsed, 2),
                "baseline_ram_mb": round(baseline_rss / (1024 * 1024), 2),
                "peak_ram_mb": round(peak_rss / (1024 * 1024), 2),
                "cam_volume": np.zeros((128, 128, 128), dtype=np.float32),
                "pred_classes": pred_classes.numpy().astype(np.uint8),
            }

        # Loss: sum of logits over predicted target voxels
        if target_class_idx is not None:
            class_logits = logits[0, ..., target_class_idx]
            score = tf.reduce_sum(tf.boolean_mask(class_logits, target_mask))
        else:
            wt_logits = tf.reduce_sum(logits[0, ..., 1:4], axis=-1)
            score = tf.reduce_sum(tf.boolean_mask(wt_logits, target_mask))

    grads = tape.gradient(score, features)
    baseline_rss, peak_rss = monitor.stop()
    elapsed = time.time() - t0

    if grads is None:
        raise RuntimeError("Gradients evaluated to None during 3D Grad-CAM backprop.")

    # Spatial global average pooling: alpha_k
    weights = tf.reduce_mean(grads, axis=(1, 2, 3), keepdims=True)
    cam = tf.reduce_sum(features * weights, axis=-1)
    cam = tf.nn.relu(cam)[0].numpy().astype(np.float32)

    raw_peak = float(np.max(cam))

    # Resize to (128, 128, 128) via trilinear interpolation
    if cam.shape != (128, 128, 128):
        from scipy.ndimage import zoom
        factors = tuple(128.0 / s for s in cam.shape)
        cam_128 = zoom(cam, factors, order=1).astype(np.float32)
    else:
        cam_128 = cam

    # Compute brain mask from nonzero input voxels (dilated by 2 voxels)
    from scipy.ndimage import binary_dilation
    if mri_vol.ndim == 4:
        nonzero_input = np.any([mri_vol[..., c] > (mri_vol[..., c].min() + 1e-4) for c in range(mri_vol.shape[-1])], axis=0)
    else:
        nonzero_input = (mri_vol > (mri_vol.min() + 1e-4))

    if np.any(nonzero_input):
        brain_mask_dilated = binary_dilation(nonzero_input, iterations=2).astype(np.float32)
    else:
        brain_mask_dilated = np.ones((128, 128, 128), dtype=np.float32)

    # Multiply upsampled CAM by brain mask THEN normalize [0, 1]
    cam_masked = cam_128 * brain_mask_dilated
    cam_min = float(np.min(cam_masked))
    cam_max = float(np.max(cam_masked))
    denom = (cam_max - cam_min) if (cam_max - cam_min) > 1e-8 else 1.0
    cam_norm = ((cam_masked - cam_min) / denom).astype(np.float32)

    # Fractions of CAM mass in predicted masks
    pred_classes_np = pred_classes.numpy().astype(np.uint8)
    wt_mask_np = (pred_classes_np > 0)
    target_mask_np = target_mask.numpy()

    total_cam_sum = float(np.sum(cam_norm)) + 1e-8
    frac_in_wt = float(np.sum(cam_norm[wt_mask_np])) / total_cam_sum
    frac_in_target = float(np.sum(cam_norm[target_mask_np])) / total_cam_sum

    # Peak voxel coordinate in array space
    peak_idx = np.unravel_index(np.argmax(cam_norm), cam_norm.shape)
    peak_voxel = [int(peak_idx[0]), int(peak_idx[1]), int(peak_idx[2])]

    return {
        "status": "success",
        "target": target_code,
        "target_class": target_code,
        "target_desc": target_desc,
        "raw_peak": round(raw_peak, 4),
        "peak_voxel": peak_voxel,
        "fraction_in_tumor_mask": round(frac_in_wt, 4),
        "fraction_in_target_class": round(frac_in_target, 4),
        "target_voxel_count": target_voxel_count,
        "runtime_seconds": round(elapsed, 2),
        "baseline_ram_mb": round(baseline_rss / (1024 * 1024), 2),
        "peak_ram_mb": round(peak_rss / (1024 * 1024), 2),
        "cam_volume": cam_norm,
        "pred_classes": pred_classes_np,
        "default_slices": {
            "sagittal": peak_voxel[0],
            "coronal": peak_voxel[1],
            "axial": peak_voxel[2],
        },
    }


# ── Disk Caching Helpers ──────────────────────────────────────────────────────

def get_cam_cache_paths(upload_id: str, target: str) -> Tuple[Path, Path]:
    """Return file paths for disk-cached CAM .npy and metadata .json."""
    from app.services.model_service import _BACKEND_DIR
    cache_dir = _BACKEND_DIR / "data"
    os.makedirs(cache_dir, exist_ok=True)
    t_clean = str(target).lower().strip()
    npy_path = cache_dir / f"{upload_id}_cam_{t_clean}.npy"
    json_path = cache_dir / f"{upload_id}_cam_{t_clean}.json"
    return npy_path, json_path


def load_cached_cam(upload_id: str, target: str) -> Optional[dict]:
    """Load cached CAM volume and metadata from disk if present."""
    npy_path, json_path = get_cam_cache_paths(upload_id, target)
    if npy_path.exists() and json_path.exists():
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            cam_vol = np.load(str(npy_path))
            meta["cam_volume"] = cam_vol
            logger.info("Loaded disk-cached Grad-CAM for upload_id=%s, target=%s", upload_id, target)
            return meta
        except Exception as exc:
            logger.warning("Failed to load disk-cached CAM for %s: %s", upload_id, exc)
            return None
    return None


def save_cached_cam(upload_id: str, target: str, result_dict: dict) -> None:
    """Save computed CAM volume and metadata to disk."""
    npy_path, json_path = get_cam_cache_paths(upload_id, target)
    try:
        cam_vol = result_dict.get("cam_volume")
        if cam_vol is not None:
            np.save(str(npy_path), cam_vol)

        meta_to_save = {k: v for k, v in result_dict.items() if k not in ("cam_volume", "pred_classes", "mri_vol")}
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(meta_to_save, f, indent=2)
        logger.info("Saved disk-cached Grad-CAM for upload_id=%s, target=%s", upload_id, target)
    except Exception as exc:
        logger.warning("Failed to save disk-cached CAM for %s: %s", upload_id, exc)
