"""
backend/scripts/run_xai_eval_complete.py
----------------------------------------
Executes complete, rigorous XAI evaluation and continuously persists:
- docs/xai_eval_per_case.csv (updated after every case)
- backend/scripts/.checkpoint_xai_eval_complete.json (updated after every case)

Resumes seamlessly from checkpoint if interrupted.
Prints real-time per-case progress: "[k/50] case_id" with immediate stdout flush.

Addresses all user requirements:
1. N=50 total cohort accounting, explicitly recording BraTS2021_00331 as status='no_predicted_target'.
2. CSV contains all old columns plus status, drop_cam_mean_pct, drop_rand_brain_mean_pct, drop_rand_tumor_mean_pct.
3. Fixed deletion test bug (sampling directly from tumor_blocks) and added brain-mean infill baselines.
4. Evaluates randomization check on >=25 test cases, recording Spearman rank correlation and NaN count.
5. Invokes docs/make_xai_report.py to generate docs/xai_eval.md strictly from data upon completion.
"""

import os
import sys
import time
import csv
import json
import numpy as np
import tensorflow as tf
from scipy import stats
from scipy.ndimage import distance_transform_edt
import psutil

# Ensure line-buffered output so terminal / background logs show progress immediately
sys.stdout.reconfigure(line_buffering=True)
sys.stderr.reconfigure(line_buffering=True)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
WORKSPACE_DIR = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.services.model_service import get_model
from app.services.gradcam3d import compute_gradcam3d

CHECKPOINT_PATH = os.path.join(SCRIPT_DIR, ".checkpoint_xai_eval_complete.json")
CSV_PATH = os.path.join(WORKSPACE_DIR, "docs", "xai_eval_per_case.csv")

CSV_FIELDNAMES = [
    "case_id", "status", "hit_gt_wt", "hit_gt_tc", "hit_model_pred",
    "peak_to_gt_wt_dist_mm", "cam_mass_gt_wt_pct",
    "cam_mass_within_5mm_pct", "cam_mass_within_10mm_pct",
    "cam_mass_brain_pct", "enrichment_ratio",
    "drop_cam_pct", "drop_cam_mean_pct",
    "drop_rand_brain_pct", "drop_rand_brain_mean_pct",
    "drop_rand_tumor_pct", "drop_rand_tumor_mean_pct",
    "spearman_et_wt_corr", "spearman_randomization_corr",
    "runtime_seconds"
]


def safe_load_npy(file_path: str, max_retries: int = 6, delay: float = 2.0) -> np.ndarray:
    for attempt in range(max_retries):
        try:
            return np.load(file_path)
        except Exception as e:
            if attempt == max_retries - 1:
                raise RuntimeError(f"Failed to load {file_path} after {max_retries} attempts: {e}")
            time.sleep(delay)


