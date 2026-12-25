"""Pixel-art sprite generator for Antigravity (left) and Claude/Clawd (right) taskbar mascots.
Supports two themes: 'normal' and 'newyear' (Santa hat + scarf + snowflakes).
Each mascot is rendered at 48x48 px (~1x1 cm at standard 1080p DPI) with crisp nearest-neighbor scaling.
"""
from PIL import Image, ImageDraw, ImageFont

# Base pixel grid: 16x16 logical pixels scaled x3 -> 48x48 px
GRID = 16
SCALE = 3
SIZE = GRID * SCALE  # 48x48


def _px(draw: ImageDraw.ImageDraw, x: int, y: int, color, w: int = 1, h: int = 1):
    if color is None:
        return
    draw.rectangle(
        [x * SCALE, y * SCALE, (x + w) * SCALE - 1, (y + h) * SCALE - 1],
        fill=color,
    )


def _draw_santa_hat(draw: ImageDraw.ImageDraw, ox: int, oy: int, flip: bool = False):
    """Crisp pixel Santa hat positioned at logical (ox, oy) = top-left of hat brim."""
    red = (224, 42, 48, 255)
    dark_red = (176, 26, 34, 255)
    white = (248, 250, 255, 255)
    shade = (214, 222, 236, 255)

    # White fluffy brim (8px wide)
    for dx in range(8):
        _px(draw, ox + dx, oy + 2, white if dx % 2 == 0 else shade)
    # Red cone
    _px(draw, ox + 1, oy + 1, red, 6, 1)
    _px(draw, ox + 2, oy + 0, red, 4, 1)
    _px(draw, ox + 3, oy - 1, dark_red, 2, 1)
    # Drooping tip + pompom
    if not flip:
        _px(draw, ox + 6, oy + 0, dark_red, 2, 1)
        _px(draw, ox + 7, oy + 1, white, 2, 2)
    else:
        _px(draw, ox + 0, oy + 0, dark_red, 2, 1)
        _px(draw, ox - 1, oy + 1, white, 2, 2)


def _draw_snowflakes(draw: ImageDraw.ImageDraw, frame: int):
    snow = (230, 244, 255, 210)
    spots = [
        (1, (2 + frame * 2) % 14),
        (14, (6 + frame * 2) % 14),
        (13, (1 + frame * 3) % 12),
    ]
    for x, y in spots:
        _px(draw, x, y, snow, 1, 1)


def _draw_recording_ring(img: Image.Image, frame: int, accent):
    draw = ImageDraw.Draw(img)
    # Pulsing dot in top-right corner
    r = 4 if frame % 2 == 0 else 5
    cx, cy = SIZE - 7, 7
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(239, 68, 68, 255), outline=(255, 255, 255, 230))
    # Subtle bottom glow bar
    draw.rectangle([6, SIZE - 3, SIZE - 7, SIZE - 1], fill=accent)


def _draw_sending_badge(img: Image.Image, frame: int):
    draw = ImageDraw.Draw(img)
    # Three animated dots at top
    for i in range(3):
        alpha = 255 if (frame % 3) == i else 120
        x = 15 + i * 7
        draw.ellipse([x, 2, x + 4, 6], fill=(125, 211, 252, alpha))


def _rainbow_color(x: int, y: int):
    """Google Antigravity rainbow arch gradient: blue -> green -> yellow -> red."""
    t = (x - 3) / 9.0
    if y <= 5:
        # Warm yellow/red peak
        return (234, 67, 53, 255) if t > 0.52 else (251, 188, 5, 255)
    if t < 0.30:
        return (66, 133, 244, 255)  # Blue
    if t < 0.55:
        return (52, 168, 83, 255)   # Green
    if t < 0.78:
        return (251, 188, 5, 255)   # Yellow
    return (234, 67, 53, 255)       # Red


