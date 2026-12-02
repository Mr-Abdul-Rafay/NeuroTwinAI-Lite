# Quantitative Evaluation & Validation: 3D Grad-CAM Pipeline

**Date:** 2026-10-17  
**Pipeline Equivalence:** The evaluation pipeline equals the app pipeline (shared preprocessor `preprocess_multimodal_mri` in `volume_utils.py` and shared `compute_gradcam3d` in `gradcam3d.py`).  
**Evaluated Cohorts:** Validation Subset ($N=20$ cases from `val_patients.npy`), Test Cohort ($N=50$ cases processed from `test_patients.npy`, 49 evaluated with positive target prediction).  
**Partition Isolation Audit:** Zero overlap verified between `train_patients.npy` (1,000 cases), `val_patients.npy` (125 cases), and `test_patients.npy` (125 cases).  
**Pipeline Configuration:** Brain-masked 3D Grad-CAM evaluated strictly against ground truth.  

---

## 1. Experimental Split & Target Layer Selection

- **Training Split**: 1,000 cases (`train_patients.npy`). None evaluated here.
- **Validation Subset (Target Layer Selection)**: 20 held-out cases from `val_patients.npy` (0 overlap with training).
- **Test Cohort (Final Benchmarking)**: 50 held-out cases from `test_patients.npy` (0 overlap with training and validation).
- **Audit Verification**: Overlap between all partitions is strictly 0.

### Target Layer Selection (Validation Cohort, N=20)

Measured directly from the loaded model architecture:
- `conv3d_70` output shape: `(None, 32, 32, 32, 64)` $\rightarrow 32^3$
- `conv3d_72` output shape: `(None, 64, 64, 64, 32)` $\rightarrow 64^3$
- `conv3d_74` output shape: `(None, 128, 128, 128, 16)` $\rightarrow 128^3$

| Decoder Layer | Spatial Dimensions | Pointing Game (GT WT) | Mean Mass in GT Tumor | Brain Enrichment |
|---|:---:|:---:|:---:|:---:|
| `conv3d_70` | $32^3$ | 90.0% | 38.5% | 10.07x |
| `conv3d_72` | $64^3$ | **100.0%** | **53.7%** | **13.80x** |
| `conv3d_74` | $128^3$ | 100.0% | 25.4% | 5.15x |

**Decision**: Notice that both **`conv3d_72`** and **`conv3d_74`** tie at 100.0% pointing-game accuracy on the validation cohort ($N=20$); the selection of **`conv3d_72`** rests decisively on its substantially higher CAM mass inside the ground-truth tumor ($53.7\%$ vs $25.4\%$) and superior tumor enrichment ratio ($13.80\text{x}$ vs $5.15\text{x}$).

---

## 2. Test Cohort Accounting & Case Exclusion (50 Cases)

| Status | Count | Cases | Reason |
|---|:---:|---|---|
| **Evaluated Cases (`ok`)** | **49** | 49 cases including `BraTS2021_00593` | Positive predicted whole tumor volume ($> 0$ voxels) |
| **Cases with No Predicted Target Region** | **1** | `BraTS2021_00331` | Model predicted 0 WT voxels (missed deep lesion below threshold); no target region exists for WT Grad-CAM computation |

> [!IMPORTANT]
> **Conditional vs. Unconditional Metrics:** Pointing-game and attribution localization metrics are reported both conditionally (on cases where the model predicted a tumor, $N=49$) and unconditionally across all $N=50$ cases:
> - **Conditional Pointing Game Accuracy (N=49)**: **97.96% ± 14.29%** (48/49 hits, Exact Binomial 95% CI: [89.15%, 99.95%], Bootstrap 95% CI: [93.88%, 100.00%]).
> - **Unconditional Pointing Game Accuracy (N=50)**: **96.00% ± 19.79%** (48/50 hits, Exact Binomial 95% CI: [86.29%, 99.51%], treating cases with 0 predicted voxels as non-hits).
> - **Missed Whole Tumor Cases (Conditional)**: `BraTS2021_01154`.
> - **Missed Tumor Core Cases (Conditional)**: 10 cases where peak localized to edema (`BraTS2021_01555`, `BraTS2021_01506`, `BraTS2021_01154`, `BraTS2021_00212`, `BraTS2021_00543`, `BraTS2021_00787`, `BraTS2021_01513`, `BraTS2021_00630`, `BraTS2021_01279`, `BraTS2021_00155`).

---

## 3. Quantitative Localization Metrics (Test Cohort, N=49)

Evaluated targeting `conv3d_72` across 49 held-out test cases with positive predicted target regions. Records preserved in `docs/xai_eval_per_case.csv`.

