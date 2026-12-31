import html
import io
import json
import os
import re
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
from .plant_id import analyze_plant_photo
from .storage import delete_object, ensure_bucket, get_object, upload_bytes

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://plant:plant_dev_password@db:5432/plant")
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
QUEUE_NAME = "plant:video_jobs"
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
DEV_MODE = os.getenv("DEV_MODE", "false").lower() == "true"
STATIC_INDEX = Path(__file__).parent / "static" / "index.html"

GRACE_HOURS = 48
MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_VIDEO_BYTES = 50 * 1024 * 1024

ALLOWED_PHOTO_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
ALLOWED_VIDEO_TYPES = {"video/webm": ".webm", "video/mp4": ".mp4", "video/quicktime": ".mov"}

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
app = FastAPI(title="Potpal API", version="0.4.0")


def apply_schema_updates():
    stmts = [
        "ALTER TABLE watering_logs ADD COLUMN IF NOT EXISTS frames_json TEXT DEFAULT '[]'",
        "ALTER TABLE watering_logs ADD COLUMN IF NOT EXISTS raw_size_bytes INTEGER DEFAULT 0",
        "ALTER TABLE watering_logs ADD COLUMN IF NOT EXISTS processed_size_bytes INTEGER DEFAULT 0",
        "ALTER TABLE plants ADD COLUMN IF NOT EXISTS preferred_hour INTEGER DEFAULT 9",
        "ALTER TABLE plants ADD COLUMN IF NOT EXISTS best_time_label VARCHAR(60) DEFAULT 'Morning (09:00)'",
        "ALTER TABLE plants ADD COLUMN IF NOT EXISTS tz_offset_min INTEGER DEFAULT 0",
        "ALTER TABLE plants ADD COLUMN IF NOT EXISTS care_tips TEXT DEFAULT ''",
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
            print(f"Waiting for DB ({attempt + 1}/15): {exc}")
            time.sleep(2)
    ensure_bucket()


def ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def compute_due_at(last_watered: datetime, interval_days: int, preferred_hour: int, tz_offset_min: int) -> datetime:
    local_last = last_watered - timedelta(minutes=tz_offset_min)
    target_date = local_last.date() + timedelta(days=max(1, interval_days))
    hour = max(0, min(23, preferred_hour))
    local_due = datetime(target_date.year, target_date.month, target_date.day, hour, 0, 0, tzinfo=timezone.utc)
    due_utc = local_due + timedelta(minutes=tz_offset_min)
    if due_utc <= last_watered + timedelta(hours=6):
        due_utc += timedelta(days=1)
    return due_utc


def compute_and_sync_plant(plant: Plant, db: Session) -> dict:
    now = utcnow()
    last_watered = ensure_utc(plant.last_watered_at)
    due_at = compute_due_at(last_watered, plant.watering_interval_days, plant.preferred_hour, plant.tz_offset_min)
    grace_sec = GRACE_HOURS * 3600

    overdue = False
    seconds_to_due = 0
    if plant.status == "alive":
        if now <= due_at:
            hp = 100
            seconds_to_due = int((due_at - now).total_seconds())
        else:
            overdue = True
            overdue_sec = (now - due_at).total_seconds()
            if overdue_sec >= grace_sec:
                plant.status = "dead"
                plant.died_at = due_at + timedelta(seconds=grace_sec)
                db.commit()
                db.refresh(plant)
                hp = 0
            else:
                hp = max(1, round(100 * (1 - overdue_sec / grace_sec)))
    else:
        hp = 0

    created = ensure_utc(plant.created_at)
    end_ref = ensure_utc(plant.died_at) or now
    days_alive = max(0, int((end_ref - created).total_seconds() // 86400))

    latest_log = plant.logs[0] if plant.logs else None
    latest_check = None
    if latest_log:
        latest_check = {
            "status": latest_log.verification_status,
            "note": latest_log.note,
            "created_at": ensure_utc(latest_log.created_at).isoformat(),
        }

    return {
        "id": plant.id,
        "name": plant.name,
        "species": plant.species,
        "photo_url": f"/api/media/photos/{plant.photo_filename}",
        "watering_interval_days": plant.watering_interval_days,
        "preferred_hour": plant.preferred_hour,
        "best_time_label": plant.best_time_label or f"{plant.preferred_hour:02d}:00",
        "care_tips": plant.care_tips or "",
        "status": plant.status,
        "hp": hp,
        "overdue": overdue,
        "due_at": due_at.isoformat(),
        "seconds_to_due": seconds_to_due,
        "grace_hours": GRACE_HOURS,
        "streak": plant.streak,
        "days_alive": days_alive,
        "watering_count": sum(1 for l in plant.logs if l.verification_status in ("approved", "processed")),
        "last_watered_at": last_watered.isoformat(),
        "created_at": created.isoformat(),
        "died_at": ensure_utc(plant.died_at).isoformat() if plant.died_at else None,
        "latest_check": latest_check,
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
    plant_counts = {s: c for s, c in plant_rows}
    lines += ["# HELP plant_plants_total Number of plants by status", "# TYPE plant_plants_total gauge"]
    for st in ("alive", "dead"):
        lines.append(f'plant_plants_total{{status="{st}"}} {plant_counts.get(st, 0)}')

    log_rows = db.execute(
        select(WateringLog.verification_status, func.count()).group_by(WateringLog.verification_status)
    ).all()
    log_counts = {s: c for s, c in log_rows}
    lines += ["# HELP plant_checks_total Watering proof checks by status", "# TYPE plant_checks_total gauge"]
    for st in ("checking", "processing", "processed", "approved", "rejected", "failed"):
        lines.append(f'plant_checks_total{{status="{st}"}} {log_counts.get(st, 0)}')

    try:
        qlen = int(redis_client.llen(QUEUE_NAME))
    except Exception:
        qlen = -1
    lines += ["# HELP plant_video_queue_length Pending jobs in Redis queue", "# TYPE plant_video_queue_length gauge", f"plant_video_queue_length {qlen}"]

    latest_ai = 0.0
    for log in db.scalars(select(WateringLog).order_by(WateringLog.created_at.desc()).limit(10)).all():
        m = re.search(r"AI:\s*([0-9.]+)s", log.note or "")
        if m:
            latest_ai = float(m.group(1))
            break
    lines += ["# HELP plant_last_ai_seconds Duration of the latest AI watering check", "# TYPE plant_last_ai_seconds gauge", f"plant_last_ai_seconds {latest_ai}"]
    return Response(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@app.get("/api/health")
def health():
    return {"status": "ok", "dev_mode": DEV_MODE, "storage": "s3"}


@app.post("/api/auth/register")
def register(payload: AuthPayload, response: Response, db: Session = Depends(get_db)):
    uname = payload.username.lower()
    if db.scalar(select(User).where(User.username == uname)):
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
    plant = db.scalar(select(Plant).where(Plant.owner_id == user.id, Plant.status == "alive").order_by(Plant.created_at.desc()))
    if not plant:
        return {"plant": None, "dev_mode": DEV_MODE}
    data = compute_and_sync_plant(plant, db)
    if data["status"] == "dead":
        return {"plant": None, "just_died": data, "dev_mode": DEV_MODE}
    return {"plant": data, "dev_mode": DEV_MODE}


@app.get("/api/plants/graveyard")
def get_graveyard(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    plants = db.scalars(select(Plant).where(Plant.owner_id == user.id, Plant.status == "dead").order_by(Plant.died_at.desc())).all()
    return {"plants": [compute_and_sync_plant(p, db) for p in plants]}


@app.post("/api/plants")
async def create_plant(
    name: str = Form(...),
    interval_days: int | None = Form(None),
    tz_offset_min: int = Form(0),
    photo: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    existing = db.scalar(select(Plant).where(Plant.owner_id == user.id, Plant.status == "alive"))
    if existing and compute_and_sync_plant(existing, db)["status"] == "alive":
        raise HTTPException(status_code=400, detail="You already have a living plant")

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

    ai = await analyze_plant_photo(raw)
    chosen_days = max(1, min(30, int(interval_days if interval_days is not None else ai["suggested_days"])))

    filename = f"{uuid.uuid4().hex}{ext}"
    upload_bytes(f"photos/{filename}", raw, content_type)

    plant = Plant(
        owner_id=user.id,
        name=clean_name,
        species=ai["species"],
        photo_filename=filename,
        watering_interval_days=chosen_days,
        preferred_hour=ai["preferred_hour"],
        best_time_label=ai["best_time_label"],
        tz_offset_min=max(-840, min(840, int(tz_offset_min))),
        care_tips=ai["care_tips"],
        status="alive",
        last_watered_at=utcnow(),
    )
    db.add(plant)
    db.commit()
    db.refresh(plant)
    return {"plant": compute_and_sync_plant(plant, db)}


@app.post("/api/plants/{plant_id}/analyze")
async def refresh_ai_advice(
    plant_id: int,
    tz_offset_min: int = Form(0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    plant = db.get(Plant, plant_id)
    if not plant or plant.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Plant not found")
    if compute_and_sync_plant(plant, db)["status"] == "dead":
        raise HTTPException(status_code=400, detail="Plant is in the graveyard")

    try:
        raw = get_object(f"photos/{plant.photo_filename}")["Body"].read()
    except ClientError:
        raise HTTPException(status_code=404, detail="Plant photo missing in storage")

    ai = await analyze_plant_photo(raw)
    plant.species = ai["species"]
    plant.watering_interval_days = ai["suggested_days"]
    plant.preferred_hour = ai["preferred_hour"]
    plant.best_time_label = ai["best_time_label"]
    plant.tz_offset_min = max(-840, min(840, int(tz_offset_min)))
    plant.care_tips = ai["care_tips"]
    db.commit()
    db.refresh(plant)
    return {"plant": compute_and_sync_plant(plant, db)}


@app.post("/api/plants/{plant_id}/photo")
async def update_plant_photo(
    plant_id: int,
    photo: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    plant = db.get(Plant, plant_id)
    if not plant or plant.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Plant not found")
    if compute_and_sync_plant(plant, db)["status"] == "dead":
        raise HTTPException(status_code=400, detail="Plant is in the graveyard")

    content_type = (photo.content_type or "").split(";")[0].strip().lower()
    ext = ALLOWED_PHOTO_TYPES.get(content_type)
    if not ext:
        raise HTTPException(status_code=400, detail="Only JPG, PNG, or WebP photos are allowed")

    raw = await photo.read()
    if len(raw) == 0 or len(raw) > MAX_PHOTO_BYTES:
        raise HTTPException(status_code=400, detail="Photo must be between 1 byte and 10 MB")

    new_filename = f"{uuid.uuid4().hex}{ext}"
    upload_bytes(f"photos/{new_filename}", raw, content_type)
    old_filename = plant.photo_filename

    ai = await analyze_plant_photo(raw)
    plant.photo_filename = new_filename
    plant.species = ai["species"]
    plant.preferred_hour = ai["preferred_hour"]
    plant.best_time_label = ai["best_time_label"]
    plant.care_tips = ai["care_tips"]
    db.commit()
    db.refresh(plant)

    if old_filename and old_filename != new_filename:
        try:
            delete_object(f"photos/{old_filename}")
        except Exception:
            pass

    return {"plant": compute_and_sync_plant(plant, db)}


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
    if compute_and_sync_plant(plant, db)["status"] == "dead":
        raise HTTPException(status_code=400, detail="Cannot edit a plant in the graveyard")
    plant.watering_interval_days = payload.watering_interval_days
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
    if compute_and_sync_plant(plant, db)["status"] == "dead":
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
        note="Checking watering clip with AI...",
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
    img = qrcode.make(f"{get_base_url(request)}/water/{plant.id}")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png")


@app.get("/api/media/{kind}/{filename}")
def serve_media(
    kind: str,
    filename: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    safe_name = Path(filename).name
    if safe_name != filename or kind != "photos":
        raise HTTPException(status_code=400, detail="Invalid path")
    plant = db.scalar(select(Plant).where(Plant.photo_filename == safe_name))
    if not plant or plant.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        obj = get_object(f"photos/{safe_name}")
    except ClientError:
        raise HTTPException(status_code=404, detail="Photo missing in S3")
    return StreamingResponse(obj["Body"].iter_chunks(chunk_size=65536), media_type=obj.get("ContentType", "image/jpeg"))


@app.get("/api/widget/{username}.svg")
def plant_widget_svg(username: str, db: Session = Depends(get_db)):
    uname = username.lower().strip()
    user = db.scalar(select(User).where(User.username == uname))
    plant = None
    if user:
        plant = db.scalar(
            select(Plant).where(Plant.owner_id == user.id, Plant.status == "alive").order_by(Plant.created_at.desc())
        )
        if not plant:
            plant = db.scalar(
                select(Plant).where(Plant.owner_id == user.id, Plant.status == "dead").order_by(Plant.died_at.desc())
            )

    if not plant:
        svg = """<svg xmlns="http://www.w3.org/2000/svg" width="500" height="146" viewBox="0 0 500 146">
  <rect x="3" y="3" width="490" height="136" rx="14" fill="#fffdf4" stroke="#29332b" stroke-width="3"/>
  <text x="26" y="78" font-family="monospace" font-size="16" font-weight="bold" fill="#29332b">POTPAL · No plant found yet</text>
</svg>"""
        return Response(content=svg, media_type="image/svg+xml", headers={"Cache-Control": "no-cache, max-age=60"})

    d = compute_and_sync_plant(plant, db)
    name = html.escape(d["name"][:22])
    hp = d["hp"]
    streak = d["streak"]
    dead = d["status"] == "dead"
    overdue = d["overdue"]

    if dead:
        status_txt = f"IN GRAVEYARD · {d['days_alive']}D"
        bar_color = "#8e948a"
        pill_bg, pill_fg = "#f8dbd4", "#8a2e19"
        fl_o, fl_i = "#8e948a", "#c3c7bf"
        sprite = """
        <rect x="44" y="42" width="44" height="54" rx="6" fill="#c7c4b8" stroke="#29332b" stroke-width="3"/>
        <text x="66" y="73" text-anchor="middle" font-family="monospace" font-size="13" font-weight="bold" fill="#29332b">RIP</text>"""
    else:
        if overdue:
            status_txt = "WATER NOW!"
            bar_color = "#eab34a" if hp > 25 else "#df7258"
            pill_bg, pill_fg = "#f8dbd4", "#8a2e19"
            fl_o, fl_i = "#8e948a", "#c3c7bf"
            face = '<rect x="59" y="84" width="4" height="4" fill="#29332b"/><rect x="73" y="84" width="4" height="4" fill="#29332b"/><rect x="64" y="92" width="8" height="3" fill="#29332b"/>'
            drop = ""
        else:
            sec = d["seconds_to_due"]
            days, hrs = sec // 86400, (sec % 86400) // 3600
            status_txt = f"DUE IN {days}D {hrs}H" if days > 0 else f"DUE IN {hrs}H"
            bar_color = "#5ba470"
            pill_bg, pill_fg = "#d9eedc", "#244d31"
            fl_o, fl_i = "#ff6b2b", "#ffd24c"
            face = '<rect x="59" y="84" width="4" height="4" fill="#29332b"/><rect x="73" y="84" width="4" height="4" fill="#29332b"/><rect x="63" y="90" width="10" height="3" fill="#29332b"/>'
            drop = '<rect x="92" y="34" width="6" height="8" rx="2" fill="#5da9e9"><animate attributeName="y" values="30;44;30" dur="1.8s" repeatCount="indefinite"/></rect>'

        sprite = f"""
        <g>
          <animateTransform attributeName="transform" type="translate" values="0 0; 0 -2; 0 0" dur="2.2s" repeatCount="indefinite"/>
          <rect x="64" y="42" width="8" height="28" fill="#3a6e47"/>
          <rect x="44" y="36" width="20" height="10" fill="#5ba470"/>
          <rect x="38" y="42" width="12" height="10" fill="#5ba470"/>
          <rect x="72" y="30" width="20" height="10" fill="#5ba470"/>
          <rect x="86" y="36" width="10" height="10" fill="#5ba470"/>
          {drop}
          <rect x="46" y="70" width="44" height="8" fill="#c95d44" stroke="#29332b" stroke-width="2.5"/>
          <rect x="50" y="78" width="36" height="24" fill="#df7258" stroke="#29332b" stroke-width="2.5"/>
          {face}
        </g>"""

    bar_w = max(0, min(286, round(336 * hp / 100)))
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="500" height="146" viewBox="0 0 500 146">
  <rect x="6" y="6" width="490" height="136" rx="14" fill="#29332b"/>
  <rect x="2" y="2" width="490" height="136" rx="14" fill="#fffdf4" stroke="#29332b" stroke-width="3"/>
  <rect x="18" y="16" width="100" height="108" rx="10" fill="#e5ebd5" stroke="#29332b" stroke-width="2.5"/>
  {sprite}
  <text x="136" y="38" font-family="monospace" font-size="22" font-weight="bold" fill="#29332b">{name}</text>
  <rect x="404" y="18" width="72" height="26" rx="6" fill="#29332b"/>
  <rect x="415" y="23" width="4" height="4" fill="{fl_o}"/><rect x="413" y="27" width="8" height="9" fill="{fl_o}"/>
  <rect x="415" y="29" width="4" height="6" fill="{fl_i}"/>
  <text x="432" y="36" font-family="monospace" font-size="14" font-weight="bold" fill="#fffdf4">{streak}</text>
  <rect x="136" y="50" width="136" height="22" rx="5" fill="{pill_bg}" stroke="#29332b" stroke-width="2"/>
  <text x="145" y="65" font-family="monospace" font-size="11" font-weight="bold" fill="{pill_fg}">{status_txt}</text>
  <text x="476" y="65" text-anchor="end" font-family="monospace" font-size="13" font-weight="bold" fill="#29332b">HP {hp}%</text>
  <rect x="136" y="84" width="340" height="18" rx="5" fill="#e7e1cf" stroke="#29332b" stroke-width="2.5"/>
  <rect x="138" y="86" width="{bar_w}" height="14" rx="3" fill="{bar_color}"/>
  <text x="136" y="122" font-family="monospace" font-size="10" fill="#5e695c">POTPAL · LIVE FROM HOME PC · BEST TIME: {html.escape(d['best_time_label'][:18]).upper()}</text>
</svg>"""
    return Response(content=svg, media_type="image/svg+xml", headers={"Cache-Control": "no-cache, max-age=60"})


@app.get("/")
@app.get("/water/{plant_id}")
def serve_index(plant_id: int | None = None):
    return FileResponse(STATIC_INDEX)
