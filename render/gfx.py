"""Drawing toolkit: palettes, fonts, easing and Pillow primitives.

The visual identity is a pastel Candy look: light gradient backgrounds,
soft pastel panels and dark readable text.
"""

import math
import os
import re
import unicodedata

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ------------------------------------------------------------------- palettes
# Pastel Candy theme (see config / style.css). Dark text on light pastel
# backgrounds keeps readability while staying cheerful.
PALETTES = {
    "violet": {
        "bg": "#E9DEFF", "bg2": "#F3EEFF", "accent": "#8B75FF", "accent2": "#FF83B7",
        "deep": "#5F3DF5", "deep2": "#C2185B",
        "glow": "#8B75FF", "text": "#29243F", "muted": "#5A5470", "panel": "#FFFFFF",
    },
    "teal": {
        "bg": "#D9F5EA", "bg2": "#E6FAF3", "accent": "#63DCC5", "accent2": "#8B75FF",
        "deep": "#0B6E5D", "deep2": "#5F3DF5",
        "glow": "#63DCC5", "text": "#29243F", "muted": "#3F5A52", "panel": "#FFFFFF",
    },
    "coral": {
        "bg": "#FFE0EC", "bg2": "#FFF0F6", "accent": "#FF83B7", "accent2": "#FFC857",
        "deep": "#C2185B", "deep2": "#8A5A00",
        "glow": "#FF83B7", "text": "#29243F", "muted": "#5A3A47", "panel": "#FFFFFF",
    },
    "emerald": {
        "bg": "#D9F5EA", "bg2": "#E9FAF3", "accent": "#63DCC5", "accent2": "#8B75FF",
        "deep": "#0B6E5D", "deep2": "#5F3DF5",
        "glow": "#63DCC5", "text": "#29243F", "muted": "#3F5A52", "panel": "#FFFFFF",
    },
    "magenta": {
        "bg": "#E9DEFF", "bg2": "#F5EEFF", "accent": "#FF83B7", "accent2": "#FFC857",
        "deep": "#C2185B", "deep2": "#8A5A00",
        "glow": "#FF83B7", "text": "#29243F", "muted": "#5A3A47", "panel": "#FFFFFF",
    },
    "azure": {
        "bg": "#FFF0C9", "bg2": "#FFF8EC", "accent": "#8B75FF", "accent2": "#63DCC5",
        "deep": "#5F3DF5", "deep2": "#0B6E5D",
        "glow": "#8B75FF", "text": "#29243F", "muted": "#5A5470", "panel": "#FFFFFF",
    },
    "sunset": {
        "bg": "#FFE0EC", "bg2": "#FFF0F6", "accent": "#FFC857", "accent2": "#FF83B7",
        "deep": "#8A5A00", "deep2": "#C2185B",
        "glow": "#FFC857", "text": "#29243F", "muted": "#5A3A47", "panel": "#FFFFFF",
    },
}

PALETTE_ORDER = list(PALETTES.keys())


def palette_for(seed, requested=None):
    if isinstance(requested, str) and requested.lower() in PALETTES:
        return PALETTES[requested.lower()]
    index = sum(ord(char) for char in str(seed or "areel")) % len(PALETTE_ORDER)
    return PALETTES[PALETTE_ORDER[index]]


# ---------------------------------------------------------------------- colour
def rgb(value):
    value = value.lstrip("#")
    return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4))


def rgba(value, alpha=255):
    return rgb(value) + (int(alpha),)


def mix(first, second, amount):
    amount = max(0.0, min(1.0, amount))
    one, two = rgb(first), rgb(second)
    return tuple(int(one[i] + (two[i] - one[i]) * amount) for i in range(3))


# ----------------------------------------------------------------------- fonts
FONT_FILES = {
    "display": ["segoeuib.ttf", "arialbd.ttf"],
    "semibold": ["seguisb.ttf", "segoeuib.ttf", "arialbd.ttf"],
    "body": ["segoeui.ttf", "arial.ttf"],
    "mono": ["consola.ttf", "cour.ttf"],
}
FONT_DIRS = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"), "/usr/share/fonts"]
_FONT_CACHE = {}


def font(kind, size):
    key = (kind, size)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]

    chosen = None
    for name in FONT_FILES.get(kind, FONT_FILES["body"]):
        for folder in FONT_DIRS:
            path = os.path.join(folder, name)
            if os.path.exists(path):
                try:
                    chosen = ImageFont.truetype(path, size)
                    break
                except OSError:
                    chosen = None
        if chosen:
            break

    if chosen is None:
        chosen = ImageFont.load_default()

    _FONT_CACHE[key] = chosen
    return chosen