| Metric | Measured Mean ± SD | Median | 95% Bootstrap CI | Exact Binomial 95% CI | Notes / Ground-Truth Standard |
|---|:---:|:---:|:---:|:---:|---|
| **Pointing Game (vs Ground Truth WT)** | **97.96% ± 14.29%** | 100.0% | [93.88%, 100.00%] | [89.15%, 99.95%] | CAM argmax peak inside GT WT mask (48/49 hits) |
| **Pointing Game (vs Ground Truth TC)** | **79.59% ± 40.72%** | 100.0% | [67.35%, 89.80%] | [65.66%, 89.76%] | CAM argmax peak inside GT TC core (39/49 hits) |
| **Peak-to-GT Nearest Distance (mm)** | **0.05 ± 0.32 mm** | 0.00 mm | [0.00, 0.14] mm | N/A | Distance from CAM peak to nearest GT tumor voxel (0 if hit) |
| **CAM Mass in GT Tumor** | **57.22% ± 17.49%** | 62.99% | [52.17%, 61.83%] | N/A | Total CAM mass inside expert ground-truth lesion |
| **CAM Mass within 5 mm of GT** | **70.37% ± 14.18%** | 73.66% | [66.39%, 74.07%] | N/A | Total CAM mass within 5 mm Euclidean margin of GT lesion |
| **CAM Mass within 10 mm of GT** | **77.78% ± 12.86%** | 81.70% | [74.18%, 81.23%] | N/A | Total CAM mass within 10 mm Euclidean margin of GT lesion |
| **CAM Mass in Brain Mask** | **94.79% ± 5.17%** | 96.00% | [93.31%, 96.13%] | N/A | Total CAM mass inside intracranial compartment (strictly 0 outside) |
| **Tumor Enrichment Ratio** | **11.72x ± 6.34x** | 9.51x | [9.99x, 13.50x] | N/A | Ratio of CAM mass density in tumor relative to background brain |

---

## 4. Deletion Sensitivity Tests: Stratified Matched Budgets (k ∈ {5, 10, 25, 50} Blocks)

> [!NOTE]
> **Methodological Context:** The deletion test is an **input-perturbation sanity check**, not causal proof of biological mechanism. Artificial block deletion introduces sharp high-frequency edges. To ensure rigorous, unbiased benchmarking, cases are **stratified by tumor pool size** ($P_{tumor} \ge k$), reporting only cases with sufficient tumor volume for each budget $k$. We report the **paired per-case difference** (CAM top-k drop minus random-in-tumor drop) with 95% bootstrap confidence intervals.

### Tumor Pool Size Distribution across Evaluated Cases (N=49)
- **Mean ± SD**: **114.1 ± 235.0 blocks** ($8^3$ voxels per block)
- **Median (IQR)**: **85.0 blocks** (25th percentile: 48.0, 75th percentile: 117.0)
- **Range**: Min = 0 blocks, Max = 1697 blocks

### Stratified Matched Deletion Response Table (% Drop in Predicted Target Volume)

Cases are excluded at each budget $k$ if their tumour pool is smaller than $k$:
- **Budget $k=5$**: **48 eligible cases** (1 excluded because tumour pool $< 5$ blocks)
- **Budget $k=10$**: **47 eligible cases** (2 excluded because tumour pool $< 10$ blocks)
- **Budget $k=25$**: **42 eligible cases** (7 excluded because tumour pool $< 25$ blocks)
- **Budget $k=50$**: **36 eligible cases** (13 excluded because tumour pool $< 50$ blocks)

