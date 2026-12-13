"""Where do the milliseconds go? Times each stage of a frame.

Run:  py tests\\test_prof.py
"""

import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from render import gfx, scene as scene_module  # noqa: E402
from tests.fixture_reel import FIXTURE_REEL  # noqa: E402


def timed(label, function, repeat=20):
    started = time.time()
    for _ in range(repeat):
        result = function()
    elapsed = (time.time() - started) / repeat * 1000
    print(f"  {label:22s} {elapsed:7.1f} ms")
    return result


def main():
    reel = FIXTURE_REEL
    palette = gfx.palette_for(reel["title"], reel.get("accent"))
    backdrop = scene_module.Backdrop(palette)
    chrome = scene_module.ReelChrome(reel, palette, len(reel["beats"]))
    scene = scene_module.Scene(reel["beats"][2], palette, backdrop, chrome, 2, len(reel["beats"]), 7.0)

    scene.frame(4.0, 4.0)

    print("component costs:")
    backdrop.render(4.0)
    timed("backdrop.render", lambda: backdrop.render(4.0))

    stage = scene._stage(4.0)
    timed("_stage", lambda: scene._stage(4.0))

    # _camera zoom-crops a full 1080x1920 frame (stage composited at STAGE_TOP),
    # not the bare stage sprite.
    full = backdrop.render(4.0)
    full.alpha_composite(stage, (0, scene_module.STAGE_TOP))
    timed("_camera", lambda: scene._camera(full, 4.0))

    frame = backdrop.render(4.0)
    timed("chrome.draw", lambda: chrome.draw(frame.copy(), 2, 0.5))
    timed("subtitles.draw", lambda: scene.subtitles.draw(frame.copy(), 4.0))
    timed("convert_rgb", lambda: frame.convert("RGB"))
    timed("full frame", lambda: scene.frame(4.0, 4.0))


if __name__ == "__main__":
    main()
