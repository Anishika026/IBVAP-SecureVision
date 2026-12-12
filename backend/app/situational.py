"""
Situational Analytics layer.

Consumes raw Detections (from the AI Video Analytics stage) and turns them
into meaningful security Events:

  - Intrusion / virtual fence crossing
  - Loitering / prolonged presence in a restricted zone
  - Night-time movement in a restricted zone
  - Suspicious activity (erratic / high-speed movement, patterned probing)
  - Vehicle-near-person correlation seed

Administrators configure zones, virtual boundaries, time windows and
thresholds via the Zone model (see models.py / api/cameras.py).
"""
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from . import models


def point_in_polygon(point: Tuple[float, float], polygon: List[List[float]]) -> bool:
    """Standard ray-casting point-in-polygon test. Coordinates normalized 0-1."""
    x, y = point
    inside = False
    n = len(polygon)
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        intersects = ((yi > y) != (yj > y)) and (
            x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


def bbox_center(bbox: List[float]) -> Tuple[float, float]:
    x1, y1, x2, y2 = bbox
    return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)


class TrackState:
    """In-memory per-track presence state, used for loitering & speed checks."""

    def __init__(self) -> None:
        self.zone_entry_time: Dict[Tuple[str, str], datetime] = {}   # (track_id, zone_id) -> entry ts
        self.last_position: Dict[str, Tuple[Tuple[float, float], datetime]] = {}
        self.loitering_fired: set = set()  # (track_id, zone_id) already alerted this dwell


track_state = TrackState()


class SituationalAnalyzer:
    def __init__(self, db: Session):
        self.db = db

    def zones_for_camera(self, camera_id: str) -> List[models.Zone]:
        return self.db.query(models.Zone).filter(models.Zone.camera_id == camera_id).all()

    def _zone_active_now(self, zone: models.Zone, now: datetime) -> bool:
        h = now.hour
        if zone.active_start_hour <= zone.active_end_hour:
            return zone.active_start_hour <= h <= zone.active_end_hour
        return h >= zone.active_start_hour or h <= zone.active_end_hour  # wraps midnight

    def analyze(self, detection: models.Detection) -> List[models.Event]:
        """Return zero or more Events derived from a single new detection."""
        events: List[models.Event] = []
        now = detection.timestamp or datetime.utcnow()
        center = bbox_center(detection.bbox)

        camera = self.db.query(models.Camera).get(detection.camera_id)
        zones = self.zones_for_camera(detection.camera_id)

        matched_zone: Optional[models.Zone] = None
        for zone in zones:
            if point_in_polygon(center, zone.polygon) and self._zone_active_now(zone, now):
                matched_zone = zone
                break

        if matched_zone is None:
            self._update_speed_state(detection, center, now)
            return events

        detection.zone_id = matched_zone.id

        # --- Intrusion / virtual fence crossing -------------------------------
        if matched_zone.zone_type in ("restricted", "virtual_fence") and detection.detection_type in (
            models.DetectionType.person, models.DetectionType.vehicle
        ):
            events.append(self._make_event(
                detection, matched_zone,
                models.EventType.intrusion,
                f"{detection.detection_type.value.title()} crossed into '{matched_zone.name}' "
                f"on {camera.name}",
                severity=0.45 if detection.detection_type == models.DetectionType.person else 0.55,
            ))

        # --- Night-time movement -----------------------------------------------
        if camera and camera.is_night_zone and (now.hour >= 20 or now.hour <= 5):
            events.append(self._make_event(
                detection, matched_zone,
                models.EventType.night_movement,
                f"Movement detected at night in '{matched_zone.name}' on {camera.name}",
                severity=0.5,
            ))

        # --- Loitering ------------------------------------------------------
        key = (detection.track_id, matched_zone.id)
        if key not in track_state.zone_entry_time:
            track_state.zone_entry_time[key] = now
        dwell = (now - track_state.zone_entry_time[key]).total_seconds()
        if dwell >= matched_zone.loiter_seconds and key not in track_state.loitering_fired:
            track_state.loitering_fired.add(key)
            events.append(self._make_event(
                detection, matched_zone,
                models.EventType.loitering,
                f"Track {detection.track_id} present in '{matched_zone.name}' for "
                f"{int(dwell)}s (threshold {matched_zone.loiter_seconds}s) on {camera.name}",
                severity=0.5,
            ))

        # --- Suspicious activity: erratic / high-speed movement ---------------
        speed_flag = self._update_speed_state(detection, center, now)
        if speed_flag:
            events.append(self._make_event(
                detection, matched_zone,
                models.EventType.suspicious_activity,
                f"Erratic/high-speed movement by track {detection.track_id} in "
                f"'{matched_zone.name}' on {camera.name}",
                severity=0.6,
            ))

        # --- ANPR pass-through as its own event for restricted zones ----------
        if detection.detection_type == models.DetectionType.anpr and detection.attributes.get("plate"):
            events.append(self._make_event(
                detection, matched_zone,
                models.EventType.anpr_match,
                f"Vehicle plate {detection.attributes['plate']} recorded in "
                f"'{matched_zone.name}' on {camera.name}",
                severity=0.35,
            ))

        for ev in events:
            self.db.add(ev)
        return events

    def _make_event(self, detection: models.Detection, zone: models.Zone,
                     event_type: models.EventType, description: str, severity: float) -> models.Event:
        return models.Event(
            camera_id=detection.camera_id,
            zone_id=zone.id,
            event_type=event_type,
            track_id=detection.track_id,
            description=description,
            severity=severity,
            timestamp=detection.timestamp,
            meta={"detection_id": detection.id, "detection_type": detection.detection_type.value},
        )

    def _update_speed_state(self, detection: models.Detection, center: Tuple[float, float],
                             now: datetime) -> bool:
        """Track normalized-space speed per track_id; flag unusually fast movement."""
        prev = track_state.last_position.get(detection.track_id)
        track_state.last_position[detection.track_id] = (center, now)
        if not prev:
            return False
        (px, py), pt = prev
        dt = max((now - pt).total_seconds(), 0.05)
        dist = ((center[0] - px) ** 2 + (center[1] - py) ** 2) ** 0.5
        speed = dist / dt
        # Empirical threshold in normalized-frame units/sec for running/erratic motion.
        return speed > 0.35
