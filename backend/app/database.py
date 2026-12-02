import os
import io
import json
import shutil
import logging
import tempfile
import threading
from typing import Optional, Dict, Any, Iterator, List
from tinydb import TinyDB, Query
from tinydb.storages import Storage
from tinydb.table import Table, Document

logger = logging.getLogger(__name__)

# Process-wide reentrant lock protecting all database reads and writes
db_lock = threading.RLock()


class AtomicJsonStorage(Storage):
    """
    Thread-safe, crash-resistant storage engine for TinyDB.
    - Protected by process-wide RLock.
    - Creates a backup copy before each write batch.
    - Performs atomic writes using NamedTemporaryFile in the same directory + os.replace.
    - Avoids holding open file descriptors permanently to prevent Windows file-sharing violations.
    """
    def __init__(self, path: str, backup_path: Optional[str] = None, **kwargs):
        super().__init__()
        self.path = os.path.abspath(path)
        self.backup_path = backup_path or f"{self.path}.bak"
        self.kwargs = kwargs
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        if not os.path.exists(self.path):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write("")

    def read(self) -> Optional[Dict[str, Dict[str, Any]]]:
        with db_lock:
            if not os.path.exists(self.path):
                return None
            if os.path.getsize(self.path) == 0:
                return None
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                    if not content:
                        return None
                    return json.loads(content)
            except Exception as e:
                logger.error("Failed to read JSON database from %s: %s", self.path, e)
                raise

    def write(self, data: Dict[str, Dict[str, Any]]) -> None:
        with db_lock:
            # 1. Backup copy before each write batch
            if os.path.exists(self.path) and os.path.getsize(self.path) > 0:
                try:
                    shutil.copy2(self.path, self.backup_path)
                except Exception as e:
                    logger.warning("Could not create database backup at %s: %s", self.backup_path, e)

            # 2. Atomic write via temp file in same directory + os.replace
            dir_name = os.path.dirname(self.path)
            temp_fd, temp_path = tempfile.mkstemp(prefix="db_tmp_", suffix=".json", dir=dir_name)
            try:
                with open(temp_fd, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2, **self.kwargs)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(temp_path, self.path)
            except Exception as e:
                logger.error("Atomic database write failed for %s: %s", self.path, e)
                if os.path.exists(temp_path):
                    try:
                        os.remove(temp_path)
                    except OSError:
                        pass
                raise

    def close(self) -> None:
        pass


class LockedTable(Table):
    """
    Subclass of tinydb.table.Table that synchronizes all operations
    with the process-wide db_lock.
    """
    def all(self, *args, **kwargs) -> List[Document]:
        with db_lock:
            return super().all(*args, **kwargs)

    def search(self, *args, **kwargs) -> List[Document]:
        with db_lock:
            return super().search(*args, **kwargs)

    def get(self, *args, **kwargs) -> Optional[Document]:
        with db_lock:
            return super().get(*args, **kwargs)

    def insert(self, *args, **kwargs) -> int:
        with db_lock:
            return super().insert(*args, **kwargs)

    def insert_multiple(self, *args, **kwargs) -> List[int]:
        with db_lock:
            return super().insert_multiple(*args, **kwargs)

    def update(self, *args, **kwargs) -> List[int]:
        with db_lock:
            return super().update(*args, **kwargs)

    def update_multiple(self, *args, **kwargs) -> List[int]:
        with db_lock:
            return super().update_multiple(*args, **kwargs)

    def upsert(self, *args, **kwargs) -> List[int]:
        with db_lock:
            return super().upsert(*args, **kwargs)

    def remove(self, *args, **kwargs) -> List[int]:
        with db_lock:
            return super().remove(*args, **kwargs)

    def truncate(self, *args, **kwargs) -> None:
        with db_lock:
            return super().truncate(*args, **kwargs)

    def count(self, *args, **kwargs) -> int:
        with db_lock:
            return super().count(*args, **kwargs)

    def contains(self, *args, **kwargs) -> bool:
        with db_lock:
            return super().contains(*args, **kwargs)

    def clear_cache(self, *args, **kwargs) -> None:
        with db_lock:
            return super().clear_cache(*args, **kwargs)

    def __iter__(self) -> Iterator[Document]:
        with db_lock:
            return list(super().__iter__()).__iter__()

    def __len__(self) -> int:
        with db_lock:
            return super().__len__()


class LockedTinyDB(TinyDB):
    table_class = LockedTable
    default_table_class = LockedTable
    default_storage_class = AtomicJsonStorage

    def close(self):
        with db_lock:
            super().close()

    def drop_tables(self):
        with db_lock:
            super().drop_tables()

    def drop_table(self, name: str):
        with db_lock:
            super().drop_table(name)

    def tables(self):
        with db_lock:
            return super().tables()


# Resolve DB directory path (overridable via NEUROTWIN_DB_FILE for isolated tests)
DB_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_FILE = os.path.join(DB_DIR, "db.json")
DB_FILE = os.path.abspath(os.environ.get("NEUROTWIN_DB_FILE") or DEFAULT_DB_FILE)

# Initialize LockedTinyDB with AtomicJsonStorage
db = LockedTinyDB(DB_FILE, storage=AtomicJsonStorage)
users_table    = db.table("users")
scans_table    = db.table("scans")
insights_table = db.table("insights")
uploads_table  = db.table("uploads")   # Stores real MRI upload + AI segmentation records
patients_table = db.table("patients")
reports_table  = db.table("reports")


def rebind_db(db_file: Optional[str] = None) -> LockedTinyDB:
    """
    Re-point the module-level TinyDB instance and all table handles to `db_file`
    (defaults to NEUROTWIN_DB_FILE or DEFAULT_DB_FILE). Used by pytest fixtures
    so tests never read or write the production database.
    """
    global DB_FILE, db, users_table, scans_table, insights_table, uploads_table, patients_table, reports_table
    resolved = os.path.abspath(db_file or os.environ.get("NEUROTWIN_DB_FILE") or DEFAULT_DB_FILE)
    with db_lock:
        try:
            db.close()
        except Exception:
            pass
        DB_FILE = resolved
        db = LockedTinyDB(DB_FILE, storage=AtomicJsonStorage)
        users_table    = db.table("users")
        scans_table    = db.table("scans")
        insights_table = db.table("insights")
        uploads_table  = db.table("uploads")
        patients_table = db.table("patients")
        reports_table  = db.table("reports")
        return db
