"""Per-concept learning flow: Answer -> Reel -> Quick Check -> Meme Reward.

Everything in this module is built from data AREEL already has on disk:

* the answer presentation is assembled from the reel's own storyboard beats,
* the concept quiz reuses the reel's narration and the other reel titles,
* the meme reward card is drawn locally as SVG.

No AI call is made here and no new source reference is invented: every page
number and every sentence comes from the stored storyboard for the PDF.
"""

import hashlib
import html as _html
import os
import re
import time

import config
import store

STAGES = ("answer", "reel", "quiz", "meme")
VERSION = "lesson-1"
MAX_OPTIONS = 4
MIN_OPTIONS = 2

SECTION_LABELS = {
    "hook": "Introduction",
    "definition": "Definition",
    "process": "Mechanism",
    "cycle": "Mechanism",
    "timeline": "Sequence",
    "formula": "Formula",
    "equation": "Formula",
    "compare": "Comparison",
    "stat": "Key number",
    "cards": "Key points",
    "example": "Example",
    "takeaway": "Takeaway",
}

REWARD_TITLES = (
    (1.0, "TOPPER ENERGY"),
    (0.8, "BIG BRAIN MODE"),
    (0.6, "ACADEMIC COMEBACK"),
)

MEME_LINES = (
    "Me, finally understanding {topic} at 2 a.m.",
    "When {topic} stops being a mystery and starts being a personality.",
    "{topic} said 'pay attention' and I took that personally.",
    "Nobody asked, but here is {topic} again, explained by me.",
    "My brain during {topic}: buffering... buffering... loaded.",
    "That feeling when {topic} finally clicks in the exam hall.",
    "Current status: emotionally attached to {topic}.",
    "{topic} on the inside vs. my notes on the outside.",
)

DIAGRAM_W, DIAGRAM_H = 600, 300


# ------------------------------------------------------------------- utilities
def _clean(value, limit=400):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-") + "..."
    return text


def _sentences(text):
    parts = re.split(r"(?<=[.!?])\s+", str(text or "").strip())
    return [part.strip() for part in parts if len(part.strip()) > 12]


def _norm(value):
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def _key(value):
    return re.sub(r"[^a-z0-9]+", " ", _norm(value)).strip()


def _seed(*parts):
    return int(hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:12], 16)


def _shuffle(items, seed):
    """Deterministic shuffle: same content always produces the same quiz."""
    out = list(items)
    state = seed or 1
    for index in range(len(out) - 1, 0, -1):
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        swap = state % (index + 1)
        out[index], out[swap] = out[swap], out[index]
    return out


def _safe_id(document_id):
    safe = re.sub(r"[^a-zA-Z0-9_-]", "", str(document_id or ""))
    if not safe:
        raise ValueError("Invalid document id.")
    return safe


def _state_path(document_id):
    return os.path.join(config.PROGRESS_DIR, f"{_safe_id(document_id)}-lesson.json")


def _vault_path(document_id):
    return os.path.join(config.REWARD_DIR, f"{_safe_id(document_id)}.json")


# ------------------------------------------------------- answer presentation
def _beat_points(beat):
    """Every readable line a beat can contribute, taken from its own payload."""
    visual = beat.get("visual") or {}
    points = []
    for sentence in _sentences(beat.get("narration")):
        points.append(_clean(sentence, 220))
    for item in visual.get("items") or []:
        if isinstance(item, dict):
            title = _clean(item.get("title"), 140)
            detail = _clean(item.get("detail"), 160)
            points.append(f"{title} — {detail}" if title and detail else (title or detail))
        else:
            points.append(_clean(item, 140))
    for step in visual.get("steps") or []:
        if isinstance(step, dict):
            title = _clean(step.get("title"), 120)
            detail = _clean(step.get("detail"), 120)
            points.append(f"{title} — {detail}" if title and detail else (title or detail))
        else:
            points.append(_clean(step, 120))
    if visual.get("equation"):
        points.append(_clean(visual.get("equation"), 160))
    if visual.get("value"):
        label = _clean(visual.get("label"), 120)
        points.append(f"{_clean(visual['value'], 40)} {label}".strip())
    for side in (visual.get("left"), visual.get("right")):
        if isinstance(side, dict):
            for item in side.get("items") or []:
                points.append(_clean(item, 140))
    return [point for point in points if point]


