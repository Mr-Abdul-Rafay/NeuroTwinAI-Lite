"""
routes/live.py
--------------
Live IoT telemetry WebSocket + REST + Digital Twin state endpoints.

Endpoints:
- WS   /ws/device/{patient_id}?key=...         : ESP32 / replay / fake-device ingestion
- WS   /ws/live/{patient_id}?token=...         : Authenticated clinician browser stream
- GET  /api/live/status/{patient_id}           : Device connection status, frame age, source, mode
- GET  /api/live/history/{patient_id}?minutes= : Historical vitals (1 Hz) + EEG band power (0.5 Hz)
- POST /api/live/mode                          : Set acquisition mode ("ecg_check"|"eeg_attempt"|"replay")
- GET  /api/twin/state/{patient_id}            : Combined Digital Twin state (tumour + vitals + EEG + alerts)
"""

from __future__ import annotations

import asyncio
import datetime
import hmac
import json
import logging
import math
import os
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Deque, Dict, List, Literal, Optional, Set, Tuple

import numpy as np
from dotenv import dotenv_values, load_dotenv
from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Query as QueryParam,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator
from tinydb import Query

from app import auth, database
from app.services.eeg_features import BAND_RANGES, EPSILON_POWER, PatientEEGProcessor
from app.services.telemetry_db import (
    init_telemetry_db,
    insert_eeg_band_rows,
    insert_vital_row,
    query_history,
    query_latest_telemetry,
)

logger = logging.getLogger(__name__)

# Load .env files if present without overriding explicit process env vars
_ROUTES_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _ROUTES_DIR.parent.parent
_REPO_ROOT = _BACKEND_DIR.parent
ENV_FILE_CANDIDATES: List[Path] = [_BACKEND_DIR / ".env", _REPO_ROOT / ".env"]
for _env_candidate in ENV_FILE_CANDIDATES:
    load_dotenv(_env_candidate, override=False)

router = APIRouter()

# ── Constants & Caps ──────────────────────────────────────────────────────────
MAX_DEVICE_MSG_BYTES = 8192          # 8 KB frame size cap
MAX_BAD_FRAMES = 20                  # Drop device socket after 20 invalid frames
VIEWER_QUEUE_MAXSIZE = 32            # Bounded per-viewer outbound queue (drop oldest)
STALE_THRESHOLD_S = 3.0              # Offline threshold when no frame arrives for 3 s
STALE_CHECK_INTERVAL_S = 0.5         # Background staleness monitor tick
VITALS_DB_INTERVAL_S = 1.0           # Store vitals in SQLite at 1 Hz
ALERT_DURATION_THRESHOLD_S = 10.0    # Sustained out-of-range duration for rule-based alerts
MAX_RAW_SESSION_SAMPLES = 250 * 60 * 30  # Max 30 min @ 250 Hz when NEUROTWIN_SAVE_RAW_NPY=1

ValidMode = Literal["ecg_check", "eeg_attempt", "replay"]
ValidSource = Literal["live", "simulated", "replay", "synthetic_replay"]


# ── Pydantic Schemas ──────────────────────────────────────────────────────────
FiniteFloat = Annotated[float, Field(allow_inf_nan=False)]


class DeviceFrame(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fs: FiniteFloat = Field(default=250.0, gt=0.0, le=2000.0)
    ch1: List[FiniteFloat] = Field(..., min_length=1, max_length=100)
    ch2: List[FiniteFloat] = Field(..., min_length=1, max_length=100)
    off1: StrictInt
    off2: StrictInt
    hr: FiniteFloat = Field(..., ge=0.0, le=250.0)
    temp: Optional[FiniteFloat] = Field(default=None, ge=-10.0, le=60.0)
    spo2: Optional[FiniteFloat] = Field(default=None, ge=50.0, le=100.0)
    source: Optional[ValidSource] = Field(default=None)
    dataset: Optional[str] = Field(default=None, max_length=120)

    @field_validator("dataset", mode="before")
    @classmethod
    def _validate_dataset(cls, v):
        if v is None:
            return None
        s = str(v).strip()
        if not s:
            return None
        if not all(c.isprintable() for c in s):
            raise ValueError("dataset must contain only printable plain text")
        return s[:120]

    @field_validator("off1", "off2", mode="before")
    @classmethod
    def _reject_bool_and_validate_off(cls, v):
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError("Leads-off flag must be strict integer 0 or 1")
        if v not in (0, 1):
            raise ValueError("Leads-off flag must be 0 or 1")
        return v

    @model_validator(mode="after")
    def _check_channel_lengths_match(self):
        if len(self.ch1) != len(self.ch2):
            raise ValueError("ch1 and ch2 sample arrays must have identical length")
        return self


class ModeSetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patient_id: str = Field(..., min_length=1, max_length=128)
    mode: ValidMode


# ── Viewer & Per-Patient State ────────────────────────────────────────────────
class ViewerClient:
    def __init__(self, websocket: WebSocket):
        self.websocket = websocket
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=VIEWER_QUEUE_MAXSIZE)

    def enqueue_nonblocking(self, payload: dict) -> None:
        if self.queue.full():
            try:
                self.queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            self.queue.put_nowait(payload)
        except asyncio.QueueFull:
            pass


