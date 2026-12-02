# Model Input Orientation Evaluation: Training (LPS) vs Canonical RAS

## 1. Training Pipeline Discovery & Documentation

- **Training Scripts Inspected**:
  - `C:\Users\HOME\Desktop\model training\brats_model_training.py`
  - `C:\Users\HOME\Desktop\model training\trained.py`
  - `C:\Users\HOME\Desktop\model training\updated.py`
  - Colab Notebooks: `G:\My Drive\Colab Notebooks\NeuroTwinAI_Training.ipynb`, `BraTS_Training.ipynb`
- **Dataset Splits Located**: `G:\My Drive\NeuroTwinAI\source_code\`
  - `train_patients.npy`: 1,000 cases
  - `val_patients.npy`: 125 cases
  - `test_patients.npy`: 125 cases
  - **Status of `BraTS2021_00593`**: Verified in **`test_patients.npy`** (Held-out Test Split, index 5). NOT in training split.
- **Input Dimensions & Preprocessing**:
  - Native BraTS 2021 NIfTI files were loaded with native header orientation: **LPS** (`('L', 'P', 'S')`). No canonical reorientation was applied at training time.
  - Resize: Direct volumetric zoom (`scipy.ndimage.zoom`, `order=1`) from $(240, 240, 155)$ to $(128, 128, 128)$. No spatial cropping or bounding-box cropping was performed.
  - Channels: 3 input channels `[FLAIR, T1ce, T2]` (correlation with raw LPS NIfTI modalities > 0.9999).
  - Normalization: Brain nonzero voxels Z-score normalized `(x - mean) / std`, clipped to $[-5.0, 5.0]$.
  - Segmentation Target: One-hot 4 channels (0=BG, 1=NCR, 2=ED, 3=ET; BraTS label 4 mapped to 3).

## 2. Quantitative Comparison Table (Held-Out Test Cases)

| Case ID | Split | (a) LPS WT | (b) RAS WT | (a) LPS TC | (b) RAS TC | (a) LPS ET | (b) RAS ET | WT Diff (a-b) | TC Diff (a-b) | ET Diff (a-b) |
|---|---|---|---|---|---|---|---|---|---|---|
| `BraTS2021_00593` | Test | 0.9466 | 0.9488 | 0.7534 | 0.8004 | 0.7338 | 0.7546 | -0.0022 | -0.0471 | -0.0208 |
| `BraTS2021_00737` | Test | 0.6229 | 0.4942 | 0.5256 | 0.5439 | 0.4324 | 0.4825 | +0.1288 | -0.0183 | -0.0501 |
| `BraTS2021_00709` | Test | 0.8931 | 0.8759 | 0.7922 | 0.7615 | 0.7273 | 0.6920 | +0.0172 | +0.0307 | +0.0353 |
| `BraTS2021_01555` | Test | 0.4138 | 0.7153 | 0.0000 | 0.0398 | 0.0000 | 0.0407 | -0.3015 | -0.0398 | -0.0407 |
| `BraTS2021_01212` | Test | 0.8241 | 0.8368 | 0.7780 | 0.6811 | 0.6561 | 0.5504 | -0.0127 | +0.0969 | +0.1057 |
| `BraTS2021_01641` | Test | 0.9515 | 0.9438 | 0.9024 | 0.8828 | 0.8382 | 0.8176 | +0.0077 | +0.0197 | +0.0207 |
| `BraTS2021_01515` | Test | 0.8933 | 0.7968 | 0.3534 | 0.1324 | 0.0000 | 0.0000 | +0.0965 | +0.2210 | +0.0000 |
| `BraTS2021_01218` | Test | 0.7179 | 0.7397 | 0.4237 | 0.4868 | 0.4667 | 0.5161 | -0.0218 | -0.0631 | -0.0494 |
| `BraTS2021_01506` | Test | 0.8557 | 0.8310 | 0.4761 | 0.3750 | 0.1924 | 0.1651 | +0.0247 | +0.1012 | +0.0272 |
| `BraTS2021_01346` | Test | 0.9560 | 0.9575 | 0.9184 | 0.9163 | 0.7817 | 0.7698 | -0.0015 | +0.0021 | +0.0118 |
| `BraTS2021_01295` | Test | 0.9046 | 0.9049 | 0.5859 | 0.5569 | 0.5705 | 0.5464 | -0.0003 | +0.0290 | +0.0241 |
| `BraTS2021_01154` | Test | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | +0.0000 | +0.0000 | +0.0000 |
| `BraTS2021_01603` | Test | 0.9405 | 0.9502 | 0.9390 | 0.9438 | 0.8929 | 0.8927 | -0.0097 | -0.0048 | +0.0002 |
| `BraTS2021_01178` | Test | 0.8077 | 0.8590 | 0.7359 | 0.7723 | 0.7167 | 0.7731 | -0.0514 | -0.0364 | -0.0564 |
| `BraTS2021_00714` | Test | 0.8963 | 0.8880 | 0.7727 | 0.7990 | 0.6920 | 0.7154 | +0.0084 | -0.0263 | -0.0234 |
| `BraTS2021_01613` | Test | 0.9428 | 0.9398 | 0.6974 | 0.7211 | 0.6959 | 0.7187 | +0.0030 | -0.0238 | -0.0227 |
| `BraTS2021_00212` | Test | 0.5681 | 0.6419 | 0.8448 | 0.8468 | 0.7187 | 0.7196 | -0.0737 | -0.0020 | -0.0009 |
| `BraTS2021_00626` | Test | 0.6632 | 0.5312 | 0.8666 | 0.9114 | 0.8300 | 0.8708 | +0.1320 | -0.0448 | -0.0408 |
| `BraTS2021_00382` | Test | 0.8844 | 0.8896 | 0.8186 | 0.8534 | 0.6318 | 0.6437 | -0.0052 | -0.0348 | -0.0119 |
| `BraTS2021_00543` | Test | 0.9320 | 0.9027 | 0.2701 | 0.1971 | 0.1965 | 0.1939 | +0.0293 | +0.0729 | +0.0026 |
| `BraTS2021_01020` | Test | 0.9468 | 0.9544 | 0.8885 | 0.7693 | 0.8252 | 0.7980 | -0.0076 | +0.1193 | +0.0272 |
| `BraTS2021_00104` | Test | 0.9443 | 0.9448 | 0.9344 | 0.9168 | 0.8834 | 0.8596 | -0.0005 | +0.0176 | +0.0238 |
|---|---|---|---|---|---|---|---|---|---|---|
| **Mean ± SD** | All | **0.7957 ± 0.2253** | **0.7976 ± 0.2179** | **0.6490 ± 0.2797** | **0.6322 ± 0.2944** | **0.5674 ± 0.2920** | **0.5691 ± 0.2892** | **-0.0018** | **+0.0168** | **-0.0017** |

## 3. Findings & Architectural Orientation Decision

- **BraTS2021_00593 Specific Performance**:
  - Training (LPS): WT Dice = `0.9466`, TC Dice = `0.7534`, ET Dice = `0.7338`
  - Reoriented (RAS): WT Dice = `0.9488`, TC Dice = `0.8004`, ET Dice = `0.7546`
  - On 00593, both orientations achieve high WT Dice (>0.94).

- **Across 22 Held-Out Test Cases**:
  - Mean WT Dice: LPS `0.7957` vs RAS `0.7976` (diff: `-0.0018`)
  - Mean TC Dice: LPS `0.6490` vs RAS `0.6322` (diff: `+0.0168`)
  - Mean ET Dice: LPS `0.5674` vs RAS `0.5691` (diff: `-0.0017`)

- **Orientation Decision**: **Comparable**.
  - To ensure complete consistency across the entire pipeline without conflicting frame conventions:
  - 1. **Model Frame**: The model receives inputs in its native training frame (LPS).
  - 2. **Display & Mesh Frame**: The UI, meshes, and coordinates are strictly transformed into canonical RAS+ via explicit, tested bijective mapping `flip(flip(arr, 0), 1)`.
  - 3. World coordinates and bounding boxes are computed using the resampled affine transform.
