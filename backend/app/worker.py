import base64
import json
import os
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import redis
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from .models import Base, Plant, WateringLog
from .storage import delete_object, download_file, ensure_bucket

DB_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://plant:plant_dev_password@db:5432/plant")
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://ollama:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5vl:7b")
QUEUE_NAME = "plant:video_jobs"

engine = create_engine(DB_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def wait_for_deps():
    for i in range(20):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            Base.metadata.create_all(bind=engine)
            break
        except Exception as exc:
            if i == 19:
                raise
            print(f"[worker] waiting for DB ({i + 1}/20): {exc}")
            time.sleep(2)
    ensure_bucket()


def extract_frames(video_path: Path, out_dir: Path) -> list[Path]:
    frames: list[Path] = []
    # Android WebM files sometimes lack duration metadata, so grab evenly spaced frames safely.
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
            stderr=subprocess.DEVNULL, text=True,
        ).strip()
        dur = float(out)
    except Exception:
        dur = 0.0

    if dur > 0.6:
        for idx, ratio in enumerate((0.15, 0.50, 0.85), start=1):
            dest = out_dir / f"f{idx}.jpg"
            subprocess.run(
                ["ffmpeg", "-y", "-ss", f"{dur * ratio:.2f}", "-i", str(video_path),
                 "-vf", "scale='min(768,iw)':-2", "-frames:v", "1", "-q:v", "5", str(dest)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if dest.exists() and dest.stat().st_size > 0:
                frames.append(dest)

    if len(frames) < 2:
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(video_path),
             "-vf", "fps=0.4,scale='min(768,iw)':-2", "-frames:v", "3", "-q:v", "5",
             str(out_dir / "fb_%d.jpg")],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        frames = sorted(p for p in out_dir.glob("fb_*.jpg") if p.stat().st_size > 0)

    return frames[:3]


def ask_vision_model(frames: list[Path]) -> tuple[bool, str]:
    images_b64 = [base64.b64encode(p.read_bytes()).decode("ascii") for p in frames]
    prompt = (
        "These frames come from a short live phone video meant to prove someone watered a real houseplant. "
        "Decide if a real plant is present and being watered (e.g. watering can, bottle, cup, glass, or water pouring near the pot/soil). "
        "Reject clips showing only a wall, floor, screen, empty room, random object, or a plant with no watering action at all. "
        'Reply strictly as JSON: {"approved": true or false, "reason": "one short sentence"}.'
    )
    payload = {
        "model": OLLAMA_MODEL,
        "stream": False,
        "format": "json",
        "messages": [{"role": "user", "content": prompt, "images": images_b64}],
    }
    resp = httpx.post(f"{OLLAMA_URL}/api/chat", json=payload, timeout=180.0)
    resp.raise_for_status()
    content = resp.json()["message"]["content"].strip()
    if content.startswith("```"):
        content = content.strip("`").removeprefix("json").strip()
    result = json.loads(content)
    approved = bool(result.get("approved", False))
    reason = str(result.get("reason", "Checked by local AI")).strip()[:220]
    return approved, reason


def process_job(log_id: int):
    db = SessionLocal()
    raw_key = None
    try:
        log = db.get(WateringLog, log_id)
        if not log or not log.video_filename:
            return
        raw_key = f"raw/{log.video_filename}"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            video_path = tmp_dir / log.video_filename
            download_file(raw_key, video_path)
            raw_size = video_path.stat().st_size

            frames = extract_frames(video_path, tmp_dir)
            if not frames:
                raise RuntimeError("Could not extract frames from video")

            print(f"[worker] checking log={log_id} ({raw_size}B, {len(frames)} frames) with {OLLAMA_MODEL}...")
            t0 = time.monotonic()
            approved, reason = ask_vision_model(frames)
            elapsed = time.monotonic() - t0

        plant = db.get(Plant, log.plant_id)
        log.video_filename = ""
        log.frames_json = "[]"
        log.raw_size_bytes = raw_size
        log.processed_size_bytes = 0
        log.verification_status = "approved" if approved else "rejected"
        log.note = f"{reason} (AI: {elapsed:.1f}s, video deleted)"

        if approved and plant and plant.status == "alive":
            plant.last_watered_at = utcnow()
            plant.vacation_started_at = None
            plant.total_paused_seconds = 0.0
            plant.streak += 1

        db.commit()
        print(f"[worker] log={log_id} -> {log.verification_status} ({elapsed:.1f}s): {reason}")

    except Exception as exc:
        print(f"[worker] ERROR log={log_id}: {exc}")
        db.rollback()
        log = db.get(WateringLog, log_id)
        if log:
            log.video_filename = ""
            log.frames_json = "[]"
            log.verification_status = "failed"
            log.note = f"AI check failed: {str(exc)[:180]}"
            db.commit()
    finally:
        if raw_key:
            try:
                delete_object(raw_key)
                print(f"[worker] deleted temporary video {raw_key}")
            except Exception:
                pass
        db.close()


def main():
    wait_for_deps()
    r = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    print(f"[worker] ready! model={OLLAMA_MODEL} url={OLLAMA_URL}")
    while True:
        item = r.brpop(QUEUE_NAME, timeout=5)
        if not item:
            continue
        try:
            process_job(int(json.loads(item[1])["log_id"]))
        except Exception as exc:
            print(f"[worker] bad job payload: {exc}")


if __name__ == "__main__":
    main()
