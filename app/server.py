#!/usr/bin/env python3
"""kcal: a self-hosted calorie and macro log for one person. Standard library only.

Dates are YYYY-MM-DD in the phone's local time; the server never decides what "today" is.

  GET    /api/day/<date>        {day, entries, totals, goal, weight, weight_before}; goal = the one
                                in effect that day; weight = that day's weigh-in or null;
                                weight_before = the latest weigh-in before that day, or null
  POST   /api/entries           an entry body (below) -> entry (201)
  PATCH  /api/entries/<id>      day and/or name alone, or with a full set of values -> entry
  DELETE /api/entries/<id>      -> the deleted entry; the page POSTs it back (with created_at) to undo
  GET    /api/foods?q=<text>    {foods, db}: foods = names logged before, each with its latest
                                values (the most recent ones when q is empty) and, when the food
                                database has the same name, weights: {unit, portions}, what a
                                piece, cup, ... of it weighs; db = foods from the food database
                                that match q, minus names already in foods
  GET    /api/barcode/<code>    {barcode, food, hint, offline}: the product saved for a barcode,
                                else an Open Food Facts lookup, which is saved when it has values.
                                food is null when neither knows the values; hint {name, brand}
                                is what OFF knew; offline means OFF didn't answer. Needs the header
                                X-Kcal (any value), which other websites can't send
  PUT    /api/barcode/<code>    {name, brand, unit, per, portions} -> {food}: save a product's
                                values as yours; they win over Open Food Facts from then on
  POST   /api/photo             {kind, image, hint, details}: a JPEG (base64) of a nutrition
                                label (kind "label") -> {readable, name, unit, per, serving, note},
                                or of a meal ("meal") -> {is_food, name, items, total, confidence,
                                assumptions}. hint = the Food name typed; details (meals only, up
                                to 500 characters) = what you tell Claude about the meal: size,
                                weights, ingredients, how much you ate. Read by Claude (vision.py),
                                by a model of your own (local_vision.py) or by the service at
                                VISION_URL; nothing is stored
  POST   /api/entries/copy      {day, ids}: copies of those entries (any days) logged on day, in
                                their original order -> {entries} (201); all or nothing
  GET    /api/history?before=<date>&limit=<n>   {days: per-day totals + goal, more}, newest first
  GET    /api/weeks?today=<date>&before=<date>&limit=<n>   {weeks, more}: weeks (Monday to Sunday)
                                with entries or a weight, newest first, each with its days and
                                averages; see weeks(). before = only weeks starting before it
  PUT    /api/weight/<date>     {kg} -> {weight}: that day's weigh-in (one a day)
  DELETE /api/weight/<date>     -> {weight}: the removed weigh-in
  GET    /api/weights?from=<date>&to=<date>   {weights: [{day, kg}]}, oldest first
  GET    /api/export.csv?from=<date>&to=<date>   a CSV file (EXPORT_COLS) of every entry from the
                                first day to the last, both included, oldest first; not JSON
  GET    /api/goal?day=<date>   {goal}: the goal in effect that day, or null
  PUT    /api/goal              {from, kcal, protein, fat, carbs, weight} -> {goal}: the goal from
                                that date on; weight = a goal weight in kg, or null/blank for none
  GET    /api/config            {version, repo, login, signed_in, photos, photos_local, units}: what
                                the page needs to know before anything else. login = a password is
                                set; photos = photo reading is set up (the page hides the photo
                                button without it); photos_local = by a model of your own, so the
                                page doesn't say Claude; units = "metric" or "imperial", or null
                                while signed out
  PUT    /api/settings          {units} -> {units}: which units the page shows and asks for.
                                It changes nothing stored: weights here are always in kg
  POST   /api/login             {password} -> {signed_in: true} and a session cookie
  POST   /api/logout            {} -> {signed_in: false} and the cookie is gone
  POST   /api/logout/everywhere {} -> the same, and every session on any device has ended
  GET    /healthz               "ok" when the database answers
  GET    /  and /<file>         the page, from ./static

With a password set (KCAL_PASSWORD), every /api/ call but config, login and logout needs the
session cookie, else 401. /healthz and the page's own files hold no data and stay open.

Entry body: {day, name, amount, unit, ...values[, created_at]}. amount (optional) is how much was
eaten, in one of UNITS: a weight or volume (g, ml, oz, fl oz) or a count (pc, tsp, tbsp, cup,
slice, serving). The values come in one of two forms:
  kcal, protein, fat, carbs           for the whole portion (basis "total")
  per: {kcal, protein, fat, carbs}    per 100 g/ml, or per 1 of any other unit (one egg, one oz);
                                      needs an amount (basis "per")
An entry always stores and returns the whole-portion numbers (unrounded, so per values survive
a round trip), plus amount, unit, basis (how it was typed in) and per, worked out from the
totals whenever there is an amount. POSTing an entry back as returned (totals plus basis)
restores it exactly. kcal is required; macros default to 0; entered numbers keep one decimal
(amounts two, for "0.25 cup"). A name may be empty (a quick calories-only entry); those never
show up in /api/foods.

Each entry keeps its own numbers, so nothing done later changes a past day. A goal applies from
its date until the next goal's date; days before the first goal use the first goal, so
backfilled days still get one. A goal may carry a goal weight; the page draws it on the weight
chart and estimates when the trend gets there.

The food database (table foods) only fills in the form; entries copy its numbers. A food has
kcal, protein, fat and carbs per 100 g or ml, and optional portions: how many g/ml one of a
count unit holds ({"pc": 50, "cup": 240}), so it can be logged in pieces, cups and so on.
Sources: 'mine' (saved here for a barcode), 'off' (Open Food Facts, saved on the first scan)
and 'usda' (USDA SR Legacy generic foods, from usda_foods.json.gz; see load_usda()).
"""
import bisect
import collections
import contextlib
import csv
import datetime as dt
import errno
import functools
import gzip
import hashlib
import hmac
import http.client
import io
import ipaddress
import json
import math
import os
import re
import secrets
import signal
import socket
import socketserver
import sqlite3
import sys
import threading
import time
import traceback
import types
import unicodedata
import urllib.error
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import local_vision
import vision

VERSION = "1.1.0"
REPO_URL = "https://github.com/astijusar/kcal"

PORT = int(os.environ.get("PORT", "8091"))
BIND = os.environ.get("BIND", "::")  # "::" = every address, IPv4 and IPv6
DB_PATH = os.environ.get("DB_PATH", "/data/kcal.db")
STATIC = Path(__file__).with_name("static")
USDA_FILE = Path(__file__).with_name("usda_foods.json.gz")  # made by ../tools/import_usda.py


def host_name(text):
    """The name in a Host header, without the port: "[fd00::1]:8091" -> "fd00::1"."""
    host = (text or "").strip().lower()
    if host.startswith("["):  # [v6]:port
        host = host[1:host.find("]")] if "]" in host else ""
    elif host.count(":") == 1:
        host = host.split(":")[0]
    return host.rstrip(".")


# The login. Empty = none: whoever can connect can read and change the log.
PASSWORD = os.environ.get("KCAL_PASSWORD", "")
# Client addresses that may connect: this machine, private networks (home, Docker), Tailscale,
# and IPv6 private and link-local. Behind a reverse proxy every connection comes from the proxy, so
# without a password the addresses it reports in X-Forwarded-For must be in here too. A proxy that
# reports none, or Docker's port forwarding, hides who is really asking: only a password helps there.
# An empty setting counts as unset, here and below, since that is what compose passes on for a
# variable nobody filled in.
ALLOW = [
    ipaddress.ip_network(n.strip(), strict=False)  # 192.168.1.20/24 means its network
    for n in (
        os.environ.get("ALLOW_NETS", "").strip()
        or "127.0.0.0/8,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,100.64.0.0/10,"
        "fc00::/7,fe80::/10"
    ).split(",")
    if n.strip()
]
# Host names the page answers to; IP addresses always pass. This stops a DNS-rebinding web page
# (a hostile name pointed at this server's address) from using the phone to read or write.
# Unset, LOCAL_NAME decides: names only a private network or Tailscale can hand out, which a
# stranger can't point here. With a password any name will do, because the browser keeps the
# cookie for the name it was set on and never sends it to the hostile one.
# A whole address (https://kcal.example.com/) counts as its name.
HOSTS = {host_name(re.sub(r"^\s*https?://|/.*", "", h, flags=re.I))
         for h in os.environ.get("ALLOW_HOSTS", "").split(",")} - {""}
LOCAL_NAME = re.compile(r"[a-z0-9_-]+|.+\.(local|lan|home\.arpa|internal|ts\.net)")

SESSION_DAYS = 90
PASSWORD_SHORT = 12  # characters; below this kcal warns when it starts
PASSWORD_EXAMPLE = "choose one"  # what the README and .env.example show; kcal won't start with it
# For the pages that tell what to change.
HOW_TO_SET = ("With Docker, settings are in the file .env, and they count after: docker compose up -d "
              "(docker compose restart doesn't read that file again).")
# Wrong passwords: (how many at once, then one per this many seconds). The right password uses up
# nothing, and devices already signed in never notice. But while someone has to wait, the right
# password isn't looked at either, so a guesser who keeps going can block new sign-ins until they
# stop: their own client's (TRIES_CLIENT), and everyone's (TRIES_ALL) if they have many addresses.
# Behind a proxy that doesn't send X-Forwarded-For, everyone is the same client. TRIES_ALL still lets
# through 43,000 guesses a day, which finds a PIN or a common word but not a long random password.
TRIES_CLIENT = (5, 10)
TRIES_ALL = (20, 2)

# Connections. A new one always gets in: past the limit it takes the place of an older one that isn't
# being worked on (see Server).
OPEN_MAX = 64
IDLE_SECONDS = 30   # between requests; proxies and browsers keep connections open for the next one
HEAD_SECONDS = 15   # for a whole request line and headers, once the first byte is in
HEAD_MAX = 32 * 1024
BODY_SECONDS = 120  # for a whole body: a photo over a slow phone connection
OUTSIDE_MAX = 8     # connections from outside ALLOW_NETS, which only get a page saying so
OUTSIDE_SECONDS = 5
COOKIE_MAX = 8 * 1024  # more than that in cookies isn't looked through
LOG_MAX = 200          # characters of a request or an error in one log line

MAX_BODY = 64 * 1024
PHOTO_MAX_BODY = 8 * 1024 * 1024  # a phone photo, shrunk by the page, as base64
DETAILS_MAX = 500  # what you can tell Claude about a meal photo
NAME_MAX = 120
MACROS = ("protein", "fat", "carbs")
NUTRIENTS = ("kcal", *MACROS)
LIMITS = {"kcal": 20000, "protein": 2000, "fat": 2000, "carbs": 2000}  # one entry, whole portion
PER100_LIMITS = {"kcal": 1000, "protein": 100, "fat": 100, "carbs": 100}  # per 100 g/ml
AMOUNT_LIMIT = 10000
# Unit -> the amount "per" values are given for: 100 for g and ml (label values), 1 for ounces and
# counts. One of a count unit can be a whole meal (1 serving), so it gets LIMITS.
UNITS = {"g": 100, "ml": 100, "oz": 1, "fl oz": 1,
         "pc": 1, "tsp": 1, "tbsp": 1, "cup": 1, "slice": 1, "serving": 1}
