"""Seed fictional demo data: 5 sites on one plow route and last night's visits.

Every name, address and photo here is fictional. Photos are drawn illustrations
labelled SAMPLE, made by sample_photos.py.
"""
import json
import random
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import app as snow
from sample_photos import make_photo

SITES = [
    # name, address, lat, lng, manager, contact
    ("Maple Court Medical Plaza", "1200 Maple Ct (fictional)", 44.97412, -93.26118, "Dana Ruiz (fictional)", "dana@example.com"),
    ("Northfield Library Lot", "45 Library Ln (fictional)", 44.97905, -93.25540, "Owen Park (fictional)", "owen@example.com"),
    ("Birchwood Apartments", "300 Birch Ave (fictional)", 44.98330, -93.24890, "Priya Shah (fictional)", "priya@example.com"),
    ("Lakeside Dental", "88 Shore Dr (fictional)", 44.98710, -93.24310, "Tom Becker (fictional)", "tom@example.com"),
    ("Grandview Retail Center", "900 Grand Blvd (fictional)", 44.99120, -93.23650, "Lena Fox (fictional)", "lena@example.com"),
]


def reset():
    if snow.DB_PATH.exists():
        snow.DB_PATH.unlink()
    if snow.PHOTO_DIR.exists():
        shutil.rmtree(snow.PHOTO_DIR)
    snow.init_db()


def seed(storm_hours_ago: float = 7.0, with_history: bool = True, second_push_sites: int = 2,
         second_push_hours_ago: float = 1.5):
    reset()
    rnd = random.Random(7)
    with snow.connect() as con:
        for i, s in enumerate(SITES):
            con.execute(
                "INSERT INTO sites(name,address,lat,lng,manager_name,manager_contact,route_order) VALUES(?,?,?,?,?,?,?)",
                (*s, i),
            )
        if not with_history:
            return
        # Overnight push on every site, then this morning's push on the first sites of the route.
        prev, seq = snow.GENESIS, 0
        now = datetime.now(timezone.utc)
        passes = [(i, now - timedelta(hours=storm_hours_ago) + timedelta(minutes=34 * i)) for i in range(len(SITES))]
        passes += [(i, now - timedelta(hours=second_push_hours_ago) + timedelta(minutes=31 * i))
                   for i in range(second_push_sites)]
        for i, t_in in passes:
            s = SITES[i]
            site_id = i + 1
            seq += 1
            t_before = t_in + timedelta(minutes=1)
            t_after = t_in + timedelta(minutes=17 + rnd.randint(0, 6))
            t_done = t_after + timedelta(minutes=1)
            vid = uuid.uuid4().hex[:12]
            files = {}
            for kind in ("before", "after"):
                data = make_photo(s[0], kind, seed=seq * 10 + (kind == "after"))
                name = f"{vid}-{kind}.png"
                (snow.PHOTO_DIR / name).write_bytes(data)
                files[kind] = (name, snow.hashlib.sha256(data).hexdigest())
            lat = s[2] + rnd.uniform(-0.0002, 0.0002)
            lng = s[3] + rnd.uniform(-0.0002, 0.0002)
            row = dict(
                id=vid, site_id=site_id, driver="Sam K. (fictional)", checkin_at=snow.iso(t_in),
                checkin_lat=lat, checkin_lng=lng,
                distance_m=round(snow.haversine_m(lat, lng, s[2], s[3]), 1),
                before_sha=files["before"][1], before_at=snow.iso(t_before),
                after_sha=files["after"][1], after_at=snow.iso(t_after),
                completed_at=snow.iso(t_done),
                services=json.dumps(["Plowed lot", "Salted lot"]), salt_lb=float(300 + 50 * i),
                conditions="Snowing", temp_f=24.0, notes="", seq=seq,
            )
            h = snow.record_hash(row, prev)
            con.execute(
                """INSERT INTO visits(id,site_id,driver,checkin_at,checkin_lat,checkin_lng,distance_m,on_site,
                before_photo,before_sha,before_at,after_photo,after_sha,after_at,completed_at,services,salt_lb,
                conditions,temp_f,notes,seq,prev_hash,hash,status)
                VALUES(?,?,?,?,?,?,?,1,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'completed')""",
                (vid, site_id, row["driver"], row["checkin_at"], lat, lng, row["distance_m"],
                 files["before"][0], files["before"][1], row["before_at"],
                 files["after"][0], files["after"][1], row["after_at"], row["completed_at"],
                 row["services"], row["salt_lb"], row["conditions"], row["temp_f"], row["notes"], seq, prev, h),
            )
            prev = h


if __name__ == "__main__":
    seed()
    print("seeded", snow.DB_PATH)
