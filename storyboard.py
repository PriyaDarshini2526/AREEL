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
    "formula", "cards", "takeaway", "stat", "timeline",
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
    "timeline": "timeline",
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

    if kind in ("process", "cycle", "timeline"):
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
def _norm_title(text):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", str(text or "").lower())).strip()


def _tokens(text):
    return {token for token in _norm_title(text).split() if len(token) > 2}


def _beat_key(text):
    return _norm_title(text)


def _fallback_hook(reel):
    """A structural hook built from the reel title only.

    It invites the student into the concept and states no fact, so a fallback
    hook can never add something the source pages did not say.
    """
    title = clean(reel.get("title") or "this concept", 70)
    words = [word for word in title.split()[:4] if word] or ["Start", "here"]
    return {
        "kind": "hook",
        "heading": clean(title, 72),
        "caption": "Start here",
        "narration": clean(
            f"Let's unpack {title}: what it is, how it works, and why it matters.", 330
        ),
        "visual": {"kind": "hook", "words": words},
        "source_pages": list(reel.get("source_pages") or [])[:1],
    }


def _fallback_takeaway(reel):
    """Close the reel with a sentence the model already wrote.

    The wording is taken from the reel's own narration (or its title when the
    reel has no narration), so a fallback takeaway stays grounded in the
    source-backed storyboard instead of inventing a summary.
    """
    beats = reel.get("beats") or []
    source = ""
    for beat in reversed(beats):
        pool = sentences(beat.get("narration", ""))
        if pool:
            source = max(pool, key=len)
            break
    source = clean(source or reel.get("title") or "this concept", 200)
    items = [clean(sentence, 90) for sentence in sentences(source)[:2]] or [clean(source, 90)]
    return {
        "kind": "takeaway",
        "heading": "Remember this",
        "caption": "One last time",
        "narration": clean(f"So, remember this: {source}", 330),
        "visual": {"kind": "takeaway", "items": items[:4]},
        "source_pages": list(reel.get("source_pages") or [])[:1],
    }


def _fill_beat(title, beats, pages):
    """Build a content-derived interior beat, or ``None`` when nothing is left.

    Only sentences the model already produced are reused, so padding a short
    reel never invents an academic fact. ``None`` stops the caller from padding
    with repeated or empty narration.
    """
    spoken = {_beat_key(beat.get("narration")) for beat in beats if beat.get("narration")}
    picks, seen = [], set()
    for beat in beats:
        for sentence in sentences(beat.get("narration", "")):
            key = _beat_key(sentence)
            if not key or len(key) < 24 or key in spoken or key in seen:
                continue
            seen.add(key)
            picks.append(clean(sentence, 90))
    if not picks:
        return None

    return {
        "kind": "cards",
        "heading": clean(title, 72),
        "caption": "Key points",
        "narration": clean(f"{title}: " + " ".join(picks[:2]), 200),
        "visual": {"kind": "cards", "items": [{"title": pick, "detail": ""} for pick in picks[:3]]},
        "source_pages": list(pages or [])[:1],
    }