def _beat_keywords(beat):
    visual = beat.get("visual") or {}
    words = []
    for value in (visual.get("term"), visual.get("label")):
        text = _clean(value, 60)
        if text:
            words.append(text)
    if beat.get("heading"):
        words.append(_clean(beat.get("heading"), 60))
    return words


def answer_for(reel, index):
    """Assemble the exam-ready answer for one concept from its own beats."""
    beats = reel.get("beats") or []
    title = _clean(reel.get("title") or f"Concept {index + 1}", 120)
    intro = _clean(reel.get("hook"), 320)
    sections, keywords, takeaway, example = [], [], [], []

    for beat in beats:
        kind = _norm(beat.get("kind"))
        points = _beat_points(beat)
        if kind == "takeaway":
            for point in points:
                if point not in takeaway:
                    takeaway.append(point)
            continue
        if not points:
            continue
        heading = _clean(beat.get("heading"), 110) or SECTION_LABELS.get(kind, "Key idea")
        if not intro and kind in ("definition", "cards"):
            intro = points[0]
        section = {
            "kind": kind,
            "label": SECTION_LABELS.get(kind, "Key idea"),
            "heading": heading,
            "points": points[:4],
        }
        if kind == "example":
            example.append(section)
        if not sections or sections[-1]["heading"] != heading:
            sections.append(section)
        for word in _beat_keywords(beat):
            if _key(word) and word not in keywords:
                keywords.append(word)

    if not intro:
        intro = sections[0]["points"][0] if sections and sections[0]["points"] else title
    if not takeaway:
        takeaway = [intro]

    pages = [page for page in (reel.get("source_pages") or []) if isinstance(page, int)]
    return {
        "index": index,
        "title": title,
        "topic": _clean(reel.get("topic"), 80),
        "intro": intro,
        "sections": sections,
        "keywords": keywords[:8],
        "example": example[:1],
        "takeaway": takeaway[:3],
        "pages": pages,
        "has_sections": bool(sections),
    }


# ------------------------------------------------------------ concept diagram
def _wrap(text, size):
    words = _clean(text, 200).split()
    lines, current = [], ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if len(candidate) > size and current:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines[:3]


def _svg_text(x, y, text, size=17, weight="700", fill="#29243F", anchor="start"):
    return (
        f'<text x="{x}" y="{y}" font-family="Segoe UI,Inter,sans-serif" font-size="{size}" '
        f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{_html.escape(text)}</text>'
    )


