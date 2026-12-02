"""
backend/conftest.py
-------------------
Global pytest isolation ensuring NO test ever reads or writes:
- production TinyDB (`backend/app/db.json` / `db.json.bak`)
- production SQLite telemetry DB (`backend/app/telemetry.db`)
- production MRI/mask/Grad-CAM data folder (`backend/data/`)

Note: `model_service.py`, `xai_service.py`, `gradcam3d.py`, and `volume_utils.py`
are never edited on disk; their data-directory references are monkeypatched in-memory.
"""

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Set boot-time temporary paths BEFORE `app.database` or `app.main` is imported anywhere,
# so `backend/app/db.json` and `backend/app/telemetry.db` are never opened even at import time.
_BOOT_TMP_DIR = tempfile.mkdtemp(prefix="neurotwin_pytest_boot_")
os.environ["NEUROTWIN_DB_FILE"] = os.path.join(_BOOT_TMP_DIR, "boot_db.json")
os.environ["NEUROTWIN_TELEMETRY_DB"] = os.path.join(_BOOT_TMP_DIR, "boot_telemetry.db")


@atexit.register
def _cleanup_boot_tmp_dir() -> None:
    shutil.rmtree(_BOOT_TMP_DIR, ignore_errors=True)


@pytest.fixture(scope="module", autouse=True)
def isolate_module_storage(tmp_path_factory):
    """
    Give every test module its own isolated temporary TinyDB, temporary `data/`
    directory, and temporary `telemetry.db`.
    """
    from app import database
    import app.routes.live as live_module
    import app.services.model_service as model_service
    from app.services.telemetry_db import init_telemetry_db

    mod_dir = tmp_path_factory.mktemp("neurotwin_isolated")
    test_db_file = mod_dir / "db.json"
    test_telemetry_db = mod_dir / "telemetry.db"
    fake_backend_dir = mod_dir / "backend"
    fake_data_dir = fake_backend_dir / "data"
    fake_data_dir.mkdir(parents=True, exist_ok=True)

    mp = pytest.MonkeyPatch()
    mp.setenv("NEUROTWIN_DB_FILE", str(test_db_file))
    mp.setenv("NEUROTWIN_TELEMETRY_DB", str(test_telemetry_db))

    # Redirect model_service._DATA_DIR (used by save_mri_and_mask / load_mri_and_mask)
    # and model_service._BACKEND_DIR (used dynamically by gradcam3d.get_cam_cache_paths)
    # while leaving model_service.MODEL_PATH pointing at real backend/models/best_model_float32.h5.
    mp.setattr(model_service, "_DATA_DIR", fake_data_dir)
    mp.setattr(model_service, "_BACKEND_DIR", fake_backend_dir)

    # Redirect live telemetry optional raw .npy dir and .env candidates
    mp.setattr(live_module, "_BACKEND_DIR", fake_backend_dir)
    mp.setattr(live_module, "ENV_FILE_CANDIDATES", [fake_backend_dir / ".env"])

    database.rebind_db(str(test_db_file))
    init_telemetry_db(db_path=str(test_telemetry_db))
    live_module.reset_all_live_states()

    try:
        yield {
            "db_file": test_db_file,
            "telemetry_db": test_telemetry_db,
            "data_dir": fake_data_dir,
            "backend_dir": fake_backend_dir,
        }
    finally:
        live_module.reset_all_live_states()
        try:
            database.db.close()
        except Exception:
            pass
        mp.undo()
        database.rebind_db(os.environ.get("NEUROTWIN_DB_FILE"))

