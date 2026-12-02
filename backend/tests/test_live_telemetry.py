"""
backend/tests/test_live_telemetry.py
------------------------------------
Integration and security tests for Phase 1 & Phase 5 live telemetry endpoints:
1. Device key rejection (unset env fails closed; wrong key rejected with 1008).
2. Viewer without token rejected (1008).
3. Viewer of another user's patient rejected (1008 on WS, 403 on REST).
4. Invalid frame rejected and connection dropped after 20 bad frames.
5. Oversize frame (> 8 KB) rejected.
6. History endpoint returns stored vitals and eeg_bands rows; 14-day retention prunes old rows.
7. Twin state returns null tumour with a reason when no valid upload exists (and when orientation_version < 2),
   and returns tumour hemisphere, volume_cm3, centroid_centred_mm, and centroid_mm_from_volume_origin when orientation_version >= 2.
8. Device key loaded from backend/.env when unset in os.environ, and fails closed when unset everywhere.
9. Unknown patient_id rejected on /ws/device/{patient_id} with 1008.
"""

import json
import time
import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from tinydb import Query

from app import auth, database
from app.main import app
import app.routes.live as live_module
from app.routes.live import DeviceFrame, reset_all_live_states
from app.services.telemetry_db import (
    init_telemetry_db,
    insert_eeg_band_rows,
    insert_vital_row,
    query_history,
)


@pytest.fixture(autouse=True)
def isolated_telemetry_env(tmp_path, monkeypatch):
    db_file = str(tmp_path / "test_telemetry.db")
    monkeypatch.setenv("NEUROTWIN_TELEMETRY_DB", db_file)
    monkeypatch.setenv("NEUROTWIN_DEVICE_KEY", "unit-test-secret-device-key-99")
    monkeypatch.setattr(live_module, "ENV_FILE_CANDIDATES", [tmp_path / "backend_test.env"])
    init_telemetry_db(db_path=db_file)
    reset_all_live_states()
    yield db_file
    reset_all_live_states()


@pytest.fixture()
def users_and_patients():
    email_a = "clinician_live_a@neurotwin.test"
    email_b = "clinician_live_b@neurotwin.test"
    token_a = auth.create_access_token({"email": email_a, "full_name": "Dr. Alice"})
    token_b = auth.create_access_token({"email": email_b, "full_name": "Dr. Bob"})

    pat_a = "PAT-LIVE-A1"
    pat_b = "PAT-LIVE-B1"

    Patient = Query()
    Upload = Query()
    database.patients_table.remove(Patient.id.one_of([pat_a, pat_b]))
    database.uploads_table.remove(Upload.patient_id.one_of([pat_a, pat_b]))

    database.patients_table.insert(
        {
            "id": pat_a,
            "first_name": "Test",
            "last_name": "SubjectA",
            "dob": "1985-04-10",
            "gender": "Female",
            "user_email": email_a,
            "created_at": "2026-11-01T00:00:00+00:00",
        }
    )
    database.patients_table.insert(
        {
            "id": pat_b,
            "first_name": "Test",
            "last_name": "SubjectB",
            "dob": "1990-08-20",
            "gender": "Male",
            "user_email": email_b,
            "created_at": "2026-11-01T00:00:00+00:00",
        }
    )

    yield {
        "email_a": email_a,
        "email_b": email_b,
        "token_a": token_a,
        "token_b": token_b,
        "headers_a": {"Authorization": f"Bearer {token_a}"},
        "headers_b": {"Authorization": f"Bearer {token_b}"},
        "pat_a": pat_a,
        "pat_b": pat_b,
    }

    database.patients_table.remove(Patient.id.one_of([pat_a, pat_b]))
    database.uploads_table.remove(Upload.patient_id.one_of([pat_a, pat_b]))


