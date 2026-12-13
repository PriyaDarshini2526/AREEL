"""Frame-cost probe: sprite build, cold frame, and warm settled frame.

Run:  py tests\\test_perf.py

Cold = first frame of a freshly built Scene (sprite construction not counted
here; build time is printed separately). Warm = landed-stage cache hit with a
new time value each frame, so the backdrop cache (8fps clock) is not simply
re-hit at an identical timestamp.
"""

import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from render import gfx, scene as scene_module  # noqa: E402
from tests.fixture_reel import FIXTURE_REEL  # noqa: E402


def main():
    reel = FIXTURE_REEL
    palette = gfx.palette_for(reel["title"], reel.get("accent"))
    backdrop = scene_module.Backdrop(palette)
    chrome = scene_module.ReelChrome(reel, palette, len(reel["beats"]))
    frame_dir = os.path.join(ROOT, "tests", "_frames")
    os.makedirs(frame_dir, exist_ok=True)

    for index in (0, 2, 3):
        beat = reel["beats"][index]

        started = time.time()
        scene = scene_module.Scene(beat, palette, backdrop, chrome, index, len(reel["beats"]), 7.0)
        build_ms = (time.time() - started) * 1000

        started = time.time()
        scene.frame(0.05, 0.05)
        cold_ms = (time.time() - started) * 1000

        scene.frame(4.0, 4.0)  # settle: populate landed-stage + subtitle caches
        frames = 60
        started = time.time()
        for step in range(frames):
            scene.frame(4.1 + step * 0.05, 4.1 + step * 0.05)
        warm_ms = (time.time() - started) / frames * 1000

        print(f"beat {index} ({beat['kind']}): build {build_ms:.1f} ms, "
              f"first frame {cold_ms:.1f} ms, warm settled {warm_ms:.1f} ms/frame")

        scene.frame(4.0, 4.0).save(os.path.join(frame_dir, f"perf_beat{index}.png"))


if __name__ == "__main__":
    main()