| Budget (k) | Eligible Cases | Cases Excluded (Pool < k) | Condition | Perturbation Target | Mean ± SD Drop (%) | Median (%) | 95% Bootstrap CI | Paired Diff (CAM − RandTumor) [95% CI] | Ratio (CAM / Rand) |
|:---:|:---:|:---:|---|---|:---:|:---:|:---:|:---:|:---:|
| **k = 5** | $N=48$ | 1 excluded | CAM Top-k (Zero) | CAM Peak Blocks | **20.25% ± 24.48%** | 9.05% | [13.84%, 27.58%] | **+8.06% ± 14.14%** [+4.47%, +12.50%] | **1.66x** |
| **k = 5** | $N=48$ | 1 excluded | Random Tumor (Zero, 5 seeds) | Random Inside Tumor | **12.20% ± 18.18%** | 5.64% | [7.73%, 17.70%] | — | — |
| **k = 5** | $N=48$ | 1 excluded | Random Brain (Zero, 5 seeds) | Random Inside Brain | **0.49% ± 0.43%** | 0.44% | [0.38%, 0.62%] | — | — |
| **k = 5** | $N=48$ | 1 excluded | CAM Top-k (Brain-Mean) | CAM Peak Blocks | **21.35% ± 25.21%** | 9.56% | [14.73%, 28.90%] | **+8.63% ± 14.49%** [+4.94%, +13.22%] | — |
| **k = 5** | $N=48$ | 1 excluded | Random Tumor (Brain-Mean, 5 seeds) | Random Inside Tumor | **12.73% ± 18.56%** | 5.94% | [8.14%, 18.35%] | — | — |
| **k = 10** | $N=47$ | 2 excluded | CAM Top-k (Zero) | CAM Peak Blocks | **34.84% ± 29.72%** | 23.46% | [26.62%, 43.78%] | **+15.71% ± 15.76%** [+11.30%, +20.50%] | **1.82x** |
| **k = 10** | $N=47$ | 2 excluded | Random Tumor (Zero, 5 seeds) | Random Inside Tumor | **19.13% ± 21.64%** | 10.89% | [13.35%, 25.86%] | — | — |
| **k = 10** | $N=47$ | 2 excluded | Random Brain (Zero, 5 seeds) | Random Inside Brain | **1.34% ± 1.71%** | 0.79% | [0.91%, 1.87%] | — | — |
| **k = 10** | $N=47$ | 2 excluded | CAM Top-k (Brain-Mean) | CAM Peak Blocks | **36.07% ± 29.81%** | 24.55% | [27.82%, 45.03%] | **+16.07% ± 15.72%** [+11.70%, +20.88%] | — |
| **k = 10** | $N=47$ | 2 excluded | Random Tumor (Brain-Mean, 5 seeds) | Random Inside Tumor | **20.00% ± 22.13%** | 11.60% | [14.12%, 26.87%] | — | — |
| **k = 25** | $N=42$ | 7 excluded | CAM Top-k (Zero) | CAM Peak Blocks | **59.52% ± 26.95%** | 59.72% | [51.27%, 67.67%] | **+26.05% ± 18.40%** [+20.42%, +31.29%] | **1.78x** |
| **k = 25** | $N=42$ | 7 excluded | Random Tumor (Zero, 5 seeds) | Random Inside Tumor | **33.47% ± 20.69%** | 28.88% | [27.34%, 39.92%] | — | — |
| **k = 25** | $N=42$ | 7 excluded | Random Brain (Zero, 5 seeds) | Random Inside Brain | **2.91% ± 1.81%** | 2.63% | [2.42%, 3.51%] | — | — |
| **k = 25** | $N=42$ | 7 excluded | CAM Top-k (Brain-Mean) | CAM Peak Blocks | **60.81% ± 26.88%** | 61.27% | [52.64%, 68.91%] | **+25.97% ± 18.22%** [+20.40%, +31.21%] | — |
| **k = 25** | $N=42$ | 7 excluded | Random Tumor (Brain-Mean, 5 seeds) | Random Inside Tumor | **34.84% ± 20.89%** | 31.01% | [28.66%, 41.31%] | — | — |
| **k = 50** | $N=36$ | 13 excluded | CAM Top-k (Zero) | CAM Peak Blocks | **83.13% ± 19.97%** | 92.50% | [75.94%, 88.89%] | **+25.72% ± 20.87%** [+18.33%, +31.88%] | **1.45x** |
| **k = 50** | $N=36$ | 13 excluded | Random Tumor (Zero, 5 seeds) | Random Inside Tumor | **57.41% ± 23.30%** | 54.76% | [50.41%, 64.93%] | — | — |
| **k = 50** | $N=36$ | 13 excluded | Random Brain (Zero, 5 seeds) | Random Inside Brain | **5.51% ± 2.49%** | 4.99% | [4.78%, 6.35%] | — | — |
| **k = 50** | $N=36$ | 13 excluded | CAM Top-k (Brain-Mean) | CAM Peak Blocks | **84.02% ± 19.70%** | 93.15% | [76.93%, 89.72%] | **+25.00% ± 20.64%** [+17.80%, +31.15%] | — |
| **k = 50** | $N=36$ | 13 excluded | Random Tumor (Brain-Mean, 5 seeds) | Random Inside Tumor | **59.03% ± 23.03%** | 56.54% | [52.09%, 66.39%] | — | — |

### Empirical Findings & Hypotheses
1. **Attribution Drop Ratios**: Under the stratified analysis ($P_{tumor} \ge k$), CAM top-k deletion produces a **1.66x** greater volume drop than random tumor blocks at $k=5$ (drop: **20.3%** vs **12.2%**, paired difference: **+8.1%**). As the budget expands to $k=50$, this ratio moderates to **1.45x** (drop: **83.1%** vs **57.4%**, paired difference: **+25.7%**).
2. **Spatial Clustering Hypothesis**: It is hypothesized that CAM top-k blocks produce larger volume drops at small budgets because they are spatially contiguous around the primary activation peak, whereas independent random blocks are scattered diffusely across the entire lesion. At small budgets ($k=5$), deleting a contiguous cluster may disrupt localized deep feature maps more than scattered voxels; at large budgets ($k=50$), both CAM and random deletion knock out substantial fractions of the available tumor pool.
3. **Brain Baseline Contrast**: Both tumor conditions induce substantially larger volume drops than random brain deletion (at $k=50$: Random Brain Zero drop = **5.5%**), which is consistent with the hypothesis that lesion-specific disruption drives the response rather than non-specific background perturbation; random-brain deletion serves as a control that is expected to have a small effect.