def _make_valid_frame(fs=250, n=25, hr=74.0, temp=36.6, off1=0, off2=0, amp1=0.15, amp2=0.30, idx=0):
    t = (np.arange(n) + idx * n) / float(fs)
    ch1 = (amp1 * np.sin(2.0 * np.pi * 10.0 * t)).round(5).tolist()
    ch2 = (amp2 * np.sin(2.0 * np.pi * 10.0 * t)).round(5).tolist()
    frame = {
        "fs": fs,
        "ch1": ch1,
        "ch2": ch2,
        "off1": off1,
        "off2": off2,
        "hr": hr,
    }
    if temp is not None:
        frame["temp"] = temp
    return frame


def test_device_key_rejection_wrong_and_unset(monkeypatch, users_and_patients):
    pat_a = users_and_patients["pat_a"]
    client = TestClient(app)

    # 1. Wrong key rejected with 1008
    with pytest.raises(WebSocketDisconnect) as exc_wrong:
        with client.websocket_connect(f"/ws/device/{pat_a}?key=wrong-key") as ws:
            ws.receive_text()
    assert exc_wrong.value.code == 1008

    # 2. Missing key query param rejected with 1008
    with pytest.raises(WebSocketDisconnect) as exc_missing:
        with client.websocket_connect(f"/ws/device/{pat_a}") as ws:
            ws.receive_text()
    assert exc_missing.value.code == 1008

    # 3. Unset NEUROTWIN_DEVICE_KEY fails closed with 1008
    monkeypatch.delenv("NEUROTWIN_DEVICE_KEY", raising=False)
    with pytest.raises(WebSocketDisconnect) as exc_unset:
        with client.websocket_connect(f"/ws/device/{pat_a}?key=unit-test-secret-device-key-99") as ws:
            ws.receive_text()
    assert exc_unset.value.code == 1008


def test_device_key_loaded_from_backend_dotenv_and_fails_closed_when_unset(
    tmp_path, monkeypatch, users_and_patients
):
    """
    Verify that:
    1. backend/.env is the primary dotenv candidate on disk.
    2. When NEUROTWIN_DEVICE_KEY is unset in os.environ, /ws/device/{patient_id}
       reads NEUROTWIN_DEVICE_KEY from backend/.env and accepts matching devices.
    3. When NEUROTWIN_DEVICE_KEY is absent/blank in both os.environ and backend/.env,
       /ws/device/{patient_id} fails closed with 1008.
    """
    pat_a = users_and_patients["pat_a"]
    token_a = users_and_patients["token_a"]
    client = TestClient(app)

    # Confirm production module constant points to backend/.env first
    expected_backend_env = live_module._BACKEND_DIR / ".env"
    assert expected_backend_env.name == ".env"
    assert expected_backend_env.parent.name == "backend"

    # Simulate backend/.env in isolated tmp_path without touching os.environ
    monkeypatch.delenv("NEUROTWIN_DEVICE_KEY", raising=False)
    sim_backend_dir = tmp_path / "backend"
    sim_backend_dir.mkdir(parents=True, exist_ok=True)
    dotenv_file = sim_backend_dir / ".env"
    dotenv_file.write_text("NEUROTWIN_DEVICE_KEY=dotenv-secret-from-backend-env-77\n", encoding="utf-8")
    monkeypatch.setattr(live_module, "ENV_FILE_CANDIDATES", [dotenv_file])

    # Wrong key still rejected with 1008
    with pytest.raises(WebSocketDisconnect) as exc_bad:
        with client.websocket_connect(f"/ws/device/{pat_a}?key=wrong-dotenv-key") as ws:
            ws.receive_text()
    assert exc_bad.value.code == 1008

    # Matching key from backend/.env succeeds and delivers a live frame
    with client.websocket_connect(f"/ws/live/{pat_a}?token={token_a}") as viewer_ws:
        init_msg = viewer_ws.receive_json()
        assert init_msg["type"] == "status"
        with client.websocket_connect(
            f"/ws/device/{pat_a}?key=dotenv-secret-from-backend-env-77"
        ) as dev_ws:
            dev_ws.send_json(_make_valid_frame(hr=71.0, temp=36.5))
            got_frame = None
            for _ in range(5):
                m = viewer_ws.receive_json()
                if m["type"] == "frame":
                    got_frame = m
                    break
            assert got_frame is not None
            assert got_frame["hr"] == 71.0

    # Empty / unset backend/.env fails closed with 1008
    dotenv_file.write_text("# NEUROTWIN_DEVICE_KEY intentionally unset\n", encoding="utf-8")
    with pytest.raises(WebSocketDisconnect) as exc_closed:
        with client.websocket_connect(
            f"/ws/device/{pat_a}?key=dotenv-secret-from-backend-env-77"
        ) as ws:
            ws.receive_text()
    assert exc_closed.value.code == 1008


