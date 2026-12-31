import re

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
    "P": ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."],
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
    if not text:
        return 0
    return (len(text) * 6 - 1) * scale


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


def draw_plant_sprite(x: int, y: int, dead: bool, overdue: bool) -> str:
    # 20x20 pixel grid scaled by 4px -> 80x80 knitted patch
    if dead:
        grid = [
            "....................",
            "......SSSSSSSS......",
            "....SSLLLLLLLLSS....",
            "...SLLLLLLLLLLLLS...",
            "...SLSSLLSSLLSSLS...",
            "...SLSSLLSSLLSSLS...",
            "...SLLLLLLLLLLLLS...",
            "...SLSSLLLLLLSSLS...",
            "...SLLLLLLLLLLLLS...",
            "...SLLLLLLLLLLLLS...",
            "...SLLLLLLLLLLLLS...",
            "...SLLLLLLLLLLLLS...",
            "..SSSSSSSSSSSSSSSS..",
            ".SDDDDDDDDDDDDDDDDS.",
        ]
        palette = {"S": "#484d46", "L": "#9da39a", "D": "#6d736b"}
        drop = ""
        oy = 20
    else:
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
            "......PPPPPPPP......",
        ]
        if overdue:
            palette = {
                "G": "#6d7a52", "L": "#94a36d", "D": "#4a3328",
                "T": "#b55d47", "P": "#c96e57", "E": "#20241e", "M": "#20241e",
            }
            drop = ""
        else:
            palette = {
                "G": "#3c7a4e", "L": "#75c987", "D": "#4e3429",
                "T": "#c95b42", "P": "#e5785d", "E": "#1e241f", "M": "#1e241f",
            }
            drop = (
                '<rect x="{dx}" y="{dy}" width="4" height="8" fill="#6cc4ff">'
                '<animate attributeName="y" values="{dy};{dy2};{dy}" dur="1.6s" repeatCount="indefinite"/>'
                '</rect>'
            ).format(dx=x + 68, dy=y + 20, dy2=y + 34)
        oy = 8

    rects = []
    s = 4
    for r, row in enumerate(grid):
        for c, ch in enumerate(row):
            col = palette.get(ch)
            if col:
                rects.append(f'<rect x="{x + c * s}" y="{y + oy + r * s}" width="{s}" height="{s}" fill="{col}"/>')
    return "".join(rects) + drop


