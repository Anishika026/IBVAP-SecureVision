# IBVAP — SecureVision
### AI-Based Intelligent Video Analytics Platform for Border Surveillance

Upgrades existing IP-CCTV infrastructure into an automated, intelligent
surveillance network — **"Smart Surveillance without Smart Camera
Replacement."**

```
Existing IP-CCTV → Video Ingestion → AI Video Analytics → Situational Analytics
                                                                    │
                                                                    ▼
                                              Event Intelligence Engine (correlation + risk scoring)
                                                                    │
                                                                    ▼
                                                     Command & Response Dashboard
```

## What's in this project

```
ibvap-securevision/
├── backend/
│   ├── app/
│   │   ├── main.py              FastAPI app + pipeline loop + WebSocket
│   │   ├── models.py            Camera, Zone, Detection, Event, Incident, Alert
│   │   ├── schemas.py           Pydantic API schemas
│   │   ├── database.py          SQLite (default) / Postgres via DATABASE_URL
│   │   ├── simulation.py        Simulated AI analytics feed (default mode — no GPU/camera needed)
│   │   ├── analytics_real.py    REAL YOLO + ByteTrack + MediaPipe + PaddleOCR/EasyOCR
│   │   │                        pipeline against live RTSP (IBVAP_MODE=live)
│   │   ├── situational.py       Zone geometry, intrusion, loitering, night-movement,
│   │   │                        suspicious-activity detection
│   │   ├── intelligence.py      Event correlation + 0–100 risk scoring + incident creation
│   │   ├── alerts.py            WebSocket broadcast + email/SMS stubs
│   │   ├── seed_demo_data.py    Seeds 4 demo cameras + zones
│   │   └── routers/             /api/cameras, /api/incidents, /api/events, /api/reports
│   ├── requirements.txt         Runs the whole pipeline in simulate mode
│   ├── requirements-live.txt    Add-on deps for real inference (GPU/Jetson host)
│   └── Dockerfile
├── dashboard/
│   └── index.html               Command-center UI — dark tactical theme, live grid,
│                                 tactical map, alert queue, incident timeline, event log,
│                                 incident detail + event replay modal.
│                                 Opens standalone (self-contained demo simulator) OR
│                                 connects live to the backend automatically if it's running.
└── deploy/
    └── docker-compose.yml       backend + Postgres + Redis + dashboard (nginx)
```

## Quick start (see it running in under a minute)

**Option A — just open the dashboard.** `dashboard/index.html` runs entirely
in the browser with no server: open it directly and it drops into **DEMO
MODE**, running a client-side simulator of the same situational-analytics
and risk-scoring logic as the real backend, so you can see intrusions,
loitering, night-movement correlation, and risk-scored incidents appear
live.

**Option B — run the real backend + dashboard together:**

```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Then open `dashboard/index.html` in a browser (or serve it — e.g.
`python3 -m http.server 8080` from `dashboard/`). It detects the backend
at `http://localhost:8000` automatically and switches from DEMO MODE to
**LIVE LINK**, streaming real detections/events/incidents over the
`/ws` WebSocket.

**Option C — full stack via Docker:**

```bash
cd deploy
docker compose up --build
```
Backend on `:8000`, dashboard on `:8080`, Postgres on `:5432`, Redis on `:6379`.

## Simulate mode vs. live mode

By default (`IBVAP_MODE=simulate`) the pipeline runs `simulation.py`, which
scripts realistic person/vehicle tracks wandering through each camera's
configured zones — occasionally reproducing the exact escalation in the
brief: *person enters restricted zone → loiters → night movement → vehicle
detected nearby → correlated → high-risk incident.* This lets you validate
the whole architecture, the risk-scoring math, and the dashboard without
any camera hardware, GPU, or trained weights.

To run against **real** RTSP feeds:

```bash
export IBVAP_MODE=live
pip install -r requirements-live.txt   # ultralytics/YOLO, opencv, mediapipe, easyocr...
```

