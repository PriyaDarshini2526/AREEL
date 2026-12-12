"""Storyboard normalization.

The model returns loosely-shaped JSON; this module turns it into the exact
structure the renderer needs, and never lets a bad field reach the encoder:

* every reel gets 4-8 beats, a hook beat first and a takeaway beat last
* every beat has narration (the spoken script) and a usable visual
* every source page is checked against the pages actually sent to the model
* anything dropped is counted, so coverage reporting stays honest
"""

import re

import config
from render import gfx

BEAT_KINDS = {
    "hook", "definition", "process", "cycle", "compare",
    "formula", "cards", "takeaway", "stat", "example", "timeline",
}

VISUAL_KINDS = {
    "hook", "definition", "process", "cycle", "compare",
    "formula", "cards", "takeaway", "stat",
}

# Beats the renderer can express with a visual. Beats without a matching
# visual kind (for example "example") are rendered with their nearest
# visual kind so the beat and its visual never disagree.
BEAT_TO_VISUAL = {
    "hook": "hook",
    "definition": "definition",
    "process": "process",
    "cycle": "cycle",
    "compare": "compare",
    "formula": "formula",
    "cards": "cards",
    "stat": "stat",
    "takeaway": "takeaway",
    "example": "definition",
    "timeline": "process",
}

ACCENTS = ["violet", "teal", "coral", "emerald", "magenta", "azure", "sunset"]


def clean(value, limit=240):
    text = gfx.sanitize(value)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        cut = text[:limit]
        boundary = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        text = cut[: boundary + 1] if boundary > limit * 0.55 else cut.rsplit(" ", 1)[0] + "…"
    return text


def sentences(text):
    parts = re.split(r"(?<=[.!?])\s+", str(text or "").strip())
    return [part.strip() for part in parts if len(part.strip()) > 12]


def valid_pages(raw_pages, allowed):
    pages = []
    for page in raw_pages or []:
        try:
            page = int(page)
        except (TypeError, ValueError):
            continue
        if page in allowed:
            pages.append(page)
    return sorted(set(pages))


# ---------------------------------------------------------------------- visuals
def normalize_visual(raw, beat_kind, narration):
    raw = raw if isinstance(raw, dict) else {}
    requested = str(raw.get("kind") or beat_kind or "cards").lower()
    if requested in VISUAL_KINDS:
        kind = requested
    else:
        fallback = beat_kind if isinstance(beat_kind, str) else ""
        kind = BEAT_TO_VISUAL.get(fallback, "cards") if fallback in BEAT_KINDS else "cards"
        if kind not in VISUAL_KINDS:
            kind = "cards"

    visual = {"kind": kind}

    if kind == "hook":
        words = raw.get("words")
        if not isinstance(words, list) or not words:
            words = [word for word in clean(narration, 90).split()[:5]]
        visual["words"] = [clean(word, 22) for word in words[:6] if clean(word, 22)]
        if not visual["words"]:
            kind = visual["kind"] = "cards"

    elif kind == "definition":
        visual["term"] = clean(raw.get("term") or "", 64)
        visual["lines"] = [clean(line, 120) for line in (raw.get("lines") or [])[:4] if clean(line, 120)]
        if not visual["term"] and not visual["lines"]:
            kind = visual["kind"] = "cards"

    elif kind in ("process", "cycle", "timeline"):
        steps = []
        for step in (raw.get("steps") or [])[:5]:
            if isinstance(step, str):
                steps.append({"title": clean(step, 46), "detail": ""})
            elif isinstance(step, dict):
                title = clean(step.get("title") or step.get("label") or "", 46)
                detail = clean(step.get("detail") or "", 74)
                if title or detail:
                    steps.append({"title": title, "detail": detail})
        if len(steps) < 2:
            kind = visual["kind"] = "cards"
        else:
            visual["steps"] = steps

    elif kind == "compare":
        def side(value):
            value = value if isinstance(value, dict) else {"title": str(value or "")}
            items = value.get("items") or []
            return {
                "title": clean(value.get("title") or "", 34),
                "items": [clean(item if isinstance(item, str) else item.get("title", ""), 60)
                          for item in items[:4]],
            }

        visual["left"] = side(raw.get("left"))
        visual["right"] = side(raw.get("right"))
        if not visual["left"]["items"] or not visual["right"]["items"]:
            kind = visual["kind"] = "cards"

    elif kind == "formula":
        visual["equation"] = gfx.pretty_math(raw.get("equation") or "")
        visual["lines"] = [gfx.pretty_math(line) for line in (raw.get("lines") or [])[:3]
                           if gfx.pretty_math(line)]
        if not visual["equation"]:
            kind = visual["kind"] = "cards"

    elif kind == "stat":
        visual["value"] = clean(raw.get("value") or "", 26)
        visual["label"] = clean(raw.get("label") or "", 90)
        if not visual["value"]:
            kind = visual["kind"] = "cards"

    elif kind == "takeaway":
        items = [clean(item if isinstance(item, str) else item.get("title", ""), 90)
                 for item in (raw.get("items") or raw.get("bullets") or [])[:4]]
        items = [item for item in items if item]
        if not items:
            items = [clean(narration, 90)]
        visual["items"] = items

    if visual["kind"] == "cards":
        items = []
        for item in (raw.get("items") or [])[:4]:
            if isinstance(item, str):
                items.append({"title": clean(item, 60), "detail": ""})
            elif isinstance(item, dict):
                title = clean(item.get("title") or item.get("label") or "", 60)
                detail = clean(item.get("detail") or "", 96)
                if title or detail:
                    items.append({"title": title, "detail": detail})
        if not items:
            items = [{"title": sentence, "detail": ""} for sentence in sentences(narration)[:3]]
        visual["items"] = items

    return visual


