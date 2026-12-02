"""
volume_utils.py
---------------
Single source of truth for 3D volumetric orientation, slicing, display mapping,
and physical geometry / spacing calculations.

Conventions:
------------
1. Canonical Reference Frame:
   All volumes are standardized to Right-Anterior-Superior (RAS+):
   - Axis 0 (X): Left (-) to Right (+)
   - Axis 1 (Y): Posterior (-) to Anterior (+)
   - Axis 2 (Z): Inferior (-) to Superior (+)

2. Anatomical Slicing:
   - Axial plane    : slices along Axis 2 (Z = const) -> (X, Y) plane
   - Coronal plane  : slices along Axis 1 (Y = const) -> (X, Z) plane
   - Sagittal plane : slices along Axis 0 (X = const) -> (Y, Z) plane

3. Display Transform (to_display):
   Maps 2D slice arrays to standard radiological screen display:
   - Axial   : Top is Anterior (A), Left is Patient Right (R)
   - Coronal : Top is Superior (S), Left is Patient Right (R)
   - Sagittal: Top is Superior (S), Left is Anterior (A, facing left)
   Transformation: display_img = slice_2d.T[::-1, ::-1]
"""

import logging
from typing import Optional, Tuple, Union
import numpy as np

logger = logging.getLogger(__name__)


def model_to_ras(vol: np.ndarray) -> np.ndarray:
    """
    Single source of truth for converting 3D or 4D volumes from the model training
    frame (LPS) to the canonical RAS+ frame.
    - Axis 0: Left (L) -> Right (R) via flip along axis 0
    - Axis 1: Posterior (P) -> Anterior (A) via flip along axis 1
    - Axis 2: Superior (S) -> Superior (S) unchanged
    """
    if vol.ndim == 3:
        return vol[::-1, ::-1, :].copy()
    elif vol.ndim == 4:
        return vol[::-1, ::-1, :, :].copy()
    else:
        raise ValueError(f"Expected 3D or 4D array, got ndim={vol.ndim}")


def model_coords_to_ras(
    coords: Tuple[float, float, float],
    shape: Tuple[int, int, int] = (128, 128, 128),
) -> Tuple[float, float, float]:
    """
    Convert (i_lps, j_lps, k_lps) voxel coordinates in model frame (LPS)
    to canonical RAS+ voxel coordinates:
    x_ras = (shape[0] - 1) - i_lps
    y_ras = (shape[1] - 1) - j_lps
    z_ras = k_lps
    """
    return (
        float(shape[0] - 1 - coords[0]),
        float(shape[1] - 1 - coords[1]),
        float(coords[2]),
    )


def ras_coords_to_model(
    coords: Tuple[float, float, float],
    shape: Tuple[int, int, int] = (128, 128, 128),
) -> Tuple[float, float, float]:
    """
    Convert canonical RAS+ voxel coordinates back to model frame (LPS).
    """
    return (
        float(shape[0] - 1 - coords[0]),
        float(shape[1] - 1 - coords[1]),
        float(coords[2]),
    )


def reorient_to_ras(img):
    """
    Reorient a nibabel spatial image to canonical RAS+ orientation.
    Applied prior to resampling or resizing.

    Parameters
    ----------
    img : nibabel.spatialimages.SpatialImage
        Loaded NIfTI image.

    Returns
    -------
    nibabel.spatialimages.SpatialImage
        Reoriented image with affine corresponding to RAS+ axes.
    """
    import nibabel as nib
    try:
        current_codes = nib.aff2axcodes(img.affine)
        if current_codes != ("R", "A", "S"):
            logger.info("Reorienting NIfTI volume from %s to RAS+ ...", current_codes)
            img = nib.as_closest_canonical(img)
        return img
    except Exception as exc:
        logger.warning("Could not reorient image with as_closest_canonical: %s. Using original.", exc)
        return img