@dataclass
class PatientLiveState:
    patient_id: str
    mode: ValidMode = "ecg_check"
    active_device_ws: Optional[WebSocket] = None
    active_device_conn_id: Optional[str] = None
    device_reported_online: bool = False
    last_frame_ts: Optional[float] = None
    last_source: Optional[str] = None
    last_dataset: Optional[str] = None
    last_hr: Optional[float] = None
    last_hr_ts: Optional[float] = None
    last_temp: Optional[float] = None
    last_temp_ts: Optional[float] = None
    last_off1: int = 0
    last_off2: int = 0
    last_vitals_db_ts: float = 0.0
    hr_abnormal_since: Optional[float] = None
    temp_abnormal_since: Optional[float] = None
    leads_off_since: Optional[float] = None
    last_close_reason: Optional[str] = None
    bad_frames_count: int = 0
    frame_timestamps: Deque[float] = field(default_factory=lambda: deque(maxlen=300))
    eeg_processor: PatientEEGProcessor = field(init=False)
    viewers: Set[ViewerClient] = field(default_factory=set)

    def __post_init__(self):
        self.eeg_processor = PatientEEGProcessor(self.patient_id, fs=250.0)

    def broadcast(self, payload: dict) -> None:
        for viewer in list(self.viewers):
            viewer.enqueue_nonblocking(payload)

    def update_alert_timers(self, ts: float, hr: float, temp: Optional[float], off1: int, off2: int) -> None:
        if hr < 40.0 or hr > 130.0:
            if self.hr_abnormal_since is None:
                self.hr_abnormal_since = ts
        else:
            self.hr_abnormal_since = None

        if temp is not None:
            if temp < 30.0 or temp > 39.0:
                if self.temp_abnormal_since is None:
                    self.temp_abnormal_since = ts
            else:
                self.temp_abnormal_since = None

        if off1 == 1 or off2 == 1:
            if self.leads_off_since is None:
                self.leads_off_since = ts
        else:
            self.leads_off_since = None


# Bounded registry of per-patient live state
_MAX_TRACKED_PATIENTS = 512
_patient_states: Dict[str, PatientLiveState] = {}
_staleness_task: Optional[asyncio.Task] = None


def get_patient_state(patient_id: str) -> PatientLiveState:
    state = _patient_states.get(patient_id)
    if state is None:
        if len(_patient_states) >= _MAX_TRACKED_PATIENTS:
            # Evict oldest idle patient with no active sockets
            for pid, st in list(_patient_states.items()):
                if st.active_device_ws is None and not st.viewers:
                    _patient_states.pop(pid, None)
                    break
        state = PatientLiveState(patient_id=patient_id)
        _patient_states[patient_id] = state
    return state


def reset_all_live_states() -> None:
    """Test helper to reset in-memory state cleanly between test cases."""
    global _staleness_task
    _patient_states.clear()
    if _staleness_task is not None and not _staleness_task.done():
        _staleness_task.cancel()
    _staleness_task = None


# ── Staleness Monitor ─────────────────────────────────────────────────────────
async def _staleness_loop() -> None:
    while True:
        try:
            await asyncio.sleep(STALE_CHECK_INTERVAL_S)
            now = time.time()
            for state in list(_patient_states.values()):
                if (
                    state.device_reported_online
                    and state.last_frame_ts is not None
                    and (now - state.last_frame_ts) >= STALE_THRESHOLD_S
                ):
                    state.device_reported_online = False
                    state.broadcast({"type": "status", "device": "offline"})
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("Error in live telemetry staleness loop: %s", exc)


def ensure_staleness_monitor() -> None:
    global _staleness_task
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    if _staleness_task is None or _staleness_task.done():
        _staleness_task = loop.create_task(_staleness_loop())


async def stop_staleness_monitor() -> None:
    global _staleness_task
    if _staleness_task is not None and not _staleness_task.done():
        _staleness_task.cancel()
        try:
            await _staleness_task
        except asyncio.CancelledError:
            pass
    _staleness_task = None


