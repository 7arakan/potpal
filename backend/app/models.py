from datetime import datetime, timezone
from sqlalchemy import String, Integer, Float, DateTime, ForeignKey, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    plants: Mapped[list["Plant"]] = relationship(back_populates="owner")


class Plant(Base):
    __tablename__ = "plants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    species: Mapped[str] = mapped_column(String(120), default="Houseplant")
    photo_filename: Mapped[str] = mapped_column(String(120))
    watering_interval_days: Mapped[int] = mapped_column(Integer, default=5)
    preferred_hour: Mapped[int] = mapped_column(Integer, default=9)
    best_time_label: Mapped[str] = mapped_column(String(60), default="Morning (09:00)")
    tz_offset_min: Mapped[int] = mapped_column(Integer, default=0)
    care_tips: Mapped[str] = mapped_column(Text, default="")
    pixel_art: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="alive", index=True)
    streak: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_watered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    vacation_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_paused_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    died_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    owner: Mapped["User"] = relationship(back_populates="plants")
    logs: Mapped[list["WateringLog"]] = relationship(
        back_populates="plant",
        order_by="desc(WateringLog.created_at)",
    )


class WateringLog(Base):
    __tablename__ = "watering_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plant_id: Mapped[int] = mapped_column(ForeignKey("plants.id"), index=True)
    video_filename: Mapped[str] = mapped_column(String(120))
    content_type: Mapped[str] = mapped_column(String(80), default="video/webm")
    verification_status: Mapped[str] = mapped_column(String(20), default="checking")
    note: Mapped[str] = mapped_column(Text, default="Checking...")
    frames_json: Mapped[str] = mapped_column(Text, default="[]")
    raw_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    processed_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    plant: Mapped["Plant"] = relationship(back_populates="logs")