def reorient_to_lps(img):
    """
    Explicitly convert any nibabel spatial image to LPS (Left-Posterior-Superior) training frame
    using nibabel orientation tools:
    1. io_orientation(img.affine)
    2. axcodes2ornt(('L', 'P', 'S'))
    3. ornt_transform(orig_ornt, target_ornt)
    4. apply_orientation(data, transform)

    Parameters
    ----------
    img : nibabel.spatialimages.SpatialImage
        Loaded NIfTI image in any arbitrary orientation (e.g. RAS, LAS, LPS).

    Returns
    -------
    new_img : nibabel.Nifti1Image
        Image reoriented to LPS.
    lps_data : np.ndarray
        3D or 4D array in LPS coordinates.
    lps_affine : np.ndarray
        Affine matrix corresponding to the LPS array.
    """
    import nibabel as nib
    from nibabel.orientations import io_orientation, axcodes2ornt, ornt_transform, apply_orientation, inv_ornt_aff

    data = img.get_fdata(dtype=np.float32)
    affine = img.affine
    orig_ornt = io_orientation(affine)
    target_ornt = axcodes2ornt(('L', 'P', 'S'))
    transform = ornt_transform(orig_ornt, target_ornt)

    lps_data = apply_orientation(data, transform)
    lps_affine = affine @ inv_ornt_aff(transform, data.shape)
    new_img = nib.Nifti1Image(lps_data, lps_affine, img.header)
    return new_img, lps_data, lps_affine


def preprocess_raw_modality(volume: np.ndarray, target_shape: Tuple[int, int, int] = (128, 128, 128)) -> np.ndarray:
    """
    Canonical preprocessing matching the BraTS2021 training pipeline:
    1. Normalise each raw modality first (Z-score using brain foreground > 0, clip to [-5.0, 5.0]).
    2. Resample to target_shape (128, 128, 128) via 3D spline interpolation (zoom order=1).
    """
    from scipy.ndimage import zoom
    brain_mask = volume > 0
    if np.any(brain_mask):
        mean = float(volume[brain_mask].mean())
        std = float(volume[brain_mask].std())
        normed = (volume - mean) / (std + 1e-8) if std > 0 else (volume - mean)
    else:
        normed = volume - float(volume.mean())
    clipped = np.clip(normed, -5.0, 5.0).astype(np.float32)

    if clipped.shape[:3] != target_shape:
        factors = tuple(t / s for t, s in zip(target_shape, clipped.shape[:3]))
        resampled = zoom(clipped, factors, order=1).astype(np.float32)
    else:
        resampled = clipped
    return resampled


def preprocess_multimodal_mri(
    flair: np.ndarray,
    t1ce: Optional[np.ndarray] = None,
    t2: Optional[np.ndarray] = None,
    target_shape: Tuple[int, int, int] = (128, 128, 128),
) -> np.ndarray:
    """
    Preprocess FLAIR, T1ce, and T2 to canonical shape (128, 128, 128, 3).
    """
    f_proc = preprocess_raw_modality(flair, target_shape)
    c_proc = preprocess_raw_modality(t1ce, target_shape) if t1ce is not None else f_proc.copy()
    t_proc = preprocess_raw_modality(t2, target_shape) if t2 is not None else f_proc.copy()
    return np.stack([f_proc, c_proc, t_proc], axis=-1).astype(np.float32)


def get_slice(volume: np.ndarray, plane: str, index: int) -> np.ndarray:
    """
    Extract a 2D slice along the documented anatomical axis for a 128^3 RAS volume.

    Parameters
    ----------
    volume : np.ndarray
        3D array with shape (128, 128, 128).
    plane : str
        One of {"axial", "coronal", "sagittal"}.
    index : int
        Slice index along the corresponding axis (0 to 127).

    Returns
    -------
    np.ndarray
        2D slice of shape (128, 128).
    """
    if volume.ndim == 4:
        volume = volume[..., 0]
    plane_lower = plane.lower().strip()
    idx = max(0, min(int(index), volume.shape[0] - 1))

    if plane_lower == "axial":
        # Slices along Axis 2 (Z: Inferior -> Superior)
        return volume[:, :, idx]
    elif plane_lower == "coronal":
        # Slices along Axis 1 (Y: Posterior -> Anterior)
        return volume[:, idx, :]
    elif plane_lower == "sagittal":
        # Slices along Axis 0 (X: Left -> Right)
        return volume[idx, :, :]
    else:
        raise ValueError(f"Unknown plane '{plane}'. Must be 'axial', 'coronal', or 'sagittal'.")


