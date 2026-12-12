"""
Seeds a small, realistic camera + zone configuration so the platform has
something to show immediately. Run once:

    python -m app.seed_demo_data
"""
from .database import SessionLocal, init_db
from . import models

CAMERAS = [
    dict(name="North Fence - Post 4", sector="North Sector", latitude=32.7266, longitude=74.8570,
         rtsp_url="rtsp://192.168.1.41:554/stream1", is_night_zone=True),
    dict(name="East Watchtower", sector="East Sector", latitude=32.7301, longitude=74.8659,
         rtsp_url="rtsp://192.168.1.42:554/stream1", is_night_zone=True),
    dict(name="Border Road Checkpoint", sector="Checkpoint Alpha", latitude=32.7185, longitude=74.8612,
         rtsp_url="rtsp://192.168.1.43:554/stream1", is_night_zone=False),
    dict(name="South Ridge Overlook", sector="South Sector", latitude=32.7102, longitude=74.8540,
         rtsp_url="rtsp://192.168.1.44:554/stream1", is_night_zone=True),
]

ZONES_BY_CAMERA_INDEX = {
    0: [dict(name="Fence Line - Restricted", zone_type="virtual_fence",
             polygon=[[0.3, 0.4], [0.7, 0.4], [0.7, 0.7], [0.3, 0.7]], loiter_seconds=120)],
    1: [dict(name="Watchtower Perimeter", zone_type="restricted",
             polygon=[[0.1, 0.3], [0.9, 0.3], [0.9, 0.9], [0.1, 0.9]], loiter_seconds=180)],
    2: [dict(name="Vehicle Inspection Lane", zone_type="restricted",
             polygon=[[0.2, 0.5], [0.8, 0.5], [0.8, 0.85], [0.2, 0.85]], loiter_seconds=240)],
    3: [dict(name="Ridge No-Go Area", zone_type="virtual_fence",
             polygon=[[0.25, 0.35], [0.75, 0.35], [0.75, 0.65], [0.25, 0.65]], loiter_seconds=150)],
}


def seed():
    init_db()
    db = SessionLocal()
    try:
        if db.query(models.Camera).count() > 0:
            print("Cameras already seeded, skipping.")
            return
        cameras = []
        for c in CAMERAS:
            cam = models.Camera(**c)
            db.add(cam)
            cameras.append(cam)
        db.flush()

        for idx, zones in ZONES_BY_CAMERA_INDEX.items():
            for z in zones:
                db.add(models.Zone(camera_id=cameras[idx].id, **z))

        db.commit()
        print(f"Seeded {len(cameras)} cameras and their zones.")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
