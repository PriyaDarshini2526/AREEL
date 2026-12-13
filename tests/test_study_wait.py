"""Offline checks for Study While You Wait (no AI, no rendering).

Run:  py tests\\test_study_wait.py
"""

import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config  # noqa: E402
import jobs  # noqa: E402
import pipeline  # noqa: E402
import store  # noqa: E402
import study  # noqa: E402
from tests.fixture_reel import FIXTURE_REEL  # noqa: E402


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def wait_until(predicate, timeout=6.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def fake_storyboard(pages, unreadable_pages, filename):
    reel = dict(FIXTURE_REEL)
    reel["id"] = "fixture-reel-1"
    return {
        "reels": [reel],
        "coverage": {
            "topics": ["Water Treatment"],
            "ai_calls": 0,
            "pages_sent": [1],
            "pages_with_reels": [1],
            "pages_without_reels": [],
        },
    }


def use_temp_dirs():
    tmp = tempfile.mkdtemp(prefix="areel-study-test-")
    config.DOCUMENT_DIR = os.path.join(tmp, "documents")
    config.STORYBOARD_CACHE = os.path.join(tmp, "storyboards")
    config.PENDING_DIR = os.path.join(tmp, "pending")
    config.JOBS_DIR = os.path.join(tmp, "jobs")
    config.MEDIA_DIR = os.path.join(tmp, "media")
    config.TEMP_DIR = os.path.join(tmp, "tmp")
    for path in (
        config.DOCUMENT_DIR, config.STORYBOARD_CACHE, config.PENDING_DIR,
        config.JOBS_DIR, config.MEDIA_DIR, config.TEMP_DIR,
    ):
        os.makedirs(path, exist_ok=True)


def main():
    use_temp_dirs()

    pages = [{"page_number": 1, "text": "Sedimentation removes suspended solids."}]

    # 1. Shell is created before the AI step and reports the right stage.
    shell = pipeline.shell_document(pages, [], "notes.pdf", "hash-shell")
    check(shell["status"] == pipeline.STORYBOARDING, "shell should be storyboarding")
    check(shell["reels"] == [], "shell must not invent reels")
    check(pipeline.document_stage(shell) == "storyboarding", "stage should be storyboarding")
    check(pipeline.document_stage({"reels": [{}]}) == "ready", "legacy docs are ready")

    # 2. Background build attaches the storyboard, clears pending, auto-renders.
    auto_render_calls = []
    study.content_ai.build_storyboard = fake_storyboard
    study._auto_render = auto_render_calls.append

    document = study.start_build(pages, [], "notes.pdf", "hash-build")
    document_id = document["id"]
    built = wait_until(
        lambda: pipeline.document_stage(store.get_document(document_id)) == "ready"
    )
    check(built, "storyboard should finish in the background")

    final = store.get_document(document_id)
    check(len(final["reels"]) == 1, "storyboard reels should be attached")
    check(final["status_error"] is None, "no error should be recorded")
    check(store.read_pending(document_id) is None, "pending file should be cleared")
    check(auto_render_calls == [document_id], "render should auto-start once")

    # 3. Restart recovery resumes a shell that still has pending pages.
    resumed = pipeline.shell_document(pages, [], "notes.pdf", "hash-resume")
    store.save_pending(resumed["id"], {
        "pages": pages,
        "unreadable_pages": [],
        "filename": "notes.pdf",
        "pdf_hash": "hash-resume",
    })
    study.recover()
    recovered = wait_until(
        lambda: pipeline.document_stage(store.get_document(resumed["id"])) == "ready"
    )
    check(recovered, "recover() should resume an interrupted storyboard")

    # 4. Job progress survives a restart and is never reported as still running.
    jobs._JOBS.clear()
    jobs._LATEST.clear()
    active = jobs._new_job("doc-persist", [0, 1])
    jobs._update(active, status="rendering", percent=42)
    jobs._JOBS.clear()
    jobs._LATEST.clear()

    loaded = jobs.latest("doc-persist")
    check(loaded and loaded["status"] == "interrupted",
          "an interrupted render should load as interrupted")
    check(loaded["percent"] == 42, "progress value should be preserved")

    done = jobs._new_job("doc-done", [0])
    jobs._update(done, status="done", percent=100)
    jobs._JOBS.clear()
    jobs._LATEST.clear()
    check(jobs.latest("doc-done")["status"] == "done",
          "a finished job should stay done after a restart")

    print("STUDY_WAIT_TESTS_OK")


if __name__ == "__main__":
    main()