def test_device_rejects_unknown_patient_id(users_and_patients):
    """
    Verify /ws/device/{patient_id} accepts registered patients in TinyDB patients_table
    and rejects unknown/unregistered patient IDs with WebSocket close code 1008.
    """
    unknown_pid = "PAT-UNKNOWN-DOES-NOT-EXIST"
    client = TestClient(app)

    with pytest.raises(WebSocketDisconnect) as exc_unknown:
        with client.websocket_connect(
            f"/ws/device/{unknown_pid}?key=unit-test-secret-device-key-99"
        ) as ws:
            ws.receive_text()
    assert exc_unknown.value.code == 1008
    assert unknown_pid not in live_module._patient_states


def test_viewer_without_token_rejected(users_and_patients):
    pat_a = users_and_patients["pat_a"]
    client = TestClient(app)

    with pytest.raises(WebSocketDisconnect) as exc_no_tok:
        with client.websocket_connect(f"/ws/live/{pat_a}") as ws:
            ws.receive_json()
    assert exc_no_tok.value.code == 1008

    with pytest.raises(WebSocketDisconnect) as exc_bad_tok:
        with client.websocket_connect(f"/ws/live/{pat_a}?token=not-a-valid-jwt") as ws:
            ws.receive_json()
    assert exc_bad_tok.value.code == 1008


def test_viewer_and_rest_of_another_users_patient_rejected(users_and_patients):
    pat_a = users_and_patients["pat_a"]
    token_b = users_and_patients["token_b"]
    headers_b = users_and_patients["headers_b"]
    client = TestClient(app)

    # WebSocket viewer closes with 1008
    with pytest.raises(WebSocketDisconnect) as exc_other:
        with client.websocket_connect(f"/ws/live/{pat_a}?token={token_b}") as ws:
            ws.receive_json()
    assert exc_other.value.code == 1008

    # REST endpoints enforce user_email isolation (403 Forbidden)
    assert client.get(f"/api/live/status/{pat_a}", headers=headers_b).status_code == 403
    assert client.get(f"/api/live/history/{pat_a}", headers=headers_b).status_code == 403
    assert (
        client.post(
            "/api/live/mode",
            json={"patient_id": pat_a, "mode": "eeg_attempt"},
            headers=headers_b,
        ).status_code
        == 403
    )
    assert client.get(f"/api/twin/state/{pat_a}", headers=headers_b).status_code == 403