def diagram_svg(reel, accent="#8B75FF", accent2="#FF83B7"):
    """A concept-specific diagram drawn from the reel's own visual data.

    The shape follows the beat that carries the most structure: a process
    becomes a flow, a comparison becomes two columns, a formula becomes an
    equation card, anything else becomes labelled key points. It is never an
    empty placeholder: if a reel has no visual structure at all the diagram is
    built from its own narration sentences.
    """
    beats = reel.get("beats") or []
    chosen, kind = None, "cards"
    for beat in beats:
        visual = beat.get("visual") or {}
        candidate = _norm(visual.get("kind") or beat.get("kind"))
        if candidate in ("process", "cycle", "timeline") and len(visual.get("steps") or []) >= 2:
            chosen, kind = visual, "flow"
            break
        if candidate == "compare" and visual.get("left") and visual.get("right"):
            chosen, kind = visual, "compare"
            break
        if candidate == "formula" and visual.get("equation"):
            chosen, kind = visual, "formula"
            break
        if candidate in ("definition", "cards") and (visual.get("items") or []):
            chosen, kind = visual, "cards"
    if chosen is None:
        for beat in beats:
            visual = beat.get("visual") or {}
            if visual.get("items") or visual.get("steps"):
                chosen = visual
                kind = "cards" if visual.get("items") else "flow"
                break
    if chosen is None:
        points = []
        for beat in beats:
            points.extend(_sentences(beat.get("narration")))
        chosen = {"items": [{"title": _clean(point, 60), "detail": ""} for point in points[:3]]}
        kind = "cards"

    parts = [
        f'<svg viewBox="0 0 {DIAGRAM_W} {DIAGRAM_H}" role="img" '
        f'aria-label="{_html.escape(_clean(reel.get("title"), 90))} diagram" '
        'xmlns="http://www.w3.org/2000/svg">',
        "<defs>",
        f'<linearGradient id="areelDiagramBg" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0%" stop-color="{accent}" stop-opacity="0.20"/>'
        f'<stop offset="100%" stop-color="{accent2}" stop-opacity="0.16"/></linearGradient>',
        "</defs>",
        f'<rect x="0" y="0" width="{DIAGRAM_W}" height="{DIAGRAM_H}" rx="26" fill="url(#areelDiagramBg)"/>',
        f'<rect x="1.5" y="1.5" width="{DIAGRAM_W - 3}" height="{DIAGRAM_H - 3}" rx="25" '
        f'fill="none" stroke="{accent}" stroke-opacity="0.35" stroke-width="3"/>',
        _svg_text(26, 42, _clean(reel.get("title"), 46), 22, "800", "#29243F"),
    ]

    if kind == "flow":
        steps = [step for step in (chosen.get("steps") or [])[:3]]
        box_w = 168
        gap = 18
        start = 26
        for position, step in enumerate(steps):
            title = step.get("title") if isinstance(step, dict) else step
            x = start + position * (box_w + gap)
            parts.append(
                f'<rect x="{x}" y="92" width="{box_w}" height="118" rx="18" fill="#FFFFFF" '
                f'fill-opacity="0.92" stroke="{accent}" stroke-opacity="0.45" stroke-width="2"/>'
            )
            for line_index, line in enumerate(_wrap(title, 20)[:3]):
                parts.append(_svg_text(x + box_w / 2, 128 + line_index * 22, line, 15, "700", "#29243F", "middle"))
            parts.append(
                f'<circle cx="{x + 26}" cy="186" r="13" fill="{accent}"/>'
            )
            parts.append(_svg_text(x + 26, 191, str(position + 1), 14, "800", "#FFFFFF", "middle"))
            if position < len(steps) - 1:
                parts.append(
                    f'<path d="M{x + box_w + 2} 151 L{x + box_w + gap - 3} 151" stroke="{accent}" '
                    'stroke-width="3" stroke-linecap="round"/>'
                )
    elif kind == "compare":
        left = chosen.get("left") or {}
        right = chosen.get("right") or {}
        for position, side in enumerate((left, right)):
            x = 26 + position * 282
            parts.append(
                f'<rect x="{x}" y="80" width="266" height="190" rx="18" fill="#FFFFFF" '
                f'fill-opacity="0.92" stroke="{accent if position == 0 else accent2}" '
                'stroke-opacity="0.45" stroke-width="2"/>'
            )
            parts.append(_svg_text(x + 16, 108, _clean(side.get("title"), 28) or "Option", 15, "800"))
            for line_index, item in enumerate((side.get("items") or [])[:4]):
                for wrap_index, line in enumerate(_wrap(item, 34)[:1]):
                    parts.append(_svg_text(x + 16, 138 + line_index * 30, "- " + line, 13, "600", "#4A4658"))
    elif kind == "formula":
        equation = _clean(chosen.get("equation"), 60)
        parts.append(
            f'<rect x="60" y="100" width="{DIAGRAM_W - 120}" height="110" rx="20" fill="#FFFFFF" '
            f'fill-opacity="0.95" stroke="{accent}" stroke-opacity="0.5" stroke-width="2"/>'
        )
        parts.append(_svg_text(DIAGRAM_W / 2, 168, equation, 30, "800", "#29243F", "middle"))
    else:
        items = chosen.get("items") or []
        for position, item in enumerate(items[:3]):
            title = item.get("title") if isinstance(item, dict) else item
            y = 88 + position * 66
            parts.append(
                f'<rect x="26" y="{y}" width="{DIAGRAM_W - 52}" height="54" rx="16" fill="#FFFFFF" '
                f'fill-opacity="0.92" stroke="{accent}" stroke-opacity="0.35" stroke-width="2"/>'
            )
            parts.append(f'<circle cx="52" cy="{y + 27}" r="8" fill="{accent2}"/>')
            parts.append(_svg_text(72, y + 33, _clean(title, 58), 15, "700", "#29243F"))

    parts.append(_svg_text(DIAGRAM_W - 26, DIAGRAM_H - 20, config.BRAND, 16, "800", accent, "end"))
    parts.append("</svg>")
    return "".join(parts)


