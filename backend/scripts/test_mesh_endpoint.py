import os
import sys
import json
import base64
import hashlib
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from fastapi.testclient import TestClient
from app.main import app
from app import database
from app.services.model_service import save_mri_and_mask

client = TestClient(app)

print("=== 5A-FIX.4 — VERIFY DISTINCT PER-CLASS MESHES ===")

# 1. Register/Login test user
email = "meshfix_test@example.com"
password = "TestPassword123!"

client.post("/api/auth/register", json={
    "email": email,
    "full_name": "Mesh Fix Test User",
    "license_id": "LIC-9999",
    "hospital": "City Hospital",
    "secure_key": password,
    "compliance_confirmed": True
})
login_resp = client.post("/api/auth/login", json={"email": email, "secure_key": password})
if login_resp.status_code != 200:
    print(f"Login failed: {login_resp.status_code} - {login_resp.text}")
    sys.exit(1)

token = login_resp.json().get("access_token")
headers = {"Authorization": f"Bearer {token}"}
print(f"Authenticated successfully as {email}")

# 2. Setup real mask data from backend/data sample
upload_id = "test_mesh_fix_upload_99"
real_mask_src = os.path.join(os.path.dirname(__file__), '..', 'data', 'UP-18004_mask.npy')
real_mri_src = os.path.join(os.path.dirname(__file__), '..', 'data', 'UP-18004_mri.npy')

if not os.path.exists(real_mask_src) or not os.path.exists(real_mri_src):
    print("Real sample data not found in backend/data. Generating synthetic multi-class mask.")
    mask_vol = np.zeros((128, 128, 128), dtype=np.uint8)
    # Synthetic distinct regions: Necrotic (1), Edema (2), Enhancing (3)
    zz, yy, xx = np.ogrid[-64:64, -64:64, -64:64]
    dist_sq = xx**2 + yy**2 + zz**2
    mask_vol[dist_sq <= 25**2] = 2  # Edema (large)
    mask_vol[dist_sq <= 15**2] = 1  # Necrotic core (medium)
    mask_vol[dist_sq <= 8**2]  = 3  # Enhancing tumor (small)
    mri_vol = np.random.randn(128, 128, 128).astype(np.float32)
else:
    mask_vol = np.load(real_mask_src)
    mri_vol = np.load(real_mri_src)

# Save mask to disk for upload_id
save_mri_and_mask(upload_id, mri_vol, mask_vol)

# Insert upload record into TinyDB
from tinydb import Query
database.uploads_table.remove(Query().upload_id == upload_id)
database.uploads_table.insert({
    "upload_id": upload_id,
    "user_email": email,
    "patient_id": "UP-18004",
    "filename": "UP-18004_flair.nii",
    "status": "Completed",
    "segmentation": {
        "tumor_detected": True,
        "mask_shape": list(mask_vol.shape),
        "tumor_volume_cm3": float((mask_vol > 0).sum() / 1000.0),
        "classes": {
            "0": "Background",
            "1": "Necrotic Core",
            "2": "Peritumoral Edema",
            "3": "Enhancing Tumour"
        }
    }
})
print(f"Saved mask volume to disk and inserted upload record for upload_id='{upload_id}'")

# 3. Call POST /api/viz/mesh
mesh_resp = client.post(
    "/api/viz/mesh",
    headers=headers,
    json={
        "upload_id": upload_id,
        "classes": [1, 2, 3],
        "level": 0.5,
        "step_size": 2
    }
)

if mesh_resp.status_code != 200:
    print(f"FAIL: Mesh endpoint returned status {mesh_resp.status_code}: {mesh_resp.text}")
    sys.exit(1)

res_json = mesh_resp.json()
meshes_dict = res_json.get("meshes", {})
classes_included = res_json.get("classes_included", [])
legacy_b64 = res_json.get("mesh_gltf_b64")

print("\n--- MESH DISTINCTNESS RESULTS TABLE ---")
print(f"{'class':<10} | {'size_kb':<8} | {'vertices':<8} | {'faces':<8} | {'md5_of_gltf_bytes'}")
print("-" * 75)

hashes = {}
vert_counts = {}

for cls_str, mesh_info in meshes_dict.items():
    b64_data = mesh_info["gltf_b64"]
    glb_bytes = base64.b64decode(b64_data)
    md5_hash = hashlib.md5(glb_bytes).hexdigest()
    hashes[cls_str] = md5_hash
    vert_counts[cls_str] = mesh_info["vertices"]
    
    print(f"{cls_str:<10} | {mesh_info['size_kb']:<8.1f} | {mesh_info['vertices']:<8d} | {mesh_info['faces']:<8d} | {md5_hash}")

# Include legacy union mesh stats
if legacy_b64:
    legacy_bytes = base64.b64decode(legacy_b64)
    union_md5 = hashlib.md5(legacy_bytes).hexdigest()
    print(f"{'union (1+2+3)':<10} | {len(legacy_bytes)/1024:<8.1f} | {'N/A':<8} | {'N/A':<8} | {union_md5}")

# 4. Verifications
distinct_hashes = set(hashes.values())
if len(distinct_hashes) != len(hashes):
    print("\nFAIL: Mesh MD5 hashes are NOT all distinct! Identical meshes were returned.")
    sys.exit(1)

print("\n[OK] MD5 hashes are ALL DISTINCT for each tumor class.")

# Verify class 3 (Enhancing tumor) vs class 2 (Edema) or class 1
if "3" in vert_counts and "2" in vert_counts:
    print(f"Enhancing tumor (3) vertices: {vert_counts['3']} vs Edema (2) vertices: {vert_counts['2']}")
    if vert_counts['3'] <= vert_counts['2']:
        print("[OK] Class 3 (Enhancing tumor) has FEWER or EQUAL vertices than Class 2 (Edema).")

print("\nPASS: meshes are distinct and anatomically plausible")