# ── Auth & Ownership Helpers ──────────────────────────────────────────────────
def _get_device_key() -> str:
    """
    Resolve NEUROTWIN_DEVICE_KEY from process environment first, falling back to
    git-ignored backend/.env (or repo-root .env). Returns "" when unset so the
    device WebSocket fails closed.
    """
    env_val = os.environ.get("NEUROTWIN_DEVICE_KEY", "").strip()
    if env_val:
        return env_val
    for env_path in ENV_FILE_CANDIDATES:
        if env_path.is_file():
            parsed = dotenv_values(env_path)
            file_val = (parsed.get("NEUROTWIN_DEVICE_KEY") or "").strip()
            if file_val:
                return file_val
    return ""


def _patient_exists_sync(patient_id: str) -> bool:
    """Return True iff `patient_id` is registered in TinyDB `patients_table`."""
    if not patient_id:
        return False
    Patient = Query()
    return bool(database.patients_table.search(Patient.id == patient_id))


def _save_raw_npy_enabled() -> bool:
    return os.environ.get("NEUROTWIN_SAVE_RAW_NPY", "").strip().lower() in ("1", "true", "yes")


def _get_current_user(authorization: Optional[str] = Header(None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authentication token",
        )
    token = authorization.split(" ", 1)[1]
    payload = auth.verify_access_token(token)
    if not payload or not payload.get("email"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or token invalid",
        )
    return payload


def _verify_patient_ownership_sync(patient_id: str, user_email: str) -> Tuple[bool, str]:
    """
    Verify that `patient_id` exists in TinyDB and belongs to `user_email`,
    matching the user_email isolation of REST routes.
    Returns (allowed, reason_code).
    """
    Patient = Query()
    owned = database.patients_table.search(
        (Patient.id == patient_id) & (Patient.user_email == user_email)
    )
    if owned:
        return True, "ok"

    any_rec = database.patients_table.search(Patient.id == patient_id)
    if any_rec:
        return False, "forbidden"
    return False, "not_found"


async def _require_patient_access(patient_id: str, user_email: str) -> None:
    allowed, reason = await asyncio.to_thread(
        _verify_patient_ownership_sync, patient_id, user_email
    )
    if not allowed:
        if reason == "forbidden":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: patient record belongs to another clinician.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Patient {patient_id} not found",
        )


def _write_raw_session_npy_sync(patient_id: str, session_id: str, raw_pairs: List[Tuple[float, float]]) -> Optional[str]:
    if not raw_pairs:
        return None
    out_dir = _BACKEND_DIR / "data" / "raw_telemetry"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts_tag = datetime.datetime.now(datetime.UTC).strftime("%Y%m%d_%H%M%S")
    safe_pid = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in patient_id)
    out_path = out_dir / f"{safe_pid}_{ts_tag}_{session_id[:8]}.npy"
    arr = np.asarray(raw_pairs, dtype=np.float32)
    np.save(str(out_path), arr)
    return str(out_path)


