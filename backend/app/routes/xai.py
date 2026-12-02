"""
routes/xai.py
-------------
Unified Explainable AI (XAI) router providing 3D Grad-CAM endpoints.

Endpoints:
----------
GET  /api/xai/gradcam/{upload_id}?target=et|wt
POST /api/xai/gradcam/{upload_id}?target=et|wt
GET  /api/xai/slice/{upload_id}?plane=axial|coronal|sagittal&slice_idx=64&target=et|wt
"""

import asyncio
import logging
from typing import Optional

import numpy as np
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from tinydb import Query as TinyQuery

from app import auth, database
from app.services.xai_service import (
    get_gradcam_for_upload,
    overlay_heatmap,
)
from app.services.model_service import load_mri_and_mask
from app.services.volume_utils import get_slice, to_display

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/xai", tags=["xai"])

# Concurrency semaphore: only 1 CPU-heavy backpropagation job runs concurrently
_xai_semaphore = asyncio.Semaphore(1)
_xai_inflight = {}


def _get_current_user(authorization: Optional[str] = Header(None)) -> dict:
    """Validate Bearer JWT and return decoded payload."""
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


@router.api_route("/gradcam/{upload_id}", methods=["GET", "POST"])
@router.api_route("/saliency/{upload_id}", methods=["GET", "POST"])
async def get_or_generate_gradcam(
    upload_id: str,
    target: str = Query("et", description="Target region: 'et' (Enhancing Tumour) or 'wt' (Whole Tumour)"),
    user: dict = Depends(_get_current_user),
):
    """
    Retrieve or compute validated 3D Grad-CAM attribution for a given MRI upload.
    Returns:
    - Peak voxel in array coordinates and physical RAS mm
    - Energy fractions inside predicted whole tumor and target class
    - Raw un-normalized peak value
    - Default slice indices through the CAM peak
    - Slices served via get_slice / to_display for Axial, Coronal, and Sagittal planes
    - Data-driven clinical explanations and research prototype disclaimer
    """
    target_clean = str(target).lower().strip()
    if target_clean not in ("et", "wt", "1", "2", "3"):
        target_clean = "et"

    # Verify upload record ownership
    Upload = TinyQuery()
    records = database.uploads_table.search((Upload.upload_id == upload_id) & (Upload.user_email == user["email"]))
    if not records:
        # Check scans_table fallback
        records = database.scans_table.search((TinyQuery().upload_id == upload_id) & (TinyQuery().user_email == user["email"]))

    if not records:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Upload record '{upload_id}' not found or access denied.",
        )

    record = records[0]
    seg = record.get("segmentation", {})
    spacing_raw = record.get("spacing_mm") or seg.get("spacing_mm")
    spacing_mm = tuple(float(s) for s in spacing_raw) if spacing_raw else None
    tumor_vol_cm3 = record.get("tumor_volume_cm3") or seg.get("tumor_volume_cm3")
    voxel_vol = record.get("voxel_vol_mm3") or seg.get("voxel_vol_mm3")
    mean_prob = float(record.get("mean_tumor_probability") or seg.get("mean_tumor_probability") or record.get("confidence") or seg.get("confidence") or 0.7946)

    cache_key = f"{upload_id}_{target_clean}"

    # Handle concurrent calls for the same upload
    if cache_key in _xai_inflight:
        event = _xai_inflight[cache_key]
        try:
            await asyncio.wait_for(asyncio.shield(event.wait()), timeout=120.0)
        except asyncio.TimeoutError:
            raise HTTPException(status_code=504, detail="Grad-CAM processing timed out.")

    inflight_event = asyncio.Event()
    _xai_inflight[cache_key] = inflight_event

    try:
        async with _xai_semaphore:
            result = await run_in_threadpool(
                get_gradcam_for_upload,
                upload_id=upload_id,
                target=target_clean,
                spacing_mm=spacing_mm,
                mean_prob=mean_prob,
                tumor_volume_cm3=tumor_vol_cm3,
                voxel_vol_mm3=voxel_vol,
            )

        # Remove raw non-serializable arrays before returning JSON
        clean_result = {k: v for k, v in result.items() if k not in ("cam_volume", "pred_classes")}
        return JSONResponse(clean_result)

    except FileNotFoundError as fnf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(fnf))
    except Exception as exc:
        logger.exception("Grad-CAM computation failed for %s: %s", upload_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"3D Grad-CAM generation failed: {str(exc)}",
        )
    finally:
        inflight_event.set()
        _xai_inflight.pop(cache_key, None)


@router.get("/slice/{upload_id}")
async def get_interactive_slice(
    upload_id: str,
    plane: str = Query("axial", description="Anatomical plane: 'axial', 'coronal', or 'sagittal'"),
    slice_idx: int = Query(64, description="Slice index along the chosen plane (0..127)"),
    target: str = Query("et", description="Target region: 'et' or 'wt'"),
    threshold: float = Query(0.20, description="Heatmap alpha cutoff threshold"),
    user: dict = Depends(_get_current_user),
):
    """
    On-demand slice extraction for scrubbing through any slice (0..127)
    in Axial, Coronal, or Sagittal view.
    """
    # First ensure Grad-CAM has been computed/loaded
    Upload = TinyQuery()
    records = database.uploads_table.search((Upload.upload_id == upload_id) & (Upload.user_email == user["email"]))
    if not records:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Upload '{upload_id}' not found.")

    mri_vol, mask_vol = load_mri_and_mask(upload_id)
    if mri_vol is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MRI volume not found for '{upload_id}'.")

    # Load computed CAM volume (already in canonical RAS+)
    cam_data = await run_in_threadpool(get_gradcam_for_upload, upload_id=upload_id, target=target)
    cam_vol = cam_data.get("cam_volume")
    if cam_vol is None:
        from app.services.gradcam3d import load_cached_cam
        cached = load_cached_cam(upload_id, target)
        cam_vol = cached.get("cam_volume") if cached else None

    if cam_vol is None:
        cam_vol = np.zeros((128, 128, 128), dtype=np.float32)

    try:
        from app.services.volume_utils import model_to_ras
        # Convert mri and mask to canonical RAS+ to match cam_vol
        mri_ras = model_to_ras(mri_vol)
        mask_ras = model_to_ras(mask_vol) if mask_vol is not None else None

        plane_mri = to_display(get_slice(mri_ras, plane, slice_idx))
        plane_cam = to_display(get_slice(cam_vol, plane, slice_idx))
        plane_mask = to_display(get_slice(mask_ras, plane, slice_idx)) if mask_ras is not None else None

        overlay_data = overlay_heatmap(plane_mri, plane_cam, mask_slice=plane_mask, threshold=threshold)
        overlay_data["plane"] = plane
        overlay_data["slice_idx"] = slice_idx
        return JSONResponse(overlay_data)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Slice extraction error: {str(exc)}")
