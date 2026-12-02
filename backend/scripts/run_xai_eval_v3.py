"""
backend/scripts/run_xai_eval_v3.py
----------------------------------
Next-generation rigorous XAI evaluation addressing all user requests:
1. Deletion test with matched budgets k in {5, 10, 25, 50} blocks:
   - CAM top-k (zero and brain-mean infill)
   - Random-k inside predicted tumor (5 seeds, zero and brain-mean infill)
   - Random-k inside brain mask (5 seeds, zero and brain-mean infill)
   - Budget capped at effective tumor pool size: k_eff = min(k, tumor_pool_size)
   - Tumor pool size distribution logged and reported.
2. Randomization check:
   - 3 fixed seeds [42, 123, 456] per case on 25 cases.
   - Mean/SD across seeds and cases recorded.
3. Pointing game:
   - Resamples per-case binary hits for bootstrap CI.
   - Exact binomial CI (Clopper-Pearson).
   - Names all missed cases.
4. Resource profiling:
   - Real-time psutil 50 ms daemon thread tracking peak process RSS per case.
   - Logged directly in the CSV.
5. Continuous persistence & resume:
   - Saves checkpoint JSON and updates docs/xai_eval_per_case.csv after EVERY case.
   - Prints unbuffered progress "[k/50] case_id ...".
"""

import os
import sys
import time
import csv
import json
import threading
import numpy as np
import tensorflow as tf
from scipy import stats
from scipy.ndimage import distance_transform_edt
import psutil

sys.stdout.reconfigure(line_buffering=True)
sys.stderr.reconfigure(line_buffering=True)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
WORKSPACE_DIR = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.services.model_service import get_model
from app.services.gradcam3d import compute_gradcam3d

CHECKPOINT_PATH = os.path.join(SCRIPT_DIR, ".checkpoint_xai_eval_v3.json")
CSV_PATH = os.path.join(WORKSPACE_DIR, "docs", "xai_eval_per_case.csv")

CSV_FIELDNAMES = [
    "case_id", "status", "hit_gt_wt", "hit_gt_tc", "hit_model_pred",
    "peak_to_gt_wt_dist_mm", "cam_mass_gt_wt_pct",
    "cam_mass_within_5mm_pct", "cam_mass_within_10mm_pct",
    "cam_mass_brain_pct", "enrichment_ratio",
    "tumor_pool_size",
    # Matched budget deletion tests k in {5, 10, 25, 50}
    "drop_cam_zero_k5", "drop_cam_mean_k5", "drop_rand_tumor_zero_k5", "drop_rand_tumor_mean_k5", "drop_rand_brain_zero_k5", "drop_rand_brain_mean_k5",
    "drop_cam_zero_k10", "drop_cam_mean_k10", "drop_rand_tumor_zero_k10", "drop_rand_tumor_mean_k10", "drop_rand_brain_zero_k10", "drop_rand_brain_mean_k10",
    "drop_cam_zero_k25", "drop_cam_mean_k25", "drop_rand_tumor_zero_k25", "drop_rand_tumor_mean_k25", "drop_rand_brain_zero_k25", "drop_rand_brain_mean_k25",
    "drop_cam_zero_k50", "drop_cam_mean_k50", "drop_rand_tumor_zero_k50", "drop_rand_tumor_mean_k50", "drop_rand_brain_zero_k50", "drop_rand_brain_mean_k50",
    # Legacy 10% columns for compatibility
    "drop_cam_pct", "drop_cam_mean_pct", "drop_rand_brain_pct", "drop_rand_brain_mean_pct", "drop_rand_tumor_pct", "drop_rand_tumor_mean_pct",
    "spearman_et_wt_corr",
    # 3-seed randomization check
    "rand_corr_s42", "rand_corr_s123", "rand_corr_s456", "spearman_randomization_corr",
    "peak_rss_mb", "runtime_seconds"
]