# ── WebSocket: Device Ingestion (/ws/device/{patient_id}) ─────────────────────
@router.websocket("/ws/device/{patient_id}")
async def ws_device_endpoint(
    websocket: WebSocket,
    patient_id: str,
    key: Optional[str] = QueryParam(default=None),
    source: Optional[str] = QueryParam(default=None),
):
    await websocket.accept()

    if not await asyncio.to_thread(_patient_exists_sync, patient_id):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Unknown patient_id")
        return

    state = get_patient_state(patient_id)

    expected_key = _get_device_key()
    if not expected_key or not key or not hmac.compare_digest(key, expected_key):
        state.last_close_reason = "Invalid or missing device key"
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Invalid or missing device key")
        return

    if source is not None and source not in ("live", "simulated", "replay", "synthetic_replay"):
        state.last_close_reason = "Invalid source parameter"
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Invalid source parameter")
        return

    state.last_close_reason = None

    conn_id = uuid.uuid4().hex
    old_ws = state.active_device_ws
    state.active_device_ws = websocket
    state.active_device_conn_id = conn_id

    if old_ws is not None and old_ws is not websocket:
        try:
            await old_ws.close(code=1012, reason="Replaced by new device connection")
        except Exception:
            pass

    bad_frames = 0
    save_raw = _save_raw_npy_enabled()
    raw_session_buf: Optional[Deque[Tuple[float, float]]] = (
        deque(maxlen=MAX_RAW_SESSION_SAMPLES) if save_raw else None
    )

    try:
        while True:
            msg = await websocket.receive()
            msg_type = msg.get("type")
            if msg_type == "websocket.disconnect":
                break

            raw_text: Optional[str] = None
            raw_size = 0
            if msg.get("text") is not None:
                raw_text = msg["text"]
                raw_size = len(raw_text.encode("utf-8"))
            elif msg.get("bytes") is not None:
                raw_bytes = msg["bytes"]
                raw_size = len(raw_bytes)
                if raw_size <= MAX_DEVICE_MSG_BYTES:
                    try:
                        raw_text = raw_bytes.decode("utf-8")
                    except UnicodeDecodeError:
                        raw_text = None

            if raw_size > MAX_DEVICE_MSG_BYTES:
                bad_frames += 1
                state.bad_frames_count += 1
                state.last_close_reason = "Frame exceeds 8 KB"
                try:
                    await websocket.send_json(
                        {
                            "type": "error",
                            "code": "oversize_frame",
                            "detail": f"Frame exceeds {MAX_DEVICE_MSG_BYTES} byte limit",
                            "bad_frames": bad_frames,
                        }
                    )
                except Exception:
                    pass
                await websocket.close(code=status.WS_1009_MESSAGE_TOO_BIG, reason="Frame exceeds 8 KB")
                break

            if raw_text is None:
                bad_frames += 1
                state.bad_frames_count += 1
                try:
                    await websocket.send_json(
                        {"type": "error", "code": "invalid_encoding", "bad_frames": bad_frames}
                    )
                except Exception:
                    pass
                if bad_frames >= MAX_BAD_FRAMES:
                    state.last_close_reason = "Too many bad frames"
                    await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Too many bad frames")
                    break
                continue

            try:
                parsed = json.loads(raw_text)
                if not isinstance(parsed, dict):
                    raise ValueError("Frame must be a JSON object")
                frame = DeviceFrame.model_validate(parsed)
            except Exception as exc:
                bad_frames += 1
                state.bad_frames_count += 1
                try:
                    await websocket.send_json(
                        {
                            "type": "error",
                            "code": "invalid_frame",
                            "detail": str(exc)[:200],
                            "bad_frames": bad_frames,
                        }
                    )
                except Exception:
                    pass
                if bad_frames >= MAX_BAD_FRAMES:
                    state.last_close_reason = "Too many bad frames"
                    await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Too many bad frames")
                    break
                continue

            # If a newer connection already replaced us, exit quietly
            if state.active_device_conn_id != conn_id:
                break

            server_ts = time.time()
            state.frame_timestamps.append(server_ts)
            effective_source: str = frame.source or source or "live"
            if frame.dataset:
                state.last_dataset = frame.dataset

            if effective_source in ("replay", "synthetic_replay"):
                state.mode = "replay"
                current_mode: str = "replay"
            else:
                current_mode: str = state.mode

            was_online = state.device_reported_online
            state.device_reported_online = True
            state.last_frame_ts = server_ts
            state.last_source = effective_source
            state.last_hr = float(frame.hr)
            state.last_hr_ts = server_ts
            if frame.temp is not None:
                state.last_temp = float(frame.temp)
                state.last_temp_ts = server_ts
            else:
                state.last_temp = None
            state.last_off1 = int(frame.off1)
            state.last_off2 = int(frame.off2)

            if effective_source == "live":
                state.update_alert_timers(server_ts, float(frame.hr), frame.temp, int(frame.off1), int(frame.off2))
            else:
                state.hr_abnormal_since = None
                state.temp_abnormal_since = None
                state.leads_off_since = None

            if not was_online:
                st_payload = {
                    "type": "status",
                    "device": "online",
                    "source": effective_source,
                    "dataset": state.last_dataset,
                    "mode": current_mode,
                    "ts": server_ts,
                }
                if effective_source != "live":
                    st_payload["vitals"] = {
                        "available": False,
                        "reason": f"source is {effective_source}",
                    }
                state.broadcast(st_payload)

            if raw_session_buf is not None:
                for s1, s2 in zip(frame.ch1, frame.ch2):
                    raw_session_buf.append((float(s1), float(s2)))

            out_frame = {
                "type": "frame",
                "fs": float(frame.fs),
                "ch1": frame.ch1,
                "ch2": frame.ch2,
                "off1": int(frame.off1),
                "off2": int(frame.off2),
                "hr": float(frame.hr),
                "temp": float(frame.temp) if frame.temp is not None else None,
                "spo2": float(frame.spo2) if frame.spo2 is not None else None,
                "server_ts": server_ts,
                "source": effective_source,
                "dataset": state.last_dataset,
                "mode": current_mode,
            }
            state.broadcast(out_frame)

            # Store vitals at 1 Hz in SQLite via asyncio.to_thread
            if (server_ts - state.last_vitals_db_ts) >= VITALS_DB_INTERVAL_S:
                state.last_vitals_db_ts = server_ts
                await asyncio.to_thread(
                    insert_vital_row,
                    server_ts,
                    patient_id,
                    float(frame.hr),
                    float(frame.temp) if frame.temp is not None else None,
                    int(frame.off1),
                    int(frame.off2),
                    effective_source,
                    current_mode,
                )

            # Streaming EEG / biopotential feature extraction (emits every 2 s window)
            window_events = state.eeg_processor.push_frame(
                fs=float(frame.fs),
                ch1_samples=frame.ch1,
                ch2_samples=frame.ch2,
                off1=int(frame.off1),
                off2=int(frame.off2),
                ts=server_ts,
                source=effective_source,
                mode=current_mode,
            )
            for ev in window_events:
                state.broadcast(ev["broadcast"])
                if ev["db_rows"]:
                    await asyncio.to_thread(insert_eeg_band_rows, ev["db_rows"])

    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning("Device WebSocket error for patient %s: %s", patient_id, exc)
    finally:
        if state.active_device_conn_id == conn_id:
            state.active_device_ws = None
            state.active_device_conn_id = None
            if state.last_close_reason is None:
                state.last_close_reason = "Device disconnected"
        if raw_session_buf:
            try:
                saved_path = await asyncio.to_thread(
                    _write_raw_session_npy_sync, patient_id, conn_id, list(raw_session_buf)
                )
                if saved_path:
                    logger.info("Saved raw session telemetry to %s", saved_path)
            except Exception as exc:
                logger.warning("Failed to write raw .npy telemetry session: %s", exc)


