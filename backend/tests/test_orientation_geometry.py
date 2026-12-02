"""
test_orientation_geometry.py
-----------------------------
Unit tests verifying Phase 1 geometry, orientation, and voxel spacing scaling.
"""

import numpy as np
import pytest
import nibabel as nib

from app.services.volume_utils import (
    reorient_to_ras,
    get_slice,
    to_display,
    compute_voxel_spacing_and_volume,
    voxel_to_ras_mm,
    get_anatomical_side,
    scale_mesh_vertices,
)


def test_orientation_helper_known_blob_quadrants():
    """
    Build a synthetic volume with a bright blob at the Right-Anterior-Superior corner:
      Right: X in [90..110]
      Anterior: Y in [90..110]
      Superior: Z in [90..110]
    Assert it appears in the expected quadrant (Top-Left) in each plane.
    """
    vol = np.zeros((128, 128, 128), dtype=np.float32)
    vol[90:110, 90:110, 90:110] = 1.0

    ax_slice = to_display(get_slice(vol, "axial", 100))
    cor_slice = to_display(get_slice(vol, "coronal", 100))
    sag_slice = to_display(get_slice(vol, "sagittal", 100))

    for plane_name, disp in [("Axial", ax_slice), ("Coronal", cor_slice), ("Sagittal", sag_slice)]:
        r, c = np.unravel_index(np.argmax(disp), disp.shape)
        assert r < 64, f"{plane_name}: expected row < 64 (Top) but got {r}"
        assert c < 64, f"{plane_name}: expected col < 64 (Left) but got {c}"


def test_volume_spacing_scales_by_eight():
    """
    Feed spacing 1.0/1.0/1.0 vs 2.0/2.0/2.0 and check that voxel volume (and resulting cm3)
    scales by exactly 8.
    """
    orig_shape = (240, 240, 155)
    spacing_1 = (1.0, 1.0, 1.0)
    spacing_2 = (2.0, 2.0, 2.0)

    sp_res1, vol_mm3_1 = compute_voxel_spacing_and_volume(orig_shape, spacing_1)
    sp_res2, vol_mm3_2 = compute_voxel_spacing_and_volume(orig_shape, spacing_2)

    ratio = vol_mm3_2 / vol_mm3_1
    assert abs(ratio - 8.0) < 1e-4, f"Expected 8x volume scaling, got {ratio}"

    # Also verify cm3 scales by 8 for any voxel count
    voxel_count = 5000
    cm3_1 = (voxel_count * vol_mm3_1) / 1000.0
    cm3_2 = (voxel_count * vol_mm3_2) / 1000.0
    assert abs((cm3_2 / cm3_1) - 8.0) < 1e-4


def test_reorient_to_ras():
    """Verify that reorient_to_ras converts non-RAS images to RAS+."""
    data = np.zeros((20, 30, 40), dtype=np.float32)
    # LAS affine: inverted X axis
    affine = np.diag([-1.0, 1.0, 1.0, 1.0])
    img = nib.Nifti1Image(data, affine)
    assert nib.aff2axcodes(img.affine) == ("L", "A", "S")

    img_ras = reorient_to_ras(img)
    assert nib.aff2axcodes(img_ras.affine) == ("R", "A", "S")


def test_anatomical_side_determination():
    """Check that X >= 64 (or X >= 0 mm) yields Right Hemisphere, X < 64 yields Left."""
    assert get_anatomical_side((90, 64, 64)) == "Right Hemisphere"
    assert get_anatomical_side((30, 64, 64)) == "Left Hemisphere"

    # With affine mapping X to negative mm:
    affine = np.eye(4)
    affine[0, 3] = -50.0  # translate center by -50 mm
    assert get_anatomical_side((10, 64, 64), affine=affine) == "Left Hemisphere"


