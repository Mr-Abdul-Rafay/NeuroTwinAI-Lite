"""
backend/tests/test_eeg_features.py
----------------------------------
Unit tests for Phase 2 streaming EEG / biopotential signal processor:
1. 10 Hz sine + 50 Hz mains hum (+ DC offset) -> alpha is dominant band and >= 20 dB 50 Hz reduction.
2. Windows with injected spikes (> 3x running median ptp) are rejected.
3. Leads-off windows (off=1) are marked bad and excluded from asymmetry & DB rows.
4. Asymmetry sign is positive for stronger ch2 (right) and negative for stronger ch1 (left),
   smoothed over the last 5 good windows.
5. Uses scipy.integrate.trapezoid (never np.trapz).
"""

import inspect
import math
import numpy as np
import pytest

from app.services import eeg_features
from app.services.eeg_features import (
    ChannelStreamProcessor,
    PatientEEGProcessor,
    compute_line_hum_power,
)


def test_uses_scipy_trapezoid_not_np_trapz():
    src = inspect.getsource(eeg_features)
    assert "from scipy.integrate import trapezoid" in src
    for line in src.splitlines():
        code_part = line.split("#", 1)[0]
        assert "np.trapz" not in code_part


def test_10hz_plus_50hz_hum_alpha_dominant_and_notch_attenuation():
    fs = 250.0
    proc = PatientEEGProcessor("PAT-DSP-1", fs=fs)

    # 6 seconds = three 2-second windows, streamed in 100 ms (25-sample) batches
    t = np.arange(0, 6.0, 1.0 / fs)
    dc_mv = 1650.0
    # 10 Hz alpha + strong 50 Hz line hum
    ch1 = dc_mv + 0.20 * np.sin(2.0 * np.pi * 10.0 * t) + 0.50 * np.sin(2.0 * np.pi * 50.0 * t)
    ch2 = dc_mv + 0.35 * np.sin(2.0 * np.pi * 10.0 * t) + 0.50 * np.sin(2.0 * np.pi * 50.0 * t)

    events = []
    for idx in range(0, t.size, 25):
        ev = proc.push_frame(
            fs=fs,
            ch1_samples=ch1[idx : idx + 25],
            ch2_samples=ch2[idx : idx + 25],
            off1=0,
            off2=0,
            ts=1000.0 + idx / fs,
        )
        events.extend(ev)

    assert len(events) == 3

    # Check both steady-state and initial windows achieve >= 20 dB 50 Hz reduction
    for w_idx, ev in enumerate(events):
        r1 = ev["r1"]
        raw_50 = compute_line_hum_power(r1.raw_window, fs=fs, hum_hz=50.0)
        filt_50 = compute_line_hum_power(r1.filtered_window, fs=fs, hum_hz=50.0)
        reduction_db = 10.0 * math.log10(raw_50 / max(filt_50, 1e-20))
        assert reduction_db >= 20.0, f"Window {w_idx} 50 Hz reduction was only {reduction_db:.2f} dB"

    # Steady-state window must have alpha clearly dominant in both channels
    final_bcast = events[-1]["broadcast"]
    for ch_key in ("ch1", "ch2"):
        ch_bands = final_bcast[ch_key]
        assert ch_bands["good"] is True
        alpha = ch_bands["alpha"]
        others = [ch_bands["delta"], ch_bands["theta"], ch_bands["beta"]]
        assert alpha > 0.005
        assert alpha > 10.0 * max(others), f"{ch_key} alpha ({alpha}) not dominant over {others}"


def test_injected_spike_windows_rejected():
    fs = 250.0
    ch_proc = ChannelStreamProcessor("ch1", fs=fs)
    rng = np.random.default_rng(42)

    # 3 clean 2-s windows (6 seconds) to establish running median ptp
    t_clean = np.arange(0, 6.0, 1.0 / fs)
    sig_clean = 0.10 * np.sin(2.0 * np.pi * 10.0 * t_clean) + rng.normal(0.0, 0.01, size=t_clean.size)

    clean_results = []
    for i in range(0, sig_clean.size, 25):
        clean_results.extend(ch_proc.push_samples(sig_clean[i : i + 25], off=0, fs=fs))

    assert len(clean_results) == 3
    assert all(r.good for r in clean_results)

    # 4th window has a large injected motion/blink spike (> 10x normal amplitude)
    t_spike = np.arange(0, 2.0, 1.0 / fs)
    sig_spike = 0.10 * np.sin(2.0 * np.pi * 10.0 * t_spike)
    sig_spike[200:220] += 4.5  # Large transient spike in 1-40 Hz passband

    spike_results = []
    for i in range(0, sig_spike.size, 25):
        spike_results.extend(ch_proc.push_samples(sig_spike[i : i + 25], off=0, fs=fs))

    assert len(spike_results) == 1
    assert spike_results[0].good is False
    assert spike_results[0].reason == "spike_artifact"
    # Quality over 4 windows = 3 good / 4 total = 0.75
    assert math.isclose(spike_results[0].quality, 0.75, abs_tol=1e-3)