# ---------------------------------------------------------------------- easing
def clamp(value, low=0.0, high=1.0):
    return max(low, min(high, value))


def lerp(start, end, amount):
    return start + (end - start) * amount


def ease_out_cubic(value):
    value = clamp(value)
    return 1 - (1 - value) ** 3


def ease_out_back(value):
    value = clamp(value)
    overshoot = 1.70158
    return 1 + (overshoot + 1) * (value - 1) ** 3 + overshoot * (value - 1) ** 2


def ease_in_out(value):
    value = clamp(value)
    return value * value * (3 - 2 * value)


def progress(now, start, length):
    """0..1 progress of an animation that starts at ``start``."""
    if length <= 0:
        return 1.0
    return clamp((now - start) / length)


# ------------------------------------------------------------------------ text
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")
_NON_ASCII_RUN = re.compile(r"[^\x00-\x7f]{2,}")


def _repair_run(run):
    """Undo one level of double-encoding for a single non-ASCII run.

    Source PDFs/models occasionally deliver UTF-8 bytes that were decoded
    as windows-1252 (double-encoded dashes, quotes and emoji). The run is
    repaired only if it re-encodes to bytes that are valid UTF-8 with a
    plausible result; legitimate accented text does not round-trip this way.
    """
    raw = bytearray()
    for char in run:
        try:
            raw += char.encode("cp1252")
        except UnicodeEncodeError:
            if ord(char) < 256:  # windows-1252 undefined byte (e.g. 0x8F)
                raw.append(ord(char))
            else:
                return run
    try:
        fixed = bytes(raw).decode("utf-8")
    except UnicodeDecodeError:
        return run
    if fixed == run or any(ord(char) < 32 or 127 <= ord(char) < 160 for char in fixed):
        return run
    # Accept emoji/punctuation/symbol repairs (result mostly > U+00FF) and
    # the two-character Latin-1 cases (middle dot, multiplication sign).
    if all(ord(char) > 255 for char in fixed):
        return fixed
    if len(fixed) == 1 and run[0] in "ÂÃ":
        return fixed
    return run


def repair_mojibake(text):
    return _NON_ASCII_RUN.sub(lambda match: _repair_run(match.group(0)), text)


