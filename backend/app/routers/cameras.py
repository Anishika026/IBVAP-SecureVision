from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db

router = APIRouter(prefix="/api/cameras", tags=["cameras"])


@router.get("", response_model=List[schemas.CameraOut])
def list_cameras(db: Session = Depends(get_db)):
    return db.query(models.Camera).all()


@router.get("/{camera_id}/zones", response_model=List[schemas.ZoneOut])
def list_zones(camera_id: str, db: Session = Depends(get_db)):
    cam = db.query(models.Camera).get(camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")
    return cam.zones


@router.post("/zones", response_model=schemas.ZoneOut)
def create_zone(zone: schemas.ZoneCreate, db: Session = Depends(get_db)):
    cam = db.query(models.Camera).get(zone.camera_id)
    if not cam:
        raise HTTPException(404, "Camera not found")
    z = models.Zone(**zone.model_dump())
    db.add(z)
    db.commit()
    db.refresh(z)
    return z


@router.delete("/zones/{zone_id}")
def delete_zone(zone_id: str, db: Session = Depends(get_db)):
    z = db.query(models.Zone).get(zone_id)
    if not z:
        raise HTTPException(404, "Zone not found")
    db.delete(z)
    db.commit()
    return {"deleted": zone_id}