def test_leads_off_windows_excluded_from_asymmetry_and_db():
    fs = 250.0
    proc = PatientEEGProcessor("PAT-OFF", fs=fs)
    t = np.arange(0, 2.0, 1.0 / fs)
    s1 = 0.15 * np.sin(2.0 * np.pi * 10.0 * t)
    s2 = 0.30 * np.sin(2.0 * np.pi * 10.0 * t)

    # Window 1: both electrodes on -> good window, asym emitted
    ev_good = []
    for i in range(0, t.size, 25):
        ev_good.extend(proc.push_frame(fs, s1[i : i + 25], s2[i : i + 25], off1=0, off2=0, ts=100.0))
    assert len(ev_good) == 1
    assert ev_good[0]["broadcast"]["asym"] is not None
    assert len(ev_good[0]["db_rows"]) == 2

    # Window 2: ch1 has off1=1 on just ONE frame -> entire ch1 window marked bad and excluded from asym
    ev_off = []
    for i in range(0, t.size, 25):
        off1_flag = 1 if i == 250 else 0
        ev_off.extend(proc.push_frame(fs, s1[i : i + 25], s2[i : i + 25], off1=off1_flag, off2=0, ts=102.0))

    assert len(ev_off) == 1
    bcast = ev_off[0]["broadcast"]
    assert bcast["ch1"]["good"] is False
    assert bcast["ch1"]["reason"] == "leads_off"
    assert bcast["ch1"]["alpha"] is None
    assert bcast["ch2"]["good"] is True
    assert bcast["asym"] is None
    # Only ch2 should be saved in db_rows
    assert [r["ch"] for r in ev_off[0]["db_rows"]] == ["ch2"]


def test_asymmetry_sign_and_5_window_smoothing():
    fs = 250.0
    t = np.arange(0, 12.0, 1.0 / fs)  # 6 windows of 2 s

    # Case A: Stronger right channel (ch2 > ch1) -> alpha_asym > 0
    proc_right = PatientEEGProcessor("PAT-ASYM-R", fs=fs)
    ch1_weak = 0.10 * np.sin(2.0 * np.pi * 10.0 * t)
    ch2_strong = 0.30 * np.sin(2.0 * np.pi * 10.0 * t)
    ev_r = []
    for i in range(0, t.size, 25):
        ev_r.extend(proc_right.push_frame(fs, ch1_weak[i : i + 25], ch2_strong[i : i + 25], 0, 0, ts=200.0))

    asym_r = ev_r[-1]["broadcast"]["asym"]["alpha_asym"]
    expected_ln9 = math.log(9.0)  # (0.30 / 0.10)^2 = 9
    assert asym_r > 0.0
    assert math.isclose(asym_r, expected_ln9, rel_tol=0.03)

    # Case B: Stronger left channel (ch1 > ch2) -> alpha_asym < 0
    proc_left = PatientEEGProcessor("PAT-ASYM-L", fs=fs)
    ev_l = []
    for i in range(0, t.size, 25):
        ev_l.extend(proc_left.push_frame(fs, ch2_strong[i : i + 25], ch1_weak[i : i + 25], 0, 0, ts=300.0))

    asym_l = ev_l[-1]["broadcast"]["asym"]["alpha_asym"]
    assert asym_l < 0.0
    assert math.isclose(asym_l, -expected_ln9, rel_tol=0.03)


def test_asymmetry_gate_floor_and_clamping_excludes():
    fs = 250.0
    t = np.arange(0, 4.0, 1.0 / fs)

    # Test 1: CH1 alpha = 0 (flatline zero), CH2 strong alpha -> must exclude asymmetry
    proc = PatientEEGProcessor("PAT-EXCL-1", fs=fs)
    ch1_zero = np.zeros_like(t)
    ch2_alpha = 0.30 * np.sin(2.0 * np.pi * 10.0 * t)
    events = []
    for i in range(0, t.size, 25):
        events.extend(proc.push_frame(fs, ch1_zero[i : i + 25], ch2_alpha[i : i + 25], 0, 0, ts=100.0))
    # Alpha power of ch1 is 0 (< floor), so broadcast asym must be None (Excluded)
    assert events[-1]["broadcast"]["asym"] is None

    # Test 2: If asymmetry abs(val) > 5.0 -> must exclude
    # Suppose ch1 has tiny power above 1e-4, ch2 huge amplitude so log(p2) - log(p1) > 5
    # e.g., ratio of amps > exp(2.5) ~= 12.2 -> ratio of powers > 148.4 -> log ratio > 5
    proc2 = PatientEEGProcessor("PAT-EXCL-2", fs=fs)
    # amp1 = 0.02 (power ~ 0.0002 > 1e-4), amp2 = 0.50 (power ~ 0.125) -> ln(0.125/0.0002) = ln(625) = 6.43 > 5
    ch1_tiny = 0.02 * np.sin(2.0 * np.pi * 10.0 * t)
    ch2_huge = 0.50 * np.sin(2.0 * np.pi * 10.0 * t)
    events2 = []
    for i in range(0, t.size, 25):
        events2.extend(proc2.push_frame(fs, ch1_tiny[i : i + 25], ch2_huge[i : i + 25], 0, 0, ts=200.0))
    assert events2[-1]["broadcast"]["asym"] is None