class MemoryTracker:
    def __init__(self, interval_sec=0.05):
        self.interval_sec = interval_sec
        self.peak_rss = 0.0
        self._stop_event = threading.Event()
        self._thread = None
        self._proc = psutil.Process()

    def _monitor(self):
        while not self._stop_event.is_set():
            try:
                rss = self._proc.memory_info().rss / (1024.0 * 1024.0)
                if rss > self.peak_rss:
                    self.peak_rss = rss
            except Exception:
                pass
            time.sleep(self.interval_sec)

    def start(self):
        self.peak_rss = self._proc.memory_info().rss / (1024.0 * 1024.0)
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._monitor, daemon=True)
        self._thread.start()

    def stop(self) -> float:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=0.2)
        try:
            rss = self._proc.memory_info().rss / (1024.0 * 1024.0)
            if rss > self.peak_rss:
                self.peak_rss = rss
        except Exception:
            pass
        return self.peak_rss


def safe_load_npy(file_path: str, max_retries: int = 6, delay: float = 2.0) -> np.ndarray:
    for attempt in range(max_retries):
        try:
            return np.load(file_path)
        except Exception as e:
            if attempt == max_retries - 1:
                raise RuntimeError(f"Failed to load {file_path} after {max_retries} attempts: {e}")
            time.sleep(delay)


