import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

DB_PATH = os.environ.get("DB_PATH", "./data/calcvault.db")


# Called after every committed write as listener(kind, item_id, deleted),
# kind "calc", "folder" or "globals". main.py hooks the live channel
# (live.py) here, so a change from the API or from the HP Prime sync
# (hp.py) reaches every open tab.
listeners = []


def _changed(kind: str, item_id: int | None = None, deleted: bool = False):
    for fn in listeners:
        try:
            fn(kind, item_id, deleted)
        except Exception:  # noqa: BLE001 - a listener must never fail a write
            pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_conn():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS folders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                parent_id INTEGER REFERENCES folders(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        # Shared lines for a folder (see get_tree): added after the table first
        # shipped, so existing databases get the column on startup.
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(folders)")]
        if "data" not in cols:
            conn.execute("ALTER TABLE folders ADD COLUMN data TEXT NOT NULL DEFAULT '{}'")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS app_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS calculators (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                folder_id INTEGER REFERENCES folders(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('calculator','function')),
                data TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )


def default_data(kind: str) -> dict:
    # Every calculator has one unified shape: an ordered list of lines, each
    # either a plain equation, a labeled input, or a labeled output, plus a
    # lock flag that governs whether lines marked "hidden" are collapsed.
    return {"locked": False, "lines": []}


def _folder_out(row) -> dict:
    out = dict(row)
    try:
        out["data"] = json.loads(out.get("data") or "{}")
    except ValueError:
        out["data"] = {}
    return out


def get_globals() -> dict:
    """Lines shared by every calculator: {"lines": [...]}."""
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM app_state WHERE key = 'globals'").fetchone()
    try:
        data = json.loads(row["value"]) if row else {}
    except ValueError:
        data = {}
    if not isinstance(data.get("lines"), list):
        data["lines"] = []
    return data


def set_globals(data: dict) -> dict:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO app_state (key, value) VALUES ('globals', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (json.dumps(data),),
        )
    _changed("globals")
    return get_globals()


def get_tree() -> dict:
    with get_conn() as conn:
        folders = [_folder_out(r) for r in conn.execute("SELECT * FROM folders ORDER BY name COLLATE NOCASE")]
        calcs = [
            dict(r)
            for r in conn.execute(
                "SELECT id, folder_id, name, kind, created_at, updated_at FROM calculators ORDER BY name COLLATE NOCASE"
            )
        ]
    return {"folders": folders, "calculators": calcs, "globals": get_globals()}


def create_folder(name: str, parent_id: int | None) -> dict:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO folders (parent_id, name, created_at) VALUES (?, ?, ?)",
            (parent_id, name, _now()),
        )
        row = conn.execute("SELECT * FROM folders WHERE id = ?", (cur.lastrowid,)).fetchone()
        out = _folder_out(row)
    _changed("folder", out["id"])
    return out


def update_folder(
    folder_id: int, name: str | None, parent_id: int | None, has_parent: bool, data: dict | None = None
) -> dict | None:
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM folders WHERE id = ?", (folder_id,)).fetchone()
        if not existing:
            return None
        new_name = name if name is not None else existing["name"]
        new_parent = parent_id if has_parent else existing["parent_id"]
        new_data = json.dumps(data) if data is not None else existing["data"]
        conn.execute(
            "UPDATE folders SET name = ?, parent_id = ?, data = ? WHERE id = ?",
            (new_name, new_parent, new_data, folder_id),
        )
        row = conn.execute("SELECT * FROM folders WHERE id = ?", (folder_id,)).fetchone()
        out = _folder_out(row)
    _changed("folder", folder_id)
    return out


def delete_folder(folder_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
        ok = cur.rowcount > 0
    if ok:
        _changed("folder", folder_id, deleted=True)
    return ok


def create_calculator(name: str, folder_id: int | None, kind: str) -> dict:
    now = _now()
    data = json.dumps(default_data(kind))
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO calculators (folder_id, name, kind, data, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (folder_id, name, kind, data, now, now),
        )
        row = conn.execute("SELECT * FROM calculators WHERE id = ?", (cur.lastrowid,)).fetchone()
        out = _calc_out(row)
    _changed("calc", out["id"])
    return out


def get_calculator(calc_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM calculators WHERE id = ?", (calc_id,)).fetchone()
        return _calc_out(row) if row else None


def update_calculator(
    calc_id: int, name: str | None, folder_id: int | None, has_folder: bool, data: dict | None
) -> dict | None:
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM calculators WHERE id = ?", (calc_id,)).fetchone()
        if not existing:
            return None
        new_name = name if name is not None else existing["name"]
        new_folder = folder_id if has_folder else existing["folder_id"]
        new_data = json.dumps(data) if data is not None else existing["data"]
        conn.execute(
            "UPDATE calculators SET name = ?, folder_id = ?, data = ?, updated_at = ? WHERE id = ?",
            (new_name, new_folder, new_data, _now(), calc_id),
        )
        row = conn.execute("SELECT * FROM calculators WHERE id = ?", (calc_id,)).fetchone()
        out = _calc_out(row)
    _changed("calc", calc_id)
    return out


def delete_calculator(calc_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM calculators WHERE id = ?", (calc_id,))
        ok = cur.rowcount > 0
    if ok:
        _changed("calc", calc_id, deleted=True)
    return ok


def _calc_out(row) -> dict:
    out = dict(row)
    out["data"] = json.loads(out["data"])
    return out
