"""Scene and frame composition.

One ``Scene`` owns a beat: its animated visual elements, its subtitles and the
shared chrome (brand, counter, progress, page reference). ``Scene.frame(t)``
returns a finished 1080x1920 RGB frame, which is exactly what the encoder
consumes - there is no HTML, browser or screenshot step anywhere.

Everything expensive is pre-rendered once: the backdrop is cached on a coarse
clock, the chrome is a single static layer, and subtitle blocks are cached per
highlighted word.
"""

import math

from PIL import Image, ImageDraw

import config
from render import gfx, layouts

W, H = config.VIDEO_W, config.VIDEO_H
SAFE = 64
STAGE_TOP = 300
STAGE_H = layouts.STAGE_H
SUBTITLE_TOP = 1394
SUBTITLE_H = 296

KIND_LABELS = {
    "hook": "THE BIG IDEA",
    "definition": "DEFINITION",
    "process": "STEP BY STEP",
    "cycle": "THE CYCLE",
    "compare": "SIDE BY SIDE",
    "formula": "THE FORMULA",
    "equation": "THE FORMULA",
    "takeaway": "REMEMBER THIS",
    "stat": "KEY NUMBER",
    "example": "IN PRACTICE",
    "timeline": "TIMELINE",
    "graph": "PLOTTING IT",
    "diagram": "HOW IT CONNECTS",
}


def word_timings(text, start, duration):
    """Distribute a narration clip's duration across its words."""
    words = [word for word in str(text or "").split() if word]
    if not words:
        return []
    weights = [len(word) + 2 for word in words]
    total = sum(weights)
    timeline, cursor = [], start
    for word, weight in zip(words, weights):
        span = duration * weight / total
        timeline.append((word, cursor, cursor + span))
        cursor += span
    return timeline


def _text_layer(size, painter):
    """Transparent RGBA layer; the painter receives (draw, layer)."""
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    painter(ImageDraw.Draw(layer), layer)
    return layer


class Backdrop:
    """Pastel gradient with slowly drifting colour blobs, shared by all scenes."""

    def __init__(self, palette):
        self.palette = palette
        base = gfx.vertical_gradient((W, H), palette["bg2"], palette["bg"]).convert("RGBA")

        grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        grid_draw = ImageDraw.Draw(grid)
        for x in range(0, W, 90):
            grid_draw.line([(x, 0), (x, H)], fill=(41, 36, 63, 14), width=1)
        for y in range(0, H, 90):
            grid_draw.line([(0, y), (W, y)], fill=(41, 36, 63, 14), width=1)
        base.alpha_composite(grid)
        base.alpha_composite(gfx.vignette((W, H), 46))
        self.base = base

        self.blobs = [
            {"image": gfx.radial_blob(1400, palette["glow"], 95),
             "centre": (120, 300), "amp": (60, 46), "speed": 0.17, "phase": 0.0},
            {"image": gfx.radial_blob(1150, palette["accent"], 70),
             "centre": (1010, 1120), "amp": (80, 70), "speed": 0.13, "phase": 1.9},
            {"image": gfx.radial_blob(900, palette["accent2"], 60),
             "centre": (560, 1720), "amp": (110, 40), "speed": 0.21, "phase": 3.4},
            {"image": gfx.radial_blob(620, palette["accent"], 40),
             "centre": (240, 1180), "amp": (40, 90), "speed": 0.25, "phase": 5.1},
        ]

        self._key = None
        self._cache = None

    def _build(self, time_value):
        frame = self.base.copy()
        for blob in self.blobs:
            x = blob["centre"][0] + math.sin(time_value * blob["speed"] + blob["phase"]) * blob["amp"][0]
            y = blob["centre"][1] + math.cos(time_value * blob["speed"] * 0.8 + blob["phase"]) * blob["amp"][1]
            frame.alpha_composite(
                blob["image"],
                (int(x - blob["image"].width / 2), int(y - blob["image"].height / 2)),
            )
        return frame

    def render(self, time_value):
        # The drift is slow: recomputing 8 times a second is invisible but
        # saves most of the per-frame cost.
        key = int(time_value * 8)
        if key != self._key:
            self._cache = self._build(time_value)
            self._key = key
        return self._cache.copy()


