from collections import Counter
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db

router = APIRouter(prefix="/api/reports", tags=["reports"])


@router.get("/summary", response_model=schemas.ReportSummary)
def summary(hours: int = 24, db: Session = Depends(get_db)):
    since = datetime.utcnow() - timedelta(hours=hours)
    incidents = db.query(models.Incident).filter(models.Incident.created_at >= since).all()
    events = db.query(models.Event).filter(models.Event.timestamp >= since).all()

    by_priority = Counter(i.priority for i in incidents)
    by_event_type = Counter(e.event_type.value for e in events)
    avg_risk = round(sum(i.risk_score for i in incidents) / len(incidents), 1) if incidents else 0.0

    camera_counts = Counter(e.camera_id for e in events)
    busiest_camera_id = camera_counts.most_common(1)[0][0] if camera_counts else None
    busiest_camera = None
    if busiest_camera_id:
        cam = db.query(models.Camera).get(busiest_camera_id)
        busiest_camera = cam.name if cam else busiest_camera_id

    return schemas.ReportSummary(
        range_hours=hours,
        total_incidents=len(incidents),
        by_priority=dict(by_priority),
        by_event_type=dict(by_event_type),
        avg_risk_score=avg_risk,
        busiest_camera=busiest_camera,
    )


@router.get("/timeline")
def timeline(hours: int = 24, bucket_minutes: int = 30, db: Session = Depends(get_db)):
    """Incident volume bucketed over time, for the dashboard trend chart."""
    since = datetime.utcnow() - timedelta(hours=hours)
    incidents = (
        db.query(models.Incident)
        .filter(models.Incident.created_at >= since)
        .order_by(models.Incident.created_at.asc())
        .all()
    )
    buckets: dict = {}
    for inc in incidents:
        bucket_ts = inc.created_at.replace(
            minute=(inc.created_at.minute // bucket_minutes) * bucket_minutes, second=0, microsecond=0
        )
        key = bucket_ts.isoformat()
        buckets.setdefault(key, {"timestamp": key, "count": 0, "avg_risk": 0.0, "_scores": []})
        buckets[key]["count"] += 1
        buckets[key]["_scores"].append(inc.risk_score)

    out = []
    for b in buckets.values():
        b["avg_risk"] = round(sum(b["_scores"]) / len(b["_scores"]), 1)
        del b["_scores"]
        out.append(b)
    return sorted(out, key=lambda b: b["timestamp"])
