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

    coverage = storyboard.get("coverage", {})
    if meta.get("cached_storyboard"):
        coverage = dict(coverage)
        coverage["cache_hits"] = 1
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
            "pages_per_call": config.PAGES_PER_AI_CALL,
            "concepts_per_call": config.CONCEPTS_PER_AI_CALL,
        },
    }

    store.save_document(document)
    return document, meta


def reel_view(document, index, reel):
    """Template-safe reel summary including render state."""
    urls = store.media_urls(document["id"], reel)
    meta = store.read_json(store.reel_paths(document["id"], reel)["meta"], {}) or {}
    return {
        "index": index,
        "id": reel.get("id"),
        "title": reel.get("title"),
        "topic": reel.get("topic"),
        "hook": reel.get("hook"),
        "accent": reel.get("accent"),
        "source_pages": reel.get("source_pages", []),
        "beat_count": len(reel.get("beats", [])),
        "narration": " ".join(beat.get("narration", "") for beat in reel.get("beats", [])[:1]),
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
        "reels": reels,
        "ready_count": sum(1 for reel in reels if reel["ready"]),
        "total_seconds": round(sum(reel["duration"] or 0 for reel in reels), 1),
        "coverage": {
            "pages_sent": pages_sent,
            "pages_covered": pages_covered,
            "pages_missing": pages_missing,
            "page_coverage_percent": (round(len(pages_covered) / len(pages_sent) * 100) if pages_sent else 0),
            "reels_generated": coverage.get("reels_generated", len(reels)),
            "reels_dropped": coverage.get("reels_dropped", []),
            "topics": coverage.get("topics", []),
            "ai_calls": coverage.get("ai_calls", 0),
            "ai_errors": coverage.get("ai_errors", []),
            "fallback_chunks": coverage.get("fallback_chunks", 0),
            "cache_hits": coverage.get("cache_hits", 0),
            "unreadable_pages": coverage.get("unreadable_pages", []),
            "concepts_identified": coverage.get("concepts_identified", []),
            "concepts_represented": coverage.get("concepts_represented", []),
            "concepts_missing": coverage.get("concepts_missing", []),
            "duplicate_concepts": coverage.get("duplicate_concepts", []),
            "coverage_status": coverage.get("coverage_status", "estimated"),
            "note": (
                "Coverage is measured as pages that produced at least one reel. "
                "A page can still contain details (figures, equations, tables) that "
                "text extraction missed. Content coverage is only complete when "
                "every identified concept is represented in a reel; otherwise "
                "it is estimated."
            ),
        },
    }