COUNT_UNITS = ("pc", "tsp", "tbsp", "cup", "slice", "serving")  # what one weighs depends on the food
UNIT_SYSTEMS = ("metric", "imperial")  # what the page shows; the first is the default
PORTION_LIMIT = 5000  # g or ml in one piece, cup, serving...
BASES = ("total", "per")
VALUE_KEYS = ("amount", "unit", "basis", "per", *NUTRIENTS)
ENTRY_COLS = "id, day, name, kcal, protein, fat, carbs, amount, unit, basis, created_at"
# The CSV file's columns. Spreadsheets count on them: add new ones at the end, and keep these.
EXPORT_COLS = ("day", "name", *NUTRIENTS, "amount", "unit", "created_at")
FOOD_COLS = "id, source, barcode, name, brand, unit, kcal, protein, fat, carbs, portions"
SCHEMA_VERSION = 6
WEIGHT_MIN, WEIGHT_MAX = 20, 400  # kg; anything outside is a typo
COPY_MAX = 100  # entries copied in one go
# Open Food Facts, asked about barcodes that aren't saved here yet. The tests point it elsewhere.
OFF_URL = os.environ.get("OFF_URL", "https://world.openfoodfacts.org/api/v2/product/{code}")
OFF_FIELDS = (
    "brands", "quantity", "product_quantity_unit", "serving_quantity", "nutriments",
)
OFF_LANG = os.environ.get("OFF_LANG", "").strip().lower() or "en"  # language of product names
if not re.fullmatch(r"[a-z]{2}", OFF_LANG):
    sys.exit(f"kcal: OFF_LANG must be a two-letter language code like en or fr, not {OFF_LANG!r}")
OFF_AGENT = f"kcal/{VERSION} (+{REPO_URL})"
OFF_TIMEOUT = 8
# Photos go to the Claude API when ANTHROPIC_API_KEY is set (vision.py), or to a model of your own
# when LOCAL_VISION_URL is, even with a key (local_vision.py). VISION_URL is an advanced option that
# wins over both: photos go to an HTTP service of your own instead, as
#   POST {VISION_URL}/label or /meal, JSON {image, media_type, hint, details}
#     image = base64, media_type = "image/jpeg", hint = the Food name typed, details = what the user
#     says about a meal; hint and details may be ""
#   -> 200 and the JSON that vision.KINDS[kind]["schema"] describes, or an error status and
#     {"error": "why"}, which the page shows; 504 means it took too long
# The page still says that photos go to Anthropic, where Claude reads them.
VISION_URL = os.environ.get("VISION_URL", "")
VISION_TIMEOUT = 150
CONFIDENCE = ("low", "medium", "high")
STATIC_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}")
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webmanifest": "application/manifest+json",
}
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS goals (
    effective_from TEXT PRIMARY KEY,   -- YYYY-MM-DD; in effect until the next row's date
    kcal    INTEGER NOT NULL,
    protein REAL NOT NULL DEFAULT 0,   -- 0 = no target for that macro
    fat     REAL NOT NULL DEFAULT 0,
    carbs   REAL NOT NULL DEFAULT 0,
    weight  REAL                       -- goal weight in kg; NULL = none
);
CREATE TABLE IF NOT EXISTS entries (
    id         INTEGER PRIMARY KEY,
    day        TEXT NOT NULL,          -- YYYY-MM-DD
    name       TEXT NOT NULL DEFAULT '',
    kcal       INTEGER NOT NULL,       -- these four: whole portion; may hold fractions (per-100 math)
    protein    REAL NOT NULL DEFAULT 0,
    fat        REAL NOT NULL DEFAULT 0,
    carbs      REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,          -- UTC ISO 8601 with ms; orders a day's list
    amount     REAL,                   -- how much was eaten, or NULL
    unit       TEXT,                   -- one of UNITS when amount is set
    basis      TEXT NOT NULL DEFAULT 'total'  -- how the values were typed: 'total' or 'per'
);
CREATE INDEX IF NOT EXISTS entries_day ON entries (day, created_at);
CREATE TABLE IF NOT EXISTS foods (
    id         INTEGER PRIMARY KEY,
    source     TEXT NOT NULL,          -- 'mine' (saved here), 'off' (Open Food Facts), 'usda'
    barcode    TEXT UNIQUE,            -- packaged foods; NULL for generic ones
    ref        TEXT,                   -- its id in the source (USDA fdc_id)
    name       TEXT NOT NULL,
    brand      TEXT NOT NULL DEFAULT '',
    folded     TEXT NOT NULL,          -- fold(name + brand): what search matches
    unit       TEXT NOT NULL DEFAULT 'g',  -- 'g' or 'ml'; the four values are per 100 of it
    kcal       REAL NOT NULL,
    protein    REAL NOT NULL DEFAULT 0,
    fat        REAL NOT NULL DEFAULT 0,
    carbs      REAL NOT NULL DEFAULT 0,
    portions   TEXT NOT NULL DEFAULT '{}',  -- JSON: g/ml in one of a count unit, {"pc": 50}
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS foods_ref ON foods (source, ref) WHERE ref IS NOT NULL;
CREATE TABLE IF NOT EXISTS weights (
    day        TEXT PRIMARY KEY,       -- YYYY-MM-DD: one weigh-in a day
    kg         REAL NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,       -- 'session_secret': random, signs the login cookies;
    value      TEXT NOT NULL           -- never leaves the server
                                       -- 'usda_foods': the file they came from (its SHA-256)
                                       -- 'units': one of UNIT_SYSTEMS, once chosen
);
"""
# Changes since version 1, for databases made before them. A (table, column, type) triple is an
# ADD COLUMN unless the column is there already (a fresh database gets it from SCHEMA); a string
# is SQL.
MIGRATIONS = {
    2: [("entries", "amount", "REAL"), ("entries", "unit", "TEXT"),
        ("entries", "basis", "TEXT NOT NULL DEFAULT 'total'")],
    3: ["UPDATE entries SET basis = 'per' WHERE basis = 'per100'"],  # per 100 g/ml or per 1 pc
    4: [],  # the foods table, which SCHEMA creates
    5: [],  # the weights table, which SCHEMA creates
    6: [("goals", "weight", "REAL")],  # goal weight
}


class ApiError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


# --- database -------------------------------------------------------------------------


def fold(text):
    """Case- and accent-free form for search and grouping: 'Varškė' -> 'varske'."""
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)  # autocommit
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA temp_store = MEMORY")  # big sorts too: the container has no writable /tmp
    return conn


def init_db():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)  # a fresh database gets every column; existing tables are kept
        conn.execute("INSERT OR IGNORE INTO settings VALUES ('session_secret', ?)",
                     (secrets.token_hex(32),))
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version < SCHEMA_VERSION:
            conn.execute("BEGIN IMMEDIATE")
            try:
                for target in sorted(t for t in MIGRATIONS if t > version):
                    for step in MIGRATIONS[target]:
                        if isinstance(step, str):
                            conn.execute(step)
                            continue
                        table, column, kind = step
                        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
                        if column not in have:
                            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            except sqlite3.Error:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
            if version:
                print(f"kcal: database schema {version} -> {SCHEMA_VERSION}", flush=True)
    finally:
        conn.close()


def load_usda():
    """Put the USDA foods that come with kcal into the food database, unless this very file's are
    in it already. So it runs on the first start and after an update that brings another file, and
    it also replaces USDA foods without a note of their file. Products saved or scanned here
    are never touched. If it fails, the log still works, and the next start tries again."""
    started = time.monotonic()
    try:
        packed = USDA_FILE.read_bytes()
        sha256 = hashlib.sha256(packed).hexdigest()
        conn = connect()
        try:
            if conn.execute(
                "SELECT 1 FROM settings WHERE key = 'usda_foods' AND value = ?", (sha256,)
            ).fetchone():
                return
            stamp = now_stamp()
            rows = [
                (str(ref), *food_params({"name": name, "brand": "", "unit": "g", "portions": portions,
                                         **dict(zip(NUTRIENTS, values))}), stamp)
                for ref, name, *values, portions in json.loads(gzip.decompress(packed))["foods"]
            ]
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM foods WHERE source = 'usda'")
            conn.executemany(
                "INSERT INTO foods (source, ref, name, brand, folded, unit, kcal, protein, fat, "
                "carbs, portions, updated_at) VALUES ('usda', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            conn.execute("INSERT OR REPLACE INTO settings VALUES ('usda_foods', ?)", (sha256,))
            conn.execute("COMMIT")
        finally:
            conn.close()  # which undoes a transaction that didn't get to COMMIT
        print(f"kcal: loaded {len(rows)} USDA foods in {time.monotonic() - started:.1f} s", flush=True)
    except (OSError, EOFError, ValueError, zlib.error, sqlite3.Error) as e:
        print(f"kcal: couldn't load the USDA foods from {USDA_FILE.name}: {e}", flush=True)


# --- input checks -----------------------------------------------------------------------


def parse_day(value, field="day"):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ApiError(400, f"{field} must be a date like 2026-11-11")
    try:
        year = dt.date.fromisoformat(value).year
    except ValueError:
        raise ApiError(400, f"{field} is not a real date") from None
    if not 1900 <= year <= 2999:  # the calendar ends at 9999, in the middle of a week
        raise ApiError(400, f"{field} must be between 1900 and 2999")
    return value


def is_blank(value):
    return value is None or (isinstance(value, str) and not value.strip())


def is_number(value):
    """A finite int or float; JSON can also hold whole numbers too big to be a float."""
    try:
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value))
    except OverflowError:
        return False


def parse_num(value, field, required, limit, places=1, low=0):
    """A number from JSON, or from a string that may use a decimal comma ("12,5"), between low
    and limit. Kept to `places` decimals; blank means 0 unless required."""
    if is_blank(value):
        if required:
            raise ApiError(400, f"{field} is required")
        return 0
    if isinstance(value, str):
        try:
            value = float(value.strip().replace(",", "."))
        except ValueError:
            raise ApiError(400, f"{field} must be a number") from None
    if not is_number(value):
        raise ApiError(400, f"{field} must be a number")
    if not low <= value <= limit:
        raise ApiError(400, f"{field} must be between {low} and {limit}")
    return round(float(value), places)


def clean_text(value):
    """One line of text: NFC, whitespace runs (line breaks too) as one space, no other control
    or format characters, and no halves of a character (surrogates), which can't be stored."""
    value = " ".join(unicodedata.normalize("NFC", value).split())
    return "".join(c for c in value if unicodedata.category(c) not in ("Cc", "Cf", "Cs"))


def parse_name(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ApiError(400, "name must be text")
    return clean_text(value)[:NAME_MAX]


def utc_stamp(moment):
    return moment.astimezone(dt.timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


def now_stamp():
    return utc_stamp(dt.datetime.now(dt.timezone.utc))


def parse_created(value):
    if value is None:
        return now_stamp()
    try:
        if not isinstance(value, str) or len(value) > 40:
            raise ValueError
        moment = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if moment.tzinfo is None:
            raise ValueError
        return utc_stamp(moment)
    except (ValueError, OverflowError):  # OverflowError: before the year 1 in UTC
        raise ApiError(400, "created_at must be an ISO timestamp with a time zone") from None


def parse_limit(value, default, most):
    if not value:
        return default
    try:
        return max(1, min(most, int(value)))
    except ValueError:
        raise ApiError(400, "limit must be a whole number") from None


def parse_amount(body):
    """(amount, unit), or (None, None) when no amount was given."""
    if is_blank(body.get("amount")):
        return None, None
    amount = parse_num(body["amount"], "amount", True, AMOUNT_LIMIT, places=2)
    if amount <= 0:
        raise ApiError(400, "amount must be above 0")
    unit = body.get("unit") or "g"
    if not isinstance(unit, str) or unit not in UNITS:
        raise ApiError(400, f"unit must be one of {', '.join(UNITS)}")
    return amount, unit


def per_text(unit):
    return f"per 100 {unit}" if UNITS[unit] == 100 else f"per {unit}"


def entry_values(body):
    """amount, unit, basis and the whole-portion kcal/protein/fat/carbs of an entry body."""
    amount, unit = parse_amount(body)
    per = body.get("per")
    if per is not None:
        if not isinstance(per, dict):
            raise ApiError(400, "per must be an object")
        if amount is None:
            raise ApiError(400, "per values need an amount")
        limits = PER100_LIMITS if UNITS[unit] == 100 else LIMITS
        per = {
            k: parse_num(per.get(k), f"{k} {per_text(unit)}", k == "kcal", limits[k])
            for k in NUTRIENTS
        }
        totals = {k: v * amount / UNITS[unit] for k, v in per.items()}  # unrounded on purpose
        for k, v in totals.items():
            if v > LIMITS[k]:
                raise ApiError(400, f"{k} for {amount:g} {unit} would be over {LIMITS[k]}")
        basis = "per"
    else:
        basis = body.get("basis") or "total"
        if basis not in BASES:
            raise ApiError(400, "basis must be total or per")
        if basis == "per" and amount is None:
            raise ApiError(400, "basis per needs an amount")
        totals = {k: parse_num(body.get(k), k, k == "kcal", LIMITS[k]) for k in NUTRIENTS}
        if basis == "per":
            # An entry POSTed back as returned (undo): keep its unrounded totals, so its
            # per values come back exactly.
            totals = {
                k: float(body[k]) if isinstance(body.get(k), (int, float)) else v
                for k, v in totals.items()
            }
    return {"amount": amount, "unit": unit, "basis": basis, **totals}


def check_digit_ok(code):
    """The GS1 check digit of an EAN-13, UPC-A or GTIN-14 (weights 3, 1, ... from the right)."""
    digits = [int(c) for c in code]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits[:-1])))
    return (10 - total % 10) % 10 == digits[-1]


