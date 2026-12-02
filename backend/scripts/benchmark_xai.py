"""
benchmark_xai.py
----------------
Benchmark script comparing execution time, peak memory usage (tracemalloc),
and tensor properties of perturbation saliency vs Grad-CAM3D.
"""

import os
import sys
import time
import tracemalloc
from pathlib import Path
import numpy as np
import tensorflow as tf

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.model_service import get_model
from app.services.xai_service import XAIService


def run_benchmark():
    print("=" * 80)
    print("NEUROTWINAI-LITE XAI BENCHMARK PASS")
    print("=" * 80)

    print("Loading model...")
    model = get_model()

    # Load sample scan if available, else synthetic tensor
    data_dir = BACKEND_DIR / "data"
    mri_files = list(data_dir.glob("*_mri.npy")) if data_dir.exists() else []

    if mri_files:
        sample_path = mri_files[0]
        print(f"Loading sample MRI volume from: {sample_path.name}")
        mri_vol = np.load(sample_path)
    else:
        print("No sample .npy found in backend/data. Generating synthetic (128,128,128) volume...")
        mri_vol = np.random.randn(128, 128, 128).astype(np.float32)

    # Reconstruct input tensor (1, 128, 128, 128, 3)
    if mri_vol.ndim == 3:
        mri_input = np.stack([mri_vol] * 3, axis=-1)[np.newaxis].astype(np.float32)
    else:
        mri_input = mri_vol[np.newaxis, ...].astype(np.float32)

    results = []

    for method in ["perturbation", "gradcam3d"]:
        print(f"\nRunning benchmark for method='{method}'...")
        tracemalloc.start()
        t0 = time.time()

        heatmap, max_val = XAIService.generate_saliency(
            model, mri_input, target_class=3, method=method
        )

        t1 = time.time()
        current_mem, peak_mem = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        elapsed_sec = t1 - t0
        peak_mb = peak_mem / (1024 * 1024)

        # Sanity assertions
        assert heatmap.shape == (128, 128, 128), f"Invalid shape: {heatmap.shape}"
        assert heatmap.dtype == np.float32, f"Invalid dtype: {heatmap.dtype}"
        assert np.all(np.isfinite(heatmap)), "Heatmap contains NaN or Inf values!"
        assert 0.0 <= heatmap.min() <= heatmap.max() <= 1.0, f"Out of range [0, 1]: min={heatmap.min()}, max={heatmap.max()}"

        results.append({
            "method": method,
            "time_sec": elapsed_sec,
            "peak_mb": peak_mb,
            "shape": str(heatmap.shape),
            "finite": "YES",
            "min_val": float(heatmap.min()),
            "max_val": float(heatmap.max()),
        })

    print("\n" + "=" * 90)
    print("XAI BENCHMARK RESULTS SUMMARY")
    print("=" * 90)
    print(f"{'Method':<15} | {'Time (s)':<10} | {'Peak RAM (MB)':<14} | {'Output Shape':<16} | {'Finite?':<8} | {'Val Range':<15}")
    print("-" * 90)

    for r in results:
        val_range = f"[{r['min_val']:.2f}, {r['max_val']:.2f}]"
        print(f"{r['method']:<15} | {r['time_sec']:<10.2f} | {r['peak_mb']:<14.2f} | {r['shape']:<16} | {r['finite']:<8} | {val_range:<15}")

    print("=" * 90)
    print("BENCHMARK PASS: All assertions succeeded.")


if __name__ == "__main__":
    run_benchmark()
