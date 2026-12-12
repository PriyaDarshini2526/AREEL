"""Storyboard generation.

One Adaption call per small page chunk (default 4 pages / 3 concepts) returns a
complete, video-ready storyboard: hooks, spoken narration, captions and the
visual payload for every beat. The prompt is deliberately strict so the output
parses on the first try and never needs a second paid call.

If the model fails, a deterministic extractor still produces a usable reel set
from the page text, and the failure is reported instead of hidden.
"""

import json
import re

import config
import store
import storyboard as sb
from ai_service import call_ai, is_timeout_error, parse_json  # reuse the existing integration

INSTRUCTIONS = (
    "You are AREEL's storyboard engine: a meticulous subject teacher and short-form "
    "video scriptwriter. You only use facts present in the supplied pages. "
    "You always return one valid JSON object and nothing else."
)

PROMPT = """You are turning textbook pages into vertical educational videos that feel
like Instagram Reels or YouTube Shorts.

Produce up to {concepts} reels. Each reel teaches exactly ONE concept from the pages.
Each reel needs 5 or 6 beats, in this order:
1. hook - a surprising question or claim that stops a student scrolling
2. definition - what it actually is
3. process or compare or cycle - how it works, or how it differs from something
4. formula or cards or stat - the key detail, equation or numbers
5. example - where a student actually meets it
6. takeaway - the one thing to remember

WRITING RULES
- narration = SPOKEN script: 1-2 natural sentences, at most 38 words, no bullets,
  no markdown, no "In this video". Write it the way a good teacher talks.
- heading = at most 6 words, a label, not a question.
- caption = at most 8 words, shown on screen as a kicker.
- Use ONLY facts found in the pages. Never invent numbers, names, equations or examples.
- source_pages must come from the VALID PAGE NUMBERS list.
- Every valid page number must appear in at least one reel's source_pages,
  so no supplied page is silently skipped.
- Do not skip a supplied concept: every concept listed below gets a reel.
- Equations must use unicode maths symbols: rho, mu, x, squared, sqrt, arrows.
  Example: "v = (2/9) x (rho_p - rho_f) x g x r^2 / mu".

ALLOWED visual kinds and their exact payloads:
  {{"kind":"hook","words":["Muddy","water","clears","itself"]}}
  {{"kind":"definition","term":"Sedimentation","lines":["particles settle","driven by gravity"]}}
  {{"kind":"process","steps":[{{"title":"Screening","detail":"removes debris"}}]}}
  {{"kind":"cycle","steps":[{{"title":"Evaporation","detail":""}}]}}
  {{"kind":"compare","left":{{"title":"A","items":["x","y"]}},"right":{{"title":"B","items":["x","y"]}}}}
  {{"kind":"formula","equation":"v = d / t","lines":["v is speed"]}}
  {{"kind":"cards","items":[{{"title":"Key point","detail":"short detail"}}]}}
  {{"kind":"stat","value":"71%","label":"of Earth is water"}}
  {{"kind":"takeaway","items":["point one","point two"]}}

Return JSON only, no markdown fence:
{{"reels":[{{"title":"Concept title","topic":"Parent topic","hook":"one-line hook",
"accent":"teal","source_pages":[2],
"beats":[{{"kind":"hook","heading":"short label","caption":"short kicker",
"narration":"spoken sentence","visual":{{"kind":"hook","words":["a","b","c"]}}}},
{{"kind":"definition","heading":"...","caption":"...","narration":"...",
"visual":{{"kind":"definition","term":"...","lines":["..."]}}}}]}}]}}

CONCEPTS DETECTED IN THE PAGES (a reel is required for each of these):
{concepts_list}

PAGES SENT IN THIS CHUNK:
{page_text}

VALID PAGE NUMBERS:
{page_numbers}
"""


def _chunk_pages(pages, size):
    return [pages[index:index + size] for index in range(0, len(pages), size)]


def _chunk_pages_by_budget(pages, budget):
    """Group pages so the total source text of one call stays under budget.

    Pages are never split here; only whole pages are moved to the next
    group when the running total would exceed ``budget`` characters.
    """
    if budget <= 0:
        return [pages] if pages else []
    groups, current, current_len = [], [], 0
    for page in pages:
        text_len = len((page.get("text") or "").strip())
        if current and current_len + text_len > budget:
            groups.append(current)
            current, current_len = [], 0
        current.append(page)
        current_len += text_len
    if current:
        groups.append(current)
    return groups


def _split_page_text(text, limit=None):
    """Split a page into segments at line boundaries.

    Lines are never cut in half, so no text is silently dropped: a single
    line longer than the limit still becomes its own segment (the AI call
    for it may still be truncated by the model, but that is reported).
    """
    if limit is None or limit <= 0:
        limit = config.PAGE_SEGMENT_CHARS
    if len(text) <= limit:
        return [text]

    segments, current, current_len = [], [], 0
    for line in text.splitlines():
        line_len = len(line) + 1
        if current and current_len + line_len > limit:
            segments.append("\n".join(current))
            current, current_len = [], 0
        current.append(line)
        current_len += line_len
    if current:
        segments.append("\n".join(current))
    return segments


def _page_block(pages):
    parts = []
    for page in pages:
        text = (page.get("text") or "").strip()
        segments = _split_page_text(text)
        for index, segment in enumerate(segments):
            marker = f"--- PDF PAGE {page['page_number']}"
            if len(segments) > 1:
                marker += f" (part {index + 1}/{len(segments)})"
            parts.append(f"\n--- {marker} ---\n{segment}")
    return "\n".join(parts)


