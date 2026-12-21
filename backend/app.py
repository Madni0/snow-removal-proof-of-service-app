"""Snow removal proof of service app - backend (FastAPI + SQLite).

Drivers check in at each site from the mobile app (GPS is checked against the
site), take before/after photos, log plowing, shovelling and salt, and complete
the visit. The server stamps every step with its own clock and locks the
completed record into a hash chain, so a log cannot be quietly back-filled
after a slip-and-fall claim arrives. A claim lookup returns every visit around
the time of an incident as a printable report.

All sample data is fictional. Messages to property managers are SIMULATED
(stored in an outbox) unless N8N_WEBHOOK_URL is set.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import urllib.request
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("SNOW_DB", BASE / "snow.db"))
PHOTO_DIR = Path(os.environ.get("SNOW_PHOTOS", BASE / "photos"))
LOCAL_TZ = ZoneInfo(os.environ.get("SNOW_TZ", "America/Chicago"))
ON_SITE_RADIUS_M = float(os.environ.get("ON_SITE_RADIUS_M", "150"))
# a site counts as "cleared" on the route if serviced within the current push
PUSH_HOURS = float(os.environ.get("PUSH_HOURS", "4"))
N8N_WEBHOOK_URL = os.environ.get("N8N_WEBHOOK_URL", "")
GENESIS = "0" * 64

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS sites (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  address TEXT NOT NULL,
  lat REAL NOT NULL,
  lng REAL NOT NULL,
  manager_name TEXT,
  manager_contact TEXT,
  route_order INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS visits (
  id TEXT PRIMARY KEY,
  site_id INTEGER NOT NULL REFERENCES sites(id),
  driver TEXT NOT NULL,
  checkin_at TEXT NOT NULL,
  checkin_lat REAL,
  checkin_lng REAL,
  distance_m REAL,
  on_site INTEGER,
  before_photo TEXT,
  before_sha TEXT,
  before_at TEXT,
  after_photo TEXT,
  after_sha TEXT,
  after_at TEXT,
  completed_at TEXT,
  services TEXT,
  salt_lb REAL,
  conditions TEXT,
  temp_f REAL,
  notes TEXT,
  seq INTEGER,
  prev_hash TEXT,
  hash TEXT,
  status TEXT NOT NULL DEFAULT 'in_progress'
);
CREATE TABLE IF NOT EXISTS addenda (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  visit_id TEXT NOT NULL,
  added_at TEXT NOT NULL,
  author TEXT NOT NULL,
  text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  to_name TEXT,
  to_contact TEXT,
  body TEXT NOT NULL,
  visit_id TEXT,
  channel TEXT NOT NULL DEFAULT 'simulated'
);
"""


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def parse_iso(s: str) -> datetime:
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=LOCAL_TZ)
    return dt


def local_hm(s: Optional[str]) -> str:
    if not s:
        return ""
    return parse_iso(s).astimezone(LOCAL_TZ).strftime("%H:%M")


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def init_db() -> None:
    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    with connect() as con:
        con.executescript(SCHEMA)


def haversine_m(lat1, lng1, lat2, lng2) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# ---------- hash chain ----------
HASHED_FIELDS = [
    "id", "site_id", "driver", "checkin_at", "checkin_lat", "checkin_lng",
    "distance_m", "before_sha", "before_at", "after_sha", "after_at",
    "completed_at", "services", "salt_lb", "conditions", "temp_f", "notes", "seq",
]


def record_hash(row: dict, prev_hash: str) -> str:
    payload = {k: row.get(k) for k in HASHED_FIELDS}
    blob = prev_hash + json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def verify_chain(con: sqlite3.Connection) -> dict:
    rows = con.execute(
        "SELECT * FROM visits WHERE status='completed' ORDER BY seq"
    ).fetchall()
    prev = GENESIS
    for r in rows:
        d = dict(r)
        if d["prev_hash"] != prev or record_hash(d, prev) != d["hash"]:
            return {"ok": False, "records": len(rows), "broken_at_seq": d["seq"], "visit_id": d["id"]}
        prev = d["hash"]
    return {"ok": True, "records": len(rows), "head": prev}


