"""
eeg_features.py
---------------
Streaming two-channel biopotential / experimental forehead EEG signal processor.

Pipeline per patient and channel:
1. Running DC removal (running median over recent 2 s raw sample window).
2. 50 Hz IIR notch filter (scipy.signal.iirnotch, Q=30, fs from frame) via sosfilt with persistent state.
3. 1-40 Hz 4th-order Butterworth band-pass filter via sosfilt with persistent state.
4. Every 2 s window:
   - Artifact rejection: mark window bad if any leads-off flag was set in the window
     OR if peak-to-peak amplitude > 3x running median of recent windows.
   - Signal quality = good_windows / total_windows over the last 30 s.
   - Welch PSD (nperseg = window length) and band power integration using
     scipy.integrate.trapezoid for delta (1-4 Hz), theta (4-8 Hz),
     alpha (8-12 Hz), and beta (13-30 Hz).
5. Hemispheric / frontal asymmetry (ch1 = left forehead, ch2 = right forehead):
   - band_asym = ln(power_ch2) - ln(power_ch1) for delta, theta, alpha, beta.
     Positive values indicate greater right-channel (ch2) power.
   - Emitted ONLY when both channels have good windows; smoothed over the last 5 good windows.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.integrate import trapezoid
from scipy.signal import butter, iirnotch, sosfilt, tf2sos, welch

BAND_RANGES: Dict[str, Tuple[float, float]] = {
    "delta": (1.0, 4.0),
    "theta": (4.0, 8.0),
    "alpha": (8.0, 12.0),
    "beta": (13.0, 30.0),
}

DEFAULT_WINDOW_S: float = 2.0
QUALITY_HORIZON_S: float = 30.0
ASYM_SMOOTH_WINDOWS: int = 5
NOTCH_FREQ_HZ: float = 50.0
NOTCH_Q: float = 30.0
BANDPASS_LOW_HZ: float = 1.0
BANDPASS_HIGH_HZ: float = 40.0
SPIKE_PTP_MULTIPLIER: float = 3.0
EPSILON_POWER: float = 1e-12
ALPHA_POWER_FLOOR: float = 1e-4
MAX_ASYMMETRY_ABS: float = 5.0


def compute_welch_band_powers(
    window_samples: np.ndarray,
    fs: float,
) -> Dict[str, float]:
    """
    Compute Welch PSD (nperseg = window length) and integrate band powers
    using scipy.integrate.trapezoid.
    """
    arr = np.asarray(window_samples, dtype=np.float64)
    if arr.size < 4 or fs <= 0:
        return {band: 0.0 for band in BAND_RANGES}

    freqs, psd = welch(arr, fs=float(fs), nperseg=arr.size)
    powers: Dict[str, float] = {}
    for band, (f_low, f_high) in BAND_RANGES.items():
        mask = (freqs >= f_low) & (freqs <= f_high)
        if np.count_nonzero(mask) >= 2:
            val = float(trapezoid(psd[mask], freqs[mask]))
            powers[band] = max(val, 0.0)
        elif np.count_nonzero(mask) == 1:
            df = float(freqs[1] - freqs[0]) if freqs.size > 1 else 1.0
            powers[band] = max(float(psd[mask][0]) * df, 0.0)
        else:
            powers[band] = 0.0
    return powers


def compute_line_hum_power(
    window_samples: np.ndarray,
    fs: float,
    hum_hz: float = 50.0,
    half_bw_hz: float = 2.0,
) -> float:
    """
    Integrate narrowband power around hum_hz (default 48-52 Hz) using Welch PSD
    and scipy.integrate.trapezoid. Useful for verifying >= 20 dB 50 Hz notch attenuation.
    """
    arr = np.asarray(window_samples, dtype=np.float64)
    if arr.size < 4 or fs <= 0:
        return 0.0
    freqs, psd = welch(arr, fs=float(fs), nperseg=arr.size)
    mask = (freqs >= (hum_hz - half_bw_hz)) & (freqs <= (hum_hz + half_bw_hz))
    if np.count_nonzero(mask) >= 2:
        return max(float(trapezoid(psd[mask], freqs[mask])), 0.0)
    return 0.0


@dataclass
class ChannelWindowResult:
    channel: str
    window_s: float
    good: bool
    reason: Optional[str]
    quality: float
    ptp: float
    powers: Dict[str, float]
    filtered_window: np.ndarray
    raw_window: np.ndarray


class ChannelStreamProcessor:
    """
    Stateful streaming filter + 2 s window feature extractor for a single channel.
    """

    def __init__(self, channel_name: str, fs: float = 250.0, window_s: float = DEFAULT_WINDOW_S):
        self.channel_name = channel_name
        self.window_s = float(window_s)
        self.fs: float = 0.0
        self._init_for_fs(fs)

    def _init_for_fs(self, fs: float) -> None:
        fs = float(fs)
        if fs <= 0:
            raise ValueError(f"Sampling rate fs must be positive, got {fs}")
        self.fs = fs
        self.window_samples = max(8, int(round(self.window_s * self.fs)))
        self.quality_max_windows = max(1, int(round(QUALITY_HORIZON_S / self.window_s)))

        # Bounded DC buffer (2 s of raw samples)
        self._dc_buf: Deque[float] = deque(maxlen=self.window_samples)

        # 50 Hz IIR notch (enabled whenever Nyquist > 50 Hz)
        nyq = 0.5 * self.fs
        if NOTCH_FREQ_HZ < nyq - 1.0:
            b_notch, a_notch = iirnotch(w0=NOTCH_FREQ_HZ, Q=NOTCH_Q, fs=self.fs)
            self._sos_notch: Optional[np.ndarray] = tf2sos(b_notch, a_notch)
            self._zi_notch: Optional[np.ndarray] = np.zeros(
                (self._sos_notch.shape[0], 2), dtype=np.float64
            )
        else:
            self._sos_notch = None
            self._zi_notch = None

        # 1-40 Hz Butterworth band-pass
        high_cut = min(BANDPASS_HIGH_HZ, nyq * 0.92)
        low_cut = min(BANDPASS_LOW_HZ, high_cut * 0.5)
        self._sos_bp = butter(
            4, [low_cut, high_cut], btype="bandpass", fs=self.fs, output="sos"
        )
        self._zi_bp = np.zeros((self._sos_bp.shape[0], 2), dtype=np.float64)

        # Bounded window accumulators (capped at 4 windows to guarantee bounded memory)
        max_acc = self.window_samples * 4
        self._acc_filtered: Deque[float] = deque(maxlen=max_acc)
        self._acc_raw: Deque[float] = deque(maxlen=max_acc)
        self._acc_off: Deque[int] = deque(maxlen=max_acc)

        # Bounded artifact & quality trackers over 30 s
        self._ptp_history: Deque[float] = deque(maxlen=self.quality_max_windows)
        self._good_history: Deque[bool] = deque(maxlen=self.quality_max_windows)
        self._consecutive_spikes: int = 0

    @property
    def quality(self) -> float:
        if not self._good_history:
            return 1.0
        return float(sum(1 for g in self._good_history if g)) / float(len(self._good_history))

    def push_samples(self, samples: Sequence[float], off: int, fs: Optional[float] = None) -> List[ChannelWindowResult]:
        """
        Filter a batch of incoming samples with preserved sosfilt state and
        emit zero or more completed 2 s ChannelWindowResult objects.
        """
        if fs is not None and abs(float(fs) - self.fs) > 1e-3:
            self._init_for_fs(float(fs))

        x = np.asarray(samples, dtype=np.float64)
        if x.size == 0:
            return []

        # 1. Running DC removal using running median of recent raw samples
        self._dc_buf.extend(x.tolist())
        dc_offset = float(np.median(np.fromiter(self._dc_buf, dtype=np.float64, count=len(self._dc_buf))))
        x_zero = x - dc_offset

        # 2. 50 Hz notch filter with persistent state
        if self._sos_notch is not None and self._zi_notch is not None:
            y_notch, self._zi_notch = sosfilt(self._sos_notch, x_zero, zi=self._zi_notch)
        else:
            y_notch = x_zero

        # 3. 1-40 Hz Butterworth band-pass with persistent state
        y_filt, self._zi_bp = sosfilt(self._sos_bp, y_notch, zi=self._zi_bp)

        off_flag = 1 if int(off) != 0 else 0
        self._acc_raw.extend(x_zero.tolist())
        self._acc_filtered.extend(y_filt.tolist())
        self._acc_off.extend([off_flag] * y_filt.size)

        results: List[ChannelWindowResult] = []
        while len(self._acc_filtered) >= self.window_samples:
            win_filt = np.array(
                [self._acc_filtered.popleft() for _ in range(self.window_samples)],
                dtype=np.float64,
            )
            win_raw = np.array(
                [self._acc_raw.popleft() for _ in range(self.window_samples)],
                dtype=np.float64,
            )
            win_off = [self._acc_off.popleft() for _ in range(self.window_samples)]

            results.append(self._evaluate_window(win_filt, win_raw, any(o != 0 for o in win_off)))

        return results

    def _evaluate_window(
        self,
        win_filt: np.ndarray,
        win_raw: np.ndarray,
        any_off: bool,
    ) -> ChannelWindowResult:
        ptp = float(np.ptp(win_filt))
        good = True
        reason: Optional[str] = None

        if any_off:
            good = False
            reason = "leads_off"
        else:
            is_spike = False
            if len(self._ptp_history) >= 2:
                med_ptp = float(np.median(np.fromiter(self._ptp_history, dtype=np.float64, count=len(self._ptp_history))))
                if med_ptp > EPSILON_POWER and ptp > SPIKE_PTP_MULTIPLIER * med_ptp:
                    is_spike = True

            if is_spike:
                good = False
                reason = "spike_artifact"
                self._consecutive_spikes += 1
                # Guard against permanent lockout if signal scale shifts legitimately
                if self._consecutive_spikes >= 8:
                    self._ptp_history.append(ptp)
                    self._consecutive_spikes = 0
            else:
                self._consecutive_spikes = 0
                self._ptp_history.append(ptp)

        self._good_history.append(good)
        q = self.quality
        powers = compute_welch_band_powers(win_filt, self.fs)

        return ChannelWindowResult(
            channel=self.channel_name,
            window_s=self.window_s,
            good=good,
            reason=reason,
            quality=round(q, 4),
            ptp=round(ptp, 6),
            powers=powers,
            filtered_window=win_filt,
            raw_window=win_raw,
        )


class PatientEEGProcessor:
    """
    Synchronized two-channel processor for a single patient:
    ch1 = left forehead, ch2 = right forehead.
    Computes smoothed band asymmetry over the last 5 good dual-channel windows.
    """

    def __init__(self, patient_id: str, fs: float = 250.0, window_s: float = DEFAULT_WINDOW_S):
        self.patient_id = patient_id
        self.window_s = float(window_s)
        self.ch1 = ChannelStreamProcessor("ch1", fs=fs, window_s=window_s)
        self.ch2 = ChannelStreamProcessor("ch2", fs=fs, window_s=window_s)
        self._asym_history: Deque[Dict[str, float]] = deque(maxlen=ASYM_SMOOTH_WINDOWS)
        self._pair_good_history: Deque[bool] = deque(
            maxlen=max(1, int(round(QUALITY_HORIZON_S / self.window_s)))
        )
        self.latest_broadcast: Optional[dict] = None

    def push_frame(
        self,
        fs: float,
        ch1_samples: Sequence[float],
        ch2_samples: Sequence[float],
        off1: int,
        off2: int,
        ts: float,
        source: str = "live",
        mode: str = "ecg_check",
    ) -> List[dict]:
        """
        Process a synchronized frame from ch1 and ch2.
        Returns a list of completed window event dicts, each containing:
          - "broadcast": viewer message {"type": "bands", ...}
          - "db_rows": list of rows to insert into eeg_bands table
        """
        res1_list = self.ch1.push_samples(ch1_samples, off=off1, fs=fs)
        res2_list = self.ch2.push_samples(ch2_samples, off=off2, fs=fs)

        events: List[dict] = []
        for r1, r2 in zip(res1_list, res2_list):
            both_good = bool(r1.good and r2.good)
            self._pair_good_history.append(both_good)
            pair_quality = round(
                float(sum(1 for g in self._pair_good_history if g)) / float(len(self._pair_good_history)),
                4,
            )

            asym_payload: Optional[Dict[str, float]] = None
            p1_alpha = r1.powers.get("alpha", 0.0) if r1.good else 0.0
            p2_alpha = r2.powers.get("alpha", 0.0) if r2.good else 0.0
            has_clean_alpha = both_good and (p1_alpha >= ALPHA_POWER_FLOOR) and (p2_alpha >= ALPHA_POWER_FLOOR)

            if has_clean_alpha:
                raw_asym: Dict[str, float] = {}
                for band in BAND_RANGES:
                    p1 = max(r1.powers[band], EPSILON_POWER)
                    p2 = max(r2.powers[band], EPSILON_POWER)
                    raw_asym[band] = math.log(p2) - math.log(p1)

                if abs(raw_asym["alpha"]) <= MAX_ASYMMETRY_ABS:
                    self._asym_history.append(raw_asym)
                    smoothed: Dict[str, float] = {}
                    for band in BAND_RANGES:
                        mean_val = float(np.mean([ item[band] for item in self._asym_history ]))
                        rounded = round(mean_val, 6)
                        smoothed[band] = rounded
                        smoothed[f"{band}_asym"] = rounded
                    if abs(smoothed.get("alpha_asym", 0.0)) <= MAX_ASYMMETRY_ABS:
                        smoothed["alpha_asym_latest"] = round(raw_asym["alpha"], 6)
                        smoothed["alpha_asym_smoothed"] = round(smoothed["alpha_asym"], 6)
                        smoothed["n_clean_windows"] = len(self._asym_history)
                        smoothed["quality"] = pair_quality
                        asym_payload = smoothed

            ch1_payload = {
                "delta": round(r1.powers["delta"], 6) if r1.good else None,
                "theta": round(r1.powers["theta"], 6) if r1.good else None,
                "alpha": round(r1.powers["alpha"], 6) if r1.good else None,
                "beta": round(r1.powers["beta"], 6) if r1.good else None,
                "good": r1.good,
                "reason": r1.reason,
                "quality": r1.quality,
            }
            ch2_payload = {
                "delta": round(r2.powers["delta"], 6) if r2.good else None,
                "theta": round(r2.powers["theta"], 6) if r2.good else None,
                "alpha": round(r2.powers["alpha"], 6) if r2.good else None,
                "beta": round(r2.powers["beta"], 6) if r2.good else None,
                "good": r2.good,
                "reason": r2.reason,
                "quality": r2.quality,
            }

            broadcast_msg = {
                "type": "bands",
                "ts": ts,
                "window_s": self.window_s,
                "ch1": ch1_payload,
                "ch2": ch2_payload,
                "asym": asym_payload,
                "quality": pair_quality,
                "source": source,
                "mode": mode,
            }
            self.latest_broadcast = broadcast_msg

            db_rows: List[dict] = []
            if r1.good:
                db_rows.append(
                    {
                        "ts": ts,
                        "patient_id": self.patient_id,
                        "window_s": self.window_s,
                        "ch": "ch1",
                        "delta": r1.powers["delta"],
                        "theta": r1.powers["theta"],
                        "alpha": r1.powers["alpha"],
                        "beta": r1.powers["beta"],
                        "quality": r1.quality,
                        "source": source,
                        "mode": mode,
                    }
                )
            if r2.good:
                db_rows.append(
                    {
                        "ts": ts,
                        "patient_id": self.patient_id,
                        "window_s": self.window_s,
                        "ch": "ch2",
                        "delta": r2.powers["delta"],
                        "theta": r2.powers["theta"],
                        "alpha": r2.powers["alpha"],
                        "beta": r2.powers["beta"],
                        "quality": r2.quality,
                        "source": source,
                        "mode": mode,
                    }
                )

            events.append({"broadcast": broadcast_msg, "db_rows": db_rows, "r1": r1, "r2": r2})

        return events

