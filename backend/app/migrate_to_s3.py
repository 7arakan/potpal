import os
from pathlib import Path
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from .models import Plant, WateringLog
from .storage import ensure_bucket, object_exists, upload_file

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://plant:plant_dev_password@db:5432/plant")
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "/data/uploads"))


def main():
    ensure_bucket()
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()
    try:
        migrated_photos = 0
        for plant in db.scalars(select(Plant)).all():
            key = f"photos/{plant.photo_filename}"
            local = UPLOAD_DIR / "photos" / plant.photo_filename
            if object_exists(key):
                continue
            if local.exists():
                ext = local.suffix.lower()
                ct = "image/png" if ext == ".png" else "image/webp" if ext == ".webp" else "image/jpeg"
                upload_file(key, local, ct)
                migrated_photos += 1
                print(f"Migrated photo: {key}")

        migrated_videos = 0
        for log in db.scalars(select(WateringLog)).all():
            key = f"videos/{log.video_filename}"
            local = UPLOAD_DIR / "videos" / log.video_filename
            if object_exists(key):
                continue
            if local.exists():
                upload_file(key, local, log.content_type or "video/webm")
                if log.raw_size_bytes == 0:
                    log.raw_size_bytes = local.stat().st_size
                    log.processed_size_bytes = local.stat().st_size
                migrated_videos += 1
                print(f"Migrated video: {key}")

        db.commit()
        print(f"Done! Migrated {migrated_photos} photo(s), {migrated_videos} video(s).")
    finally:
        db.close()


if __name__ == "__main__":
    main()
