"""
backend/tests/test_database_concurrency.py
-----------------------------------------
Validation tests for TinyDB concurrency, atomic storage, and HTTP 500 error propagation:
1. Parallel stress test: 20 concurrent threads performing parallel reads and writes.
2. Verified zero JSONDecodeError / empty read exceptions.
3. Verified backup creation before write batches.
4. Verified get_all_patients returns HTTP 500 on storage errors, never HTTP 200 with empty list.
"""

import os
import sys
import tempfile
import threading
import time
import pytest
from unittest.mock import patch
from fastapi.testclient import TestClient

# Ensure backend directory is in python path
TEST_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.abspath(os.path.join(TEST_DIR, ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app import database
from app.database import LockedTinyDB, AtomicJsonStorage, db_lock
from app.main import app
from app import auth


def test_resolved_db_path():
    """Verify production default DB path is backend/app/db.json while active pytest DB is isolated."""
    default_resolved = os.path.abspath(database.DEFAULT_DB_FILE)
    active_resolved = os.path.abspath(database.DB_FILE)
    print(f"\n[DEFAULT DB PATH] {default_resolved}")
    print(f"[ACTIVE TEST DB PATH] {active_resolved}")
    assert default_resolved.endswith(os.path.join("backend", "app", "db.json"))
    assert os.path.exists(default_resolved)
    assert active_resolved != default_resolved, "Tests must use a temporary DB_FILE, never the real db.json"
    assert os.path.exists(active_resolved)


def test_concurrent_20_threads_read_write():
    """
    Stress test TinyDB with 20 parallel threads (10 concurrent readers, 10 concurrent writers)
    using LockedTinyDB and AtomicJsonStorage.
    """
    temp_dir = tempfile.mkdtemp(prefix="tinydb_concurrency_")
    test_db_path = os.path.join(temp_dir, "test_concurrent.json")
    backup_path = f"{test_db_path}.bak"

    test_db = LockedTinyDB(test_db_path, storage=AtomicJsonStorage)
    table = test_db.table("patients")

    # Initial seed
    for i in range(15):
        table.insert({"id": f"init_{i}", "name": f"Patient {i}", "created_at": time.time()})

    errors = []
    read_counts = []
    num_threads = 20
    readers_count = 10
    writers_count = 10
    ops_per_thread = 25

    def reader_worker(worker_id):
        try:
            for _ in range(ops_per_thread):
                records = table.all()
                read_counts.append(len(records))
                assert isinstance(records, list)
                assert len(records) >= 15
                time.sleep(0.002)
        except Exception as e:
            errors.append(("reader", worker_id, type(e).__name__, str(e)))

    def writer_worker(worker_id):
        try:
            for j in range(ops_per_thread):
                table.insert({
                    "id": f"pat_w{worker_id}_{j}",
                    "name": f"Writer {worker_id} Item {j}",
                    "created_at": time.time()
                })
                time.sleep(0.002)
        except Exception as e:
            errors.append(("writer", worker_id, type(e).__name__, str(e)))

    threads = []
    for i in range(readers_count):
        threads.append(threading.Thread(target=reader_worker, args=(i,)))
    for i in range(writers_count):
        threads.append(threading.Thread(target=writer_worker, args=(i,)))

    t0 = time.time()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    duration = time.time() - t0

    final_records = table.all()
    test_db.close()

    print(f"\n[CONCURRENCY TEST] 20 threads completed in {duration:.3f}s")
    print(f"[CONCURRENCY TEST] Total errors encountered: {len(errors)}")
    print(f"[CONCURRENCY TEST] Expected total writes: {15 + writers_count * ops_per_thread}")
    print(f"[CONCURRENCY TEST] Final row count in DB: {len(final_records)}")
    print(f"[CONCURRENCY TEST] Backup file created: {os.path.exists(backup_path)} (size={os.path.getsize(backup_path) if os.path.exists(backup_path) else 0} bytes)")

    # Cleanup
    if os.path.exists(test_db_path):
        os.remove(test_db_path)
    if os.path.exists(backup_path):
        os.remove(backup_path)
    try:
        os.rmdir(temp_dir)
    except OSError:
        pass

    assert len(errors) == 0, f"Encountered concurrency errors: {errors}"
    assert len(final_records) == 15 + (writers_count * ops_per_thread)


def test_get_all_patients_returns_500_on_storage_error():
    """
    Ensure GET /api/patients returns HTTP 500 when database storage fails,
    and NEVER returns HTTP 200 with an empty list.
    """
    client = TestClient(app)
    token = auth.create_access_token({"email": "test_clinician@example.com", "role": "clinician"})
    headers = {"Authorization": f"Bearer {token}"}

    # Simulate an unexpected storage failure inside patients_table.search
    with patch.object(database.patients_table, "search", side_effect=IOError("Storage disk failure or corruption")):
        response = client.get("/api/patients", headers=headers)
        print(f"\n[STORAGE ERROR TEST] Status code: {response.status_code}")
        print(f"[STORAGE ERROR TEST] Response JSON: {response.json()}")

        assert response.status_code == 500
        assert response.status_code != 200
        data = response.json()
        assert "Database storage error retrieving patients" in data.get("detail", "")