def sanitize(value):
    """Strip characters the bundled fonts cannot draw (emoji, symbols)."""
    text = repair_mojibake(str(value or ""))
    text = _EMOJI.sub("", text)
    text = unicodedata.normalize("NFC", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def text_width(draw, text, face):
    if not text:
        return 0
    box = draw.textbbox((0, 0), text, font=face)
    return box[2] - box[0]


def wrap(draw, text, face, max_width, max_lines=None):
    words = sanitize(text).split()
    if not words:
        return []

    lines, current = [], words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if text_width(draw, candidate, face) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word

    lines.append(current)

    if max_lines and len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and text_width(draw, last + "…", face) > max_width:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"

    return lines


def draw_text(draw, xy, text, face, fill, anchor="la", spacing=0):
    """Draw text with a line-spacing multiplier (Pillow's own is fixed)."""
    lines = text if isinstance(text, list) else [text]
    x, y = xy
    step = (face.size if hasattr(face, "size") else 16) * (1 + spacing)
    for index, line in enumerate(lines):
        draw.text((x, y + index * step), line, font=face, fill=fill, anchor=anchor)
    return y + len(lines) * step


# --------------------------------------------------------------------- shapes
def vertical_gradient(size, top, bottom):
    width, height = size
    small = Image.new("RGB", (2, 96))
    pixels = small.load()
    for row in range(96):
        colour = mix(top, bottom, row / 95)
        pixels[0, row] = colour
        pixels[1, row] = colour
    return small.resize((width, height), Image.Resampling.BILINEAR)


_BLOB_CACHE = {}


def radial_blob(diameter, colour, peak=150):
    """Soft glow that fades to exactly zero alpha at its edge (no seam)."""
    key = (diameter, colour, peak)
    if key in _BLOB_CACHE:
        return _BLOB_CACHE[key]

    small = max(8, diameter // 6)
    layer = Image.new("L", (small, small), 0)
    draw = ImageDraw.Draw(layer)
    centre = small / 2
    steps = 26
    for step in range(steps, 0, -1):
        radius = (centre - 1) * (step / steps)
        alpha = int(peak * (1 - step / steps) ** 1.8)
        if alpha <= 0:
            continue
        draw.ellipse(
            [centre - radius, centre - radius, centre + radius, centre + radius],
            fill=min(255, alpha),
        )

    layer = layer.filter(ImageFilter.GaussianBlur(small / 7))
    image = Image.new("RGBA", (small, small), rgb(colour) + (0,))
    image.putalpha(layer)
    image = image.resize((diameter, diameter), Image.Resampling.BILINEAR)
    _BLOB_CACHE[key] = image
    return image


def panel(draw, box, radius, fill=None, outline=None, width=2, alpha=255):
    draw.rounded_rectangle(
        box,
        radius=radius,
        fill=rgba(fill, alpha) if fill else None,
        outline=rgba(outline, alpha) if outline else None,
        width=width,
    )


def glow_panel(base, box, radius, fill, glow_colour, blur=26, strength=150, outline=None):
    """Rounded panel with a soft outer glow, composited onto ``base`` (RGBA)."""
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    layer_draw = ImageDraw.Draw(layer)
    layer_draw.rounded_rectangle(box, radius=radius, fill=rgba(fill, 232))

    halo = Image.new("RGBA", base.size, (0, 0, 0, 0))
    halo_draw = ImageDraw.Draw(halo)
    halo_draw.rounded_rectangle(box, radius=radius, fill=rgba(glow_colour, strength))
    halo = halo.filter(ImageFilter.GaussianBlur(blur))

    base.alpha_composite(halo)
    base.alpha_composite(layer)

    if outline:
        edge = ImageDraw.Draw(base)
        edge.rounded_rectangle(box, radius=radius, outline=rgba(outline, 120), width=2)


def chip(base, xy, text, face, fill, text_colour, pad_x=26, pad_y=14, radius=None):
    draw = ImageDraw.Draw(base)
    box = draw.textbbox((0, 0), text, font=face)
    width = box[2] - box[0] + pad_x * 2
    height = box[3] - box[1] + pad_y * 2
    x, y = xy
    radius = radius if radius is not None else height // 2
    draw.rounded_rectangle(
        [x, y, x + width, y + height], radius=radius, fill=rgba(fill, 60), outline=rgba(fill, 200), width=2
    )
    draw.text((x + pad_x, y + height / 2), text, font=face, fill=text_colour, anchor="lm")
    return width, height


def arrow(draw, start, end, colour, width=6, head=18):
    draw.line([start, end], fill=colour, width=width, joint="curve")
    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    left = (end[0] - head * math.cos(angle - 0.5), end[1] - head * math.sin(angle - 0.5))
    right = (end[0] - head * math.cos(angle + 0.5), end[1] - head * math.sin(angle + 0.5))
    draw.polygon([end, left, right], fill=colour)


def glyph(draw, centre, radius, kind, colour, width=7):
    """Small geometric icon set - crisp at any size, no emoji font needed."""
    cx, cy = centre
    if kind == "circle":
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], outline=colour, width=width)
    elif kind == "dot":
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=colour)
    elif kind == "square":
        draw.rounded_rectangle(
            [cx - radius, cy - radius, cx + radius, cy + radius], radius=radius // 3, outline=colour, width=width
        )
    elif kind == "diamond":
        draw.polygon(
            [(cx, cy - radius), (cx + radius, cy), (cx, cy + radius), (cx - radius, cy)],
            outline=colour, width=width,
        )
    elif kind == "triangle":
        draw.polygon(
            [(cx, cy - radius), (cx + radius, cy + radius * 0.8), (cx - radius, cy + radius * 0.8)],
            outline=colour, width=width,
        )
    elif kind == "hex":
        points = [
            (cx + radius * math.cos(math.pi / 3 * i - math.pi / 6),
             cy + radius * math.sin(math.pi / 3 * i - math.pi / 6))
            for i in range(6)
        ]
        draw.polygon(points, outline=colour, width=width)
    elif kind == "chevron":
        draw.line([(cx - radius * 0.5, cy - radius), (cx + radius * 0.4, cy), (cx - radius * 0.5, cy + radius)],
                  fill=colour, width=width, joint="curve")
    else:  # "ring"
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], outline=colour, width=width)
        draw.ellipse([cx - radius * 0.45, cy - radius * 0.45, cx + radius * 0.45, cy + radius * 0.45],
                     fill=colour)


GLYPHS = ["circle", "square", "diamond", "triangle", "hex", "chevron", "dot", "ring"]


def glyph_for(seed):
    index = sum(ord(char) for char in str(seed or "")) % len(GLYPHS)
    return GLYPHS[index]


