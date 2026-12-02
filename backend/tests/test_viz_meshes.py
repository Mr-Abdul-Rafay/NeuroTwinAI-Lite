import os
import sys
import base64
import hashlib
import numpy as np
import pytest

from fastapi.testclient import TestClient
from app.main import app
from app import database
from app.services.model_service import save_mri_and_mask

client = TestClient(app)

@pytest.fixture(scope="module")
def auth_headers():
    email = "test_viz_user@example.com"
    password = "TestPassword123!"
    client.post("/api/auth/register", json={
        "email": email,
        "full_name": "Viz Test User",
        "license_id": "LIC-8888",
        "hospital": "City Hospital",
        "secure_key": password,
        "compliance_confirmed": True
    })
    resp = client.post("/api/auth/login", json={"email": email, "secure_key": password})
    token = resp.json().get("access_token")
    return {"Authorization": f"Bearer {token}"}, email

@pytest.fixture(scope="module")
def upload_fixture(auth_headers):
    headers, email = auth_headers
    upload_id = "test_viz_upload_mesh_fixture"
    
    # Create synthetic multi-class mask volume
    mask_vol = np.zeros((128, 128, 128), dtype=np.uint8)
    zz, yy, xx = np.ogrid[-64:64, -64:64, -64:64]
    dist_sq = xx**2 + yy**2 + zz**2
    mask_vol[dist_sq <= 30**2] = 2  # Edema (large class 2)
    mask_vol[dist_sq <= 15**2] = 1  # Necrotic (medium class 1)
    mask_vol[dist_sq <= 8**2]  = 3  # Enhancing (small class 3)
    
    mri_vol = np.random.randn(128, 128, 128).astype(np.float32)
    save_mri_and_mask(upload_id, mri_vol, mask_vol)
    
    from tinydb import Query
    database.uploads_table.remove(Query().upload_id == upload_id)
    database.uploads_table.insert({
        "upload_id": upload_id,
        "user_email": email,
        "patient_id": "UP-TEST-VIZ",
        "filename": "UP-TEST-VIZ_flair.nii",
        "status": "Completed",
        "segmentation": {
            "tumor_detected": True,
            "mask_shape": [128, 128, 128],
            "tumor_volume_cm3": 12.5,
            "classes": {
                "0": "Background",
                "1": "Necrotic Core",
                "2": "Peritumoral Edema",
                "3": "Enhancing Tumour"
            }
        }
    })
    return upload_id


def test_whole_tumor_differs_from_enhancing(auth_headers, upload_fixture):
    headers, _ = auth_headers
    resp = client.post(
        "/api/viz/mesh",
        headers=headers,
        json={"upload_id": upload_fixture, "classes": [1, 2, 3]}
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "meshes" in data
    assert "3" in data["meshes"]
    assert "2" in data["meshes"]
    
    b64_enhancing = data["meshes"]["3"]["gltf_b64"]
    b64_edema = data["meshes"]["2"]["gltf_b64"]
    assert b64_enhancing != b64_edema


def test_enhancing_smaller_than_edema(auth_headers, upload_fixture):
    headers, _ = auth_headers
    resp = client.post(
        "/api/viz/mesh",
        headers=headers,
        json={"upload_id": upload_fixture, "classes": [1, 2, 3]}
    )
    assert resp.status_code == 200
    data = resp.json()
    
    v_enhancing = data["meshes"]["3"]["vertices"]
    v_edema = data["meshes"]["2"]["vertices"]
    assert v_enhancing < v_edema


def test_empty_class_returns_null(auth_headers, upload_fixture):
    headers, email = auth_headers
    empty_upload_id = "test_empty_mask_upload"
    
    mask_vol = np.zeros((128, 128, 128), dtype=np.uint8)
    mask_vol[40:50, 40:50, 40:50] = 2 # Class 2 only
    mri_vol = np.random.randn(128, 128, 128).astype(np.float32)
    save_mri_and_mask(empty_upload_id, mri_vol, mask_vol)
    
    from tinydb import Query
    database.uploads_table.remove(Query().upload_id == empty_upload_id)
    database.uploads_table.insert({
        "upload_id": empty_upload_id,
        "user_email": email,
        "patient_id": "UP-EMPTY",
        "status": "Completed",
        "segmentation": {"tumor_detected": True, "mask_shape": [128, 128, 128], "tumor_volume_cm3": 1.0}
    })
    
    resp = client.post(
        "/api/viz/mesh",
        headers=headers,
        json={"upload_id": empty_upload_id, "classes": [1, 2, 3]}
    )
    assert resp.status_code == 200
    data = resp.json()
    assert 3 in data["classes_skipped"]
    assert "3" not in data["meshes"]
    assert "2" in data["meshes"]


def test_missing_upload_returns_404(auth_headers):
    headers, _ = auth_headers
    resp = client.post(
        "/api/viz/mesh",
        headers=headers,
        json={"upload_id": "non_existent_upload_id_9999", "classes": [1, 2, 3]}
    )
    assert resp.status_code == 404


def test_per_class_mesh_schema(auth_headers, upload_fixture):
    headers, _ = auth_headers
    resp = client.post(
        "/api/viz/mesh",
        headers=headers,
        json={"upload_id": upload_fixture, "classes": [1, 2, 3]}
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "meshes" in data
    assert "mesh_size_kb" in data
    assert "bbox" in data
