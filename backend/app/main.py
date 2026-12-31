import io
import json
import re
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import qrcode
import redis
from botocore.exceptions import ClientError
from fastapi import FastAPI, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from .auth import (
    COOKIE_MAX_AGE,
    COOKIE_NAME,
    COOKIE_SECURE,
    create_session_token,
    hash_password,
    make_current_user_dep,
    verify_password,
)
from .models import Base, Plant, User, WateringLog, utcnow
from .plant_id import identify_plant
from .storage import ensure_bucket, get_object, upload_bytes

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://plant:plant_dev_password@db:5432/plant")
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
QUEUE_NAME = "plant:video_jobs"
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
DEV_MODE = os.getenv("DEV_MODE", "false").lower() == "true"
STATIC_INDEX = Path(__file__).parent / "static" / "index.html"

MAX_PHOTO_BYTES = 10 * 1024 * 1024   # 10 MB
MAX_VIDEO_BYTES = 50 * 1024 * 1024   # 50 MB

ALLOWED_PHOTO_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}

ALLOWED_VIDEO_TYPES = {
    "video/webm": ".webm",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
}

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
redis_client = redis.Redis.from_url(REDIS_URL, decode_responses=True)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


get_current_user = make_current_user_dep(get_db)

app = FastAPI(title="Plant API", version="0.2.0")


def apply_schema_updates():
    stmts = [
        "ALTER TABLE watering_logs ADD COLUMN IF NOT EXISTS frames_json TEXT DEFAULT '[]'",
        "ALTER TABLE watering_logs ADD COLUMN IF NOT EXISTS raw_size_bytes INTEGER DEFAULT 0",
        "ALTER TABLE watering_logs ADD COLUMN IF NOT EXISTS processed_size_bytes INTEGER DEFAULT 0",
    ]
    with engine.begin() as conn:
        for s in stmts:
            conn.execute(text(s))


@app.on_event("startup")
def startup():
    for attempt in range(15):
        try:
            Base.metadata.create_all(bind=engine)
            apply_schema_updates()
            break
        except Exception as exc:
            if attempt == 14:
                raise
            print(f"Waiting for database ({attempt + 1}/15): {exc}")
            time.sleep(2)
    ensure_bucket()


def ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_frames(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        items = json.loads(raw)
        return [f"/api/media/frames/{name}" for name in items if isinstance(name, str)]
    except Exception:
        return []


def compute_and_sync_plant(plant: Plant, db: Session) -> dict:
    now = utcnow()
    last_watered = ensure_utc(plant.last_watered_at)
    vacation_started = ensure_utc(plant.vacation_started_at)
    interval_sec = max(1, plant.watering_interval_days) * 86400

    effective_elapsed = 0.0
    if plant.status == "alive":
        if vacation_started is not None:
            effective_elapsed = (vacation_started - last_watered).total_seconds() - plant.total_paused_seconds
        else:
            effective_elapsed = (now - last_watered).total_seconds() - plant.total_paused_seconds
        effective_elapsed = max(0.0, effective_elapsed)

        if vacation_started is None and effective_elapsed >= interval_sec:
            plant.status = "dead"
            plant.died_at = last_watered + timedelta(seconds=plant.total_paused_seconds + interval_sec)
            db.commit()
            db.refresh(plant)

    hp = 0 if plant.status == "dead" else max(0, min(100, round(100 * (1 - effective_elapsed / interval_sec))))
    seconds_left = 0 if plant.status == "dead" else max(0, int(interval_sec - effective_elapsed))
    created = ensure_utc(plant.created_at)
    end_ref = ensure_utc(plant.died_at) or now
    days_alive = max(0, int((end_ref - created).total_seconds() // 86400))

    return {
        "id": plant.id,
        "name": plant.name,
        "species": plant.species,
        "photo_url": f"/api/media/photos/{plant.photo_filename}",
        "watering_interval_days": plant.watering_interval_days,
        "status": plant.status,
        "hp": hp,
        "seconds_left": seconds_left,
        "vacation_mode": plant.vacation_started_at is not None,
        "streak": plant.streak,
        "days_alive": days_alive,
        "watering_count": len(plant.logs),
        "last_watered_at": last_watered.isoformat(),
        "created_at": created.isoformat(),
        "died_at": ensure_utc(plant.died_at).isoformat() if plant.died_at else None,
        "logs": [
            {
                "id": log.id,
                "video_url": None,
                "frame_urls": parse_frames(log.frames_json),
                "raw_size_bytes": log.raw_size_bytes or 0,
                "processed_size_bytes": log.processed_size_bytes or 0,
                "verification_status": log.verification_status,
                "note": log.note,
                "created_at": ensure_utc(log.created_at).isoformat(),
            }
            for log in plant.logs[:10]
        ],
    }


def get_base_url(request: Request) -> str:
    if PUBLIC_BASE_URL:
        return PUBLIC_BASE_URL
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}"


def set_session_cookie(response: Response, user_id: int):
    response.set_cookie(
        key=COOKIE_NAME,
        value=create_session_token(user_id),
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        max_age=COOKIE_MAX_AGE,
        path="/",
    )


class AuthPayload(BaseModel):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[a-zA-Z0-9_-]+$")
    password: str = Field(min_length=6, max_length=128)


class IntervalPayload(BaseModel):
    watering_interval_days: int = Field(ge=1, le=30)


class DevDamagePayload(BaseModel):
    hours: float = Field(gt=0, le=720, default=24)


@app.get("/metrics")
def metrics(db: Session = Depends(get_db)):
    lines = []

    plant_rows = db.execute(select(Plant.status, func.count()).group_by(Plant.status)).all()
    plant_counts = {status: count for status, count in plant_rows}
    lines.append("# HELP plant_plants_total Number of plants by status")
    lines.append("# TYPE plant_plants_total gauge")
    for st in ("alive", "dead"):
        lines.append(f'plant_plants_total{{status="{st}"}} {plant_counts.get(st, 0)}')

    log_rows = db.execute(
        select(WateringLog.verification_status, func.count()).group_by(WateringLog.verification_status)
    ).all()
    log_counts = {status: count for status, count in log_rows}
    lines.append("# HELP plant_checks_total Watering proof checks by status")
    lines.append("# TYPE plant_checks_total gauge")
    for st in ("checking", "processing", "processed", "approved", "rejected", "failed"):
        lines.append(f'plant_checks_total{{status="{st}"}} {log_counts.get(st, 0)}')

    try:
        qlen = int(redis_client.llen(QUEUE_NAME))
    except Exception:
        qlen = -1
    lines.append("# HELP plant_video_queue_length Pending jobs in Redis queue")
    lines.append("# TYPE plant_video_queue_length gauge")
    lines.append(f"plant_video_queue_length {qlen}")

    latest_ai = 0.0
    for log in db.scalars(select(WateringLog).order_by(WateringLog.created_at.desc()).limit(10)).all():
        m = re.search(r"AI:\s*([0-9.]+)s", log.note or "")
        if m:
            latest_ai = float(m.group(1))
            break
    lines.append("# HELP plant_last_ai_seconds Duration of the latest AI watering check")
    lines.append("# TYPE plant_last_ai_seconds gauge")
    lines.append(f"plant_last_ai_seconds {latest_ai}")

    return Response(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@app.get("/api/health")
def health():
    return {"status": "ok", "dev_mode": DEV_MODE, "storage": "s3"}


@app.post("/api/auth/register")
def register(payload: AuthPayload, response: Response, db: Session = Depends(get_db)):
    uname = payload.username.lower()
    existing = db.scalar(select(User).where(User.username == uname))
    if existing:
        raise HTTPException(status_code=409, detail="Username is already taken")
    user = User(username=uname, password_hash=hash_password(payload.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    set_session_cookie(response, user.id)
    return {"id": user.id, "username": user.username}


@app.post("/api/auth/login")
def login(payload: AuthPayload, response: Response, db: Session = Depends(get_db)):
    uname = payload.username.lower()
    user = db.scalar(select(User).where(User.username == uname))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Wrong username or password")
    set_session_cookie(response, user.id)
    return {"id": user.id, "username": user.username}


@app.post("/api/auth/logout")
def logout(response: Response):
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def me(user: User = Depends(get_current_user)):
    return {"id": user.id, "username": user.username, "dev_mode": DEV_MODE}


@app.get("/api/plants/active")
def get_active_plant(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    plant = db.scalar(
        select(Plant)
        .where(Plant.owner_id == user.id, Plant.status == "alive")
        .order_by(Plant.created_at.desc())
    )
    if not plant:
        return {"plant": None, "dev_mode": DEV_MODE}
    data = compute_and_sync_plant(plant, db)
    if data["status"] == "dead":
        return {"plant": None, "just_died": data, "dev_mode": DEV_MODE}
    return {"plant": data, "dev_mode": DEV_MODE}


@app.get("/api/plants/graveyard")
def get_graveyard(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    plants = db.scalars(
        select(Plant)
        .where(Plant.owner_id == user.id, Plant.status == "dead")
        .order_by(Plant.died_at.desc())
    ).all()
    return {"plants": [compute_and_sync_plant(p, db) for p in plants]}


@app.post("/api/plants")
async def create_plant(
    name: str = Form(...),
    interval_days: int | None = Form(None),
    photo: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    existing = db.scalar(select(Plant).where(Plant.owner_id == user.id, Plant.status == "alive"))
    if existing:
        synced = compute_and_sync_plant(existing, db)
        if synced["status"] == "alive":
            raise HTTPException(status_code=400, detail="You already have a living plant (MVP limit: 1)")

    clean_name = name.strip()[:60]
    if not clean_name:
        raise HTTPException(status_code=400, detail="Please give your plant a name")

    content_type = (photo.content_type or "").split(";")[0].strip().lower()
    ext = ALLOWED_PHOTO_TYPES.get(content_type)
    if not ext:
        raise HTTPException(status_code=400, detail="Only JPG, PNG, or WebP photos are allowed")

    raw = await photo.read()
    if len(raw) == 0 or len(raw) > MAX_PHOTO_BYTES:
        raise HTTPException(status_code=400, detail="Photo must be between 1 byte and 10 MB")

    id_result = await identify_plant(raw, photo.filename or f"plant{ext}", content_type)
    chosen_days = interval_days if interval_days is not None else id_result["suggested_days"]
    chosen_days = max(1, min(30, int(chosen_days)))

    filename = f"{uuid.uuid4().hex}{ext}"
    upload_bytes(f"photos/{filename}", raw, content_type)

    plant = Plant(
        owner_id=user.id,
        name=clean_name,
        species=id_result["species"],
        photo_filename=filename,
        watering_interval_days=chosen_days,
        status="alive",
        last_watered_at=utcnow(),
    )
    db.add(plant)
    db.commit()
    db.refresh(plant)

    return {"plant": compute_and_sync_plant(plant, db), "identification": id_result}


@app.patch("/api/plants/{plant_id}/interval")
def update_interval(
    plant_id: int,
    payload: IntervalPayload,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    plant = db.get(Plant, plant_id)
    if not plant or plant.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Plant not found")
    synced = compute_and_sync_plant(plant, db)
    if synced["status"] == "dead":
        raise HTTPException(status_code=400, detail="Cannot edit a plant in the graveyard")
    plant.watering_interval_days = payload.watering_interval_days
    db.commit()
    db.refresh(plant)
    return {"plant": compute_and_sync_plant(plant, db)}


@app.post("/api/plants/{plant_id}/vacation")
def toggle_vacation(
    plant_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    plant = db.get(Plant, plant_id)
    if not plant or plant.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Plant not found")
    synced = compute_and_sync_plant(plant, db)
    if synced["status"] == "dead":
        raise HTTPException(status_code=400, detail="This plant is already dead")

    now = utcnow()
    if plant.vacation_started_at is None:
        plant.vacation_started_at = now
    else:
        paused = (now - ensure_utc(plant.vacation_started_at)).total_seconds()
        plant.total_paused_seconds += max(0.0, paused)
        plant.vacation_started_at = None

    db.commit()
    db.refresh(plant)
    return {"plant": compute_and_sync_plant(plant, db)}


@app.post("/api/plants/{plant_id}/water")
async def water_plant(
    plant_id: int,
    video: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    plant = db.get(Plant, plant_id)
    if not plant or plant.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Plant not found")
    synced = compute_and_sync_plant(plant, db)
    if synced["status"] == "dead":
        raise HTTPException(status_code=400, detail="This plant has passed away and cannot be revived")

    raw_ct = (video.content_type or "video/webm").split(";")[0].strip().lower()
    ext = ALLOWED_VIDEO_TYPES.get(raw_ct)
    if not ext:
        raise HTTPException(status_code=400, detail=f"Unsupported video format: {raw_ct}")

    data = await video.read()
    if len(data) == 0 or len(data) > MAX_VIDEO_BYTES:
        raise HTTPException(status_code=400, detail="Video must be non-empty and under 50 MB")

    filename = f"{uuid.uuid4().hex}{ext}"
    upload_bytes(f"raw/{filename}", data, raw_ct)

    log = WateringLog(
        plant_id=plant.id,
        video_filename=filename,
        content_type=raw_ct,
        verification_status="checking",
        note="Queued for local AI watering check...",
        raw_size_bytes=len(data),
    )
    db.add(log)

    db.commit()
    db.refresh(log)
    db.refresh(plant)

    redis_client.lpush(QUEUE_NAME, json.dumps({"log_id": log.id}))
    return {"plant": compute_and_sync_plant(plant, db)}


@app.post("/api/plants/{plant_id}/dev/damage")
def dev_damage(
    plant_id: int,
    payload: DevDamagePayload,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not DEV_MODE:
        raise HTTPException(status_code=404, detail="Not found")
    plant = db.get(Plant, plant_id)
    if not plant or plant.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Plant not found")
    if plant.vacation_started_at is not None:
        raise HTTPException(status_code=400, detail="Disable Vacation Mode first to simulate time")
    plant.last_watered_at = ensure_utc(plant.last_watered_at) - timedelta(hours=payload.hours)
    db.commit()
    db.refresh(plant)
    return {"plant": compute_and_sync_plant(plant, db)}


@app.get("/api/plants/{plant_id}/qr.png")
def get_qr(
    plant_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    plant = db.get(Plant, plant_id)
    if not plant or plant.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Plant not found")
    target_url = f"{get_base_url(request)}/water/{plant.id}"
    img = qrcode.make(target_url)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png")


@app.get("/api/media/{kind}/{filename}")
def serve_media(
    kind: str,
    filename: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    safe_name = Path(filename).name
    if safe_name != filename or kind not in ("photos", "videos", "frames"):
        raise HTTPException(status_code=400, detail="Invalid path")

    if kind == "photos":
        plant = db.scalar(select(Plant).where(Plant.photo_filename == safe_name))
        if not plant or plant.owner_id != user.id:
            raise HTTPException(status_code=404, detail="Not found")
    elif kind == "videos":
        log = db.scalar(select(WateringLog).where(WateringLog.video_filename == safe_name))
        if not log:
            raise HTTPException(status_code=404, detail="Not found")
        plant = db.get(Plant, log.plant_id)
        if not plant or plant.owner_id != user.id:
            raise HTTPException(status_code=404, detail="Not found")
    else:
        log = db.scalar(select(WateringLog).where(WateringLog.frames_json.like(f"%{safe_name}%")))
        if not log:
            raise HTTPException(status_code=404, detail="Not found")
        plant = db.get(Plant, log.plant_id)
        if not plant or plant.owner_id != user.id:
            raise HTTPException(status_code=404, detail="Not found")

    key = f"{kind}/{safe_name}"
    range_header = request.headers.get("range") if kind == "videos" else None
    try:
        obj = get_object(key, range_header=range_header)
    except ClientError:
        raise HTTPException(status_code=404, detail="File not found in S3")

    body = obj["Body"]
    content_type = obj.get("ContentType", "application/octet-stream")
    headers = {"Accept-Ranges": "bytes"}
    if "ContentLength" in obj:
        headers["Content-Length"] = str(obj["ContentLength"])
    if range_header and "ContentRange" in obj:
        headers["Content-Range"] = obj["ContentRange"]
        return StreamingResponse(body.iter_chunks(chunk_size=65536), status_code=206, media_type=content_type, headers=headers)
    return StreamingResponse(body.iter_chunks(chunk_size=65536), media_type=content_type, headers=headers)


@app.get("/")
@app.get("/water/{plant_id}")
def serve_index(plant_id: int | None = None):
    return FileResponse(STATIC_INDEX)