def parse_barcode(value):
    """Digits of an EAN-8, UPC-A, EAN-13 or GTIN-14. A 12-digit UPC-A gets the leading 0 of its
    EAN-13 form, so a product matches however it was scanned or typed. 8-digit codes skip the
    check-digit test: UPC-E computes it differently."""
    code = re.sub(r"[\s-]", "", value or "")
    if not re.fullmatch(r"\d{8}|\d{12,14}", code):
        raise ApiError(400, "a barcode has 8, 12, 13 or 14 digits")
    if len(code) > 8 and not check_digit_ok(code):
        raise ApiError(400, "that barcode's last digit doesn't fit; check the number")
    return "0" + code if len(code) == 12 else code


def parse_portions(value):
    """{count unit: g or ml in one}; blank or 0 weights are dropped."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ApiError(400, "portions must be an object")
    out = {}
    for unit, weight in value.items():
        if unit not in COUNT_UNITS:
            raise ApiError(400, f"portions are for {', '.join(COUNT_UNITS)}")
        weight = parse_num(weight, f"weight of 1 {unit}", False, PORTION_LIMIT)
        if weight > 0:
            out[unit] = weight
    return out


def food_values(body):
    """A product's values from a PUT body: name, brand, unit (g/ml), per-100 values, portions."""
    name = parse_name(body.get("name"))
    if not name:
        raise ApiError(400, "name is required")
    unit = body.get("unit") or "g"
    if unit not in ("g", "ml"):
        raise ApiError(400, "unit must be g or ml")
    per = body.get("per")
    if not isinstance(per, dict):
        raise ApiError(400, "per must be an object with the values per 100 g or ml")
    return {
        "name": name,
        "brand": parse_name(body.get("brand")),
        "unit": unit,
        **{
            k: parse_num(per.get(k), f"{k} per 100 {unit}", k == "kcal", PER100_LIMITS[k])
            for k in NUTRIENTS
        },
        "portions": parse_portions(body.get("portions")),
    }


def entry_fields(body, partial):
    """Columns to write. PATCH may send day and/or name alone; any value field means all."""
    out = {}
    if not partial or "day" in body:
        out["day"] = parse_day(body.get("day"))
    if not partial or "name" in body:
        out["name"] = parse_name(body.get("name"))
    if not partial or any(k in body for k in VALUE_KEYS):
        out.update(entry_values(body))
    return out


def entry_out(row):
    entry = dict(row)
    amount = entry.get("amount")
    ref = UNITS.get(entry.get("unit"), 100)
    entry["per"] = (
        {k: round(entry[k] * ref / amount, 1) for k in NUTRIENTS} if amount else None
    )
    return entry


# --- queries ----------------------------------------------------------------------------


def totals(rows):
    return {k: round(sum(r[k] for r in rows), 1) for k in NUTRIENTS}


def load_goals(conn):
    return [
        dict(r)
        for r in conn.execute(
            "SELECT effective_from, kcal, protein, fat, carbs, weight FROM goals "
            "ORDER BY effective_from"
        )
    ]


def goal_for(goals, day):
    if not goals:
        return None
    i = bisect.bisect_right([g["effective_from"] for g in goals], day)
    return goals[max(i - 1, 0)]


def day_view(conn, day):
    entries = [
        entry_out(r)
        for r in conn.execute(
            f"SELECT {ENTRY_COLS} FROM entries WHERE day = ? ORDER BY created_at, id", (day,)
        )
    ]
    weight = conn.execute("SELECT day, kg FROM weights WHERE day = ?", (day,)).fetchone()
    before = conn.execute(
        "SELECT day, kg FROM weights WHERE day < ? ORDER BY day DESC LIMIT 1", (day,)
    ).fetchone()
    return {
        "day": day,
        "entries": entries,
        "totals": totals(entries),
        "goal": goal_for(load_goals(conn), day),
        "weight": dict(weight) if weight else None,
        "weight_before": dict(before) if before else None,
    }


def create_entry(conn, body):
    fields = entry_fields(body, partial=False)
    fields["created_at"] = parse_created(body.get("created_at"))
    cols = ", ".join(fields)
    marks = ", ".join("?" * len(fields))
    rows = conn.execute(
        f"INSERT INTO entries ({cols}) VALUES ({marks}) RETURNING {ENTRY_COLS}",
        list(fields.values()),
    ).fetchall()
    return entry_out(rows[0])


def update_entry(conn, entry_id, body):
    fields = entry_fields(body, partial=True)
    if not fields:
        raise ApiError(400, "nothing to change")
    sets = ", ".join(f"{k} = ?" for k in fields)
    rows = conn.execute(
        f"UPDATE entries SET {sets} WHERE id = ? RETURNING {ENTRY_COLS}",
        [*fields.values(), entry_id],
    ).fetchall()
    return entry_out(rows[0]) if rows else None


def delete_entry(conn, entry_id):
    rows = conn.execute(
        f"DELETE FROM entries WHERE id = ? RETURNING {ENTRY_COLS}", (entry_id,)
    ).fetchall()
    return entry_out(rows[0]) if rows else None


def copy_entries(conn, body):
    """Copies of entries (from any days) logged on body["day"]: same name, amount, unit, basis
    and numbers, in the order they were logged, after whatever the day already has. All or
    nothing."""
    day = parse_day(body.get("day"))
    ids = body.get("ids")
    if (
        not isinstance(ids, list) or not 0 < len(ids) <= COPY_MAX
        or not all(type(i) is int and 0 < i < 2**53 for i in ids)
    ):
        raise ApiError(400, f"ids must be a list of 1 to {COPY_MAX} entry ids")
    if len(set(ids)) != len(ids):
        raise ApiError(400, "ids must not repeat")
    conn.execute("BEGIN IMMEDIATE")
    try:
        found = conn.execute(
            f"SELECT {ENTRY_COLS} FROM entries WHERE id IN ({', '.join('?' * len(ids))}) "
            "ORDER BY created_at, id",
            ids,
        ).fetchall()
        if len(found) != len(ids):
            missing = sorted(set(ids) - {r["id"] for r in found})
            raise ApiError(404, f"no such entry: {missing[0]}")
        start = dt.datetime.now(dt.timezone.utc)
        copies = []
        for i, r in enumerate(found):
            row = conn.execute(
                "INSERT INTO entries (day, name, kcal, protein, fat, carbs, amount, unit, basis, "
                f"created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING {ENTRY_COLS}",
                (day, r["name"], *(r[k] for k in NUTRIENTS), r["amount"], r["unit"], r["basis"],
                 utc_stamp(start + dt.timedelta(milliseconds=i))),  # keeps their order
            ).fetchone()
            copies.append(entry_out(row))
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
    return {"entries": copies}


def match_tier(key, words):
    """None unless every word is in key; else 0 if key starts with the first word, 1 if a later
    word in key does, 2 if it's only inside a word."""
    if not all(w in key for w in words):
        return None
    pos = key.find(words[0])
    return 0 if pos == 0 else 1 if not key[pos - 1].isalnum() else 2


def foods(conn, query):
    """Earlier entries grouped by folded name, each with the values, amount and basis of its
    most recent entry.

    Empty query: most recently logged first. Otherwise every query word must appear in the
    name; names that start with the first word come first, then ones where a later word starts
    with it, then the rest, each tier ordered by how often and then how recently it was logged.
    """
    groups = {}
    for r in conn.execute(
        f"SELECT {ENTRY_COLS} FROM entries WHERE name <> '' ORDER BY created_at DESC, id DESC"
    ):
        key = fold(r["name"])
        group = groups.get(key)
        if group is None:
            groups[key] = group = entry_out(r)
            for k in ("id", "day"):
                del group[k]
            group.update(uses=0, last_used=group.pop("created_at"), _key=key)
        group["uses"] += 1
    items = list(groups.values())  # already most-recent first

    words = fold(query).split()
    if words:
        ranked = [(match_tier(i["_key"], words), i) for i in items]
        ranked = [(t, i) for t, i in ranked if t is not None]
        ranked.sort(key=lambda ti: (ti[0], -ti[1]["uses"]))  # stable: recency breaks ties
        items = [i for _, i in ranked]
    for item in items:
        del item["_key"]
    return items