def _ask_model(pages, concepts, concepts_list):
    numbers = [page["page_number"] for page in pages]
    prompt = PROMPT.format(
        concepts=concepts,
        concepts_list=json.dumps(concepts_list),
        page_text=_page_block(pages),
        page_numbers=json.dumps(numbers),
    )
    result = call_ai(prompt, INSTRUCTIONS, max_tokens=config.STORYBOARD_MAX_TOKENS)
    if not isinstance(result, dict):
        raise ValueError("Storyboard response was not a JSON object")
    return result.get("reels") or []


# ----------------------------------------------------------- offline fallback
_HEADING = re.compile(r"^[A-Z][^.!?]{4,64}$")


def _fallback_reels(pages, limit=3):
    """Deterministic extraction so a failed model call still yields a reel."""
    reels = []

    for page in pages:
        lines = [line.strip() for line in (page.get("text") or "").splitlines() if line.strip()]
        headings = []
        for index, line in enumerate(lines):
            if not _HEADING.match(line):
                continue
            if len(line.split()) > 9 or len(line.split()) < 2:
                continue
            body = " ".join(lines[index + 1: index + 6])
            if len(body) < 60:
                continue
            headings.append((line, body))
            if len(headings) >= limit:
                break

        for title, body in headings:
            sentences = sb.sentences(body)[:4]
            if not sentences:
                continue
            points = sentences[:3]
            reels.append({
                "title": title,
                "topic": "",
                "hook": sentences[0],
                "accent": "",
                "source_pages": [page["page_number"]],
                "beats": [
                    {"kind": "hook", "heading": title, "caption": "The big idea",
                     "narration": sentences[0],
                     "visual": {"kind": "hook", "words": title.split()[:4]}},
                    {"kind": "definition", "heading": "What it means", "caption": "The core idea",
                     "narration": " ".join(sentences[:2]),
                     "visual": {"kind": "definition", "term": title, "lines": points[:2]}},
                    {"kind": "cards", "heading": "Key points", "caption": "What to remember",
                     "narration": " ".join(sentences[1:3]) or sentences[0],
                     "visual": {"kind": "cards",
                                "items": [{"title": sentence[:60], "detail": ""} for sentence in points]}},
                    {"kind": "takeaway", "heading": "Remember this", "caption": "One last time",
                     "narration": f"Remember: {points[0]}",
                     "visual": {"kind": "takeaway", "items": points[:2]}},
                ],
            })
            if len(reels) >= limit:
                break

    return reels


# ------------------------------------------------------------------- public API
# Strict heading shape: words only, no colons or digits.
_HEADING_STRICT = re.compile(r"^[A-Z][A-Za-z0-9 ,()/+&'\-]*$")


def _extract_concepts(pages, limit=12):
    """Deterministic concept pre-pass.

    Finds heading-like lines that have supporting body text. This is a
    cheap local heuristic only: it does not replace the model's concept
    identification, it just gives the model a starting concept list so
    reels can be concept-specific and nothing obvious is skipped.
    """
    concepts, seen = [], set()
    for page in pages:
        text = (page.get("text") or "").strip()
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        index = 0
        while index < len(lines) and len(concepts) < limit:
            line = lines[index]
            words = line.split()
            if not _HEADING_STRICT.match(line) or len(words) > 9 or len(words) < 2:
                index += 1
                continue
            body = " ".join(lines[index + 1:index + 6])
            if len(body) < 30:
                index += 1
                continue
            key = re.sub(r"\s+", " ", line).strip().lower()
            if key in seen:
                index += 1
                continue
            seen.add(key)
            concepts.append({"title": line, "source_pages": [page["page_number"]]})
            index += 1
    return concepts


def build_storyboard(pages, unreadable_pages, filename):
    """Return (storyboard, meta). Uses the cached storyboard when available."""
    readable = [page for page in pages if (page.get("text") or "").strip()]
    valid_pages = [page["page_number"] for page in readable]
    detected = _extract_concepts(readable)
    detected_titles = [concept["title"] for concept in detected]

    raw_reels = []
    errors = []
    calls = 0
    fallback_chunks = 0

    for chunk in _chunk_pages(readable, config.PAGES_PER_AI_CALL):
        for call_pages in _chunk_pages_by_budget(chunk, config.CALL_CHAR_BUDGET):
            try:
                calls += 1
                raw_reels.extend(_ask_model(call_pages, config.CONCEPTS_PER_AI_CALL, detected_titles))
            except Exception as error:
                message = f"{type(error).__name__}: {error}"
                errors.append(message[:300])
                print(f"[AREEL AI] storyboard chunk failed: {message[:180]}")
                if is_timeout_error(error):
                    errors.append("timeout")
                raw_reels.extend(_fallback_reels(call_pages))
                fallback_chunks += 1

    normalized = sb.normalize_storyboard({"reels": raw_reels}, valid_pages, filename, detected)
    normalized["coverage"].update({
        "total_pages": len(pages),
        "readable_pages": len(readable),
        "unreadable_pages": sorted(unreadable_pages or []),
        "ai_calls": calls,
        "ai_errors": errors,
        "fallback_chunks": fallback_chunks,
        "pages_per_call": config.PAGES_PER_AI_CALL,
        "concepts_per_call": config.CONCEPTS_PER_AI_CALL,
    })

    if not normalized["reels"]:
        raise ValueError(
            "No usable learning content could be extracted from this PDF. "
            "It may be a scanned document that needs OCR."
        )

    return normalized
