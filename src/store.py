import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB = Path("data/jobs.db")


def _is_sqlite(conn) -> bool:
    return isinstance(conn, sqlite3.Connection)


def connect():
    url = os.environ.get("DATABASE_URL")
    if url:
        import psycopg
        conn = psycopg.connect(url)
        with conn.cursor() as cur:
            cur.execute("""CREATE TABLE IF NOT EXISTS seen (
                id TEXT PRIMARY KEY, company TEXT, title TEXT, url TEXT,
                first_seen TIMESTAMPTZ DEFAULT now())""")
        conn.commit()
        return conn
    DB.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS seen (
        id TEXT PRIMARY KEY, company TEXT, title TEXT, url TEXT, first_seen TEXT)""")
    return conn


def filter_new(conn, jobs):
    if _is_sqlite(conn):
        seen = {r[0] for r in conn.execute("SELECT id FROM seen")}
    else:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM seen")
            seen = {r[0] for r in cur.fetchall()}
    return [j for j in jobs if j.id not in seen]


def mark_seen(conn, jobs):
    rows = [(j.id, j.company, j.title, j.url) for j in jobs]
    if _is_sqlite(conn):
        now = datetime.now(timezone.utc).isoformat()
        conn.executemany("INSERT OR IGNORE INTO seen VALUES (?,?,?,?,?)",
                         [(*r, now) for r in rows])
    else:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO seen (id, company, title, url) VALUES (%s,%s,%s,%s) "
                "ON CONFLICT (id) DO NOTHING", rows)
    conn.commit()