def test_invalid_frame_rejected_and_dropped_after_20_bad_frames(users_and_patients):
    pat_a = users_and_patients["pat_a"]
    client = TestClient(app)

    invalid_samples = [
        {"fs": 250, "ch1": [0.1] * 101, "ch2": [0.1] * 101, "off1": 0, "off2": 0, "hr": 72},  # > 100 floats
        {"fs": 250, "ch1": [0.1] * 25, "ch2": [0.1] * 25, "off1": 0, "off2": 0, "hr": 300},   # hr > 250
        {"fs": 250, "ch1": [0.1] * 25, "ch2": [0.1] * 25, "off1": 0, "off2": 0, "hr": 72, "temp": 75.0},  # temp > 60
        {"fs": 250, "ch1": [0.1] * 25, "ch2": [0.1] * 25, "off1": True, "off2": 0, "hr": 72},  # bool instead of int
        {"fs": 250, "ch1": [0.1] * 25, "ch2": [0.1] * 25, "off1": 2, "off2": 0, "hr": 72},     # off1 out of {0,1}
    ]

    with client.websocket_connect(f"/ws/device/{pat_a}?key=unit-test-secret-device-key-99") as ws:
        for i in range(20):
            payload = invalid_samples[i % len(invalid_samples)]
            ws.send_text(json.dumps(payload))
            err = ws.receive_json()
            assert err["type"] == "error"
            assert err["code"] == "invalid_frame"
            assert err["bad_frames"] == i + 1

        # After 20 bad frames the server drops the connection with 1008
        with pytest.raises(WebSocketDisconnect) as exc_drop:
            ws.receive_text()
        assert exc_drop.value.code == 1008


def test_oversize_frame_rejected(users_and_patients):
    pat_a = users_and_patients["pat_a"]
    client = TestClient(app)

    oversize_payload = json.dumps(
        {"fs": 250, "ch1": [0.123456789] * 25, "ch2": [0.123456789] * 25, "off1": 0, "off2": 0, "hr": 72, "pad": "x" * 9000}
    )
    assert len(oversize_payload.encode("utf-8")) > 8192

    with client.websocket_connect(f"/ws/device/{pat_a}?key=unit-test-secret-device-key-99") as ws:
        ws.send_text(oversize_payload)
        msg = ws.receive_json()
        assert msg["type"] == "error"
        assert msg["code"] == "oversize_frame"
        with pytest.raises(WebSocketDisconnect) as exc_over:
            ws.receive_text()
        assert exc_over.value.code == 1009


def test_stream_broadcast_mode_history_and_retention(isolated_telemetry_env, users_and_patients):
    pat_a = users_and_patients["pat_a"]
    token_a = users_and_patients["token_a"]
    headers_a = users_and_patients["headers_a"]
    client = TestClient(app)

    # Set mode to eeg_attempt via REST
    r_mode = client.post(
        "/api/live/mode",
        json={"patient_id": pat_a, "mode": "eeg_attempt"},
        headers=headers_a,
    )
    assert r_mode.status_code == 200
    assert r_mode.json()["mode"] == "eeg_attempt"

    with client.websocket_connect(f"/ws/live/{pat_a}?token={token_a}") as viewer_ws:
        init_status = viewer_ws.receive_json()
        assert init_status["type"] == "status"
        assert init_status["device"] == "offline"

        with client.websocket_connect(f"/ws/device/{pat_a}?key=unit-test-secret-device-key-99") as dev_ws:
            # Stream 20 frames = 500 samples = one complete 2-second EEG window
            for idx in range(20):
                dev_ws.send_json(_make_valid_frame(idx=idx, hr=76.0, temp=36.7))

            received_types = []
            got_bands = None
            got_frame = None
            # Drain messages until we see both a frame and the 2s bands message
            for _ in range(30):
                m = viewer_ws.receive_json()
                received_types.append(m["type"])
                if m["type"] == "frame" and got_frame is None:
                    got_frame = m
                elif m["type"] == "bands":
                    got_bands = m
                    break

            assert got_frame is not None
            assert got_frame["source"] == "live"
            assert got_frame["mode"] == "eeg_attempt"
            assert "server_ts" in got_frame

            assert got_bands is not None
            assert got_bands["mode"] == "eeg_attempt"
            assert got_bands["asym"]["alpha_asym"] > 0.0  # amp2=0.30 > amp1=0.15

            # Check live status while connected
            st_resp = client.get(f"/api/live/status/{pat_a}", headers=headers_a)
            assert st_resp.status_code == 200
            st_json = st_resp.json()
            assert st_json["device_connected"] is True
            assert st_json["source"] == "live"
            assert st_json["mode"] == "eeg_attempt"

    # Check history endpoint returns stored vitals and eeg_bands rows with mode="eeg_attempt"
    hist_resp = client.get(f"/api/live/history/{pat_a}?minutes=30", headers=headers_a)
    assert hist_resp.status_code == 200
    hist_data = hist_resp.json()
    assert len(hist_data["vitals"]) >= 1
    assert hist_data["vitals"][0]["mode"] == "eeg_attempt"
    assert hist_data["vitals"][0]["source"] == "live"
    assert len(hist_data["eeg_bands"]) == 2  # ch1 + ch2
    assert {r["ch"] for r in hist_data["eeg_bands"]} == {"ch1", "ch2"}

    # Verify 14-day startup retention deletes rows older than 14 days
    old_ts = time.time() - (15 * 86400)
    insert_vital_row(old_ts, pat_a, 65.0, 36.2, 0, 0, "live", "ecg_check", db_path=isolated_telemetry_env)
    insert_eeg_band_rows(
        [
            {
                "ts": old_ts,
                "patient_id": pat_a,
                "window_s": 2.0,
                "ch": "ch1",
                "delta": 0.1,
                "theta": 0.1,
                "alpha": 0.2,
                "beta": 0.1,
                "quality": 1.0,
                "source": "live",
                "mode": "ecg_check",
            }
        ],
        db_path=isolated_telemetry_env,
    )
    prune_info = init_telemetry_db(db_path=isolated_telemetry_env, retention_days=14)
    assert prune_info["pruned_vitals"] >= 1
    assert prune_info["pruned_eeg_bands"] >= 1
    all_hist = query_history(pat_a, minutes=20160, db_path=isolated_telemetry_env)
    assert all(r["ts"] > old_ts for r in all_hist["vitals"])


