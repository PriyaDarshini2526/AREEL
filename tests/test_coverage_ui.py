"""Offline check: the watch page reports coverage honestly.

No AI call, no rendering, no writes to the real data folder: every directory is
redirected to a temporary one and the document is synthetic.

Run:  py tests\\test_coverage_ui.py
"""

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import app  # noqa: E402
import config  # noqa: E402
import store  # noqa: E402


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def use_temp_dirs():
    tmp = tempfile.mkdtemp(prefix="areel-coverage-ui-")
    config.DOCUMENT_DIR = os.path.join(tmp, "documents")
    config.STORYBOARD_CACHE = os.path.join(tmp, "storyboards")
    config.MEDIA_DIR = os.path.join(tmp, "media")
    config.PAGES_DIR = os.path.join(tmp, "pages")
    config.QUIZ_DIR = os.path.join(tmp, "quiz")
    config.PROGRESS_DIR = os.path.join(tmp, "progress")
    config.TEMP_DIR = os.path.join(tmp, "tmp")
    config.JOBS_DIR = os.path.join(tmp, "jobs")
    for path in (
        config.DOCUMENT_DIR, config.STORYBOARD_CACHE, config.MEDIA_DIR,
        config.PAGES_DIR, config.QUIZ_DIR, config.PROGRESS_DIR,
        config.TEMP_DIR, config.JOBS_DIR,
    ):
        os.makedirs(path, exist_ok=True)


def synthetic_document():
    reel = {
        "id": "r00-sedimentation",
        "title": "Sedimentation",
        "topic": "Water Treatment",
        "hook": "Heavy particles settle out of still water.",
        "accent": "teal",
        "source_pages": [1, 2],
        "beats": [
            {"kind": "hook", "heading": "Sedimentation", "caption": "Start here",
             "narration": "Heavy particles settle out of still water.",
             "visual": {"kind": "hook", "words": ["settle", "out"]}, "source_pages": [1]},
            {"kind": "takeaway", "heading": "Remember this", "caption": "One last time",
             "narration": "So, remember this: gravity does the sorting.",
             "visual": {"kind": "takeaway", "items": ["gravity sorts particles"]},
             "source_pages": [2]},
        ],
    }
    return {
        "id": "c0ffee1234567890",
        "filename": "water.pdf",
        "pdf_hash": "synthetic",
        "created_at": "01 Jan 2026, 10:00 AM",
        "total_pages": 4,
        "readable_pages": 3,
        "unreadable_pages": [4],
        "reels": [reel],
        "status": "ready",
        "status_error": None,
        "coverage": {
            "pages_sent": [1, 2, 3],
            "pages_with_reels": [1, 2],
            "pages_without_reels": [3],
            "missing_source_pages": [3],
            "reels_generated": 1,
            "reels_requested": 3,
            "reels_dropped": ["Lost Concept"],
            "reels_dropped_detail": [{"title": "Lost Concept", "reason": "no usable beats"}],
            "duplicate_reels": [],
            "fallback_reels": ["Fallback Concept"],
            "invalid_beats": 2,
            "duplicate_beats": 0,
            "beats_truncated": 1,
            "beats_without_pages": 1,
            "reels_without_pages": ["Unpaged Concept"],
            "topics": ["Water Treatment"],
            "ai_calls": 3,
            "ai_errors": [],
            "fallback_chunks": 1,
            "cache_hits": 0,
            "storyboard_version": config.STORYBOARD_VERSION,
            "storyboard_source": "generated",
            "unreadable_pages": [4],
            "concepts_identified": ["Sedimentation", "Filtration", "Aeration"],
            "concepts_taught": ["Sedimentation"],
            "concepts_represented": ["Sedimentation"],
            "concepts_missing": ["Filtration", "Aeration"],
            "concept_links": {"Sedimentation": {"reel_id": "r00-sedimentation",
                                                "reel_title": "Sedimentation",
                                                "basis": "title"}},
            "duplicate_concepts": [],
            "coverage_status": "estimated",
            "coverage_verified": False,
        },
    }


def main():
    use_temp_dirs()
    document = synthetic_document()
    store.save_document(document)

    client = app.app.test_client()
    response = client.get(f"/watch/{document['id']}")
    check(response.status_code == 200, f"watch page should render, got {response.status_code}")
    html = response.get_data(as_text=True)

    for needle in (
        "CONCEPTS TAUGHT",
        "REELS DROPPED",
        "ESTIMATED CONTENT COVERAGE",
        "no usable beats",
        "safe local fallback",
        "invalid or repeated beat",
        "could not be tied to a source page",
        "Not taught by any reel: Filtration, Aeration",
        "Storyboard generated from this PDF",
    ):
        check(needle in html, f"watch page is missing: {needle}")

    # A cached storyboard must say so instead of looking freshly generated.
    document["coverage"]["storyboard_source"] = "cache"
    document["coverage"]["cache_hits"] = 1
    store.save_document(document)
    cached_html = client.get(f"/watch/{document['id']}").get_data(as_text=True)
    check("Reused the cached storyboard" in cached_html,
          "a cache hit must be reported as reused work")
    check("Storyboard generated from this PDF" not in cached_html,
          "a cache hit must not claim to be newly generated")

    print("COVERAGE_UI_TESTS_OK")


if __name__ == "__main__":
    main()
