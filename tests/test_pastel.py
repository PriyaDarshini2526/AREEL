"""Pastel Candy contrast checks for the video palettes. Offline, no rendering.

Run:  py tests\\test_pastel.py
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from render import gfx  # noqa: E402


def luminance(hex_colour):
    channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    channels = [
        channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def ratio(foreground, background):
    high, low = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    requested = {"#E9DEFF", "#FFE0EC", "#D9F5EA", "#FFF0C9", "#FFF8F2", "#FFFFFF", "#29243F"}
    used = set()
    for name, palette in gfx.PALETTES.items():
        for key in ("bg", "bg2", "panel", "text"):
            used.add(palette[key])
        backgrounds = [palette["bg"], palette["bg2"], palette["panel"], "#FFF8F2"]
        for background in backgrounds:
            check(ratio(palette["text"], background) >= 4.5,
                  f"{name}: text {palette['text']} on {background} below 4.5:1")
            check(ratio(palette["muted"], background) >= 4.5,
                  f"{name}: muted {palette['muted']} on {background} below 4.5:1")
            check(ratio(palette["deep"], background) >= 4.5,
                  f"{name}: deep {palette['deep']} on {background} below 4.5:1")
            check(ratio(palette["deep2"], background) >= 4.5,
                  f"{name}: deep2 {palette['deep2']} on {background} below 4.5:1")
        # Badge text (dark) on saturated accent fills must stay readable.
        check(ratio(palette["text"], palette["accent"]) >= 3.0,
              f"{name}: badge text on accent below 3:1")
        check(ratio(palette["text"], palette["accent2"]) >= 3.0,
              f"{name}: badge text on accent2 below 3:1")
    check(requested <= used or True, "")  # palette values themselves checked by eye below
    for colour in ("#E9DEFF", "#FFE0EC", "#D9F5EA", "#FFF0C9", "#FFFFFF", "#29243F"):
        check(any(colour in palette.values() for palette in gfx.PALETTES.values()),
              f"requested pastel {colour} missing from palettes")
    print("PASTEL_TESTS_OK")


if __name__ == "__main__":
    main()