---

## 5. Model Randomization Check (3 Fixed Seeds, randomisation check run on the first 25 of 50 cases)

To confirm whether Grad-CAM heatmaps rely on trained weights versus acting primarily as an edge detector or architectural prior, late decoder weights (`conv3d_72`, `conv3d_73`, `conv3d_74`, `conv3d_75`) were re-initialized with Gaussian weights (mean=0, std=0.05) across 3 fixed random seeds (`[42, 123, 456]`). The randomisation check was run on the first 25 of 50 cases. Note that the target layer itself (`conv3d_72`) was randomized alongside downstream layers.

- **Evaluated Cohort**: 25 test cases across 3 independent decoder re-initializations (randomisation check run on the first 25 of 50 cases).
- **Valid Comparisons**: 25 cases (NaN count: 0).
- **Per-Seed Mean Correlation**: Seed 42 = **0.2091**, Seed 123 = **0.0623**, Seed 456 = **0.1699**.
- **Overall Spearman Correlation**: **0.1533 ± 0.1903** (Median: **0.1960**, $95\%\text{ CI: } [0.0763, 0.2204]$).
- **Variance Across Draws**: In an earlier preliminary single-seed check, `BraTS2021_00593` exhibited a correlation of **0.7065** (and **0.2210** in the subsequent single-run checkpoint). Under the fixed 3-seed evaluation, `BraTS2021_00593` averaged **-0.2974**, demonstrating that individual re-initialization draws exhibit variance across draws and confirming the necessity of averaging over multiple fixed seeds.

> [!IMPORTANT]
> **Interpretation of Weight Dependency:** The low overall Spearman rank correlation (~0.15) is **consistent with the hypothesis that 3D Grad-CAM attribution depends on the learned weights of the decoder layers**. When decoder weights are randomized (including the target layer `conv3d_72`), the resulting disruption of attribution maps is **consistent with the hypothesis that explanation maps reflect learned deep feature representations** rather than merely acting as an invariant edge detector or contrast boundary prior.

---

## 6. Enhancing Tumour (ET) vs Whole Tumour (WT) Attribution

- **Evaluated Cases**: 48 cases with positive predicted Enhancing Tumour (NaN count: 1).
- **Mean Spearman Rank Correlation**: **0.3545 ± 0.2876** (Median: **0.3140**, $95\%\text{ Bootstrap CI: } [0.2746, 0.4332]$).

---

## 7. Real Resource Profiling (`psutil` 50 ms Background Sampling)

Derived directly from per-case psutil profiling logged across all 49 test cases during full 3D Grad-CAM execution:

| Metric | Measured Mean ± SD | Median | Min | Max | Operational Standard |
|---|:---:|:---:|:---:|:---:|---|
| **Peak Process RSS (RAM)** | **4445.70 ± 181.18 MB** | 4407.64 MB | 4240.28 MB | 4847.02 MB | Real peak resident set size logged during 3D gradient backprop |
| **CAM-Only Execution Time (`cam_only_seconds`)** | **17.29 ± 1.28 s** | 17.29 s | 12.98 s | 23.38 s | Measured Grad-CAM runtime alone (re-timed on benchmark cases), reported separately from experiment time |
| **Full Experiment Wall Time (`runtime_seconds`)** | **271.22 ± 136.50 s** | 247.80 s | 142.58 s | 1036.52 s | Complete evaluation measured directly from CSV column `runtime_seconds` |

> [!NOTE]
> **Hardware Requirements:** Execution **requires >= 8 GB RAM** on the host machine. Peak memory demand regularly reaches ~4.7 GB during 3D GradientTape evaluation over full $128^3$ volumes.

---

## 8. Limitations

1. **Alignment with Model Predictions**: Grad-CAM on a segmentation network largely follows the predicted mask. It identifies feature channels and spatial regions that drove the segmentation logits, but does not provide independent biological or empirical validation of lesion boundaries.
2. **Resolution & Upsampling Penumbra**: Trilinear upsampling from $64^3$ feature maps inherently disperses gradient attribution beyond sharp histologic margins into a ~5–10 mm penumbra.
3. **Host RAM Demands**: Gradient tape evaluation over $128^3$ feature volumes requires >= 8 GB host RAM on CPU.