def evaluate_matched_deletion(model, mri_vol, cam_vol, pred_mask, brain_mask, block_size=8, k_values=[5, 10, 25, 50], predict_fn=None):
    """
    Evaluates deletion with matched budgets k in {5, 10, 25, 50}:
    - CAM top-k (zero and brain-mean infill)
    - Random-k inside predicted tumor (5 seeds, zero and brain-mean infill)
    - Random-k inside brain mask (5 seeds, zero and brain-mean infill)
    """
    if predict_fn is not None:
        orig_target_voxels = float(predict_fn(np.expand_dims(mri_vol, 0)))
    else:
        orig_pred = model(np.expand_dims(mri_vol, 0), training=False).numpy()[0]
        orig_mask = np.argmax(orig_pred, axis=-1)
        orig_target_voxels = float(np.sum(orig_mask > 0))

    def _eval_vol(vol):
        if predict_fn is not None:
            return float(predict_fn(np.expand_dims(vol, 0)))
        p = np.argmax(model(np.expand_dims(vol, 0), training=False).numpy()[0], -1)
        return float(np.sum(p > 0))

    if orig_target_voxels == 0:
        res = {"tumor_pool_size": 0}
        for k in k_values:
            for cond in ["cam_zero", "cam_mean", "rand_tumor_zero", "rand_tumor_mean", "rand_brain_zero", "rand_brain_mean"]:
                res[f"drop_{cond}_k{k}"] = 0.0
        return res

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
    P_tumor = len(tumor_blocks)
    P_brain = len(brain_blocks)

    # Brain mean intensities per channel
    brain_means = [float(np.mean(mri_vol[..., c][brain_mask])) if np.any(brain_mask) else 0.0 for c in range(3)]

    deletion_results = {"tumor_pool_size": P_tumor}
    seeds = [42, 123, 456, 789, 1011]
    last_tumor_eval = None  # Cache if k_t doesn't change

    for k in k_values:
        # Effective budget capped by tumor pool
        k_eff = max(1, min(k, P_tumor)) if P_tumor > 0 else 1

        # 1. CAM top-k_eff blocks
        cam_del_z = mri_vol.copy()
        cam_del_m = mri_vol.copy()
        for _, (si, sj, sk) in cam_block_scores[:k_eff]:
            cam_del_z[si:si+block_size, sj:sj+block_size, sk:sk+block_size, :] = 0.0
            for c in range(3):
                cam_del_m[si:si+block_size, sj:sj+block_size, sk:sk+block_size, c] = brain_means[c]

        pz_cnt = _eval_vol(cam_del_z)
        pm_cnt = _eval_vol(cam_del_m)
        drop_cam_z = max(0.0, (orig_target_voxels - pz_cnt) / orig_target_voxels) * 100.0
        drop_cam_m = max(0.0, (orig_target_voxels - pm_cnt) / orig_target_voxels) * 100.0

        # 2. Random-k_eff inside PREDICTED TUMOR (5 seeds)
        pool_t = tumor_blocks if P_tumor > 0 else brain_blocks
        k_t = min(k_eff, len(pool_t))

        if last_tumor_eval is not None and last_tumor_eval[0] == k_t:
            rt_z_mean, rt_m_mean = last_tumor_eval[1], last_tumor_eval[2]
        elif k_t == len(pool_t):
            # All blocks in tumor pool selected: identical across all seeds
            v_tz = mri_vol.copy()
            v_tm = mri_vol.copy()
            for si, sj, sk in pool_t:
                v_tz[si:si+block_size, sj:sj+block_size, sk:sk+block_size, :] = 0.0
                for c in range(3):
                    v_tm[si:si+block_size, sj:sj+block_size, sk:sk+block_size, c] = brain_means[c]
            ptz_cnt = _eval_vol(v_tz)
            ptm_cnt = _eval_vol(v_tm)
            rt_z_mean = max(0.0, (orig_target_voxels - ptz_cnt) / orig_target_voxels) * 100.0
            rt_m_mean = max(0.0, (orig_target_voxels - ptm_cnt) / orig_target_voxels) * 100.0
            last_tumor_eval = (k_t, rt_z_mean, rt_m_mean)
        else:
            rt_z_drops = []
            rt_m_drops = []
            for s in seeds:
                rng = np.random.default_rng(s)
                chosen = rng.choice(len(pool_t), size=k_t, replace=False)
                v_tz = mri_vol.copy()
                v_tm = mri_vol.copy()
                for idx in chosen:
                    si, sj, sk = pool_t[idx]
                    v_tz[si:si+block_size, sj:sj+block_size, sk:sk+block_size, :] = 0.0
                    for c in range(3):
                        v_tm[si:si+block_size, sj:sj+block_size, sk:sk+block_size, c] = brain_means[c]
                ptz_cnt = _eval_vol(v_tz)
                ptm_cnt = _eval_vol(v_tm)
                rt_z_drops.append(max(0.0, (orig_target_voxels - ptz_cnt) / orig_target_voxels) * 100.0)
                rt_m_drops.append(max(0.0, (orig_target_voxels - ptm_cnt) / orig_target_voxels) * 100.0)
            rt_z_mean = float(np.mean(rt_z_drops))
            rt_m_mean = float(np.mean(rt_m_drops))
            last_tumor_eval = (k_t, rt_z_mean, rt_m_mean)

        # 3. Random-k_eff inside BRAIN MASK (5 seeds)
        rb_z_drops = []
        rb_m_drops = []
        pool_b = brain_blocks if P_brain >= k_eff else [b for _, b in cam_block_scores]
        k_b = min(k_eff, len(pool_b))
        for s in seeds:
            rng = np.random.default_rng(s)
            chosen = rng.choice(len(pool_b), size=k_b, replace=False)
            v_bz = mri_vol.copy()
            v_bm = mri_vol.copy()
            for idx in chosen:
                si, sj, sk = pool_b[idx]
                v_bz[si:si+block_size, sj:sj+block_size, sk:sk+block_size, :] = 0.0
                for c in range(3):
                    v_bm[si:si+block_size, sj:sj+block_size, sk:sk+block_size, c] = brain_means[c]
            pbz_cnt = _eval_vol(v_bz)
            pbm_cnt = _eval_vol(v_bm)
            rb_z_drops.append(max(0.0, (orig_target_voxels - pbz_cnt) / orig_target_voxels) * 100.0)
            rb_m_drops.append(max(0.0, (orig_target_voxels - pbm_cnt) / orig_target_voxels) * 100.0)

        deletion_results[f"drop_cam_zero_k{k}"] = drop_cam_z
        deletion_results[f"drop_cam_mean_k{k}"] = drop_cam_m
        deletion_results[f"drop_rand_tumor_zero_k{k}"] = rt_z_mean
        deletion_results[f"drop_rand_tumor_mean_k{k}"] = rt_m_mean
        deletion_results[f"drop_rand_brain_zero_k{k}"] = float(np.mean(rb_z_drops))
        deletion_results[f"drop_rand_brain_mean_k{k}"] = float(np.mean(rb_m_drops))

    return deletion_results


def save_checkpoint_and_csv(records: list):
    with open(CHECKPOINT_PATH, "w", encoding="utf-8") as f:
        json.dump(records, f, indent=2)

    with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDNAMES)
        writer.writeheader()
        for r in records:
            row = {}
            for fn in CSV_FIELDNAMES:
                val = r.get(fn)
                if val is None or (isinstance(val, float) and np.isnan(val)):
                    row[fn] = ""
                elif isinstance(val, (float, np.floating)):
                    row[fn] = round(float(val), 4 if "corr" in fn else 2)
                else:
                    row[fn] = val
            writer.writerow(row)