def to_display(slice_2d: np.ndarray) -> np.ndarray:
    """
    Transform an extracted anatomical 2D slice into standard radiological screen view:
    - Axial: Top = Anterior, Left = Patient Right
    - Coronal: Top = Superior, Left = Patient Right
    - Sagittal: Top = Superior, Left = Anterior (front facing left)

    Formula: slice_2d.T[::-1, ::-1]

    Parameters
    ----------
    slice_2d : np.ndarray
        2D slice array of shape (H, W).

    Returns
    -------
    np.ndarray
        Transformed 2D slice array ready for image export / display.
    """
    return slice_2d.T[::-1, ::-1]


def compute_voxel_spacing_and_volume(
    orig_shape: Tuple[int, int, int],
    orig_spacing: Tuple[float, float, float],
    target_shape: Tuple[int, int, int] = (128, 128, 128),
) -> Tuple[Tuple[float, float, float], float]:
    """
    Compute real-world physical voxel spacing and voxel volume for the resized volume.

    Voxel spacing along axis i:
        spacing_i = (orig_shape_i * orig_spacing_i) / target_shape_i (in mm)
    Voxel volume:
        voxel_vol_mm3 = spacing_0 * spacing_1 * spacing_2 (in mm³)

    Parameters
    ----------
    orig_shape : tuple of 3 ints
        Original scan dimensions (e.g. (240, 240, 155)).
    orig_spacing : tuple of 3 floats
        Original NIfTI zooms/spacing in mm (e.g. (1.0, 1.0, 1.0)).
    target_shape : tuple of 3 ints
        Resized volume dimensions (default (128, 128, 128)).

    Returns
    -------
    spacing_mm : tuple of 3 floats
        Per-axis physical voxel dimensions (mm) in the 128^3 grid.
    voxel_vol_mm3 : float
        Physical volume of one voxel in mm³.
    """
    spacing_mm = tuple(
        float(s_orig * dim_orig / dim_target)
        for s_orig, dim_orig, dim_target in zip(orig_spacing, orig_shape, target_shape)
    )
    voxel_vol_mm3 = float(spacing_mm[0] * spacing_mm[1] * spacing_mm[2])
    return spacing_mm, voxel_vol_mm3


def compute_resampled_affine(
    orig_affine: Union[np.ndarray, list],
    orig_shape: Tuple[int, int, int],
    target_shape: Tuple[int, int, int] = (128, 128, 128),
) -> np.ndarray:
    """
    Compute resampled affine matrix for target shape (128^3).
    resampled_affine is the original affine with each axis column scaled by orig_shape / target_shape.
    
    Parameters
    ----------
    orig_affine : array_like, shape (4, 4)
        Original NIfTI scan affine matrix.
    orig_shape : tuple of 3 ints
        Original dimensions of the scan (e.g. (240, 240, 155)).
    target_shape : tuple of 3 ints
        Resampled grid dimensions (default (128, 128, 128)).
        
    Returns
    -------
    np.ndarray, shape (4, 4)
        Resampled affine matrix.
    """
    aff = np.array(orig_affine, dtype=np.float64).copy()
    if aff.shape != (4, 4):
        aff = np.eye(4, dtype=np.float64)
    for axis in range(3):
        scale = float(orig_shape[axis]) / float(target_shape[axis])
        aff[:, axis] *= scale
    return aff


def voxel_to_world_mm(
    voxel_coords: Tuple[float, float, float],
    resampled_affine: Union[np.ndarray, list],
) -> Tuple[float, float, float]:
    """
    Compute real-world physical coordinates from voxel indices in target grid:
    world_coord = resampled_affine @ [i, j, k, 1].
    
    Parameters
    ----------
    voxel_coords : tuple of 3 floats
        Voxel indices [i, j, k] in the target grid.
    resampled_affine : array_like, shape (4, 4)
        Resampled affine matrix where columns are scaled by orig_shape / 128.
        
    Returns
    -------
    tuple of 3 floats
        Physical world coordinates in mm (X, Y, Z).
    """
    aff = np.array(resampled_affine, dtype=np.float64)
    v = np.array([float(voxel_coords[0]), float(voxel_coords[1]), float(voxel_coords[2]), 1.0], dtype=np.float64)
    world = (aff @ v)[:3]
    return tuple(float(round(val, 2)) for val in world)