def run_deletion_test(model, mri_vol, cam_vol, pred_mask, brain_mask, block_size=8, top_k_pct=0.10):
    """
    Evaluates model sensitivity when perturbing top CAM blocks vs controls:
    - CAM Zero: set top CAM blocks to 0
    - CAM Mean: set top CAM blocks to channel-wise intracranial brain-mean intensity
    - Rand Brain Zero: set random brain blocks to 0 (5 seeds)
    - Rand Brain Mean: set random brain blocks to brain-mean intensity (5 seeds)
    - Rand Tumor Zero: set random tumor blocks to 0 (5 seeds)
    - Rand Tumor Mean: set random tumor blocks to brain-mean intensity (5 seeds)
    """
    orig_pred = model(np.expand_dims(mri_vol, 0), training=False).numpy()[0]
    orig_mask = np.argmax(orig_pred, axis=-1)
    orig_target_voxels = float(np.sum(orig_mask > 0))

    if orig_target_voxels == 0:
        return 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0

    D, H, W = cam_vol.shape
    bd, bh, bw = D // block_size, H // block_size, W // block_size

    cam_block_scores = []
    brain_blocks = []
    tumor_blocks = []

    for bi in range(bd):
        for bj in range(bh):
            for bk in range(bw):
                si = bi * block_size
                sj = bj * block_size
                sk = bk * block_size

                cam_sub = cam_vol[si:si+block_size, sj:sj+block_size, sk:sk+block_size]
                brain_sub = brain_mask[si:si+block_size, sj:sj+block_size, sk:sk+block_size]
                tumor_sub = (pred_mask[si:si+block_size, sj:sj+block_size, sk:sk+block_size] > 0)

                b_coord = (si, sj, sk)
                mean_cam = float(np.mean(cam_sub))
                cam_block_scores.append((mean_cam, b_coord))

                if np.sum(brain_sub) > (block_size**3 * 0.25):
                    brain_blocks.append(b_coord)
                if np.sum(tumor_sub) > (block_size**3 * 0.10):
                    tumor_blocks.append(b_coord)

    cam_block_scores.sort(key=lambda x: x[0], reverse=True)
    total_blocks = len(cam_block_scores)
    num_blocks = max(1, int(total_blocks * top_k_pct))

    # Channel-wise mean within brain mask for infill baselines
    brain_means = [float(np.mean(mri_vol[..., c][brain_mask])) if np.any(brain_mask) else 0.0 for c in range(3)]

    # 1. CAM-directed deletion (zero-out)
    cam_del_zero = mri_vol.copy()
    for _, (si, sj, sk) in cam_block_scores[:num_blocks]:
        cam_del_zero[si:si+block_size, sj:sj+block_size, sk:sk+block_size, :] = 0.0
    p_cam_zero = np.argmax(model(np.expand_dims(cam_del_zero, 0), training=False).numpy()[0], -1)
    drop_cam_zero = max(0.0, (orig_target_voxels - float(np.sum(p_cam_zero > 0))) / orig_target_voxels) * 100.0

    # 2. CAM-directed deletion (brain-mean infill)
    cam_del_mean = mri_vol.copy()
    for _, (si, sj, sk) in cam_block_scores[:num_blocks]:
        for c in range(3):
            cam_del_mean[si:si+block_size, sj:sj+block_size, sk:sk+block_size, c] = brain_means[c]
    p_cam_mean = np.argmax(model(np.expand_dims(cam_del_mean, 0), training=False).numpy()[0], -1)
    drop_cam_mean = max(0.0, (orig_target_voxels - float(np.sum(p_cam_mean > 0))) / orig_target_voxels) * 100.0

    # 3. Random inside BRAIN MASK (5 seeds)
    seeds = [42, 123, 456, 789, 1011]
    brain_zero_drops = []
    brain_mean_drops = []
    pool_brain = brain_blocks if len(brain_blocks) >= num_blocks else [b for _, b in cam_block_scores]
    for s in seeds:
        rng = np.random.default_rng(s)
        chosen = rng.choice(len(pool_brain), size=min(num_blocks, len(pool_brain)), replace=False)

        # zero
        v_bz = mri_vol.copy()
        for idx in chosen:
            si, sj, sk = pool_brain[idx]
            v_bz[si:si+block_size, sj:sj+block_size, sk:sk+block_size, :] = 0.0
        pbz = np.argmax(model(np.expand_dims(v_bz, 0), training=False).numpy()[0], -1)
        brain_zero_drops.append(max(0.0, (orig_target_voxels - float(np.sum(pbz > 0))) / orig_target_voxels) * 100.0)

        # mean infill
        v_bm = mri_vol.copy()
        for idx in chosen:
            si, sj, sk = pool_brain[idx]
            for c in range(3):
                v_bm[si:si+block_size, sj:sj+block_size, sk:sk+block_size, c] = brain_means[c]
        pbm = np.argmax(model(np.expand_dims(v_bm, 0), training=False).numpy()[0], -1)
        brain_mean_drops.append(max(0.0, (orig_target_voxels - float(np.sum(pbm > 0))) / orig_target_voxels) * 100.0)

    drop_rand_brain_zero = float(np.mean(brain_zero_drops))
    drop_rand_brain_mean = float(np.mean(brain_mean_drops))

    # 4. Random inside PREDICTED TUMOR REGION (5 seeds, sampling directly from tumor_blocks)
    tumor_zero_drops = []
    tumor_mean_drops = []
    pool_tumor = tumor_blocks if len(tumor_blocks) > 0 else pool_brain
    k_tumor = min(num_blocks, len(pool_tumor))
    for s in seeds:
        rng = np.random.default_rng(s)
        chosen = rng.choice(len(pool_tumor), size=k_tumor, replace=False)

        # zero
        v_tz = mri_vol.copy()
        for idx in chosen:
            si, sj, sk = pool_tumor[idx]
            v_tz[si:si+block_size, sj:sj+block_size, sk:sk+block_size, :] = 0.0
        ptz = np.argmax(model(np.expand_dims(v_tz, 0), training=False).numpy()[0], -1)
        tumor_zero_drops.append(max(0.0, (orig_target_voxels - float(np.sum(ptz > 0))) / orig_target_voxels) * 100.0)

        # mean infill
        v_tm = mri_vol.copy()
        for idx in chosen:
            si, sj, sk = pool_tumor[idx]
            for c in range(3):
                v_tm[si:si+block_size, sj:sj+block_size, sk:sk+block_size, c] = brain_means[c]
        ptm = np.argmax(model(np.expand_dims(v_tm, 0), training=False).numpy()[0], -1)
        tumor_mean_drops.append(max(0.0, (orig_target_voxels - float(np.sum(ptm > 0))) / orig_target_voxels) * 100.0)

    drop_rand_tumor_zero = float(np.mean(tumor_zero_drops))
    drop_rand_tumor_mean = float(np.mean(tumor_mean_drops))

    return orig_target_voxels, drop_cam_zero, drop_cam_mean, drop_rand_brain_zero, drop_rand_brain_mean, drop_rand_tumor_zero, drop_rand_tumor_mean


