import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from . import config

def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def dump(value):
    return json.dumps(value, ensure_ascii=False)

def unpack(value):
    return json.loads(value or '{}')

@contextmanager
def connection():
    con = sqlite3.connect(config.DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

def init():
    with connection() as con:
        con.executescript((config.ROOT / 'app/schema.sql').read_text())

def query(sql, params=(), one=False):
    with connection() as con:
        rows = [dict(x) for x in con.execute(sql, params).fetchall()]
    return (rows[0] if rows else None) if one else rows

def execute(sql, params=()):
    with connection() as con:
        return con.execute(sql, params).lastrowid

def company(cid):
    row = query('SELECT * FROM companies WHERE id=?', (cid,), one=True)
    if not row:
        raise ValueError('Company not found')
    row['profile'] = unpack(row['profile'])
    row['settings'] = unpack(row['settings'])
    return row