def test_scale_mesh_vertices_centers_at_origin():
    """Check that scale_mesh_vertices centers at [0, 0, 0] with physical spacing."""
    verts = np.array([[64.0, 64.0, 64.0], [0.0, 0.0, 0.0], [128.0, 128.0, 128.0]])
    scaled = scale_mesh_vertices(verts, spacing_mm=(1.5, 1.5, 2.0))
    # Center vertex should map to [0, 0, 0]
    np.testing.assert_allclose(scaled[0], [0.0, 0.0, 0.0], atol=1e-5)
    # Extremes should scale proportionally
    np.testing.assert_allclose(scaled[1], [-64.0 * 1.5, -64.0 * 1.5, -64.0 * 2.0], atol=1e-5)
    np.testing.assert_allclose(scaled[2], [64.0 * 1.5, 64.0 * 1.5, 64.0 * 2.0], atol=1e-5)


def test_left_right_flipping_volume_flips_side_label():
    """B.3 Test: Left-right flipping the volume flips the side label."""
    from app.services.volume_utils import compute_brain_midline, compute_hemisphere_side

    # Create synthetic brain volume symmetric around x=64 [20..108]
    brain = np.zeros((128, 128, 128), dtype=np.float32)
    brain[20:108, 20:108, 20:108] = 1.0

    # Put a lesion in the Right hemisphere (RAS +X = Right, e.g. x=90)
    lesion_x = 90.0
    midline_x, _ = compute_brain_midline(brain)
    res_orig = compute_hemisphere_side(lesion_x, midline_x, spacing_x_mm=1.0)
    assert res_orig["side"] == "Right Hemisphere"
    assert res_orig["signed_distance_mm"] > 10.0

    # Flip volume along X-axis (left-right flip)
    brain_flipped = np.flip(brain, axis=0)
    lesion_x_flipped = 127.0 - lesion_x  # 37.0
    midline_flipped_x, _ = compute_brain_midline(brain_flipped)
    res_flipped = compute_hemisphere_side(lesion_x_flipped, midline_flipped_x, spacing_x_mm=1.0)
    assert res_flipped["side"] == "Left Hemisphere"
    assert res_flipped["signed_distance_mm"] < -10.0


def test_shifting_affine_origin_does_not_change_side_label():
    """B.3 Test: Shifting the affine origin does not change the hemisphere label."""
    from app.services.volume_utils import compute_brain_midline, compute_hemisphere_side, get_anatomical_side

    brain = np.zeros((128, 128, 128), dtype=np.float32)
    brain[20:108, 20:108, 20:108] = 1.0
    lesion_coord = (90.0, 50.0, 50.0)

    # Label using brain midline
    midline_x, _ = compute_brain_midline(brain)
    side_original = compute_hemisphere_side(lesion_coord[0], midline_x, spacing_x_mm=1.0)["side"]
    assert side_original == "Right Hemisphere"

    # Shift affine origin by +500 mm or -1000 mm (arbitrary scanner coordinates)
    affine_shifted_pos = np.eye(4)
    affine_shifted_pos[0, 3] = 500.0
    affine_shifted_neg = np.eye(4)
    affine_shifted_neg[0, 3] = -1000.0

    # get_anatomical_side with volume provided uses brain midline, ignoring arbitrary affine origins
    side_pos = get_anatomical_side(lesion_coord, affine=affine_shifted_pos, volume=brain)
    side_neg = get_anatomical_side(lesion_coord, affine=affine_shifted_neg, volume=brain)

    assert side_pos == "Right Hemisphere"
    assert side_neg == "Right Hemisphere"
    assert side_pos == side_original


