from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, ConfigDict


class CameraOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    sector: str
    latitude: float
    longitude: float
    status: str
    fps: float
    is_night_zone: bool


class ZoneOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    camera_id: str
    name: str
    zone_type: str
    polygon: List[List[float]]
    loiter_seconds: int


class ZoneCreate(BaseModel):
    camera_id: str
    name: str
    zone_type: str = "restricted"
    polygon: List[List[float]]
    loiter_seconds: int = 180
    active_start_hour: int = 0
    active_end_hour: int = 23


class DetectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    camera_id: str
    track_id: Optional[str]
    detection_type: str
    confidence: float
    bbox: List[float]
    zone_id: Optional[str]
    attributes: Dict[str, Any]
    timestamp: datetime


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    camera_id: str
    zone_id: Optional[str]
    event_type: str
    track_id: Optional[str]
    description: str
    severity: float
    incident_id: Optional[str]
    timestamp: datetime


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    risk_score: float
    priority: str
    status: str
    camera_ids: List[str]
    summary: str
    latitude: Optional[float]
    longitude: Optional[float]
    created_at: datetime
    updated_at: datetime


class IncidentStatusUpdate(BaseModel):
    status: str


class ReportSummary(BaseModel):
    range_hours: int
    total_incidents: int
    by_priority: Dict[str, int]
    by_event_type: Dict[str, int]
    avg_risk_score: float
    busiest_camera: Optional[str]
