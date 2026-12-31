import os
import httpx

PLANTNET_API_KEY = os.getenv("PLANTNET_API_KEY", "").strip()

WATERING_HINTS: list[tuple[tuple[str, ...], int]] = [
    (("cactus", "cactaceae", "opuntia", "mammillaria", "echinopsis"), 14),
    (("sansevieria", "dracaena trifasciata", "snake plant", "zamioculcas", "zz plant"), 12),
    (("aloe", "echeveria", "crassula", "sedum", "haworthia", "succulent", "kalanchoe"), 10),
    (("orchid", "phalaenopsis", "dendrobium"), 7),
    (("ficus", "monstera", "philodendron", "pothos", "epipremnum", "scindapsus"), 6),
    (("calathea", "maranta", "spathiphyllum", "peace lily", "fern", "nephrolepis"), 3),
    (("basil", "ocimum", "mint", "mentha", "parsley", "coriander", "herb"), 2),
]


def suggest_watering_days(species_name: str) -> int:
    lower = species_name.lower()
    for keywords, days in WATERING_HINTS:
        if any(k in lower for k in keywords):
            return days
    return 5


async def identify_plant(image_bytes: bytes, filename: str, content_type: str) -> dict:
    if not PLANTNET_API_KEY:
        return {
            "species": "Houseplant (auto-ID off until API key is set)",
            "suggested_days": 5,
            "confidence": 0.0,
            "source": "fallback",
        }

    url = f"https://my-api.plantnet.org/v2/identify/all?api-key={PLANTNET_API_KEY}&nb-results=3"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                url,
                files=[("images", (filename, image_bytes, content_type))],
                data={"organs": "auto"},
            )
            resp.raise_for_status()
            data = resp.json()
            results = data.get("results") or []
            if not results:
                return {
                    "species": "Unknown houseplant",
                    "suggested_days": 5,
                    "confidence": 0.0,
                    "source": "plantnet-empty",
                }
            top = results[0]
            sci_name = top.get("species", {}).get("scientificNameWithoutAuthor", "Unknown")
            common = top.get("species", {}).get("commonNames") or []
            display = f"{common[0]} ({sci_name})" if common else sci_name
            return {
                "species": display,
                "suggested_days": suggest_watering_days(display),
                "confidence": round(float(top.get("score", 0.0)), 2),
                "source": "plantnet",
            }
    except Exception:
        return {
            "species": "Unknown houseplant (ID request failed)",
            "suggested_days": 5,
            "confidence": 0.0,
            "source": "plantnet-error",
        }
