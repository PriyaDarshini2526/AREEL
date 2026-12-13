"""Layout builders: turn one storyboard beat into animated visual elements.

Every layout returns ``(elements, overlays)``:

* ``elements`` - pre-rendered RGBA sprites with a final centre position and an
  entrance animation. Cheap to paste, so a frame costs a few milliseconds.
* ``overlays`` - callables that draw moving geometry (connecting lines, arrows)
  with their own progress, which is what makes a scene feel animated rather
  than revealed.

Stage coordinates are 1080 x 1030 and are independent of the video frame.
"""

import math

from PIL import Image, ImageDraw

from render import gfx

STAGE_W = 1080
STAGE_H = 1030
MARGIN = 64


def _fit(draw, text, kind, max_width, start, minimum=26):
    size = start
    while size > minimum and gfx.text_width(draw, text, gfx.font(kind, size)) > max_width:
        size -= 2
    return gfx.font(kind, size)


def _element(sprite_image, pos, index, enter=0.22, duration=0.46,
             offset=(0, 46), scale=0.94, rotation=0.0, pulse=False):
    return {
        "sprite": sprite_image,
        "pos": pos,
        "enter": enter + index * 0.13,
        "duration": duration,
        "offset": offset,
        "scale": scale,
        "rotation": rotation,
        "pulse": pulse,
    }


def _point_along(points, amount):
    """Point at fraction ``amount`` along a polyline (even per segment)."""
    if not points:
        return (0, 0)
    if len(points) == 1:
        return points[0]
    span = gfx.clamp(amount) * (len(points) - 1)
    index = min(int(span), len(points) - 2)
    frac = span - index
    ax, ay = points[index]
    bx, by = points[index + 1]
    return (ax + (bx - ax) * frac, ay + (by - ay) * frac)


def _path_upto(points, amount):
    """Polyline points visible at fraction ``amount`` of the journey."""
    if len(points) < 2:
        return list(points)
    span = gfx.clamp(amount) * (len(points) - 1)
    index = min(int(span), len(points) - 2)
    frac = span - index
    ax, ay = points[index]
    bx, by = points[index + 1]
    partial = (ax + (bx - ax) * frac, ay + (by - ay) * frac)
    return list(points[:index + 1]) + [partial]


def _heading_sprite(text, palette, width=STAGE_W - MARGIN * 2, size=58, align="left"):
    face = gfx.font("display", size)
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    lines = gfx.wrap(probe, text, face, width, max_lines=2)
    line_height = int(size * 1.16)
    height = max(line_height, len(lines) * line_height) + 8
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for index, line in enumerate(lines):
        x = width / 2 if align == "center" else 0
        draw.text((x, index * line_height), line, font=face, fill=gfx.rgba(palette["text"], 255), anchor="ma" if align == "center" else "la")
    return image


