"""
Production AI Video Analytics pipeline against live RTSP/IP-CCTV streams.

This is the real counterpart to simulation.py. It is not imported by
default (see main.py - IBVAP_MODE controls which module drives the
pipeline) because it depends on heavy, hardware-specific packages
(ultralytics, opencv-python, paddleocr/easyocr, mediapipe, torch + CUDA)
that aren't installed in every environment. Install them per
requirements-live.txt and set IBVAP_MODE=live to activate this path.

    export IBVAP_MODE=live
    pip install -r requirements-live.txt

Architecture mirrors the brief exactly:
  RTSP ingestion (OpenCV/FFmpeg) -> preprocessing -> YOLO detection ->
  ByteTrack/DeepSORT tracking -> MediaPipe face -> YOLO+OCR ANPR ->
  Detection rows persisted the same way simulation.py does, so every
  downstream stage (situational.py, intelligence.py) is unchanged.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Dict, Optional

from sqlalchemy.orm import Session

from . import models

logger = logging.getLogger("ibvap.analytics_real")

# --- Lazy imports: only required when IBVAP_MODE=live ------------------------
try:
    import cv2
    from ultralytics import YOLO
except ImportError:  # pragma: no cover - only needed in live mode
    cv2 = None
    YOLO = None

try:
    from bytetracker import BYTETracker  # e.g. https://github.com/ifzhang/ByteTrack
except ImportError:  # pragma: no cover
    BYTETracker = None

try:
    import easyocr
except ImportError:  # pragma: no cover
    easyocr = None

try:
    import mediapipe as mp
except ImportError:  # pragma: no cover
    mp = None


COCO_PERSON_CLASS = 0
COCO_VEHICLE_CLASSES = {2, 3, 5, 7}  # car, motorcycle, bus, truck


class RTSPStream:
    """Ingests one RTSP feed on a background thread, keeping only the
    latest frame available (drop-oldest) so analytics always run on
    close-to-live video rather than backlogged frames."""

    def __init__(self, camera: models.Camera):
        if cv2 is None:
            raise RuntimeError("opencv-python not installed; see requirements-live.txt")
        self.camera = camera
        self.cap = cv2.VideoCapture(camera.rtsp_url, cv2.CAP_FFMPEG)
        self.latest_frame = None
        self.running = False
        self._thread: Optional[threading.Thread] = None

    def start(self):
        self.running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self):
        while self.running:
            ok, frame = self.cap.read()
            if not ok:
                time.sleep(0.5)
                continue
            self.latest_frame = frame

    def preprocess(self, frame):
        """Resize / denoise / normalize before inference."""
        frame = cv2.resize(frame, (960, 540))
        frame = cv2.fastNlMeansDenoisingColored(frame, None, 3, 3, 7, 21)
        return frame

    def stop(self):
        self.running = False
        if self._thread:
            self._thread.join(timeout=2)
        self.cap.release()


class VideoAnalyticsPipeline:
    """Runs YOLO detection + ByteTrack tracking + ANPR OCR on each camera's
    latest frame and persists Detection rows identically to simulation.py,
    so situational.py / intelligence.py need no changes to run live."""

    def __init__(self, yolo_weights: str = "yolov8n.pt", anpr_weights: Optional[str] = None):
        if YOLO is None:
            raise RuntimeError("ultralytics not installed; see requirements-live.txt")
        self.detector = YOLO(yolo_weights)
        self.anpr_detector = YOLO(anpr_weights) if anpr_weights else None
        self.ocr = easyocr.Reader(["en"]) if easyocr else None
        self.trackers: Dict[str, "BYTETracker"] = {}
        self.face_mesh = mp.solutions.face_detection.FaceDetection(
            model_selection=1, min_detection_confidence=0.6
        ) if mp else None

    def _tracker_for(self, camera_id: str):
        if camera_id not in self.trackers:
            if BYTETracker is None:
                raise RuntimeError("bytetracker not installed; see requirements-live.txt")
            self.trackers[camera_id] = BYTETracker()
        return self.trackers[camera_id]

    def process_frame(self, db: Session, camera: models.Camera, frame) -> list:
        """One frame -> list of persisted Detection rows."""
        h, w = frame.shape[:2]
        results = self.detector(frame, verbose=False)[0]
        tracker = self._tracker_for(camera.id)
        tracks = tracker.update(results.boxes.data.cpu().numpy(), frame.shape)

        detections = []
        now = datetime.utcnow()
        for x1, y1, x2, y2, track_id, cls, conf in tracks:
            cls = int(cls)
            if cls == COCO_PERSON_CLASS:
                det_type = models.DetectionType.person
            elif cls in COCO_VEHICLE_CLASSES:
                det_type = models.DetectionType.vehicle
            else:
                continue

            bbox = [round(x1 / w, 4), round(y1 / h, 4), round(x2 / w, 4), round(y2 / h, 4)]
            attrs = {}

            if det_type == models.DetectionType.vehicle and self.ocr is not None:
                crop = frame[int(y1):int(y2), int(x1):int(x2)]
                plate = self._read_plate(crop)
                if plate:
                    attrs["plate"] = plate

            det = models.Detection(
                camera_id=camera.id,
                track_id=str(int(track_id)),
                detection_type=det_type,
                confidence=round(float(conf), 2),
                bbox=bbox,
                attributes=attrs,
                timestamp=now,
            )
            db.add(det)
            detections.append(det)

            if attrs.get("plate"):
                db.add(models.Detection(
                    camera_id=camera.id, track_id=str(int(track_id)),
                    detection_type=models.DetectionType.anpr, confidence=0.9,
                    bbox=bbox, attributes={"plate": attrs["plate"]}, timestamp=now,
                ))

        # Face detection pass (privacy-sensitive: gate behind policy/config in prod)
        if self.face_mesh is not None:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            result = self.face_mesh.process(rgb)
            if result.detections:
                for fd in result.detections:
                    box = fd.location_data.relative_bounding_box
                    db.add(models.Detection(
                        camera_id=camera.id, track_id=None,
                        detection_type=models.DetectionType.face,
                        confidence=round(fd.score[0], 2),
                        bbox=[box.xmin, box.ymin, box.xmin + box.width, box.ymin + box.height],
                        attributes={}, timestamp=now,
                    ))

        db.flush()
        return detections

    def _read_plate(self, crop) -> Optional[str]:
        if crop.size == 0 or self.ocr is None:
            return None
        results = self.ocr.readtext(crop)
        if not results:
            return None
        text = max(results, key=lambda r: r[2])[1]
        cleaned = "".join(ch for ch in text if ch.isalnum()).upper()
        return cleaned or None
