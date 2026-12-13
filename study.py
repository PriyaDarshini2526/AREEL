"""Study While You Wait.

PDF extraction is fast and local, so it stays on the request. The paid
storyboard step is moved to a background thread: ``/upload`` returns as soon
as the text is extracted, the watch page shows progress, and rendering starts
automatically the moment the storyboard is ready.

The extracted pages are parked on disk while the storyboard runs so a restart
can resume instead of discarding the upload.
"""

import threading
import traceback

import config
import content_ai
import jobs
import pipeline
import store

_LOCK = threading.Lock()
_BUILDING = set()


def is_building(document_id):
    with _LOCK:
        return document_id in _BUILDING


def start_build(pages, unreadable_pages, filename, pdf_hash):
    """Create the document shell now and build the storyboard in the background."""
    document = pipeline.shell_document(pages, unreadable_pages, filename, pdf_hash)
    store.save_pending(document["id"], {
        "pages": pages,
        "unreadable_pages": unreadable_pages,
        "filename": filename,
        "pdf_hash": pdf_hash,
    })
    _spawn(document["id"], pages, unreadable_pages, filename, pdf_hash)
    return document


def _spawn(document_id, pages, unreadable_pages, filename, pdf_hash):
    with _LOCK:
        if document_id in _BUILDING:
            return
        _BUILDING.add(document_id)
    thread = threading.Thread(
        target=_build,
        args=(document_id, pages, unreadable_pages, filename, pdf_hash),
        name=f"areel-story-{document_id}",
        daemon=True,
    )
    thread.start()


def _build(document_id, pages, unreadable_pages, filename, pdf_hash):
    try:
        cached = True
        storyboard = store.get_cached_storyboard(pdf_hash)
        if not storyboard:
            cached = False
            storyboard = content_ai.build_storyboard(pages, unreadable_pages, filename)
            store.cache_storyboard(pdf_hash, storyboard)

        document = store.get_document(document_id)
        if not document:
            return

        pipeline.apply_storyboard(document, storyboard, cached=cached)
        store.clear_pending(document_id)
        print(
            f"[AREEL] Storyboard ready for {document_id}: "
            f"{len(document.get('reels', []))} reels (cached={cached})"
        )
        _auto_render(document_id)
    except Exception as error:  # pragma: no cover - defensive
        traceback.print_exc()
        document = store.get_document(document_id)
        if document:
            document["status"] = pipeline.ERROR
            document["status_error"] = f"{type(error).__name__}: {error}"[:400]
            store.save_document(document)
    finally:
        with _LOCK:
            _BUILDING.discard(document_id)


def _auto_render(document_id):
    """Start rendering as soon as reels exist. Cached MP4s are skipped."""
    document = store.get_document(document_id)
    if not document or not document.get("reels"):
        return
    try:
        jobs.start(document)
    except Exception:  # pragma: no cover - defensive
        traceback.print_exc()


def resume(document_id):
    """Restart a storyboard build that was cut off by a restart."""
    document = store.get_document(document_id)
    if not document or pipeline.document_stage(document) != pipeline.STORYBOARDING:
        return False
    pending = store.read_pending(document_id)
    if not pending:
        return False
    _spawn(
        document_id,
        pending.get("pages") or [],
        pending.get("unreadable_pages") or [],
        pending.get("filename") or document.get("filename") or "document.pdf",
        pending.get("pdf_hash") or document.get("pdf_hash"),
    )
    return True


def recover():
    """Resume in-flight work after a restart. Call once at startup."""
    for document in list(store.iter_documents()):
        document_id = document.get("id")
        if not document_id:
            continue

        stage = pipeline.document_stage(document)
        if stage == pipeline.STORYBOARDING:
            if not resume(document_id):
                document["status"] = pipeline.ERROR
                document["status_error"] = (
                    "The storyboard was interrupted before finishing. Please upload again."
                )
                store.save_document(document)
            continue

        # Only resume a render that had actually started; opening the app must
        # never kick off heavy rendering for documents the user left alone.
        job = jobs.latest(document_id)
        if job and job.get("status") == "interrupted" and config.AUTO_RESUME_RENDERS:
            _auto_render(document_id)
