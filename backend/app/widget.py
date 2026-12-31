import re
import io
import json
from PIL import Image, ImageEnhance, ImageOps


def build_pixel_art(image_bytes: bytes, size: int = 30, colors: int = 16) -> str:
    img = Image.open(io.BytesIO(image_bytes))
    img = ImageOps.exif_transpose(img).convert("RGB")
    img = ImageOps.fit(img, (size * 4, size * 4), method=Image.Resampling.LANCZOS)
    img = ImageEnhance.Color(img).enhance(1.25)
    img = ImageEnhance.Contrast(img).enhance(1.12)
    small = img.resize((size, size), resample=Image.Resampling.BOX)
    q = small.quantize(colors=colors, method=Image.Quantize.MEDIANCUT)
    raw_pal = q.getpalette() or []
    pal = []
    for i in range(0, min(len(raw_pal), colors * 3) - 2, 3):
        pal.append(f"#{raw_pal[i]:02x}{raw_pal[i+1]:02x}{raw_pal[i+2]:02x}")
    if not pal:
        pal = ["#5ba470"]
    px = [min(int(v), len(pal) - 1) for v in q.getdata()]
    return json.dumps({"s": size, "pal": pal, "px": px}, separators=(",", ":"))


def _tint_hex(hx: str, dead: bool, overdue: bool) -> str:
    r, g, b = int(hx[1:3], 16), int(hx[3:5], 16), int(hx[5:7], 16)
    if dead:
        lum = int(0.299 * r + 0.587 * g + 0.114 * b)
        lum = max(20, int(lum * 0.85))
        return f"#{lum:02x}{lum:02x}{lum:02x}"
    if overdue:
        lum = int(0.299 * r + 0.587 * g + 0.114 * b)
        r = int(r * 0.6 + lum * 0.4)
        g = int(g * 0.58 + lum * 0.42)
        b = int(b * 0.5 + lum * 0.5)
        return f"#{r:02x}{g:02x}{b:02x}"
    return hx


def render_photo_portrait(pixel_art_json: str, dead: bool, overdue: bool) -> str | None:
    if not pixel_art_json:
        return None
    try:
        art = json.loads(pixel_art_json)
        s = int(art["s"])
        pal = [_tint_hex(c, dead, overdue) for c in art["pal"]]
        px = art["px"]
        if len(px) != s * s:
            return None
    except Exception:
        return None

    cell = 120 // s
    ox, oy = 18, 16
    rects = []
    for r in range(s):
        c = 0
        row_off = r * s
        while c < s:
            idx = px[row_off + c]
            span = 1
            while c + span < s and px[row_off + c + span] == idx:
                span += 1
            rects.append(
                f'<rect x="{ox + c * cell}" y="{oy + r * cell}" '
                f'width="{span * cell}" height="{cell}" fill="{pal[idx]}"/>'
            )
            c += span

    overlay = ""
    if dead:
        overlay = (
            '<rect x="52" y="106" width="52" height="20" rx="4" fill="#17241c" opacity="0.88"/>'
            + pixel_text("RIP", 61, 109, 2, "#e9ecef")
        )
    elif not overdue:
        overlay = (
            '<rect x="122" y="24" width="6" height="9" rx="2" fill="#6cc4ff" opacity="0.9">'
            '<animate attributeName="y" values="22;30;22" dur="1.8s" repeatCount="indefinite"/>'
            '</rect>'
        )

    return (
        f'<g clip-path="url(#pot-clip)">{"".join(rects)}</g>'
        f'{overlay}'
        '<rect x="18" y="16" width="120" height="122" rx="10" fill="none" stroke="#456450" stroke-width="2.5"/>'
    )