def food_params(food):
    """name, brand, folded, unit, kcal, protein, fat, carbs, portions: a foods row's values."""
    return (
        food["name"], food["brand"], fold(f"{food['name']} {food['brand']}"), food["unit"],
        *(food[k] for k in NUTRIENTS), json.dumps(food["portions"], sort_keys=True),
    )


def food_out(row):
    food = {k: row[k] for k in ("id", "source", "barcode", "name", "brand", "unit")}
    food["per"] = {k: row[k] for k in NUTRIENTS}
    food["portions"] = json.loads(row["portions"] or "{}")
    return food


def add_weights(conn, logged):
    """Give foods logged before the weights of a piece, cup, ... that the food database has under
    the same name (or None), so the form can change their unit."""
    names = [f["name"] for f in logged]
    known = {}
    for r in conn.execute(
        "SELECT name, unit, portions FROM foods WHERE portions <> '{}' AND name IN "
        f"({','.join('?' * len(names))}) ORDER BY source = 'mine', source = 'off'", names
    ):  # yours last, so they win
        known[r["name"]] = {"unit": r["unit"], "portions": json.loads(r["portions"])}
    for f in logged:
        f["weights"] = known.get(f["name"])
    return logged


# How the search reads USDA's names. They go from the general to the particular, with commas
# ("Egg, whole, raw, fresh"), and some start with a group, not the food ("Fish, salmon, pink, raw").
GROUP = re.compile(r"(?:alcoholic beverages?|beverages|candies|cereals|crustaceans|fast foods|fish|"
                   r"mollusks|nuts|pork, cured|seeds|snacks|spices), ")
PLAIN = frozenset(  # words of the plain foods; the last line only holds a name together
    "raw whole plain regular cooked baked boiled roasted grilled broiled brewed prepared drained "
    "ground sliced granulated salted salt fluid water tap table ripe mature seeds meat flesh skin "
    "broilers broiler fryers boneless skinless enriched unenriched all types varieties commercial "
    "commercially a and as by for from in of or the to with without".split())
SPECIAL = re.compile(  # another form of the food, a stand-in for it, or only a part of it
    r"\b(?:alaska native|apache|breaded|by-products|candied|canned(?! or bottled)|concentrate|"
    r"condensed|decaffeinated|dehydrated|diet|dried|dry,? mix|entree|fast foods?|flavor(?:ed)?|"
    r"frozen|giblets|hopi|hydrogenated|imitation|imported|industrial|instant|meatless|navajo|"
    r"northern plains indians|pickled|powder(?:ed)?|reduced-calorie|restaurant|separable fat|"
    r"skin only|smoked|sprouted|substitutes?|toasted)\b|, skin\b")
BRAND = re.compile("[A-Z]{3}")  # USDA writes them in capitals: "SUBWAY, tuna sub on white bread"
NOTE = re.compile(  # says nothing about which food it is
    r" \((?:approximately|includes|may contain)[^)]*\)|, year round average", re.I)
NAME_WORD = re.compile(r"[^\W\d][\w-]*")
ASKED = "\0"  # stands for the words searched for while a name is ranked


# Everyday words that USDA doesn't use, or not for the plain food -> its word.
OTHER_NAMES = {
    "aubergine": "eggplant", "beetroot": "beet", "courgette": "zucchini", "ketchup": "catsup",
    "mince": "ground", "minced": "ground", "oatmeal": "oats", "porridge": "oats", "prawn": "shrimp",
    "spaghetti": "pasta", "wholemeal": "whole-wheat", "yoghurt": "yogurt",
}


def query_forms(word):
    """What finds a word typed into the search: its forms, and those of its other name."""
    forms = word_forms(word)
    for name, usda in OTHER_NAMES.items():
        if name in forms or len(word) > 3 and name.startswith(word):
            forms |= word_forms(usda)
    return forms


def word_forms(word):
    """A word with its simple plural or singular: egg eggs, potato potatoes, berry berries."""
    forms = {word, word + "s", word + "es"}
    if re.search("[^aeiou]y$", word):
        forms.add(word[:-1] + "ies")
    if len(word) > 3 and re.search("[^s]s$", word):
        forms.add(word[:-1])
        if word.endswith("es"):
            forms.add(word[:-2])
        if word.endswith("ies"):
            forms.add(word[:-3] + "y")
    return forms


def db_foods(conn, query, limit, skip):
    """Foods from the database with every query word in their name or brand; a word also finds
    its plural or singular, and some their other name (prawns: shrimp). Names in skip (already in the logged-before list) are left out.
    They are ordered by

    - fit: 0 = the words as a whole (Egg), 1 = they start a word (Eggplant), 2 = inside one
    - role: what the words are in the name, see name_role()
    - your saved and scanned products before USDA foods
    - how plain the food is, see plain_first()
    """
    words = list(dict.fromkeys(fold(query).split()))[:12]  # each one costs time; no name needs more
    if sum(map(len, words)) < 2:
        return []
    tests, where, args = [], [], []
    for word in words:
        forms = query_forms(word)
        tests.append((word, rf"(?<!\w)(?:{'|'.join(map(re.escape, forms))})(?!\w)",
                      rf"(?<!\w){re.escape(word)}\w*"))
        likes = [f for f in forms if not any(g in f for g in forms - {f})]  # these find the others
        where.append(f"({' OR '.join(['folded LIKE ? ESCAPE ?'] * len(likes))})")
        for f in likes:
            args += ["%" + re.sub(r"([\\%_])", r"\\\1", f) + "%", "\\"]
    asked = re.compile("|".join(p for _, whole, start in tests for p in (whole, start)))
    tests = [(word, re.compile(whole), re.compile(start)) for word, whole, start in tests]
    fits = [], [], []
    for r in conn.execute(
        f"SELECT {FOOD_COLS}, folded FROM foods WHERE {' AND '.join(where)}", args
    ):
        folded, fit = r["folded"], 0
        for word, whole, start in tests:
            if not whole.search(folded):
                if word not in folded:
                    break
                fit = max(fit, 1 if start.search(folded) else 2)
        else:
            fits[fit].append(r)
    best = []
    for rows in fits:
        groups = {}  # (role, False for yours or True for USDA's) -> [(name with ASKED, row)]
        for r in rows if len(best) < limit else ():
            usda = r["source"] == "usda"
            name = asked.sub(ASKED, NOTE.sub("", r["folded"] if usda else fold(r["name"])).strip())
            role = name_role(name)
            if not usda and (name.startswith(ASKED) or name.endswith(ASKED)):
                role = 0  # "Greek yogurt" is a yogurt
            groups.setdefault((role, usda), []).append((name, r))
        for role, usda in sorted(groups):
            if len(best) < limit:
                found = groups[role, usda]
                found = plain_first(found) if usda else sorted(
                    (r for _, r in found), key=lambda r: (len(r["name"]), r["name"]))
                best += [r for r in found if not skip or fold(r["name"]) not in skip]
    return [food_out(r) for r in best[:limit]]


def name_parts(name):
    """The parts of a USDA name between its commas, without the group in front."""
    if group := GROUP.match(name):
        name = name[group.end():]
    return name.replace(";", ",").split(",")


@functools.lru_cache(4096)  # the same few parts are in most names
def is_plain(part):
    return PLAIN.issuperset(NAME_WORD.findall(part))


def name_role(name):
    """What the words searched for (ASKED) are in a name: 0 = the food (Egg, whole), 1 = a kind of
    it (Cheese, cheddar; Wheat flour), 2 = a detail (Bread, reduced-calorie, wheat), 3 = part of
    what it's called (Egg rolls), 4 = only mentioned (Fast foods, biscuit, with egg)."""
    for i, part in enumerate(name_parts(name)):
        if ASKED in part:
            if is_plain(part):
                return min(i, 2)
            if i == 0:
                return 1 if part.endswith(ASKED) else 3
    return 4


def plain_first(found):
    """The USDA foods among found [(name, row)] with the same fit and role, plainest first:

    - fewer SPECIAL words and brands
    - with nothing or a PLAIN word after the food (Egg, whole). After five of these the other
      kinds join in, one of each in turn (Cheese, cottage; Cheese, mozzarella), so that a kind
      with many foods can't fill the list
    - what most names have in that place: USDA lists what people eat most in most detail
    - the shorter name
    """
    ranked, count = [], {}
    for name, r in found:
        parts = name_parts(name)
        food = next((i for i, part in enumerate(parts) if ASKED in part), 0)
        path, so_far = [], ""  # what follows the food: None for a plain part, else the name so far
        for i, part in enumerate(parts):
            so_far += "," + part
            if i > food or i == food and not is_plain(part):  # "Wheat flour" is a kind too
                count[so_far] = count.get(so_far, 0) + 1
                path.append(None if is_plain(part) else so_far)
        special = len(SPECIAL.findall(name)) + bool(BRAND.search(NOTE.sub("", r["name"])))
        ranked.append((special, path, len(name), name, r))
    def order(x):
        return x[0], [-count[p] if p else -len(found) - 1 for p in x[1]], x[2], x[3]
    ranked.sort(key=order)
    turns = {}
    for n, (special, path, *_, r) in enumerate(ranked):
        kind = path[0] if path else None
        turn = turns.get(kind, 5 if kind else 0)
        turns[kind] = turn + 1
        ranked[n] = (special, turn, n, r)
    return [r for *_, r in sorted(ranked, key=lambda x: x[:3])]


def find_barcode(conn, code):
    row = conn.execute(f"SELECT {FOOD_COLS} FROM foods WHERE barcode = ?", (code,)).fetchone()
    return food_out(row) if row else None


def lookup_barcode(conn, code):
    """The saved product for a barcode, or what Open Food Facts knows, saved when it has values."""
    food = find_barcode(conn, code)
    if food:
        return {"barcode": code, "food": food, "hint": None, "offline": False}
    found, hint, offline = off_product(code)
    if found:
        conn.execute(
            "INSERT INTO foods (source, barcode, name, brand, folded, unit, kcal, protein, fat, "
            "carbs, portions, updated_at) VALUES ('off', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (barcode) DO NOTHING",
            (code, *food_params(found), now_stamp()),
        )
        food = find_barcode(conn, code)
    return {"barcode": code, "food": food, "hint": hint, "offline": offline}