class ReelChrome:
    """Text that never moves: brand, reel title, counter, page reference."""

    def __init__(self, reel, palette, total_beats):
        self.palette = palette
        self.total_beats = total_beats
        self.pages = reel.get("source_pages") or []

        static = Image.new("RGBA", (W, H), (0, 0, 0, 0))

        brand = _text_layer((560, 130), lambda draw, layer: (
            draw.text((0, 0), config.BRAND, font=gfx.font("display", 54), fill=gfx.rgba(palette["text"], 255)),
            draw.text((4, 66), config.TAGLINE, font=gfx.font("semibold", 19),
                      fill=gfx.rgba(palette["muted"], 205)),
        ))
        static.alpha_composite(brand, (SAFE, 54))

        title_face = gfx.font("semibold", 34)
        probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        title_lines = gfx.wrap(probe, reel.get("title", ""), title_face, W - SAFE * 2 - 280, max_lines=1)
        static.alpha_composite(
            _text_layer((W - SAFE * 2, 54), lambda draw, layer: draw.text(
                (0, 27), title_lines[0] if title_lines else "", font=title_face,
                fill=gfx.rgba(palette["text"], 255), anchor="lm")),
            (SAFE, 206),
        )

        counter = f"{total_beats:02d} PARTS"
        counter_face = gfx.font("display", 26)
        width = probe.textbbox((0, 0), counter, font=counter_face)[2] + 44
        pill = _text_layer((int(width), 60), lambda draw, layer: draw.rounded_rectangle(
            [0, 0, width, 60], radius=30, fill=(255, 255, 255, 215), outline=gfx.rgba(palette["accent"], 200), width=3))
        static.alpha_composite(pill, (W - SAFE - int(width), 64))
        static.alpha_composite(
            _text_layer((int(width), 60), lambda draw, layer: draw.text(
                (width / 2, 30), counter, font=counter_face, fill=gfx.rgba(palette["text"], 255), anchor="mm")),
            (W - SAFE - int(width), 64),
        )

        page_text = (f"PDF PAGE {', '.join(str(page) for page in self.pages)}"
                     if self.pages else "PDF SOURCE")
        page_face = gfx.font("semibold", 24)
        page_width = probe.textbbox((0, 0), page_text, font=page_face)[2] + 44
        page_pill = _text_layer((int(page_width), 56), lambda draw, layer: draw.rounded_rectangle(
            [0, 0, page_width, 56], radius=28, fill=(255, 255, 255, 218),
            outline=gfx.rgba(palette["accent"], 200), width=3))
        static.alpha_composite(page_pill, (SAFE, H - 158))
        static.alpha_composite(
            _text_layer((int(page_width), 56), lambda draw, layer: draw.text(
                (page_width / 2, 28), page_text, font=page_face,
                fill=gfx.rgba(palette["text"], 255), anchor="mm")),
            (SAFE, H - 158),
        )

        self.top_strip = static.crop((0, 0, W, 280))
        self.bottom_strip = static.crop((0, H - 200, W, H))
        self.part_face = gfx.font("semibold", 24)

    def draw(self, frame, beat_index, beat_progress):
        frame.alpha_composite(self.top_strip, (0, 0))
        frame.alpha_composite(self.bottom_strip, (0, H - 200))

        strip = Image.new("RGBA", (W, 24), (0, 0, 0, 0))
        draw = ImageDraw.Draw(strip)
        gap = 8
        usable = W - SAFE * 2
        segment = (usable - gap * (self.total_beats - 1)) / self.total_beats
        for index in range(self.total_beats):
            x0 = SAFE + index * (segment + gap)
            draw.rounded_rectangle([x0, 0, x0 + segment, 7], radius=4, fill=(41, 36, 63, 46))
            if index < beat_index:
                fill_amount = 1.0
            elif index == beat_index:
                fill_amount = gfx.clamp(beat_progress)
            else:
                fill_amount = 0.0
            if fill_amount > 0:
                draw.rounded_rectangle([x0, 0, x0 + segment * fill_amount, 7], radius=4,
                                       fill=gfx.rgba(self.palette["accent"], 255))
        frame.alpha_composite(strip, (0, 166))

        ImageDraw.Draw(frame).text(
            (W - SAFE, H - 130), f"PART {beat_index + 1} OF {self.total_beats}",
            font=self.part_face, fill=gfx.rgba(self.palette["muted"], 225), anchor="rm",
        )