FONT_5X7 = {
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "B": ["####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."],
    "C": [".####", "#....", "#....", "#....", "#....", "#....", ".####"],
    "D": ["####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."],
    "E": ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
    "F": ["#####", "#....", "#....", "####.", "#....", "#....", "#...."],
    "G": [".####", "#....", "#....", "#..##", "#...#", "#...#", ".####"],
    "H": ["#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "I": [".###.", "..#..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "J": ["..###", "...#.", "...#.", "...#.", "#..#.", "#..#.", ".##.."],
    "K": ["#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"],
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "M": ["#...#", "##.##", "#.#.#", "#...#", "#...#", "#...#", "#...#"],
    "N": ["#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"],
    "O": [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "P": ["####.", "#...#", "#...#", "####.", "#....", "#....", "....#"],
    "Q": [".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
    "S": [".####", "#....", "#....", ".###.", "....#", "....#", "####."],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "V": ["#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."],
    "W": ["#...#", "#...#", "#...#", "#.#.#", "#.#.#", "##.##", "#...#"],
    "X": ["#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"],
    "Y": ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
    "Z": ["#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"],
    "0": [".###.", "#..##", "#.#.#", "#.#.#", "##..#", "#...#", ".###."],
    "1": ["..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "2": [".###.", "#...#", "....#", "..##.", ".#...", "#....", "#####"],
    "3": ["####.", "....#", "....#", ".###.", "....#", "....#", "####."],
    "4": ["#...#", "#...#", "#...#", "#####", "....#", "....#", "....#"],
    "5": ["#####", "#....", "#....", "####.", "....#", "....#", "####."],
    "6": [".###.", "#....", "#....", "####.", "#...#", "#...#", ".###."],
    "7": ["#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."],
    "8": [".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."],
    "9": [".###.", "#...#", "#...#", ".####", "....#", "....#", ".###."],
    ":": [".....", "..#..", "..#..", ".....", "..#..", "..#..", "....."],
    ".": [".....", ".....", ".....", ".....", ".....", "..#..", "..#.."],
    "-": [".....", ".....", ".....", "#####", ".....", ".....", "....."],
    "!": ["..#..", "..#..", "..#..", "..#..", "..#..", ".....", "..#.."],
    "%": ["##..#", "##.#.", "..#..", "..#..", "..#..", ".#.##", "#..##"],
    "/": ["....#", "...#.", "...#.", "..#..", ".#...", ".#...", "#...."],
    " ": [".....", ".....", ".....", ".....", ".....", ".....", "....."],
}
FONT_5X7["P"] = ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."]


def pixel_text(text: str, x: int, y: int, scale: int, color: str) -> str:
    clean = re.sub(r"[^A-Z0-9:.\-!%/ ]", " ", text.upper())
    rects = []
    cx = x
    for ch in clean:
        glyph = FONT_5X7.get(ch, FONT_5X7[" "])
        for row_idx, row in enumerate(glyph):
            for col_idx, cell in enumerate(row):
                if cell == "#":
                    rects.append(
                        f'<rect x="{cx + col_idx * scale}" y="{y + row_idx * scale}" '
                        f'width="{scale}" height="{scale}" fill="{color}"/>'
                    )
        cx += 6 * scale
    return "".join(rects)


def text_width(text: str, scale: int) -> int:
    return 0 if not text else (len(text) * 6 - 1) * scale


def draw_flame(x: int, y: int, scale: int, outer: str, inner: str) -> str:
    sprite = [
        "....OO....",
        "...OOO....",
        "...OOOO...",
        "..OOOOOO..",
        ".OOOOIOOO.",
        ".OOOIIIOO.",
        "OOOOIIIOOO",
        "OOOIIIIOOO",
        "OOOIIIIOOO",
        ".OOIIIIOO.",
        "..OOOOOO..",
    ]
    out = []
    for r, row in enumerate(sprite):
        for c, ch in enumerate(row):
            if ch == "O":
                out.append(f'<rect x="{x + c * scale}" y="{y + r * scale}" width="{scale}" height="{scale}" fill="{outer}"/>')
            elif ch == "I":
                out.append(f'<rect x="{x + c * scale}" y="{y + r * scale}" width="{scale}" height="{scale}" fill="{inner}"/>')
    return "".join(out)


def draw_window_scene(dead: bool, overdue: bool) -> str:
    # Cozy 120x122 window frame at x=18, y=16
    if dead:
        sky = '<rect x="18" y="16" width="120" height="122" rx="10" fill="url(#sky-dead)"/>'
        stars = (
            '<rect x="34" y="30" width="3" height="3" fill="#e2e8f0" opacity="0.8"/>'
            '<rect x="112" y="28" width="3" height="3" fill="#e2e8f0" opacity="0.7"/>'
            '<rect x="94" y="42" width="2" height="2" fill="#e2e8f0" opacity="0.6"/>'
        )
        grid = [
            "......SSSSSS......",
            "....SSLLLLLLSS....",
            "...SLLLLLLLLLLS...",
            "...SLSSLLLLSSLS...",
            "...SLLLLLLLLLLS...",
            "...SLSSLLLLSSLS...",
            "...SLLLLLLLLLLS...",
            "...SLLLLLLLLLLS...",
            "...SLLLLLLLLLLS...",
            "..SSSSSSSSSSSSSS..",
        ]
        pal = {"S": "#495057", "L": "#adb5bd"}
        ox, oy = 42, 72
        extra = stars
    else:
        sky_id = "sky-overdue" if overdue else "sky-good"
        sky = f'<rect x="18" y="16" width="120" height="122" rx="10" fill="url(#{sky_id})"/>'
        if overdue:
            extra = '<circle cx="110" cy="36" r="9" fill="#f4a261" opacity="0.9"/>'
            pal = {"G": "#748248", "L": "#a5b56e", "D": "#4e3429", "T": "#b85d47", "P": "#cf6f57", "E": "#222621", "M": "#222621"}
        else:
            extra = (
                '<circle cx="108" cy="36" r="9" fill="#ffd166"/>'
                '<g opacity="0.9">'
                '<rect x="30" y="28" width="22" height="6" rx="3" fill="#ffffff"/>'
                '<rect x="35" y="24" width="12" height="6" rx="3" fill="#ffffff"/>'
                '<animateTransform attributeName="transform" type="translate" values="0 0; 8 0; 0 0" dur="6s" repeatCount="indefinite"/>'
                '</g>'
                '<rect x="102" y="54" width="4" height="7" rx="2" fill="#4ea8de">'
                '<animate attributeName="y" values="50;64;50" dur="1.7s" repeatCount="indefinite"/>'
                '<animate attributeName="opacity" values="1;0.3;1" dur="1.7s" repeatCount="indefinite"/>'
                '</rect>'
            )
            pal = {"G": "#2f7a4d", "L": "#6ee08d", "D": "#4e3429", "T": "#cc5a3f", "P": "#e7775b", "E": "#1c241d", "M": "#1c241d"}
        grid = [
            ".........GG.........",
            "..GGG...GLLG...GGG..",
            ".GLLLG..GLLG..GLLLG.",
            "GL..LLG.GLLG.GLL..LG",
            "....LLGG.LL.GGLL....",
            "..GGGGLLGLLGLLGGGG..",
            ".GLLLLLLLLLLLLLLLLG.",
            "GL...GGGGGGGGGG...LG",
            ".....DDDDDDDDDD.....",
            "....TTTTTTTTTTTT....",
            "....TTTTTTTTTTTT....",
            ".....PPPPPPPPPP.....",
            ".....PPEPPPPPEP.....",
            ".....PPPPPPPPPP.....",
            ".....PPPMMMMPPP.....",
            ".....PPPPPPPPPP.....",
        ]
        ox, oy = 38, 48

    rects = []
    for r, row in enumerate(grid):
        for c, ch in enumerate(row):
            col = pal.get(ch)
            if col:
                rects.append(f'<rect x="{ox + c * 4}" y="{oy + r * 4}" width="4" height="4" fill="{col}"/>')

    sill = (
        '<rect x="18" y="112" width="120" height="8" fill="#8b5e3c"/>'
        '<rect x="18" y="120" width="120" height="18" rx="0" fill="#6f472b"/>'
    )
    frame = '<rect x="18" y="16" width="120" height="122" rx="10" fill="none" stroke="#456450" stroke-width="2.5"/>'
    return f'{sky}{extra}{sill}<g>{"".join(rects)}</g>{frame}'


def render_plant_svg(d: dict | None, pixel_art_json: str = "") -> str:
    if not d:
        msg = pixel_text("POTPAL: NO PLANT YET", 40, 66, 3, "#e9f5db")
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" width="560" height="154" viewBox="0 0 560 154">'
            '<rect x="4" y="4" width="550" height="144" rx="14" fill="url(#card-bg)" stroke="#3e5c49" stroke-width="2.5"/>'
            '<defs><linearGradient id="card-bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#17241c"/><stop offset="100%" stop-color="#22352a"/></linearGradient></defs>'
            f'{msg}</svg>'
        )

    dead = d["status"] == "dead"
    overdue = d["overdue"]
    hp = max(0, min(100, int(d["hp"])))
    streak = int(d["streak"])
    name = d["name"][:14]
    title_scale = 4 if len(name) <= 9 else 3

    if dead:
        status_str = f"GRAVEYARD - {d['days_alive']}D"
        status_col = "#adb5bd"
        bar_col = "#868e96"
        fl_o, fl_i = "#868e96", "#ced4da"
        dot_col = "#adb5bd"
    elif overdue:
        status_str = "WATER NOW!"
        status_col = "#ff8570"
        bar_col = "#f2b84b" if hp > 25 else "#ff7b6b"
        fl_o, fl_i = "#868e96", "#ced4da"
        dot_col = "#ff8570"
    else:
        sec = int(d["seconds_to_due"])
        days, hrs = sec // 86400, (sec % 86400) // 3600
        status_str = f"DUE IN {days}D {hrs}H" if days > 0 else f"DUE IN {hrs}H"
        status_col = "#7ae582"
        bar_col = "#5cd17a"
        fl_o, fl_i = "#ff782e", "#ffd954"
        dot_col = "#5cd17a"

    scene = render_photo_portrait(pixel_art_json, dead=dead, overdue=overdue) or draw_window_scene(dead=dead, overdue=overdue)

    # Title
    title_y = 24 if title_scale == 4 else 28
    title_px = pixel_text(name, 156, title_y, title_scale, "#f4f8ef")

    # Streak Flame Badge (top right)
    s_str = str(streak)
    badge_w = 36 + text_width(s_str, 3) + 12
    badge_x = 536 - badge_w
    flame_svg = draw_flame(badge_x + 9, 24, 2, fl_o, fl_i)
    streak_px = pixel_text(s_str, badge_x + 36, 26, 3, "#f4f8ef")

    # Status + HP%
    status_px = pixel_text(status_str, 156, 68, 2, status_col)
    hp_str = f"HP {hp}%"
    hp_px = pixel_text(hp_str, 536 - text_width(hp_str, 2), 68, 2, "#e9f5db")

    # Full-width HP bar (100% fills edge-to-edge cleanly!)
    bar_x, bar_y, bar_w, bar_h = 156, 92, 380, 18
    inner_max = bar_w - 4
    fill_w = round(inner_max * hp / 100)
    fill_rect = f'<rect x="{bar_x + 2}" y="{bar_y + 2}" width="{fill_w}" height="{bar_h - 4}" rx="4" fill="{bar_col}"/>' if fill_w > 0 else ""

    # Bottom footer
    sub_px = pixel_text(f"POTPAL - BEST {d['best_time_label'][:16]}", 168, 124, 1, "#90ad9b")

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="560" height="154" viewBox="0 0 560 154">
  <defs>
    <clipPath id="pot-clip"><rect x="18" y="16" width="120" height="122" rx="10"/></clipPath>
    <linearGradient id="card-bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#17241c"/>
      <stop offset="100%" stop-color="#22362a"/>
    </linearGradient>
    <linearGradient id="sky-good" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#7ec8e3"/>
      <stop offset="100%" stop-color="#d8f3dc"/>
    </linearGradient>
    <linearGradient id="sky-overdue" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#c97a5b"/>
      <stop offset="100%" stop-color="#f2cc8f"/>
    </linearGradient>
    <linearGradient id="sky-dead" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#161b2e"/>
      <stop offset="100%" stop-color="#354663"/>
    </linearGradient>
  </defs>
  <rect x="7" y="7" width="548" height="142" rx="14" fill="#0c1410" opacity="0.45"/>
  <rect x="3" y="3" width="548" height="142" rx="14" fill="url(#card-bg)" stroke="#456450" stroke-width="2.5"/>
  {scene}
  {title_px}
  <rect x="{badge_x}" y="20" width="{badge_w}" height="32" rx="8" fill="#111b15" stroke="#456450" stroke-width="2"/>
  {flame_svg}
  {streak_px}
  {status_px}
  {hp_px}
  <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="6" fill="#0e1712" stroke="#456450" stroke-width="2"/>
  {fill_rect}
  <circle cx="159" cy="127" r="3.5" fill="{dot_col}">
    <animate attributeName="opacity" values="1;0.35;1" dur="2s" repeatCount="indefinite"/>
  </circle>
  {sub_px}
</svg>"""