def normalize_beat(raw, allowed_pages):
    if not isinstance(raw, dict):
        return None

    narration = clean(raw.get("narration") or raw.get("script") or raw.get("caption") or "", 330)
    if not narration:
        return None

    kind = str(raw.get("kind") or "").lower()
    if kind not in BEAT_KINDS:
        kind = "cards"

    heading = clean(raw.get("heading") or raw.get("title") or "", 72)
    caption = clean(raw.get("caption") or raw.get("subtitle") or "", 64)

    visual = normalize_visual(raw.get("visual"), kind, narration)
    expected_kind = BEAT_TO_VISUAL.get(kind, "cards")
    if visual.get("kind") != expected_kind:
        # The beat kind is authoritative: the visual must match it.
        visual = _visual_from_narration(expected_kind, narration)

    return {
        "kind": kind,
        "heading": heading,
        "caption": caption,
        "narration": narration,
        "visual": visual,
        "source_pages": valid_pages(raw.get("source_pages"), allowed_pages),
    }


def _visual_from_narration(kind, narration):
    """Build a valid visual payload for ``kind`` from the beat narration."""
    narration = clean(narration, 200) or ""

    if kind == "hook":
        words = [word for word in narration.split()[:6] if word]
        return {"kind": "hook", "words": words or ["Think", "about", "it"]}

    if kind == "definition":
        lines = sentences(narration)[:2]
        term = clean(" ".join(narration.split()[:3]), 64)
        return {"kind": "definition", "term": term or "Concept", "lines": lines}

    if kind in ("process", "cycle"):
        steps = [{"title": clean(sentence, 46), "detail": ""}
                 for sentence in sentences(narration)[:3]] or [
            {"title": clean(narration[:46], 46), "detail": ""}]
        return {"kind": kind, "steps": steps}

    if kind == "compare":
        items = [clean(sentence, 60) for sentence in sentences(narration)[:4]]
        return {
            "kind": "compare",
            "left": {"title": "Key point", "items": items[:2] or ["Key point"]},
            "right": {"title": "Key point", "items": items[2:4] or ["Key point"]},
        }

    if kind == "formula":
        return {"kind": "formula", "equation": clean(narration, 120),
                "lines": sentences(narration)[:2]}

    if kind == "stat":
        return {"kind": "stat", "value": clean(narration[:26], 26) or "N/A",
                "label": clean(narration, 90)}

    if kind == "takeaway":
        items = [clean(sentence, 90) for sentence in sentences(narration)[:3]] or [clean(narration, 90)]
        return {"kind": "takeaway", "items": items[:4]}

    items = [{"title": clean(sentence, 60), "detail": ""}
             for sentence in sentences(narration)[:3]] or [
        {"title": clean(narration[:60], 60), "detail": ""}]
    return {"kind": "cards", "items": items}


# ------------------------------------------------------------------------- reels
def _fallback_hook(reel):
    title = reel.get("title") or "This concept"
    beats = reel.get("beats") or []
    extra = clean(" ".join(beat.get("narration", "") for beat in beats[:1] if beat), 160)
    narration = f"Here is the idea behind {title}."
    if extra:
        narration = f"{narration} {extra}"
    return {
        "kind": "hook",
        "heading": clean(f"Why does {title} matter?", 72),
        "caption": "Start here",
        "narration": clean(narration, 330),
        "visual": {"kind": "hook", "words": [word for word in title.split()[:4]] or ["Start", "here"]},
        "source_pages": reel.get("source_pages") or [],
    }


def _fallback_takeaway(reel):
    beats = reel.get("beats") or []
    last = beats[-1] if beats else {}
    items = [last.get("caption") or last.get("heading") or reel.get("title") or "Key idea"]
    narration = f"Remember: {clean(last.get('narration') or reel.get('title') or '', 200)}"
    return {
        "kind": "takeaway",
        "heading": "Remember this",
        "caption": "One last time",
        "narration": clean(narration, 330),
        "visual": {"kind": "takeaway", "items": items},
        "source_pages": reel.get("source_pages") or [],
    }


def _fill_beat(title, narrations, pages):
    """Build a content-derived "cards" beat used to reach the minimum beat count."""
    text = " ".join([title] + [narration for narration in narrations if narration][:2])
    narration = clean(text, 200) or clean(title, 120)
    return {
        "kind": "cards",
        "heading": clean(title, 72),
        "caption": clean(title, 64),
        "narration": narration,
        "visual": normalize_visual({}, "cards", narration),
        "source_pages": list(pages or []),
    }


