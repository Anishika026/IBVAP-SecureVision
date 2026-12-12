from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db

router = APIRouter(prefix="/api/incidents", tags=["incidents"])


@router.get("", response_model=List[schemas.IncidentOut])
def list_incidents(
    status: Optional[str] = None,
    priority: Optional[str] = None,
    limit: int = 100,
    db: Session = Depends(get_db),
):
    q = db.query(models.Incident)
    if status:
        q = q.filter(models.Incident.status == status)
    if priority:
        q = q.filter(models.Incident.priority == priority)
    return q.order_by(models.Incident.created_at.desc()).limit(limit).all()


@router.get("/{incident_id}", response_model=schemas.IncidentOut)
def get_incident(incident_id: str, db: Session = Depends(get_db)):
    inc = db.query(models.Incident).get(incident_id)
    if not inc:
        raise HTTPException(404, "Incident not found")
    return inc


@router.get("/{incident_id}/events", response_model=List[schemas.EventOut])
def get_incident_events(incident_id: str, db: Session = Depends(get_db)):
    """Event replay: the ordered sequence of correlated events behind an incident."""
    return (
        db.query(models.Event)
        .filter(models.Event.incident_id == incident_id)
        .order_by(models.Event.timestamp.asc())
        .all()
    )


@router.patch("/{incident_id}/status", response_model=schemas.IncidentOut)
def update_status(incident_id: str, body: schemas.IncidentStatusUpdate, db: Session = Depends(get_db)):
    inc = db.query(models.Incident).get(incident_id)
    if not inc:
        raise HTTPException(404, "Incident not found")
    valid = {s.value for s in models.IncidentStatus}
    if body.status not in valid:
        raise HTTPException(400, f"status must be one of {valid}")
    inc.status = body.status
    db.commit()
    db.refresh(inc)
    return inc