# --------------------------------------------------------------- concept quiz
def _question(question, correct, distractors, pages, explanation):
    options = []
    for option in [correct] + list(distractors):
        text = _clean(option, 160)
        if text and _key(text) not in {_key(existing) for existing in options}:
            options.append(text)
    if len(options) < MIN_OPTIONS:
        return None
    options = options[:MAX_OPTIONS]
    options = _shuffle(options, _seed(question, correct))
    answer = next(index for index, option in enumerate(options) if _key(option) == _key(correct))
    return {
        "question": _clean(question, 400),
        "options": options,
        "answer": answer,
        "explanation": _clean(explanation, 240),
        "source_pages": pages,
    }


def concept_quiz(reel, reels, index):
    """Build a short, source-grounded quiz for one concept. No AI involved.

    Every sentence and every title used here already exists in the stored
    storyboard, so a question can never introduce a fact the PDF did not
    contain. Questions that cannot be built honestly are simply not built.
    """
    title = _clean(reel.get("title"), 120)
    if not title:
        return []
    pages = [page for page in (reel.get("source_pages") or []) if isinstance(page, int)]
    other_titles = [
        _clean(other.get("title"), 120)
        for other in reels
        if _clean(other.get("title"), 120) and _norm(other.get("title")) != _norm(title)
    ]
    other_sentences = []
    for other in reels:
        if _norm(other.get("title")) == _norm(title):
            continue
        for beat in other.get("beats") or []:
            for sentence in _sentences(beat.get("narration")):
                if sentence not in other_sentences:
                    other_sentences.append(_clean(sentence, 160))

    own_sentences = []
    for beat in reel.get("beats") or []:
        for sentence in _sentences(beat.get("narration")):
            if _key(sentence) not in {_key(existing) for existing in own_sentences}:
                own_sentences.append(_clean(sentence, 200))

    questions = []

    # 1. Identify the concept from its own narration.
    if own_sentences and other_titles:
        seed = _seed(title, own_sentences[0])
        sentence = own_sentences[seed % len(own_sentences)]
        built = _question(
            f'Which concept does this describe: "{sentence}"?',
            title,
            other_titles[:3],
            pages,
            f'This description comes from the "{title}" concept.',
        )
        if built:
            questions.append(built)

    # 2. Pick the statement that belongs to this concept.
    if own_sentences and other_sentences:
        built = _question(
            f"Which statement belongs to {title}?",
            own_sentences[-1],
            other_sentences[:3],
            pages,
            f'That sentence is narrated in the "{title}" reel.',
        )
        if built:
            questions.append(built)

    # 3. Recognise a second statement of this concept.
    if len(own_sentences) >= 2 and other_sentences:
        built = _question(
            f"Which of these is also part of {title}?",
            own_sentences[0],
            other_sentences[1:4] or other_sentences[:3],
            pages,
            f'Also narrated in the "{title}" reel.',
        )
        if built and built["question"] not in {item["question"] for item in questions}:
            questions.append(built)

    for position, item in enumerate(questions):
        item["id"] = "cq" + hashlib.sha256(
            _norm(f"{index}|{item['question']}").encode("utf-8")
        ).hexdigest()[:10]
        item["reel_index"] = index
        item["reel_title"] = title
        item["position"] = position + 1
    return questions


# ------------------------------------------------------------------ rewards
def reward_title(correct, total):
    if total <= 0:
        return "KEEP LEVELING UP"
    ratio = correct / total
    for threshold, label in REWARD_TITLES:
        if ratio >= threshold - 1e-9:
            return label
    return "KEEP LEVELING UP"


def meme_caption(topic, title):
    topic = _clean(topic or title or "this concept", 40)
    seed = _seed(topic, title)
    return MEME_LINES[seed % len(MEME_LINES)].format(topic=topic)