Then point `Camera.rtsp_url` rows (see `seed_demo_data.py`) at your actual
IP-CCTV RTSP endpoints, and swap the YOLO weights in
`analytics_real.VideoAnalyticsPipeline(yolo_weights=...)` for your trained
model. `analytics_real.py` implements the full real pipeline — OpenCV/FFmpeg
RTSP ingestion → preprocessing → YOLO detection → ByteTrack tracking →
MediaPipe face detection → YOLO+OCR ANPR — and persists `Detection` rows in
exactly the shape `situational.py` and `intelligence.py` already expect, so
nothing downstream needs to change.

## The Event Intelligence Engine (the "don't alert on everything" layer)

`intelligence.py` never raises an incident off a single detection. It:

1. **Correlates** events in the same camera vicinity within a rolling
   120-second window, keyed by track ID or zone proximity.
2. **Scores risk 0–100** from: summed event severities, a bonus per
   distinct event type in the correlated group (intrusion + loitering +
   night movement compounds), a night-time bonus, a repeat-offender-track
   bonus, and a person+vehicle correlation bonus.
3. Only creates an incident once score ≥ 25, and only escalates
   priority (`low` → `medium` → `high` → `critical`) as the situation
   develops — matching the brief's example almost exactly.
4. Fires email/SMS (stubbed — wire to SES/SMTP or Twilio/SNS in
   `alerts.py`) only for `high`/`critical` incidents, alongside the
   always-on dashboard WebSocket broadcast.

## API reference

| Endpoint | Purpose |
|---|---|
| `GET /api/cameras` | List cameras |
| `GET /api/cameras/{id}/zones` | List a camera's configured zones |
| `POST /api/cameras/zones` | Create a zone (virtual fence / restricted / loitering-watch) |
| `GET /api/incidents?status=&priority=` | List incidents, filterable |
| `GET /api/incidents/{id}` | Incident detail |
| `GET /api/incidents/{id}/events` | Event replay — ordered events behind an incident |
| `PATCH /api/incidents/{id}/status` | Acknowledge / resolve / mark false positive |
| `GET /api/events?camera_id=&event_type=&hours=` | Event log / historical records |
| `GET /api/events/detections` | Recent raw detections (debug/overlay) |
| `GET /api/reports/summary?hours=` | Incident counts by priority/type, avg risk |
| `GET /api/reports/timeline?hours=&bucket_minutes=` | Incident volume over time |
| `WS /ws` | Real-time event/incident stream to dashboards |

## Configuration

| Env var | Default | Meaning |
|---|---|---|
| `IBVAP_MODE` | `simulate` | `simulate` or `live` |
| `DATABASE_URL` | `sqlite:///./ibvap.db` | Postgres in production |
| `IBVAP_TICK_SECONDS` | `2.0` | Pipeline tick interval |
| `IBVAP_EMAIL_ALERTS` / `IBVAP_SMS_ALERTS` | `false` | Enable notification channels |
| `IBVAP_ALERT_EMAIL` | `soc@example.gov` | Alert recipient |

## Tech stack

Python (FastAPI, SQLAlchemy) · OpenCV + FFmpeg ingestion · YOLO/Ultralytics
detection · ByteTrack/DeepSORT tracking · MediaPipe face detection ·
PaddleOCR/EasyOCR ANPR · WebSocket real-time push · PostgreSQL · Redis ·
Docker · vanilla-JS command dashboard (no build step) · designed for
NVIDIA Jetson/GPU edge acceleration.

## Extending it

- **Zones/virtual fences** are just normalized polygons — build an admin
  UI (or POST to `/api/cameras/zones`) to let operators draw them over a
  camera's frame.
- **Interactive map** currently uses a stylized SVG sector overview
  (no external tile dependency). Swap in Leaflet + real GPS coordinates
  in `dashboard/index.html`'s `renderMap()` once cameras have real
  lat/lng.
- **Redis** is wired into `docker-compose.yml` for when you need
  cross-process pub/sub (multiple backend workers) instead of the
  in-process `WebSocketManager`.
