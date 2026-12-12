"""
Core data model for IBVAP - SecureVision.

Camera            -> a physical IP-CCTV feed
Zone              -> an administrator-configured polygon (restricted area / virtual fence)
Detection         -> a single raw AI Video Analytics output (person/vehicle/face/ANPR) for one frame
Event             -> a Situational Analytics finding derived from one or more detections
                      (intrusion, loitering, night movement, suspicious activity)
Incident          -> an Event Intelligence Engine output: one or more correlated Events
                      rolled up into a scored, actionable incident
Alert             -> a notification (dashboard/email/sms) fired for an incident
"""
import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Column, String, Float, Integer, Boolean, DateTime, ForeignKey, JSON, Enum, Text
)
from sqlalchemy.orm import relationship

from .database import Base


def gen_id() -> str:
    return uuid.uuid4().hex[:12]


class CameraStatus(str, enum.Enum):
    online = "online"
    offline = "offline"
    degraded = "degraded"


class Camera(Base):
    __tablename__ = "cameras"

    id = Column(String, primary_key=True, default=gen_id)
    name = Column(String, nullable=False)
    rtsp_url = Column(String, nullable=False)          # existing IP-CCTV RTSP endpoint
    sector = Column(String, nullable=False)             # e.g. "North Fence - Post 4"
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    status = Column(Enum(CameraStatus), default=CameraStatus.online)
    fps = Column(Float, default=25.0)
    is_night_zone = Column(Boolean, default=False)      # nighttime-restricted monitoring applies
    created_at = Column(DateTime, default=datetime.utcnow)

    zones = relationship("Zone", back_populates="camera", cascade="all, delete-orphan")
    detections = relationship("Detection", back_populates="camera", cascade="all, delete-orphan")


class ZoneType(str, enum.Enum):
    restricted = "restricted"
    virtual_fence = "virtual_fence"
    loitering_watch = "loitering_watch"


class Zone(Base):
    """Administrator-configured polygon on a camera's frame (normalized 0-1 coords)."""
    __tablename__ = "zones"

    id = Column(String, primary_key=True, default=gen_id)
    camera_id = Column(String, ForeignKey("cameras.id"))
    name = Column(String, nullable=False)
    zone_type = Column(Enum(ZoneType), default=ZoneType.restricted)
    polygon = Column(JSON, nullable=False)               # [[x,y], [x,y], ...] normalized
    loiter_seconds = Column(Integer, default=180)         # threshold for loitering
    active_start_hour = Column(Integer, default=0)        # rule active window (0-23)
    active_end_hour = Column(Integer, default=23)

    camera = relationship("Camera", back_populates="zones")


class DetectionType(str, enum.Enum):
    person = "person"
    vehicle = "vehicle"
    face = "face"
    anpr = "anpr"


class Detection(Base):
    """Raw AI Video Analytics output - one detected+tracked object at one point in time."""
    __tablename__ = "detections"

    id = Column(String, primary_key=True, default=gen_id)
    camera_id = Column(String, ForeignKey("cameras.id"))
    track_id = Column(String, index=True)                 # stable id across frames (ByteTrack/DeepSORT)
    detection_type = Column(Enum(DetectionType), nullable=False)
    confidence = Column(Float, nullable=False)
    bbox = Column(JSON, nullable=False)                   # [x1,y1,x2,y2] normalized
    zone_id = Column(String, ForeignKey("zones.id"), nullable=True)
    attributes = Column(JSON, default=dict)                # e.g. {"plate":"KA05MX1234","vehicle_class":"truck"}
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)

    camera = relationship("Camera", back_populates="detections")


class EventType(str, enum.Enum):
    intrusion = "intrusion"
    loitering = "loitering"
    night_movement = "night_movement"
    suspicious_activity = "suspicious_activity"
    vehicle_nearby = "vehicle_nearby"
    anpr_match = "anpr_match"


class Event(Base):
    """Situational Analytics finding - one meaningful security event."""
    __tablename__ = "events"

    id = Column(String, primary_key=True, default=gen_id)
    camera_id = Column(String, ForeignKey("cameras.id"))
    zone_id = Column(String, ForeignKey("zones.id"), nullable=True)
    event_type = Column(Enum(EventType), nullable=False)
    track_id = Column(String, index=True, nullable=True)
    description = Column(String, nullable=False)
    severity = Column(Float, default=0.3)                  # 0-1 base severity before correlation
    meta = Column(JSON, default=dict)
    incident_id = Column(String, ForeignKey("incidents.id"), nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)


class IncidentStatus(str, enum.Enum):
    open = "open"
    acknowledged = "acknowledged"
    resolved = "resolved"
    false_positive = "false_positive"


class Incident(Base):
    """Event Intelligence Engine output - correlated, risk-scored, actionable incident."""
    __tablename__ = "incidents"

    id = Column(String, primary_key=True, default=gen_id)
    title = Column(String, nullable=False)
    risk_score = Column(Float, nullable=False)             # 0-100
    priority = Column(String, nullable=False)               # low/medium/high/critical
    status = Column(Enum(IncidentStatus), default=IncidentStatus.open)
    camera_ids = Column(JSON, default=list)
    summary = Column(Text, nullable=False)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    events = relationship("Event", backref="incident_ref", foreign_keys=[Event.incident_id])


class AlertChannel(str, enum.Enum):
    dashboard = "dashboard"
    email = "email"
    sms = "sms"


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(String, primary_key=True, default=gen_id)
    incident_id = Column(String, ForeignKey("incidents.id"))
    channel = Column(Enum(AlertChannel), default=AlertChannel.dashboard)
    sent_at = Column(DateTime, default=datetime.utcnow)
    delivered = Column(Boolean, default=True)