def sprite(size, draw_function):
    """Render into a transparent RGBA image of ``size``."""
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    draw_function(ImageDraw.Draw(image), image)
    return image


_ALPHA_TABLES = {}


def _alpha_table(amount):
    key = round(amount, 3)
    if key not in _ALPHA_TABLES:
        _ALPHA_TABLES[key] = [int(value * amount) for value in range(256)]
    return _ALPHA_TABLES[key]


def paste_scaled(base, sprite_image, centre, scale=1.0, alpha=1.0, rotation=0.0):
    """Paste a sprite centred on ``centre`` with scale/alpha/rotation.

    Alpha uses a 256-entry lookup table (C speed) instead of a per-pixel
    callback, and resizing is skipped entirely once an element has landed.
    """
    if scale <= 0.01 or alpha <= 0.01:
        return

    image = sprite_image
    if abs(rotation) > 0.5:
        image = image.rotate(rotation, resample=Image.Resampling.BICUBIC, expand=True)

    if abs(scale - 1.0) > 0.004:
        new_size = (max(1, int(image.width * scale)), max(1, int(image.height * scale)))
        image = image.resize(new_size, Image.Resampling.BILINEAR)

    if alpha < 0.995:
        image = image.copy()
        image.putalpha(image.getchannel("A").point(_alpha_table(alpha)))

    base.alpha_composite(image, (int(centre[0] - image.width / 2), int(centre[1] - image.height / 2)))


_MATH_REPLACEMENTS = [
    (r"rho_p", "\u03c1p"), (r"rho_f", "\u03c1f"), (r"\brho\b", "\u03c1"),
    (r"\bmu\b", "\u03bc"), (r"\bpi\b", "\u03c0"), (r"\bsigma\b", "\u03c3"),
    (r"\btheta\b", "\u03b8"), (r"\blambda\b", "\u03bb"), (r"\bomega\b", "\u03c9"),
    (r"\bDelta\b", "\u0394"), (r"\bdelta\b", "\u03b4"), (r"\balpha\b", "\u03b1"),
    (r"\bbeta\b", "\u03b2"), (r"\bepsilon\b", "\u03b5"),
    (r"\s*->\s*", " \u2192 "), (r"\s*=>\s*", " \u21d2 "),
    (r"<=", "\u2264"), (r">=", "\u2265"), (r"!=", "\u2260"),
    (r"\bsqrt\s*\(", "\u221a("), (r"\bapprox\b", "\u2248"),
    (r"\*", "\u00d7"),
    (r"\^2", "\u00b2"), (r"\^3", "\u00b3"), (r"\^\-1", "\u207b\u00b9"),
    (r"\^n", "\u207f"),
]


def pretty_math(value):
    """Turn plain ASCII maths into readable Unicode for display."""
    import re as _re

    text = sanitize(value)
    for pattern, replacement in _MATH_REPLACEMENTS:
        text = _re.sub(pattern, replacement, text)
    return text


def soft_panel(base, box, radius, fill, outline=None, outline_width=2,
               shadow_alpha=44, shadow_dy=10, shadow_blur=10):
    """Draw a rounded card with a soft drop shadow onto an RGBA image."""
    shadow = Image.new("RGBA", base.size, (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    inset = shadow_blur  # keep the blurred shadow inside flush sprite edges
    shadow_box = [box[0] + inset, box[1] + shadow_dy, box[2] - inset, box[3] + shadow_dy]
    shadow_draw.rounded_rectangle(shadow_box, radius=radius, fill=(41, 36, 63, shadow_alpha))
    if shadow_blur:
        shadow = shadow.filter(ImageFilter.GaussianBlur(shadow_blur))
    base.alpha_composite(shadow)
    draw = ImageDraw.Draw(base)
    draw.rounded_rectangle(
        box, radius=radius, fill=rgba(fill, 255) if isinstance(fill, str) else fill,
        outline=rgba(outline, 200) if isinstance(outline, str) else outline,
        width=outline_width)
    return draw


def vignette(size, strength=90, colour="#29243F"):
    width, height = size
    small = Image.new("L", (24, 42), 0)
    draw = ImageDraw.Draw(small)
    draw.ellipse([-4, -6, 28, 48], fill=255)
    mask = small.filter(ImageFilter.GaussianBlur(4)).resize(size, Image.Resampling.BILINEAR)
    layer = Image.new("RGBA", size, rgb(colour) + (strength,))
    layer.putalpha(mask.point(lambda value: int((255 - value) * strength / 255)))
    return layer