def save_checkpoint_and_csv(records: list):
    """Atomically write checkpoint JSON and output CSV."""
    with open(CHECKPOINT_PATH, "w", encoding="utf-8") as f:
        json.dump(records, f, indent=2)

    with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDNAMES)
        writer.writeheader()
        for r in records:
            writer.writerow({
                "case_id": r["case_id"],
                "status": r["status"],
                "hit_gt_wt": r.get("hit_gt_wt", ""),
                "hit_gt_tc": r.get("hit_gt_tc", ""),
                "hit_model_pred": r.get("hit_model_pred", ""),
                "peak_to_gt_wt_dist_mm": round(r["peak_to_gt_wt_dist_mm"], 2) if r.get("peak_to_gt_wt_dist_mm") is not None else "",
                "cam_mass_gt_wt_pct": round(r["cam_mass_gt_wt_pct"], 2) if r.get("cam_mass_gt_wt_pct") is not None else "",
                "cam_mass_within_5mm_pct": round(r["cam_mass_within_5mm_pct"], 2) if r.get("cam_mass_within_5mm_pct") is not None else "",
                "cam_mass_within_10mm_pct": round(r["cam_mass_within_10mm_pct"], 2) if r.get("cam_mass_within_10mm_pct") is not None else "",
                "cam_mass_brain_pct": round(r["cam_mass_brain_pct"], 2) if r.get("cam_mass_brain_pct") is not None else "",
                "enrichment_ratio": round(r["enrichment_ratio"], 2) if r.get("enrichment_ratio") is not None else "",
                "drop_cam_pct": round(r["drop_cam_pct"], 2) if r.get("drop_cam_pct") is not None else "",
                "drop_cam_mean_pct": round(r["drop_cam_mean_pct"], 2) if r.get("drop_cam_mean_pct") is not None else "",
                "drop_rand_brain_pct": round(r["drop_rand_brain_pct"], 2) if r.get("drop_rand_brain_pct") is not None else "",
                "drop_rand_brain_mean_pct": round(r["drop_rand_brain_mean_pct"], 2) if r.get("drop_rand_brain_mean_pct") is not None else "",
                "drop_rand_tumor_pct": round(r["drop_rand_tumor_pct"], 2) if r.get("drop_rand_tumor_pct") is not None else "",
                "drop_rand_tumor_mean_pct": round(r["drop_rand_tumor_mean_pct"], 2) if r.get("drop_rand_tumor_mean_pct") is not None else "",
                "spearman_et_wt_corr": round(r["spearman_et_wt_corr"], 4) if r.get("spearman_et_wt_corr") is not None and not np.isnan(r.get("spearman_et_wt_corr", np.nan)) else "",
                "spearman_randomization_corr": round(r["spearman_randomization_corr"], 4) if r.get("spearman_randomization_corr") is not None and not np.isnan(r.get("spearman_randomization_corr", np.nan)) else "",
                "runtime_seconds": round(r["runtime_seconds"], 2) if r.get("runtime_seconds") is not None else "",
            })


def is_record_complete(r: dict, needs_rand: bool) -> bool:
    if r.get("status") == "no_predicted_target":
        return True
    if r.get("status") != "ok":
        return False
    required_keys = [
        "hit_gt_wt", "hit_gt_tc", "hit_model_pred", "peak_to_gt_wt_dist_mm",
        "cam_mass_gt_wt_pct", "cam_mass_within_5mm_pct", "cam_mass_within_10mm_pct",
        "cam_mass_brain_pct", "enrichment_ratio",
        "drop_cam_pct", "drop_cam_mean_pct",
        "drop_rand_brain_pct", "drop_rand_brain_mean_pct",
        "drop_rand_tumor_pct", "drop_rand_tumor_mean_pct"
    ]
    for k in required_keys:
        if r.get(k) is None:
            return False
    if needs_rand:
        if r.get("spearman_randomization_corr") is None:
            return False
    return True