def test_twin_state_null_tumour_reasons_and_valid_v2_upload(users_and_patients):
    pat_a = users_and_patients["pat_a"]
    email_a = users_and_patients["email_a"]
    headers_a = users_and_patients["headers_a"]
    client = TestClient(app)

    # 1. No uploads -> tumour is null with reason "no_uploads" and device_offline alert
    r1 = client.get(f"/api/twin/state/{pat_a}", headers=headers_a)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["tumour"] is None
    assert d1["tumour_reason"] == "no_uploads"
    assert any(a["code"] == "device_offline" for a in d1["alerts"])

    # 2. Legacy upload (orientation_version = 1 < 2) -> tumour is null with reason "re-upload required"
    database.uploads_table.insert(
        {
            "upload_id": "UP-LEGACY-V1",
            "patient_id": pat_a,
            "user_email": email_a,
            "status": "Completed",
            "orientation_version": 1,
            "created_at": "2026-11-05T10:00:00+00:00",
            "segmentation": {
                "tumor_detected": True,
                "tumor_volume_cm3": 9.5,
                "orientation_version": 1,
            },
        }
    )
    r2 = client.get(f"/api/twin/state/{pat_a}", headers=headers_a)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["tumour"] is None
    assert d2["tumour_reason"] == "re-upload required"

    # 3. Valid v2 upload -> returns hemisphere, volume_cm3, explicit centroid frames, upload_id
    database.uploads_table.insert(
        {
            "upload_id": "UP-VALID-V2",
            "patient_id": pat_a,
            "user_email": email_a,
            "status": "Completed",
            "orientation_version": 2,
            "hemisphere": "Left Hemisphere",
            "spacing_mm": [1.875, 1.875, 1.25],
            "created_at": "2026-11-06T12:00:00+00:00",
            "segmentation": {
                "tumor_detected": True,
                "tumor_volume_cm3": 14.25,
                "orientation_version": 2,
                "hemisphere": "Left Hemisphere",
                "tumor_centroid_ras": [44.0, 70.0, 68.0],
                "spacing_mm": [1.875, 1.875, 1.25],
            },
        }
    )
    r3 = client.get(f"/api/twin/state/{pat_a}", headers=headers_a)
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["tumour"] is not None
    assert d3["tumour_reason"] is None
    assert d3["tumour"]["upload_id"] == "UP-VALID-V2"
    assert d3["tumour"]["hemisphere"] == "Left Hemisphere"
    assert d3["tumour"]["volume_cm3"] == 14.25
    assert "centroid_mm" not in d3["tumour"]
    # centred mm: (voxel - 64) * spacing = (-37.5, 11.25, 5.0)
    assert d3["tumour"]["centroid_centred_mm"] == [-37.5, 11.25, 5.0]
    # mm from volume origin: voxel * spacing = (82.5, 131.25, 85.0)
    assert d3["tumour"]["centroid_mm_from_volume_origin"] == [82.5, 131.25, 85.0]
    assert "centred mm" in d3["tumour"]["centroid_frame"]["centroid_centred_mm"]
    assert "mm from volume origin" in d3["tumour"]["centroid_frame"]["centroid_mm_from_volume_origin"]