def render_antigravity(theme: str = "normal", state: str = "walk", frame: int = 0, facing_right: bool = True) -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Bobbing offset for walking / hovering
    bob = -1 if (state == "walk" and frame % 2 == 1) else 0
    if state == "listen":
        bob = -1 if frame % 2 == 0 else 0
    y0 = 4 + bob

    # Arch body pixels (Antigravity rainbow A-shape with cute legs)
    body_rows = [
        (0, range(6, 10)),
        (1, range(5, 11)),
        (2, range(4, 12)),
        (3, range(4, 12)),
        (4, range(3, 13)),
        (5, range(3, 13)),
        (6, list(range(3, 7)) + list(range(9, 13))),
        (7, list(range(2, 6)) + list(range(10, 14))),
        (8, list(range(2, 6)) + list(range(10, 14))),
    ]

    outline = (22, 26, 38, 255)
    filled = set()
    for dy, xs in body_rows:
        for x in xs:
            filled.add((x, y0 + dy))

    # Draw subtle dark pixel outline for visibility on light & dark taskbars
    for (x, y) in filled:
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if (nx, ny) not in filled and 0 <= nx < GRID and 0 <= ny < GRID:
                _px(draw, nx, ny, outline)

    # Draw rainbow fill
    for (x, y) in filled:
        _px(draw, x, y, _rainbow_color(x, y - bob))

    # Cute animated little feet (stride alternates on walk frames)
    left_foot_y = y0 + 9 + (0 if (state == "walk" and frame % 2 == 0) else 1)
    right_foot_y = y0 + 9 + (1 if (state == "walk" and frame % 2 == 0) else 0)
    if state == "idle":
        left_foot_y = right_foot_y = y0 + 9
    _px(draw, 3, min(14, left_foot_y), (66, 133, 244, 255), 2, 1)
    _px(draw, 11, min(14, right_foot_y), (234, 67, 53, 255), 2, 1)

    # Cute visor (Among Us-inspired glossy cyan visor!)
    vx = 6 if facing_right else 5
    vy = y0 + 2
    _px(draw, vx - 1, vy, outline, 6, 3)
    _px(draw, vx, vy, (120, 215, 255, 255), 4, 2)
    _px(draw, vx + (2 if facing_right else 0), vy, (235, 250, 255, 255), 2, 1)  # shine
    _px(draw, vx, vy + 1, (56, 165, 235, 255), 4, 1)

    if theme == "newyear":
        _draw_santa_hat(draw, 4, y0 - 2, flip=not facing_right)
        _draw_snowflakes(draw, frame)

    if not facing_right:
        # Already flipped visor/hat; keep rainbow consistent
        pass

    if state == "listen":
        _draw_recording_ring(img, frame, (96, 165, 250, 235))
    elif state == "send":
        _draw_sending_badge(img, frame)

    return img