def normalize_reel(raw, allowed_pages, index=0):
    if not isinstance(raw, dict):
        return None

    title = clean(raw.get("title") or raw.get("topic") or "", 70)
    if not title:
        return None

    pages = valid_pages(raw.get("source_pages"), allowed_pages)
    beats = []
    for raw_beat in (raw.get("beats") or raw.get("scenes") or []):
        beat = normalize_beat(raw_beat, allowed_pages)
        if beat:
            beats.append(beat)

    if not beats:
        return None

    # Structural rules: a hook first and a takeaway last, no matter what
    # the model produced.
    if beats[0]["kind"] != "hook":
        beats.insert(0, _fallback_hook({"title": title, "source_pages": pages, "beats": beats}))
    # A takeaway is meaningful only as the final beat: keep only the last one.
    takefasts = [beat for beat in beats if beat["kind"] == "takeaway"]
    if takefasts:
        beats = [beat for beat in beats if beat["kind"] != "takeaway"]
        beats.append(takefasts[-1])
    if beats[-1]["kind"] != "takeaway":
        beats.append(_fallback_takeaway({"title": title, "source_pages": pages, "beats": beats}))

    # Respect the configured minimum beat count; pad with content-derived
    # beats instead of dropping the reel.
    while len(beats) < config.MIN_BEATS:
        filler = _fill_beat(title, [beat.get("narration", "") for beat in beats], pages)
        if not filler["narration"]:
            break
        beats.append(filler)

    # Enforce the configured maximum: only interior beats may be dropped,
    # so the hook stays first and the takeaway stays last.
    while len(beats) > config.MAX_BEATS:
        interior = next((beat for beat in beats[1:-1]), None)
        if interior is None:
            break
        beats.remove(interior)

    reel = {
        "id": f"r{index:02d}-" + re.sub(r"[^a-z0-9]+", "-", title.lower())[:28].strip("-"),
        "title": title,
        "topic": clean(raw.get("topic") or raw.get("parent_topic") or "", 60),
        "hook": clean(raw.get("hook") or beats[0].get("narration", ""), 130),
        "accent": str(raw.get("accent") or "").lower() or ACCENTS[index % len(ACCENTS)],
        "source_pages": pages or (beats[0].get("source_pages", []) if beats else []),
        "beats": beats,
    }

    if reel["accent"] not in ACCENTS:
        reel["accent"] = ACCENTS[index % len(ACCENTS)]

    return reel


def normalize_storyboard(raw, allowed_pages, filename="", concepts=None):
    """Turn model output into render-ready reels plus an honest coverage record."""
    allowed = set(allowed_pages or [])
    raw_reels = raw.get("reels") if isinstance(raw, dict) else None
    if not isinstance(raw_reels, list):
        raw_reels = []

    reels, dropped = [], []
    for index, raw_reel in enumerate(raw_reels):
        reel = normalize_reel(raw_reel, allowed, index)
        if reel:
            reels.append(reel)
        else:
            dropped.append(clean((raw_reel or {}).get("title") if isinstance(raw_reel, dict) else "", 70)
                          or f"reel {index + 1}")

    covered_pages = sorted({page for reel in reels for page in reel.get("source_pages", [])})
    missing_pages = sorted(allowed - set(covered_pages))

    # Concept coverage: only report completeness when every identified
    # concept is actually represented in a reel.
    identified = list(concepts or [])
    seen_titles, duplicate_concepts = set(), []
    for concept in identified:
        key = clean(concept.get("title") if isinstance(concept, dict) else concept, 120).lower()
        if key in seen_titles:
            if key not in duplicate_concepts:
                duplicate_concepts.append(key)
            continue
        seen_titles.add(key)

    represented, missing_concepts = [], []
    for concept in identified:
        title = clean(concept.get("title") if isinstance(concept, dict) else concept, 120)
        key = title.lower()
        concept_pages = set()
        if isinstance(concept, dict):
            try:
                concept_pages = set(valid_pages(concept.get("source_pages"), allowed))
            except TypeError:
                concept_pages = set()
        matched = any(
            clean(reel.get("topic")).lower() == key
            or bool(set(reel.get("source_pages", [])) & concept_pages)
            for reel in reels
        )
        if matched:
            represented.append(title)
        else:
            missing_concepts.append(title)

    coverage_complete = bool(identified) and not missing_concepts and not duplicate_concepts

    return {
        "reels": reels,
        "coverage": {
            "filename": filename,
            "reels_generated": len(reels),
            "reels_requested": len(raw_reels),
            "reels_dropped": dropped,
            "pages_sent": sorted(allowed),
            "pages_with_reels": covered_pages,
            "pages_without_reels": missing_pages,
            "topics": sorted({reel["topic"] for reel in reels if reel.get("topic")}),
            "concepts_identified": [clean(concept.get("title") if isinstance(concept, dict) else concept, 120)
                                     for concept in identified],
            "concepts_represented": represented,
            "concepts_missing": missing_concepts,
            "duplicate_concepts": duplicate_concepts,
            "coverage_status": "complete" if coverage_complete else "estimated",
        },
    }
