"""
routes/viz.py
-------------
Endpoints for generating 3-D mesh visualisations from segmentation masks.

Routes
------
POST /api/viz/mesh   – Generate a GLTF mesh from a stored segmentation mask
"""

import base64
import io
import logging
import tempfile
import os
from typing import Optional

import numpy as np
from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel
from tinydb import Query

from app import auth
from app import database

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/viz", tags=["visualization"])


# ── Auth helper ───────────────────────────────────────────────────────────────

def _get_current_user(authorization: Optional[str] = Header(None)) -> dict:
    """Validate Bearer JWT and return the decoded payload."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authentication token",
        )
    token = authorization.split(" ", 1)[1]
    payload = auth.verify_access_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or token invalid",
        )
    return payload


# ── Request schemas ───────────────────────────────────────────────────────────

class MeshRequest(BaseModel):
    """Body for POST /api/viz/mesh."""
    upload_id: str
    classes: list[int] = [1, 2, 3]   # which tumour classes to include in mesh
    level: float = 0.5               # iso-surface level for Marching Cubes
    step_size: int = 1               # MC step size (1 = full resolution; cropped so still fast)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _load_mask_for_upload(upload_id: str) -> np.ndarray:
    """
    Load the real segmentation mask produced by inference for this upload.
    Raises HTTPException(404) if missing or unloadable.
    Returns: np.ndarray shape (128,128,128) dtype uint8 in canonical RAS+ orientation, values in {0,1,2,3}.
    """
    from app.services.model_service import load_mri_and_mask
    from app.services.volume_utils import model_to_ras
    _, mask = load_mri_and_mask(upload_id)
    if mask is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No segmentation mask found for upload_id '{upload_id}'. Run inference first."
        )
    if mask.shape != (128, 128, 128):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Segmentation mask shape {mask.shape} is invalid. Expected (128, 128, 128)."
        )
    mask = mask.astype(np.uint8)
    unique_vals = set(np.unique(mask))
    if not unique_vals.issubset({0, 1, 2, 3}):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Segmentation mask contains unexpected class indices {unique_vals}. Must be subset of {{0, 1, 2, 3}}."
        )
    # Convert mask from model training frame (LPS) to canonical RAS+ for 3D visualization
    mask_ras = model_to_ras(mask)
    return mask_ras.astype(np.uint8)


def _build_binary_mask_DEPRECATED(seg: dict, classes: list[int]) -> Optional[np.ndarray]:
    """DEPRECATED synthetic ellipsoid mask builder — preserved for reference."""
    if not seg.get("tumor_detected"):
        return None

    shape = tuple(seg.get("mask_shape", [128, 128, 128]))
    total_voxels = seg.get("tumor_volume_cm3", 0) * 1000

    mask = np.zeros(shape, dtype=bool)
    cx, cy, cz = (s // 2 for s in shape)
    radius = max(4, int(round((3 * total_voxels / (4 * np.pi)) ** (1 / 3))))
    radius = min(radius, min(shape) // 3)

    zz, yy, xx = np.ogrid[
        -cx : shape[0] - cx,
        -cy : shape[1] - cy,
        -cz : shape[2] - cz,
    ]
    mask[(xx ** 2 + yy ** 2 + zz ** 2) <= radius ** 2] = True
    return mask


def _mask_to_gltf_base64(
    mask: np.ndarray,
    level: float,
    step_size: int,
    center_origin: bool = True,
    spacing_mm: tuple[float, float, float] = (1.0, 1.0, 1.0),
    sigma: float = 0.8,
    pad: int = 4,
) -> tuple[str, int, int]:
    """
    Marching Cubes on *mask* -> GLB (base64).

    Efficiency: the volume is cropped to the structure's bounding box (+pad) before
    smoothing / meshing (typically 5-20x fewer voxels), and the GLB is exported
    straight to bytes (no temp file). Accuracy: the crop is zero-padded so surfaces
    that touch the volume border are closed, and vertices are shifted back by the
    crop offset so the output frame is identical to meshing the full volume.
    Returns (base64_glb_str, vertex_count, face_count).
    """
    try:
        from skimage.measure import marching_cubes  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "scikit-image is not installed. Run: pip install scikit-image"
        ) from exc

    try:
        import trimesh  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "trimesh is not installed. Run: pip install trimesh"
        ) from exc

    full = np.asarray(mask)
    nz = np.nonzero(full > 0)
    if nz[0].size == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Marching Cubes failed: empty mask. "
                   "The mask may be empty at the given iso-level.",
        )
    shape = full.shape
    lo = np.array([max(int(a_.min()) - pad, 0) for a_ in nz], dtype=np.int64)
    hi = np.array([min(int(a_.max()) + pad + 1, shape[i]) for i, a_ in enumerate(nz)], dtype=np.int64)
    crop = full[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]].astype(np.float32)
    crop = np.pad(crop, 2, mode="constant")  # close surfaces touching the border
    origin = (lo - 2).astype(np.float32)

    try:
        from scipy.ndimage import gaussian_filter  # type: ignore
        if sigma > 0:
            crop = gaussian_filter(crop, sigma=sigma, mode="constant", cval=0.0)
    except ImportError:
        pass

    try:
        verts, faces, normals, _ = marching_cubes(
            crop,
            level=level,
            step_size=step_size,
            allow_degenerate=False,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Marching Cubes failed: {exc}. "
                   "The mask may be empty at the given iso-level.",
        )
    verts = verts.astype(np.float32) + origin
    if center_origin:
        from app.services.volume_utils import scale_mesh_vertices
        verts = scale_mesh_vertices(verts, spacing_mm=spacing_mm, shape=shape)

    mesh = trimesh.Trimesh(vertices=verts, faces=faces, vertex_normals=normals)
    mesh.fix_normals()

    glb_bytes = mesh.export(file_type="glb")
    b64_str = base64.b64encode(glb_bytes).decode("utf-8")
    return b64_str, len(verts), len(faces)


# ── Patient-specific brain outline (from the MRI's own brain mask) ───────────

def _brain_mask_ras_for_upload(upload_id: str) -> Optional[np.ndarray]:
    """
    Binary brain mask in canonical RAS+ derived from the stored MRI volume (the
    preprocessed volume sets background to a constant per-channel minimum).
    Returns None if it cannot be derived reliably (the outline is optional).
    """
    try:
        from app.services.model_service import load_mri_and_mask
        from app.services.volume_utils import model_to_ras
        from scipy import ndimage as ndi

        mri, _ = load_mri_and_mask(upload_id)
        if mri is None:
            return None
        mri = np.asarray(mri)
        if mri.ndim != 4:
            return None
        if mri.shape[0] == 3 and mri.shape[-1] != 3:
            mri = np.moveaxis(mri, 0, -1)
        if mri.shape[:3] != (128, 128, 128):
            return None

        bm = np.zeros(mri.shape[:3], dtype=bool)
        for c in range(mri.shape[-1]):
            v = mri[..., c]
            bm |= v > (float(v.min()) + 1e-4)

        frac = float(bm.mean())
        if frac < 0.05 or frac > 0.90:
            return None  # background not separable -> do not fabricate an outline

        bm = ndi.binary_closing(bm, iterations=2)
        bm = ndi.binary_fill_holes(bm)
        lab, n = ndi.label(bm)
        if n > 1:
            sizes = np.bincount(lab.ravel())
            sizes[0] = 0
            bm = lab == int(sizes.argmax())
        return model_to_ras(bm.astype(np.uint8)).astype(np.uint8)
    except Exception as exc:  # noqa: BLE001 - outline is best-effort
        logger.warning("Brain outline unavailable for %s: %s", upload_id, exc)
        return None


# ── Small in-process LRU cache of finished mesh responses ────────────────────
from collections import OrderedDict  # noqa: E402
import hashlib  # noqa: E402

_MESH_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()
_MESH_CACHE_MAX = 6


def _cache_get(key):
    hit = _MESH_CACHE.get(key)
    if hit is not None:
        _MESH_CACHE.move_to_end(key)
    return hit


def _cache_put(key, value):
    _MESH_CACHE[key] = value
    _MESH_CACHE.move_to_end(key)
    while len(_MESH_CACHE) > _MESH_CACHE_MAX:
        _MESH_CACHE.popitem(last=False)


# ── POST /api/viz/mesh ────────────────────────────────────────────────────────

@router.post("/mesh")
def generate_mesh(
    body: MeshRequest,
    user: dict = Depends(_get_current_user),
) -> dict:
    """
    Generate 3-D GLTF meshes from the real segmentation mask associated with
    ``upload_id``, using Marching Cubes.

    Returns per-class GLTF meshes as well as legacy single-mesh union payload.
    """
    Upload = Query()
    records = database.uploads_table.search((Upload.upload_id == body.upload_id) & (Upload.user_email == user["email"]))
    if not records:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No upload record found with id '{body.upload_id}'.",
        )

    record = records[0]
    seg    = record.get("segmentation", {})

    if not seg:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Upload record has no segmentation data. "
                   "Please re-upload the MRI file first.",
        )

    if not seg.get("tumor_detected"):
        return {
            "status":           "success",
            "upload_id":        body.upload_id,
            "tumor_detected":   False,
            "message":          "No tumour detected — mesh generation skipped.",
            "classes_included": body.classes,
            "classes_skipped":  body.classes,
            "meshes":           {},
            "bbox":             {"min": [-64.0, -64.0, -64.0], "max": [64.0, 64.0, 64.0]},
            "mesh_gltf_b64":    None,
        }

    # Load real segmentation mask array
    logger.info(
        "Generating 3D per-class meshes for upload_id=%s classes=%s level=%.2f step=%d",
        body.upload_id, body.classes, body.level, body.step_size,
    )

    mask = _load_mask_for_upload(body.upload_id)

    # Extract physical voxel spacing if recorded, defaulting to (1.0, 1.0, 1.0)
    raw_spacing = record.get("spacing_mm") or seg.get("spacing_mm") or [1.0, 1.0, 1.0]
    spacing_mm = tuple(float(s) for s in raw_spacing)

    # Cache key includes a digest of the mask itself so a re-run of inference
    # (different mask under the same upload_id) can never serve a stale mesh.
    mask_digest = hashlib.blake2b(mask.tobytes(), digest_size=8).hexdigest()
    cache_key = (
        body.upload_id, mask_digest, tuple(body.classes),
        round(float(body.level), 4), int(body.step_size), spacing_mm,
    )
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    meshes_res = {}
    classes_included = []
    classes_skipped = []
    total_size_kb = 0.0

    # Generate per-class GLTF meshes
    for cls in body.classes:
        class_mask = (mask == cls).astype(np.float32)
        if class_mask.sum() == 0:
            logger.info("Class %d has zero voxels in upload %s — skipping.", cls, body.upload_id)
            classes_skipped.append(cls)
            continue

        try:
            glb_b64, v_count, f_count = _mask_to_gltf_base64(
                class_mask,
                body.level,
                body.step_size,
                center_origin=True,
                spacing_mm=spacing_mm,
            )
            size_kb = round(len(base64.b64decode(glb_b64)) / 1024, 1)
            total_size_kb += size_kb
            classes_included.append(cls)
            meshes_res[str(cls)] = {
                "gltf_b64": glb_b64,
                "vertices": v_count,
                "faces":    f_count,
                "size_kb":  size_kb,
            }
        except HTTPException:
            logger.warning("Marching cubes skipped empty/low-activation class %d", cls)
            classes_skipped.append(cls)


    # Compute tumor centroid and anatomical hemisphere in RAS space
    from app.services.volume_utils import compute_tumor_centroid, compute_hemisphere_side
    tumor_centroid_ras = compute_tumor_centroid(mask)
    hemisphere = None
    centroid_mm = None
    if tumor_centroid_ras is not None:
        from app.services.volume_utils import scale_mesh_vertices
        centroid_mm = scale_mesh_vertices(np.array([tumor_centroid_ras], dtype=np.float32), spacing_mm=spacing_mm)[0].tolist()
        hemi_info = compute_hemisphere_side(tumor_centroid_ras[0], 64.0, spacing_x_mm=spacing_mm[0])
        hemisphere = hemi_info["side"]

    brain_outline = None
    brain_mask = _brain_mask_ras_for_upload(body.upload_id)
    if brain_mask is not None and brain_mask.any():
        try:
            b_b64, b_v, b_f = _mask_to_gltf_base64(
                brain_mask.astype(np.float32), 0.5, 2,
                center_origin=True, spacing_mm=spacing_mm, sigma=1.5,
            )
            brain_outline = {
                "gltf_b64": b_b64,
                "vertices": b_v,
                "faces": b_f,
                "size_kb": round(len(b_b64) * 3 / 4 / 1024, 1),
                "source": "mri_brain_mask",
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning("Brain outline meshing failed for %s: %s", body.upload_id, exc)

    result = {
        "status":           "success",
        "upload_id":        body.upload_id,
        "tumor_detected":   True,
        "brain_outline":    brain_outline,
        "hemisphere":       hemisphere,
        "centroid_mm":      centroid_mm,
        "mask_shape":       list(mask.shape),
        "classes_included": classes_included,
        "classes_skipped":  classes_skipped,
        "iso_level":        body.level,
        "step_size":        body.step_size,
        "meshes":           meshes_res,
        "bbox":             {"min": [-64.0, -64.0, -64.0], "max": [64.0, 64.0, 64.0]},
        "mesh_size_kb":     round(total_size_kb, 1),
        "usage": (
            "Pass per-class meshes.<class_id>.gltf_b64 to GLTFLoader in Three.js: "
            "loader.parse(atob(b64), '', callback)"
        ),
    }
    _cache_put(cache_key, result)
    return result