def render_claude(theme: str = "normal", state: str = "walk", frame: int = 0, facing_right: bool = True) -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    bob = -1 if (state == "walk" and frame % 2 == 1) else 0
    if state == "listen":
        bob = -1 if frame % 2 == 0 else 0
    y0 = 5 + bob

    terra = (217, 119, 87, 255)      # Official Clawd terracotta
    terra_hi = (232, 145, 114, 255)  # Top highlight
    terra_sh = (186, 94, 64, 255)    # Bottom shade
    outline = (38, 22, 18, 255)
    eye = (22, 18, 18, 255)

    # Clawd body: wide boxy crab-like body with side ears/arms + 4 legs
    body = set()
    for dy in range(6):
        for x in range(3, 13):
            body.add((x, y0 + dy))
    # Side arms/ears
    for dy in (2, 3):
        body.add((2, y0 + dy))
        body.add((13, y0 + dy))

    # 4 legs with walking cycle
    step_a = 1 if (state == "walk" and frame % 2 == 0) else 0
    step_b = 1 if (state == "walk" and frame % 2 == 1) else 0
    if state == "idle":
        step_a = step_b = 0

    legs = [
        (4, y0 + 6, 2 - step_a),
        (6, y0 + 6, 2 - step_b),
        (9, y0 + 6, 2 - step_a),
        (11, y0 + 6, 2 - step_b),
    ]
    for lx, ly, lh in legs:
        for d in range(max(1, lh)):
            body.add((lx, min(14, ly + d)))

    # Outline
    for (x, y) in body:
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if (nx, ny) not in body and 0 <= nx < GRID and 0 <= ny < GRID:
                _px(draw, nx, ny, outline)

    # Fill
    for (x, y) in body:
        if y == y0:
            c = terra_hi
        elif y >= y0 + 5:
            c = terra_sh
        else:
            c = terra
        _px(draw, x, y, c)

    # Eyes (shift 1px toward walking direction)
    shift = 1 if facing_right else -1
    ex1 = 5 + (1 if shift > 0 else 0)
    ex2 = 9 + (1 if shift > 0 else 0)
    _px(draw, ex1, y0 + 2, eye, 1, 2)
    _px(draw, ex2, y0 + 2, eye, 1, 2)

    if theme == "newyear":
        # Festive scarf across lower body
        for x in range(3, 13):
            c = (220, 38, 38, 255) if x % 2 == 0 else (245, 248, 255, 255)
            _px(draw, x, y0 + 5, c)
        _draw_santa_hat(draw, 4, y0 - 2, flip=not facing_right)
        _draw_snowflakes(draw, frame)

    if state == "listen":
        _draw_recording_ring(img, frame, (251, 146, 60, 235))
    elif state == "send":
        _draw_sending_badge(img, frame)

    return img


def _hex_to_rgba(hex_color: str, fallback=(120, 180, 255, 255)):
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), 255)
        except Exception:
            return fallback
    return fallback


def render_custom(
    color_hex: str = "#8b5cf6",
    shape: str = "bot",
    theme: str = "normal",
    state: str = "walk",
    frame: int = 0,
    facing_right: bool = True,
    sprite_path: str = "",
) -> Image.Image:
    """Universal renderer for dynamically added mascots (via MCP or mascots_registry.json)."""
    if sprite_path:
        try:
            src = Image.open(sprite_path).convert("RGBA").resize((SIZE, SIZE), Image.NEAREST)
            if not facing_right:
                src = src.transpose(Image.FLIP_LEFT_RIGHT)
            draw = ImageDraw.Draw(src)
            if theme == "newyear":
                _draw_santa_hat(draw, 4, 1, flip=not facing_right)
                _draw_snowflakes(draw, frame)
            if state == "listen":
                _draw_recording_ring(src, frame, _hex_to_rgba(color_hex))
            elif state == "send":
                _draw_sending_badge(src, frame)
            return src
        except Exception:
            pass

    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bob = -1 if (state == "walk" and frame % 2 == 1) else 0
    y0 = 5 + bob

    base = _hex_to_rgba(color_hex)
    hi = (min(255, base[0] + 30), min(255, base[1] + 30), min(255, base[2] + 30), 255)
    sh = (max(0, base[0] - 35), max(0, base[1] - 35), max(0, base[2] - 35), 255)
    outline = (24, 24, 34, 255)
    eye = (245, 250, 255, 255)

    body = set()
    for dy in range(6):
        for x in range(4, 12):
            body.add((x, y0 + dy))
    if shape == "cat":
        body.add((4, y0 - 1))
        body.add((11, y0 - 1))
    else:
        # Cute antenna for 'bot'
        body.add((7, y0 - 1))
        body.add((8, y0 - 1))

    step_a = 1 if (state == "walk" and frame % 2 == 0) else 0
    step_b = 1 if (state == "walk" and frame % 2 == 1) else 0
    for lx, lh in ((5, 2 - step_a), (10, 2 - step_b)):
        for d in range(max(1, lh)):
            body.add((lx, min(14, y0 + 6 + d)))

    for (x, y) in body:
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if (nx, ny) not in body and 0 <= nx < GRID and 0 <= ny < GRID:
                _px(draw, nx, ny, outline)

    for (x, y) in body:
        _px(draw, x, y, hi if y == y0 else (sh if y >= y0 + 5 else base))

    shift = 1 if facing_right else 0
    _px(draw, 5 + shift, y0 + 2, eye, 2, 2)
    _px(draw, 9 + shift, y0 + 2, eye, 2, 2)
    _px(draw, 6 + shift, y0 + 3, outline, 1, 1)
    _px(draw, 10 + shift, y0 + 3, outline, 1, 1)

    if theme == "newyear":
        _draw_santa_hat(draw, 4, y0 - 2, flip=not facing_right)
        _draw_snowflakes(draw, frame)
    if state == "listen":
        _draw_recording_ring(img, frame, base)
    elif state == "send":
        _draw_sending_badge(img, frame)
    return img


