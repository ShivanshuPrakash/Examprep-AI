"""Tiny SQLite cache: generated results (so repeat clicks cost nothing) and uploaded-file handles."""
import json, sqlite3, threading, time
from . import config

_lock = threading.Lock()
_db = None

def _conn():
    global _db
    if _db is None:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        _db = sqlite3.connect(config.DATA_DIR / "cache.db", check_same_thread=False)
        _db.execute("CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, v TEXT, t REAL)")
        _db.execute("CREATE TABLE IF NOT EXISTS files (rid TEXT PRIMARY KEY, uri TEXT, size INTEGER, t REAL)")
        _db.execute("CREATE TABLE IF NOT EXISTS usage (day TEXT PRIMARY KEY, n INTEGER)")
        _db.commit()
    return _db

def cache_get(key, max_age=None):
    with _lock:
        r = _conn().execute("SELECT v, t FROM cache WHERE k=?", (key,)).fetchone()
    if not r or (max_age and time.time() - r[1] > max_age):
        return None
    return json.loads(r[0])

def cache_put(key, value):
    with _lock:
        _conn().execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)", (key, json.dumps(value), time.time()))
        _conn().commit()

def file_get(rid, size, max_age=40 * 3600):
    with _lock:
        r = _conn().execute("SELECT uri, size, t FROM files WHERE rid=?", (rid,)).fetchone()
    if r and r[1] == size and time.time() - r[2] < max_age:   # Gemini keeps uploaded files ~48h
        return r[0]
    return None

def file_put(rid, uri, size):
    with _lock:
        _conn().execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?)", (rid, uri, size, time.time()))
        _conn().commit()

def file_forget(rid):
    with _lock:
        _conn().execute("DELETE FROM files WHERE rid=?", (rid,))
        _conn().commit()

def count_today():
    day = time.strftime("%Y-%m-%d")
    with _lock:
        c = _conn()
        c.execute("INSERT OR IGNORE INTO usage VALUES (?,0)", (day,))
        c.execute("UPDATE usage SET n = n + 1 WHERE day=?", (day,))
        c.commit()
        return c.execute("SELECT n FROM usage WHERE day=?", (day,)).fetchone()[0]

def peek_today():
    """Today's count without adding one (used by the usage meter)."""
    day = time.strftime("%Y-%m-%d")
    with _lock:
        r = _conn().execute("SELECT n FROM usage WHERE day=?", (day,)).fetchone()
    return r[0] if r else 0
