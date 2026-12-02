"""
backend/scripts/prefetch_test_cases.py
--------------------------------------
Pre-fetches remaining test case .npy files from Google Drive in parallel (8 threads)
so that evaluate_all_125_test_dice.py runs at full speed without sequential download delays.
"""

import os
import sys
import time
import csv
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
prep_dir = "G:/My Drive/NeuroTwinAi-Lite/preprocessed_data"
source_dir = "G:/My Drive/NeuroTwinAI/source_code"

test_patients = list(np.load(os.path.join(source_dir, "test_patients.npy"), allow_pickle=True))
csv_path = PROJECT_ROOT / "docs" / "model_dice_125_test_cases.csv"

completed_ids = set()
if csv_path.exists():
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            completed_ids.add(row["case_id"])

remaining = [str(p) for p in test_patients if str(p) not in completed_ids]
print(f"Total test cases: {len(test_patients)}, Already evaluated: {len(completed_ids)}, Remaining to prefetch: {len(remaining)}", flush=True)

def prefetch_case(case_id):
    cdir = os.path.join(prep_dir, case_id)
    m_path = os.path.join(cdir, "mri.npy")
    s_path = os.path.join(cdir, "seg.npy")
    t0 = time.time()
    
    # Pre-fetch mri
    for attempt in range(6):
        try:
            with open(m_path, "rb") as f:
                _ = f.read() # read entire file into cache
            break
        except Exception:
            time.sleep(2.0)

    # Pre-fetch seg
    for attempt in range(6):
        try:
            with open(s_path, "rb") as f:
                _ = f.read() # read entire file into cache
            break
        except Exception:
            time.sleep(2.0)

    elapsed = time.time() - t0
    return case_id, elapsed

with ThreadPoolExecutor(max_workers=6) as executor:
    futures = [executor.submit(prefetch_case, cid) for cid in remaining]
    for idx, fut in enumerate(futures):
        cid, el = fut.result()
        if (idx + 1) % 5 == 0 or (idx + 1) == len(remaining):
            print(f"  Prefetched [{idx+1:02d}/{len(remaining)}] {cid} in {el:.1f}s", flush=True)

print("Prefetch complete! All files are now in Google Drive local cache.", flush=True)
