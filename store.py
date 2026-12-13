"""Persistence: documents, storyboard cache and rendered media paths.

All state is JSON on disk so a restart never re-spends API credits. Writes are
atomic (temp file + replace) so an interrupted run cannot corrupt a document.
"""

import hashlib
import json
import os
import tempfile
import time
import uuid

import config


# --------------------------------------------------------------------- hashing
def sha256_bytes(payload):
    return hashlib.sha256(payload).hexdigest()


def sha256_text(text):
    return sha256_bytes(str(text).encode("utf-8"))


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def short_id(value, length=12):
    return sha256_text(value)[:length]


# ------------------------------------------------------------------------ json
def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def write_json(path, payload):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=os.path.dirname(path), delete=False, suffix=".tmp"
    )
    try:
        json.dump(payload, handle, ensure_ascii=False, indent=1)
        handle.flush()
        os.fsync(handle.fileno())
        temp_name = handle.name
    finally:
        handle.close()
    os.replace(temp_name, path)
    return path


# ------------------------------------------------------------------- documents
def document_path(document_id):
    return os.path.join(config.DOCUMENT_DIR, f"{document_id}.json")


def save_document(document):
    document["updated_at"] = time.strftime("%d %b %Y, %I:%M %p")
    write_json(document_path(document["id"]), document)
    return document


def get_document(document_id):
    if not document_id or not document_id.replace("-", "").isalnum():
        return None
    return read_json(document_path(document_id))


def list_documents(limit=20):
    records = []
    try:
        names = os.listdir(config.DOCUMENT_DIR)
    except OSError:
        return records

    for name in names:
        if not name.endswith(".json"):
            continue
        record = read_json(os.path.join(config.DOCUMENT_DIR, name))
        if record:
            records.append(
                {
                    "id": record.get("id"),
                    "filename": record.get("filename"),
                    "created_at": record.get("created_at"),
                    "total_pages": record.get("total_pages"),
                    "reel_count": len(record.get("reels", [])),
                    "status": record.get("status")
                    or ("ready" if record.get("reels") else "storyboarding"),
                }
            )

    records.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    return records[:limit]


def iter_documents():
    """Yield every stored document (used for restart recovery)."""
    try:
        names = os.listdir(config.DOCUMENT_DIR)
    except OSError:
        return
    for name in names:
        if not name.endswith(".json"):
            continue
        record = read_json(os.path.join(config.DOCUMENT_DIR, name))
        if record:
            yield record


def delete_file(path):
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


# --------------------------------------------------------------------- pending
# Extracted pages are parked here while the background storyboard runs, so a
# restart can resume instead of silently dropping the upload.
def pending_path(document_id):
    return os.path.join(config.PENDING_DIR, f"{document_id}.json")


def save_pending(document_id, payload):
    return write_json(pending_path(document_id), payload)


def read_pending(document_id):
    return read_json(pending_path(document_id))


def clear_pending(document_id):
    delete_file(pending_path(document_id))


# ----------------------------------------------------------------------- pages
# Extracted text is kept for source-grounded study tools (Quick Check, Exam
# Ready) that must work before the storyboard or renders are finished.
def pages_path(document_id):
    if not document_id or not str(document_id).replace("-", "").isalnum():
        return ""
    return os.path.join(config.PAGES_DIR, f"{document_id}.json")


def save_pages(document_id, pages):
    path = pages_path(document_id)
    if not path:
        return ""
    records = []
    for page in pages or []:
        if not isinstance(page, dict):
            continue
        try:
            number = int(page.get("page_number"))
        except (TypeError, ValueError):
            continue
        if number <= 0:
            continue
        records.append(
            {"page_number": number, "text": str(page.get("text") or "")}
        )
    return write_json(
        path,
        {
            "document_id": document_id,
            "saved_at": time.strftime("%d %b %Y, %I:%M %p"),
            "pages": records,
        },
    )


def read_pages(document_id):
    path = pages_path(document_id)
    if not path:
        return []
    payload = read_json(path, None)
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict) and isinstance(payload.get("pages"), list):
        return payload["pages"]
    return []


def new_document_id(pdf_hash, filename):
    """Stable id per (pdf, filename) so re-uploading reuses the same document."""
    return uuid.uuid5(uuid.NAMESPACE_URL, f"areel:{pdf_hash}:{filename}").hex[:16]


# ------------------------------------------------------------------- storyboard
def storyboard_cache_path(pdf_hash):
    return os.path.join(config.STORYBOARD_CACHE, f"{pdf_hash}.json")


def get_cached_storyboard(pdf_hash):
    payload = read_json(storyboard_cache_path(pdf_hash))
    if payload and payload.get("storyboard_version") == config.STORYBOARD_VERSION:
        return payload.get("storyboard")
    return None


def cache_storyboard(pdf_hash, storyboard):
    write_json(
        storyboard_cache_path(pdf_hash),
        {
            "pdf_hash": pdf_hash,
            "storyboard_version": config.STORYBOARD_VERSION,
            "cached_at": time.strftime("%d %b %Y, %I:%M %p"),
            "storyboard": storyboard,
        },
    )


# ------------------------------------------------------------------------ media
def media_dir(document_id):
    path = os.path.join(config.MEDIA_DIR, document_id)
    os.makedirs(path, exist_ok=True)
    return path


# Only the fields the renderer actually reads are hashed. Adding new
# non-visual metadata (topics, quiz seeds, animation hints, ...) must never
# invalidate an already-rendered MP4, but any change to what is drawn or
# spoken still does.
_RENDER_REEL_KEYS = ("title", "accent", "source_pages")
_RENDER_BEAT_KEYS = (
    "kind", "heading", "caption", "narration", "visual",
    "lines", "equation", "title",
)


def render_payload(reel):
    """Project a reel down to the fields that affect the rendered video."""
    beats = [
        {key: beat[key] for key in _RENDER_BEAT_KEYS if key in beat}
        for beat in (reel.get("beats") or [])
    ]
    payload = {key: reel[key] for key in _RENDER_REEL_KEYS if key in reel}
    payload["beats"] = beats
    return payload


def reel_hash(reel):
    """Render-only content hash. Bumping STYLE_VERSION invalidates every video."""
    payload = json.dumps(
        {
            "style": config.STYLE_VERSION,
            "fps": config.FPS,
            "size": [config.VIDEO_W, config.VIDEO_H],
            "voice": config.TTS_VOICE if config.TTS_ENABLED else "silent",
            "reel": render_payload(reel),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return sha256_text(payload)[:16]


def reel_paths(document_id, reel):
    digest = reel_hash(reel)
    folder = media_dir(document_id)
    return {
        "hash": digest,
        "video": os.path.join(folder, f"{digest}.mp4"),
        "poster": os.path.join(folder, f"{digest}.jpg"),
        "meta": os.path.join(folder, f"{digest}.json"),
        "audio": os.path.join(config.TEMP_DIR, f"{document_id}-{digest}.wav"),
    }


def media_ready(document_id, reel):
    paths = reel_paths(document_id, reel)
    meta = read_json(paths["meta"], {}) or {}
    return (
        os.path.exists(paths["video"])
        and os.path.getsize(paths["video"]) > 4096
        and bool(meta.get("duration"))
    )


def media_urls(document_id, reel):
    paths = reel_paths(document_id, reel)
    return {
        "hash": paths["hash"],
        "video": f"/media/{document_id}/{paths['hash']}.mp4",
        "poster": f"/media/{document_id}/{paths['hash']}.jpg",
        # Use the same rule as the renderer so a truncated/interrupted MP4 is
        # never advertised to the feed as playable.
        "ready": media_ready(document_id, reel),
    }