# ── WebSocket: Browser Viewer (/ws/live/{patient_id}) ─────────────────────────
@router.websocket("/ws/live/{patient_id}")
async def ws_live_viewer_endpoint(
    websocket: WebSocket,
    patient_id: str,
    token: Optional[str] = QueryParam(default=None),
):
    await websocket.accept()

    payload = auth.verify_access_token(token) if token else None
    user_email = payload.get("email") if payload else None
    if not user_email:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Missing or invalid JWT")
        return

    allowed, _ = await asyncio.to_thread(_verify_patient_ownership_sync, patient_id, user_email)
    if not allowed:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Patient access denied")
        return

    state = get_patient_state(patient_id)
    viewer = ViewerClient(websocket)
    state.viewers.add(viewer)

    # Enqueue immediate initial status so viewer knows mode and online/offline state
    now = time.time()
    is_online = (
        state.last_frame_ts is not None
        and (now - state.last_frame_ts) < STALE_THRESHOLD_S
    )
    if is_online:
        st_init = {
            "type": "status",
            "device": "online",
            "source": state.last_source,
            "dataset": state.last_dataset,
            "mode": state.mode,
            "ts": now,
        }
        if state.last_source != "live":
            st_init["vitals"] = {
                "available": False,
                "reason": f"source is {state.last_source}",
            }
        viewer.enqueue_nonblocking(st_init)
        if state.eeg_processor.latest_broadcast is not None:
            viewer.enqueue_nonblocking(state.eeg_processor.latest_broadcast)
    else:
        viewer.enqueue_nonblocking(
            {
                "type": "status",
                "device": "offline",
                "mode": state.mode,
                "ts": now,
            }
        )

    async def _sender_loop() -> None:
        while True:
            item = await viewer.queue.get()
            await websocket.send_json(item)

    sender_task = asyncio.create_task(_sender_loop())
    try:
        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                break
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        state.viewers.discard(viewer)
        sender_task.cancel()
        try:
            await sender_task
        except (asyncio.CancelledError, Exception):
            pass


# ── REST: Live Telemetry Endpoints (/api/live/*) ──────────────────────────────
@router.get("/api/live/status/{patient_id}", tags=["live-telemetry"])
async def get_live_status(
    patient_id: str,
    user: dict = Depends(_get_current_user),
) -> dict:
    await _require_patient_access(patient_id, user["email"])
    state = get_patient_state(patient_id)
    now = time.time()

    age_s = round(now - state.last_frame_ts, 3) if state.last_frame_ts is not None else None
    is_fresh = age_s is not None and age_s < STALE_THRESHOLD_S
    device_connected = bool(state.active_device_ws is not None and is_fresh)

    return {
        "status": "success",
        "patient_id": patient_id,
        "device_connected": device_connected,
        "last_frame_age_s": age_s,
        "source": state.last_source if is_fresh else None,
        "last_source": state.last_source,
        "mode": state.mode,
    }


