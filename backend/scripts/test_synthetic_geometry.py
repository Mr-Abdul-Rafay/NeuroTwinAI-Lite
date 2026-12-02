import numpy as np

def build_test_blob():
    # Volume shape (128, 128, 128)
    # RAS: Axis 0 = X (L->R), Axis 1 = Y (P->A), Axis 2 = Z (I->S)
    vol = np.zeros((128, 128, 128), dtype=np.float32)
    
    # Place a bright blob at Right, Anterior, Superior corner:
    # Right: x in [90..110]
    # Anterior: y in [90..110]
    # Superior: z in [90..110]
    vol[90:110, 90:110, 90:110] = 1.0
    return vol

vol = build_test_blob()
print("Blob created at Right-Anterior-Superior corner.")
