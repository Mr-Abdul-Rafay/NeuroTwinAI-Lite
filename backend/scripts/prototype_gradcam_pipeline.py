import os
import sys
import time
import tracemalloc
import numpy as np
import tensorflow as tf

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from app.services.model_service import get_model, load_mri_and_mask
from app.services.volume_utils import get_slice, to_display, voxel_to_ras_mm, get_anatomical_side

# ── Singleton Sub-Model Cache ────────────────────────────────────────────────
_GRAD_MODEL_CACHE = {}
GRADCAM_TARGET_LAYER = "conv3d_72"

def get_gradcam_submodel(model, target_layer_name: str = GRADCAM_TARGET_LAYER):
    """
    Build and cache the sub-model: inputs -> [target_layer_output, logits, softmax_output].
    Clones conv3d_75 with linear activation and copies weights to obtain un-saturated logits.
    """
    if target_layer_name in _GRAD_MODEL_CACHE:
        return _GRAD_MODEL_CACHE[target_layer_name]

    target_layer = model.get_layer(target_layer_name)
    conv75 = model.get_layer("conv3d_75")
    relu_71 = model.get_layer("re_lu_71").output

    # Clone conv3d_75 with linear activation
    logits_layer = tf.keras.layers.Conv3D(
        filters=conv75.filters,
        kernel_size=conv75.kernel_size,
        strides=conv75.strides,
        padding=conv75.padding,
        activation=None,
        name=f"{conv75.name}_linear_logits"
    )
    logits_tensor = logits_layer(relu_71)
    logits_layer.set_weights(conv75.get_weights())

    sub_model = tf.keras.Model(
        inputs=model.inputs,
        outputs=[target_layer.output, logits_tensor, model.output],
        name=f"gradcam_{target_layer_name}"
    )
    _GRAD_MODEL_CACHE[target_layer_name] = sub_model
    print(f"Instantiated sub_model for target layer {target_layer_name}")
    return sub_model

def run_gradcam3d(
    model,
    mri_vol: np.ndarray,
    target: str = "et",
    target_layer_name: str = GRADCAM_TARGET_LAYER
) -> dict:
    """
    Run full-volume 3D Grad-CAM using pre-softmax logits.
    target: 'et' (Enhancing Tumor, class 3) or 'wt' (Whole Tumor, classes 1, 2, 3)
    """
    tracemalloc.start()
    t0 = time.time()

    # Ensure 3-channel (1, 128, 128, 128, 3)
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

        # Build target mask
        target_lower = str(target).lower().strip()
        if target_lower in ("et", "3", "enhancing"):
            target_mask = (pred_classes == 3)
            target_class_idx = 3
        elif target_lower in ("wt", "whole", "wholetumor", "1,2,3"):
            target_mask = (pred_classes >= 1) & (pred_classes <= 3)
            target_class_idx = None
        elif target_lower in ("1", "ncr", "net", "necrotic"):
            target_mask = (pred_classes == 1)
            target_class_idx = 1
        elif target_lower in ("2", "ed", "edema"):
            target_mask = (pred_classes == 2)
            target_class_idx = 2
        else:
            target_mask = (pred_classes == 3)
            target_class_idx = 3

        target_voxel_count = int(tf.reduce_sum(tf.cast(target_mask, tf.int32)).numpy())

        if target_voxel_count == 0:
            current_mem, peak_mem = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            target_name = "enhancing tumour" if target_lower in ("et", "3") else "target tumour region"
            return {
                "status": "no_target_region",
                "message": f"No {target_name} predicted in this volume.",
                "target": target,
                "target_voxel_count": 0,
                "runtime_seconds": round(time.time() - t0, 3),
                "peak_ram_mb": round(peak_mem / (1024 * 1024), 2),
            }

        if target_class_idx is not None:
            class_logits = logits[0, ..., target_class_idx]
            score = tf.reduce_sum(tf.boolean_mask(class_logits, target_mask))
        else:
            # Whole tumor: sum over classes 1, 2, 3
            wt_logits = tf.reduce_sum(logits[0, ..., 1:4], axis=-1)
            score = tf.reduce_sum(tf.boolean_mask(wt_logits, target_mask))

    grads = tape.gradient(score, features)
    current_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    elapsed = time.time() - t0

    # Importance weights alpha_k = spatial mean of gradients
    weights = tf.reduce_mean(grads, axis=(1, 2, 3), keepdims=True)
    cam = tf.reduce_sum(features * weights, axis=-1)
    cam = tf.nn.relu(cam)[0].numpy().astype(np.float32)

    raw_peak = float(np.max(cam))

    # Resize to (128, 128, 128) via trilinear interpolation (scipy zoom order=1)
    if cam.shape != (128, 128, 128):
        from scipy.ndimage import zoom
        factors = tuple(128.0 / s for s in cam.shape)
        cam_128 = zoom(cam, factors, order=1).astype(np.float32)
    else:
        cam_128 = cam

    # Normalize ONCE over the whole volume (min-max, with epsilon)
    cam_min = float(np.min(cam_128))
    cam_max = float(np.max(cam_128))
    cam_norm = (cam_128 - cam_min) / (cam_max - cam_min + 1e-8)

    # Metrics
    pred_mask_np = (pred_classes.numpy() > 0)
    target_mask_np = target_mask.numpy()
    total_energy = float(np.sum(cam_norm)) + 1e-8
    energy_in_pred_wt = float(np.sum(cam_norm[pred_mask_np])) / total_energy
    energy_in_target = float(np.sum(cam_norm[target_mask_np])) / total_energy

    # Peak voxel
    peak_idx = np.unravel_index(np.argmax(cam_norm), cam_norm.shape)
    peak_voxel = [int(p) for p in peak_idx]

    # Slices through CAM peak
    peak_x, peak_y, peak_z = peak_voxel

    return {
        "status": "success",
        "target": target,
        "raw_peak": round(raw_peak, 4),
        "peak_voxel": peak_voxel,
        "fraction_in_tumor_mask": round(energy_in_pred_wt, 4),
        "fraction_in_target_class": round(energy_in_target, 4),
        "target_voxel_count": target_voxel_count,
        "runtime_seconds": round(elapsed, 2),
        "peak_ram_mb": round(peak_mem / (1024 * 1024), 2),
        "cam_volume": cam_norm,
        "default_slices": {
            "sagittal": peak_x,
            "coronal": peak_y,
            "axial": peak_z,
        }
    }

if __name__ == "__main__":
    model = get_model()
    mri_vol, mask_vol = load_mri_and_mask("UP-18004")
    res_et = run_gradcam3d(model, mri_vol, target="et")
    print("\nET Result:")
    for k, v in res_et.items():
        if k != "cam_volume":
            print(f"  {k}: {v}")

    res_wt = run_gradcam3d(model, mri_vol, target="wt")
    print("\nWT Result:")
    for k, v in res_wt.items():
        if k != "cam_volume":
            print(f"  {k}: {v}")
