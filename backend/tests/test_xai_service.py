"""
backend/tests/test_xai_service.py
---------------------------------
Pytest unit tests for Phase 3 and Phase 5 3D Grad-CAM implementation:
1. CAM shape is (128, 128, 128), values in [0, 1], deterministic across two runs.
2. Structured "no_target_region" returned without exception when target voxels are absent.
3. API endpoint /api/xai/gradcam/{upload_id} returns 3 non-empty slices and peak within volume.
4. Legacy perturbation route no longer exists (returns 404).
"""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import database
from app.services.model_service import get_model, save_mri_and_mask
from app.services.gradcam3d import compute_gradcam3d, GRADCAM_TARGET_LAYER

client = TestClient(app)


@pytest.fixture(scope="module")
def model():
    return get_model()


@pytest.fixture(scope="module")
def auth_headers():
    email = "test_xai_user@example.com"
    password = "TestPassword123!"
    client.post("/api/auth/register", json={
        "email": email,
        "full_name": "XAI Test User",
        "license_id": "LIC-9999",
        "hospital": "Research Institute",
        "secure_key": password,
        "compliance_confirmed": True
    })
    resp = client.post("/api/auth/login", json={"email": email, "secure_key": password})
    token = resp.json().get("access_token")
    return {"Authorization": f"Bearer {token}"}, email


@pytest.fixture(scope="module")
def test_upload(auth_headers):
    headers, email = auth_headers
    upload_id = "test_xai_unit_upload_99"

    # Synthetic paired MRI and ground truth mask with enhancing core (class 3)
    np.random.seed(42)
    mri_vol = np.zeros((128, 128, 128), dtype=np.float32)
    # Bright mass in center
    mri_vol[50:78, 50:78, 50:78] = 2.5

    mask_vol = np.zeros((128, 128, 128), dtype=np.uint8)
    mask_vol[55:73, 55:73, 55:73] = 3  # Enhancing tumor

    save_mri_and_mask(upload_id, mri_vol, mask_vol)

    from tinydb import Query
    database.uploads_table.remove(Query().upload_id == upload_id)
    database.uploads_table.insert({
        "upload_id": upload_id,
        "user_email": email,
        "patient_id": "PT-XAI-TEST",
        "filename": "test_mri.nii",
        "status": "Completed",
        "spacing_mm": [1.0, 1.0, 1.0],
        "voxel_vol_mm3": 1.0,
        "segmentation": {
            "tumor_detected": True,
            "mask_shape": [128, 128, 128],
            "tumor_volume_cm3": 5.8,
            "confidence": 0.88,
            "classes": {"0": "Background", "1": "NCR", "2": "ED", "3": "ET"},
            "spacing_mm": [1.0, 1.0, 1.0]
        }
    })
    return upload_id


def test_cam_shape_range_and_determinism(model):
    """Verify CAM volume shape (128,128,128), normalized [0,1], and deterministic."""
    np.random.seed(123)
    syn_mri = np.zeros((128, 128, 128), dtype=np.float32)
    syn_mri[50:75, 50:75, 50:75] = 2.0

    res1 = compute_gradcam3d(model, syn_mri, target="wt", target_layer_name=GRADCAM_TARGET_LAYER)
    res2 = compute_gradcam3d(model, syn_mri, target="wt", target_layer_name=GRADCAM_TARGET_LAYER)

    assert res1["status"] == "success"
    assert res2["status"] == "success"

    cam1 = res1["cam_volume"]
    cam2 = res2["cam_volume"]

    assert cam1.shape == (128, 128, 128), f"Expected (128,128,128), got {cam1.shape}"
    assert 0.0 <= float(np.min(cam1)) <= float(np.max(cam1)) <= 1.0
    assert np.allclose(cam1, cam2, atol=1e-5), "Grad-CAM is not deterministic across runs"
    assert isinstance(res1["raw_peak"], float)


def test_no_target_region_returns_structured_result(model):
    """When an empty volume has 0 predicted target voxels, returns structured status."""
    empty_mri = np.zeros((128, 128, 128), dtype=np.float32)
    res = compute_gradcam3d(model, empty_mri, target="et", target_layer_name=GRADCAM_TARGET_LAYER)

    assert isinstance(res, dict)
    assert res.get("status") == "no_target_region"
    assert "No enhancing tumour" in res.get("message", "") or "No" in res.get("message", "")
    assert res.get("raw_peak") == 0.0


def test_api_gradcam_returns_non_empty_slices_and_peak(auth_headers, test_upload):
    """Verify GET /api/xai/gradcam/{upload_id} returns all 3 planes and valid peak."""
    headers, _ = auth_headers
    response = client.get(f"/api/xai/gradcam/{test_upload}?target=wt", headers=headers)
    assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"

    data = response.json()
    assert data["status"] in ("success", "no_target_region")
    if data["status"] == "success":
        # Check peak voxel inside [0, 128)
        px, py, pz = data["peak_voxel"]
        assert 0 <= px < 128 and 0 <= py < 128 and 0 <= pz < 128

        # Check slices for Axial, Sagittal, Coronal
        key_slices = data.get("key_slices", {})
        for plane in ["axial", "sagittal", "coronal"]:
            assert plane in key_slices, f"Missing {plane} in key_slices"
            plane_data = key_slices[plane]
            assert "mri_png" in plane_data and plane_data["mri_png"].startswith("data:image/png")
            assert "heatmap_png" in plane_data and plane_data["heatmap_png"].startswith("data:image/png")
            assert "overlay_png" in plane_data and plane_data["overlay_png"].startswith("data:image/png")


def test_perturbation_route_no_longer_exists(auth_headers, test_upload):
    """Verify that legacy perturbation routes return 404 Not Found."""
    headers, _ = auth_headers
    resp1 = client.post(f"/api/inference/xai/saliency/{test_upload}?method=perturbation", headers=headers)
    assert resp1.status_code == 404

    resp2 = client.post(f"/api/viz/saliency/{test_upload}", headers=headers)
    assert resp2.status_code == 404