def voxel_to_ras_mm(
    voxel_coords: Tuple[float, float, float],
    affine: Optional[Union[np.ndarray, list]] = None,
    shape: Tuple[int, int, int] = (128, 128, 128),
    spacing: Optional[Tuple[float, float, float]] = None,
    orig_shape: Optional[Tuple[int, int, int]] = None,
) -> Tuple[float, float, float]:
    """
    Convert (i, j, k) voxel indices in the 128^3 volume to physical coordinates in mm (RAS).
    World coordinates are computed as: resampled_affine @ [i, j, k, 1].
    Y and Z will not equal array indices when spacing != 1 or affine is scaled.
    """
    i, j, k = float(voxel_coords[0]), float(voxel_coords[1]), float(voxel_coords[2])
    if affine is not None:
        aff = np.array(affine, dtype=np.float64).copy()
        if aff.shape == (4, 4):
            if orig_shape is not None:
                aff = compute_resampled_affine(aff, orig_shape, shape)
            v = np.array([i, j, k, 1.0], dtype=np.float64)
            world = (aff @ v)[:3]
            return tuple(float(round(val, 2)) for val in world)

    sp = spacing if spacing is not None else (1.0, 1.0, 1.0)
    # Physical spacing scaled:
    return tuple(float(round(val, 2)) for val in (i * sp[0], j * sp[1], k * sp[2]))


def compute_brain_midline(ras_volume: np.ndarray) -> Tuple[float, float]:
    """
    Compute the brain midline from the nonzero brain mask in the RAS array:
    1. Midpoint of its X extent: (min_x + max_x) / 2.0
    2. Centroid of the nonzero brain mask along X as a cross-check.

    Parameters
    ----------
    ras_volume : np.ndarray
        3D or 4D volume in canonical RAS+ orientation.

    Returns
    -------
    midline_x : float
        Midpoint of X extent.
    centroid_x : float
        Centroid of nonzero brain mask along X.
    """
    if ras_volume.ndim == 4:
        brain_mask = np.any([ras_volume[..., c] > (np.min(ras_volume[..., c]) + 1e-4) for c in range(ras_volume.shape[-1])], axis=0)
    else:
        min_val = float(np.min(ras_volume))
        brain_mask = (ras_volume > (min_val + 1e-4)) if min_val < 0 else (ras_volume > 0)

    if not np.any(brain_mask):
        return 63.5, 63.5

    x_indices = np.where(brain_mask)[0]
    min_x = float(np.min(x_indices))
    max_x = float(np.max(x_indices))
    midline_x = (min_x + max_x) / 2.0
    centroid_x = float(np.mean(x_indices))
    return midline_x, centroid_x


def compute_hemisphere_side(
    x_voxel: float,
    midline_x: float,
    spacing_x_mm: float = 1.0,
    resampled_affine: Optional[Union[np.ndarray, list]] = None,
) -> dict:
    """
    Derive anatomical hemisphere relative to the brain midline in RAS space (+X = Right):
    Midline is the approximate brain bounding-box centre.
    
    Physical distance to midline:
        delta_x = (x_voxel - midline_x)
        signed_distance_mm = delta_x * spacing_x_mm
    where spacing_x_mm is derived from the resampled affine (norm of column 0) or passed directly.
    
    If |signed_distance_mm| < 10.0 mm: output "near midline".
    Otherwise: "Right Hemisphere" if signed_distance_mm > 0 else "Left Hemisphere".

    Do NOT use the sign of the world X coordinate because BraTS affine origins are arbitrary.
    """
    if resampled_affine is not None:
        aff = np.array(resampled_affine, dtype=np.float64)
        if aff.shape == (4, 4):
            spacing_x_mm = float(np.linalg.norm(aff[:3, 0]))

    delta_x = float(x_voxel - midline_x)
    signed_distance_mm = delta_x * float(spacing_x_mm)

    if abs(signed_distance_mm) < 10.0:
        side_label = "near midline"
    elif signed_distance_mm > 0:
        side_label = "Right Hemisphere"
    else:
        side_label = "Left Hemisphere"

    return {
        "side": side_label,
        "signed_distance_mm": round(signed_distance_mm, 2),
        "midline_x": round(midline_x, 2),
        "midline_description": "approximate (brain bounding-box centre)",
        "coord_x": round(x_voxel, 2),
        "spacing_x_mm": round(float(spacing_x_mm), 4),
    }


