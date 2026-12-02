import numpy as np

mri = np.load('data/UP-18004_mri.npy')
# Let's inspect intensity profiles along each axis
# The neck/skull base has characteristic spinal cord/cerebellum vs superior cortical surface
print("Axis means along axis 0:", [round(float(np.mean(mri[i, :, :] > -1)), 2) for i in range(0, 128, 16)])
print("Axis means along axis 1:", [round(float(np.mean(mri[:, i, :] > -1)), 2) for i in range(0, 128, 16)])
print("Axis means along axis 2:", [round(float(np.mean(mri[:, :, i] > -1)), 2) for i in range(0, 128, 16)])

# Check ventricles (dark CSF fluid in center of brain):
# In axial view (Z = const), ventricles are central butterfly/horns shape in X-Y.
# In coronal view (Y = const), ventricles are vertical slit/horns in X-Z.
# In sagittal view (X = const), ventricles are C-shaped lateral ventricle in Y-Z.
print("\nChecking middle slice features:")
# Let's analyze slice at axis 2 = 64:
# If axis 2 is Z (Axial / Inferior-Superior):
# X is L-R, Y is A-P
s_z = mri[:, :, 71]
# If axis 0 is X (Sagittal / Left-Right):
s_x = mri[81, :, :]
# If axis 1 is Y (Coronal / Anterior-Posterior):
s_y = mri[:, 71, :]

print(f"s_z shape: {s_z.shape}")
print(f"s_x shape: {s_x.shape}")
print(f"s_y shape: {s_y.shape}")
