"""Offline checks for render-cache scoping and honest media readiness.

Run:  py tests\\test_reel_cache.py
"""

import copy
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config  # noqa: E402
import store  # noqa: E402
from tests.fixture_reel import FIXTURE_REEL  # noqa: E402


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    reel = copy.deepcopy(FIXTURE_REEL)
    reel["id"] = "fixture-reel-1"
    base = store.reel_hash(reel)

    # Metadata that never reaches the renderer must not invalidate an MP4.
    decorated = copy.deepcopy(reel)
    decorated["topic"] = "A totally different topic"
    decorated["quiz_seed"] = {"questions": 5}
    decorated["source_refs"] = [1, 2, 3]
    decorated["animation_hint"] = "particles"
    check(store.reel_hash(decorated) == base,
          "non-render metadata changed the render hash")

    # Anything that is spoken or drawn must invalidate.
    narrated = copy.deepcopy(reel)
    narrated["beats"][0]["narration"] += " One more sentence."
    check(store.reel_hash(narrated) != base, "narration change did not rehash")

    visual = copy.deepcopy(reel)
    visual["beats"][1]["visual"]["term"] = "Settling"
    check(store.reel_hash(visual) != base, "visual change did not rehash")

    retitled = copy.deepcopy(reel)
    retitled["title"] = "Settling"
    check(store.reel_hash(retitled) != base, "title change did not rehash")

    # Readiness must reject a truncated MP4 (the old bug served partial files).
    tmp = tempfile.mkdtemp(prefix="areel-cache-test-")
    config.MEDIA_DIR = os.path.join(tmp, "media")
    config.TEMP_DIR = os.path.join(tmp, "tmp")
    os.makedirs(config.TEMP_DIR, exist_ok=True)

    paths = store.reel_paths("doc123456789abcd", reel)
    with open(paths["video"], "wb") as handle:
        handle.write(b"\x00" * 8192)
    store.write_json(paths["meta"], {"duration": 8.0})

    check(store.media_ready("doc123456789abcd", reel) is True,
          "complete media should be ready")
    check(store.media_urls("doc123456789abcd", reel)["ready"] is True,
          "urls should report complete media as ready")

    with open(paths["video"], "wb") as handle:
        handle.write(b"\x00" * 1024)

    check(store.media_ready("doc123456789abcd", reel) is False,
          "truncated media must not be ready")
    check(store.media_urls("doc123456789abcd", reel)["ready"] is False,
          "urls must not advertise a truncated MP4")

    print("REEL_CACHE_TESTS_OK")


if __name__ == "__main__":
    main()
