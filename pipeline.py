"""Document pipeline: PDF pages -> storyboard -> persisted document.

The only paid step is the storyboard. It is cached by PDF content hash, so
uploading the same file twice never calls the model twice.
"""

import time

import config
import content_ai
import store


def create_document(pages, unreadable_pages, filename, pdf_hash):
    """Build (or reuse) a document record. Returns (document, meta)."""
    meta = {"ai_calls": 0, "cached_storyboard": False}

    storyboard = store.get_cached_storyboard(pdf_hash)
    if storyboard:
        meta["cached_storyboard"] = True
        print(f"[AREEL] Reusing cached storyboard for {pdf_hash[:10]}")
    else:
        storyboard = content_ai.build_storyboard(pages, unreadable_pages, filename)
        store.cache_storyboard(pdf_hash, storyboard)

    coverage = dict(storyboard.get("coverage", {}))
    coverage["storyboard_version"] = config.STORYBOARD_VERSION
    coverage["storyboard_source"] = "cache" if meta.get("cached_storyboard") else "generated"
    if meta.get("cached_storyboard"):
        coverage["cache_hits"] = int(coverage.get("cache_hits", 0)) + 1
    meta["ai_calls"] = 0 if meta["cached_storyboard"] else coverage.get("ai_calls", 0)

    document_id = store.new_document_id(pdf_hash, filename)
    existing = store.get_document(document_id)

    document = {
        "id": document_id,
        "filename": filename,
        "pdf_hash": pdf_hash,
        "created_at": (existing or {}).get("created_at")
        or time.strftime("%d %b %Y, %I:%M %p"),
        "total_pages": len(pages),
        "readable_pages": len([page for page in pages if (page.get("text") or "").strip()]),
        "unreadable_pages": sorted(unreadable_pages or []),
        "reels": storyboard.get("reels", []),
        "coverage": coverage,
        "pipeline": {
            "name": "video",
            "style_version": config.STYLE_VERSION,
            "storyboard_version": config.STORYBOARD_VERSION,
            "pages_per_call": config.PAGES_PER_AI_CALL,
            "concepts_per_call": config.CONCEPTS_PER_AI_CALL,
        },
    }

    store.save_document(document)
    return document, meta


# Scene-progress vocabulary is deliberately limited to six labels. Every beat
# kind maps into one of them so the indicator never invents a heading.
STORYBOARDING = "storyboarding"
READY = "ready"
ERROR = "error"


def shell_document(pages, unreadable_pages, filename, pdf_hash):
    """Save a document right after extraction, before the paid AI storyboard.

    The watch page can open immediately and show progress while the storyboard
    is built in the background (Study While You Wait).
    """
    document_id = store.new_document_id(pdf_hash, filename)
    existing = store.get_document(document_id) or {}
    document = {
        "id": document_id,
        "filename": filename,
        "pdf_hash": pdf_hash,
        "created_at": existing.get("created_at") or time.strftime("%d %b %Y, %I:%M %p"),
        "total_pages": len(pages),
        "readable_pages": len([page for page in pages if (page.get("text") or "").strip()]),
        "unreadable_pages": sorted(unreadable_pages or []),
        "reels": [],
        "coverage": {},
        "status": STORYBOARDING,
        "status_error": None,
        "pipeline": {
            "name": "video",
            "style_version": config.STYLE_VERSION,
            "storyboard_version": config.STORYBOARD_VERSION,
            "pages_per_call": config.PAGES_PER_AI_CALL,
            "concepts_per_call": config.CONCEPTS_PER_AI_CALL,
        },
    }
    store.save_document(document)
    return document


def apply_storyboard(document, storyboard, cached=False):
    """Attach a finished storyboard to its document and mark it ready."""
    coverage = dict(storyboard.get("coverage", {}))
    # Say plainly where this storyboard came from: a cache hit is never
    # presented as freshly generated work.
    coverage["storyboard_version"] = config.STORYBOARD_VERSION
    coverage["storyboard_source"] = "cache" if cached else "generated"
    if cached:
        coverage["cache_hits"] = int(coverage.get("cache_hits", 0)) + 1
    reels = storyboard.get("reels", [])
    document["reels"] = reels
    document["coverage"] = coverage
    if reels:
        document["status"] = READY
        document["status_error"] = None
    else:
        document["status"] = ERROR
        document["status_error"] = (
            "No concepts could be built from this PDF's extracted text."
        )
    store.save_document(document)
    return document


def document_stage(document):
    """Storyboard lifecycle stage. Legacy documents (no status) are ready."""
    if not document:
        return "missing"
    status = document.get("status")
    if status:
        return status
    return READY if document.get("reels") else STORYBOARDING


BEAT_LABELS = {
    "hook": "Hook",
    "definition": "Definition",
    "process": "Mechanism",
    "cycle": "Mechanism",
    "timeline": "Mechanism",
    "formula": "Mechanism",
    "equation": "Mechanism",
    "graph": "Mechanism",
    "diagram": "Mechanism",
    "cards": "Definition",
    "stat": "Mechanism",
    "compare": "Comparison",
    "example": "Example",
    "takeaway": "Takeaway",
}