def render_snowball() -> Image.Image:
    """14x14 crisp pixel snowball."""
    img = Image.new("RGBA", (14, 14), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([1, 1, 12, 12], fill=(242, 248, 255, 255), outline=(147, 197, 253, 255), width=2)
    d.rectangle([4, 4, 6, 6], fill=(255, 255, 255, 255))
    return img


def render_mascot(spec: dict, theme: str, state: str, frame: int, facing_right: bool) -> Image.Image:
    kind = spec.get("renderer", spec.get("id", ""))
    if kind == "antigravity":
        return render_antigravity(theme=theme, state=state, frame=frame, facing_right=facing_right)
    if kind == "claude":
        return render_claude(theme=theme, state=state, frame=frame, facing_right=facing_right)
    return render_custom(
        color_hex=spec.get("color", "#8b5cf6"),
        shape=spec.get("shape", "bot"),
        theme=theme,
        state=state,
        frame=frame,
        facing_right=facing_right,
        sprite_path=spec.get("sprite_path", ""),
    )


def save_preview(path: str):
    """Create a crisp 4x showcase comparing Normal vs New Year themes on a dark taskbar strip."""
    w, h = 760, 340
    canvas = Image.new("RGBA", (w, h), (18, 20, 28, 255))
    draw = ImageDraw.Draw(canvas)

    # Mock taskbar bars
    draw.rectangle([20, 128, w - 20, 152], fill=(32, 36, 48, 255), outline=(58, 64, 82, 255))
    draw.rectangle([20, 288, w - 20, 312], fill=(32, 36, 48, 255), outline=(58, 64, 82, 255))

    try:
        font_title = ImageFont.truetype("C:/Windows/Fonts/seguisb.ttf", 18)
        font_sub = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 13)
    except Exception:
        font_title = ImageFont.load_default()
        font_sub = ImageFont.load_default()

    draw.text((24, 14), "Обычный стиль (Normal)", fill=(235, 240, 255, 255), font=font_title)
    draw.text((24, 174), "Новогодний стиль (New Year)", fill=(255, 215, 130, 255), font=font_title)

    items = [
        # (x, y, label, img)
        (80, 44, "Antigravity (ходьба)", render_antigravity("normal", "walk", 0, True)),
        (250, 44, "Antigravity (запись)", render_antigravity("normal", "listen", 0, True)),
        (430, 44, "Claude (ходьба)", render_claude("normal", "walk", 0, False)),
        (600, 44, "Claude (запись)", render_claude("normal", "listen", 0, False)),
        (80, 204, "Antigravity НГ", render_antigravity("newyear", "walk", 1, True)),
        (250, 204, "Antigravity НГ запись", render_antigravity("newyear", "listen", 1, True)),
        (430, 204, "Claude НГ", render_claude("newyear", "walk", 1, False)),
        (600, 204, "Claude НГ запись", render_claude("newyear", "listen", 1, False)),
    ]

    for x, y, label, spr in items:
        big = spr.resize((96, 96), Image.NEAREST)
        canvas.alpha_composite(big, (x, y))
        draw.text((x - 10, y + 88), label, fill=(190, 200, 220, 255), font=font_sub)

    canvas.convert("RGB").save(path)


if __name__ == "__main__":
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else "preview_mascots.png"
    save_preview(out)
    print("Saved:", out)