def test_resampled_affine_yz_mm_differ_from_indices_when_spacing_not_one():
    """B.3 Test: Y and Z mm differ from array indices when spacing != 1 or affine is scaled."""
    from app.services.volume_utils import compute_resampled_affine, voxel_to_world_mm, voxel_to_ras_mm

    orig_shape = (240, 240, 155)
    target_shape = (128, 128, 128)
    orig_affine = np.diag([1.0, 1.0, 1.0, 1.0])
    orig_affine[0:3, 3] = [10.0, -20.0, 30.0]

    resampled_aff = compute_resampled_affine(orig_affine, orig_shape, target_shape)

    # Pick non-zero voxel indices
    i, j, k = 40.0, 50.0, 60.0
    world_coords = voxel_to_world_mm((i, j, k), resampled_aff)
    ras_coords = voxel_to_ras_mm((i, j, k), affine=orig_affine, orig_shape=orig_shape)

    # Expected: Y_mm = -20.0 + 50.0 * (240/128) = -20.0 + 93.75 = 73.75 != 50.0
    # Expected: Z_mm = 30.0 + 60.0 * (155/128) = 30.0 + 72.656 = 102.66 != 60.0
    assert abs(world_coords[1] - j) > 5.0, f"Expected Y mm ({world_coords[1]}) to differ from index {j}"
    assert abs(world_coords[2] - k) > 5.0, f"Expected Z mm ({world_coords[2]}) to differ from index {k}"
    assert world_coords == ras_coords


def test_midline_spacing_units_and_description():
    """
    Item 1 Test: With spacing 1.875 mm, a 9-voxel offset must report about 16.9 mm
    and a side label ('Right Hemisphere'), and label the midline 'approximate (brain bounding-box centre)'.
    """
    from app.services.volume_utils import compute_hemisphere_side

    midline_x = 64.0
    peak_x = 73.0  # 9-voxel offset
    spacing_x_mm = 1.875

    res = compute_hemisphere_side(peak_x, midline_x, spacing_x_mm=spacing_x_mm)

    # 9 * 1.875 = 16.875 mm (~16.88 mm)
    assert abs(res["signed_distance_mm"] - 16.88) < 0.05
    assert res["side"] == "Right Hemisphere"  # > 10 mm, so not "near midline"
    assert res["midline_description"] == "approximate (brain bounding-box centre)"

    # Test negative 9-voxel offset: -16.88 mm -> "Left Hemisphere"
    peak_left_x = 55.0  # -9 voxel offset
    res_left = compute_hemisphere_side(peak_left_x, midline_x, spacing_x_mm=spacing_x_mm)
    assert abs(res_left["signed_distance_mm"] - (-16.88)) < 0.05
    assert res_left["side"] == "Left Hemisphere"

    # Test small offset with same spacing: 4-voxel offset = 7.5 mm < 10 mm -> "near midline"
    peak_near = 68.0  # 4-voxel offset = 4 * 1.875 = 7.5 mm
    res_near = compute_hemisphere_side(peak_near, midline_x, spacing_x_mm=spacing_x_mm)
    assert res_near["side"] == "near midline"
    assert abs(res_near["signed_distance_mm"] - 7.5) < 0.05


def test_input_orientation_robustness_nibabel_lps():
    """
    Item 4 Test: Synthetic volumes stored in RAS, LPS and LAS converted using
    nibabel orientation tools must produce identical array contents in the LPS frame.
    """
    import nibabel as nib
    from app.services.volume_utils import reorient_to_lps

    # Asymmetric volume
    np.random.seed(12345)
    data_lps = np.arange(24, dtype=np.float32).reshape(2, 3, 4)
    aff_lps = np.diag([-1.0, -1.0, 1.0, 1.0])
    img_lps = nib.Nifti1Image(data_lps, aff_lps)

    # Corresponding RAS volume (flipped along axis 0 and 1)
    data_ras = np.flip(np.flip(data_lps, axis=0), axis=1)
    aff_ras = np.diag([1.0, 1.0, 1.0, 1.0])
    img_ras = nib.Nifti1Image(data_ras, aff_ras)

    # Corresponding LAS volume (flipped along axis 1)
    data_las = np.flip(data_lps, axis=1)
    aff_las = np.diag([-1.0, 1.0, 1.0, 1.0])
    img_las = nib.Nifti1Image(data_las, aff_las)

    _, out_lps, _ = reorient_to_lps(img_lps)
    _, out_ras, _ = reorient_to_lps(img_ras)
    _, out_las, _ = reorient_to_lps(img_las)

    np.testing.assert_array_equal(out_lps, out_ras)
    np.testing.assert_array_equal(out_lps, out_las)