def beat_label(kind):
    return BEAT_LABELS.get(str(kind or "").lower(), str(kind or "Beat").title())


def reel_view(document, index, reel):
    """Template-safe reel summary including render state."""
    urls = store.media_urls(document["id"], reel)
    meta = store.read_json(store.reel_paths(document["id"], reel)["meta"], {}) or {}
    beats = reel.get("beats", [])
    takeaway_items = []
    for beat in reversed(beats):
        if str(beat.get("kind", "")).lower() == "takeaway":
            visual = beat.get("visual") or {}
            takeaway_items = list(visual.get("items") or visual.get("bullets") or [])
            break
    return {
        "index": index,
        "id": reel.get("id"),
        "title": reel.get("title"),
        "topic": reel.get("topic"),
        "hook": reel.get("hook"),
        "accent": reel.get("accent"),
        "source_pages": reel.get("source_pages", []),
        "beat_count": len(beats),
        "beats": [{"kind": beat.get("kind", ""), "label": beat_label(beat.get("kind", ""))}
                  for beat in beats],
        "scene_durations": meta.get("scene_durations") or [],
        "takeaway_items": takeaway_items,
        "narration": " ".join(beat.get("narration", "") for beat in beats[:1]),
        "ready": urls["ready"],
        "video_url": urls["video"],
        "poster_url": urls["poster"],
        "duration": meta.get("duration"),
        "has_audio": meta.get("has_audio", False),
    }


def document_view(document):
    """Everything the watch page needs, with no page text in the payload."""
    reels = [reel_view(document, index, reel) for index, reel in enumerate(document.get("reels", []))]
    coverage = document.get("coverage", {})

    pages_sent = coverage.get("pages_sent") or []
    pages_covered = coverage.get("pages_with_reels") or []
    pages_missing = coverage.get("pages_without_reels") or []

    return {
        "id": document["id"],
        "filename": document.get("filename"),
        "created_at": document.get("created_at"),
        "total_pages": document.get("total_pages", 0),
        "readable_pages": document.get("readable_pages", 0),
        "unreadable_pages": document.get("unreadable_pages", []),
        "stage": document_stage(document),
        "status_error": document.get("status_error"),
        "reels": reels,
        "ready_count": sum(1 for reel in reels if reel["ready"]),
        "total_seconds": round(sum(reel["duration"] or 0 for reel in reels), 1),
        "coverage": {
            "pages_sent": pages_sent,
            "pages_covered": pages_covered,
            "pages_represented": pages_covered,
            "pages_missing": pages_missing,
            "missing_source_pages": coverage.get("missing_source_pages", pages_missing),
            "page_coverage_percent": (round(len(pages_covered) / len(pages_sent) * 100) if pages_sent else 0),
            "reels_generated": coverage.get("reels_generated", len(reels)),
            "reels_dropped": coverage.get("reels_dropped", []),
            "reels_dropped_detail": coverage.get("reels_dropped_detail", []),
            "duplicate_reels": coverage.get("duplicate_reels", []),
            "fallback_reels": coverage.get("fallback_reels", []),
            "invalid_beats": coverage.get("invalid_beats", 0),
            "duplicate_beats": coverage.get("duplicate_beats", 0),
            "beats_truncated": coverage.get("beats_truncated", 0),
            "beats_without_pages": coverage.get("beats_without_pages", 0),
            "reels_without_pages": coverage.get("reels_without_pages", []),
            "topics": coverage.get("topics", []),
            "ai_calls": coverage.get("ai_calls", 0),
            "ai_errors": coverage.get("ai_errors", []),
            "fallback_chunks": coverage.get("fallback_chunks", 0),
            "cache_hits": coverage.get("cache_hits", 0),
            "storyboard_version": coverage.get("storyboard_version", ""),
            "storyboard_source": coverage.get("storyboard_source", "unknown"),
            "unreadable_pages": coverage.get("unreadable_pages", []),
            "concepts_identified": coverage.get("concepts_identified", []),
            "concepts_taught": coverage.get("concepts_taught", coverage.get("concepts_represented", [])),
            "concepts_represented": coverage.get("concepts_represented", []),
            "concepts_missing": coverage.get("concepts_missing", []),
            "concept_links": coverage.get("concept_links", {}),
            "duplicate_concepts": coverage.get("duplicate_concepts", []),
            "coverage_status": coverage.get("coverage_status", "estimated"),
            "coverage_verified": coverage.get("coverage_verified", False),
            "note": (
                "Content coverage compares the concepts identified in the PDF with "
                "the concepts the generated reels actually teach. Page references "
                "are only used to break a tie, never to claim coverage on their own. "
                "A page can still hold details (figures, equations, tables) that "
                "text extraction missed, so coverage is complete only when every "
                "identified concept is taught by a reel and no reel was dropped; "
                "otherwise it is an estimate."
            ),
        },
    }

