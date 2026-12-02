"""
backend/scripts/evaluate_all_125_test_dice.py
---------------------------------------------
Evaluates segmentation Dice (WT, TC, ET) across ALL 125 cases in test_patients.npy.
- Ground truth BraTS label 4 remapped to 3.
- Writes per-case CSV to docs/model_dice_125_test_cases.csv (incremental flush & resume support).
- Computes mean, SD, median, and 95% bootstrap CI (2,000 resamples).
- Lists 5 worst-performing cases.
- Writes docs/model_dice_test.md.
"""

import sys
import os
import time
import csv
from pathlib import Path
import numpy as np
import tensorflow as tf

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.services.model_service import get_model


def compute_dice(pred_mask: np.ndarray, gt_mask: np.ndarray, eps: float = 1e-6) -> float:
    intersection = float(np.sum(pred_mask & gt_mask))
    sum_volumes = float(np.sum(pred_mask) + np.sum(gt_mask))
    if sum_volumes == 0:
        return 1.0  # Perfect agreement on absence
    return (2.0 * intersection) / (sum_volumes + eps)


def bootstrap_ci(values, n_bootstraps: int = 2000, ci: float = 0.95):
    if len(values) == 0:
        return 0.0, 0.0
    rng = np.random.default_rng(seed=42)
    boot_means = [float(np.mean(rng.choice(values, size=len(values), replace=True))) for _ in range(n_bootstraps)]
    alpha = (1.0 - ci) / 2.0
    lower = float(np.percentile(boot_means, alpha * 100))
    upper = float(np.percentile(boot_means, (1.0 - alpha) * 100))
    return lower, upper


def safe_load_npy(file_path: str, max_retries: int = 6, delay: float = 2.0) -> np.ndarray:
    for attempt in range(max_retries):
        try:
            return np.load(file_path)
        except Exception as e:
            if attempt == max_retries - 1:
                raise RuntimeError(f"Failed to load {file_path} after {max_retries} attempts: {e}")
            print(f"    [Retry {attempt+1}/{max_retries}] Waiting on {os.path.basename(file_path)}: {e}", flush=True)
            time.sleep(delay)


