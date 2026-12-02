#!/usr/bin/env python3
"""
tools/fake_device.py
--------------------
Simulated ESP32 telemetry transmitter over WebSocket (/ws/device/{patient_id}).

Streams 250 Hz two-channel biopotential frames every 100 ms (25 samples/frame):
- 10 Hz alpha-band sine + Gaussian noise at distinct amplitudes per channel
- Optional 50 Hz mains hum injection (--hum-mv) and leads-off testing (--off1 / --off2)
- Heart rate (BPM) and body temperature (C)
- Stamps source="live" ONLY when --as-live is explicitly passed; otherwise source="simulated".
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

import numpy as np
import websockets
from dotenv import load_dotenv

_REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_REPO_ROOT / ".env", override=False)
load_dotenv(_REPO_ROOT / "backend" / ".env", override=False)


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


async def stream_fake_device(args: argparse.Namespace) -> int:
    key = args.key or os.environ.get("NEUROTWIN_DEVICE_KEY", "").strip()
    if not key:
        print(
            "ERROR: Device key required via --key or NEUROTWIN_DEVICE_KEY environment variable.",
            file=sys.stderr,
        )
        return 2

    source_label = "live" if args.as_live else "simulated"
    ws_url = build_ws_url(args.host, args.patient, key)
    fs = 250
    batch_size = 25
    frame_interval_s = batch_size / float(fs)  # 0.100 s

    rng = np.random.default_rng(args.seed)
    sample_cursor = 0
    frame_idx = 0
    start_wall = time.monotonic()

    print(
        f"[fake_device] Connecting to {ws_url.split('?')[0]} | patient={args.patient} "
        f"| source={source_label} | amp1={args.amp1} mV, amp2={args.amp2} mV, hum50={args.hum_mv} mV "
        f"| off1={args.off1}, off2={args.off2}"
    )

    while True:
        if args.duration and (time.monotonic() - start_wall) >= args.duration:
            print("[fake_device] Duration complete. Exiting.")
            return 0

        try:
            async with websockets.connect(ws_url, ping_interval=20, ping_timeout=20) as ws:
                print(f"[fake_device] Connected ({source_label}). Streaming at {fs} Hz (25 samples / 100 ms)...")
                next_tick = time.monotonic()

                while True:
                    if args.duration and (time.monotonic() - start_wall) >= args.duration:
                        print(f"[fake_device] Sent {frame_idx} frames over {args.duration:.1f}s. Closing.")
                        return 0

                    t = (np.arange(batch_size, dtype=np.float64) + sample_cursor) / float(fs)
                    sample_cursor += batch_size

                    # Realistic ADC DC bias (~1650 mV midpoint) + 10 Hz test signal + optional 50 Hz hum + noise
                    hum = args.hum_mv * np.sin(2.0 * np.pi * 50.0 * t) if args.hum_mv > 0 else 0.0
                    ch1 = (
                        args.dc_mv
                        + args.amp1 * np.sin(2.0 * np.pi * 10.0 * t)
                        + hum
                        + rng.normal(0.0, args.noise_mv, size=batch_size)
                    )
                    ch2 = (
                        args.dc_mv
                        + args.amp2 * np.sin(2.0 * np.pi * 10.0 * t)
                        + hum
                        + rng.normal(0.0, args.noise_mv, size=batch_size)
                    )

                    if args.off1 == 1:
                        ch1 = np.full(batch_size, args.dc_mv, dtype=np.float64)
                    if args.off2 == 1:
                        ch2 = np.full(batch_size, args.dc_mv, dtype=np.float64)

                    elapsed = time.monotonic() - start_wall
                    hr_val = round(float(args.hr + 1.5 * math.sin(elapsed * 0.25)), 1) if args.hr > 0 else 0.0
                    temp_val = round(float(args.temp + 0.08 * math.sin(elapsed * 0.1)), 2)

                    frame = {
                        "fs": fs,
                        "ch1": [round(float(v), 4) for v in ch1],
                        "ch2": [round(float(v), 4) for v in ch2],
                        "off1": int(args.off1),
                        "off2": int(args.off2),
                        "hr": hr_val,
                        "source": source_label,
                        "dataset": "Simulated ESP32 test generator (10 Hz alpha bench signal)" if source_label == "simulated" else None,
                    }
                    # DS18B20 updates once per second (every 10th frame), plus frame 0
                    if frame_idx % 10 == 0:
                        frame["temp"] = temp_val
                    # Simulated SpO2 (only while a "finger" is present, i.e. hr > 0)
                    if args.hr > 0 and args.spo2 > 0:
                        frame["spo2"] = round(float(args.spo2 + 0.6 * math.sin(elapsed * 0.2)), 0)

                    await ws.send(json.dumps(frame))
                    frame_idx += 1

                    next_tick += frame_interval_s
                    sleep_s = next_tick - time.monotonic()
                    if sleep_s > 0:
                        await asyncio.sleep(sleep_s)
                    else:
                        next_tick = time.monotonic()

        except websockets.exceptions.ConnectionClosed as exc:
            print(f"[fake_device] Connection closed (code={exc.code}, reason={exc.reason}).", file=sys.stderr)
            if exc.code in (1008, 1009) or args.no_reconnect:
                return 1
            await asyncio.sleep(1.5)
        except OSError as exc:
            print(f"[fake_device] Socket error: {exc}. Retrying in 1.5s...", file=sys.stderr)
            if args.no_reconnect:
                return 1
            await asyncio.sleep(1.5)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="NeuroTwinAI-Lite Fake ESP32 Telemetry Device")
    parser.add_argument("--patient", required=True, help="Patient ID (e.g. PAT-001)")
    parser.add_argument("--key", default=None, help="Device key (defaults to NEUROTWIN_DEVICE_KEY)")
    parser.add_argument("--host", default="127.0.0.1:8000", help="Backend host[:port] (default 127.0.0.1:8000)")
    parser.add_argument(
        "--as-live",
        action="store_true",
        help="Stamp source='live' instead of default source='simulated'",
    )
    parser.add_argument("--amp1", type=float, default=0.15, help="CH1 10 Hz amplitude in mV (default 0.15)")
    parser.add_argument("--amp2", type=float, default=0.30, help="CH2 10 Hz amplitude in mV (default 0.30)")
    parser.add_argument("--noise-mv", type=float, default=0.02, help="Gaussian noise std in mV (default 0.02)")
    parser.add_argument("--hum-mv", type=float, default=0.0, help="Optional 50 Hz mains hum in mV (default 0.0)")
    parser.add_argument("--dc-mv", type=float, default=1650.0, help="Simulated ADC DC bias in mV (default 1650.0)")
    parser.add_argument("--off1", type=int, choices=[0, 1], default=0, help="Leads-off flag for CH1")
    parser.add_argument("--off2", type=int, choices=[0, 1], default=0, help="Leads-off flag for CH2")
    parser.add_argument("--hr", type=float, default=72.0, help="Simulated heart rate BPM (default 72.0)")
    parser.add_argument("--temp", type=float, default=36.6, help="Simulated body temperature C (default 36.6)")
    parser.add_argument("--spo2", type=float, default=97.0, help="Simulated SpO2 percent, 0 = omit (default 97)")
    parser.add_argument("--duration", type=float, default=None, help="Optional run duration in seconds")
    parser.add_argument("--seed", type=int, default=42, help="RNG seed")
    parser.add_argument("--no-reconnect", action="store_true", help="Exit immediately on disconnect")
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    try:
        rc = asyncio.run(stream_fake_device(args))
    except KeyboardInterrupt:
        print("\n[fake_device] Stopped by user.")
        rc = 0
    sys.exit(rc)


if __name__ == "__main__":
    main()

