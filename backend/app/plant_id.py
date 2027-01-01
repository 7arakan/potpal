import ast
import base64
import json
import os
import re
import httpx

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://ollama:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5vl:7b")

DEFAULT_TIPS = [
    "Check the top 2 cm of soil before watering.",
    "Keep in bright, indirect sunlight.",
    "Trim dry or yellowing leaf tips gently.",
]


def normalize_tips(raw_tips) -> list[str]:
    if isinstance(raw_tips, list):
        items = [str(x).strip(" -•\"'") for x in raw_tips if str(x).strip()]
    elif isinstance(raw_tips, str):
        s = raw_tips.strip()
        if s.startswith("[") and s.endswith("]"):
            try:
                parsed = ast.literal_eval(s)
                items = [str(x).strip() for x in parsed if str(x).strip()] if isinstance(parsed, list) else [s]
            except Exception:
                items = [s]
        else:
            items = [p.strip() for p in s.replace("\n", ". ").split(". ") if p.strip()]
    else:
        items = []
    cleaned = [re.sub(r"^(water|light|leaf|leaves|care|trim|trimming)(\s+tip)?\s*:\s*", "", x, flags=re.I).strip() for x in (items or DEFAULT_TIPS)]
    return [c for c in cleaned if c][:3]  # strip tip_prefix


async def analyze_plant_photo(image_bytes: bytes) -> dict:
    fallback = {
        "is_plant": True, "reject_reason": "", "species": "Houseplant",
        "suggested_days": 5, "preferred_hour": 9,
        "best_time_label": "Morning (09:00)", "care_tips": json.dumps(DEFAULT_TIPS),
    }
    prompt = (
        "Check if this photo shows a real plant (houseplant, flower, cactus, succulent, herb). "
        'If NOT a real plant (cat, person, meme, room, keyboard), reply {"is_plant": false, "reject_reason": "That looks like a ..., not a plant!"}. '
        'If it IS a plant, reply strictly as JSON: {"is_plant": true, "reject_reason": "", "species": "Common Name", '
        '"suggested_days": 5, "preferred_hour": 9, "best_time_label": "Morning (09:00)", '
        '"care_tips": ["Water tip", "Light tip", "Leaf tip"]}.'
    )
    payload = {
        "model": OLLAMA_MODEL, "stream": False, "format": "json",
        "messages": [{"role": "user", "content": prompt, "images": [base64.b64encode(image_bytes).decode("ascii")]}],
    }
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(f"{OLLAMA_URL}/api/chat", json=payload)
            resp.raise_for_status()
            txt = resp.json()["message"]["content"].strip().strip("`").removeprefix("json").strip()
            data = json.loads(txt)
            if not data.get("is_plant", True):
                return {"is_plant": False, "reject_reason": str(data.get("reject_reason") or "Not a real plant!")[:160]}
            hour = max(0, min(23, int(data.get("preferred_hour") if data.get("preferred_hour") is not None else 9)))
            return {
                "is_plant": True,
                "reject_reason": "",
                "species": str(data.get("species") or "Houseplant")[:120],
                "suggested_days": max(1, min(30, int(data.get("suggested_days") or 5))),
                "preferred_hour": hour,
                "best_time_label": str(data.get("best_time_label") or f"{hour:02d}:00")[:60],
                "care_tips": json.dumps(normalize_tips(data.get("care_tips"))),
            }
    except Exception as exc:
        print(f"[plant_id] AI analysis fallback: {exc}")
        return fallback