class Subtitles:
    """Word-level captions with the currently spoken word highlighted."""

    def __init__(self, beat, palette, duration, speech_duration=None):
        self.palette = palette
        self.face = gfx.font("display", 46)
        self.text = gfx.sanitize(beat.get("narration") or beat.get("caption") or "")
        # Word timings span the speech itself (after the lead silence), not
        # the whole scene including its trailing pad, so captions track audio.
        self.timeline = word_timings(
            self.text, config.SCENE_LEAD,
            max(0.4, speech_duration if speech_duration else duration))
        self.lines = self._layout()
        self._cache = {}

    def _layout(self):
        """Fit every spoken word on screen, shrinking the type instead of cutting it."""
        probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        max_width = W - SAFE * 2 - 56

        for size in (46, 42, 38, 35, 32):
            face = gfx.font("display", size)
            space = gfx.text_width(probe, " ", face)
            lines, current, current_width = [], [], 0.0

            for word in self.text.split():
                width = gfx.text_width(probe, word, face)
                if current and current_width + space + width > max_width:
                    lines.append(current)
                    current, current_width = [], 0.0
                current.append((word, width))
                current_width += width + (space if len(current) > 1 else 0)

            if current:
                lines.append(current)

            if len(lines) <= 4:
                self.face = face
                self.line_height = int(size * 1.36)
                break
        else:
            lines = lines[:4]
            lines[-1] = lines[-1][: max(1, len(lines[-1]) - 1)]
            lines[-1].append(("…", gfx.text_width(probe, "…", face)))
            self.line_height = int(face.size * 1.36)

        positioned, index = [], 0
        for line in lines:
            total = sum(width for _, width in line) + space * (len(line) - 1)
            x = (W - total) / 2
            row = []
            for word, width in line:
                row.append((word, x, index))
                x += width + space
                index += 1
            positioned.append(row)

        return positioned

    def _render(self, active):
        layer = Image.new("RGBA", (W, SUBTITLE_H + 36), (0, 0, 0, 0))
        panel = _text_layer((W, SUBTITLE_H + 36), lambda draw, _: (
            draw.rounded_rectangle(
                [SAFE - 2, 30, W - SAFE + 26, SUBTITLE_H + 30], radius=36, fill=(41, 36, 63, 36)),
            draw.rounded_rectangle(
                [SAFE - 14, 18, W - SAFE + 14, SUBTITLE_H + 18], radius=36, fill=(255, 255, 255, 246)),
        ))
        layer.alpha_composite(panel)

        draw = ImageDraw.Draw(layer)
        line_height = self.line_height
        block_height = len(self.lines) * line_height
        top = 18 + (SUBTITLE_H - block_height) / 2 + 6

        for row_index, row in enumerate(self.lines):
            y = top + row_index * line_height
            for word, x, index in row:
                if index < active:
                    colour = gfx.rgba(self.palette["text"], 215)
                elif index == active:
                    colour = gfx.rgba(self.palette["deep2"], 255)
                else:
                    colour = gfx.rgba(self.palette["muted"], 238)
                draw.text((x, y), word, font=self.face, fill=colour, anchor="la")

        return layer

    def draw(self, frame, time_value):
        active = 0
        for position, (_, start, _) in enumerate(self.timeline):
            if time_value >= start:
                active = position

        if active not in self._cache:
            if len(self._cache) > 28:
                self._cache.clear()
            self._cache[active] = self._render(active)

        frame.alpha_composite(self._cache[active], (0, SUBTITLE_TOP - 18))


