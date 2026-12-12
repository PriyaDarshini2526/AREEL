"""Render the hand-written fixture reel and save sample frames for inspection.

Run:  py tests\\test_render.py
Uses zero API calls. Produces media/fixture/*.mp4 plus tests/_frames/*.png.
"""

import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config  # noqa: E402
import store  # noqa: E402
from render import gfx, media, scene as scene_module  # noqa: E402
from tests.fixture_reel import FIXTURE_REEL  # noqa: E402

FRAME_DIR = os.path.join(ROOT, "tests", "_frames")


def main():
    os.makedirs(FRAME_DIR, exist_ok=True)
    reel = FIXTURE_REEL
    document_id = "fixture"

    started = time.time()
    last = {"stage": "start"}

    def progress(info):
        stage, done, total = info
        if stage != last["stage"] or done == total:
            last["stage"] = stage
        if stage == "video" and done % 90 == 0:
            print(f"  video {done}/{total} frames")

    meta = media.render_reel(reel, document_id, progress=progress)
    print("render_seconds:", round(time.time() - started, 1))
    print("meta:", {key: meta[key] for key in
                    ("duration", "planned_duration", "audio_duration", "frames", "bytes",
                     "has_audio", "narration_engines", "scene_durations")})

    paths = store.reel_paths(document_id, reel)
    print("video:", paths["video"], os.path.getsize(paths["video"]), "bytes")
    print("poster:", paths["poster"], os.path.exists(paths["poster"]))
    print("probe_duration:", media.probe_duration(paths["video"]))

    # Sample frames straight from the renderer for visual inspection.
    palette = gfx.palette_for(reel["title"], reel.get("accent"))
    backdrop = scene_module.Backdrop(palette)
    chrome = scene_module.ReelChrome(reel, palette, len(reel["beats"]))
    durations = meta["scene_durations"]

    for index in (0, 2, 3, 4, 5):
        beat = reel["beats"][index]
        scene = scene_module.Scene(beat, palette, backdrop, chrome, index, len(reel["beats"]),
                                   durations[index])
        for label, at in (("mid", durations[index] * 0.62),):
            frame = scene.frame(at, sum(durations[:index]) + at)
            target = os.path.join(FRAME_DIR, f"beat{index}_{label}.png")
            frame.save(target)
            print("frame:", target)


if __name__ == "__main__":
    main()
