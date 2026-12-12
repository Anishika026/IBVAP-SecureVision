from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db

router = APIRouter(prefix="/api/events", tags=["events"])


@router.get("", response_model=List[schemas.EventOut])
def list_events(
    camera_id: Optional[str] = None,
    event_type: Optional[str] = None,
    hours: int = 24,
    limit: int = 500,
    db: Session = Depends(get_db),
):
    since = datetime.utcnow() - timedelta(hours=hours)
    q = db.query(models.Event).filter(models.Event.timestamp >= since)
    if camera_id:
        q = q.filter(models.Event.camera_id == camera_id)
    if event_type:
        q = q.filter(models.Event.event_type == event_type)
    return q.order_by(models.Event.timestamp.desc()).limit(limit).all()


@router.get("/detections", response_model=List[schemas.DetectionOut])
def list_detections(
    camera_id: Optional[str] = None,
    minutes: int = 5,
    limit: int = 300,
    db: Session = Depends(get_db),
):
    """Recent raw detections - useful for live feed overlays / debugging."""
    since = datetime.utcnow() - timedelta(minutes=minutes)
    q = db.query(models.Detection).filter(models.Detection.timestamp >= since)
    if camera_id:
        q = q.filter(models.Detection.camera_id == camera_id)
    return q.order_by(models.Detection.timestamp.desc()).limit(limit).all()