@router.get("/api/live/diagnostics/{patient_id}", tags=["live-telemetry"])
async def get_live_diagnostics(
    patient_id: str,
    user: dict = Depends(_get_current_user),
) -> dict:
    """
    Detailed device connection diagnostic metrics:
    - device_connected: bool
    - last_frame_age_s: float | None
    - frames_per_second: float (average over trailing 10 s)
    - bad_frames_count: int
    - last_close_reason: str | None
    - source: str | None
    - mode: str
    """
    await _require_patient_access(patient_id, user["email"])
    state = get_patient_state(patient_id)
    now = time.time()

    age_s = round(now - state.last_frame_ts, 3) if state.last_frame_ts is not None else None
    is_fresh = age_s is not None and age_s < STALE_THRESHOLD_S
    device_connected = bool(state.active_device_ws is not None and is_fresh)

    cutoff_10s = now - 10.0
    recent_ts = [t for t in state.frame_timestamps if t >= cutoff_10s]
    if len(recent_ts) >= 2:
        span = recent_ts[-1] - recent_ts[0]
        fps = round((len(recent_ts) - 1) / max(span, 0.1), 1) if span > 0.05 else round(len(recent_ts) / 10.0, 1)
    elif len(recent_ts) == 1 and is_fresh:
        fps = 1.0
    else:
        fps = 0.0

    return {
        "status": "success",
        "patient_id": patient_id,
        "device_connected": device_connected,
        "last_frame_age_s": age_s,
        "frames_per_second": fps,
        "bad_frames_count": state.bad_frames_count,
        "last_close_reason": state.last_close_reason,
        "source": state.last_source if is_fresh else None,
        "mode": state.mode,
    }


@router.get("/api/live/history/{patient_id}", tags=["live-telemetry"])
async def get_live_history(
    patient_id: str,
    minutes: int = QueryParam(default=30, ge=1, le=20160),
    user: dict = Depends(_get_current_user),
) -> dict:
    await _require_patient_access(patient_id, user["email"])
    history = await asyncio.to_thread(query_history, patient_id, minutes)
    return {
        "status": "success",
        "patient_id": patient_id,
        "minutes": minutes,
        "vitals": history["vitals"],
        "eeg_bands": history["eeg_bands"],
    }


@router.post("/api/live/mode", tags=["live-telemetry"])
async def set_live_mode(
    body: ModeSetRequest,
    user: dict = Depends(_get_current_user),
) -> dict:
    await _require_patient_access(body.patient_id, user["email"])
    state = get_patient_state(body.patient_id)
    state.mode = body.mode
    state.broadcast({"type": "mode", "mode": body.mode, "ts": time.time()})
    return {
        "status": "success",
        "patient_id": body.patient_id,
        "mode": state.mode,
    }


# ── Digital Twin State Helpers & Endpoint (/api/twin/state/{patient_id}) ─────
def _resolve_tumour_state_sync(patient_id: str, user_email: str) -> dict:
    """
    Extract tumour geometry from the latest completed upload for `patient_id`.
    Enforces `orientation_version >= 2`. Returns no diagnosis text and no clinical claims.
    """
    Upload = Query()
    uploads = database.uploads_table.search(
        (Upload.patient_id == patient_id)
        & (Upload.user_email == user_email)
        & (Upload.status == "Completed")
    )
    if not uploads:
        return {
            "tumour": None,
            "tumour_reason": "no_uploads",
            "latest_upload_id": None,
            "latest_orientation_version": None,
        }

    uploads_sorted = sorted(
        uploads,
        key=lambda u: str(u.get("created_at") or ""),
        reverse=True,
    )
    latest = uploads_sorted[0]
    seg = latest.get("segmentation") or {}
    orientation_ver = latest.get("orientation_version")
    if orientation_ver is None:
        orientation_ver = seg.get("orientation_version", 0)
    orientation_ver_int = int(orientation_ver or 0)
    latest_uid = latest.get("upload_id")

    if orientation_ver_int < 2:
        return {
            "tumour": None,
            "tumour_reason": "re-upload required",
            "latest_upload_id": latest_uid,
            "latest_orientation_version": orientation_ver_int,
        }

    if not seg.get("tumor_detected", False):
        return {
            "tumour": None,
            "tumour_reason": "no_tumour_detected",
            "latest_upload_id": latest_uid,
            "latest_orientation_version": orientation_ver_int,
        }

    raw_spacing = latest.get("spacing_mm") or seg.get("spacing_mm") or [1.0, 1.0, 1.0]
    spacing_mm = tuple(float(s) for s in raw_spacing[:3])
    hemisphere = latest.get("hemisphere") or seg.get("hemisphere")
    centroid_ras = seg.get("tumor_centroid_ras")

    # Fallback: derive RAS centroid & hemisphere from saved mask if needed
    if centroid_ras is None or hemisphere is None:
        try:
            from app.services.model_service import load_mri_and_mask
            from app.services.volume_utils import (
                compute_brain_midline,
                compute_hemisphere_side,
                compute_tumor_centroid,
                model_to_ras,
            )

            mri_arr, mask_arr = load_mri_and_mask(latest_uid)
            if mask_arr is not None and np.any(mask_arr > 0):
                mask_ras = model_to_ras(mask_arr)
                c_ras = compute_tumor_centroid(mask_ras)
                if c_ras is not None:
                    centroid_ras = list(c_ras)
                    if hemisphere is None:
                        midline_x = 64.0
                        if mri_arr is not None:
                            midline_x, _ = compute_brain_midline(model_to_ras(mri_arr))
                        hemi_info = compute_hemisphere_side(
                            c_ras[0], midline_x, spacing_x_mm=spacing_mm[0]
                        )
                        hemisphere = hemi_info["side"]
        except Exception as exc:
            logger.debug("Could not load mask fallback for upload %s: %s", latest_uid, exc)

    centroid_centred_mm: Optional[List[float]] = None
    centroid_mm_from_volume_origin: Optional[List[float]] = None
    if centroid_ras is not None and len(centroid_ras) == 3:
        from app.services.volume_utils import scale_mesh_vertices

        scaled = scale_mesh_vertices(
            np.asarray([centroid_ras], dtype=np.float32),
            spacing_mm=spacing_mm,
        )[0]
        centroid_centred_mm = [round(float(v), 2) for v in scaled.tolist()]
        centroid_mm_from_volume_origin = [
            round(float(c) * float(s), 2) for c, s in zip(centroid_ras, spacing_mm)
        ]

    vol_cm3 = float(seg.get("tumor_volume_cm3", 0.0))

    return {
        "tumour": {
            "upload_id": latest_uid,
            "hemisphere": hemisphere,
            "volume_cm3": round(vol_cm3, 3),
            "centroid_centred_mm": centroid_centred_mm,
            "centroid_mm_from_volume_origin": centroid_mm_from_volume_origin,
            "centroid_frame": {
                "centroid_centred_mm": "centred mm (RAS+ relative to volume centre [64, 64, 64])",
                "centroid_mm_from_volume_origin": "mm from volume origin (RAS+ from voxel [0, 0, 0])",
            },
            "orientation_version": orientation_ver_int,
        },
        "tumour_reason": None,
        "latest_upload_id": latest_uid,
        "latest_orientation_version": orientation_ver_int,
    }


