"""
backend/tests/test_orientation_regression_00593.py
---------------------------------------------------
Regression test verifying that BraTS2021_00593 tumour is accurately
and consistently identified as LEFT hemisphere across:
1. The API (segmentation & inference result)
2. The XAI response (Grad-CAM peak & narrative)
3. The generated clinical report (summary & findings)
4. The 3D mesh centroid (Marching Cubes vertices in RAS space)
"""

import os
import sys
import numpy as np
import nibabel as nib
import pytest
from scipy.ndimage import zoom

# Add backend directory to sys.path
TEST_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.abspath(os.path.join(TEST_DIR, ".."))
WORKSPACE_DIR = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.services.volume_utils import (
    model_to_ras,
    model_coords_to_ras,
    compute_tumor_centroid,
    compute_brain_midline,
    compute_hemisphere_side,
    scale_mesh_vertices,
)
from app.routes.inference import get_result
from app.routes.reports import generate_report
from app.routes.viz import generate_mesh, MeshRequest, _load_mask_for_upload
from app.services.xai_service import get_gradcam_for_upload
from skimage.measure import marching_cubes


def _locate_00593_seg_file() -> str:
    candidates = [
        os.path.join(WORKSPACE_DIR, "scratch", "raw_cases", "BraTS2021_00593", "BraTS2021_00593_seg.nii.gz"),
        r"C:\Users\HOME\Desktop\BraTS2021_00593\BraTS2021_00593_seg.nii.gz",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    raise FileNotFoundError(f"Could not locate BraTS2021_00593 seg file in {candidates}")


@pytest.fixture(scope="module", autouse=True)
def seed_isolated_00593_fixture(isolate_module_storage):
    """
    Seed the BraTS2021_00593 (`UP-48750`) fixture into the isolated temporary
    TinyDB and temporary data directory so regression tests never touch the real
    `backend/app/db.json` or write to `backend/data/`.
    """
    import shutil
    from pathlib import Path
    from app import database

    tmp_data_dir = Path(isolate_module_storage["data_dir"])
    real_data_dir = Path(BACKEND_DIR) / "data"

    # Copy read-only precomputed 00593 array/CAM artifacts into isolated temp data_dir
    for fname in (
        "UP-48750_mri.npy",
        "UP-48750_mask.npy",
        "UP-48750_cam_wt.npy",
        "UP-48750_cam_wt.json",
    ):
        src = real_data_dir / fname
        if src.exists():
            shutil.copy2(src, tmp_data_dir / fname)

    if not (tmp_data_dir / "UP-48750_mask.npy").exists():
        seg_path = _locate_00593_seg_file()
        img = nib.load(seg_path)
        raw_seg = img.get_fdata().astype(np.uint8)
        raw_seg[raw_seg == 4] = 3
        factors = [128.0 / 240.0, 128.0 / 240.0, 128.0 / 155.0]
        mask_lps = zoom(raw_seg.astype(np.float32), factors, order=0).astype(np.uint8)
        mri_lps = (mask_lps > 0).astype(np.float32) * 2.0
        np.save(str(tmp_data_dir / "UP-48750_mri.npy"), mri_lps)
        np.save(str(tmp_data_dir / "UP-48750_mask.npy"), mask_lps)

    database.uploads_table.insert(
        {
            "upload_id": "UP-48750",
            "patient_id": "TX-3985",
            "filename": "BraTS2021_00593_flair.nii.gz, BraTS2021_00593_t1ce.nii.gz, BraTS2021_00593_t2.nii.gz",
            "file_size_mb": 9.76,
            "clinician": "Dr. Rafay",
            "status": "Completed",
            "progress": 100,
            "orientation_version": 2,
            "hemisphere": "Left Hemisphere",
            "spacing_mm": [1.875, 1.875, 1.2109375],
            "voxel_vol_mm3": 4.2572021484375,
            "user_email": "dr@neurotwin.ai",
            "segmentation": {
                "tumor_detected": True,
                "tumor_volume_cm3": 89.559,
                "tumor_volume_mm3": 89558.76,
                "confidence": 0.7946000099182129,
                "mean_tumor_probability": 0.7946000099182129,
                "necrotic_volume_mm3": 3209.93,
                "edema_volume_mm3": 47025.05,
                "enhancing_volume_mm3": 39323.78,
                "voxel_vol_mm3": 4.2572021484375,
                "spacing_mm": [1.875, 1.875, 1.2109375],
                "mask_shape": [128, 128, 128],
                "hemisphere": "Left Hemisphere",
                "orientation_version": 2,
                "meta": {
                    "orig_shape": [240, 240, 155],
                    "orig_spacing": [1.0, 1.0, 1.0],
                    "spacing_mm": [1.875, 1.875, 1.2109375],
                    "voxel_vol_mm3": 4.2572021484375,
                    "affine": [
                        [-1.0, 0.0, 0.0, 0.0],
                        [0.0, -1.0, 0.0, 239.0],
                        [0.0, 0.0, 1.0, 0.0],
                        [0.0, 0.0, 0.0, 1.0],
                    ],
                },
            },
        }
    )


def test_00593_raw_seg_to_left_hemisphere():
    """
    Load the real BraTS2021_00593 raw segmentation NIfTI and verify:
    1. Raw NIfTI orientation is ('L', 'P', 'S').
    2. Resampled to 128^3 LPS model frame and mapped to canonical RAS+.
    3. The derived hemisphere label is strictly 'Left Hemisphere'.
    4. The 3D mesh centroid in RAS physical coordinates has X < 0.
    """
    seg_path = _locate_00593_seg_file()
    img = nib.load(seg_path)
    raw_data = img.get_fdata().astype(np.uint8)
    affine = img.affine
    axcodes = nib.aff2axcodes(affine)

    # 1. Raw orientation verification
    assert axcodes == ("L", "P", "S"), f"Expected ('L', 'P', 'S'), got {axcodes}"

    # Remap BraTS label 4 -> 3
    raw_data[raw_data == 4] = 3

    # Resample to 128^3 model input grid
    factors = [128.0 / 240.0, 128.0 / 240.0, 128.0 / 155.0]
    mask_lps = zoom(raw_data.astype(np.float32), factors, order=0).astype(np.uint8)

    # 2. Map to canonical RAS+ frame
    mask_ras = model_to_ras(mask_lps)

    # 3. Compute centroid and hemisphere
    c_ras = compute_tumor_centroid(mask_ras)
    assert c_ras is not None
    midline_x = 64.0
    spacing_x = 240.0 / 128.0  # 1.875 mm
    hemi_info = compute_hemisphere_side(c_ras[0], midline_x, spacing_x_mm=spacing_x)

    assert hemi_info["side"] == "Left Hemisphere", f"Expected Left Hemisphere, got {hemi_info['side']}"
    assert hemi_info["signed_distance_mm"] < 0, f"Distance must be negative for Left Hemisphere, got {hemi_info['signed_distance_mm']}"

    # 4. 3D Mesh Centroid
    verts, _, _, _ = marching_cubes((mask_ras > 0).astype(np.float32), level=0.5, step_size=2)
    scaled_verts = scale_mesh_vertices(verts, spacing_mm=(1.875, 1.875, 1.2109375))
    mesh_centroid = scaled_verts.mean(axis=0)

    # In canonical RAS space centered at origin: X < 0 mm corresponds to Anatomical LEFT
    assert mesh_centroid[0] < 0.0, f"Expected 3D mesh centroid X < 0 mm for Left Hemisphere, got {mesh_centroid[0]:.2f} mm"


def test_00593_api_inference_result():
    """Assert that GET /api/inference/result/UP-48750 specifies Left Hemisphere."""
    user = {"email": "dr@neurotwin.ai", "full_name": "Dr. Rafay"}
    res = get_result("UP-48750", user=user)

    assert res["status"] == "success"
    assert res["hemisphere"] == "Left Hemisphere", f"Expected 'Left Hemisphere' in API result, got {res.get('hemisphere')}"
    assert res["segmentation"]["hemisphere"] == "Left Hemisphere"
    assert res["orientation_version"] == 2
    assert res["orientation_outdated"] is False


def test_00593_xai_saliency_response():
    """Assert that GET /api/xai/saliency/UP-48750 specifies Left Hemisphere, named peak_ras_voxel, scaled mm, and consistent probability."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.auth import create_access_token

    client = TestClient(app)
    token = create_access_token({"sub": "dr@neurotwin.ai", "email": "dr@neurotwin.ai"})
    headers = {"Authorization": f"Bearer {token}"}

    # Test the exact HTTP endpoint: GET /api/xai/saliency/UP-48750?target=wt
    resp = client.get("/api/xai/saliency/UP-48750?target=wt", headers=headers)
    assert resp.status_code == 200, f"Expected 200 from GET /api/xai/saliency/UP-48750?target=wt, got {resp.status_code}: {resp.text}"
    res = resp.json()

    assert res["status"] == "success"
    assert res["hemisphere"] == "Left Hemisphere", f"Expected 'Left Hemisphere' in XAI response, got {res.get('hemisphere')}"
    
    # 1. Named frame peak_ras_voxel and physical peak_mm_from_origin
    assert "peak_ras_voxel" in res, "Expected 'peak_ras_voxel' in response"
    assert "peak_mm_from_origin" in res, "Expected 'peak_mm_from_origin' in response"
    
    peak_ras = res["peak_ras_voxel"]
    peak_mm = res["peak_mm_from_origin"]
    spacing = res.get("spacing_mm") or [1.875, 1.875, 1.2109375]
    
    # Assert spacing != 1
    assert spacing[0] != 1.0 and spacing[1] != 1.0 and spacing[2] != 1.0, f"Spacing must not be 1.0, got {spacing}"
    
    # Assert mm = index * spacing
    for i in range(3):
        expected_mm = round(float(peak_ras[i] * spacing[i]), 1)
        assert abs(peak_mm[i] - expected_mm) <= 0.15, f"Axis {i}: expected mm={expected_mm}, got {peak_mm[i]}"
    
    # Check clinical narrative text uses the EXACT same variables
    explanation = res.get("explanation", {})
    clinical = explanation.get("clinical", "")
    assert "Left Hemisphere" in clinical, f"Expected 'Left Hemisphere' in clinical narrative, got: {clinical}"
    
    coord_str = f"({peak_ras[0]}, {peak_ras[1]}, {peak_ras[2]})"
    mm_str = f"X={peak_mm[0]:.1f} mm, Y={peak_mm[1]:.1f} mm, Z={peak_mm[2]:.1f} mm"
    assert coord_str in clinical, f"Expected voxel coords {coord_str} in clinical text, got: {clinical}"
    assert mm_str in clinical, f"Expected mm coords {mm_str} in clinical text, got: {clinical}"

    # Mean predicted probability must match 79.5% (not 85.0%)
    assert "79.5%" in clinical, f"Expected '79.5%' in clinical narrative, got: {clinical}"


def test_00593_clinical_report_generation():
    """Assert that POST /api/reports/generate/UP-48750 specifies Left Hemisphere in summary and findings."""
    user = {"email": "dr@neurotwin.ai", "full_name": "Dr. Rafay"}
    res = generate_report("UP-48750", user=user)

    assert res["status"] == "success"
    rep = res["report"]
    assert rep["hemisphere"] == "Left Hemisphere", f"Expected 'Left Hemisphere' in report hemisphere, got {rep.get('hemisphere')}"
    assert "Left Hemisphere" in rep["summary"], f"Expected 'Left Hemisphere' in report summary, got: {rep.get('summary')}"
    assert "Left Hemisphere" in rep["findings"], f"Expected 'Left Hemisphere' in report findings, got: {rep.get('findings')}"
    assert "79.5%" in rep["summary"] or "79.5%" in rep["findings"], f"Expected 79.5% mean probability in report, got summary: {rep.get('summary')}"


def test_00593_3d_mesh_endpoint_centroid():
    """Assert that POST /api/viz/mesh generates 3D mesh with centroid on the Left (X < 0 mm)."""
    user = {"email": "dr@neurotwin.ai"}
    req = MeshRequest(upload_id="UP-48750", classes=[1, 2, 3])
    res = generate_mesh(req, user=user)

    assert res["status"] == "success"
    assert res["hemisphere"] == "Left Hemisphere", f"Expected 'Left Hemisphere' in viz mesh, got {res.get('hemisphere')}"
    assert res["centroid_mm"] is not None
    # X coordinate must be negative in centered RAS mm space
    assert res["centroid_mm"][0] < 0.0, f"Expected mesh centroid X < 0 mm (Left), got {res['centroid_mm'][0]}"


def test_mean_tumor_probability_function():
    """Test that compute_mean_tumor_probability is defined once and computes winning class probability over tumor voxels."""
    from app.services.volume_utils import compute_mean_tumor_probability

    dummy_probs = np.zeros((10, 10, 10, 4), dtype=np.float32)
    dummy_probs[..., 0] = 0.9  # background
    # Set a 2x2x2 tumor region with class 2 prob = 0.8
    dummy_probs[2:4, 2:4, 2:4, 0] = 0.2
    dummy_probs[2:4, 2:4, 2:4, 2] = 0.8
    dummy_mask = np.argmax(dummy_probs, axis=-1)

    mean_p = compute_mean_tumor_probability(dummy_probs, dummy_mask)
    assert round(mean_p, 2) == 0.80, f"Expected 0.80, got {mean_p}"


def test_cam_app_and_eval_correlation():
    """Assert that App and Eval CAM maps on BraTS2021_00593 achieve Spearman r > 0.99, Dice > 0.99, and identical peaks."""
    from scipy.stats import spearmanr
    app_cam_path = os.path.join(WORKSPACE_DIR, "scratch", "cam_app_wt.npy")
    eval_cam_path = os.path.join(WORKSPACE_DIR, "scratch", "cam_eval_wt.npy")

    if os.path.exists(app_cam_path) and os.path.exists(eval_cam_path):
        cam_app = np.load(app_cam_path)
        cam_eval = np.load(eval_cam_path)

        # Peak equality
        peak_app = tuple(int(x) for x in np.unravel_index(np.argmax(cam_app), cam_app.shape))
        peak_eval = tuple(int(x) for x in np.unravel_index(np.argmax(cam_eval), cam_eval.shape))
        assert peak_app == peak_eval, f"Expected peak equality, got App {peak_app} vs Eval {peak_eval}"

        # Spearman correlation >= 0.99
        r, _ = spearmanr(cam_app.flatten(), cam_eval.flatten())
        assert r > 0.99, f"Expected Spearman r > 0.99 between App and Eval CAM, got {r:.4f}"

        # Top 10% binarized Dice >= 0.99
        flat_app = cam_app.flatten()
        k_app = int(len(flat_app) * 0.10)
        thresh_app = np.partition(flat_app, -k_app)[-k_app]
        mask_app_10 = cam_app >= thresh_app

        flat_eval = cam_eval.flatten()
        k_eval = int(len(flat_eval) * 0.10)
        thresh_eval = np.partition(flat_eval, -k_eval)[-k_eval]
        mask_eval_10 = cam_eval >= thresh_eval

        intersection = np.sum(mask_app_10 & mask_eval_10)
        dice_10 = float(2.0 * intersection / (np.sum(mask_app_10) + np.sum(mask_eval_10)))
        assert dice_10 > 0.99, f"Expected top-10% Dice > 0.99, got {dice_10:.4f}"


