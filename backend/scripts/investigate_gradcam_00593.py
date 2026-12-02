"""
backend/scripts/investigate_gradcam_00593.py
-------------------------------------------
Rigorous investigation of 3D Grad-CAM quality and memory profiling:
1. Process RSS profiling with psutil background thread sampled every 50 ms.
2. Ground-truth based pointing game (GT target class & GT whole tumour).
3. Brain mask mass, GT mass, and enrichment calculation.
4. Root cause analysis for CAM mass leakage outside tumor on 00593.
5. Testing restriction strategies (brain mask, bounding box margin).
6. Generating 3-plane diagnostic PNG for 00593 with contours, peak marker, and L/R labels.
"""

import os
import sys
import time
import threading
import psutil
import numpy as np
import nibabel as nib
from scipy.ndimage import zoom, binary_dilation
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import tensorflow as tf

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
WORKSPACE_DIR = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.services.model_service import get_model
from app.services.gradcam3d import compute_gradcam3d, get_gradcam_submodel, GRADCAM_TARGET_LAYER
from app.services.volume_utils import get_slice, to_display, compute_brain_midline, compute_hemisphere_side


class RSSProfiler:
    """Samples process RSS every 50 ms in a background daemon thread."""
    def __init__(self, interval_ms: int = 50):
        self.interval = interval_ms / 1000.0
        self.process = psutil.Process()
        self.running = False
        self.peak_rss = 0
        self.samples = []
        self._thread = None

    def _monitor(self):
        while self.running:
            try:
                rss = self.process.memory_info().rss
                self.samples.append(rss)
                if rss > self.peak_rss:
                    self.peak_rss = rss
            except Exception:
                pass
            time.sleep(self.interval)

    def start(self):
        self.peak_rss = self.process.memory_info().rss
        self.samples = [self.peak_rss]
        self.running = True
        self._thread = threading.Thread(target=self._monitor, daemon=True)
        self._thread.start()

    def stop(self) -> int:
        self.running = False
        if self._thread:
            self._thread.join(timeout=1.0)
        final_rss = self.process.memory_info().rss
        if final_rss > self.peak_rss:
            self.peak_rss = final_rss
        return self.peak_rss


