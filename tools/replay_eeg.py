#!/usr/bin/env python3
"""
tools/replay_eeg.py
-------------------
Two-channel EEG replay transmitter through /ws/device/{patient_id}.

Behaviour:
- Searches for a PhysioNet EEG Motor Movement/Imagery .edf file if --file is provided
  or if any .edf exists in the repository. Extracts Fp1/Fp2 (or nearest frontal pair),
  converts physical units to mV, resamples to 250 Hz, and streams with source="replay".
- If no .edf file is available, generates realistic two-channel multi-band synthetic EEG
  with controlled frontal alpha asymmetry and labels source="synthetic_replay".
- Never labels replay or synthetic data as "live".
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
import time
from fractions import Fraction
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import urlencode

import numpy as np
import websockets
from dotenv import load_dotenv
from scipy.signal import resample_poly

_REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_REPO_ROOT / ".env", override=False)
load_dotenv(_REPO_ROOT / "backend" / ".env", override=False)

TARGET_FS = 250
BATCH_SIZE = 25


def build_ws_url(host: str, patient_id: str, key: str) -> str:
    clean_host = host.strip()
    if clean_host.startswith("ws://") or clean_host.startswith("wss://"):
        base = clean_host.rstrip("/")
    else:
        if ":" not in clean_host:
            clean_host = f"{clean_host}:8000"
        base = f"ws://{clean_host}"
    query = urlencode({"key": key})
    return f"{base}/ws/device/{patient_id}?{query}"


def find_repo_edf() -> Optional[Path]:
    search_dirs = [_REPO_ROOT / "data", _REPO_ROOT / "backend" / "data", _REPO_ROOT / "tools"]
    for d in search_dirs:
        if d.exists():
            matches = sorted(d.rglob("*.edf"))
            if matches:
                return matches[0]
    return None


def _clean_edf_label(lbl: str) -> str:
    s = lbl.strip().upper().replace("EEG", "").strip()
    return s.rstrip(".").replace("-REF", "").replace("-LE", "").strip()


def load_edf_frontal_pair_250hz(edf_path: Path) -> Tuple[np.ndarray, np.ndarray, str, str]:
    """
    Parse a standard 16-bit EDF file without requiring heavy external EDF packages,
    extract Fp1/Fp2 (or nearest frontal pair), convert to mV, and resample to 250 Hz.
    """
    with open(edf_path, "rb") as f:
        hdr = f.read(256)
        if len(hdr) < 256:
            raise ValueError(f"Invalid EDF header in {edf_path}")
        num_records = int(hdr[236:244].decode("ascii").strip() or "-1")
        record_duration_s = float(hdr[244:252].decode("ascii").strip())
        ns = int(hdr[252:256].decode("ascii").strip())

        def _read_fields(width: int) -> list[str]:
            raw = f.read(ns * width)
            return [raw[i * width : (i + 1) * width].decode("ascii", errors="ignore") for i in range(ns)]

        labels = _read_fields(16)
        _transducers = _read_fields(80)
        phys_dims = [d.strip() for d in _read_fields(8)]
        phys_mins = [float(x.strip()) for x in _read_fields(8)]
        phys_maxs = [float(x.strip()) for x in _read_fields(8)]
        dig_mins = [int(x.strip()) for x in _read_fields(8)]
        dig_maxs = [int(x.strip()) for x in _read_fields(8)]
        _prefiltering = _read_fields(80)
        samples_per_rec = [int(x.strip()) for x in _read_fields(8)]
        _reserved = _read_fields(32)

        raw_body = np.frombuffer(f.read(), dtype="<i2")

    total_spr = sum(samples_per_rec)
    if num_records <= 0:
        num_records = raw_body.size // total_spr
    raw_body = raw_body[: num_records * total_spr].reshape((num_records, total_spr))

    cleaned = [_clean_edf_label(lbl) for lbl in labels]
    candidate_pairs = [("FP1", "FP2"), ("AF3", "AF4"), ("AF7", "AF8"), ("F3", "F4"), ("F7", "F8")]
    idx1, idx2 = 0, min(1, ns - 1)
    for left_tok, right_tok in candidate_pairs:
        m1 = [i for i, c in enumerate(cleaned) if c == left_tok or c.startswith(left_tok)]
        m2 = [i for i, c in enumerate(cleaned) if c == right_tok or c.startswith(right_tok)]
        if m1 and m2:
            idx1, idx2 = m1[0], m2[0]
            break

    offsets = np.cumsum([0] + samples_per_rec)

    def _extract_mv(ch_idx: int) -> Tuple[np.ndarray, float]:
        s0, s1 = offsets[ch_idx], offsets[ch_idx + 1]
        dig = raw_body[:, s0:s1].reshape(-1).astype(np.float64)
        gain = (phys_maxs[ch_idx] - phys_mins[ch_idx]) / max(float(dig_maxs[ch_idx] - dig_mins[ch_idx]), 1.0)
        phys = (dig - dig_mins[ch_idx]) * gain + phys_mins[ch_idx]
        dim = phys_dims[ch_idx].lower()
        if "uv" in dim or "µv" in dim:
            phys = phys / 1000.0  # Convert microvolts to millivolts
        elif dim == "v":
            phys = phys * 1000.0
        orig_fs = samples_per_rec[ch_idx] / record_duration_s
        return phys, orig_fs

    sig1, fs1 = _extract_mv(idx1)
    sig2, fs2 = _extract_mv(idx2)

    def _resample_to_250(sig: np.ndarray, orig_fs: float) -> np.ndarray:
        if abs(orig_fs - TARGET_FS) < 1e-3:
            return sig
        frac = Fraction(int(round(TARGET_FS * 100)), int(round(orig_fs * 100))).limit_denominator(500)
        return resample_poly(sig, frac.numerator, frac.denominator)

    ch1_250 = _resample_to_250(sig1, fs1)
    ch2_250 = _resample_to_250(sig2, fs2)
    n = min(ch1_250.size, ch2_250.size)
    return ch1_250[:n], ch2_250[:n], labels[idx1].strip(), labels[idx2].strip()


def generate_synthetic_eeg_250hz(duration_s: float = 60.0, asym_direction: str = "right", seed: int = 7) -> Tuple[np.ndarray, np.ndarray]:
    """
    Generate realistic multi-band synthetic 2-channel EEG (delta, theta, alpha, beta + 1/f noise)
    at 250 Hz in mV with known frontal alpha asymmetry.
    """
    rng = np.random.default_rng(seed)
    n = int(round(duration_s * TARGET_FS))
    t = np.arange(n, dtype=np.float64) / float(TARGET_FS)

    if asym_direction == "left":
        alpha_amp_ch1, alpha_amp_ch2 = 0.060, 0.025  # Stronger left -> alpha_asym < 0
    else:
        alpha_amp_ch1, alpha_amp_ch2 = 0.025, 0.060  # Stronger right -> alpha_asym > 0

    def _make_channel(alpha_amp: float, phase_shift: float) -> np.ndarray:
        delta = 0.018 * np.sin(2.0 * np.pi * 2.5 * t + phase_shift)
        theta = 0.014 * np.sin(2.0 * np.pi * 6.0 * t + 0.7 * phase_shift)
        # Amplitude-modulated 10 Hz alpha spindle
        envelope = 0.85 + 0.15 * np.sin(2.0 * np.pi * 0.25 * t)
        alpha = alpha_amp * envelope * np.sin(2.0 * np.pi * 10.0 * t + 0.3 * phase_shift)
        beta = 0.009 * np.sin(2.0 * np.pi * 20.0 * t + 1.3 * phase_shift)
        noise = rng.normal(0.0, 0.006, size=n)
        return delta + theta + alpha + beta + noise

    ch1 = _make_channel(alpha_amp_ch1, 0.1)
    ch2 = _make_channel(alpha_amp_ch2, 0.6)
    return ch1, ch2


def get_dataset_label_for_file(path: Path) -> str:
    name = path.name.upper()
    if "R02" in name or "CLOSED" in name:
        return "PhysioNet EEGMMIDB, subject S001, run R02 (eyes closed), healthy volunteer"
    if "R01" in name or "OPEN" in name:
        return "PhysioNet EEGMMIDB, subject S001, run R01 (eyes open), healthy volunteer"
    return f"PhysioNet EEG ({path.name}), 250 Hz Fp1/Fp2"


def find_repo_edfs() -> list[Path]:
    search_dirs = [_REPO_ROOT / "data", _REPO_ROOT / "backend" / "data", _REPO_ROOT / "tools"]
    edfs: list[Path] = []
    for d in search_dirs:
        if d.exists():
            matches = sorted(d.rglob("*.edf"))
            for m in matches:
                if m not in edfs:
                    edfs.append(m)
    return edfs


async def run_replay(args: argparse.Namespace) -> int:
    key = args.key or os.environ.get("NEUROTWIN_DEVICE_KEY", "").strip()
    if not key:
        print(
            "ERROR: Device key required via --key or NEUROTWIN_DEVICE_KEY environment variable.",
            file=sys.stderr,
        )
        return 2

    # Resolve input files: allow 1 or 2 files
    target_files: list[Path] = []
    if args.file:
        raw_files = args.file if isinstance(args.file, list) else [args.file]
        for f in raw_files:
            p = Path(f)
            if p.exists():
                target_files.append(p)
            else:
                print(f"WARNING: Specified file not found: {p}", file=sys.stderr)
    if not target_files:
        repo_edfs = find_repo_edfs()
        target_files = repo_edfs[:2]

    loaded_tracks = []
    if target_files:
        for p in target_files:
            ch1_s, ch2_s, lbl1, lbl2 = load_edf_frontal_pair_250hz(p)
            dset_lbl = get_dataset_label_for_file(p)
            loaded_tracks.append({
                "ch1": ch1_s,
                "ch2": ch2_s,
                "labels": (lbl1, lbl2),
                "dataset": dset_lbl,
                "file": p,
                "source": "replay",
            })
            print(
                f"[replay_eeg] Loaded EDF '{p.name}' ({lbl1}, {lbl2}), "
                f"resampled to {TARGET_FS} Hz ({ch1_s.size / TARGET_FS:.1f} s) | dataset='{dset_lbl}'"
            )

    if not loaded_tracks:
        ch1_syn, ch2_syn = generate_synthetic_eeg_250hz(
            duration_s=max(args.duration or 60.0, 20.0),
            asym_direction=args.asym_direction,
            seed=args.seed,
        )
        dset_lbl = "Synthetic benchmark EEG (multi-band alpha-dominant), 250 Hz"
        loaded_tracks.append({
            "ch1": ch1_syn,
            "ch2": ch2_syn,
            "labels": ("Fp1-syn", "Fp2-syn"),
            "dataset": dset_lbl,
            "file": None,
            "source": "synthetic_replay",
        })
        expected_sign = "positive (> 0, stronger ch2/right)" if args.asym_direction == "right" else "negative (< 0, stronger ch1/left)"
        print(
            f"[replay_eeg] No EDF file provided/found; generated synthetic EEG "
            f"| dataset='{dset_lbl}' | expected alpha_asym: {expected_sign}"
        )

    ws_url = build_ws_url(args.host, args.patient, key)
    frame_interval_s = BATCH_SIZE / float(TARGET_FS)
    cursors = [0] * len(loaded_tracks)
    frame_idx = 0
    start_wall = time.monotonic()
    current_track_idx = 0

    async with websockets.connect(ws_url, ping_interval=20, ping_timeout=20) as ws:
        init_src = loaded_tracks[0]["source"]
        print(f"[replay_eeg] Connected to {ws_url.split('?')[0]} for patient={args.patient} (source={init_src})")
        next_tick = time.monotonic()

        while True:
            elapsed = time.monotonic() - start_wall
            if args.duration and elapsed >= args.duration:
                print(f"[replay_eeg] Completed {args.duration:.1f}s ({frame_idx} frames). Closing.")
                return 0

            # Alternate between files every 40 s if multiple files loaded
            if len(loaded_tracks) > 1 and getattr(args, "loop", True):
                new_idx = int(elapsed // 40.0) % len(loaded_tracks)
                if new_idx != current_track_idx:
                    current_track_idx = new_idx
                    print(
                        f"[replay_eeg] Switched to track {current_track_idx + 1}/{len(loaded_tracks)}: "
                        f"'{loaded_tracks[current_track_idx]['dataset']}'"
                    )

            track = loaded_tracks[current_track_idx]
            ch1_stream = track["ch1"]
            ch2_stream = track["ch2"]
            cursor = cursors[current_track_idx]
            total_samples = ch1_stream.size

            if cursor + BATCH_SIZE > total_samples:
                if args.once or not getattr(args, "loop", True):
                    print(f"[replay_eeg] Reached end of recording ({frame_idx} frames). Closing.")
                    return 0
                cursor = 0

            s1 = ch1_stream[cursor : cursor + BATCH_SIZE]
            s2 = ch2_stream[cursor : cursor + BATCH_SIZE]
            cursors[current_track_idx] = cursor + BATCH_SIZE

            # Integrity: Send hr=0, omit temp completely, off1=off2=0 (schema compliant)
            frame = {
                "fs": TARGET_FS,
                "ch1": [round(float(v), 5) for v in s1],
                "ch2": [round(float(v), 5) for v in s2],
                "off1": 0,
                "off2": 0,
                "hr": 0.0,
                "source": track["source"],
                "dataset": track["dataset"][:120],
            }

            await ws.send(json.dumps(frame))
            frame_idx += 1

            next_tick += frame_interval_s
            sleep_s = next_tick - time.monotonic()
            if sleep_s > 0:
                await asyncio.sleep(sleep_s)
            else:
                next_tick = time.monotonic()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="NeuroTwinAI-Lite Two-Channel EEG Replay Tool")
    parser.add_argument("--patient", required=True, help="Patient ID (e.g. PAT-001)")
    parser.add_argument("--key", default=None, help="Device key (defaults to NEUROTWIN_DEVICE_KEY)")
    parser.add_argument("--host", default="127.0.0.1:8000", help="Backend host[:port] (default 127.0.0.1:8000)")
    parser.add_argument(
        "--file",
        nargs="*",
        default=None,
        help="Optional path(s) to one or two PhysioNet .edf recordings (e.g. --file data/replay/S001R01.edf data/replay/S001R02.edf)",
    )
    parser.add_argument(
        "--asym-direction",
        choices=["right", "left"],
        default="right",
        help="Alpha asymmetry direction when generating synthetic_replay (default: right -> alpha_asym > 0)",
    )
    parser.add_argument("--loop", dest="loop", action="store_true", default=True, help="Loop recording continuously until interrupted (default: True, alternates files every 40s)")
    parser.add_argument("--no-loop", dest="loop", action="store_false", help="Do not loop; play recording once and stop")
    parser.add_argument("--duration", type=float, default=None, help="Optional run duration limit in seconds (e.g. 60)")
    parser.add_argument("--once", action="store_true", help="Stop at end of recording instead of looping (alias for --no-loop)")
    parser.add_argument("--seed", type=int, default=7, help="RNG seed for synthetic fallback")
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    try:
        rc = asyncio.run(run_replay(args))
    except KeyboardInterrupt:
        print("\n[replay_eeg] Stopped by user.")
        rc = 0
    sys.exit(rc)


if __name__ == "__main__":
    main()