def save_product(conn, code, body):
    food = food_values(body)
    row = conn.execute(
        "INSERT INTO foods (source, barcode, name, brand, folded, unit, kcal, protein, fat, carbs, "
        "portions, updated_at) VALUES ('mine', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (barcode) DO UPDATE SET source = 'mine', name = excluded.name, "
        "brand = excluded.brand, folded = excluded.folded, unit = excluded.unit, "
        "kcal = excluded.kcal, protein = excluded.protein, fat = excluded.fat, "
        "carbs = excluded.carbs, portions = excluded.portions, updated_at = excluded.updated_at "
        f"RETURNING {FOOD_COLS}",
        (code, *food_params(food), now_stamp()),
    ).fetchone()
    return food_out(row)


def history(conn, before, limit):
    sql = (
        "SELECT day, count(*) AS entries, sum(kcal) AS kcal, sum(protein) AS protein, "
        "sum(fat) AS fat, sum(carbs) AS carbs FROM entries"
    )
    args = []
    if before:
        sql += " WHERE day < ?"
        args.append(before)
    sql += " GROUP BY day ORDER BY day DESC LIMIT ?"
    args.append(limit + 1)
    rows = conn.execute(sql, args).fetchall()
    goals = load_goals(conn)
    days = [
        {
            "day": r["day"], "entries": r["entries"],
            **{k: round(r[k], 1) for k in NUTRIENTS},
            "goal": goal_for(goals, r["day"]),
        }
        for r in rows[:limit]
    ]
    return {"days": days, "more": len(rows) > limit}


def week_start(day):
    """The Monday of a YYYY-MM-DD's week."""
    d = dt.date.fromisoformat(day)
    return (d - dt.timedelta(days=d.weekday())).isoformat()


def weeks(conn, today, before, limit):
    """Weeks (Monday to Sunday) that have entries or a weigh-in, newest first. Each has:
    start, end; days: per-day totals, entries, goal and weight (kg or null), newest first;
    avg: mean kcal/protein/fat/carbs of its finished days, or null; logged: how many days that
    is; goal: the mean goal of those days, or null; weight: {avg, n, change} over its weigh-ins
    (change = kg since the previous week with weigh-ins, or null), or null. Those two keep three
    decimals: rounded to 0.1 kg here, they could be off by 0.2 when the page shows them in lb.

    A finished day has entries and is before today (the phone's date, when given): today is
    still going, and days with nothing logged aren't counted as 0 kcal."""
    days = {}
    for r in conn.execute(
        "SELECT day, count(*) AS entries, sum(kcal) AS kcal, sum(protein) AS protein, "
        "sum(fat) AS fat, sum(carbs) AS carbs FROM entries GROUP BY day"
    ):
        days[r["day"]] = {
            "day": r["day"], "entries": r["entries"], **{k: round(r[k], 1) for k in NUTRIENTS},
        }
    kgs = dict(conn.execute("SELECT day, kg FROM weights").fetchall())
    for day in kgs.keys() - days.keys():
        days[day] = {"day": day, "entries": 0, **{k: 0.0 for k in NUTRIENTS}}
    goals = load_goals(conn)
    grouped = {}
    for d in days.values():
        d["goal"] = goal_for(goals, d["day"])
        d["weight"] = kgs.get(d["day"])
        grouped.setdefault(week_start(d["day"]), []).append(d)

    starts = sorted(grouped, reverse=True)
    weight_avg = {}  # every week's, so a page's oldest week still gets its change
    for s in starts:
        week_kgs = [d["weight"] for d in grouped[s] if d["weight"] is not None]
        if week_kgs:
            weight_avg[s] = (sum(week_kgs) / len(week_kgs), len(week_kgs))
    older = sorted(weight_avg)

    def mean(items, key):
        return round(sum(i[key] for i in items) / len(items), 1)

    shown = [s for s in starts if not before or s < before]
    out = []
    for s in shown[:limit]:
        week_days = sorted(grouped[s], key=lambda d: d["day"], reverse=True)
        done = [d for d in week_days if d["entries"] and (not today or d["day"] < today)]
        with_goal = [d["goal"] for d in done if d["goal"]]
        weight = None
        if s in weight_avg:
            avg, n = weight_avg[s]
            i = older.index(s)
            change = round(avg - weight_avg[older[i - 1]][0], 3) if i else None
            weight = {"avg": round(avg, 3), "n": n, "change": change}
        out.append({
            "start": s,
            "end": (dt.date.fromisoformat(s) + dt.timedelta(days=6)).isoformat(),
            "days": week_days,
            "logged": len(done),
            "avg": {k: mean(done, k) for k in NUTRIENTS} if done else None,
            "goal": {k: mean(with_goal, k) for k in NUTRIENTS} if with_goal else None,
            "weight": weight,
        })
    return {"weeks": out, "more": len(shown) > limit}


def parse_kg(value, field):
    """A body weight. Two decimals, so that one typed in lb comes back the same: 180.4 lb is
    81.83 kg, and 81.8 kg would be 180.3 lb."""
    return parse_num(value, field, True, WEIGHT_MAX, places=2, low=WEIGHT_MIN)


def set_weight(conn, day, body):
    kg = parse_kg(body.get("kg"), "weight")
    row = conn.execute(
        "INSERT INTO weights (day, kg, updated_at) VALUES (?, ?, ?) ON CONFLICT (day) "
        "DO UPDATE SET kg = excluded.kg, updated_at = excluded.updated_at RETURNING day, kg",
        (day, kg, now_stamp()),
    ).fetchone()
    return dict(row)


def weights_between(conn, start, end):
    rows = conn.execute(
        "SELECT day, kg FROM weights WHERE day >= ? AND day <= ? ORDER BY day",
        (start or "0000-00-00", end or "9999-99-99"),
    )
    return [dict(r) for r in rows]


def csv_name(name):
    """A name as a CSV cell. Spreadsheets run a cell that starts with one of these as a formula, and
    a name can come from Open Food Facts, which anyone can edit. The ' in front makes it text."""
    return "'" + name if name.startswith(("=", "+", "-", "@")) else name


def export_csv(conn, start, end):
    """The entries from start to end, both days included, oldest first, as CSV text."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(EXPORT_COLS)
    for row in conn.execute(
        f"SELECT {', '.join(EXPORT_COLS)} FROM entries WHERE day >= ? AND day <= ? "
        "ORDER BY day, created_at, id",
        (start, end),
    ):
        # Per values have one decimal and amounts two, so five hold a total per 100 g exactly. The
        # rest is float noise: 15.884099999999998 for 15.8841.
        cells = {**row, "name": csv_name(row["name"]), **{k: round(row[k], 5) for k in NUTRIENTS}}
        writer.writerow([cells[c] for c in EXPORT_COLS])
    return out.getvalue()


def set_goal(conn, body):
    start = parse_day(body.get("from"), "from")
    goal = {
        "kcal": round(parse_num(body.get("kcal"), "kcal", True, LIMITS["kcal"])),
        **{m: parse_num(body.get(m), m, False, LIMITS[m]) for m in MACROS},
    }
    if goal["kcal"] < 1:
        raise ApiError(400, "kcal goal must be above 0")
    weight = body.get("weight")
    goal["weight"] = None if is_blank(weight) else parse_kg(weight, "goal weight")
    conn.execute(
        "INSERT INTO goals (effective_from, kcal, protein, fat, carbs, weight) "
        "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (effective_from) DO UPDATE SET "
        "kcal = excluded.kcal, protein = excluded.protein, fat = excluded.fat, "
        "carbs = excluded.carbs, weight = excluded.weight",
        (start, goal["kcal"], goal["protein"], goal["fat"], goal["carbs"], goal["weight"]),
    )
    return {"effective_from": start, **goal}


def load_units(conn):
    row = conn.execute("SELECT value FROM settings WHERE key = 'units'").fetchone()
    return row["value"] if row else UNIT_SYSTEMS[0]


def set_units(conn, body):
    units = body.get("units")
    if units not in UNIT_SYSTEMS:
        raise ApiError(400, f"units must be {' or '.join(UNIT_SYSTEMS)}")
    conn.execute("INSERT OR REPLACE INTO settings VALUES ('units', ?)", (units,))
    return {"units": units}


# --- Open Food Facts --------------------------------------------------------------------


def off_number(value):
    """A finite number from OFF's JSON, which has both numbers and numeric strings."""
    if isinstance(value, str):
        try:
            value = float(value.strip().replace(",", "."))
        except ValueError:
            return None
    return float(value) if is_number(value) else None