def is_record_complete_v3(r: dict, needs_rand: bool) -> bool:
    if r.get("status") == "no_predicted_target":
        return True
    if r.get("status") != "ok":
        return False
    required_keys = [
        "hit_gt_wt", "hit_gt_tc", "hit_model_pred", "peak_to_gt_wt_dist_mm",
        "cam_mass_gt_wt_pct", "cam_mass_within_5mm_pct", "cam_mass_within_10mm_pct",
        "cam_mass_brain_pct", "enrichment_ratio", "tumor_pool_size",
        "drop_cam_zero_k5", "drop_cam_mean_k5", "drop_rand_tumor_zero_k5", "drop_rand_tumor_mean_k5", "drop_rand_brain_zero_k5", "drop_rand_brain_mean_k5",
        "drop_cam_zero_k10", "drop_cam_mean_k10", "drop_rand_tumor_zero_k10", "drop_rand_tumor_mean_k10", "drop_rand_brain_zero_k10", "drop_rand_brain_mean_k10",
        "drop_cam_zero_k25", "drop_cam_mean_k25", "drop_rand_tumor_zero_k25", "drop_rand_tumor_mean_k25", "drop_rand_brain_zero_k25", "drop_rand_brain_mean_k25",
        "drop_cam_zero_k50", "drop_cam_mean_k50", "drop_rand_tumor_zero_k50", "drop_rand_tumor_mean_k50", "drop_rand_brain_zero_k50", "drop_rand_brain_mean_k50",
        "peak_rss_mb", "runtime_seconds"
    ]
    for k in required_keys:
        if r.get(k) is None:
            return False
    if needs_rand:
        if r.get("rand_corr_s42") is None or r.get("rand_corr_s123") is None or r.get("rand_corr_s456") is None:
            return False
    return True