def normalize_reel(raw, allowed_pages, index=0, stats=None):
    """Turn one model reel into a render-ready reel, or ``None`` if unusable.

    ``stats`` (an optional dict) collects every repair, drop and page problem
    so coverage reporting can count what happened instead of guessing.
    """
    stats = stats if isinstance(stats, dict) else {}

    def bump(key, amount=1):
        stats[key] = stats.get(key, 0) + amount

    if not isinstance(raw, dict):
        bump("invalid_reels")
        return None

    title = clean(raw.get("title") or raw.get("topic") or "", 70)
    if not title:
        bump("invalid_reels")
        return None

    pages = valid_pages(raw.get("source_pages"), allowed_pages)

    beats, seen = [], set()
    for raw_beat in (raw.get("beats") or raw.get("scenes") or []):
        beat = normalize_beat(raw_beat, allowed_pages)
        if not beat:
            bump("invalid_beats")
            continue
        key = _beat_key(beat.get("narration"))
        if key and key in seen:
            # A repeated beat teaches nothing new and would eat a scene slot.
            bump("invalid_beats")
            continue
        seen.add(key)
        beats.append(beat)

    if not beats:
        # Nothing usable to teach. Dropped rather than padded with invented
        # facts; the caller reports the title so the concept shows as missing.
        return None

    beat_pages = sorted({page for beat in beats for page in beat.get("source_pages", [])})
    if not pages and beat_pages:
        # The model tagged the beats but not the reel. The beat pages are the
        # accurate record, so use them instead of inventing a page reference.
        pages = beat_pages
        bump("pages_derived")

    for beat in beats:
        if beat.get("source_pages"):
            continue
        if len(pages) == 1:
            beat["source_pages"] = list(pages)
        else:
            bump("beats_without_pages")
    if not pages:
        bump("reels_without_pages")

    # Structure: hook first, takeaway last, and neither may be truncated away.
    fallback_beats = 0
    if beats[0]["kind"] != "hook":
        beats.insert(0, _fallback_hook({"title": title, "source_pages": pages}))
        fallback_beats += 1
    hook = beats[0]

    takeaways = [beat for beat in beats if beat["kind"] == "takeaway"]
    interior = [beat for beat in beats[1:] if beat["kind"] != "takeaway"]
    takeaway = takeaways[-1] if takeaways else None
    if takeaway is None:
        takeaway = _fallback_takeaway(
            {"title": title, "source_pages": pages, "beats": [hook] + interior}
        )
        fallback_beats += 1
    elif len(takeaways) > 1:
        bump("duplicate_beats", len(takeaways) - 1)

    # The ceiling is enforced on interior beats only, so the hook and the
    # takeaway are structurally safe no matter how many beats the model sent.
    interior_budget = max(0, config.MAX_BEATS - 2)
    if len(interior) > interior_budget:
        bump("beats_truncated", len(interior) - interior_budget)
        interior = interior[:interior_budget]

    # Pad the middle (never the ends) so a thin reel still reads as a lesson.
    while len(interior) < max(0, config.MIN_BEATS - 2):
        filler = _fill_beat(title, [hook] + interior + [takeaway], pages)
        if filler is None:
            break
        interior.append(filler)
        fallback_beats += 1

    beats = [hook] + interior + [takeaway]

    accent = str(raw.get("accent") or "").lower()
    if accent not in ACCENTS:
        accent = ACCENTS[index % len(ACCENTS)]

    return {
        "id": f"r{index:02d}-" + re.sub(r"[^a-z0-9]+", "-", title.lower())[:28].strip("-"),
        "title": title,
        "topic": clean(raw.get("topic") or raw.get("parent_topic") or "", 60),
        "hook": clean(raw.get("hook") or hook.get("narration", ""), 130),
        "accent": accent,
        "source_pages": pages,
        "source_pages_missing": not pages,
        "recovered": bool(fallback_beats),
        "beats": beats,
    }


# --------------------------------------------------------------------- coverage
def _concept_title(concept):
    return clean(concept.get("title") if isinstance(concept, dict) else concept, 120)


def _concept_pages(concept, allowed):
    if not isinstance(concept, dict):
        return set()
    try:
        return set(valid_pages(concept.get("source_pages"), allowed))
    except TypeError:
        return set()


def _reel_haystack(reel):
    parts = [reel.get("title"), reel.get("topic"), reel.get("hook")]
    for beat in reel.get("beats") or []:
        parts.extend([beat.get("heading"), beat.get("caption")])
        visual = beat.get("visual") or {}
        parts.extend([visual.get("term"), visual.get("label")])
    return _norm_title(" ".join(str(part) for part in parts if part))


def match_concept(title, pages, reels, page_concepts=None):
    """Return ``(reel, basis)`` when a reel genuinely teaches ``title``.

    Title evidence comes first. A shared page is accepted only when that page
    belongs to this concept alone, so page references can never fake content
    coverage on their own.
    """
    key = _norm_title(title)
    if not key:
        return None, ""
    tokens = _tokens(title)

    for reel in reels:
        if key in (_norm_title(reel.get("title")), _norm_title(reel.get("topic"))):
            return reel, "title"
    for reel in reels:
        hay = _reel_haystack(reel)
        if len(key) >= 4 and key in hay:
            return reel, "title"
        if tokens and len(tokens & _tokens(hay)) / len(tokens) >= 0.6:
            return reel, "title"

    if pages:
        shared = [reel for reel in reels if set(reel.get("source_pages") or []) & pages]
        owners = page_concepts or {}
        exclusive = all(len(owners.get(page, ())) <= 1 for page in pages)
        if exclusive and len(shared) == 1:
            return shared[0], "source-page"
    return None, ""