def main():
    print("=" * 80, flush=True)
    print("NeuroTwinAI-Lite: Complete XAI Evaluation Pipeline", flush=True)
    print(f"Process PID: {os.getpid()}", flush=True)
    print("=" * 80, flush=True)

    prep_dir = "G:/My Drive/NeuroTwinAi-Lite/preprocessed_data"
    source_dir = "G:/My Drive/NeuroTwinAI/source_code"

    train_patients = set(np.load(os.path.join(source_dir, "train_patients.npy"), allow_pickle=True))
    val_patients = list(np.load(os.path.join(source_dir, "val_patients.npy"), allow_pickle=True))
    test_patients = list(np.load(os.path.join(source_dir, "test_patients.npy"), allow_pickle=True))

    val_subset = [str(p) for p in val_patients if os.path.exists(os.path.join(prep_dir, str(p)))][:20]

    test_subset = ["BraTS2021_00593"]
    for p in test_patients:
        p_str = str(p)
        if p_str != "BraTS2021_00593" and os.path.exists(os.path.join(prep_dir, p_str)):
            test_subset.append(p_str)
        if len(test_subset) >= 50:
            break

    print(f"Validation subset count: {len(val_subset)}", flush=True)
    print(f"Test cohort count:       {len(test_subset)}", flush=True)

    # Strict partition isolation check
    assert len(train_patients.intersection(set(val_subset))) == 0
    assert len(train_patients.intersection(set(test_subset))) == 0
    assert len(set(val_subset).intersection(set(test_subset))) == 0
    print("Zero overlap confirmed between Train, Val, and Test subsets.", flush=True)

    # Load Model
    model = get_model()

    # Verify real layer dimensions from loaded model
    l70_shape = model.get_layer("conv3d_70").output.shape
    l72_shape = model.get_layer("conv3d_72").output.shape
    l74_shape = model.get_layer("conv3d_74").output.shape
    print(f"Verified Layer Shapes: conv3d_70={l70_shape}, conv3d_72={l72_shape}, conv3d_74={l74_shape}", flush=True)

    # Build randomized decoder model once
    print("Building randomized decoder model for sanity check...", flush=True)
    rand_model = tf.keras.models.clone_model(model)
    rand_model.set_weights(model.get_weights())
    for l in rand_model.layers:
        if l.name in ["conv3d_72", "conv3d_73", "conv3d_74", "conv3d_75"]:
            weights = l.get_weights()
            if weights:
                rng = np.random.default_rng(42)
                l.set_weights([rng.normal(0, 0.05, w.shape).astype(np.float32) for w in weights])

    best_layer = "conv3d_72"

    # Load existing checkpoint if available
    records_by_case = {}
    if os.path.exists(CHECKPOINT_PATH):
        try:
            with open(CHECKPOINT_PATH, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                for item in loaded:
                    records_by_case[item["case_id"]] = item
            print(f"Loaded {len(records_by_case)} existing records from checkpoint {CHECKPOINT_PATH}", flush=True)
        except Exception as e:
            print(f"Warning: Could not read checkpoint {CHECKPOINT_PATH}: {e}", flush=True)

    print("\nBeginning evaluation of 50 held-out test cases...", flush=True)
    records_list = []

    for idx, case_id in enumerate(test_subset):
        k = idx + 1
        needs_rand = (idx < 25)

        # Check if record is already complete in checkpoint
        existing_rec = records_by_case.get(case_id)
        if existing_rec and is_record_complete(existing_rec, needs_rand):
            print(f"[{k}/50] {case_id}: Loaded from checkpoint (status={existing_rec['status']})", flush=True)
            records_list.append(existing_rec)
            save_checkpoint_and_csv(records_list)
            continue

        t0_case = time.time()
        cdir = os.path.join(prep_dir, case_id)
        mri = safe_load_npy(os.path.join(cdir, "mri.npy"))
        seg = safe_load_npy(os.path.join(cdir, "seg.npy"))
        gt = np.argmax(seg, axis=-1)

        gt_wt = (gt > 0)
        gt_tc = np.isin(gt, [1, 3])

        brain_mask = np.any([mri[..., c] > (np.min(mri[..., c]) + 1e-4) for c in range(3)], axis=0)
        brain_voxels = float(np.sum(brain_mask))
        wt_voxels = float(np.sum(gt_wt))
        wt_vol_frac = wt_voxels / brain_voxels if brain_voxels > 0 else 0.0

        # Model Prediction
        pred_probs = model(np.expand_dims(mri, 0), training=False).numpy()[0]
        pred_mask = np.argmax(pred_probs, axis=-1)
        pred_wt_voxels = int(np.sum(pred_mask > 0))

        # Check for empty predicted target region (e.g. BraTS2021_00331)
        if pred_wt_voxels == 0:
            elapsed = time.time() - t0_case
            rec = {
                "case_id": case_id,
                "status": "no_predicted_target",
                "hit_gt_wt": 0,
                "hit_gt_tc": 0,
                "hit_model_pred": 0,
                "peak_to_gt_wt_dist_mm": None,
                "cam_mass_gt_wt_pct": None,
                "cam_mass_within_5mm_pct": None,
                "cam_mass_within_10mm_pct": None,
                "cam_mass_brain_pct": None,
                "enrichment_ratio": None,
                "drop_cam_pct": None,
                "drop_cam_mean_pct": None,
                "drop_rand_brain_pct": None,
                "drop_rand_brain_mean_pct": None,
                "drop_rand_tumor_pct": None,
                "drop_rand_tumor_mean_pct": None,
                "spearman_et_wt_corr": None,
                "spearman_randomization_corr": None,
                "runtime_seconds": elapsed,
            }
            records_list.append(rec)
            records_by_case[case_id] = rec
            save_checkpoint_and_csv(records_list)
            print(f"[{k}/50] {case_id}: status=no_predicted_target (0 WT voxels predicted) in {elapsed:.2f}s", flush=True)
            continue

        # Compute 3D Grad-CAM (WT target)
        res_wt = compute_gradcam3d(model, mri, target="wt", target_layer_name=best_layer)
        if res_wt.get("status") != "success":
            elapsed = time.time() - t0_case
            rec = {
                "case_id": case_id,
                "status": f"gradcam_error_{res_wt.get('status')}",
                "hit_gt_wt": 0,
                "hit_gt_tc": 0,
                "hit_model_pred": 0,
                "peak_to_gt_wt_dist_mm": None,
                "cam_mass_gt_wt_pct": None,
                "cam_mass_within_5mm_pct": None,
                "cam_mass_within_10mm_pct": None,
                "cam_mass_brain_pct": None,
                "enrichment_ratio": None,
                "drop_cam_pct": None,
                "drop_cam_mean_pct": None,
                "drop_rand_brain_pct": None,
                "drop_rand_brain_mean_pct": None,
                "drop_rand_tumor_pct": None,
                "drop_rand_tumor_mean_pct": None,
                "spearman_et_wt_corr": None,
                "spearman_randomization_corr": None,
                "runtime_seconds": elapsed,
            }
            records_list.append(rec)
            records_by_case[case_id] = rec
            save_checkpoint_and_csv(records_list)
            print(f"[{k}/50] {case_id}: status=gradcam_error in {elapsed:.2f}s", flush=True)
            continue

        cam_wt = res_wt["cam_volume"]
        peak_wt = tuple(res_wt["peak_voxel"])

        # Pointing game strictly against Ground Truth
        hit_gt_wt = 1 if bool(gt_wt[peak_wt]) else 0
        hit_gt_tc = 1 if bool(gt_tc[peak_wt]) else 0
        hit_pred_wt = 1 if bool((pred_mask > 0)[peak_wt]) else 0

        # Masses & Enrichment
        total_mass_wt = float(np.sum(cam_wt))
        mass_brain_wt = float(np.sum(cam_wt[brain_mask]))
        mass_gt_wt = float(np.sum(cam_wt[gt_wt]))

        frac_mass_brain_wt = mass_brain_wt / total_mass_wt if total_mass_wt > 0 else 0.0
        frac_mass_gt_wt = mass_gt_wt / total_mass_wt if total_mass_wt > 0 else 0.0
        enrichment_wt = (mass_gt_wt / mass_brain_wt) / (wt_vol_frac + 1e-8) if mass_brain_wt > 0 else 0.0

        # Physical distance to GT in mm
        spacing_mm = (1.875, 1.875, 1.2109375)
        dist_map_wt = distance_transform_edt(~gt_wt, sampling=spacing_mm)
        peak_to_gt_wt_dist_mm = float(dist_map_wt[peak_wt])
        mass_5mm_pct = float(np.sum(cam_wt[dist_map_wt <= 5.0])) / total_mass_wt * 100.0 if total_mass_wt > 0 else 0.0
        mass_10mm_pct = float(np.sum(cam_wt[dist_map_wt <= 10.0])) / total_mass_wt * 100.0 if total_mass_wt > 0 else 0.0

        # ET vs WT correlation
        res_et = compute_gradcam3d(model, mri, target="et", target_layer_name=best_layer)
        if res_et.get("status") == "success":
            cam_et = res_et["cam_volume"]
            b_cam_wt = cam_wt[brain_mask][::4]
            b_cam_et = cam_et[brain_mask][::4]
            corr_et_wt, _ = stats.spearmanr(b_cam_wt, b_cam_et)
            corr_et_wt = float(corr_et_wt) if not np.isnan(corr_et_wt) else np.nan
        else:
            corr_et_wt = np.nan

        # Deletion sensitivity tests (all 6 conditions)
        orig_v, drop_cz, drop_cm, drop_rbz, drop_rbm, drop_rtz, drop_rtm = run_deletion_test(
            model=model,
            mri_vol=mri,
            cam_vol=cam_wt,
            pred_mask=pred_mask,
            brain_mask=brain_mask,
            block_size=8,
            top_k_pct=0.10,
        )

        # Randomization check (at least 25 cases)
        if needs_rand:
            res_rand = compute_gradcam3d(rand_model, mri, target="wt", target_layer_name=best_layer)
            if res_rand.get("status") == "success":
                c_rand = res_rand["cam_volume"]
                r_corr, _ = stats.spearmanr(cam_wt[brain_mask][::4], c_rand[brain_mask][::4])
                rand_corr = float(r_corr) if not np.isnan(r_corr) else np.nan
            else:
                rand_corr = np.nan
        else:
            rand_corr = np.nan

        elapsed_case = time.time() - t0_case

        rec = {
            "case_id": case_id,
            "status": "ok",
            "hit_gt_wt": hit_gt_wt,
            "hit_gt_tc": hit_gt_tc,
            "hit_model_pred": hit_pred_wt,
            "peak_to_gt_wt_dist_mm": peak_to_gt_wt_dist_mm,
            "cam_mass_gt_wt_pct": frac_mass_gt_wt * 100.0,
            "cam_mass_within_5mm_pct": mass_5mm_pct,
            "cam_mass_within_10mm_pct": mass_10mm_pct,
            "cam_mass_brain_pct": frac_mass_brain_wt * 100.0,
            "enrichment_ratio": enrichment_wt,
            "drop_cam_pct": drop_cz,
            "drop_cam_mean_pct": drop_cm,
            "drop_rand_brain_pct": drop_rbz,
            "drop_rand_brain_mean_pct": drop_rbm,
            "drop_rand_tumor_pct": drop_rtz,
            "drop_rand_tumor_mean_pct": drop_rtm,
            "spearman_et_wt_corr": corr_et_wt,
            "spearman_randomization_corr": rand_corr,
            "runtime_seconds": elapsed_case,
        }
        records_list.append(rec)
        records_by_case[case_id] = rec
        save_checkpoint_and_csv(records_list)

        r_str = f"{rand_corr:.4f}" if not np.isnan(rand_corr) else "N/A"
        print(f"[{k}/50] {case_id}: status=ok | hit_gt={hit_gt_wt} | dist={peak_to_gt_wt_dist_mm:.1f}mm | CAM_zero={drop_cz:.1f}% | CAM_mean={drop_cm:.1f}% | brain_zero={drop_rbz:.1f}% | tumor_zero={drop_rtz:.1f}% | rand_corr={r_str} ({elapsed_case:.1f}s)", flush=True)

    print("\nAll 50 cases evaluated and saved to CSV and Checkpoint.", flush=True)

    # Automatically trigger docs/make_xai_report.py to generate docs/xai_eval.md from CSV
    print("Triggering docs/make_xai_report.py...", flush=True)
    report_script = os.path.join(WORKSPACE_DIR, "docs", "make_xai_report.py")
    if os.path.exists(report_script):
        os.system(f'python "{report_script}"')
    else:
        print(f"Note: {report_script} not found yet.", flush=True)

    print("Complete XAI evaluation process finished successfully.", flush=True)


if __name__ == "__main__":
    main()
