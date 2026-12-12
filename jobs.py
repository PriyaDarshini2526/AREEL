"""Background render jobs.

Rendering a 45 second reel takes roughly a minute of local CPU, which must not
block an HTTP request. One worker thread per document keeps the encoder busy
while the browser polls for progress, and every job is retryable: the reel
cache makes a retry of a finished reel a no-op.
"""

import threading
import time
import traceback
import uuid

import store
from render import media

_LOCK = threading.Lock()
_JOBS = {}
_LATEST = {}
_WORKERS = {}


def _new_job(document_id, indices):
    job = {
        "id": uuid.uuid4().hex[:12],
        "document_id": document_id,
        "status": "queued",
        "indices": indices,
        "total": len(indices),
        "completed": 0,
        "percent": 0,
        "current_title": "",
        "current_index": None,
        "error": None,
        "results": [],
        "started_at": time.time(),
        "finished_at": None,
    }
    with _LOCK:
        _JOBS[job["id"]] = job
        _LATEST[document_id] = job["id"]
    return job


def _update(job, **fields):
    with _LOCK:
        job.update(fields)


def _append_result(job, result):
    with _LOCK:
        job["results"].append(result)
        job["completed"] = len([item for item in job["results"] if item.get("ok")])


def _render(document, indices, job):
    _update(job, status="rendering")

    for position, index in enumerate(indices):
        reels = document.get("reels", [])
        if index >= len(reels):
            continue

        reel = reels[index]
        _update(job, current_index=index, current_title=reel.get("title", ""))

        def progress(info, position=position):
            stage, done, total = info
            if stage == "video" and total:
                fraction = 0.12 + 0.88 * (done / total)
            elif stage == "tts" and total:
                fraction = 0.12 * (done / total)
            else:
                fraction = 0.02
            overall = (position + min(0.99, fraction)) / max(1, len(indices))
            _update(job, percent=int(overall * 100))

        try:
            meta = media.render_reel(reel, document["id"], progress=progress)
            _append_result(job, {
                "index": index,
                "title": reel.get("title"),
                "ok": True,
                "duration": meta.get("duration"),
                "cached": meta.get("cached", False),
            })
        except Exception as error:
            traceback.print_exc()
            _append_result(job, {
                "index": index,
                "title": reel.get("title"),
                "ok": False,
                "error": f"{type(error).__name__}: {error}"[:400],
            })

    failed = [item for item in job["results"] if not item.get("ok")]
    _update(
        job,
        status="failed" if failed and len(failed) == len(indices) else "done",
        percent=100,
        finished_at=time.time(),
        error=(failed[0]["error"] if failed else None),
    )


def start(document, indices=None):
    """Start (or join) a render job. Returns the job dict."""
    document_id = document["id"]
    reels = document.get("reels", [])

    if indices is None:
        indices = list(range(len(reels)))
    indices = [index for index in indices if 0 <= index < len(reels)]
    if not indices:
        return None

    with _LOCK:
        existing_id = _LATEST.get(document_id)
        existing = _JOBS.get(existing_id) if existing_id else None
        if existing and existing["status"] in ("queued", "rendering"):
            return dict(existing)

    # Skip reels that are already rendered and cached.
    pending = [index for index in indices if not store.media_ready(document_id, reels[index])]
    if not pending:
        job = _new_job(document_id, [])
        _update(job, status="done", percent=100, finished_at=time.time(),
                results=[{"index": index, "ok": True, "cached": True} for index in indices])
        return dict(job)

    job = _new_job(document_id, pending)

    def runner():
        try:
            _render(document, pending, job)
        except Exception as error:  # pragma: no cover - defensive
            traceback.print_exc()
            _update(job, status="failed", error=f"{type(error).__name__}: {error}"[:400],
                    finished_at=time.time())

    worker = threading.Thread(target=runner, name=f"areel-render-{job['id']}", daemon=True)
    _WORKERS[job["id"]] = worker
    worker.start()

    return dict(job)


def get(job_id):
    with _LOCK:
        job = _JOBS.get(job_id)
        return dict(job) if job else None


def latest(document_id):
    with _LOCK:
        job_id = _LATEST.get(document_id)
        job = _JOBS.get(job_id) if job_id else None
        return dict(job) if job else None


def is_busy(document_id):
    job = latest(document_id)
    return bool(job and job["status"] in ("queued", "rendering"))
