import os
from pathlib import Path
import numpy as np

tp = np.load('G:/My Drive/NeuroTwinAI/source_code/test_patients.npy', allow_pickle=True)
prep = 'G:/My Drive/NeuroTwinAi-Lite/preprocessed_data'

bad = []
for idx, p in enumerate(tp):
    p_str = str(p)
    m = os.path.join(prep, p_str, 'mri.npy')
    s = os.path.join(prep, p_str, 'seg.npy')
    ms = os.path.getsize(m) if os.path.exists(m) else -1
    ss = os.path.getsize(s) if os.path.exists(s) else -1
    if ms < 100000 or ss < 100000:
        bad.append((idx, p_str, ms, ss))

print(f"Total test cases: {len(tp)}")
print(f"Bad / small / missing files count: {len(bad)}")
for b in bad:
    print(f"  Index {b[0]}: {b[1]} - mri: {b[2]} bytes, seg: {b[3]} bytes")
