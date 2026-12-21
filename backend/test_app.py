import os
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone

import pytest

TMP = tempfile.mkdtemp()
os.environ["SNOW_DB"] = os.path.join(TMP, "test.db")
os.environ["SNOW_PHOTOS"] = os.path.join(TMP, "photos")

import app as snow  # noqa: E402
import seed  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sample_photos import make_photo  # noqa: E402

client = TestClient(snow.app)
SITE = seed.SITES[0]


@pytest.fixture(autouse=True)
def fresh():
    seed.seed(storm_hours_ago=7, second_push_sites=0)
    yield


def do_visit(lat=SITE[2], lng=SITE[3], services=("Plowed lot", "Salted lot"), salt=400):
    v = client.post("/api/visits/checkin", json={"site_id": 1, "driver": "Test", "lat": lat, "lng": lng}).json()
    for kind in ("before", "after"):
        r = client.post(f"/api/visits/{v['id']}/photo/{kind}",
                        files={"file": (f"{kind}.png", make_photo("x", kind, 3), "image/png")})
        assert r.status_code == 200
    r = client.post(f"/api/visits/{v['id']}/complete",
                    json={"services": list(services), "salt_lb": salt, "conditions": "Snowing", "temp_f": 25})
    return v, r


def test_seed_chain_is_valid():
    assert client.get("/api/verify").json() == {"ok": True, "records": 5, "head": client.get("/api/verify").json()["head"]}


def test_checkin_on_site_and_off_site():
    on = client.post("/api/visits/checkin", json={"site_id": 1, "driver": "A", "lat": SITE[2], "lng": SITE[3]}).json()
    assert on["on_site"] == 1 and on["distance_m"] < 1
    off = client.post("/api/visits/checkin", json={"site_id": 1, "driver": "A", "lat": SITE[2] + 0.01, "lng": SITE[3]}).json()
    assert off["on_site"] == 0 and off["distance_m"] > 1000


def test_full_visit_locks_into_chain_and_notifies():
    v, r = do_visit()
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "completed" and body["seq"] == 6
    assert body["message"]["channel"] == "simulated"
    assert "Maple Court Medical Plaza: lot cleared" in body["message"]["body"]
    assert client.get("/api/verify").json()["records"] == 6


def test_after_photo_required():
    v = client.post("/api/visits/checkin", json={"site_id": 1, "driver": "T", "lat": SITE[2], "lng": SITE[3]}).json()
    r = client.post(f"/api/visits/{v['id']}/complete", json={"services": ["Plowed lot"]})
    assert r.status_code == 400 and "after photo" in r.json()["detail"]


def test_salt_amount_required_when_salting():
    v, r = do_visit(salt=0)
    assert r.status_code == 400 and "salt" in r.json()["detail"]


def test_completed_record_is_locked():
    v, r = do_visit()
    assert client.post(f"/api/visits/{v['id']}/photo/after",
                       files={"file": ("a.png", make_photo("x", "after", 9), "image/png")}).status_code == 409
    assert client.post(f"/api/visits/{v['id']}/complete", json={"services": ["Plowed lot"]}).status_code == 409
    assert client.patch(f"/api/visits/{v['id']}").status_code == 409
    # an addendum is allowed and does not break the chain
    a = client.post(f"/api/visits/{v['id']}/addendum", json={"author": "Office", "text": "Client called, re-salt booked"})
    assert a.status_code == 200 and a.json()["addenda"][0]["author"] == "Office"
    assert client.get("/api/verify").json()["ok"] is True


def test_backfilled_edit_is_detected():
    v, r = do_visit()
    con = sqlite3.connect(os.environ["SNOW_DB"])
    con.execute("UPDATE visits SET completed_at=? WHERE seq=3", ("2020-01-01T00:00:00.000+00:00",))
    con.commit()
    res = client.get("/api/verify").json()
    assert res["ok"] is False and res["broken_at_seq"] == 3


def test_claim_lookup_finds_last_service_before_incident():
    v, r = do_visit()
    done = datetime.fromisoformat(r.json()["completed_at"])
    at = (done + timedelta(minutes=25)).isoformat()
    c = client.get("/api/claim", params={"site_id": 1, "at": at}).json()
    assert c["last_service_before"]["id"] == v["id"]
    assert c["minutes_since_last_service"] == 25
    assert len(c["visits"]) == 2  # last night's push + this one
    assert c["chain"]["ok"] is True


def test_claim_lookup_with_no_service():
    at = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    c = client.get("/api/claim", params={"site_id": 2, "at": at}).json()
    assert c["last_service_before"] is None and c["visits"] == []


def test_unknown_service_rejected():
    v = client.post("/api/visits/checkin", json={"site_id": 1, "driver": "T", "lat": SITE[2], "lng": SITE[3]}).json()
    r = client.post(f"/api/visits/{v['id']}/complete", json={"services": ["Mowed lawn"]})
    assert r.status_code == 400


def test_sites_show_done_today_after_visit():
    do_visit()
    s = client.get("/api/sites").json()[0]
    assert s["last_completed_local"] and s["in_progress"] is None


def test_route_status_follows_current_push():
    seed.seed(storm_hours_ago=7, second_push_sites=2, second_push_hours_ago=1.5)
    s = client.get("/api/sites").json()
    assert [x["done_today"] for x in s] == [True, True, False, False, False]
    assert client.get("/api/verify").json() == {**client.get("/api/verify").json(), "ok": True, "records": 7}