def normalize_storyboard(raw, allowed_pages, filename="", concepts=None):
    """Turn model output into render-ready reels plus an honest coverage record."""
    allowed = set(allowed_pages or [])
    raw_reels = raw.get("reels") if isinstance(raw, dict) else None
    if not isinstance(raw_reels, list):
        raw_reels = []

    stats = {}
    reels, dropped, dropped_detail, duplicate_reels = [], [], [], []
    seen_reels = set()
    for index, raw_reel in enumerate(raw_reels):
        reel = normalize_reel(raw_reel, allowed, index, stats)
        if not reel:
            title = clean(
                (raw_reel or {}).get("title") if isinstance(raw_reel, dict) else "", 70
            ) or f"reel {index + 1}"
            dropped.append(title)
            dropped_detail.append({"title": title, "reason": "no usable beats"})
            continue
        key = _norm_title(reel["title"])
        if key in seen_reels:
            # Two reels teaching the same concept waste render time and split
            # the learning flow, so the later one is reported, not shown.
            duplicate_reels.append(reel["title"])
            dropped_detail.append({"title": reel["title"], "reason": "duplicate concept"})
            continue
        seen_reels.add(key)
        reels.append(reel)

    covered_pages = sorted({page for reel in reels for page in reel.get("source_pages", [])})
    missing_pages = sorted(allowed - set(covered_pages))

    # Concept coverage: identified concepts are compared with the reels that
    # were actually generated, never with page references alone.
    identified = list(concepts or [])
    concepts_identified, duplicate_concepts, page_concepts = [], [], {}
    seen_keys = set()
    for concept in identified:
        title = _concept_title(concept)
        key = _norm_title(title)
        if not key:
            continue
        if key in seen_keys:
            if key not in duplicate_concepts:
                duplicate_concepts.append(key)
            continue
        seen_keys.add(key)
        concepts_identified.append(title)
        for page in _concept_pages(concept, allowed):
            page_concepts.setdefault(page, set()).add(key)

    taught, missing_concepts, concept_links = [], [], {}
    for concept in identified:
        title = _concept_title(concept)
        if _norm_title(title) not in seen_keys or title in taught:
            continue
        reel, basis = match_concept(
            title, _concept_pages(concept, allowed), reels, page_concepts
        )
        if reel:
            taught.append(title)
            concept_links[title] = {
                "reel_id": reel["id"],
                "reel_title": reel["title"],
                "basis": basis,
            }
        elif title not in missing_concepts:
            missing_concepts.append(title)

    reels_without_pages = [reel["title"] for reel in reels if not reel.get("source_pages")]
    fallback_reels = [reel["title"] for reel in reels if reel.get("recovered")]
    coverage_complete = bool(concepts_identified) and not missing_concepts and not duplicate_concepts
    coverage_verified = coverage_complete and not dropped and not reels_without_pages

    return {
        "reels": reels,
        "coverage": {
            "filename": filename,
            "reels_generated": len(reels),
            "reels_requested": len(raw_reels),
            "reels_dropped": dropped,
            "reels_dropped_detail": dropped_detail,
            "duplicate_reels": duplicate_reels,
            "fallback_reels": fallback_reels,
            "invalid_beats": stats.get("invalid_beats", 0),
            "duplicate_beats": stats.get("duplicate_beats", 0),
            "beats_truncated": stats.get("beats_truncated", 0),
            "beats_without_pages": stats.get("beats_without_pages", 0),
            "reels_without_pages": reels_without_pages,
            "pages_sent": sorted(allowed),
            "pages_represented": covered_pages,
            "pages_with_reels": covered_pages,
            "pages_without_reels": missing_pages,
            "missing_source_pages": missing_pages,
            "topics": sorted({reel["topic"] for reel in reels if reel.get("topic")}),
            "concepts_identified": concepts_identified,
            "concepts_taught": taught,
            "concepts_represented": taught,
            "concepts_missing": missing_concepts,
            "concept_links": concept_links,
            "duplicate_concepts": duplicate_concepts,
            "coverage_status": "complete" if coverage_complete else "estimated",
            "coverage_verified": coverage_verified,
        },
    }

