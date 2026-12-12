"""
IBVAP - SecureVision backend entrypoint.

Pipeline wiring:
  Existing IP-CCTV Camera -> Video Ingestion -> AI Video Analytics
  -> Situational Analytics -> Event Intelligence Engine -> Command & Response

Run:
    uvicorn app.main:app --reload --port 8000

Modes (env var IBVAP_MODE):
  simulate (default) - runs simulation.py so the full pipeline is
                        demonstrable with no camera hardware or GPU.
  live               - runs analytics_real.py against real RTSP feeds
                        (requires requirements-live.txt + trained weights).
"""
import asyncio
import logging
import os

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from . import models, simulation
from .alerts import ws_manager, send_email, send_sms
from .database import SessionLocal, init_db
from .intelligence import EventIntelligenceEngine
from .routers import cameras, incidents, events, reports
from .situational import SituationalAnalyzer

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ibvap.main")

IBVAP_MODE = os.getenv("IBVAP_MODE", "simulate")
TICK_SECONDS = float(os.getenv("IBVAP_TICK_SECONDS", "2.0"))

app = FastAPI(
    title="IBVAP - SecureVision",
    description="AI-based intelligent video analytics platform for border surveillance "
                "using existing CCTV infrastructure.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten in production
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(cameras.router)
app.include_router(incidents.router)
app.include_router(events.router)
app.include_router(reports.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "mode": IBVAP_MODE}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws_manager.connect(ws)
    try:
        while True:
            # Dashboard doesn't need to send anything; keep the connection alive.
            await ws.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(ws)


async def _pipeline_tick():
    """One full pass: ingest/analyze one tick for every camera, run
    situational analytics, correlate + score via the intelligence engine,
    and broadcast anything new to connected dashboards."""
    db = SessionLocal()
    try:
        cameras_list = db.query(models.Camera).all()
        analyzer = SituationalAnalyzer(db)
        engine = EventIntelligenceEngine(db)

        for camera in cameras_list:
            if IBVAP_MODE == "live":
                # See analytics_real.py: replace with real RTSP frame grab +
                # VideoAnalyticsPipeline.process_frame(db, camera, frame).
                logger.warning("IBVAP_MODE=live requires analytics_real wiring; "
                                "falling back to simulation for camera %s", camera.name)
            new_detections = simulation.tick(db, camera)

            all_new_events = []
            for det in new_detections:
                all_new_events.extend(analyzer.analyze(det))
            db.commit()

            if all_new_events:
                incident = engine.process_new_events(all_new_events)
                await ws_manager.broadcast({
                    "type": "events",
                    "camera_id": camera.id,
                    "events": [
                        {"id": e.id, "event_type": e.event_type.value, "description": e.description,
                         "severity": e.severity, "camera_id": e.camera_id, "timestamp": str(e.timestamp)}
                        for e in all_new_events
                    ],
                })
                if incident:
                    await ws_manager.broadcast({
                        "type": "incident",
                        "incident": {
                            "id": incident.id, "title": incident.title,
                            "risk_score": incident.risk_score, "priority": incident.priority,
                            "status": incident.status.value if hasattr(incident.status, "value") else incident.status,
                            "summary": incident.summary, "camera_ids": incident.camera_ids,
                            "latitude": incident.latitude, "longitude": incident.longitude,
                            "created_at": str(incident.created_at),
                        },
                    })
                    if incident.priority in ("high", "critical"):
                        send_email(f"[{incident.priority.upper()}] {incident.title}", incident.summary)
                        send_sms(f"{incident.priority.upper()}: {incident.title}")
    except Exception:
        logger.exception("Pipeline tick failed")
    finally:
        db.close()


async def _pipeline_loop():
    while True:
        await _pipeline_tick()
        await asyncio.sleep(TICK_SECONDS)


@app.on_event("startup")
async def on_startup():
    init_db()
    # Seed demo cameras/zones automatically if the DB is empty.
    from . import seed_demo_data
    seed_demo_data.seed()
    asyncio.create_task(_pipeline_loop())
    logger.info("IBVAP - SecureVision pipeline started (mode=%s, tick=%ss)", IBVAP_MODE, TICK_SECONDS)