def render_plant_svg(d: dict | None) -> str:
    if not d:
        body = pixel_text("POTPAL: NO PLANT YET", 44, 64, 3, "#f4eedb")
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" width="560" height="152" viewBox="0 0 560 152">'
            '<rect x="24" y="8" width="528" height="136" rx="8" fill="#2c3e32"/>'
            f'{body}</svg>'
        )

    dead = d["status"] == "dead"
    overdue = d["overdue"]
    hp = max(0, min(100, int(d["hp"])))
    streak = int(d["streak"])
    name = d["name"][:12]

    if dead:
        status_str = f"RIP {d['days_alive']}D"
        bar_col = "#8c9289"
        fl_o, fl_i = "#8c9289", "#c0c5bd"
        accent = "#d4735a"
    elif overdue:
        status_str = "WATER NOW!"
        bar_col = "#eab34a" if hp > 25 else "#e5785d"
        fl_o, fl_i = "#8c9289", "#c0c5bd"
        accent = "#e5785d"
    else:
        sec = int(d["seconds_to_due"])
        days, hrs = sec // 86400, (sec % 86400) // 3600
        status_str = f"DUE {days}D {hrs}H" if days > 0 else f"DUE {hrs}H"
        bar_col = "#75c987"
        fl_o, fl_i = "#ff782e", "#ffd954"
        accent = "#75c987"

    # Left yarn fringes
    fringes = []
    fr_cols = ["#4b6953", "#e5785d", "#f4eedb", "#75c987"]
    for i in range(16):
        fy = 12 + i * 8
        fw = 16 if i % 2 == 0 else 13
        fx = 24 - fw
        fringes.append(f'<rect x="{fx}" y="{fy}" width="{fw}" height="4" rx="2" fill="{fr_cols[i % 4]}"/>')

    # Top Fair Isle diamond/leaf knitted strip
    border = []
    for bx in range(32, 540, 16):
        border.append(f'<rect x="{bx}" y="14" width="4" height="4" fill="#e5785d"/>')
        border.append(f'<rect x="{bx + 4}" y="10" width="4" height="4" fill="#f4eedb"/>')
        border.append(f'<rect x="{bx + 4}" y="18" width="4" height="4" fill="#f4eedb"/>')
        border.append(f'<rect x="{bx + 8}" y="14" width="4" height="4" fill="#75c987"/>')

    # Plant vignette patch on left
    patch_bg = '<rect x="34" y="28" width="96" height="100" rx="4" fill="#213026"/>'
    plant_art = draw_plant_sprite(42, 34, dead=dead, overdue=overdue)

    # Title + Flame streak badge (top-right)
    title_px = pixel_text(name, 146, 36, 4, "#f7f1de")
    streak_str = str(streak)
    badge_w = 34 + text_width(streak_str, 3) + 12
    badge_x = 534 - badge_w
    flame_svg = draw_flame(badge_x + 8, 32, 2, fl_o, fl_i)
    streak_px = pixel_text(streak_str, badge_x + 34, 34, 3, "#f7f1de")

    # Status + HP% row
    status_px = pixel_text(status_str, 146, 76, 2, accent)
    hp_str = f"HP {hp}%"
    hp_w = text_width(hp_str, 2)
    hp_px = pixel_text(hp_str, 534 - hp_w, 76, 2, "#f4eedb")

    # Knitted progress bar (fixed 100% math!)
    bar_x, bar_y, bar_w, bar_h = 146, 100, 388, 16
    fill_w = round(bar_w * hp / 100)
    needle_x = bar_x + max(4, min(bar_w - 4, fill_w))
    needle = (
        f'<rect x="{needle_x}" y="{bar_y - 10}" width="3" height="{bar_h + 20}" rx="1.5" fill="#d9dfe6"/>'
        f'<circle cx="{needle_x + 1.5}" cy="{bar_y - 12}" r="4" fill="#e5785d"/>'
    )

    # Subtle bottom knit line
    sub_px = pixel_text(f"POTPAL - BEST {d['best_time_label'][:14]}", 146, 126, 1, "#9fb5a4")

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="560" height="152" viewBox="0 0 560 152">
  <defs>
    <pattern id="knit" width="4" height="4" patternUnits="userSpaceOnUse">
      <path d="M0 1 L2 3 L4 1" fill="none" stroke="#131c16" stroke-width="0.9" stroke-opacity="0.34"/>
      <path d="M0 3 L2 1 L4 3" fill="none" stroke="#ffffff" stroke-width="0.6" stroke-opacity="0.09"/>
    </pattern>
  </defs>
  {"".join(fringes)}
  <rect x="24" y="8" width="526" height="136" rx="6" fill="#2c3e32"/>
  <rect x="24" y="132" width="526" height="12" fill="#233228"/>
  {"".join(border)}
  {patch_bg}
  {plant_art}
  {title_px}
  <rect x="{badge_x}" y="28" width="{badge_w}" height="32" rx="4" fill="#1e2b22"/>
  {flame_svg}
  {streak_px}
  {status_px}
  {hp_px}
  <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="2" fill="#1e2b22"/>
  <rect x="{bar_x}" y="{bar_y}" width="{fill_w}" height="{bar_h}" rx="2" fill="{bar_col}"/>
  {sub_px}
  <rect x="24" y="8" width="526" height="136" rx="6" fill="url(#knit)" pointer-events="none"/>
  {needle}
</svg>"""
