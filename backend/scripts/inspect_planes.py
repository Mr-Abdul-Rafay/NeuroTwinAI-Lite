import os
import numpy as np
import matplotlib.pyplot as plt

mri = np.load('data/UP-18004_mri.npy')
mask = np.load('data/UP-18004_mask.npy')

tumor_coords = np.where(mask > 0)
print(f"Tumor bounding box:")
print(f"  Axis 0: {tumor_coords[0].min()} to {tumor_coords[0].max()} (center {int(tumor_coords[0].mean())})")
print(f"  Axis 1: {tumor_coords[1].min()} to {tumor_coords[1].max()} (center {int(tumor_coords[1].mean())})")
print(f"  Axis 2: {tumor_coords[2].min()} to {tumor_coords[2].max()} (center {int(tumor_coords[2].mean())})")

# Let's save slices through the tumor center for all 3 axes:
c0, c1, c2 = int(tumor_coords[0].mean()), int(tumor_coords[1].mean()), int(tumor_coords[2].mean())

fig, axes = plt.subplots(2, 3, figsize=(15, 10))
axes[0, 0].imshow(mri[c0, :, :], cmap='gray', origin='lower')
axes[0, 0].set_title(f"Axis 0 = {c0} (origin=lower)")
axes[0, 1].imshow(mri[:, c1, :], cmap='gray', origin='lower')
axes[0, 1].set_title(f"Axis 1 = {c1} (origin=lower)")
axes[0, 2].imshow(mri[:, :, c2], cmap='gray', origin='lower')
axes[0, 2].set_title(f"Axis 2 = {c2} (origin=lower)")

axes[1, 0].imshow(mri[c0, :, :], cmap='gray', origin='upper')
axes[1, 0].set_title(f"Axis 0 = {c0} (origin=upper)")
axes[1, 1].imshow(mri[:, c1, :], cmap='gray', origin='upper')
axes[1, 1].set_title(f"Axis 1 = {c1} (origin=upper)")
axes[1, 2].imshow(mri[:, :, c2], cmap='gray', origin='upper')
axes[1, 2].set_title(f"Axis 2 = {c2} (origin=upper)")

plt.tight_layout()
os.makedirs("scripts/output", exist_ok=True)
plt.savefig("scripts/output/slices_check.png")
print("Saved scripts/output/slices_check.png")