def compute_tumor_centroid(mask: np.ndarray) -> Optional[Tuple[float, float, float]]:
    """
    Compute centroid (cx, cy, cz) of the predicted whole tumor (mask > 0).
    """
    tumor_voxels = np.where(mask > 0)
    if len(tumor_voxels[0]) == 0:
        return None
    cx = float(np.mean(tumor_voxels[0]))
    cy = float(np.mean(tumor_voxels[1]))
    cz = float(np.mean(tumor_voxels[2]))
    return (round(cx, 2), round(cy, 2), round(cz, 2))


def get_anatomical_side(
    voxel_coords: Tuple[float, float, float],
    affine: Optional[np.ndarray] = None,
    shape: Tuple[int, int, int] = (128, 128, 128),
    midline_x: Optional[float] = None,
    spacing_x_mm: float = 1.0,
    volume: Optional[np.ndarray] = None,
) -> str:
    """
    Derive anatomical side (Left Hemisphere, Right Hemisphere, or near midline)
    from RAS array coordinates relative to the brain midline.
    """
    x = float(voxel_coords[0])
    if midline_x is None:
        if volume is not None:
            midline_x, _ = compute_brain_midline(volume)
        else:
            midline_x = shape[0] / 2.0

    res = compute_hemisphere_side(x, midline_x, spacing_x_mm)
    return res["side"]


def scale_mesh_vertices(
    verts: np.ndarray,
    spacing_mm: Tuple[float, float, float] = (1.0, 1.0, 1.0),
    shape: Tuple[int, int, int] = (128, 128, 128),
) -> np.ndarray:
    """
    Scale Marching Cubes mesh vertices from voxel coordinates to real-world mm,
    centered at spatial origin [0, 0, 0].

    Parameters
    ----------
    verts : np.ndarray
        Vertex array of shape (N, 3).
    spacing_mm : tuple of 3 floats
        Physical dimensions per voxel along (X, Y, Z).
    shape : tuple of 3 ints
        Volume shape (default (128, 128, 128)).

    Returns
    -------
    np.ndarray
        Centered and physically scaled vertex array of shape (N, 3).
    """
    center = np.array([shape[0] / 2.0, shape[1] / 2.0, shape[2] / 2.0], dtype=np.float32)
    scales = np.array(spacing_mm, dtype=np.float32)
    return (verts - center) * scales


def compute_mean_tumor_probability(probs: np.ndarray, mask: np.ndarray) -> float:
    """
    Compute mean predicted tumor probability across model-predicted Whole Tumour
    (Classes 1-3) voxels: mean of winning class probability probs[mask > 0].max(axis=-1).
    If no tumor is detected (mask == 0), returns mean background probability.
    
    Parameters
    ----------
    probs : np.ndarray
        Softmax probability tensor of shape (D, H, W, 4) or (1, D, H, W, 4).
    mask : np.ndarray
        Predicted integer segmentation mask of shape (D, H, W).
        
    Returns
    -------
    float
        Mean predicted probability in range [0.0, 1.0].
    """
    if probs.ndim == 5:
        probs = probs[0]
    if np.any(mask > 0):
        return float(round(float(probs[mask > 0].max(axis=-1).mean()), 4))
    return float(round(float(probs[mask == 0][:, 0].mean()), 4))