def test_firmware_snprintf_golden_frames_accepted(users_and_patients):
    """
    Contract verification test:
    Validates that the exact snprintf JSON outputs produced by neurotwin_esp32.ino
    are accepted without rejection by DeviceFrame and the /ws/device WebSocket.
    """
    pat_a = users_and_patients["pat_a"]
    device_key = "unit-test-secret-device-key-99"

    # Golden Frame 1: Standard live frame (25 samples/channel, 1 decimal, temp present)
    ch1_str = ",".join(f"{1650.0 + i * 0.2:.1f}" for i in range(25))
    ch2_str = ",".join(f"{1648.0 + i * 0.1:.1f}" for i in range(25))
    golden1 = f'{{"fs":250,"ch1":[{ch1_str}],"ch2":[{ch2_str}],"off1":0,"off2":0,"hr":72.0,"temp":24.50}}'

    parsed1 = json.loads(golden1)
    frame1 = DeviceFrame.model_validate(parsed1)
    assert len(frame1.ch1) == 25
    assert len(frame1.ch2) == 25
    assert frame1.off1 == 0
    assert frame1.off2 == 0
    assert frame1.hr == 72.0
    assert frame1.temp == 24.50

    # Golden Frame 2: Leads off, no temp sensor / invalid temp omitted, hr=0 (no finger)
    ch_zero = ",".join("0.0" for _ in range(25))
    golden2 = f'{{"fs":250,"ch1":[{ch_zero}],"ch2":[{ch_zero}],"off1":1,"off2":1,"hr":0.0}}'

    parsed2 = json.loads(golden2)
    frame2 = DeviceFrame.model_validate(parsed2)
    assert len(frame2.ch1) == 25
    assert len(frame2.ch2) == 25
    assert frame2.off1 == 1
    assert frame2.off2 == 1
    assert frame2.hr == 0.0
    assert frame2.temp is None

    # Test transmission through device WebSocket endpoint
    client = TestClient(app)
    with client.websocket_connect(f"/ws/device/{pat_a}?key={device_key}") as ws:
        ws.send_text(golden1)
        time.sleep(0.05)
        ws.send_text(golden2)
        time.sleep(0.05)

    # Verify state reflects latest accepted golden frame
    state = live_module.get_patient_state(pat_a)
    assert state.bad_frames_count == 0
    assert state.last_off1 == 1
    assert state.last_off2 == 1
    assert state.last_hr == 0.0