def _build_alerts(state: PatientLiveState, now: float) -> List[dict]:
    alerts: List[dict] = []
    is_online = (
        state.last_frame_ts is not None
        and (now - state.last_frame_ts) < STALE_THRESHOLD_S
    )
    if not is_online:
        alerts.append(
            {
                "code": "device_offline",
                "severity": "warning",
                "message": "Device offline (no frame received in last 3 s).",
            }
        )
        return alerts

    # Do not raise HR/temperature/leads-off alerts for non-live sources
    if state.last_source != "live":
        return alerts

    if (
        state.hr_abnormal_since is not None
        and (now - state.hr_abnormal_since) >= ALERT_DURATION_THRESHOLD_S
    ):
        alerts.append(
            {
                "code": "hr_out_of_range",
                "severity": "critical",
                "duration_s": round(now - state.hr_abnormal_since, 1),
                "message": f"Heart rate ({state.last_hr:.0f} BPM) outside 40-130 BPM for >= 10 s.",
            }
        )

    if (
        state.temp_abnormal_since is not None
        and (now - state.temp_abnormal_since) >= ALERT_DURATION_THRESHOLD_S
        and state.last_temp is not None
    ):
        alerts.append(
            {
                "code": "temp_out_of_range",
                "severity": "critical",
                "duration_s": round(now - state.temp_abnormal_since, 1),
                "message": f"Temperature ({state.last_temp:.1f} C) outside 30-39 C for >= 10 s.",
            }
        )

    if (
        state.leads_off_since is not None
        and (now - state.leads_off_since) >= ALERT_DURATION_THRESHOLD_S
    ):
        alerts.append(
            {
                "code": "leads_off",
                "severity": "warning",
                "duration_s": round(now - state.leads_off_since, 1),
                "message": "Electrode leads-off active for >= 10 s.",
            }
        )

    return alerts