# ---------------------------------------------------------------------- cards
def layout_cards(beat, palette, compact=False):
    visual = beat.get("visual") or {}
    items = visual.get("items") or []
    if not items:
        items = [{"title": line, "detail": ""} for line in beat.get("lines", [])]

    items = items[:4]
    elements = []

    if not compact:
        header = _heading_sprite(beat.get("heading", ""), palette)
        elements.append(_element(header, (MARGIN + header.width / 2, 60), 0, offset=(0, -30)))

    top = 150 if not compact else 40
    gap = 22
    count = max(1, len(items))
    available = STAGE_H - top - 40
    card_h = min(210 if not compact else 170, int((available - gap * (count - 1)) / count))
    card_w = STAGE_W - MARGIN * 2

    for index, item in enumerate(items):
        if isinstance(item, str):
            item = {"title": item, "detail": ""}
        title = item.get("title") or item.get("heading") or item.get("label") or ""
        detail = item.get("detail") or item.get("text") or ""

        image = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
        gfx.soft_panel(image, [0, 0, card_w, card_h], 34, palette["panel"], palette["accent"], 3)
        draw = ImageDraw.Draw(image)

        accent_bar = Image.new("RGBA", (8, card_h - 44), gfx.rgba(palette["accent"], 230))
        image.alpha_composite(accent_bar, (0, 22))

        icon_centre = (86, card_h // 2)
        ring = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
        ring_draw = ImageDraw.Draw(ring)
        ring_draw.ellipse(
            [icon_centre[0] - 34, icon_centre[1] - 34, icon_centre[0] + 34, icon_centre[1] + 34],
            fill=gfx.rgba(palette["accent"], 70),
            outline=gfx.rgba(palette["deep"], 170), width=3,
        )
        image.alpha_composite(ring)
        draw = ImageDraw.Draw(image)
        gfx.glyph(draw, icon_centre, 19, gfx.glyph_for(title or index), gfx.rgba(palette["deep"], 255), width=5)

        text_x = 150
        text_w = card_w - text_x - 40
        title_face = gfx.font("display", 40 if not compact else 34)
        title_lines = gfx.wrap(draw, title, title_face, text_w, max_lines=2)

        detail_face = gfx.font("body", 27 if not compact else 24)
        detail_lines = gfx.wrap(draw, detail, detail_face, text_w, max_lines=2) if detail else []

        block_h = len(title_lines) * 46 + (len(detail_lines) * 34 + 8 if detail_lines else 0)
        y = (card_h - block_h) / 2 - 4

        for line in title_lines:
            draw.text((text_x, y), line, font=title_face, fill=gfx.rgba(palette["text"], 255))
            y += 46
        if detail_lines:
            y += 8
            for line in detail_lines:
                draw.text((text_x, y), line, font=detail_face, fill=gfx.rgba(palette["muted"], 235))
                y += 34

        centre_y = top + card_h / 2 + index * (card_h + gap)
        elements.append(_element(image, (STAGE_W / 2, centre_y), index + (1 if not compact else 0),
                                 offset=(70, 0), scale=0.96))

    return elements, []


# -------------------------------------------------------------------- process
def layout_process(beat, palette):
    visual = beat.get("visual") or {}
    steps = visual.get("steps") or []
    if not steps:
        steps = [{"title": line, "detail": ""} for line in beat.get("lines", [])]
    steps = steps[:5]

    elements = []

    header = _heading_sprite(beat.get("heading", ""), palette)
    elements.append(_element(header, (MARGIN + header.width / 2, 56), 0, offset=(0, -30)))

    top = 170
    bottom = STAGE_H - 30
    count = max(1, len(steps))
    step_h = (bottom - top) / count
    badge_points = []  # stage-space badge centres, for the flowing token


    for index, step in enumerate(steps):
        if isinstance(step, str):
            step = {"title": step, "detail": ""}
        title = step.get("title") or step.get("label") or ""
        detail = step.get("detail") or ""

        node_y = top + step_h * index + step_h * 0.32
        width = STAGE_W - MARGIN * 2 - 70
        height = min(150, int(step_h) - 16)

        image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        gfx.soft_panel(image, [0, 0, width, height], 28, palette["panel"], palette["accent"], 3)
        draw = ImageDraw.Draw(image)

        number_face = gfx.font("display", 30)
        badge_centre = (44, height / 2)
        draw.ellipse([badge_centre[0] - 30, badge_centre[1] - 30, badge_centre[0] + 30, badge_centre[1] + 30],
                     fill=gfx.rgba(palette["accent"], 240))
        draw.text(badge_centre, str(index + 1), font=number_face, fill=gfx.rgba(palette["text"], 255), anchor="mm")

        title_face = gfx.font("display", 34)
        title_lines = gfx.wrap(draw, title, title_face, width - 120, max_lines=1)
        detail_face = gfx.font("body", 25)
        detail_lines = gfx.wrap(draw, detail, detail_face, width - 120, max_lines=2) if detail else []

        y = 26 if detail_lines else height / 2 - 22
        draw.text((104, y), title_lines[0] if title_lines else "", font=title_face, fill=gfx.rgba(palette["text"], 255))
        if detail_lines:
            for offset, line in enumerate(detail_lines):
                draw.text((104, y + 44 + offset * 30), line, font=detail_face,
                          fill=gfx.rgba(palette["muted"], 230))

        badge_points.append((MARGIN + 70 + badge_centre[0], node_y))
        elements.append(_element(image, (MARGIN + 70 + width / 2, node_y), index + 1,
                                 offset=(60, 0), scale=0.95))

    def draw_flow(draw, amount):
        if len(badge_points) < 2:
            return
        draw.line(_path_upto(badge_points, amount), fill=gfx.rgba(palette["deep"], 190), width=6, joint="curve")
        tx, ty = _point_along(badge_points, amount)
        draw.ellipse([tx - 27, ty - 27, tx + 27, ty + 27], fill=gfx.rgba(palette["accent2"], 90))
        draw.ellipse([tx - 15, ty - 15, tx + 15, ty + 15],
                     fill=gfx.rgba(palette["accent2"], 255), outline=gfx.rgba(palette["deep"], 255), width=4)
        draw.ellipse([tx - 5, ty - 5, tx + 5, ty + 5], fill=(255, 255, 255, 255))

    overlays = []
    if len(badge_points) >= 2:
        flow_start = 0.22 + count * 0.13 + 0.46 + 0.1
        overlays.append({"start": flow_start, "duration": 0.1, "continuous": True,
                         "draw": draw_flow, "points": badge_points})
    return elements, overlays


# ---------------------------------------------------------------------- cycle
def layout_cycle(beat, palette):
    visual = beat.get("visual") or {}
    items = visual.get("steps") or visual.get("items") or []
    if not items:
        items = [{"title": line} for line in beat.get("lines", [])]
    items = items[:5]

    elements = []
    overlays = []

    header = _heading_sprite(beat.get("heading", ""), palette)
    elements.append(_element(header, (MARGIN + header.width / 2, 56), 0, offset=(0, -30)))

    centre = (STAGE_W / 2, STAGE_H / 2 + 40)
    radius_x, radius_y = 330, 250
    count = max(1, len(items))

    positions = []
    for index in range(count):
        angle = -math.pi / 2 + (2 * math.pi * index / count)
        positions.append((centre[0] + math.cos(angle) * radius_x,
                          centre[1] + math.sin(angle) * radius_y))

    def draw_arcs(draw, amount):
        for index in range(count):
            start = positions[index]
            end = positions[(index + 1) % count]
            if index >= amount * count:
                continue
            draw.line([start, end], fill=gfx.rgba(palette["deep"], 170), width=5)

    overlays.append({"start": 0.5, "duration": 1.2, "draw": draw_arcs})

    def draw_orbit(draw, amount):
        if count < 2 or not positions:
            return
        cx = (min(p[0] for p in positions) + max(p[0] for p in positions)) / 2
        cy = (min(p[1] for p in positions) + max(p[1] for p in positions)) / 2
        rx = (max(p[0] for p in positions) - min(p[0] for p in positions)) / 2 or radius_x
        ry = (max(p[1] for p in positions) - min(p[1] for p in positions)) / 2 or radius_y
        angle = -math.pi / 2 + amount * 2 * math.pi * 2
        trail = [(cx + math.cos(angle - step * 0.05) * rx,
                  cy + math.sin(angle - step * 0.05) * ry) for step in range(16, 0, -1)]
        head = (cx + math.cos(angle) * rx, cy + math.sin(angle) * ry)
        draw.line(trail + [head], fill=gfx.rgba(palette["deep2"], 170), width=6, joint="curve")
        draw.ellipse([head[0] - 24, head[1] - 24, head[0] + 24, head[1] + 24],
                     fill=gfx.rgba(palette["deep2"], 80))
        draw.ellipse([head[0] - 13, head[1] - 13, head[0] + 13, head[1] + 13],
                     fill=gfx.rgba(palette["deep2"], 255), outline=(255, 255, 255, 255), width=3)

    overlays.append({"start": 1.2, "duration": 0.1, "continuous": True,
                     "draw": draw_orbit, "points": positions})

    core = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    core_draw = ImageDraw.Draw(core)
    core_draw.ellipse([0, 0, 300, 300], fill=gfx.rgba(palette["panel"], 255),
                      outline=gfx.rgba(palette["accent2"], 200), width=4)
    core_face = gfx.font("display", 34)
    core_lines = gfx.wrap(core_draw, beat.get("heading", "cycle"), core_face, 220, max_lines=3)
    y = 150 - len(core_lines) * 22
    for line in core_lines:
        core_draw.text((150, y), line, font=core_face, fill=gfx.rgba(palette["text"], 255), anchor="ma")
        y += 42
    elements.append(_element(core, centre, 0, offset=(0, 0), scale=0.8))

    for index, item in enumerate(items):
        if isinstance(item, str):
            item = {"title": item}
        label = item.get("title") or item.get("label") or ""

        width, height = 320, 128
        image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        gfx.soft_panel(image, [0, 0, width, height], 26, palette["panel"], palette["accent"], 3)
        draw = ImageDraw.Draw(image)
        face = gfx.font("display", 28)
        lines = gfx.wrap(draw, label, face, width - 40, max_lines=2)
        y = height / 2 - len(lines) * 18
        for line in lines:
            draw.text((width / 2, y), line, font=face, fill=gfx.rgba(palette["text"], 255), anchor="ma")
            y += 34
        elements.append(_element(image, positions[index], index + 1, offset=(0, 34), scale=0.85))

    return elements, overlays


# -------------------------------------------------------------------- compare
def layout_compare(beat, palette):
    visual = beat.get("visual") or {}
    left = visual.get("left") or {}
    right = visual.get("right") or {}
    if not isinstance(left, dict):
        left = {"title": str(left), "items": []}
    if not isinstance(right, dict):
        right = {"title": str(right), "items": []}

    elements = []
    header = _heading_sprite(beat.get("heading", ""), palette)
    elements.append(_element(header, (MARGIN + header.width / 2, 56), 0, offset=(0, -30)))

    panel_w = (STAGE_W - MARGIN * 2 - 40) / 2
    panel_h = STAGE_H - 320
    top = 250

    for index, (side, colour) in enumerate(((left, palette["accent"]), (right, palette["accent2"]))):
        image = Image.new("RGBA", (int(panel_w), panel_h), (0, 0, 0, 0))
        draw = gfx.soft_panel(image, [0, 0, panel_w, panel_h], 34, palette["panel"], colour, 3)
        draw.rounded_rectangle([3, 3, panel_w - 3, 96], radius=30, fill=gfx.rgba(colour, 85))

        title_face = gfx.font("display", 36)
        title_lines = gfx.wrap(draw, side.get("title", ""), title_face, panel_w - 40, max_lines=2)
        y = 48 - (len(title_lines) - 1) * 20
        for line in title_lines:
            draw.text((panel_w / 2, y), line, font=title_face, fill=gfx.rgba(palette["text"], 255), anchor="mm")
            y += 40

        body_face = gfx.font("body", 26)
        y = 130
        for bullet in (side.get("items") or [])[:5]:
            text = bullet if isinstance(bullet, str) else (bullet.get("title") or bullet.get("label") or "")
            lines = gfx.wrap(draw, text, body_face, panel_w - 70, max_lines=2)
            gfx.glyph(draw, (26, y + 12), 7, "diamond", gfx.rgba(colour, 240), width=3)
            for offset, line in enumerate(lines):
                draw.text((48, y + offset * 32), line, font=body_face, fill=gfx.rgba(palette["muted"], 240))
            y += len(lines) * 32 + 16

        centre_x = MARGIN + panel_w / 2 + index * (panel_w + 40)
        elements.append(_element(image, (centre_x, top + panel_h / 2), index + 1,
                                 offset=(-60 if index == 0 else 60, 0), scale=0.95))

    vs = Image.new("RGBA", (110, 110), (0, 0, 0, 0))
    vs_draw = ImageDraw.Draw(vs)
    vs_draw.ellipse([0, 0, 110, 110], fill=gfx.rgba(palette["bg"], 255),
                    outline=gfx.rgba(palette["text"], 90), width=3)
    vs_draw.text((55, 55), "VS", font=gfx.font("display", 34), fill=gfx.rgba(palette["text"], 255), anchor="mm")
    elements.append(_element(vs, (STAGE_W / 2, top + 110), 3, offset=(0, 0), scale=0.4))

    return elements, []


# -------------------------------------------------------------------- formula
def layout_formula(beat, palette):
    visual = beat.get("visual") or {}
    equation = gfx.pretty_math(visual.get("equation") or beat.get("equation") or "")
    lines = visual.get("lines") or beat.get("lines") or []

    elements = []
    header = _heading_sprite(beat.get("heading", "Formula"), palette)
    elements.append(_element(header, (MARGIN + header.width / 2, 56), 0, offset=(0, -30)))

    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    face = _fit(probe, equation, "mono", STAGE_W - MARGIN * 2 - 120, 84, minimum=40)
    lines_face = gfx.font("body", 30)
    wrapped = gfx.wrap(probe, equation, face, STAGE_W - MARGIN * 2 - 120, max_lines=3) if equation else []

    panel_w = STAGE_W - MARGIN * 2
    panel_h = 120 + max(1, len(wrapped)) * 92
    image = Image.new("RGBA", (panel_w, panel_h), (0, 0, 0, 0))
    draw = gfx.soft_panel(image, [0, 0, panel_w, panel_h], 40, palette["panel"], palette["accent"], 3)
    draw.rounded_rectangle([0, 0, panel_w, 10], radius=6, fill=gfx.rgba(palette["accent2"], 220))

    elements.append(_element(image, (STAGE_W / 2, 180 + panel_h / 2), 1, offset=(0, 40), scale=0.92))

    # The equation itself is revealed token by token, left to right, so the
    # eye follows the narration instead of receiving the whole formula at once.
    token_index = 0
    line_top = 60 + (panel_h - 120 - len(wrapped) * 92) / 2
    for line_number, line in enumerate(wrapped):
        tokens = [token for token in line.split(" ") if token]
        widths = [gfx.text_width(probe, token, face) for token in tokens]
        space = gfx.text_width(probe, " ", face)
        total = sum(widths) + space * max(0, len(tokens) - 1)
        cursor_x = (panel_w - total) / 2
        centre_y = 180 + line_number * 92 + line_top + face.size * 0.55
        for token, token_w in zip(tokens, widths):
            sprite_w = int(max(8, token_w + 10))
            sprite = Image.new("RGBA", (sprite_w, int(face.size * 1.3)), (0, 0, 0, 0))
            sprite_draw = ImageDraw.Draw(sprite)
            sprite_draw.text((5, int(face.size * 0.12)), token, font=face,
                             fill=gfx.rgba(palette["text"], 255), anchor="la")
            elements.append(_element(
                sprite, (MARGIN + cursor_x + token_w / 2, centre_y), 0,
                enter=0.55 + token_index * 0.16, duration=0.32,
                offset=(0, 12), scale=0.85))
            cursor_x += token_w + space
            token_index += 1

    legend_top = 180 + panel_h + 56
    for index, line in enumerate(lines[:3]):
        text = line if isinstance(line, str) else line.get("text", "")
        legend = Image.new("RGBA", (STAGE_W - MARGIN * 2, 70), (0, 0, 0, 0))
        legend_draw = ImageDraw.Draw(legend)
        gfx.glyph(legend_draw, (24, 35), 9, "chevron", gfx.rgba(palette["accent2"], 255), width=4)
        legend_face = gfx.font("body", 30)
        legend_lines = gfx.wrap(legend_draw, text, legend_face, STAGE_W - MARGIN * 2 - 70, max_lines=1)
        legend_draw.text((56, 35), legend_lines[0] if legend_lines else "", font=legend_face,
                         fill=gfx.rgba(palette["muted"], 245), anchor="lm")
        elements.append(_element(legend, (STAGE_W / 2, legend_top + index * 78), 0,
                                 enter=0.7 + token_index * 0.16 + index * 0.3, duration=0.4,
                                 offset=(40, 0), scale=0.97))

    return elements, []


# ----------------------------------------------------------------------- hook
def layout_hook(beat, palette):
    visual = beat.get("visual") or {}
    words = visual.get("words") or []
    if not words:
        words = (beat.get("heading") or beat.get("title") or "").split()
    words = [gfx.sanitize(word) for word in words if gfx.sanitize(word)][:6]
    if not words:
        words = ["Think", "about", "it"]

    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    max_width = STAGE_W - MARGIN * 2
    size = 132 if len(words) <= 3 else (110 if len(words) == 4 else 92)
    while size > 54:
        if all(gfx.text_width(probe, word, gfx.font("display", size)) <= max_width for word in words):
            break
        size -= 4

    face = gfx.font("display", size)
    line_height = int(size * 1.06)
    total_h = line_height * len(words)
    elements = []
    top = (STAGE_H - total_h) / 2 - 40

    for index, word in enumerate(words):
        width = max(60, gfx.text_width(probe, word, face) + 24)
        image = Image.new("RGBA", (width, line_height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        colour = gfx.rgba(palette["text"], 255) if index % 3 != 2 else gfx.rgba(palette["deep2"], 255)
        draw.text((width / 2, line_height / 2), word, font=face, fill=colour, anchor="mm")
        elements.append(_element(image, (STAGE_W / 2, top + index * line_height + line_height / 2), index,
                                 enter=0.12, duration=0.5, offset=(0, 70), scale=0.8,
                                 rotation=(-3 if index % 2 else 3)))

    underline = Image.new("RGBA", (420, 18), gfx.rgba(palette["accent"], 240))
    elements.append(_element(underline, (STAGE_W / 2, top + total_h + 30), len(words),
                             enter=0.12 + len(words) * 0.13, duration=0.5, offset=(0, 0), scale=0.2))

    return elements, []


# ------------------------------------------------------------------ takeaway
def layout_takeaway(beat, palette):
    visual = beat.get("visual") or {}
    items = visual.get("items") or visual.get("bullets") or []
    if not items:
        items = [beat.get("caption") or beat.get("heading") or ""]
    items = [gfx.sanitize(item if isinstance(item, str) else item.get("title", "")) for item in items][:4]
    items = [item for item in items if item]

    elements = []
    header = _heading_sprite(beat.get("heading") or "Remember this", palette)
    elements.append(_element(header, (MARGIN + header.width / 2, 70), 0, offset=(0, -30)))

    top = 240
    row_h = min(150, int((STAGE_H - top - 60) / max(1, len(items))))
    face = gfx.font("display", 36)

    for index, text in enumerate(items):
        width = STAGE_W - MARGIN * 2
        image = Image.new("RGBA", (width, row_h), (0, 0, 0, 0))
        gfx.soft_panel(image, [0, 0, width, row_h], 30, palette["panel"], palette["accent"], 3)
        draw = ImageDraw.Draw(image)
        lines = gfx.wrap(draw, text, face, width - 150, max_lines=2)

        badge = (60, row_h / 2)
        draw.ellipse([badge[0] - 34, badge[1] - 34, badge[0] + 34, badge[1] + 34],
                     fill=gfx.rgba(palette["accent"], 235))
        draw.line([(badge[0] - 15, badge[1]), (badge[0] - 3, badge[1] + 13), (badge[0] + 17, badge[1] - 13)],
                  fill=gfx.rgba(palette["text"], 255), width=7, joint="curve")

        y = row_h / 2 - len(lines) * 22
        for line in lines:
            draw.text((124, y), line, font=face, fill=gfx.rgba(palette["text"], 255))
            y += 44

        elements.append(_element(image, (STAGE_W / 2, top + row_h / 2 + index * row_h), index + 1,
                                 offset=(50, 0), scale=0.95))

    return elements, []


# ----------------------------------------------------------------------- stat
def layout_stat(beat, palette):
    visual = beat.get("visual") or {}
    value = gfx.sanitize(visual.get("value") or visual.get("term") or beat.get("heading") or "")
    label = gfx.sanitize(visual.get("label") or beat.get("caption") or "")

    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    face = _fit(probe, value, "display", STAGE_W - MARGIN * 2, 200, minimum=70)
    elements = []

    ring = Image.new("RGBA", (760, 760), (0, 0, 0, 0))
    ring_draw = ImageDraw.Draw(ring)
    for step in range(3):
        radius = 330 - step * 46
        ring_draw.ellipse([380 - radius, 380 - radius, 380 + radius, 380 + radius],
                          outline=gfx.rgba(palette["deep"], 130 - step * 35), width=4)
    elements.append(_element(ring, (STAGE_W / 2, STAGE_H / 2), 0, offset=(0, 0), scale=0.7, pulse=True))

    value_img = Image.new("RGBA", (STAGE_W - MARGIN * 2, 240), (0, 0, 0, 0))
    draw = ImageDraw.Draw(value_img)
    draw.text(((STAGE_W - MARGIN * 2) / 2, 120), value, font=face, fill=gfx.rgba(palette["text"], 255), anchor="mm")
    elements.append(_element(value_img, (STAGE_W / 2, STAGE_H / 2 - 40), 1, offset=(0, 30), scale=0.85))

    if label:
        label_img = Image.new("RGBA", (STAGE_W - MARGIN * 2, 120), (0, 0, 0, 0))
        draw = ImageDraw.Draw(label_img)
        label_face = gfx.font("body", 34)
        lines = gfx.wrap(draw, label, label_face, STAGE_W - MARGIN * 2, max_lines=2)
        y = 60 - len(lines) * 20
        for line in lines:
            draw.text(((STAGE_W - MARGIN * 2) / 2, y), line, font=label_face,
                      fill=gfx.rgba(palette["muted"], 240), anchor="ma")
            y += 42
        elements.append(_element(label_img, (STAGE_W / 2, STAGE_H / 2 + 170), 2, offset=(0, 30)))

    return elements, []


# ----------------------------------------------------------------- definition
def layout_definition(beat, palette):
    visual = beat.get("visual") or {}
    term = gfx.sanitize(visual.get("term") or beat.get("heading") or beat.get("title") or "")
    lines = visual.get("lines") or beat.get("lines") or []
    lines = [gfx.sanitize(line if isinstance(line, str) else line.get("text", "")) for line in lines][:4]
    lines = [line for line in lines if line]

    elements = []
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    face = _fit(probe, term, "display", STAGE_W - MARGIN * 2 - 80, 104, minimum=54)

    width = STAGE_W - MARGIN * 2
    wrapped = gfx.wrap(probe, term, face, width - 80, max_lines=2)
    panel_h = 120 + len(wrapped) * int(face.size * 1.1)

    panel = Image.new("RGBA", (width, panel_h), (0, 0, 0, 0))
    draw = gfx.soft_panel(panel, [0, 0, width, panel_h], 42, palette["panel"], palette["accent"], 3)
    y = 60
    for line in wrapped:
        draw.text((width / 2, y), line, font=face, fill=gfx.rgba(palette["text"], 255), anchor="ma")
        y += int(face.size * 1.1)

    elements.append(_element(panel, (STAGE_W / 2, 120 + panel_h / 2), 0, offset=(0, -40), scale=0.88))

    body_face = gfx.font("body", 38)
    top = 120 + panel_h + 70
    for index, line in enumerate(lines):
        block = Image.new("RGBA", (width, 110), (0, 0, 0, 0))
        draw = ImageDraw.Draw(block)
        wrapped_line = gfx.wrap(draw, line, body_face, width - 80, max_lines=2)
        gfx.glyph(draw, (24, 30), 10, "dot", gfx.rgba(palette["accent2"], 255))
        for offset, text in enumerate(wrapped_line):
            draw.text((58, 30 + offset * 44 - (len(wrapped_line) - 1) * 22), text, font=body_face,
                      fill=gfx.rgba(palette["text"], 245), anchor="lm")
        elements.append(_element(block, (STAGE_W / 2, top + index * 118), index + 1, offset=(0, 34)))

    return elements, []


LAYOUTS = {
    "hook": layout_hook,
    "cards": layout_cards,
    "process": layout_process,
    "cycle": layout_cycle,
    "compare": layout_compare,
    "formula": layout_formula,
    "equation": layout_formula,
    "takeaway": layout_takeaway,
    "stat": layout_stat,
    "definition": layout_definition,
    "bullets": layout_cards,
    "timeline": layout_process,
    "example": layout_definition,
    "quote": layout_definition,
}


def _center_content(elements, top=150, bottom=STAGE_H - 40, top_align=False):
    """Place the body of a layout sensibly inside the stage.

    Dense layouts are centred; sparse layouts that already have a heading are
    anchored just under it so they do not float in the middle of the frame.
    """
    content = [element for element in elements if element["pos"][1] >= 130]
    if not content:
        return elements, 0.0

    content_top = min(element["pos"][1] - element["sprite"].height / 2 for element in content)
    content_bottom = max(element["pos"][1] + element["sprite"].height / 2 for element in content)
    height = content_bottom - content_top
    available = bottom - top

    if height >= available:
        return elements, 0.0

    if top_align and height < available * 0.72:
        shift = (top + 40) - content_top
    else:
        shift = top + (available - height) / 2 - content_top

    for element in content:
        element["pos"] = (element["pos"][0], element["pos"][1] + shift)
    return elements, shift


def build(beat, palette):
    kind = (beat.get("visual") or {}).get("kind") or beat.get("kind") or "cards"
    builder = LAYOUTS.get(str(kind).lower(), layout_cards)
    elements, overlays = builder(beat, palette)
    if not elements:
        elements, overlays = layout_cards(beat, palette, compact=True)
    has_heading = any(element["pos"][1] < 130 for element in elements)
    elements, shift = _center_content(elements, top_align=has_heading)
    if shift:
        # Overlay geometry (flow paths, orbit ellipses) tracks the same shift.
        for overlay in overlays:
            points = overlay.get("points")
            if points:
                points[:] = [(x, y + shift) for x, y in points]
    return elements, overlays
