"""
backend/tests/test_geometry_and_side.py
---------------------------------------
Verifies left/right consistency across:
1. Synthetic volume with marker voxel in LPS frame.
2. Real BraTS2021_00593 loaded through nibabel.
3. Affine world-space verification (independent of ITK-SNAP).
"""

import os
import numpy as np
import nibabel as nib
import pytest

from app.services.volume_utils import (
    model_to_ras,
    model_coords_to_ras,
    to_display,
    get_slice,
    compute_brain_midline,
    compute_hemisphere_side,
    scale_mesh_vertices,
)


def test_synthetic_marker_voxel_consistency():
    """
    In the LPS training/file frame, Axis 0 goes from Right to Left (0=R, 127=L).
    Placing a marker voxel at [80, 64, 64] means:
    - In LPS: index 80 > 64 is on the patient's LEFT.
    - Converted to RAS+ via model_to_ras: x_ras = 127 - 80 = 47 (< 64).
    - Hemisphere label: Left Hemisphere.
    - Radiological display: screen-right (under label 'L').
    - 3D mesh vertices: negative X.
    """
    shape = (128, 128, 128)
    vol_lps = np.zeros(shape, dtype=np.float32)
    vol_lps[80, 64, 64] = 1.0  # Marker on patient left in LPS

    # 1. Unified conversion to RAS+
    vol_ras = model_to_ras(vol_lps)
    marker_ras = model_coords_to_ras((80, 64, 64), shape=shape)
    assert marker_ras == (47.0, 63.0, 64.0)
    assert vol_ras[47, 63, 64] == 1.0

    # 2. Hemisphere derivation in RAS+ (+X = Right, -X = Left)
    midline_x = 63.5
    hemi = compute_hemisphere_side(marker_ras[0], midline_x, spacing_x_mm=1.0)
    assert hemi["side"] == "Left Hemisphere", f"Expected Left Hemisphere, got {hemi['side']}"
    assert hemi["signed_distance_mm"] < 0, "Distance should be negative for Left Hemisphere"

    # 3. 2D Radiological Display: Axial slice at Z=64
    slice_ax = get_slice(vol_ras, "axial", int(marker_ras[2]))
    disp_ax = to_display(slice_ax)
    # In disp_ax: rows = Y (top is Anterior), cols = X (left is Right, right is Left)
    # The marker voxel in disp_ax:
    marker_disp_pos = np.argwhere(disp_ax > 0.5)[0]
    marker_disp_row, marker_disp_col = marker_disp_pos[0], marker_disp_pos[1]
    # Under radiological view, col > 64 is screen-RIGHT (labeled 'L')
    assert marker_disp_col > 64, f"Marker should land on screen-right (>64), got col={marker_disp_col}"

    # 4. 3D Mesh vertices
    verts = np.array([[47.0, 63.0, 64.0]], dtype=np.float32)
    scaled_verts = scale_mesh_vertices(verts, spacing_mm=(1.0, 1.0, 1.0), shape=shape)
    assert scaled_verts[0, 0] < 0.0, f"3D Mesh vertex X should be negative (Left), got {scaled_verts[0, 0]}"


def test_real_00593_affine_and_consistency():
    """
    Test real BraTS2021_00593 files:
    1. Check raw affine and nib.aff2axcodes.
    2. Check world centroid X coordinate.
    3. Verify unified model_to_ras lands centroid on Left Hemisphere across all views.
    """
    seg_path = r"C:\Users\HOME\Desktop\BraTS2021_00593\BraTS2021_00593_seg.nii.gz"
    if not os.path.exists(seg_path):
        pytest.skip(f"00593 segmentation file not found at {seg_path}")

    img = nib.load(seg_path)
    data = img.get_fdata()
    affine = img.affine
    axcodes = nib.aff2axcodes(affine)

    # 1. Independent affine analysis
    assert axcodes == ("L", "P", "S"), f"Expected ('L', 'P', 'S'), got {axcodes}"
    tumor_voxels = np.argwhere(data > 0)
    raw_centroid = tumor_voxels.mean(axis=0)

    # World coordinate = affine @ [i, j, k, 1]
    world_centroid = (affine @ np.append(raw_centroid, 1.0))[:3]
    world_x = world_centroid[0]

    # In canonical NIfTI world coordinates, negative X indicates Left Hemisphere
    assert world_x < 0.0, f"Independent affine verification: world_x={world_x} must be < 0 for Left Hemisphere"
    print(f"\n[Independent Affine] BraTS2021_00593 world_x = {world_x:.2f} mm -> Left Hemisphere confirmed.")

    # 2. Check 128^3 preprocessed LPS coordinates
    lps_cx = raw_centroid[0] * 128.0 / 240.0
    lps_cy = raw_centroid[1] * 128.0 / 240.0
    lps_cz = raw_centroid[2] * 128.0 / 155.0

    # 3. Convert to RAS+
    ras_cx, ras_cy, ras_cz = model_coords_to_ras((lps_cx, lps_cy, lps_cz))
    midline_ras_x = 64.0
    hemi_info = compute_hemisphere_side(ras_cx, midline_ras_x, spacing_x_mm=1.875)

    assert hemi_info["side"] == "Left Hemisphere"
    assert hemi_info["signed_distance_mm"] < 0.0

    # 4. Display column on screen
    # to_display formula: 127 - ras_cx = lps_cx = 73.2 > 64 (Screen-Right under 'L')
    disp_col = 127.0 - ras_cx
    assert disp_col > 64.0, f"Tumour must land on screen-right (col > 64), got {disp_col}"