# ---------- notifications ----------
def notify(con: sqlite3.Connection, visit: dict, site: dict) -> dict:
    services = ", ".join(json.loads(visit["services"] or "[]")) or "service"
    salt = f", {visit['salt_lb']:.0f} lb salt" if visit.get("salt_lb") else ""
    body = (
        f"{site['name']}: lot cleared at {local_hm(visit['completed_at'])} "
        f"({services}{salt}). Before/after photos and GPS on file. Ref {visit['hash'][:8]}."
    )
    channel = "simulated"
    if N8N_WEBHOOK_URL:
        try:
            req = urllib.request.Request(
                N8N_WEBHOOK_URL,
                data=json.dumps({"event": "visit_completed", "site": site, "visit": visit, "message": body}).encode(),
                headers={"Content-Type": "application/json"},
            )
            urllib.request.urlopen(req, timeout=5)
            channel = "n8n"
        except Exception:
            channel = "simulated (webhook failed)"
    con.execute(
        "INSERT INTO outbox(created_at,to_name,to_contact,body,visit_id,channel) VALUES(?,?,?,?,?,?)",
        (iso(now_utc()), site["manager_name"], site["manager_contact"], body, visit["id"], channel),
    )
    return {"body": body, "channel": channel}


# ---------- API models ----------
class CheckIn(BaseModel):
    site_id: int
    driver: str = Field(min_length=1, max_length=60)
    lat: float
    lng: float


class Complete(BaseModel):
    services: list[str] = Field(default_factory=list)
    salt_lb: float = Field(default=0, ge=0, le=20000)
    conditions: str = ""
    temp_f: Optional[float] = None
    notes: str = ""


class Addendum(BaseModel):
    author: str = Field(min_length=1, max_length=60)
    text: str = Field(min_length=1, max_length=1000)


ALLOWED_SERVICES = {"Plowed lot", "Shovelled walks", "Salted lot", "Salted walks"}

app = FastAPI(title="Snow Removal Proof of Service")
init_db()


def get_site(con, site_id: int) -> dict:
    s = con.execute("SELECT * FROM sites WHERE id=?", (site_id,)).fetchone()
    if not s:
        raise HTTPException(404, "site not found")
    return dict(s)


def get_visit(con, visit_id: str) -> dict:
    v = con.execute("SELECT * FROM visits WHERE id=?", (visit_id,)).fetchone()
    if not v:
        raise HTTPException(404, "visit not found")
    return dict(v)


def visit_view(con, v: dict) -> dict:
    site = get_site(con, v["site_id"])
    out = dict(v)
    out["services"] = json.loads(v["services"] or "[]")
    out["site_name"] = site["name"]
    out["site_address"] = site["address"]
    for k in ("checkin_at", "before_at", "after_at", "completed_at"):
        out[k + "_local"] = local_hm(v.get(k))
    out["before_url"] = f"/photos/{v['before_photo']}" if v.get("before_photo") else None
    out["after_url"] = f"/photos/{v['after_photo']}" if v.get("after_photo") else None
    out["addenda"] = [dict(a) for a in con.execute(
        "SELECT added_at, author, text FROM addenda WHERE visit_id=? ORDER BY id", (v["id"],))]
    return out