def main():
    print("=" * 70)
    print("Grad-CAM Quality & Memory Profiling (BraTS2021_00593)")
    print("=" * 70)

    # 1. Baseline RSS
    proc = psutil.Process()
    rss_initial = proc.memory_info().rss
    print(f"Initial Process RSS: {rss_initial / (1024**2):.2f} MB")

    # Load Model
    t_start = time.time()
    model = get_model()
    t_model = time.time() - t_start
    rss_post_model = proc.memory_info().rss
    print(f"Post-Model Load RSS: {rss_post_model / (1024**2):.2f} MB (Delta: +{(rss_post_model - rss_initial) / (1024**2):.2f} MB in {t_model:.2f}s)")

    # TF memory info
    try:
        tf_mem = tf.config.experimental.get_memory_info('CPU')
        print(f"TensorFlow CPU Memory Info: {tf_mem}")
    except Exception as e:
        print(f"TensorFlow Memory Info query note: {e}")

    # 2. Load BraTS2021_00593 model input (in training frame: LPS)
    prep_dir = r"G:\My Drive\NeuroTwinAi-Lite\preprocessed_data\BraTS2021_00593"
    if os.path.exists(prep_dir):
        mri_vol = np.load(os.path.join(prep_dir, "mri.npy"))
        seg = np.load(os.path.join(prep_dir, "seg.npy"))
        gt_vol = np.argmax(seg, axis=-1).astype(np.uint8)
        mri_flair = mri_vol[..., 0]
    else:
        demo_dir = r"C:\Users\HOME\Desktop\BraTS2021_00593"
        raw_flair = nib.load(os.path.join(demo_dir, "BraTS2021_00593_flair.nii.gz"))
        raw_t1ce = nib.load(os.path.join(demo_dir, "BraTS2021_00593_t1ce.nii.gz"))
        raw_t2 = nib.load(os.path.join(demo_dir, "BraTS2021_00593_t2.nii.gz"))
        raw_seg = nib.load(os.path.join(demo_dir, "BraTS2021_00593_seg.nii.gz"))
        factors = [128.0 / 240.0, 128.0 / 240.0, 128.0 / 155.0]

        def prep_lps(img):
            d = img.get_fdata().astype(np.float32)
            z = zoom(d, factors, order=1)
            m = z[z > 0]
            return np.clip((z - m.mean()) / (m.std() + 1e-8), -5.0, 5.0)

        mri_flair = prep_lps(raw_flair)
        mri_t1ce = prep_lps(raw_t1ce)
        mri_t2 = prep_lps(raw_t2)
        mri_vol = np.stack([mri_flair, mri_t1ce, mri_t2], axis=-1)
        s = raw_seg.get_fdata().astype(np.uint8)
        s[s == 4] = 3
        gt_vol = zoom(s.astype(np.float32), factors, order=0).astype(np.uint8)

    pred_probs = model(np.expand_dims(mri_vol, 0), training=False).numpy()[0]
    pred_mask = np.argmax(pred_probs, axis=-1)

    brain_mask = (mri_flair > mri_flair.min())
    gt_wt_mask = (gt_vol > 0)
    gt_et_mask = (gt_vol == 3)
    gt_tc_mask = np.isin(gt_vol, [1, 3])

    brain_voxels = float(np.sum(brain_mask))
    gt_wt_voxels = float(np.sum(gt_wt_mask))
    gt_et_voxels = float(np.sum(gt_et_mask))
    gt_wt_vol_frac = gt_wt_voxels / brain_voxels
    gt_et_vol_frac = gt_et_voxels / brain_voxels

    print(f"\nBrain Mask Voxels: {int(brain_voxels):,} ({brain_voxels/128**3*100:.1f}% of volume)")
    print(f"GT WT Voxels: {int(gt_wt_voxels):,} ({gt_wt_vol_frac*100:.2f}% of brain)")
    print(f"GT ET Voxels: {int(gt_et_voxels):,} ({gt_et_vol_frac*100:.2f}% of brain)")

    # 3. Model Inference & Prediction
    pred_probs = model(np.expand_dims(mri_vol, 0), training=False).numpy()[0]
    pred_mask = np.argmax(pred_probs, axis=-1)
    pred_wt_mask = (pred_mask > 0)
    pred_et_mask = (pred_mask == 3)

    print(f"Pred WT Voxels: {int(np.sum(pred_wt_mask)):,}")
    print(f"Pred ET Voxels: {int(np.sum(pred_et_mask)):,}")

    # 4. Measure Peak Process RSS during Grad-CAM backpropagation
    profiler = RSSProfiler(interval_ms=50)

    for target_class in ["wt", "et"]:
        print(f"\n--- Running Grad-CAM for Target Class: '{target_class.upper()}' ---")
        profiler.start()
        t0 = time.time()
        cam_res = compute_gradcam3d(model, mri_vol, target=target_class, target_layer_name="conv3d_72")
        elapsed = time.time() - t0
        peak_rss = profiler.stop()

        cam_vol = cam_res["cam_volume"]
        peak_idx = tuple(cam_res["peak_voxel"])

        # Pointing Game against Ground Truth
        hit_gt_target = bool(gt_et_mask[peak_idx]) if target_class == "et" else bool(gt_wt_mask[peak_idx])
        hit_gt_wt = bool(gt_wt_mask[peak_idx])
        hit_pred_target = bool(pred_et_mask[peak_idx]) if target_class == "et" else bool(pred_wt_mask[peak_idx])

        # Masses
        total_cam_mass = float(np.sum(cam_vol))
        mass_in_brain = float(np.sum(cam_vol[brain_mask]))
        mass_outside_brain = total_cam_mass - mass_in_brain

        gt_target_mask = gt_et_mask if target_class == "et" else gt_wt_mask
        target_vol_frac = gt_et_vol_frac if target_class == "et" else gt_wt_vol_frac

        mass_in_gt_target = float(np.sum(cam_vol[gt_target_mask]))
        mass_in_gt_wt = float(np.sum(cam_vol[gt_wt_mask]))

        # Mass fractions relative to total volume
        frac_cam_in_gt_target = mass_in_gt_target / total_cam_mass
        frac_cam_in_gt_wt = mass_in_gt_wt / total_cam_mass
        frac_cam_in_brain = mass_in_brain / total_cam_mass

        # Enrichment = (CAM mass fraction inside GT) / (GT volume fraction of brain mask)
        # Using fraction inside brain:
        cam_frac_of_brain = mass_in_gt_target / mass_in_brain if mass_in_brain > 0 else 0.0
        enrichment_ratio = (cam_frac_of_brain / target_vol_frac) if target_vol_frac > 0 else 0.0

        print(f"Computation Time: {elapsed:.2f} s")
        print(f"Peak Process RSS (sampled 50ms): {peak_rss / (1024**2):.2f} MB")
        print(f"CAM Peak Voxel: {peak_idx} (Val: {cam_vol[peak_idx]:.4f})")
        print(f"Pointing Game vs GT Target: {'HIT' if hit_gt_target else 'MISS'}")
        print(f"Pointing Game vs GT Whole Tumor: {'HIT' if hit_gt_wt else 'MISS'}")
        print(f"Pointing Game vs Model Own Pred: {'HIT' if hit_pred_target else 'MISS'}")
        print(f"CAM Mass in Brain Mask: {frac_cam_in_brain*100:.2f}% (Mass outside brain: {mass_outside_brain/total_cam_mass*100:.2f}%)")
        print(f"CAM Mass in GT Target: {frac_cam_in_gt_target*100:.2f}%")
        print(f"CAM Mass in GT Whole Tumor: {frac_cam_in_gt_wt*100:.2f}%")
        print(f"GT Volume Fraction of Brain: {target_vol_frac*100:.2f}%")
        print(f"Enrichment Ratio: {enrichment_ratio:.2f}x")

        # 5. Root Cause Investigation for Leakage
        print(f"\n[Leakage Analysis on {target_class.upper()}]:")
        # Check CAM distribution across concentric shells
        dilated_1 = binary_dilation(gt_wt_mask, iterations=3) & ~gt_wt_mask
        dilated_2 = binary_dilation(gt_wt_mask, iterations=8) & ~binary_dilation(gt_wt_mask, iterations=3)
        far_brain = brain_mask & ~binary_dilation(gt_wt_mask, iterations=8)
        outside_head = ~brain_mask

        m_peritumor_1 = float(np.sum(cam_vol[dilated_1])) / total_cam_mass
        m_peritumor_2 = float(np.sum(cam_vol[dilated_2])) / total_cam_mass
        m_far_brain = float(np.sum(cam_vol[far_brain])) / total_cam_mass
        m_outside_head = float(np.sum(cam_vol[outside_head])) / total_cam_mass

        print(f"  - Inside GT Tumour: {frac_cam_in_gt_wt*100:.2f}%")
        print(f"  - Peritumoural margin (1-3 voxels): {m_peritumor_1*100:.2f}%")
        print(f"  - Extended margin (4-8 voxels): {m_peritumor_2*100:.2f}%")
        print(f"  - Distant normal brain: {m_far_brain*100:.2f}%")
        print(f"  - Outside brain (air/background): {m_outside_head*100:.2f}%")

    # 6. Save Diagnostic 3-Plane PNG for BraTS2021_00593
    print("\n--- Generating 3-Plane Diagnostic PNG for BraTS2021_00593 ---")
    from app.services.volume_utils import model_to_ras, model_coords_to_ras

    cam_res_wt = compute_gradcam3d(model, mri_vol, target="wt", target_layer_name="conv3d_72")
    cam_wt = cam_res_wt["cam_volume"]

    # Convert volumes to canonical RAS+
    mri_ras = model_to_ras(mri_flair)
    cam_ras = model_to_ras(cam_wt)
    gt_ras = model_to_ras(gt_vol)
    pred_ras = model_to_ras(pred_mask)

    # Convert peak coordinates to RAS+
    peak_voxel_ras = model_coords_to_ras(cam_res_wt["peak_voxel"])
    px = int(round(peak_voxel_ras[0]))
    py = int(round(peak_voxel_ras[1]))
    pz = int(round(peak_voxel_ras[2]))

    # Physical spacing (orig 240x240x155 resampled to 128x128x128)
    sp_x, sp_y, sp_z = 240.0 / 128.0, 240.0 / 128.0, 155.0 / 128.0
    px_mm = px * sp_x
    py_mm = py * sp_y
    pz_mm = pz * sp_z

    # Midline & Hemisphere derived in canonical RAS+ (+X = Right, -X = Left)
    midline_x, centroid_x = compute_brain_midline(mri_ras)
    hemi_info = compute_hemisphere_side(px, midline_x, spacing_x_mm=sp_x)
    print(f"CAM Peak: voxel [{px}, {py}, {pz}] ({px_mm:.1f}, {py_mm:.1f}, {pz_mm:.1f} mm from volume origin), Midline X: {midline_x:.1f}, Hemisphere: {hemi_info['side']} ({hemi_info['signed_distance_mm']:+.1f} mm)")

    # Slices through CAM peak
    # Sagittal (axis 0 = px), Coronal (axis 1 = py), Axial (axis 2 = pz)
    planes = [
        ("Axial (Z = %d voxel)" % pz, "axial", pz, ("R", "L"), 1.0),
        ("Coronal (Y = %d voxel)" % py, "coronal", py, ("R", "L"), sp_z / sp_x),
        ("Sagittal (X = %d voxel)" % px, "sagittal", px, ("A", "P"), sp_z / sp_y),
    ]

    fig, axes = plt.subplots(1, 3, figsize=(15, 5.5), facecolor="#0f172a")

    for i, (title, plane, idx, (left_label, right_label), aspect) in enumerate(planes):
        ax = axes[i]
        ax.set_facecolor("#0f172a")

        mri_s = to_display(get_slice(mri_ras, plane, idx))
        cam_s = to_display(get_slice(cam_ras, plane, idx))
        gt_s = to_display(get_slice(gt_ras, plane, idx))
        pred_s = to_display(get_slice(pred_ras, plane, idx))

        # Normalize MRI slice for background
        m_min, m_max = mri_s.min(), mri_s.max()
        m_norm = (mri_s - m_min) / (m_max - m_min + 1e-8)

        # Plot grayscale MRI
        ax.imshow(m_norm, cmap="gray", origin="upper")

        # Overlay Grad-CAM heatmap with transparency
        cam_masked = np.ma.masked_where(cam_s < 0.20, cam_s)
        im = ax.imshow(cam_masked, cmap="jet", alpha=0.55, vmin=0.2, vmax=1.0, origin="upper")

        # Ground Truth Contour: Cyan (#06b6d4)
        if np.any(gt_s > 0):
            ax.contour(gt_s > 0, levels=[0.5], colors=["#06b6d4"], linewidths=1.8, linestyles="-")

        # Predicted Contour: Yellow (#eab308)
        if np.any(pred_s > 0):
            ax.contour(pred_s > 0, levels=[0.5], colors=["#eab308"], linewidths=1.8, linestyles="--")

        # Peak marker coordinates on 2D display slice (to_display: row = 127 - dim1, col = 127 - dim0)
        if plane == "axial":
            marker_row = 127 - py
            marker_col = 127 - px
        elif plane == "coronal":
            marker_row = 127 - pz
            marker_col = 127 - px
        elif plane == "sagittal":
            marker_row = 127 - pz
            marker_col = 127 - py

        ax.plot(marker_col, marker_row, marker="o", markersize=8, markeredgecolor="#ef4444", markerfacecolor="none", markeredgewidth=2)
        ax.plot([marker_col - 5, marker_col + 5], [marker_row, marker_row], color="#ef4444", linewidth=1.5)
        ax.plot([marker_col, marker_col], [marker_row - 5, marker_row + 5], color="#ef4444", linewidth=1.5)

        # Apply voxel aspect ratio to sagittal and coronal panels
        ax.set_box_aspect(aspect)

        # Orientation annotations
        ax.text(6, 64, left_label, color="#38bdf8", fontsize=14, fontweight="bold", va="center", ha="left")
        ax.text(122, 64, right_label, color="#38bdf8", fontsize=14, fontweight="bold", va="center", ha="right")

        ax.set_title(title, color="#f8fafc", fontsize=12, pad=10, fontweight="semibold")
        ax.axis("off")

    # Legend / Annotation bar
    legend_elements = [
        matplotlib.lines.Line2D([0], [0], color="#06b6d4", lw=2, label="Ground Truth WT"),
        matplotlib.lines.Line2D([0], [0], color="#eab308", lw=2, linestyle="--", label="Predicted WT"),
        matplotlib.lines.Line2D([0], [0], marker="o", color="#ef4444", label="CAM Peak", markerfacecolor="none", markersize=7, lw=0),
    ]
    fig.legend(handles=legend_elements, loc="lower center", ncol=3, facecolor="#1e293b", edgecolor="#334155", labelcolor="#f8fafc", bbox_to_anchor=(0.5, 0.02))

    fig.suptitle(
        f"BraTS2021_00593 — 3D Grad-CAM Diagnostic Tri-Planar View\nPeak at [{px}, {py}, {pz}] voxel ({px_mm:.1f}, {py_mm:.1f}, {pz_mm:.1f} mm from volume origin) | Side: {hemi_info['side']} ({hemi_info['signed_distance_mm']:+.1f} mm from midline)",
        color="#f8fafc",
        fontsize=12,
        fontweight="bold",
        y=0.98,
    )

    out_png = os.path.join(WORKSPACE_DIR, "docs", "figures", "BraTS2021_00593_diagnostic_cam.png")
    os.makedirs(os.path.dirname(out_png), exist_ok=True)
    plt.tight_layout(rect=[0, 0.08, 1, 0.93])
    plt.savefig(out_png, dpi=150, facecolor=fig.get_facecolor(), edgecolor="none")
    plt.close(fig)
    print(f"Saved diagnostic PNG to: {out_png}")


if __name__ == "__main__":
    main()
