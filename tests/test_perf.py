"""Frame-cost probe: how long does one 1080x1920 frame take?

Run:  py tests\\test_perf.py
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

    for index in (0, 2, 3):
        beat = reel["beats"][index]
        scene = scene_module.Scene(beat, palette, backdrop, chrome, index, len(reel["beats"]), 7.0)
        scene.frame(0.05, 0.05)

        started = time.time()
        frames = 60
        for step in range(frames):
            scene.frame(0.1 + step * 0.05, 0.1 + step * 0.05)
        elapsed = (time.time() - started) / frames * 1000
        print(f"beat {index}: {elapsed:.1f} ms/frame")

        scene.frame(4.0, 4.0).save(os.path.join(ROOT, "tests", "_frames", f"perf_beat{index}.png"))


if __name__ == "__main__":
    main()