def meme_svg(topic, title, reward, caption, accent="#8B75FF", accent2="#FF83B7"):
    topic_text = _clean(topic or title, 26) or "This concept"
    parts = [
        f'<svg viewBox="0 0 {DIAGRAM_W} {DIAGRAM_H}" role="img" '
        f'aria-label="{_html.escape(caption)}" xmlns="http://www.w3.org/2000/svg">',
        "<defs>",
        '<linearGradient id="areelMemeBg" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#FFE0EC"/><stop offset="55%" stop-color="#E9DEFF"/>'
        '<stop offset="100%" stop-color="#D9F5EA"/></linearGradient>',
        "</defs>",
        f'<rect width="{DIAGRAM_W}" height="{DIAGRAM_H}" rx="26" fill="url(#areelMemeBg)"/>',
        f'<circle cx="86" cy="72" r="44" fill="{accent}" fill-opacity="0.20"/>',
        f'<circle cx="528" cy="252" r="62" fill="{accent2}" fill-opacity="0.18"/>',
        f'<circle cx="520" cy="64" r="22" fill="#FFC857" fill-opacity="0.55"/>',
        _svg_text(DIAGRAM_W / 2, 118, "TOPIC", 14, "800", "#7C7692", "middle"),
        _svg_text(DIAGRAM_W / 2, 166, topic_text, 40, "800", "#29243F", "middle"),
        _svg_text(DIAGRAM_W / 2, 206, reward, 18, "800", accent, "middle"),
    ]
    for line_index, line in enumerate(_wrap(caption, 44)[:3]):
        parts.append(_svg_text(DIAGRAM_W / 2, 244 + line_index * 22, line, 15, "600", "#4A4658", "middle"))
    parts.append(_svg_text(DIAGRAM_W / 2, DIAGRAM_H - 18, config.BRAND, 16, "800", "#29243F", "middle"))
    parts.append("</svg>")
    return "".join(parts)


def _read_vault(document_id):
    payload = store.read_json(_vault_path(document_id), None)
    if not isinstance(payload, dict):
        payload = {"document_id": document_id, "version": VERSION, "cards": {}}
    cards = payload.get("cards")
    if not isinstance(cards, dict):
        cards = {}
        payload["cards"] = cards
    return payload


def card_for(document_id, index, title, topic, correct, total):
    """Get-or-create the reward card for one concept.

    A card is created once and then reused, so refreshing, revisiting or
    retrying the quiz can never duplicate a reward.
    """
    vault = _read_vault(document_id)
    key = str(int(index))
    existing = vault["cards"].get(key)
    if isinstance(existing, dict):
        return existing

    reward = reward_title(correct, total)
    caption = meme_caption(topic, title)
    card = {
        "id": "meme_" + hashlib.sha256(
            _norm(f"{document_id}|{key}").encode("utf-8")
        ).hexdigest()[:12],
        "document_id": document_id,
        "concept_index": int(index),
        "title": _clean(title, 120),
        "topic": _clean(topic, 80),
        "score": int(correct),
        "total": int(total),
        "stars": int(correct),
        "reward": reward,
        "caption": caption,
        "image": meme_svg(topic, title, reward, caption),
        "collected": False,
        "created_at": time.strftime("%d %b %Y, %I:%M %p"),
    }
    vault["cards"][key] = card
    vault["updated_at"] = card["created_at"]
    store.write_json(_vault_path(document_id), vault)
    return card


def collect_card(document_id, index):
    """Mark a card as saved in the Meme Vault. Idempotent."""
    vault = _read_vault(document_id)
    key = str(int(index))
    card = vault["cards"].get(key)
    if not isinstance(card, dict):
        return None
    if not card.get("collected"):
        card["collected"] = True
        card["collected_at"] = time.strftime("%d %b %Y, %I:%M %p")
        vault["updated_at"] = card["collected_at"]
        store.write_json(_vault_path(document_id), vault)
    return card


def vault_cards(document_id=None):
    """Every collected card, newest first. Used by the Meme Vault page."""
    cards = []
    try:
        names = sorted(os.listdir(config.REWARD_DIR))
    except OSError:
        return cards
    for name in names:
        if not name.endswith(".json"):
            continue
        if document_id and name != f"{_safe_id(document_id)}.json":
            continue
        payload = store.read_json(os.path.join(config.REWARD_DIR, name), None)
        if not isinstance(payload, dict):
            continue
        for card in (payload.get("cards") or {}).values():
            if isinstance(card, dict) and card.get("collected"):
                cards.append(card)
    cards.sort(key=lambda card: card.get("collected_at") or "", reverse=True)
    return cards


# --------------------------------------------------------------- flow state
def read_state(document_id):
    payload = store.read_json(_state_path(document_id), None)
    if not isinstance(payload, dict) or payload.get("version") != VERSION:
        payload = {"version": VERSION, "concepts": {}}
    if not isinstance(payload.get("concepts"), dict):
        payload["concepts"] = {}
    return payload