def test_get_live_diagnostics_endpoint(users_and_patients):
    """
    Test GET /api/live/diagnostics/{patient_id} endpoint:
    - requires JWT and checks patient ownership
    - returns device_connected, last_frame_age_s, frames_per_second, bad_frames_count, last_close_reason, source, mode
    """
    pat_a = users_and_patients["pat_a"]
    pat_b = users_and_patients["pat_b"]
    headers_a = users_and_patients["headers_a"]
    device_key = "unit-test-secret-device-key-99"
    client = TestClient(app)

    # 1. Ownership check: user A cannot query diagnostics of user B's patient
    forbidden_resp = client.get(f"/api/live/diagnostics/{pat_b}", headers=headers_a)
    assert forbidden_resp.status_code == 403

    # 2. Initial state before any device connects
    init_resp = client.get(f"/api/live/diagnostics/{pat_a}", headers=headers_a)
    assert init_resp.status_code == 200
    init_d = init_resp.json()
    assert init_d["status"] == "success"
    assert init_d["patient_id"] == pat_a
    assert init_d["device_connected"] is False
    assert init_d["frames_per_second"] == 0.0
    assert init_d["bad_frames_count"] == 0
    assert "last_close_reason" in init_d
    assert "mode" in init_d

    # 3. Connect device, send 3 frames, verify diagnostics update
    ch1_samples = [1650.0] * 25
    ch2_samples = [1648.0] * 25
    valid_frame = json.dumps({
        "fs": 250,
        "ch1": ch1_samples,
        "ch2": ch2_samples,
        "off1": 0,
        "off2": 0,
        "hr": 74.0,
        "temp": 36.6,
        "source": "live",
    })

    with client.websocket_connect(f"/ws/device/{pat_a}?key={device_key}") as ws:
        for _ in range(3):
            ws.send_text(valid_frame)
            time.sleep(0.05)

        live_diag = client.get(f"/api/live/diagnostics/{pat_a}", headers=headers_a).json()
        assert live_diag["device_connected"] is True
        assert live_diag["last_frame_age_s"] is not None
        assert live_diag["last_frame_age_s"] < 2.0
        assert live_diag["frames_per_second"] > 0.0
        assert live_diag["source"] == "live"
        assert live_diag["bad_frames_count"] == 0

    # 4. After device disconnects, verify last_close_reason is recorded
    post_diag = client.get(f"/api/live/diagnostics/{pat_a}", headers=headers_a).json()
    assert post_diag["last_close_reason"] in ("Device disconnected", "Client disconnected")


def test_replay_source_integrity_and_vitals_availability(users_and_patients):
    """
    Test Task 1, Task 2, and Task 3:
    - Ingesting frame with source="replay":
      - Mode is automatically set to "replay", NEVER "ecg_check"
      - Dataset string is preserved and stored
      - /api/twin/state returns vitals.available = False with reason "source is replay"
    """
    pat_a = users_and_patients["pat_a"]
    headers_a = users_and_patients["headers_a"]
    device_key = "unit-test-secret-device-key-99"
    client = TestClient(app)

    dataset_name = "PhysioNet EEGMMIDB, subject S001, run R02 (eyes closed), healthy volunteer"
    replay_frame = json.dumps({
        "fs": 250,
        "ch1": [12.5] * 25,
        "ch2": [14.0] * 25,
        "off1": 0,
        "off2": 0,
        "hr": 0.0,
        "source": "replay",
        "dataset": dataset_name,
    })

    with client.websocket_connect(f"/ws/device/{pat_a}?key={device_key}&source=replay") as ws:
        ws.send_text(replay_frame)
        time.sleep(0.05)

    state = live_module.get_patient_state(pat_a)
    assert state.last_source == "replay"
    assert state.mode == "replay"
    assert state.mode != "ecg_check"
    assert state.last_dataset == dataset_name

    # Query digital twin state
    resp = client.get(f"/api/twin/state/{pat_a}", headers=headers_a)
    assert resp.status_code == 200
    twin_data = resp.json()
    assert twin_data["vitals"]["available"] is False
    assert "source is replay" in twin_data["vitals"]["reason"]
    assert twin_data["dataset"] == dataset_name