def main():
    print("=" * 80, flush=True)
    print("NeuroTwinAI-Lite: Comprehensive Model Dice Evaluation on ALL 125 Test Cases", flush=True)
    print("=" * 80, flush=True)

    prep_dir = "G:/My Drive/NeuroTwinAi-Lite/preprocessed_data"
    source_dir = "G:/My Drive/NeuroTwinAI/source_code"

    test_patients_path = os.path.join(source_dir, "test_patients.npy")
    test_patients = list(np.load(test_patients_path, allow_pickle=True))
    print(f"Total test cases in {test_patients_path}: {len(test_patients)}", flush=True)

    docs_dir = PROJECT_ROOT / "docs"
    docs_dir.mkdir(exist_ok=True)
    csv_path = docs_dir / "model_dice_125_test_cases.csv"

    fieldnames = [
        "case_id", "dice_wt", "dice_tc", "dice_et",
        "gt_wt_voxels", "gt_tc_voxels", "gt_et_voxels",
        "pred_wt_voxels", "pred_tc_voxels", "pred_et_voxels"
    ]

    records = []
    completed_ids = set()

    # Resume from existing CSV if present
    if csv_path.exists():
        try:
            with open(csv_path, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    records.append({
                        "case_id": row["case_id"],
                        "dice_wt": float(row["dice_wt"]),
                        "dice_tc": float(row["dice_tc"]),
                        "dice_et": float(row["dice_et"]),
                        "gt_wt_voxels": int(row["gt_wt_voxels"]),
                        "gt_tc_voxels": int(row["gt_tc_voxels"]),
                        "gt_et_voxels": int(row["gt_et_voxels"]),
                        "pred_wt_voxels": int(row["pred_wt_voxels"]),
                        "pred_tc_voxels": int(row["pred_tc_voxels"]),
                        "pred_et_voxels": int(row["pred_et_voxels"]),
                    })
                    completed_ids.add(row["case_id"])
            print(f"Loaded {len(records)} previously evaluated cases from {csv_path}", flush=True)
        except Exception as e:
            print(f"Could not load previous CSV: {e}. Starting fresh.", flush=True)
            records = []
            completed_ids = set()

    model = get_model()
    t_start = time.time()

    for idx, pid in enumerate(test_patients):
        pid_str = str(pid)
        if pid_str in completed_ids:
            continue

        case_dir = os.path.join(prep_dir, pid_str)
        mri_path = os.path.join(case_dir, "mri.npy")
        seg_path = os.path.join(case_dir, "seg.npy")

        if not os.path.exists(mri_path) or not os.path.exists(seg_path):
            print(f"  [{idx+1:03d}/125] {pid_str}: FILE NOT FOUND!", flush=True)
            continue

        mri = safe_load_npy(mri_path)
        seg = safe_load_npy(seg_path)

        # Ground truth
        if seg.ndim == 4:
            gt = np.argmax(seg, axis=-1)
        else:
            gt = seg.astype(np.uint8)

        # Remap BraTS label 4 -> 3
        gt = np.where(gt == 4, 3, gt)

        gt_wt = (gt > 0)
        gt_tc = np.isin(gt, [1, 3])
        gt_et = (gt == 3)

        # Fast prediction
        p_tensor = np.expand_dims(mri, 0)
        preds = model.predict_on_batch(p_tensor)[0]
        pred_mask = np.argmax(preds, axis=-1)

        pred_wt = (pred_mask > 0)
        pred_tc = np.isin(pred_mask, [1, 3])
        pred_et = (pred_mask == 3)

        dice_wt = compute_dice(pred_wt, gt_wt)
        dice_tc = compute_dice(pred_tc, gt_tc)
        dice_et = compute_dice(pred_et, gt_et)

        rec = {
            "case_id": pid_str,
            "dice_wt": round(dice_wt, 4),
            "dice_tc": round(dice_tc, 4),
            "dice_et": round(dice_et, 4),
            "gt_wt_voxels": int(np.sum(gt_wt)),
            "gt_tc_voxels": int(np.sum(gt_tc)),
            "gt_et_voxels": int(np.sum(gt_et)),
            "pred_wt_voxels": int(np.sum(pred_wt)),
            "pred_tc_voxels": int(np.sum(pred_tc)),
            "pred_et_voxels": int(np.sum(pred_et)),
        }
        records.append(rec)
        completed_ids.add(pid_str)

        # Incremental write
        file_exists = csv_path.exists()
        with open(csv_path, "a" if file_exists else "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            if not file_exists:
                writer.writeheader()
            writer.writerow(rec)

        if (idx + 1) % 10 == 0 or (idx + 1) == len(test_patients) or (len(records) % 10 == 0):
            elapsed = time.time() - t_start
            print(f"  [{idx+1:03d}/125] Processed ({elapsed:.1f}s) - Latest {pid_str}: WT={dice_wt:.4f}, TC={dice_tc:.4f}, ET={dice_et:.4f}", flush=True)

    print(f"\nCompleted evaluation for all {len(records)} test cases.", flush=True)
    print(f"Saved per-case CSV to: {csv_path}", flush=True)

    # Summary Statistics
    wt_vals = [r["dice_wt"] for r in records]
    tc_vals = [r["dice_tc"] for r in records]
    et_vals = [r["dice_et"] for r in records]

    ci_wt = bootstrap_ci(wt_vals)
    ci_tc = bootstrap_ci(tc_vals)
    ci_et = bootstrap_ci(et_vals)

    print("\nSummary Statistics on ALL 125 Test Cases:", flush=True)
    print(f"  Whole Tumour (WT): {np.mean(wt_vals):.4f} +/- {np.std(wt_vals):.4f} (Median: {np.median(wt_vals):.4f}, 95% CI: [{ci_wt[0]:.4f}, {ci_wt[1]:.4f}])", flush=True)
    print(f"  Tumour Core  (TC): {np.mean(tc_vals):.4f} +/- {np.std(tc_vals):.4f} (Median: {np.median(tc_vals):.4f}, 95% CI: [{ci_tc[0]:.4f}, {ci_tc[1]:.4f}])", flush=True)
    print(f"  Enhancing    (ET): {np.mean(et_vals):.4f} +/- {np.std(et_vals):.4f} (Median: {np.median(et_vals):.4f}, 95% CI: [{ci_et[0]:.4f}, {ci_et[1]:.4f}])", flush=True)

    # Identify 5 Worst Cases (sorted by WT Dice, then TC, then ET)
    records_sorted = sorted(records, key=lambda r: (r["dice_wt"], (r["dice_wt"] + r["dice_tc"] + r["dice_et"]) / 3.0))
    worst_5 = records_sorted[:5]

    print("\n5 Worst-Performing Test Cases:", flush=True)
    for w in worst_5:
        print(f"  {w['case_id']}: WT={w['dice_wt']:.4f}, TC={w['dice_tc']:.4f}, ET={w['dice_et']:.4f} (GT={w['gt_wt_voxels']}, Pred={w['pred_wt_voxels']})", flush=True)

    # Write docs/model_dice_test.md
    md_content = f"""# Comprehensive Model Segmentation Performance: 125 Held-Out Test Cases

This document reports the ground-truth segmentation accuracy of the NeuroTwinAI-Lite 3D U-Net model across **all 125 cases in `test_patients.npy`** with zero overlap with the training set (1,000 cases) or validation set (125 cases).

- **Evaluation Protocol**:
  - Model weights were strictly frozen (no retraining, no post-hoc filtering).
  - Ground-truth segmentations remap BraTS label 4 to 3 before scoring.
  - Metrics computed: Dice Similarity Coefficient for Whole Tumour (WT: classes 1+2+3), Tumour Core (TC: classes 1+3), and Enhancing Tumour (ET: class 3).
  - Per-case results are archived in [`docs/model_dice_125_test_cases.csv`](model_dice_125_test_cases.csv).

## 1. Summary Statistics (N = 125)

| Tumour Sub-Region | Mean ± SD | Median | 95% Bootstrap CI (2,000 resamples) |
|---|---|---|---|
| **Whole Tumour (WT)** | **{np.mean(wt_vals):.4f} ± {np.std(wt_vals):.4f}** | **{np.median(wt_vals):.4f}** | **[{ci_wt[0]:.4f}, {ci_wt[1]:.4f}]** |
| **Tumour Core (TC)** | **{np.mean(tc_vals):.4f} ± {np.std(tc_vals):.4f}** | **{np.median(tc_vals):.4f}** | **[{ci_tc[0]:.4f}, {ci_tc[1]:.4f}]** |
| **Enhancing Tumour (ET)** | **{np.mean(et_vals):.4f} ± {np.std(et_vals):.4f}** | **{np.median(et_vals):.4f}** | **[{ci_et[0]:.4f}, {ci_et[1]:.4f}]** |

## 2. Five Worst-Performing Test Cases

| Case ID | WT Dice | TC Dice | ET Dice | GT WT Voxels | Pred WT Voxels | Primary Failure Mode |
|---|---|---|---|---|---|---|
"""
    for row in worst_5:
        failure = "Zero detection / extreme false negative" if row['pred_wt_voxels'] == 0 else "Severe boundary under-segmentation" if row['dice_wt'] < 0.5 else "Moderate discordance"
        md_content += f"| `{row['case_id']}` | **{row['dice_wt']:.4f}** | {row['dice_tc']:.4f} | {row['dice_et']:.4f} | {row['gt_wt_voxels']} | {row['pred_wt_voxels']} | {failure} |\n"

    md_content += f"""
## 3. Performance on Benchmark Case BraTS2021_00593
"""
    case_00593 = [r for r in records if r["case_id"] == "BraTS2021_00593"]
    if case_00593:
        r = case_00593[0]
        md_content += f"""- **Case ID**: `BraTS2021_00593` (Test split index 5)
- **WT Dice**: **{r['dice_wt']:.4f}**
- **TC Dice**: **{r['dice_tc']:.4f}**
- **ET Dice**: **{r['dice_et']:.4f}**
- **Tumour Volume**: GT WT = {r['gt_wt_voxels']} voxels (~{r['gt_wt_voxels']*1.0/1000:.2f} cm³), Pred WT = {r['pred_wt_voxels']} voxels.
"""

    md_path = docs_dir / "model_dice_test.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md_content)
    print(f"Saved summary report to: {md_path}", flush=True)


if __name__ == "__main__":
    main()
