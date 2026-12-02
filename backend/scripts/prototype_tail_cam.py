"""
backend/scripts/prototype_tail_cam.py
-------------------------------------
Prototypes differentiating ONLY through the layers after the target layer (tail model):
1. Runs full-model Grad-CAM and measures peak process RSS (psutil 50ms thread).
2. Runs tail-model Grad-CAM and measures peak process RSS.
3. Compares the two resulting CAM volumes: computes max absolute difference.
4. Confirms whether max abs diff < 1e-5.
"""

import sys
import os
import time
from pathlib import Path
import numpy as np
import tensorflow as tf

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.services.model_service import get_model
from app.services.gradcam3d import RSSMonitor, compute_gradcam3d, get_gradcam_submodel


def build_tail_model_for_conv74(model):
    """
    Build tail model for conv3d_74:
    Input: features of conv3d_74, shape (None, 128, 128, 128, 16)
    Layers: batch_normalization_71 -> re_lu_71 -> conv3d_75 (linear logits)
    """
    inp = tf.keras.Input(shape=(128, 128, 128, 16), name="tail_input_conv74")
    bn71 = model.get_layer("batch_normalization_71")
    relu71 = model.get_layer("re_lu_71")
    conv75 = model.get_layer("conv3d_75")

    x = bn71(inp)
    x = relu71(x)

    # Linear logits conv3d layer
    logits_layer = tf.keras.layers.Conv3D(
        filters=conv75.filters,
        kernel_size=conv75.kernel_size,
        strides=conv75.strides,
        padding=conv75.padding,
        activation=None,
        name="conv3d_75_linear_logits",
    )
    logits = logits_layer(x)
    logits_layer.set_weights(conv75.get_weights())

    tail_model = tf.keras.Model(inputs=inp, outputs=logits, name="tail_model_conv74")
    return tail_model


def run_tail_gradcam_conv74(model, tail_model, mri_vol, target="wt"):
    monitor = RSSMonitor(interval_ms=50)
    monitor.start()

    # Step 1: Forward pass up to conv3d_74 (no gradient tape!)
    feature_model = tf.keras.Model(inputs=model.inputs, outputs=model.get_layer("conv3d_74").output)
    input_tensor = tf.convert_to_tensor(np.expand_dims(mri_vol, 0), dtype=tf.float32)
    features = feature_model(input_tensor, training=False)

    # Full model prediction for mask
    pred_probs = model(input_tensor, training=False).numpy()[0]
    pred_classes = np.argmax(pred_probs, axis=-1)

    if target == "et":
        target_mask = (pred_classes == 3)
    else:
        target_mask = (pred_classes > 0)

    if not np.any(target_mask):
        target_mask = np.ones((128, 128, 128), dtype=bool)

    # Step 2: Differentiate ONLY through tail model
    with tf.GradientTape() as tape:
        tape.watch(features)
        logits = tail_model(features, training=False)
        if target == "et":
            score = tf.reduce_sum(tf.boolean_mask(logits[0, ..., 3], target_mask))
        else:
            wt_logits = tf.reduce_sum(logits[0, ..., 1:4], axis=-1)
            score = tf.reduce_sum(tf.boolean_mask(wt_logits, target_mask))

    grads = tape.gradient(score, features)
    baseline_rss, peak_rss = monitor.stop()

    weights = tf.reduce_mean(grads, axis=(1, 2, 3), keepdims=True)
    cam = tf.reduce_sum(features * weights, axis=-1)
    cam = tf.nn.relu(cam)[0].numpy().astype(np.float32)

    # Brain mask
    if mri_vol.ndim == 4:
        nonzero_input = np.any([mri_vol[..., c] > (np.min(mri_vol[..., c]) + 1e-4) for c in range(mri_vol.shape[-1])], axis=0)
    else:
        min_v = float(np.min(mri_vol))
        nonzero_input = (mri_vol > (min_v + 1e-4)) if min_v < 0 else (mri_vol > 0)
    from scipy.ndimage import binary_dilation
    brain_mask_dilated = binary_dilation(nonzero_input, iterations=2).astype(np.float32)

    cam_masked = cam * brain_mask_dilated
    cam_min = float(np.min(cam_masked))
    cam_max = float(np.max(cam_masked))
    denom = (cam_max - cam_min) if (cam_max - cam_min) > 1e-8 else 1.0
    cam_norm = ((cam_masked - cam_min) / denom).astype(np.float32)

    return {
        "cam_volume": cam_norm,
        "peak_rss_mb": peak_rss / (1024 * 1024),
        "baseline_rss_mb": baseline_rss / (1024 * 1024),
    }


def main():
    print("=" * 80)
    print("PROTOTYPE: Differentiating Only Through Tail Model vs Full Model")
    print("=" * 80)

    prep_dir = "G:/My Drive/NeuroTwinAi-Lite/preprocessed_data"
    mri = np.load(os.path.join(prep_dir, "BraTS2021_00593", "mri.npy"))

    model = get_model()
    tail_model = build_tail_model_for_conv74(model)

    print("\n1. Running Full-Model Grad-CAM on conv3d_74 ...")
    res_full = compute_gradcam3d(model, mri, target="wt", target_layer_name="conv3d_74")
    print(f"   Full Model Peak RSS:     {res_full['peak_ram_mb']:.2f} MB")
    print(f"   Full Model Baseline RSS: {res_full['baseline_ram_mb']:.2f} MB")

    print("\n2. Running Tail-Model Grad-CAM on conv3d_74 ...")
    res_tail = run_tail_gradcam_conv74(model, tail_model, mri, target="wt")
    print(f"   Tail Model Peak RSS:     {res_tail['peak_rss_mb']:.2f} MB")
    print(f"   Tail Model Baseline RSS: {res_tail['baseline_rss_mb']:.2f} MB")

    cam_full = res_full["cam_volume"]
    cam_tail = res_tail["cam_volume"]

    max_abs_diff = float(np.max(np.abs(cam_full - cam_tail)))
    mean_abs_diff = float(np.mean(np.abs(cam_full - cam_tail)))
    is_identical = bool(max_abs_diff < 1e-5)

    print("\n" + "=" * 80)
    print("COMPARISON RESULTS:")
    print(f"  Max Absolute Difference:  {max_abs_diff:.8e}")
    print(f"  Mean Absolute Difference: {mean_abs_diff:.8e}")
    print(f"  Numerically Identical (< 1e-5): {is_identical}")
    print(f"  RAM Reduction: {res_full['peak_ram_mb'] - res_tail['peak_rss_mb']:.2f} MB")
    print("=" * 80)


if __name__ == "__main__":
    main()
