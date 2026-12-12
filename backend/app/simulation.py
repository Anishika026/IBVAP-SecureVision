"""
Simulated AI Video Analytics feed.

This module stands in for `analytics_real.py` (see that file for the real
YOLO / ByteTrack / MediaPipe / PaddleOCR integration points against live
RTSP streams). It exists so the whole pipeline - ingestion -> AI analytics
-> situational analytics -> event intelligence -> dashboard - is runnable
and demonstrable without a GPU, camera hardware, or trained weights on
hand, matching the "person enters restricted zone -> loiters -> night ->
vehicle nearby -> correlated -> high-risk incident" example in the brief.

Swap IBVAP_MODE=live (see analytics_real.py + ingestion.py) to run the real
pipeline against actual RTSP feeds once models are deployed.

Each simulated "actor" is a track that walks a scripted or randomized path
across a camera's normalized frame over several seconds, occasionally
entering configured zones, so the situational analytics / correlation /
risk scoring logic downstream is exercised exactly as it would be with
real detections.
"""
import random
import string
import uuid
from datetime import datetime
from typing import List

from sqlalchemy.orm import Session

from . import models

PLATE_CHARS = string.ascii_uppercase
STATE_CODES = ["KA", "TN", "AP", "MH", "DL"]


def _random_plate() -> str:
    return (
        f"{random.choice(STATE_CODES)}{random.randint(1,99):02d}"
        f"{random.choice(PLATE_CHARS)}{random.choice(PLATE_CHARS)}"
        f"{random.randint(1000,9999)}"
    )


class SimulatedActor:
    """A single simulated person or vehicle track moving through a camera frame."""

    def __init__(self, camera: models.Camera, kind: str, zones: List[models.Zone]):
        self.camera = camera
        self.kind = kind  # "person" or "vehicle"
        self.track_id = uuid.uuid4().hex[:8]
        self.zones = zones
        self.age_ticks = 0
        self.plate = _random_plate() if kind == "vehicle" else None

        target_zone = random.choice(zones) if zones and random.random() < 0.55 else None
        if target_zone:
            zx = sum(p[0] for p in target_zone.polygon) / len(target_zone.polygon)
            zy = sum(p[1] for p in target_zone.polygon) / len(target_zone.polygon)
            self.x, self.y = random.uniform(0, 0.15), random.uniform(0, 1)
            self.target = (zx, zy)
        else:
            self.x, self.y = random.uniform(0, 1), random.uniform(0, 1)
            self.target = (random.uniform(0, 1), random.uniform(0, 1))

        self.speed = random.uniform(0.01, 0.03) if kind == "person" else random.uniform(0.03, 0.07)
        self.ttl = random.randint(8, 30)  # ticks before this actor leaves the scene

    def step(self):
        dx, dy = self.target[0] - self.x, self.target[1] - self.y
        dist = (dx ** 2 + dy ** 2) ** 0.5
        if dist > 0.01:
            self.x += (dx / dist) * self.speed + random.uniform(-0.01, 0.01)
            self.y += (dy / dist) * self.speed + random.uniform(-0.01, 0.01)
        self.x = min(max(self.x, 0), 1)
        self.y = min(max(self.y, 0), 1)
        self.age_ticks += 1
        self.ttl -= 1

    @property
    def expired(self) -> bool:
        return self.ttl <= 0

    def to_bbox(self):
        w, h = (0.03, 0.08) if self.kind == "person" else (0.08, 0.06)
        return [
            round(self.x - w / 2, 4), round(self.y - h / 2, 4),
            round(self.x + w / 2, 4), round(self.y + h / 2, 4),
        ]


class CameraSimState:
    def __init__(self):
        self.actors: List[SimulatedActor] = []


_sim_state: dict = {}


def _state_for(camera_id: str) -> CameraSimState:
    if camera_id not in _sim_state:
        _sim_state[camera_id] = CameraSimState()
    return _sim_state[camera_id]


def tick(db: Session, camera: models.Camera) -> List[models.Detection]:
    """Advance the simulation for one camera by one tick and return newly
    persisted Detection rows (mirroring what a real AI Video Analytics
    module would emit per processed frame)."""
    state = _state_for(camera.id)
    zones = camera.zones

    # Spawn new actors occasionally.
    if len(state.actors) < 4 and random.random() < 0.35:
        kind = "vehicle" if random.random() < 0.3 else "person"
        state.actors.append(SimulatedActor(camera, kind, zones))

    detections: List[models.Detection] = []
    now = datetime.utcnow()

    for actor in list(state.actors):
        actor.step()
        if actor.expired:
            state.actors.remove(actor)
            continue

        det_type = models.DetectionType.vehicle if actor.kind == "vehicle" else models.DetectionType.person
        attrs = {}
        if actor.kind == "vehicle" and random.random() < 0.6:
            attrs["plate"] = actor.plate
            attrs["vehicle_class"] = random.choice(["sedan", "pickup", "motorcycle", "truck"])

        det = models.Detection(
            camera_id=camera.id,
            track_id=actor.track_id,
            detection_type=det_type,
            confidence=round(random.uniform(0.72, 0.98), 2),
            bbox=actor.to_bbox(),
            attributes=attrs,
            timestamp=now,
        )
        db.add(det)
        detections.append(det)

        # Also emit a correlated ANPR detection for plated vehicles.
        if attrs.get("plate"):
            anpr = models.Detection(
                camera_id=camera.id,
                track_id=actor.track_id,
                detection_type=models.DetectionType.anpr,
                confidence=round(random.uniform(0.8, 0.99), 2),
                bbox=actor.to_bbox(),
                attributes={"plate": attrs["plate"]},
                timestamp=now,
            )
            db.add(anpr)
            detections.append(anpr)

    db.flush()
    return detections