@app.get("/api/sites")
def sites():
    push_start = now_utc() - timedelta(hours=PUSH_HOURS)
    with connect() as con:
        out = []
        for s in con.execute("SELECT * FROM sites ORDER BY route_order, id"):
            s = dict(s)
            last = con.execute(
                "SELECT * FROM visits WHERE site_id=? AND status='completed' ORDER BY completed_at DESC LIMIT 1",
                (s["id"],),
            ).fetchone()
            active = con.execute(
                "SELECT id FROM visits WHERE site_id=? AND status='in_progress' ORDER BY checkin_at DESC LIMIT 1",
                (s["id"],),
            ).fetchone()
            s["last_completed_at"] = last["completed_at"] if last else None
            s["last_completed_local"] = local_hm(last["completed_at"]) if last else ""
            s["done_today"] = bool(last and parse_iso(last["completed_at"]) >= push_start)
            s["in_progress"] = active["id"] if active else None
            out.append(s)
        return out


@app.post("/api/visits/checkin")
def checkin(body: CheckIn):
    t0 = time.perf_counter()
    with _lock, connect() as con:
        site = get_site(con, body.site_id)
        dist = haversine_m(body.lat, body.lng, site["lat"], site["lng"])
        vid = uuid.uuid4().hex[:12]
        con.execute(
            "INSERT INTO visits(id,site_id,driver,checkin_at,checkin_lat,checkin_lng,distance_m,on_site) VALUES(?,?,?,?,?,?,?,?)",
            (vid, site["id"], body.driver.strip(), iso(now_utc()), body.lat, body.lng, round(dist, 1),
             int(dist <= ON_SITE_RADIUS_M)),
        )
        v = visit_view(con, get_visit(con, vid))
    v["processing_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    return v


@app.post("/api/visits/{visit_id}/photo/{kind}")
async def photo(visit_id: str, kind: str, file: UploadFile = File(...)):
    if kind not in ("before", "after"):
        raise HTTPException(400, "kind must be before or after")
    data = await file.read()
    if not data:
        raise HTTPException(400, "empty photo")
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(413, "photo too large")
    with _lock, connect() as con:
        v = get_visit(con, visit_id)
        if v["status"] != "in_progress":
            raise HTTPException(409, "visit is locked; add an addendum instead")
        sha = hashlib.sha256(data).hexdigest()
        ext = ".png" if data[:4] == b"\x89PNG" else ".jpg"
        name = f"{visit_id}-{kind}{ext}"
        (PHOTO_DIR / name).write_bytes(data)
        con.execute(
            f"UPDATE visits SET {kind}_photo=?, {kind}_sha=?, {kind}_at=? WHERE id=?",
            (name, sha, iso(now_utc()), visit_id),
        )
        return visit_view(con, get_visit(con, visit_id))


@app.post("/api/visits/{visit_id}/complete")
def complete(visit_id: str, body: Complete):
    t0 = time.perf_counter()
    bad = [s for s in body.services if s not in ALLOWED_SERVICES]
    if bad:
        raise HTTPException(400, f"unknown service: {bad[0]}")
    if not body.services:
        raise HTTPException(400, "pick at least one service")
    with _lock, connect() as con:
        v = get_visit(con, visit_id)
        if v["status"] != "in_progress":
            raise HTTPException(409, "visit already completed and locked")
        if not v["after_photo"]:
            raise HTTPException(400, "an after photo is required before completing")
        if any(s.startswith("Salted") for s in body.services) and body.salt_lb <= 0:
            raise HTTPException(400, "enter the salt amount used")
        head = con.execute(
            "SELECT hash, seq FROM visits WHERE status='completed' ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        prev = head["hash"] if head else GENESIS
        seq = (head["seq"] + 1) if head else 1
        v.update(
            completed_at=iso(now_utc()), services=json.dumps(body.services), salt_lb=body.salt_lb,
            conditions=body.conditions[:60], temp_f=body.temp_f, notes=body.notes[:500], seq=seq,
        )
        h = record_hash(v, prev)
        con.execute(
            "UPDATE visits SET completed_at=?, services=?, salt_lb=?, conditions=?, temp_f=?, notes=?, seq=?, prev_hash=?, hash=?, status='completed' WHERE id=?",
            (v["completed_at"], v["services"], v["salt_lb"], v["conditions"], v["temp_f"], v["notes"], seq, prev, h, visit_id),
        )
        v.update(prev_hash=prev, hash=h, status="completed")
        site = get_site(con, v["site_id"])
        msg = notify(con, v, site)
        out = visit_view(con, v)
    out["message"] = msg
    out["processing_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    return out


@app.patch("/api/visits/{visit_id}")
def edit_visit(visit_id: str):
    with connect() as con:
        v = get_visit(con, visit_id)
    if v["status"] == "completed":
        raise HTTPException(409, "completed records are locked; add an addendum instead")
    raise HTTPException(400, "use the photo and complete endpoints")


@app.post("/api/visits/{visit_id}/addendum")
def addendum(visit_id: str, body: Addendum):
    with _lock, connect() as con:
        get_visit(con, visit_id)
        con.execute(
            "INSERT INTO addenda(visit_id,added_at,author,text) VALUES(?,?,?,?)",
            (visit_id, iso(now_utc()), body.author, body.text),
        )
        return visit_view(con, get_visit(con, visit_id))


@app.get("/api/feed")
def feed(limit: int = 8):
    with connect() as con:
        rows = con.execute(
            "SELECT * FROM visits ORDER BY COALESCE(completed_at, checkin_at) DESC LIMIT ?", (limit,)
        ).fetchall()
        visits = [visit_view(con, dict(r)) for r in rows]
        outbox = [dict(o) for o in con.execute("SELECT * FROM outbox ORDER BY id DESC LIMIT 5")]
        chain = verify_chain(con)
    return {"visits": visits, "outbox": outbox, "chain": chain}


@app.get("/api/verify")
def verify():
    with connect() as con:
        return verify_chain(con)


@app.get("/api/claim")
def claim(site_id: int, at: str, hours_before: float = 24, hours_after: float = 6):
    """Everything on file for a site around the time of a reported incident."""
    t0 = time.perf_counter()
    incident = parse_iso(at)
    lo, hi = incident - timedelta(hours=hours_before), incident + timedelta(hours=hours_after)
    with connect() as con:
        site = get_site(con, site_id)
        rows = con.execute(
            "SELECT * FROM visits WHERE site_id=? AND status='completed' ORDER BY completed_at", (site_id,)
        ).fetchall()
        window = [dict(r) for r in rows if lo <= parse_iso(r["completed_at"]) <= hi]
        before = [v for v in window if parse_iso(v["completed_at"]) <= incident]
        last = before[-1] if before else None
        visits = [visit_view(con, v) for v in window]
        last_view = visit_view(con, last) if last else None
        chain = verify_chain(con)
    summary = {
        "site": site,
        "incident_at": iso(incident),
        "incident_local": incident.astimezone(LOCAL_TZ).strftime("%a %d %b %Y, %H:%M"),
        "timezone": str(LOCAL_TZ),
        "visits": visits,
        "last_service_before": last_view,
        "minutes_since_last_service": round((incident - parse_iso(last["completed_at"])).total_seconds() / 60)
        if last else None,
        "chain": chain,
        "processing_ms": round((time.perf_counter() - t0) * 1000, 2),
    }
    return summary


@app.get("/api/outbox")
def outbox():
    with connect() as con:
        return [dict(o) for o in con.execute("SELECT * FROM outbox ORDER BY id DESC LIMIT 50")]


# ---------- pages ----------
STATIC = BASE / "static"
app.mount("/photos", StaticFiles(directory=PHOTO_DIR), name="photos")


@app.get("/", response_class=HTMLResponse)
@app.get("/dashboard", response_class=HTMLResponse)
def dashboard_page():
    return FileResponse(STATIC / "dashboard.html")


@app.get("/claim", response_class=HTMLResponse)
def claim_page():
    return FileResponse(STATIC / "claim.html")


APP_DIST = BASE.parent / "app" / "dist"
if APP_DIST.exists():
    app.mount("/app", StaticFiles(directory=APP_DIST, html=True), name="app")