def off_product(code):
    """Ask Open Food Facts about a barcode. Returns (food, hint, offline), never raises:
    food = foods-row values when OFF has the product with sane kcal per 100 g/ml, else None;
    hint = {name, brand} when OFF has a name or brand; offline = OFF didn't answer properly
    (a 404 just means OFF doesn't know the product)."""
    # product_name is in the product's own main language; product_name_xx in language xx, when
    # someone typed it in. The fixed order puts OFF_LANG first and any name before none.
    names = dict.fromkeys((
        f"product_name_{OFF_LANG}", "product_name", "product_name_en",
        f"generic_name_{OFF_LANG}", "generic_name",
    ))
    request = urllib.request.Request(
        f"{OFF_URL.format(code=code)}?lc={OFF_LANG}&fields={','.join((*names, *OFF_FIELDS))}",
        headers={"User-Agent": OFF_AGENT, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=OFF_TIMEOUT) as r:
            data = json.loads(r.read(4_000_000))
    except urllib.error.HTTPError as e:
        return None, None, e.code != 404
    except (OSError, ValueError, RecursionError, http.client.HTTPException):
        return None, None, True  # no connection, timeout, not JSON, not HTTP
    product = data.get("product") if isinstance(data, dict) else None
    if not isinstance(product, dict):
        return None, None, False

    def text(key):
        value = product.get(key)
        return parse_name(value) if isinstance(value, str) else ""

    name = next(filter(None, map(text, names)), "")
    brand = text("brands").split(",")[0].strip()
    hint = {"name": name, "brand": brand} if name or brand else None

    n = product.get("nutriments")
    n = n if isinstance(n, dict) else {}
    kcal = off_number(n.get("energy-kcal_100g"))
    if kcal is None:  # some products only have kJ ("energy" is kJ too)
        kj = off_number(n.get("energy-kj_100g"))
        kj = kj if kj is not None else off_number(n.get("energy_100g"))
        kcal = None if kj is None else kj / 4.184
    per = {
        "kcal": kcal,
        "protein": off_number(n.get("proteins_100g")),
        "fat": off_number(n.get("fat_100g")),
        "carbs": off_number(n.get("carbohydrates_100g")),
    }
    if kcal is None or any(
        v is not None and not 0 <= v <= PER100_LIMITS[k] for k, v in per.items()
    ):
        return None, hint, False
    size = f"{text('product_quantity_unit')} {text('quantity')}"
    serving = off_number(product.get("serving_quantity"))
    food = {
        "name": name or brand or f"Barcode {code}",
        "brand": brand if brand != name else "",
        "unit": "ml" if re.search(r"(^|[\d\s])(ml|cl|dl|l)\b", size, re.I) else "g",
        **{k: round(v or 0, 1) for k, v in per.items()},
        "portions": (
            {"serving": round(serving, 1)} if serving and 0 < serving <= PORTION_LIMIT else {}
        ),
    }
    return food, hint, False


# --- photos -----------------------------------------------------------------------------


def short_text(value, most=300):
    return clean_text(value)[:most] if isinstance(value, str) else ""


def details_text(value, most=DETAILS_MAX):
    """What the user wrote about a meal: its lines joined with "; " ("2 eggs; fried in butter")."""
    if not isinstance(value, str):
        return ""
    return "; ".join(filter(None, map(clean_text, value.splitlines())))[:most]


def photos_local():
    return bool(local_vision.URL and not VISION_URL)


def photos_on():
    return bool(VISION_URL or local_vision.URL or vision.KEY)


def photo(body):
    """Have a photo read and check what comes back: numbers within the usual limits, meal totals
    that add up. Raises ApiError when the photo couldn't be read at all."""
    if not photos_on():
        raise ApiError(503, "photo reading isn't set up; it needs ANTHROPIC_API_KEY or LOCAL_VISION_URL "
                       "on the kcal server")
    kind = body.get("kind")
    if kind not in ("label", "meal"):
        raise ApiError(400, "kind must be label or meal")
    image = body.get("image")
    if not isinstance(image, str) or not image:
        raise ApiError(400, "image is required")
    hint = short_text(body.get("hint"), 200)
    details = details_text(body.get("details")) if kind == "meal" else ""
    ask = ask_service if VISION_URL else local_vision.ask if photos_local() else vision.ask
    try:
        answer = ask(kind, image, hint, details)
    except vision.VisionError as e:
        raise ApiError(e.code, f"couldn't read the photo: {e}") from None
    if not isinstance(answer, dict):
        answer = {}
    if kind == "meal":
        return photo_meal(answer)
    label = photo_label(answer)
    if photos_local() and label["readable"]:
        label["note"] = f"{label['note']} {local_vision.doubt(label['per'])}".strip()
    return label


def ask_service(kind, image, hint, details):
    """vision.ask, but by the service at VISION_URL."""
    request = urllib.request.Request(
        f"{VISION_URL}/{kind}", method="POST", headers={"Content-Type": "application/json"},
        data=json.dumps({"image": image, "media_type": "image/jpeg",
                         "hint": hint, "details": details}).encode(),
    )
    try:
        with urllib.request.urlopen(request, timeout=VISION_TIMEOUT) as r:
            return json.loads(r.read(1_000_000))
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read(10_000)).get("error")
        except (ValueError, RecursionError, AttributeError, OSError):
            why = None
        code = 400 if e.code in (400, 413) else 504 if e.code == 504 else 502
        raise vision.VisionError(code, why or f"error {e.code}") from None
    except urllib.error.URLError as e:
        if isinstance(e.reason, TimeoutError):
            raise vision.VisionError(504, "it took too long; try again") from None
        raise vision.VisionError(503, "the service at VISION_URL doesn't answer") from None
    except TimeoutError:
        raise vision.VisionError(504, "it took too long; try again") from None
    except (OSError, ValueError, RecursionError, http.client.HTTPException):
        raise vision.VisionError(502, "bad answer from the service at VISION_URL") from None


def photo_label(a):
    unreadable = {"kind": "label", "readable": False}
    per = a.get("per100")
    if not a.get("readable") or not isinstance(per, dict):
        return unreadable
    try:
        per = {k: parse_num(per.get(k), k, k == "kcal", PER100_LIMITS[k]) for k in NUTRIENTS}
    except ApiError:
        return unreadable
    serving = off_number(a.get("serving"))
    unit = str(a.get("unit")).lower()  # some models answer "ML" where the schema says "ml"
    return {
        "kind": "label", "readable": True, "name": short_text(a.get("name"), NAME_MAX),
        "unit": unit if unit in ("g", "ml") else "g", "per": per,
        "serving": round(serving, 1) if serving and 0 < serving <= PORTION_LIMIT else None,
        "note": short_text(a.get("note")),
    }


def photo_meal(a):
    if not a.get("is_food"):
        return {"kind": "meal", "is_food": False}
    items = []
    for item in a.get("items") if isinstance(a.get("items"), list) else []:
        if not isinstance(item, dict) or len(items) == 20:
            continue
        try:
            items.append({
                "name": short_text(item.get("name"), 80) or "?",
                "grams": parse_num(item.get("grams"), "grams", False, PORTION_LIMIT),
                **{k: parse_num(item.get(k), k, False, LIMITS[k]) for k in NUTRIENTS},
            })
        except ApiError:
            continue
    if items:  # the totals are the items' sums, whatever the model added up
        total = {k: round(sum(i[k] for i in items), 1) for k in NUTRIENTS}
    else:
        given = a.get("total") if isinstance(a.get("total"), dict) else {}
        try:
            total = {k: parse_num(given.get(k), k, k == "kcal", LIMITS[k]) for k in NUTRIENTS}
        except ApiError:
            raise ApiError(502, "couldn't read the photo: no usable estimate") from None
    if any(total[k] > LIMITS[k] for k in NUTRIENTS):
        raise ApiError(502, "couldn't read the photo: the estimate is out of range")
    confidence = str(a.get("confidence")).lower()
    return {
        "kind": "meal", "is_food": True, "name": short_text(a.get("name"), NAME_MAX),
        "items": items, "total": total,
        "confidence": confidence if confidence in CONFIDENCE else "low",
        "assumptions": short_text(a.get("assumptions")),
    }


# --- login ------------------------------------------------------------------------------
# There is no list of sessions: the cookie is "<expiry>.<signature>", signed with a key made from
# a random secret in the database and the password. So a restart keeps everyone signed in, and a
# changed password signs everyone out. Signing out only takes the cookie from that browser; a copy
# of it stays good until it expires. Signing out everywhere replaces the secret, which ends them all.


def mac(key, text):
    return hmac.digest(key, text.encode("utf-8", "surrogatepass"), "sha256")


def session_keys(conn):
    """(cookie name, signing key). Browsers share cookies between the ports of a host, so the
    name differs per database: two people's kcals on one machine don't sign each other out."""
    row = conn.execute("SELECT value FROM settings WHERE key = 'session_secret'").fetchone()
    secret = bytes.fromhex(row["value"])
    return f"kcal_{mac(secret, 'cookie name').hex()[:8]}", mac(secret, f"password {PASSWORD}")


def session_cookie(name, value, age, https):
    """https: Secure, under a name of its own. A browser refuses to let http replace a Secure
    cookie, so sharing one name would make signing in at the http address fail."""
    return (f"{'__Host-' if https else ''}{name}={value}; Max-Age={age}; Path=/; HttpOnly; "
            f"SameSite=Lax{'; Secure' if https else ''}")


def signed_in(conn, cookies):
    """Whether a Cookie header holds a session that is ours and hasn't expired."""
    if not PASSWORD:
        return True
    if len(cookies) > COOKIE_MAX:  # going through a megabyte of them takes a second
        return False
    name, key = session_keys(conn)
    for pair in cookies.split(";"):
        cookie, _, token = pair.strip().partition("=")
        m = re.fullmatch(r"([0-9]{1,12})\.([0-9a-f]{64})", token)
        if (cookie in (name, f"__Host-{name}") and m
                and hmac.compare_digest(mac(key, m[1]).hex(), m[2]) and int(m[1]) > time.time()):
            return True
    return False


def login(conn, body, client, https):
    """Check the password -> the Set-Cookie values."""
    if not PASSWORD:
        return []
    given = body.get("password")
    if not isinstance(given, str) or not given:
        raise ApiError(400, "password is required")
    check_password(given, client)
    name, key = session_keys(conn)
    age = SESSION_DAYS * 86400
    expires = str(int(time.time()) + age)
    return [session_cookie(name, f"{expires}.{mac(key, expires).hex()}", age, https)]


def logout(conn, https, everywhere=False):
    """-> the Set-Cookie values that take the cookie from this browser."""
    name, _ = session_keys(conn)
    if everywhere:
        conn.execute("UPDATE settings SET value = ? WHERE key = 'session_secret'",
                     (secrets.token_hex(32),))
    return [session_cookie(name, "", 0, secure) for secure in ((False, True) if https else (False,))]


tries = {}  # Handler.client() (None = everyone) -> when its wrong passwords are all forgotten
tries_lock = threading.Lock()


def check_password(given, client):
    now = time.monotonic()
    with tries_lock:
        for who in [w for w, until in tries.items() if until <= now]:
            del tries[who]
        limits = ((client, TRIES_CLIENT), (None, TRIES_ALL))
        wait = max(tries.get(who, now) - now - (n - 1) * every for who, (n, every) in limits)
        if wait > 0:  # not even looked at, or guessing on would still work
            wait = math.ceil(wait)
            raise ApiError(429, "too many wrong passwords, try again in "
                                f"{wait} second{'' if wait == 1 else 's'}")
        # hashed first: compare_digest gives away the length when the lengths differ
        if hmac.compare_digest(*(hashlib.sha256(p.encode("utf-8", "surrogatepass")).digest()
                                 for p in (given, PASSWORD))):
            return
        for who, (_, every) in limits:
            tries[who] = tries.get(who, now) + every
    raise ApiError(401, "wrong password")


# --- API --------------------------------------------------------------------------------

# What answers without a session
OPEN_CALLS = {("GET", "/api/config"), ("POST", "/api/login"), ("POST", "/api/logout")}


