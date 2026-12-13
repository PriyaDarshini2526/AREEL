"""Offline UTF-8 / mojibake regression tests. Zero AI calls.

Run:  py tests\\test_encoding.py
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from render import gfx  # noqa: E402

MOJIBAKE_MARKERS = [
    "ðŸ",        # emoji lead
    "â€",        # em-dash / quote / ellipsis lead
    "âœ",        # sparkle lead
    "âš",        # lightning / gear lead
    "â–",        # play lead
    "â†",        # arrow lead
    "â¤",        # download lead
    "â›",        # fullscreen lead
    "Ã—",        # multiplication sign
    "ï¼",        # fullwidth plus
    "Â·",        # middle dot
]

SOURCE_SUFFIXES = {".py", ".html", ".css", ".js", ".md", ".txt"}


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def test_no_mojibake_in_sources():
    hits = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", "data", "media", "uploads", "_frames", "_shots")]
        for name in filenames:
            if os.path.splitext(name)[1].lower() not in SOURCE_SUFFIXES:
                continue
            path = os.path.join(dirpath, name)
            text = open(path, encoding="utf-8").read()
            for marker in MOJIBAKE_MARKERS:
                if marker in text:
                    # The marker list itself lives in this test file.
                    if os.path.abspath(path) == os.path.abspath(__file__):
                        continue
                    hits.append(f"{os.path.relpath(path, ROOT)}: {marker!r}")
    check(not hits, "mojibake markers remain:\n" + "\n".join(hits))


def mojibake(text):
    return text.encode("utf-8").decode("cp1252")


def test_sanitize_repairs_and_preserves():
    cases = [
        (mojibake("—"), "—"),
        (mojibake("×"), "×"),
        (mojibake("·"), "·"),
        (mojibake("→"), "→"),
        ("café — naïve ×2", "café — naïve ×2"),
        ("ρ + μ → π", "ρ + μ → π"),
        ("plain ascii", "plain ascii"),
    ]
    for raw, expected in cases:
        got = gfx.sanitize(raw)
        check(got == expected, f"sanitize({raw!r}) = {got!r}, expected {expected!r}")
    check(gfx.sanitize(mojibake("🔊")) == "", "repaired emoji should then be stripped for fonts")
    check(gfx.repair_mojibake("🔊 sound") == "🔊 sound", "legit emoji must survive repair")


def test_store_json_roundtrip():
    import json
    import tempfile

    import store

    payload = {"text": "Café — ρ → π ✨ 1080×1920", "nested": ["↑ ↓ · …"]}
    tmp = tempfile.mkdtemp()
    path = os.path.join(tmp, "nested", "doc.json")
    store.write_json(path, payload)
    raw = open(path, "rb").read()
    check(json.loads(raw.decode("utf-8")) == payload, "JSON round-trip changed payload")
    check("✨".encode("utf-8") in raw, "expected raw UTF-8 (ensure_ascii=False) in stored JSON")


def main():
    test_no_mojibake_in_sources()
    test_sanitize_repairs_and_preserves()
    test_store_json_roundtrip()
    print("ENCODING_TESTS_OK")


if __name__ == "__main__":
    main()