def main():
    print("=" * 80, flush=True)
    print("NeuroTwinAI-Lite: Complete XAI Evaluation Pipeline (Version 3)", flush=True)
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

    assert len(train_patients.intersection(set(val_subset))) == 0
    assert len(train_patients.intersection(set(test_subset))) == 0
    assert len(set(val_subset).intersection(set(test_subset))) == 0
    print("Zero overlap confirmed between Train, Val, and Test subsets.", flush=True)

    model = get_model()
    best_layer = "conv3d_72"

    @tf.function
    def fast_predict_wt_count(v):
        probs = model(v, training=False)
        mask = tf.argmax(probs, axis=-1)
        return tf.reduce_sum(tf.cast(mask > 0, tf.float32))

    # Warm up graph execution
    _dummy = np.zeros((1, 128, 128, 128, 3), dtype=np.float32)
    _ = fast_predict_wt_count(_dummy)

    # Checkpoint loading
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
    tracker = MemoryTracker(interval_sec=0.05)

    for idx, case_id in enumerate(test_subset):
        k = idx + 1
        needs_rand = (idx < 25)

        existing_rec = records_by_case.get(case_id)
        if existing_rec and is_record_complete_v3(existing_rec, needs_rand):
            print(f"[{k}/50] {case_id}: Loaded from checkpoint (status={existing_rec['status']})", flush=True)
            records_list.append(existing_rec)
            save_checkpoint_and_csv(records_list)
            continue

        t0_case = time.time()
        tracker.start()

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

        pred_probs = model(np.expand_dims(mri, 0), training=False).numpy()[0]
        pred_mask = np.argmax(pred_probs, axis=-1)
        pred_wt_voxels = int(np.sum(pred_mask > 0))

        if pred_wt_voxels == 0:
            peak_rss = tracker.stop()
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
                "tumor_pool_size": 0,
                "drop_cam_zero_k5": None, "drop_cam_mean_k5": None, "drop_rand_tumor_zero_k5": None, "drop_rand_tumor_mean_k5": None, "drop_rand_brain_zero_k5": None, "drop_rand_brain_mean_k5": None,
                "drop_cam_zero_k10": None, "drop_cam_mean_k10": None, "drop_rand_tumor_zero_k10": None, "drop_rand_tumor_mean_k10": None, "drop_rand_brain_zero_k10": None, "drop_rand_brain_mean_k10": None,
                "drop_cam_zero_k25": None, "drop_cam_mean_k25": None, "drop_rand_tumor_zero_k25": None, "drop_rand_tumor_mean_k25": None, "drop_rand_brain_zero_k25": None, "drop_rand_brain_mean_k25": None,
                "drop_cam_zero_k50": None, "drop_cam_mean_k50": None, "drop_rand_tumor_zero_k50": None, "drop_rand_tumor_mean_k50": None, "drop_rand_brain_zero_k50": None, "drop_rand_brain_mean_k50": None,
                "drop_cam_pct": None, "drop_cam_mean_pct": None, "drop_rand_brain_pct": None, "drop_rand_brain_mean_pct": None, "drop_rand_tumor_pct": None, "drop_rand_tumor_mean_pct": None,
                "spearman_et_wt_corr": None,
                "rand_corr_s42": None, "rand_corr_s123": None, "rand_corr_s456": None, "spearman_randomization_corr": None,
                "peak_rss_mb": peak_rss,
                "runtime_seconds": elapsed,
            }
            records_list.append(rec)
            records_by_case[case_id] = rec
            save_checkpoint_and_csv(records_list)
            print(f"[{k}/50] {case_id}: status=no_predicted_target (0 WT voxels predicted) in {elapsed:.2f}s", flush=True)
            continue

        # 3D Grad-CAM (WT target)
        res_wt = compute_gradcam3d(model, mri, target="wt", target_layer_name=best_layer)
        if res_wt.get("status") != "success":
            peak_rss = tracker.stop()
            elapsed = time.time() - t0_case
            rec = {
                "case_id": case_id,
                "status": f"gradcam_error_{res_wt.get('status')}",
                "hit_gt_wt": 0, "hit_gt_tc": 0, "hit_model_pred": 0,
                "peak_to_gt_wt_dist_mm": None, "cam_mass_gt_wt_pct": None,
                "cam_mass_within_5mm_pct": None, "cam_mass_within_10mm_pct": None,
                "cam_mass_brain_pct": None, "enrichment_ratio": None, "tumor_pool_size": 0,
                "peak_rss_mb": peak_rss, "runtime_seconds": elapsed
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

        # 3-Seed Randomization Check (cases 1-25)
        rand_corrs = {}
        if needs_rand:
            rand_layers = ["conv3d_72", "conv3d_73", "conv3d_74", "conv3d_75"]
            orig_weights = {l: model.get_layer(l).get_weights() for l in rand_layers}
            for seed in [42, 123, 456]:
                rng = np.random.default_rng(seed)
                for l in rand_layers:
                    w = orig_weights[l]
                    if w:
                        model.get_layer(l).set_weights([rng.normal(0, 0.05, arr.shape).astype(np.float32) for arr in w])
                res_rand = compute_gradcam3d(model, mri, target="wt", target_layer_name=best_layer)
                if res_rand.get("status") == "success":
                    c_rand = res_rand["cam_volume"]
                    r_corr, _ = stats.spearmanr(cam_wt[brain_mask][::4], c_rand[brain_mask][::4])
                    rand_corrs[seed] = float(r_corr) if not np.isnan(r_corr) else np.nan
                else:
                    rand_corrs[seed] = np.nan
            # Restore original weights immediately
            for l in rand_layers:
                model.get_layer(l).set_weights(orig_weights[l])
            mean_rand = float(np.nanmean(list(rand_corrs.values())))
        else:
            rand_corrs = {42: np.nan, 123: np.nan, 456: np.nan}
            mean_rand = np.nan

        # Matched Budget Deletion Test (k in {5, 10, 25, 50})
        del_dict = evaluate_matched_deletion(
            model=model,
            mri_vol=mri,
            cam_vol=cam_wt,
            pred_mask=pred_mask,
            brain_mask=brain_mask,
            block_size=8,
            k_values=[5, 10, 25, 50],
            predict_fn=fast_predict_wt_count
        )

        peak_rss = tracker.stop()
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
            "tumor_pool_size": del_dict["tumor_pool_size"],
            "drop_cam_zero_k5": del_dict["drop_cam_zero_k5"],
            "drop_cam_mean_k5": del_dict["drop_cam_mean_k5"],
            "drop_rand_tumor_zero_k5": del_dict["drop_rand_tumor_zero_k5"],
            "drop_rand_tumor_mean_k5": del_dict["drop_rand_tumor_mean_k5"],
            "drop_rand_brain_zero_k5": del_dict["drop_rand_brain_zero_k5"],
            "drop_rand_brain_mean_k5": del_dict["drop_rand_brain_mean_k5"],
            "drop_cam_zero_k10": del_dict["drop_cam_zero_k10"],
            "drop_cam_mean_k10": del_dict["drop_cam_mean_k10"],
            "drop_rand_tumor_zero_k10": del_dict["drop_rand_tumor_zero_k10"],
            "drop_rand_tumor_mean_k10": del_dict["drop_rand_tumor_mean_k10"],
            "drop_rand_brain_zero_k10": del_dict["drop_rand_brain_zero_k10"],
            "drop_rand_brain_mean_k10": del_dict["drop_rand_brain_mean_k10"],
            "drop_cam_zero_k25": del_dict["drop_cam_zero_k25"],
            "drop_cam_mean_k25": del_dict["drop_cam_mean_k25"],
            "drop_rand_tumor_zero_k25": del_dict["drop_rand_tumor_zero_k25"],
            "drop_rand_tumor_mean_k25": del_dict["drop_rand_tumor_mean_k25"],
            "drop_rand_brain_zero_k25": del_dict["drop_rand_brain_zero_k25"],
            "drop_rand_brain_mean_k25": del_dict["drop_rand_brain_mean_k25"],
            "drop_cam_zero_k50": del_dict["drop_cam_zero_k50"],
            "drop_cam_mean_k50": del_dict["drop_cam_mean_k50"],
            "drop_rand_tumor_zero_k50": del_dict["drop_rand_tumor_zero_k50"],
            "drop_rand_tumor_mean_k50": del_dict["drop_rand_tumor_mean_k50"],
            "drop_rand_brain_zero_k50": del_dict["drop_rand_brain_zero_k50"],
            "drop_rand_brain_mean_k50": del_dict["drop_rand_brain_mean_k50"],
            # Legacy 10% fields (using k=50 for compatibility)
            "drop_cam_pct": del_dict["drop_cam_zero_k50"],
            "drop_cam_mean_pct": del_dict["drop_cam_mean_k50"],
            "drop_rand_brain_pct": del_dict["drop_rand_brain_zero_k50"],
            "drop_rand_brain_mean_pct": del_dict["drop_rand_brain_mean_k50"],
            "drop_rand_tumor_pct": del_dict["drop_rand_tumor_zero_k50"],
            "drop_rand_tumor_mean_pct": del_dict["drop_rand_tumor_mean_k50"],
            "spearman_et_wt_corr": corr_et_wt,
            "rand_corr_s42": rand_corrs[42],
            "rand_corr_s123": rand_corrs[123],
            "rand_corr_s456": rand_corrs[456],
            "spearman_randomization_corr": mean_rand,
            "peak_rss_mb": peak_rss,
            "runtime_seconds": elapsed_case,
        }
        records_list.append(rec)
        records_by_case[case_id] = rec
        save_checkpoint_and_csv(records_list)

        r_str = f"{mean_rand:.4f}" if not np.isnan(mean_rand) else "N/A"
        print(f"[{k}/50] {case_id}: status=ok | hit_gt={hit_gt_wt} | tumor_pool={del_dict['tumor_pool_size']} | CAM_z(k50)={del_dict['drop_cam_zero_k50']:.1f}% | rand_t_z(k50)={del_dict['drop_rand_tumor_zero_k50']:.1f}% | rand_b_z(k50)={del_dict['drop_rand_brain_zero_k50']:.1f}% | rand_corr={r_str} | peak_rss={peak_rss:.1f}MB ({elapsed_case:.1f}s)", flush=True)

    print("\nAll 50 cases evaluated and saved to CSV and Checkpoint.", flush=True)

    print("Triggering docs/make_xai_report.py...", flush=True)
    report_script = os.path.join(WORKSPACE_DIR, "docs", "make_xai_report.py")
    if os.path.exists(report_script):
        os.system(f'python "{report_script}"')

    print("Complete XAI evaluation process finished successfully.", flush=True)


if __name__ == "__main__":
    main()
