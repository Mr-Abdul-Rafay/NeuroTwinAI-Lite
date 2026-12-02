
import os
import sys
import time
import tracemalloc
import numpy as np
import tensorflow as tf

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from app.services.model_service import get_model, load_mri_and_mask

def test_gradcam_layers():
    model = get_model()
    upload_id = "UP-18004"
    mri_vol, mask_vol = load_mri_and_mask(upload_id)
    print(f"Loaded {upload_id}: mri_vol shape {mri_vol.shape}, mask unique: {np.unique(mask_vol, return_counts=True)}")

    # 3-channel input
    if mri_vol.ndim == 3:
        inp = np.stack([mri_vol] * 3, axis=-1)[np.newaxis].astype(np.float32)
    else:
        inp = mri_vol[np.newaxis].astype(np.float32)

    # Let's inspect final layer conv3d_75
    conv75 = model.get_layer("conv3d_75")
    print(f"conv3d_75: weights {[w.shape for w in conv75.get_weights()]}, activation={conv75.activation}")

    # Build logits layer: clone conv3d_75 with activation=None / linear
    # Notice conv3d_75 input is re_lu_71
    relu_71 = model.get_layer("re_lu_71").output
    logits_layer = tf.keras.layers.Conv3D(
        filters=conv75.filters,
        kernel_size=conv75.kernel_size,
        strides=conv75.strides,
        padding=conv75.padding,
        activation=None,
        name="conv3d_75_logits"
    )
    logits_tensor = logits_layer(relu_71)
    logits_layer.set_weights(conv75.get_weights())

    candidate_layers = ["conv3d_70", "conv3d_72", "conv3d_74"]

    for layer_name in candidate_layers:
        print(f"\n==========================================")
        print(f"Testing Candidate Layer: {layer_name}")
        target_layer = model.get_layer(layer_name)
        print(f"Target layer shape: {target_layer.output.shape}")

        # Sub-model returning [target_feature_map, logits, softmax_preds]
        sub_model = tf.keras.Model(
            inputs=model.inputs,
            outputs=[target_layer.output, logits_tensor, model.output]
        )

        tracemalloc.start()
        t0 = time.time()

        inp_tf = tf.constant(inp, dtype=tf.float32)
        with tf.GradientTape() as tape:
            features, logits, preds = sub_model(inp_tf)
            pred_classes = tf.argmax(preds[0], axis=-1) # (128, 128, 128)
            
            # Target class 3 (Enhancing Tumor) or whole tumor
            target_mask = (pred_classes == 3)
            num_target_voxels = tf.reduce_sum(tf.cast(target_mask, tf.float32))
            print(f"  Predicted class 3 voxels: {int(num_target_voxels.numpy())}")
            
            if num_target_voxels > 0:
                class_logits = logits[0, ..., 3]
                # Sum of logits over predicted target voxels
                score = tf.reduce_sum(tf.boolean_mask(class_logits, target_mask))
            else:
                score = tf.constant(0.0, dtype=tf.float32)

        if num_target_voxels > 0:
            grads = tape.gradient(score, features)
            current_mem, peak_mem = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            elapsed = time.time() - t0

            # Global average pooling over spatial dimensions
            # features shape: (1, D, H, W, C)
            weights = tf.reduce_mean(grads, axis=(1, 2, 3), keepdims=True)
            cam = tf.reduce_sum(features * weights, axis=-1)
            cam = tf.nn.relu(cam)[0].numpy().astype(np.float32)
            
            raw_peak = float(np.max(cam))
            print(f"  Execution time: {elapsed:.2f} s")
            print(f"  Peak memory tracked: {peak_mem / (1024*1024):.2f} MB")
            print(f"  Raw CAM shape: {cam.shape}, raw peak: {raw_peak:.4f}")
            
            # Resize CAM to (128, 128, 128) if lower resolution
            if cam.shape != (128, 128, 128):
                from scipy.ndimage import zoom
                factors = tuple(128.0 / s for s in cam.shape)
                cam_128 = zoom(cam, factors, order=1).astype(np.float32)
            else:
                cam_128 = cam
                
            # Check overlap with target region
            gt_target = (mask_vol == 3)
            pred_target = target_mask.numpy()
            
            cam_norm = (cam_128 - np.min(cam_128)) / (np.max(cam_128) - np.min(cam_128) + 1e-8)
            peak_voxel = np.unravel_index(np.argmax(cam_norm), cam_norm.shape)
            print(f"  Peak voxel: {peak_voxel}")
            print(f"  Is peak inside GT class 3: {gt_target[peak_voxel]}")
            print(f"  Is peak inside Pred class 3: {pred_target[peak_voxel]}")
            print(f"  Fraction of CAM energy inside GT class 3: {np.sum(cam_norm[gt_target]) / np.sum(cam_norm):.4f}")
            print(f"  Fraction of CAM energy inside Pred class 3: {np.sum(cam_norm[pred_target]) / np.sum(cam_norm):.4f}")
        else:
            tracemalloc.stop()
            print("  No target voxels found.")

if __name__ == "__main__":
    test_gradcam_layers()
