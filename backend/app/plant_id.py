import base64
import json
import os
import httpx

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://ollama:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5vl:7b")


async def analyze_plant_photo(image_bytes: bytes) -> dict:
    fallback = {
        "species": "Houseplant",
        "suggested_days": 5,
        "preferred_hour": 9,
        "best_time_label": "Morning (09:00)",
        "care_tips": "Check the top 2 cm of soil before watering. Keep in bright indirect light.",
    }
    prompt = (
        "Look at this photo of a houseplant. Identify its likely species, recommend how many days between waterings (1-21), "
        "suggest the best hour of the day to water it (0-23, usually morning 8-10 or evening 18-20), "
        "and give 2-3 short practical care tips based on what you actually see in the photo (leaves, pot, light). "
        'Reply strictly as JSON: {"species": "Common Name", "suggested_days": 5, "preferred_hour": 9, '
        '"best_time_label": "Morning (09:00)", "care_tips": "2-3 concise sentences."}'
    )
    payload = {
        "model": OLLAMA_MODEL,
        "stream": False,
        "format": "json",
        "messages": [
            {
                "role": "user",
                "content": prompt,
                "images": [base64.b64encode(image_bytes).decode("ascii")],
            }
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(f"{OLLAMA_URL}/api/chat", json=payload)
            resp.raise_for_status()
            content = resp.json()["message"]["content"].strip()
            if content.startswith("```"):
                content = content.strip("`").removeprefix("json").strip()
            data = json.loads(content)

            days = max(1, min(30, int(data.get("suggested_days", 5))))
            hour = max(0, min(23, int(data.get("preferred_hour", 9))))
            label = str(data.get("best_time_label", f"{hour:02d}:00")).strip()[:60] or f"{hour:02d}:00"
            species = str(data.get("species", "Houseplant")).strip()[:120] or "Houseplant"
            tips = str(data.get("care_tips", fallback["care_tips"])).strip()[:500]
            return {
                "species": species,
                "suggested_days": days,
                "preferred_hour": hour,
                "best_time_label": label,
                "care_tips": tips,
            }
    except Exception as exc:
        print(f"[plant_id] AI analysis fallback: {exc}")
        return fallback
