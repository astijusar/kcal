#!/usr/bin/env python3
"""Back up and restore kcal's database while kcal runs. From the folder with docker-compose.yml:

  docker compose exec -T kcal python backup.py save > kcal-$(date +%F).db
  docker compose exec -T kcal python backup.py restore < kcal-2026-12-31.db

Without Docker, with the DB_PATH kcal runs with:

  DB_PATH=./data/kcal.db python3 app/backup.py save > kcal-$(date +%F).db

Copying kcal.db by hand isn't enough: recent changes sit in kcal.db-wal until SQLite folds them in.
A backup is one ordinary SQLite file with everything in it, except the secret that signs the login
cookies. Restoring replaces the whole log, and first keeps the current one next to the database, as
before-restore-<time>.db. Phones that are signed in stay signed in.
"""
import contextlib
import datetime as dt
import os
import shutil
import sqlite3
import sys
from pathlib import Path

import server

DB = Path(server.DB_PATH)
TABLES = ("entries", "weights", "goals")


def connect(path):
    return contextlib.closing(sqlite3.connect(path, timeout=30, isolation_level=None))


def summary(path):
    """'12 entries, 3 weights, 1 goals', to compare a backup with a restore."""
    with connect(path) as conn:
        have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        counts = [(t, conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0])
                  for t in TABLES if t in have]
    return ", ".join(f"{n} {t}" for t, n in counts)


def copy_to(path):
    """A copy of the live database, as of one moment, in a new file at path."""
    with connect(DB) as conn:
        conn.execute("VACUUM INTO ?", (str(path),))


def scratch(name):
    """A file next to the database: the one place the container can write."""
    return DB.with_name(f".{name}-{os.getpid()}.db")


def secret(conn, value=None):
    """The session secret in a database, or None. With a value, it is set to that."""
    if value:
        conn.execute("INSERT OR REPLACE INTO settings VALUES ('session_secret', ?)", (value,))
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'settings'").fetchone():
        row = conn.execute("SELECT value FROM settings WHERE key = 'session_secret'").fetchone()
        return row and row[0]


def save(out):
    if not DB.is_file():
        sys.exit(f"kcal: there is no database at {DB} yet")
    tmp = scratch("backup")
    try:
        copy_to(tmp)
        with connect(tmp) as conn:
            if secret(conn):
                conn.execute("PRAGMA secure_delete = ON")  # overwrite it, not just forget it
                conn.execute("DELETE FROM settings WHERE key = 'session_secret'")
        with tmp.open("rb") as f:
            shutil.copyfileobj(f, out)
        out.flush()
        print(f"kcal: backed up {summary(tmp)}", file=sys.stderr)
    finally:
        tmp.unlink(missing_ok=True)


def check(path):
    """Exit unless the file is a healthy kcal database this version can read."""
    try:
        with connect(path) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            healthy = conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    except sqlite3.DatabaseError:
        healthy, tables, version = False, set(), 0
    if not healthy or not {"entries", "goals"} <= tables:
        sys.exit("kcal: that isn't a complete kcal backup; nothing was changed")
    if version > server.SCHEMA_VERSION:
        sys.exit("kcal: that backup is from a newer kcal; update kcal first. Nothing was changed")


def restore(source):
    tmp = scratch("restore")
    try:
        with tmp.open("wb") as f:
            shutil.copyfileobj(source, f)
        check(tmp)
        server.DB_PATH = str(tmp)
        server.init_db()  # brings a backup from an older kcal up to date
        kept = None
        with connect(tmp) as new, connect(DB) as live:
            if DB.stat().st_size:
                kept = DB.with_name(f"before-restore-{dt.datetime.now():%Y%m%d-%H%M%S}.db")
                copy_to(kept)
                secret(new, secret(live))
            new.backup(live)  # one transaction: requests see the old log or the new one
        print(f"kcal: restored {summary(DB)}"
              + (f"; the log from before is in {kept}" if kept else ""), file=sys.stderr)
    finally:
        for end in ("", "-wal", "-shm", "-journal"):
            Path(f"{tmp}{end}").unlink(missing_ok=True)


def main(args):
    if args == ["save"]:
        if sys.stdout.isatty():
            sys.exit("kcal: this prints the database itself; add > kcal.db to put it in a file")
        save(sys.stdout.buffer)
    elif args == ["restore"]:
        if sys.stdin.isatty():
            sys.exit("kcal: this reads a backup; add < kcal.db to give it the file")
        restore(sys.stdin.buffer)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    if problem := server.data_problem():
        sys.exit(f"kcal: {problem}.")
    try:
        main(sys.argv[1:])
    except (OSError, sqlite3.Error) as e:  # a full disk, say
        sys.exit(f"kcal: that didn't work, and the log is as it was: {e}")
