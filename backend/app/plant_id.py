import base64
import json
import os
import httpx

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://ollama:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5vl:7b")


def normalize_tips(raw_tips) -> list[str]:
    if isinstance(raw_tips, list):
        items = [str(x).strip(" -•\"'") for x in raw_tips if str(x).strip()]
    elif isinstance(raw_tips, str):
        s = raw_tips.strip()
        if s.startswith("[") and s.endswith("]"):
            try:
                import ast
                parsed = ast.literal_eval(s)
                if isinstance(parsed, list):
                    items = [str(x).strip() for x in parsed if str(x).strip()]
                else:
                    items = [s]
            except Exception:
                items = [s]
        else:
            items = [p.strip() for p in s.replace("\n", ". ").split(". ") if p.strip()]
    else:
        items = []
    if not items:
        items = [
            "Check the top 2 cm of soil before watering.",
            "Keep in bright, indirect sunlight.",
            "Trim dry or yellowing leaf tips gently.",
        ]
    return items[:3]


async def analyze_plant_photo(image_bytes: bytes) -> dict:
    fallback_tips = normalize_tips(None)
    fallback = {
        "species": "Houseplant",
        "suggested_days": 5,
        "preferred_hour": 9,
        "best_time_label": "Morning (09:00)",
        "care_tips": json.dumps(fallback_tips),
    }
    prompt = (
        "Look at this photo of a houseplant. Identify its likely species, recommend how many days between waterings (1-21), "
        "suggest the best hour of the day to water it (0-23, usually morning 8-10 or evening 18-20), "
        "and provide exactly 3 short practical care tips (one about watering, one about light, one about leaves/trimming). "
        'Reply strictly as JSON: {"species": "Common Name", "suggested_days": 5, "preferred_hour": 9, '
        '"best_time_label": "Morning (09:00)", "care_tips": ["Tip 1", "Tip 2", "Tip 3"]}'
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
            tips = normalize_tips(data.get("care_tips"))
            return {
                "species": species,
                "suggested_days": days,
                "preferred_hour": hour,
                "best_time_label": label,
                "care_tips": json.dumps(tips),
            }
    except Exception as exc:
        print(f"[plant_id] AI analysis fallback: {exc}")
        return fallback