@router.get("/api/twin/state/{patient_id}", tags=["digital-twin"])
async def get_digital_twin_state(
    patient_id: str,
    user: dict = Depends(_get_current_user),
) -> dict:
    """
    Return unified Digital Twin state combining latest anatomical tumour metrics
    (orientation_version >= 2), live vitals, EEG band powers / asymmetry, and
    rule-based telemetry alerts. Contains no diagnosis text or clinical claims.
    """
    await _require_patient_access(patient_id, user["email"])

    now = time.time()
    state = get_patient_state(patient_id)
    tumour_info, db_latest = await asyncio.gather(
        asyncio.to_thread(_resolve_tumour_state_sync, patient_id, user["email"]),
        asyncio.to_thread(query_latest_telemetry, patient_id),
    )

    # 1. Vitals (in-memory live state preferred; fallback to SQLite latest row)
    vitals_obj: Optional[dict] = None
    if state.last_frame_ts is not None:
        hr_age = round(max(0.0, now - (state.last_hr_ts or state.last_frame_ts)), 2)
        temp_age = round(max(0.0, now - state.last_temp_ts), 2) if state.last_temp_ts is not None else None
        is_fresh = (now - state.last_frame_ts) < STALE_THRESHOLD_S
        raw_source = state.last_source
        eff_source = raw_source if is_fresh else "offline"
        if raw_source == "live":
            vitals_obj = {
                "available": True,
                "hr": state.last_hr,
                "hr_age_s": hr_age,
                "temp": state.last_temp,
                "temp_age_s": temp_age,
                "age_s": round(max(0.0, now - state.last_frame_ts), 2),
                "off1": state.last_off1,
                "off2": state.last_off2,
                "source": eff_source,
                "last_source": raw_source,
            }
        else:
            vitals_obj = {
                "available": False,
                "reason": f"source is {raw_source or 'non-live'}",
                "source": eff_source,
                "last_source": raw_source,
            }
    elif db_latest["vital"] is not None:
        v = db_latest["vital"]
        raw_source = v.get("source")
        if raw_source == "live":
            t_rec = db_latest["latest_temp"]
            v_age = round(max(0.0, now - float(v["ts"])), 2)
            t_age = round(max(0.0, now - float(t_rec["ts"])), 2) if t_rec else None
            vitals_obj = {
                "available": True,
                "hr": v["hr"],
                "hr_age_s": v_age,
                "temp": t_rec["temp"] if t_rec else v["temp"],
                "temp_age_s": t_age,
                "age_s": v_age,
                "off1": v["off1"],
                "off2": v["off2"],
                "source": v["source"],
                "last_source": v["source"],
            }
        else:
            vitals_obj = {
                "available": False,
                "reason": f"source is {raw_source or 'non-live'}",
                "source": raw_source,
                "last_source": raw_source,
            }

    # 2. EEG bands & asymmetry (in-memory latest broadcast preferred; fallback to SQLite)
    eeg_obj: Optional[dict] = None
    lb = state.eeg_processor.latest_broadcast
    if lb is not None:
        eeg_obj = {
            "ts": lb["ts"],
            "age_s": round(max(0.0, now - float(lb["ts"])), 2),
            "ch1": lb["ch1"],
            "ch2": lb["ch2"],
            "asymmetry": lb["asym"],
            "quality": lb["quality"],
            "source": lb["source"],
            "mode": state.mode,
        }
    elif db_latest["ch1"] is not None or db_latest["ch2"] is not None:
        c1 = db_latest["ch1"]
        c2 = db_latest["ch2"]
        ref_row = c1 or c2
        asym_db: Optional[Dict[str, float]] = None
        if c1 is not None and c2 is not None and abs(float(c1["ts"]) - float(c2["ts"])) < 2.5:
            p1_alpha = float(c1.get("alpha") or 0.0)
            p2_alpha = float(c2.get("alpha") or 0.0)
            if p1_alpha >= 1e-4 and p2_alpha >= 1e-4:
                asym_db = {}
                for band in BAND_RANGES:
                    val = round(
                        math.log(max(float(c2[band]), EPSILON_POWER))
                        - math.log(max(float(c1[band]), EPSILON_POWER)),
                        6,
                    )
                    asym_db[band] = val
                    asym_db[f"{band}_asym"] = val
                if abs(asym_db.get("alpha", 0.0)) > 5.0:
                    asym_db = None
        eeg_obj = {
            "ts": ref_row["ts"],
            "age_s": round(max(0.0, now - float(ref_row["ts"])), 2),
            "ch1": (
                {
                    "delta": c1["delta"],
                    "theta": c1["theta"],
                    "alpha": c1["alpha"],
                    "beta": c1["beta"],
                    "good": True,
                    "quality": c1["quality"],
                }
                if c1
                else None
            ),
            "ch2": (
                {
                    "delta": c2["delta"],
                    "theta": c2["theta"],
                    "alpha": c2["alpha"],
                    "beta": c2["beta"],
                    "good": True,
                    "quality": c2["quality"],
                }
                if c2
                else None
            ),
            "asymmetry": asym_db,
            "quality": round(
                min(
                    float(c1["quality"]) if c1 else 0.0,
                    float(c2["quality"]) if c2 else 0.0,
                ),
                4,
            ),
            "source": ref_row["source"],
            "mode": ref_row["mode"],
        }

    alerts = _build_alerts(state, now)

    return {
        "status": "success",
        "patient_id": patient_id,
        "tumour": tumour_info["tumour"],
        "tumour_reason": tumour_info["tumour_reason"],
        "latest_upload_id": tumour_info["latest_upload_id"],
        "latest_orientation_version": tumour_info["latest_orientation_version"],
        "vitals": vitals_obj,
        "eeg": eeg_obj,
        "dataset": state.last_dataset,
        "alerts": alerts,
        "generated_at": datetime.datetime.now(datetime.UTC).isoformat(),
    }

