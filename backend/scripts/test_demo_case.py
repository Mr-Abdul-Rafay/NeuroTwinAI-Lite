"""
backend/scripts/test_demo_case.py
---------------------------------
Process BraTS2021_00593 from raw NIfTI files through:
- Canonical RAS reorientation
- Resampling to (128, 128, 128, 3)
- True voxel volume calculation
- Model segmentation inference
- 3D Grad-CAM calculation on conv3d_72
"""

import os
import sys
import nibabel as nib
import numpy as np
from scipy.ndimage import zoom

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.services.volume_utils import (
    reorient_to_ras,
    compute_voxel_spacing_and_volume,
    voxel_to_ras_mm,
    get_anatomical_side,
    get_slice,
    to_display,
)
from app.services.model_service import get_model
from app.services.gradcam3d import compute_gradcam3d, GRADCAM_TARGET_LAYER

DEMO_DIR = r"C:\Users\HOME\Desktop\BraTS2021_00593"


def zscore_normalize(vol):
    mask = vol > 0
    if not np.any(mask):
        return np.zeros_like(vol)
    mean = vol[mask].mean()
    std = vol[mask].std()
    return (vol - mean) / (std + 1e-8)


def main():
    print(f"Loading raw NIfTI files from: {DEMO_DIR}")
    raw_flair = nib.load(os.path.join(DEMO_DIR, "BraTS2021_00593_flair.nii.gz"))
    raw_t1ce = nib.load(os.path.join(DEMO_DIR, "BraTS2021_00593_t1ce.nii.gz"))
    raw_t2 = nib.load(os.path.join(DEMO_DIR, "BraTS2021_00593_t2.nii.gz"))
    raw_seg = nib.load(os.path.join(DEMO_DIR, "BraTS2021_00593_seg.nii.gz"))

    orig_shape = raw_flair.shape
    orig_spacing = tuple(float(s) for s in raw_flair.header.get_zooms()[:3])
    raw_axcodes = nib.aff2axcodes(raw_flair.affine)

    print(f"Original shape: {orig_shape}, Original Spacing: {orig_spacing}, Orientation: {raw_axcodes}")

    # 1. Canonical RAS+ reorientation
    img_flair_ras = reorient_to_ras(raw_flair)
    img_t1ce_ras = reorient_to_ras(raw_t1ce)
    img_t2_ras = reorient_to_ras(raw_t2)
    img_seg_ras = reorient_to_ras(raw_seg)

    ras_axcodes = nib.aff2axcodes(img_flair_ras.affine)
    print(f"Reoriented orientation: {ras_axcodes} (Canonical RAS+)")

    # 2. Voxel spacing scaling calculation
    target_shape = (128, 128, 128)
    spacing_mm, voxel_vol_mm3 = compute_voxel_spacing_and_volume(orig_shape, orig_spacing, target_shape)
    print(f"Physical voxel spacing at 128^3: {[round(s, 3) for s in spacing_mm]} mm")
    print(f"Physical single voxel volume: {voxel_vol_mm3:.4f} mm^3")

    # 3. Resample and normalize to (128, 128, 128, 3)
    d_f = img_flair_ras.get_fdata().astype(np.float32)
    d_c = img_t1ce_ras.get_fdata().astype(np.float32)
    d_t = img_t2_ras.get_fdata().astype(np.float32)

    factors = [128.0 / d_f.shape[0], 128.0 / d_f.shape[1], 128.0 / d_f.shape[2]]
    z_f = zoom(d_f, factors, order=1)
    z_c = zoom(d_c, factors, order=1)
    z_t = zoom(d_t, factors, order=1)

    vol_3ch = np.stack([zscore_normalize(z_f), zscore_normalize(z_c), zscore_normalize(z_t)], axis=-1)
    print(f"Preprocessed input volume shape: {vol_3ch.shape}")

    # 4. Ground Truth segmentation downsampling
    d_seg = img_seg_ras.get_fdata().astype(np.uint8)
    # Map raw BraTS labels: 4 (ET) -> 3
    d_seg[d_seg == 4] = 3
    z_seg = zoom(d_seg.astype(np.float32), factors, order=0).astype(np.uint8)

    gt_counts = {c: int(np.sum(z_seg == c)) for c in range(4)}
    gt_total_voxels = int(np.sum(z_seg > 0))
    gt_vol_cm3 = (gt_total_voxels * voxel_vol_mm3) / 1000.0
    print(f"Ground Truth voxel counts: {gt_counts}")
    print(f"Ground Truth total tumor volume: {gt_vol_cm3:.3f} cm^3 (scaled by {voxel_vol_mm3:.3f} mm^3/voxel)")

    # 5. Model Inference
    model = get_model()
    pred_probs = model(np.expand_dims(vol_3ch, axis=0), training=False).numpy()[0]
    pred_mask = np.argmax(pred_probs, axis=-1)

    pred_counts = {c: int(np.sum(pred_mask == c)) for c in range(4)}
    pred_total_voxels = int(np.sum(pred_mask > 0))
    pred_vol_cm3 = (pred_total_voxels * voxel_vol_mm3) / 1000.0

    tumor_vox_mask = pred_mask > 0
    mean_conf = float(np.mean(np.max(pred_probs[tumor_vox_mask], axis=-1))) if np.any(tumor_vox_mask) else 0.0

    print(f"Model Predicted voxel counts: {pred_counts}")
    print(f"Model Predicted tumor volume: {pred_vol_cm3:.3f} cm^3")
    print(f"Mean predicted probability over tumor voxels: {mean_conf * 100:.1f}%")

    # 6. 3D Grad-CAM
    cam_res = compute_gradcam3d(model, vol_3ch, target="et", target_layer_name=GRADCAM_TARGET_LAYER)
    print(f"\n--- 3D Grad-CAM Results ({GRADCAM_TARGET_LAYER}) ---")
    print(f"Status: {cam_res['status']}")
    if cam_res['status'] == "success":
        peak_voxel = cam_res['peak_voxel']
        ras_mm = voxel_to_ras_mm(tuple(peak_voxel), affine=img_flair_ras.affine, spacing=spacing_mm)
        hemisphere = get_anatomical_side(tuple(peak_voxel), affine=img_flair_ras.affine)

        print(f"Peak Voxel (Array X,Y,Z): {peak_voxel}")
        print(f"Physical RAS Coordinates: {[round(v, 1) for v in ras_mm]} mm")
        print(f"Hemisphere: {hemisphere}")
        print(f"Raw Peak Attribution: {cam_res['raw_peak']}")
        print(f"Fraction of CAM Mass in Predicted Tumor Mask: {cam_res['fraction_in_tumor_mask'] * 100:.1f}%")
        print(f"Fraction of CAM Mass in Predicted Enhancing Class: {cam_res['fraction_in_target_class'] * 100:.1f}%")
        print(f"CPU Runtime: {cam_res['runtime_seconds']} s")
        print(f"Peak RAM: {cam_res['peak_ram_mb']} MB")

        # Check if peak voxel is a hit in GT
        gt_at_peak = z_seg[peak_voxel[0], peak_voxel[1], peak_voxel[2]]
        print(f"Ground Truth class at peak voxel: {gt_at_peak} ({'HIT in lesion' if gt_at_peak > 0 else 'Adjacent/boundary'})")


if __name__ == "__main__":
    main()
