import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB = Path("data/jobs.db")


def connect():
    DB.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS seen (
        id TEXT PRIMARY KEY, company TEXT, title TEXT, url TEXT, first_seen TEXT)""")
    return conn


def filter_new(conn, jobs):
    seen = {r[0] for r in conn.execute("SELECT id FROM seen")}
    return [j for j in jobs if j.id not in seen]


def mark_seen(conn, jobs):
    now = datetime.now(timezone.utc).isoformat()
    conn.executemany(
        "INSERT OR IGNORE INTO seen VALUES (?,?,?,?,?)",
        [(j.id, j.company, j.title, j.url, now) for j in jobs])
    conn.commit()