def api(conn, method, path, query, body, session=True):
    """Returns (status, payload) or raises ApiError. session = signed in, or no login needed."""
    def arg(name):
        return query.get(name, [""])[0]

    if path == "/api/config":
        if method == "GET":
            return 200, {"version": VERSION, "repo": REPO_URL, "login": bool(PASSWORD),
                         "signed_in": session, "photos": photos_on(),
                         "photos_local": photos_local(),
                         "units": load_units(conn) if session else None}
    elif path == "/api/settings":
        if method == "PUT":
            return 200, set_units(conn, body)
    elif path in ("/api/login", "/api/logout", "/api/logout/everywhere"):
        pass  # POST: Handler.dispatch does these, as they set the cookie
    elif m := re.fullmatch(r"/api/day/([^/]+)", path):
        if method == "GET":
            return 200, day_view(conn, parse_day(m[1]))
    elif path == "/api/entries":
        if method == "POST":
            return 201, create_entry(conn, body)
    elif path == "/api/entries/copy":
        if method == "POST":
            return 201, copy_entries(conn, body)
    elif m := re.fullmatch(r"/api/entries/(\d{1,15})", path):
        if method in ("PATCH", "DELETE"):
            entry_id = int(m[1])
            entry = (
                update_entry(conn, entry_id, body) if method == "PATCH"
                else delete_entry(conn, entry_id)
            )
            if entry is None:
                raise ApiError(404, "no such entry")
            return 200, entry
    elif path == "/api/foods":
        if method == "GET":
            q = arg("q")[:100]
            limit = parse_limit(arg("limit"), 10, 50)
            logged = foods(conn, q)
            skip = {fold(f["name"]) for f in logged} if q.strip() else set()
            return 200, {"foods": add_weights(conn, logged[:limit]),
                         "db": db_foods(conn, q, limit, skip)}
    elif m := re.fullmatch(r"/api/barcode/([^/]{1,40})", path):
        code = parse_barcode(unquote(m[1]))
        if method == "GET":
            return 200, lookup_barcode(conn, code)
        if method == "PUT":
            return 200, {"food": save_product(conn, code, body)}
    elif path == "/api/photo":
        if method == "POST":
            return 200, photo(body)
    elif path == "/api/history":
        if method == "GET":
            before = arg("before")
            before = parse_day(before, "before") if before else None
            return 200, history(conn, before, parse_limit(arg("limit"), 30, 366))
    elif path == "/api/weeks":
        if method == "GET":
            today, before = arg("today"), arg("before")
            return 200, weeks(
                conn, parse_day(today, "today") if today else None,
                parse_day(before, "before") if before else None,
                parse_limit(arg("limit"), 4, 52),
            )
    elif m := re.fullmatch(r"/api/weight/([^/]+)", path):
        day = parse_day(m[1])
        if method == "PUT":
            return 200, {"weight": set_weight(conn, day, body)}
        if method == "DELETE":
            row = conn.execute("DELETE FROM weights WHERE day = ? RETURNING day, kg", (day,))
            gone = row.fetchone()
            if gone is None:
                raise ApiError(404, "no weight on that day")
            return 200, {"weight": dict(gone)}
    elif path == "/api/weights":
        if method == "GET":
            start, end = arg("from"), arg("to")
            return 200, {"weights": weights_between(
                conn, parse_day(start, "from") if start else None,
                parse_day(end, "to") if end else None,
            )}
    elif path == "/api/export.csv":
        if method == "GET":
            start, end = parse_day(arg("from"), "from"), parse_day(arg("to"), "to")
            if start > end:
                raise ApiError(400, "from must be on or before to")
            return 200, export_csv(conn, start, end)  # the one non-JSON answer
    elif path == "/api/goal":
        if method == "GET":
            return 200, {"goal": goal_for(load_goals(conn), parse_day(arg("day")))}
        if method == "PUT":
            return 200, {"goal": set_goal(conn, body)}
    else:
        raise ApiError(404, "no such endpoint")
    raise ApiError(405, "method not allowed")


# --- HTTP -------------------------------------------------------------------------------


def client_ip(address):
    ip = ipaddress.ip_address(address.split("%")[0])
    return ip.ipv4_mapped or ip if ip.version == 6 else ip


def allowed(address):
    ip = client_ip(address)
    return any(ip in net for net in ALLOW)


def one_client(address):
    """What counts as one client: an IPv4 address, or an IPv6 /64, since whoever has one IPv6
    address usually has all of its /64. "" for something that isn't an address."""
    try:
        ip = client_ip(address)
    except ValueError:
        return ""
    return str(ip if ip.version == 4 else ipaddress.ip_network((ip, 64), strict=False))


def host_ok(header):
    host = host_name(header)
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        if HOSTS:
            return host in HOSTS
        return bool(PASSWORD or LOCAL_NAME.fullmatch(host))


def log_text(text):
    """Text from outside for one log line: cut, and without line breaks or control characters."""
    return "".join(c if c.isprintable() else "?" for c in text[:LOG_MAX])


def what_broke(e):
    """An unexpected error in one line, with the place in the code to look at."""
    place = traceback.extract_tb(e.__traceback__)[-1]
    return log_text(f"{type(e).__name__} in {place.name}, {Path(place.filename).name} line "
                    f"{place.lineno}: {e}")


class Incoming(io.RawIOBase):
    """What a client sends, with a deadline and a size for each part of it. A socket's own timeout
    starts over with every byte, so a byte now and then would hold a connection forever."""

    def __init__(self, sock):
        self.sock = sock
        self.expect(IDLE_SECONDS, HEAD_MAX)

    def expect(self, seconds, size):
        self.until, self.room = time.monotonic() + seconds, size

    def readable(self):
        return True

    def readinto(self, buffer):
        left = self.until - time.monotonic()
        if left <= 0:
            raise TimeoutError("too slow")
        if self.room <= 0:
            raise http.client.HTTPException(f"more than {HEAD_MAX // 1024} KB")
        self.sock.settimeout(left)
        try:
            n = self.sock.recv_into(buffer, min(len(buffer), self.room))
        finally:
            self.sock.settimeout(Handler.timeout)  # sending has the same socket
        self.room -= n
        return n


class Lines(io.BufferedReader):
    """Reads lines, and refuses a CR that isn't part of the line's end. Python's header parser takes
    one for a line break, so it could end the headers early and hide the rest of them, such as a
    Content-Length or X-Forwarded-For that a proxy sees."""

    def readline(self, size=-1):
        line = super().readline(size)
        if b"\r" in line.removesuffix(b"\r\n"):
            raise http.client.HTTPException("a stray CR")
        return line


class Handler(BaseHTTPRequestHandler):
    server_version = "kcal/1"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 30  # for sending an answer; Incoming has the ones for reading
    # What send_error answers with; it escapes the text. People see this one when kcal refuses them.
    error_message_format = (
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>kcal</title>'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        '<body style="font:16px/1.5 system-ui,sans-serif;max-width:34em;margin:2em auto;'
        'padding:0 16px;overflow-wrap:anywhere"><h1>%(message)s</h1><p>%(explain)s</p>'
    )

    def setup(self):
        super().setup()
        self.incoming = Incoming(self.connection)
        self.rfile = Lines(self.incoming)

    def handle(self):
        if allowed(self.client_address[0]):
            return super().handle()
        # Not looked at, only waited for: a browser shows an answer once it has sent its request.
        self.command, self.request_version, self.requestline = "GET", "HTTP/1.1", "(not read)"
        self.incoming.expect(OUTSIDE_SECONDS, HEAD_MAX)
        if self.rfile.peek(1):
            self.send_error(403, explain=(
                f"kcal doesn't answer {client_ip(self.client_address[0])}, as that address isn't in "
                "an allowed network. "
                + ("" if PASSWORD else "If that is an address on the internet, set KCAL_PASSWORD "
                   "first: without a password, whoever gets in can read and change the log. ")
                + "To let it in, add the address or its range to the ALLOW_NETS setting. It replaces "
                "the built-in list, so also give it 127.0.0.1 and the ranges you still need. "
                + HOW_TO_SET
            ))

    def handle_one_request(self):
        self.unread = 0  # bytes of the request's body
        self.server.busy(self.connection, False)
        self.incoming.expect(IDLE_SECONDS, HEAD_MAX)
        try:
            self.rfile.peek(1)  # waits for the next request, which can take its time to start
        except TimeoutError:
            self.close_connection = True
            return
        self.incoming.expect(HEAD_SECONDS, HEAD_MAX)
        super().handle_one_request()
        if self.unread:
            # It would be taken for the next request, which on a reverse proxy's shared connection
            # could run with the owner's cookie.
            self.close_connection = True

    def parse_request(self):
        if not super().parse_request():
            return False
        lengths = self.headers.get_all("Content-Length", ["0"])
        if (self.headers.defects or len(lengths) > 1
                or not re.fullmatch(r"[0-9]{1,15}", lengths[0].strip())):
            # Unclear where the body ends. defects: Python stops at a header line it can't read and
            # leaves out the rest, a Content-Length or X-Forwarded-For among them.
            self.send_error(400)
            return False
        self.unread = int(lengths[0])
        if "Transfer-Encoding" in self.headers:
            self.send_error(411)  # bodies are read by Content-Length
            return False
        if refusal := self.refusal():
            self.send_error(403, explain=refusal)
            return False
        return True

    def refusal(self):
        """Why kcal won't answer this request, as text for a person, or None. Handler.handle has
        checked the address that connected."""
        if not PASSWORD:
            # Behind a proxy the address that connected is the proxy's. Everything in X-Forwarded-For
            # has to be allowed: which entry is the client's depends on how many proxies there are,
            # and made-up entries can only get a request refused.
            seen = self.headers.get_all("X-Forwarded-For", [])
            for address in map(host_name, ",".join(seen).split(",") if seen else []):
                with contextlib.suppress(ValueError):
                    if allowed(address):
                        continue
                return (
                    f'kcal has no password, and a proxy says this request comes from "'
                    f'{clean_text(address)[:50]}", which isn\'t in an allowed network. Set '
                    "KCAL_PASSWORD first: with a password, kcal answers everyone your "
                    "proxy lets through. If the address belongs to your home network, you can add "
                    "it or its range to the ALLOW_NETS setting instead, along with 127.0.0.1 and the "
                    f"ranges you still need. {HOW_TO_SET}"
                )
            if "Tailscale-Funnel-Request" in self.headers:
                return ("kcal has no password, and this request comes from the internet, through "
                        f"Tailscale Funnel. Set KCAL_PASSWORD first. {HOW_TO_SET}")
        if not host_ok(self.headers.get("Host")):
            name = clean_text(host_name(self.headers.get("Host")))[:253]
            return (
                f'kcal doesn\'t answer to the name "{name}". '
                + ("" if PASSWORD else "If the name can be reached from the internet, set "
                   "KCAL_PASSWORD first. ")
                + "If this is your server, add the name to the ALLOW_HOSTS setting: "
                f"ALLOW_HOSTS={name} (put commas between several names). {HOW_TO_SET}"
            )
        return None

    def log_message(self, format, *args):
        super().log_message("%s", log_text(format % args))

    def log_error(self, format, *args):
        # "code ...": log_request has a line for it. A timeout is an idle keep-alive connection
        # (tailscale serve keeps some open) or a slow one: not an error.
        if not format.startswith(("code ", "Request timed out")):
            super().log_error(format, *args)

    def log_request(self, code="-", size="-"):
        if self.command in ("GET", "HEAD") and isinstance(code, int) and code < 400:
            return  # page loads and reads: not worth a line each
        self.log_message("%d %s", code, self.requestline)  # the status first, as long lines are cut

    def do_GET(self):
        self.dispatch()

    do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_GET

    def dispatch(self):
        try:
            self.answer()
        except (ConnectionError, TimeoutError):
            raise  # the client went away or was too slow; there's nobody to answer
        except Exception as e:  # a bug. The page gets an answer, and the log one line
            self.log_message("%s", what_broke(e))
            self.close_connection = True
            self.send_json({"error": "something broke in kcal; its log says what"}, 500)

    def answer(self):
        url = urlsplit(self.path)
        if not url.path.startswith("/api/"):
            if self.command not in ("GET", "HEAD"):
                return self.send_error(405)
            if url.path == "/healthz":
                return self.healthz()
            return self.static(url.path)
        if self.command == "HEAD":
            return self.send_error(405)
        call = (self.command, url.path)
        cookies = []
        try:
            limit = PHOTO_MAX_BODY if url.path == "/api/photo" else MAX_BODY
            conn = connect()
            try:
                session = signed_in(conn, "; ".join(self.headers.get_all("Cookie", [])))
                if PASSWORD and session:
                    self.server.busy(self.connection, True)  # from here, so an upload isn't cut off
                if not session and call not in OPEN_CALLS:
                    self.drop_body(limit)
                    raise ApiError(401, "sign in first")
                if (self.command == "GET" and url.path.startswith("/api/barcode/")
                        and "X-Kcal" not in self.headers):
                    # The one GET that does something: it asks Open Food Facts and saves the answer.
                    # Another website could make your browser send it with an <img>, but not with a
                    # header of its own (see read_json).
                    raise ApiError(403, "the X-Kcal header is missing; reload the page and try again")
                body = self.read_json(limit) if self.command in ("POST", "PUT", "PATCH") else None
                if session:
                    # Not for someone who hasn't signed in: enough of them, never reading their
                    # answers, would keep everyone else out.
                    self.server.busy(self.connection, True)
                https = self.headers.get("X-Forwarded-Proto", "").split(",")[0].strip() == "https"
                if call == ("POST", "/api/login"):
                    cookies = login(conn, body, self.client(), https)
                    status, payload = 200, {"signed_in": True}
                elif call in (("POST", "/api/logout"), ("POST", "/api/logout/everywhere")):
                    cookies = logout(conn, https, everywhere=url.path.endswith("/everywhere"))
                    status, payload = 200, {"signed_in": not PASSWORD}
                else:
                    status, payload = api(
                        conn, self.command, url.path, parse_qs(url.query), body, session)
            finally:
                conn.close()
        except ApiError as e:
            return self.send_json({"error": str(e)}, e.code)
        except sqlite3.Error as e:
            self.log_message("database error: %s", e)
            return self.send_json({"error": "database error"}, 500)
        if isinstance(payload, str):  # /api/export.csv: a CSV download, not JSON
            return self.send_csv(payload, status)
        self.send_json(payload, status, cookies)

    def client(self):
        """Who is signing in, for counting wrong passwords: the address, and behind a reverse
        proxy the one it saw, which it adds to the end of X-Forwarded-For."""
        seen = self.headers.get_all("X-Forwarded-For", [""])[-1].split(",")[-1]
        return one_client(self.client_address[0]), one_client(host_name(seen))

    def drop_body(self, limit):
        """Read past a refused body, so a phone still sending a photo gets the 401 and not a
        broken connection."""
        if self.unread > limit:
            return
        self.incoming.expect(BODY_SECONDS, self.unread)
        while self.unread and (chunk := self.rfile.read(min(self.unread, 65536))):
            self.unread -= len(chunk)

    def read_json(self, limit=MAX_BODY):
        if self.unread > limit:
            raise ApiError(413, "request too large")
        self.incoming.expect(BODY_SECONDS, self.unread)
        raw = self.rfile.read(self.unread)
        self.unread = 0
        # Requiring a JSON content type means a cross-site page needs a CORS preflight, which
        # this server never grants, so other sites can't write here through your browser.
        ctype = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise ApiError(415, "send application/json")
        try:
            body = json.loads(raw or b"null")
        except (ValueError, RecursionError):  # RecursionError: thousands of brackets in a row
            raise ApiError(400, "invalid JSON") from None
        if not isinstance(body, dict):
            raise ApiError(400, "expected a JSON object")
        return body

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def send_json(self, obj, code=200, cookies=()):
        body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for cookie in cookies:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def send_csv(self, body, code=200):
        data = body.encode("utf-8-sig")  # without the mark in front, Excel garbles accents
        self.send_response(code)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", 'attachment; filename="kcal-export.csv"')
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def healthz(self):
        try:
            conn = connect()
            try:
                conn.execute("SELECT count(*) FROM entries").fetchone()
            finally:
                conn.close()
            body, code = b"ok\n", 200
        except sqlite3.Error as e:
            body, code = f"database error: {e}\n".encode(), 503
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def static(self, path):
        name = "index.html" if path == "/" else path[1:]
        file = STATIC / name
        if not STATIC_NAME.fullmatch(name) or not file.is_file():
            return self.send_error(404)
        st = file.stat()
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        common = [
            ("ETag", etag),
            ("Cache-Control", "no-cache"),  # always revalidate, so edits show up at once
            ("Referrer-Policy", "no-referrer"),
        ]
        if file.suffix == ".html":
            common.append(("Content-Security-Policy", CSP))
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            for k, v in common:
                self.send_header(k, v)
            self.end_headers()
            return
        data = file.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", TYPES.get(file.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        for k, v in common:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)


