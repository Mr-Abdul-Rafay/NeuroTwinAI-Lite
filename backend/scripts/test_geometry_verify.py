import numpy as np
import matplotlib.pyplot as plt

def get_slice(volume: np.ndarray, plane: str, index: int) -> np.ndarray:
    plane = plane.lower()
    if plane == "axial":
        return volume[:, :, index]
    elif plane == "coronal":
        return volume[:, index, :]
    elif plane == "sagittal":
        return volume[index, :, :]
    else:
        raise ValueError(f"Unknown plane: {plane}. Must be axial, coronal, or sagittal.")

def to_display(slice_2d: np.ndarray) -> np.ndarray:
    # Transpose and invert both axes to align with standard radiological screen view:
    # Top is Superior (or Anterior for axial), Left is Patient Right (or Anterior for sagittal)
    return slice_2d.T[::-1, ::-1]

# 1. Test Synthetic Blob in Right-Anterior-Superior corner:
# Right: X in [90..110]
# Anterior: Y in [90..110]
# Superior: Z in [90..110]
vol = np.zeros((128, 128, 128), dtype=np.float32)
vol[90:110, 90:110, 90:110] = 1.0

ax_disp = to_display(get_slice(vol, "axial", 100))
cor_disp = to_display(get_slice(vol, "coronal", 100))
sag_disp = to_display(get_slice(vol, "sagittal", 100))

# For each display image, check quadrant of peak:
# Quadrants on (128, 128):
# Top-Left: rows 0..63, cols 0..63
# Top-Right: rows 0..63, cols 64..127
# Bottom-Left: rows 64..127, cols 0..63
# Bottom-Right: rows 64..127, cols 64..127

def check_quadrant(img, name):
    r, c = np.unravel_index(np.argmax(img), img.shape)
    is_top = (r < 64)
    is_left = (c < 64)
    quad = f"{'Top' if is_top else 'Bottom'}-{'Left' if is_left else 'Right'}"
    print(f"{name}: peak at row {r}, col {c} -> Quadrant: {quad}")
    assert quad == "Top-Left", f"Expected Top-Left but got {quad}"

check_quadrant(ax_disp, "Axial (Right-Anterior)")
check_quadrant(cor_disp, "Coronal (Right-Superior)")
check_quadrant(sag_disp, "Sagittal (Anterior-Superior)")

# 2. Test Real MRI UP-18004
mri = np.load("data/UP-18004_mri.npy")
# Center slices:
mri_ax = to_display(get_slice(mri, "axial", 70))
mri_cor = to_display(get_slice(mri, "coronal", 70))
mri_sag = to_display(get_slice(mri, "sagittal", 70))

fig, axes = plt.subplots(1, 3, figsize=(12, 4))
axes[0].imshow(mri_ax, cmap="gray")
axes[0].set_title("Axial (Top: Anterior, Left: Right)")

axes[1].imshow(mri_cor, cmap="gray")
axes[1].set_title("Coronal (Top: Superior, Left: Right)")

axes[2].imshow(mri_sag, cmap="gray")
axes[2].set_title("Sagittal (Top: Superior, Left: Anterior)")

plt.tight_layout()
plt.savefig("scripts/output/volume_utils_test.png")
print("Saved scripts/output/volume_utils_test.png")
print("ALL QUADRANT ASSERTIONS PASSED!")