class Scene:
    """A single beat: visuals + chrome + captions, renderable at any time t."""

    def __init__(self, beat, palette, backdrop, chrome, index, total, duration, speech_duration=None):
        self.beat = beat
        self.palette = palette
        self.backdrop = backdrop
        self.chrome = chrome
        self.index = index
        self.total = total
        self.duration = duration
        if speech_duration is None:
            speech_duration = duration

        self.elements, self.overlays = layouts.build(beat, palette)
        for overlay in self.overlays:
            if overlay.get("continuous"):
                # Runs from its start until the scene ends.
                overlay["duration"] = max(0.1, duration - overlay["start"])
        self.subtitles = Subtitles(beat, palette, duration, speech_duration)
        self.kicker = self._build_kicker(beat)
        self.zoom = 1.055 + (0.02 if index % 2 else 0.0)

        # Everything static has landed after this point, so that stage can be
        # reused verbatim. Continuous overlays and pulsing elements are drawn
        # on top of it per frame and do not count towards settling.
        self.settle_time = max(
            [element["enter"] + element["duration"] for element in self.elements]
            + [overlay["start"] + overlay["duration"] for overlay in self.overlays
               if not overlay.get("continuous")]
            + [0.0]
        )
        self._landed = None

    def _build_kicker(self, beat):
        heading = gfx.sanitize(beat.get("heading") or "")
        caption = gfx.sanitize(beat.get("caption") or "")
        label = caption if caption and caption.lower() != heading.lower() else ""
        if not label:
            label = KIND_LABELS.get(str(beat.get("kind", "")).lower(), "AREEL")
        label = label.upper()[:52]

        face = gfx.font("semibold", 27)
        probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        width = min(W - SAFE * 2 - 120, gfx.text_width(probe, label, face) + 8)

        def painter(draw, layer):
            draw.rounded_rectangle([0, 4, 12, 36], radius=6, fill=gfx.rgba(self.palette["accent"], 255))
            draw.text((28, 20), label, font=face, fill=gfx.rgba(self.palette["deep2"], 255), anchor="lm")

        return _text_layer((max(80, int(width) + 40), 44), painter)

    # ------------------------------------------------------------------ stage
    def _draw_element(self, stage, element, time_value):
        amount = gfx.progress(time_value, element["enter"], element["duration"])
        if amount <= 0:
            return
        eased = gfx.ease_out_back(amount)
        alpha = gfx.ease_out_cubic(amount)
        offset_x = element["offset"][0] * (1 - gfx.ease_out_cubic(amount))
        offset_y = element["offset"][1] * (1 - gfx.ease_out_cubic(amount))
        scale = gfx.lerp(element["scale"], 1.0, eased)
        if element["pulse"] and amount >= 1:
            scale *= 1 + math.sin(time_value * 2.4) * 0.012
        centre = (element["pos"][0] + offset_x, element["pos"][1] + offset_y)
        gfx.paste_scaled(stage, element["sprite"], centre, scale=scale, alpha=alpha,
                         rotation=element["rotation"] * (1 - eased))

    def _stage(self, time_value):
        continuous = [overlay for overlay in self.overlays if overlay.get("continuous")]
        dynamic = [element for element in self.elements if element["pulse"]]
        settled = time_value >= self.settle_time

        if self._landed is not None and settled:
            if not continuous and not dynamic:
                return self._landed
            stage = self._landed.copy()
        else:
            stage = Image.new("RGBA", (layouts.STAGE_W, STAGE_H), (0, 0, 0, 0))
            draw = ImageDraw.Draw(stage)

            for overlay in self.overlays:
                if overlay.get("continuous"):
                    continue
                amount = gfx.progress(time_value, overlay["start"], overlay["duration"])
                if amount > 0:
                    overlay["draw"](draw, amount)

            for element in self.elements:
                if settled and element["pulse"]:
                    continue  # drawn dynamically below, never baked into the cache
                self._draw_element(stage, element, time_value)

            if settled:
                self._landed = stage
                if continuous or dynamic:
                    stage = stage.copy()

        draw = ImageDraw.Draw(stage)
        for overlay in continuous:
            amount = gfx.progress(time_value, overlay["start"], overlay["duration"])
            if amount > 0:
                overlay["draw"](draw, amount)
        if settled:
            for element in dynamic:
                self._draw_element(stage, element, time_value)
        return stage

    def _camera(self, frame, time_value):
        """Zoom the already-composited stage region.

        Resizing the opaque RGB region is ~3x cheaper than resizing a
        transparent RGBA stage, which was the single biggest frame cost.
        """
        amount = gfx.ease_in_out(gfx.clamp(time_value / max(0.4, self.duration)))
        zoom = gfx.lerp(1.0, self.zoom, amount)

        width = int(layouts.STAGE_W / zoom)
        height = int(STAGE_H / zoom)
        left = (layouts.STAGE_W - width) / 2
        top = (STAGE_H - height) / 2 - (zoom - 1.0) * 90
        top = max(0, min(STAGE_H - height, top))

        # One convert + one resize-with-box pass instead of crop+convert+resize.
        return frame.convert("RGB").resize(
            (layouts.STAGE_W, STAGE_H),
            Image.Resampling.BILINEAR,
            box=(int(left), STAGE_TOP + int(top), int(left) + width, STAGE_TOP + int(top) + height),
        )

    # ------------------------------------------------------------------ frame
    def frame(self, time_value, global_time=None):
        global_time = time_value if global_time is None else global_time
        frame = self.backdrop.render(global_time)

        frame.alpha_composite(self._stage(time_value), (0, STAGE_TOP))
        frame.paste(self._camera(frame, time_value), (0, STAGE_TOP))
        frame.alpha_composite(self.kicker, (SAFE, SUBTITLE_TOP - 68))
        self.subtitles.draw(frame, time_value)
        self.chrome.draw(frame, self.index, time_value / max(0.001, self.duration))

        return frame.convert("RGB")
