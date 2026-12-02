"""
backend/scripts/test_cam_restrictions.py
----------------------------------------
Test CAM restriction strategies across held-out cases:
1. Unrestricted full-volume CAM (baseline)
2. Brain-mask restricted CAM: CAM * brain_mask
3. Predicted Bounding-Box restricted CAM: CAM within [min-margin, max+margin]

Measures:
- Pointing game hit rate vs GT target & GT WT
- CAM mass fraction inside GT tumor
- Enrichment ratio
"""

import os
import sys
import numpy as np
from scipy.ndimage import binary_dilation

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.services.model_service import get_model
from app.services.gradcam3d import compute_gradcam3d


def evaluate_restrictions(model, mri_vol, gt_vol, target="wt"):
    # Target mask
    gt_target = (gt_vol == 3) if target == "et" else (gt_vol > 0)
    gt_wt = (gt_vol > 0)
    if np.sum(gt_target) == 0:
        return None

    brain_mask = np.any(mri_vol > mri_vol.min(), axis=-1)
    brain_voxels = float(np.sum(brain_mask))
    gt_vol_frac = float(np.sum(gt_target)) / brain_voxels if brain_voxels > 0 else 0.0

    # Baseline CAM
    res = compute_gradcam3d(model, mri_vol, target=target, target_layer_name="conv3d_72")
    if res.get("status") != "success":
        return None
    cam_raw = res["cam_volume"]
    pred_classes = res["pred_classes"]
    pred_wt = (pred_classes > 0)

    # 1. Unrestricted
    peak_1 = tuple(np.unravel_index(np.argmax(cam_raw), cam_raw.shape))
    hit_1 = bool(gt_target[peak_1])
    mass_1 = float(np.sum(cam_raw[gt_target])) / (float(np.sum(cam_raw)) + 1e-8)
    enrich_1 = (float(np.sum(cam_raw[gt_target])) / (float(np.sum(cam_raw[brain_mask])) + 1e-8)) / (gt_vol_frac + 1e-8)

    # 2. Brain mask restricted
    cam_brain = cam_raw * brain_mask
    if np.max(cam_brain) > 0:
        cam_brain = cam_brain / np.max(cam_brain)
    peak_2 = tuple(np.unravel_index(np.argmax(cam_brain), cam_brain.shape))
    hit_2 = bool(gt_target[peak_2])
    mass_2 = float(np.sum(cam_brain[gt_target])) / (float(np.sum(cam_brain)) + 1e-8)
    enrich_2 = mass_2 / (gt_vol_frac + 1e-8)

    # 3. BBox restricted (predicted WT bbox + 10 voxel margin)
    pred_indices = np.where(pred_wt)
    if len(pred_indices[0]) > 0:
        min_x, max_x = max(0, np.min(pred_indices[0]) - 10), min(128, np.max(pred_indices[0]) + 10)
        min_y, max_y = max(0, np.min(pred_indices[1]) - 10), min(128, np.max(pred_indices[1]) + 10)
        min_z, max_z = max(0, np.min(pred_indices[2]) - 10), min(128, np.max(pred_indices[2]) + 10)
        bbox_mask = np.zeros_like(brain_mask)
        bbox_mask[min_x:max_x, min_y:max_y, min_z:max_z] = True
    else:
        bbox_mask = brain_mask

    cam_bbox = cam_raw * bbox_mask
    if np.max(cam_bbox) > 0:
        cam_bbox = cam_bbox / np.max(cam_bbox)
    peak_3 = tuple(np.unravel_index(np.argmax(cam_bbox), cam_bbox.shape))
    hit_3 = bool(gt_target[peak_3])
    mass_3 = float(np.sum(cam_bbox[gt_target])) / (float(np.sum(cam_bbox)) + 1e-8)
    enrich_3 = (mass_3) / (gt_vol_frac + 1e-8)

    return {
        "hit_unrestricted": hit_1,
        "hit_brain": hit_2,
        "hit_bbox": hit_3,
        "mass_unrestricted": mass_1,
        "mass_brain": mass_2,
        "mass_bbox": mass_3,
        "enrich_unrestricted": enrich_1,
        "enrich_brain": enrich_2,
        "enrich_bbox": enrich_3,
    }


def main():
    model = get_model()
    prep_dir = "G:/My Drive/NeuroTwinAi-Lite/preprocessed_data"
    test_patients = list(np.load("G:/My Drive/NeuroTwinAI/source_code/test_patients.npy", allow_pickle=True))

    print(f"Testing restriction strategies on first 10 held-out cases...")
    stats = []
    cases_tested = ["BraTS2021_00593"] + [str(p) for p in test_patients if str(p) != "BraTS2021_00593"][:9]

    for cid in cases_tested:
        cdir = os.path.join(prep_dir, cid)
        if not os.path.exists(cdir):
            continue
        mri = np.load(os.path.join(cdir, "mri.npy"))
        seg = np.load(os.path.join(cdir, "seg.npy"))
        gt = np.argmax(seg, axis=-1)

        res = evaluate_restrictions(model, mri, gt, target="wt")
        if res:
            stats.append(res)
            print(f"[{cid}] Hit - Raw: {res['hit_unrestricted']}, Brain: {res['hit_brain']}, BBox: {res['hit_bbox']} | Mass In GT - Raw: {res['mass_unrestricted']*100:.1f}%, Brain: {res['mass_brain']*100:.1f}%, BBox: {res['mass_bbox']*100:.1f}%")

    hit_raw = np.mean([s["hit_unrestricted"] for s in stats])
    hit_brain = np.mean([s["hit_brain"] for s in stats])
    hit_bbox = np.mean([s["hit_bbox"] for s in stats])

    mass_raw = np.mean([s["mass_unrestricted"] for s in stats])
    mass_brain = np.mean([s["mass_brain"] for s in stats])
    mass_bbox = np.mean([s["mass_bbox"] for s in stats])

    print("\n" + "="*60)
    print("Restriction Strategy Summary (Mean across test cases):")
    print(f"Pointing Game Hit Rate: Raw={hit_raw*100:.1f}% | Brain Mask={hit_brain*100:.1f}% | BBox={hit_bbox*100:.1f}%")
    print(f"CAM Mass in GT Tumour : Raw={mass_raw*100:.1f}% | Brain Mask={mass_brain*100:.1f}% | BBox={mass_bbox*100:.1f}%")
    print("="*60)


if __name__ == "__main__":
    main()
