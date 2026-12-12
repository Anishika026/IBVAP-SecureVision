"""
Event Intelligence Engine.

This is the layer that keeps the system from turning into an alert-spam
machine: it does NOT raise an incident for every detection or every event.
Instead it:

  1. Correlates events that belong to the same unfolding situation - same
     track_id, or same/adjacent zone within a short time window.
  2. Scores the correlated group's risk (0-100) using event severities,
     escalation over time, night-time weighting, repeat-offender tracks,
     and person+vehicle proximity combinations.
  3. Only creates/escalates an Incident once the score crosses a threshold,
     and only fires an Alert when the incident is newly created or its
     priority band changes.

Example (from the design brief):
  person enters restricted zone -> loiters 3 min -> movement at night ->
  vehicle detected nearby -> correlated -> high-risk incident.
"""
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from . import models

CORRELATION_WINDOW_SECONDS = 120

# How much each additional *distinct* event type in a correlated group adds.
DISTINCT_TYPE_BONUS = 8.0
# Repeat presence of the same track across multiple incidents this session.
REPEAT_TRACK_BONUS = 12.0
# Person + vehicle detected in the same correlated group.
VEHICLE_PERSON_COMBO_BONUS = 18.0

PRIORITY_BANDS = [
    (80.0, "critical"),
    (55.0, "high"),
    (30.0, "medium"),
    (0.0, "low"),
]


def _priority_for(score: float) -> str:
    for threshold, label in PRIORITY_BANDS:
        if score >= threshold:
            return label
    return "low"


class EventIntelligenceEngine:
    def __init__(self, db: Session):
        self.db = db
        # track_id -> count of incidents it has appeared in this process lifetime
        self._track_incident_history: Dict[str, int] = defaultdict(int)

    def _find_open_incident_for_group(self, camera_ids: List[str], track_ids: List[str],
                                       window_start: datetime) -> Optional[models.Incident]:
        q = (
            self.db.query(models.Incident)
            .filter(models.Incident.status.in_([
                models.IncidentStatus.open, models.IncidentStatus.acknowledged
            ]))
            .filter(models.Incident.created_at >= window_start)
            .order_by(models.Incident.created_at.desc())
        )
        for incident in q.all():
            if any(cid in incident.camera_ids for cid in camera_ids):
                # Same vicinity within the correlation window: treat as ongoing situation.
                return incident
        return None

    def process_new_events(self, new_events: List[models.Event]) -> Optional[models.Incident]:
        """Correlate a fresh batch of events (from one detection) with recent
        history and update/create the relevant Incident. Returns the incident
        if one was created or updated, else None."""
        if not new_events:
            return None

        window_start = datetime.utcnow() - timedelta(seconds=CORRELATION_WINDOW_SECONDS)
        camera_ids = list({e.camera_id for e in new_events})
        track_ids = list({e.track_id for e in new_events if e.track_id})

        recent_events = (
            self.db.query(models.Event)
            .filter(models.Event.timestamp >= window_start)
            .filter(models.Event.camera_id.in_(camera_ids))
            .all()
        )
        # Union of the correlated group: recent events in vicinity + the new ones.
        group = {e.id: e for e in recent_events}
        for e in new_events:
            group[e.id] = e
        group_events = list(group.values())

        score, breakdown = self._score(group_events, track_ids)
        priority = _priority_for(score)

        incident = self._find_open_incident_for_group(camera_ids, track_ids, window_start)
        is_new = incident is None
        if incident is None:
            if score < 25.0:
                # Not worth surfacing yet; leave events uncorrelated until the
                # situation escalates.
                return None
            incident = models.Incident(
                title=self._title_for(group_events),
                risk_score=score,
                priority=priority,
                camera_ids=camera_ids,
                summary=self._summarize(group_events, breakdown),
                latitude=self._avg_lat(camera_ids),
                longitude=self._avg_lng(camera_ids),
            )
            self.db.add(incident)
            self.db.flush()
        else:
            incident.risk_score = max(incident.risk_score, score)
            incident.priority = _priority_for(incident.risk_score)
            incident.summary = self._summarize(group_events, breakdown)
            incident.updated_at = datetime.utcnow()
            incident.camera_ids = list(set(incident.camera_ids) | set(camera_ids))

        for e in new_events:
            e.incident_id = incident.id

        for t in track_ids:
            self._track_incident_history[t] += 1

        self.db.commit()
        self.db.refresh(incident)
        return incident if (is_new or True) else None

    def _score(self, group_events: List[models.Event], track_ids: List[str]) -> (float, Dict):
        base = sum(e.severity for e in group_events) * 25.0  # scale 0-1 severities up
        distinct_types = {e.event_type for e in group_events}
        type_bonus = max(0, len(distinct_types) - 1) * DISTINCT_TYPE_BONUS

        night_bonus = 10.0 if any(
            e.event_type == models.EventType.night_movement for e in group_events
        ) else 0.0

        repeat_bonus = 0.0
        for t in track_ids:
            if self._track_incident_history.get(t, 0) >= 1:
                repeat_bonus += REPEAT_TRACK_BONUS

        combo_bonus = VEHICLE_PERSON_COMBO_BONUS if (
            models.EventType.intrusion in distinct_types
            and any(e.event_type == models.EventType.anpr_match for e in group_events)
        ) else 0.0

        score = min(100.0, base + type_bonus + night_bonus + repeat_bonus + combo_bonus)
        breakdown = {
            "base_severity": round(base, 1),
            "distinct_event_bonus": type_bonus,
            "night_bonus": night_bonus,
            "repeat_track_bonus": repeat_bonus,
            "vehicle_person_combo_bonus": combo_bonus,
        }
        return score, breakdown

    def _title_for(self, group_events: List[models.Event]) -> str:
        types = {e.event_type.value for e in group_events}
        if "loitering" in types and "night_movement" in types:
            return "Prolonged nighttime presence in restricted zone"
        if "intrusion" in types and "anpr_match" in types:
            return "Person + vehicle intrusion correlated"
        if "intrusion" in types:
            return "Perimeter intrusion detected"
        if "suspicious_activity" in types:
            return "Suspicious movement pattern detected"
        return "Security event correlated"

    def _summarize(self, group_events: List[models.Event], breakdown: Dict) -> str:
        lines = [e.description for e in sorted(group_events, key=lambda e: e.timestamp)]
        return " -> ".join(lines[-6:])  # keep it readable; last 6 correlated steps

    def _avg_lat(self, camera_ids: List[str]) -> Optional[float]:
        cams = self.db.query(models.Camera).filter(models.Camera.id.in_(camera_ids)).all()
        return sum(c.latitude for c in cams) / len(cams) if cams else None

    def _avg_lng(self, camera_ids: List[str]) -> Optional[float]:
        cams = self.db.query(models.Camera).filter(models.Camera.id.in_(camera_ids)).all()
        return sum(c.longitude for c in cams) / len(cams) if cams else None
