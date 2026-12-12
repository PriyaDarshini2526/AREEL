"""Render every reel of a stored document locally (no server needed).

Run:  py tests\\render_all.py <document_id>
"""

import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import store  # noqa: E402
from render import media  # noqa: E402


def main():
    document_id = sys.argv[1] if len(sys.argv) > 1 else "c5d010b1ad565a99"
    document = store.get_document(document_id)
    if not document:
        raise SystemExit(f"no document {document_id}")

    print(f"document: {document['filename']} — {len(document['reels'])} reels")

    for index, reel in enumerate(document["reels"]):
        print(f"\n[{index + 1}/{len(document['reels'])}] {reel['title']}")

        def progress(info):
            stage, done, total = info
            if stage == "video" and done % 150 == 0:
                print(f"    frames {done}/{total}")

        started = time.time()
        meta = media.render_reel(reel, document_id, progress=progress)
        paths = store.reel_paths(document_id, reel)
        print(f"    done in {round(time.time() - started, 1)}s | "
              f"{meta['duration']}s video | {meta['bytes'] / 1e6:.2f} MB | "
              f"audio={meta['has_audio']} | {os.path.basename(paths['video'])}")


if __name__ == "__main__":
    main()
