# Snow Removal Proof of Service App (slip-and-fall claim records)

Open-source **snow removal proof of service app** for snow plow and de-icing contractors, landscapers who plow in winter, and property managers in the US, UK and Europe. Drivers check in with GPS, take **before and after photos**, log plowing, shovelling and **salt**, and the record is **locked at the time of service**. When a **slip-and-fall claim** arrives weeks or months later, one lookup shows everything on file for that site around the time of the fall.

React Native (Expo) mobile app + FastAPI backend + n8n workflow. Demo with fictional sites and data.

![Demo](docs/snow-removal-proof-of-service-thumbnail.jpg)

Demo video (26 s, real run): [docs/snow-removal-proof-of-service-demo.mp4](docs/snow-removal-proof-of-service-demo.mp4)

## Who has this problem

- **Snow removal contractors** working through the night: the lot gets plowed at 2 am, but the service log, photo proof and salt amounts are written up later, or never. A Lawn & Landscape survey of 200+ snow contractors found 58% had dealt with slip-and-fall claims.
- **Courts and insurers look at the log.** In one reported Canadian case, the judge gave little weight to a contractor's log book because of how it had been created. Records made at the time of the work are much harder to question.
- **Property managers and landlords** (and in Germany/Austria, owners with Räum- und Streupflicht) need proof that their contractor serviced the lot, at what time, and what was put down.
- Existing tools are paid SaaS; this is a small, self-hostable version you can adapt.

## What it does

1. **GPS check-in**: the phone position is compared with the site (default radius 150 m); off-site check-ins are flagged. Times come from the server clock, not the phone.
2. **Before / after photos**: each photo is stored with its SHA-256 fingerprint and server time.
3. **Work log**: plowed lot, shovelled walks, salted lot/walks, salt amount (lb), conditions and temperature. An after photo is required, and a salt amount is required when salting.
4. **Locked record**: completing a visit seals it into a hash chain (each record includes the hash of the one before). Locked records cannot be edited through the API; corrections go in as dated addenda. `/api/verify` re-checks the whole chain and shows the first record that was changed.
5. **Property manager message**: "Lot cleared at 04:42 (plowed, 300 lb salt). Photos and GPS on file." Simulated in the demo, or sent by n8n (email) when `N8N_WEBHOOK_URL` is set.
6. **Claim lookup** (`/claim`): pick the site and the reported time of the fall; get the last service before it ("serviced 20 min before the reported fall"), every visit in the window with photos, and a print/PDF button.

Office dashboard (`/dashboard`) shows the route live: due, on site now, cleared, plus the latest visit with photos.

## How it works

```
Driver app (Expo)  --check-in / photos / complete-->  FastAPI + SQLite  --webhook-->  n8n  --> email property manager
                                                        |  hash chain, photo SHA-256, server time
Office dashboard  <--polls 1 s--------------------------+
Claim lookup      <--/api/claim?site_id=&at=------------+
```

| Path | What |
|---|---|
| `app/App.js` | React Native driver app (route, check-in, photos, work log, locked screen) |
| `backend/app.py` | API, hash chain, claim lookup, notifications |
| `backend/static/` | office dashboard and claim lookup pages |
| `backend/seed.py`, `backend/sample_photos.py` | fictional sites, visits and illustrated sample photos |
| `backend/test_app.py` | 12 automated tests |
| `n8n/visit-completed-notify.json` | n8n template: email the manager, or alert the office if the check-in was off site |

## Run it

```bash
pip install -r requirements.txt
cd backend && python seed.py && uvicorn app:app --port 8000
# dashboard: http://localhost:8000/dashboard   claim lookup: http://localhost:8000/claim
```

Mobile app:

```bash
cd app && npm install
EXPO_PUBLIC_API_URL=http://<your-computer-ip>:8000 npx expo start      # open in Expo Go on a phone
# or web build served by the backend at /app:
npx expo export -p web --output-dir dist
```

Settings (environment variables): `SNOW_TZ` (default America/Chicago), `ON_SITE_RADIUS_M` (150), `PUSH_HOURS` (4), `N8N_WEBHOOK_URL`.

## Tests

```bash
cd backend && python -m pytest -q     # 12 passed
```

They cover on/off-site check-in, required after photo and salt amount, locked records (409 on edits), addenda, detection of a back-dated change in the chain, the claim lookup, and route status.

## Demo and limits

- The video is a real run recorded with Playwright: phone app (web build) + office dashboard + claim page. Measured in that run: dashboard updated 0.89 s after "Complete", API processing 2.5 ms.
- All sites, people, addresses and photos are **fictional**; photos are drawn illustrations labelled SAMPLE. Messages to property managers are **simulated** in the demo.
- The hash chain shows whether stored records were changed afterwards; it is not a legal opinion. Ask your insurer or lawyer what records they need and how long to keep them.
- Weather is entered by the driver; a weather API could be added.

## Author

Built by **Muhammad Madni**, AI automation, web and mobile app developer.
- Portfolio: https://madniautomates.com
- LinkedIn: https://www.linkedin.com/in/muhammad-madni-215929371/
- GitHub: https://github.com/Madni0

Need a proof-of-service app or field workflow for your crews? Get in touch via the portfolio.

## License

MIT, see [LICENSE](LICENSE).