def _concept_state(state, index):
    key = str(int(index))
    record = state["concepts"].get(key)
    if not isinstance(record, dict):
        record = {}
    record.setdefault("stage", "answer")
    record.setdefault("answered", {})
    record.setdefault("stars", {})
    record.setdefault("complete", False)
    state["concepts"][key] = record
    return record


def save_stage(document_id, index, stage):
    if stage not in STAGES:
        raise ValueError("Unknown stage.")
    state = read_state(document_id)
    record = _concept_state(state, index)
    if STAGES.index(stage) > STAGES.index(record.get("stage", "answer")):
        record["stage"] = stage
    state["updated_at"] = time.strftime("%d %b %Y, %I:%M %p")
    store.write_json(_state_path(document_id), state)
    return record


def record_answer(document_id, index, quiz, question_id, correct):
    """Record one attempt. Stars are awarded once and never taken away."""
    question_id = str(question_id or "")
    question = next((item for item in quiz if item.get("id") == question_id), None)
    if question is None:
        raise ValueError("Unknown question.")

    state = read_state(document_id)
    record = _concept_state(state, index)
    answered = record["answered"]
    entry = answered.get(question_id)
    if not isinstance(entry, dict):
        entry = {"attempts": 0, "correct": False}
    entry["attempts"] = int(entry.get("attempts") or 0) + 1
    awarded = False
    if correct and not entry.get("correct"):
        entry["correct"] = True
        awarded = True
    answered[question_id] = entry
    if correct:
        record["stars"][question_id] = True

    correct_count = sum(1 for item in quiz if (answered.get(item["id"]) or {}).get("correct"))
    total = len(quiz)
    record["correct"] = correct_count
    record["total"] = total
    record["complete"] = total > 0 and correct_count == total
    state["updated_at"] = time.strftime("%d %b %Y, %I:%M %p")
    store.write_json(_state_path(document_id), state)

    return {
        "awarded": awarded,
        "correct": correct_count,
        "total": total,
        "stars": correct_count,
        "complete": record["complete"],
        "answered": answered,
    }


def _next_stage(record, quiz, card):
    """Where a student should land when the page is opened or refreshed."""
    stage = record.get("stage", "answer")
    if not quiz:
        # No source-grounded question could be built for this concept, so the
        # quiz stage is skipped honestly instead of asking an invented one.
        return "reel" if stage == "answer" else ("meme" if stage == "reel" else stage)
    if stage == "quiz" and record.get("complete"):
        return "meme"
    if stage == "meme" and not isinstance(card, dict):
        return "quiz"
    return stage


def build(document):
    """Everything the watch page needs to run the per-concept flow."""
    document_id = document.get("id")
    reels = document.get("reels") or []
    state = read_state(document_id)
    vault = _read_vault(document_id)

    concepts = []
    for index, reel in enumerate(reels):
        record = _concept_state(state, index)
        quiz = concept_quiz(reel, reels, index)
        card = vault["cards"].get(str(index))
        stage = _next_stage(record, quiz, card)
        concepts.append(
            {
                "index": index,
                "title": _clean(reel.get("title"), 120),
                "topic": _clean(reel.get("topic"), 80),
                "answer": answer_for(reel, index),
                "diagram": diagram_svg(reel),
                "quiz": quiz,
                "stage": stage,
                "state": {
                    "stage": stage,
                    "answered": record.get("answered") or {},
                    "stars": record.get("stars") or {},
                    "correct": record.get("correct", 0),
                    "total": record.get("total", len(quiz)),
                    "complete": bool(record.get("complete")),
                    # A reward is only shown once the concept has actually been
                    # finished, so a refresh can never skip the quiz.
                    "memorize": bool(stage == "meme" and record.get("complete")),
                },
                "reward": card if isinstance(card, dict) else None,
            }
        )

    next_index = None
    for concept in concepts:
        if not (concept["state"]["memorize"] and concept["stage"] == "meme"):
            next_index = concept["index"]
            break
    if next_index is None and concepts:
        next_index = len(concepts) - 1

    return {
        "version": VERSION,
        "document_id": document_id,
        "concepts": concepts,
        "next": 0 if next_index is None else next_index,
        "stages": list(STAGES),
    }