class Server(ThreadingHTTPServer):
    """A thread per connection, with a limit on how many there are. When it's reached, a new one
    takes the place of one that is idle or still sending: the oldest from the client with the most
    connections. So someone who opens hundreds mostly loses their own, and whoever comes next still
    gets in. A signed-in request that is being worked on, such as a photo Claude is reading, stays.
    (Without a password, everyone counts as signed in.)"""

    address_family = socket.AF_INET6  # dual-stack: Tailscale's DNS hands out IPv6 addresses too
    request_queue_size = 64
    daemon_threads = True

    def __init__(self, *args):
        self.open = {}  # socket -> its client, outside (not in ALLOW_NETS), busy; oldest first
        self.open_lock = threading.Lock()
        # For each thread, as Linux usually has it. Alpine's 1 MB is too little for Python's JSON
        # parser: a request with thousands of brackets in a row crashed all of kcal there.
        threading.stack_size(8 * 1024 * 1024)
        super().__init__(*args)

    def process_request(self, request, client_address):
        new = types.SimpleNamespace(client=one_client(client_address[0]), busy=False,
                                    outside=not allowed(client_address[0]))
        with self.open_lock:
            others = {s: c for s, c in self.open.items() if c.outside == new.outside}
            full = len(others) >= (OUTSIDE_MAX if new.outside else OPEN_MAX)
            idle = [s for s, c in others.items() if not c.busy]
            if full and idle:
                count = collections.Counter(c.client for c in others.values())
                victim = max(idle, key=lambda s: count[others[s].client])  # the first of the largest
                del self.open[victim]
                with contextlib.suppress(OSError):
                    victim.shutdown(socket.SHUT_RDWR)  # wakes its thread, which closes it
            if not full or idle:
                self.open[request] = new
        if request in self.open:
            super().process_request(request, client_address)
        else:
            self.shutdown_request(request)  # everyone else is being worked on

    def busy(self, request, busy):
        """Mark a connection as being worked on or not, unless it has just lost its place."""
        with self.open_lock:
            if request not in self.open:
                raise ConnectionAbortedError
            self.open[request].busy = busy

    def shutdown_request(self, request):
        with self.open_lock:
            self.open.pop(request, None)
        super().shutdown_request(request)

    def handle_error(self, request, client_address):
        e = sys.exc_info()[1]
        if not isinstance(e, (ConnectionError, TimeoutError)):  # those: the client is gone
            print(f"{client_address[0]} {what_broke(e)}", file=sys.stderr, flush=True)

    def server_bind(self):
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        # Skip HTTPServer.server_bind's reverse lookup of "::".
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "kcal", self.server_address[1]


class Server4(Server):
    address_family = socket.AF_INET  # BIND is an IPv4 address, e.g. 127.0.0.1


def make_server():
    """The HTTP server on BIND and PORT. The default "::" takes IPv4 clients too, but needs a
    kernel with IPv6; where that's switched off, listen on every IPv4 address instead."""
    try:
        v4 = ipaddress.ip_address(BIND).version == 4
        return (Server4 if v4 else Server)((BIND, PORT), Handler)
    except OSError as e:
        if BIND != "::" or e.errno not in (errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL):
            raise
        return Server4(("0.0.0.0", PORT), Handler)


def data_problem():
    """Why the database can't be written and what to do about it, in one sentence, or None. The
    usual reason: Docker made the mounted folder, so it belongs to root."""
    folder = Path(DB_PATH).absolute().parent
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return (f"can't create the data folder {folder} ({e.strerror}): set DB_PATH to a file in a "
                "folder you can write to")
    for path in (folder, *(Path(DB_PATH + end) for end in ("", "-wal", "-shm"))):
        need = os.W_OK | (os.X_OK if path == folder else os.R_OK)
        if not path.exists() or os.access(path, need):
            continue
        st, me = path.stat(), f"{os.getuid()}:{os.getgid()}"
        if st.st_uid == os.getuid():
            return f"can't write to {path}: make it writable, and check it isn't mounted read-only"
        return (f"can't write to {path}, because it belongs to user {st.st_uid}:{st.st_gid} and kcal "
                f"runs as {me}: run \"sudo chown -R {me}\" on the data folder (with Docker, the "
                f"host folder mounted at {folder}), or set \"user:\" in docker-compose.yml to its "
                "owner")
    return None


def main():
    if sqlite3.sqlite_version_info < (3, 35):  # RETURNING
        sys.exit(f"kcal: needs SQLite 3.35 or newer, and this Python has {sqlite3.sqlite_version}: "
                 "use a newer Python, or the Docker image.")
    if PASSWORD == PASSWORD_EXAMPLE:
        sys.exit(f"kcal: replace {PASSWORD_EXAMPLE!r} in KCAL_PASSWORD with a password of your own "
                 "(with Docker: in the file .env, then docker compose up -d).")
    if problem := (photos_local() and local_vision.problem()) or data_problem():
        sys.exit(f"kcal: {problem}.")
    init_db()
    load_usda()
    # PID 1 in a container ignores SIGTERM by default; exit promptly on `docker stop`.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    server = make_server()
    print(
        f"kcal: {DB_PATH} on {server.server_address[0]} port {PORT}; "
        f"allowed nets: {', '.join(map(str, ALLOW))}; "
        f"host names: {', '.join(sorted(HOSTS)) or ('any' if PASSWORD else 'local ones')}",
        flush=True,
    )
    if photos_local():
        print(f"kcal: photos are read by {local_vision.MODEL} at {local_vision.URL}. Models differ a "
              "lot in how well they read, so test it on photos whose numbers you know.", flush=True)
    if not PASSWORD:
        print("kcal: no password is set, so anyone who can reach this port can read and change the "
              "log. Set KCAL_PASSWORD to ask for one.", flush=True)
    elif len(PASSWORD) < PASSWORD_SHORT:
        print(f"kcal: KCAL_PASSWORD is shorter than {PASSWORD_SHORT} characters. If kcal can be "
              "reached from the internet, someone can guess that; use a long random one.", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
