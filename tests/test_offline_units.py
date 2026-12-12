"""Offline unit tests for the extraction/normalization/cache fixes.

Zero AI calls: the storyboard model is mocked. Run:
    py tests\\test_offline_units.py
"""

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import app  # noqa: E402
import content_ai  # noqa: E402
import store  # noqa: E402
import storyboard as sb  # noqa: E402


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def test_invalid_pdf():
    bad = os.path.join(tempfile.gettempdir(), "areel_invalid_test.pdf")
    with open(bad, "wb") as handle:
        handle.write(b"not a pdf")
    try:
        app.extract_pdf_pages(bad)
        raise AssertionError("expected ValueError for invalid PDF")
    except ValueError:
        pass


def test_real_pdf_extraction():
    uploads = os.path.join(ROOT, "uploads")
    pdf_path = None
    if os.path.isdir(uploads):
        for name in sorted(os.listdir(uploads)):
            if name.lower().endswith(".pdf"):
                pdf_path = os.path.join(uploads, name)
                break
    if pdf_path is None:
        print("SKIP test_real_pdf_extraction (no uploads)")
        return
    pages, unreadable = app.extract_pdf_pages(pdf_path)
    check(len(pages) >= 1, "expected extracted pages")
    for page in pages:
        check(page["page_number"] >= 1, "page numbers must start at 1")
        check(page["page_number"] not in unreadable, "readable page listed as unreadable")
        check(bool(page["text"]) or page["page_number"] in unreadable, "text/page mismatch")
    print(f"test_real_pdf_extraction: {len(pages)} pages, {len(unreadable)} unreadable")


def test_long_page_not_truncated():
    lines = [f"Line number {i} with some padding content to grow the text." for i in range(150)]
    text = "\n".join(lines)
    check(len(text) > content_ai.config.PAGE_SEGMENT_CHARS, "test text must exceed segment limit")
    segments = content_ai._split_page_text(text)
    joined = "\n".join(segments)
    check(joined == text, "page text changed")
    block = content_ai._page_block([{"page_number": 1, "text": text}])
    check("part 1/" in block, "expected split markers in page block")


def test_normalize_reel_structure():
    raw = {
        "title": "Photosynthesis",
        "source_pages": [1, 99],
        "beats": [
            {"kind": "definition", "narration": "Photosynthesis makes food from light.", "visual": {"kind": "stat", "value": "1", "label": "x"}},
            {"kind": "cards", "narration": "Chlorophyll absorbs light.", "visual": {"kind": "cards", "items": [{"title": "c", "detail": "d"}]}},
            {"kind": "formula", "narration": "It uses energy from light.", "visual": {"kind": "formula", "equation": "E = mc^2"}},
            {"kind": "process", "narration": "Water enters the leaves.", "visual": {"kind": "process", "steps": [{"title": "a", "detail": ""}]}},
        ],
    }
    reel = sb.normalize_reel(raw, [1], 0)
    check(reel is not None, "reel should be produced")
    kinds = [beat["kind"] for beat in reel["beats"]]
    check(kinds[0] == "hook", f"first beat must be hook, got {kinds}")
    check(kinds[-1] == "takeaway", f"last beat must be takeaway, got {kinds}")
    check(sb.config.MIN_BEATS <= len(kinds) <= sb.config.MAX_BEATS, f"beat count {len(kinds)} out of range")
    for beat in reel["beats"]:
        expected = sb.BEAT_TO_VISUAL.get(beat["kind"], "cards")
        check(beat["visual"]["kind"] == expected, f"visual kind {beat['visual']['kind']} != expected {expected}")
    check(reel["source_pages"] == [1], f"invalid source page 99 must be dropped, got {reel['source_pages']}")


def test_storyboard_coverage_fields():
    raw = {"reels": [{"title": "T", "topic": "T", "beats": [
        {"kind": "hook", "narration": "Hook one here.", "visual": {"kind": "hook", "words": ["a"]}},
        {"kind": "takeaway", "narration": "Remember this thing.", "visual": {"kind": "takeaway", "items": ["x"]}},
    ]}]}
    out = sb.normalize_storyboard(raw, [1], "t.pdf", [{"title": "T", "source_pages": [1]}])
    cov = out["coverage"]
    check(cov["concepts_identified"] == ["T"], cov)
    check(cov["concepts_represented"] == ["T"], cov)
    check(cov["concepts_missing"] == [], cov)
    check(cov["coverage_status"] == "complete", cov)
    out2 = sb.normalize_storyboard(raw, [1], "t.pdf", [{"title": "T"}, {"title": "T"}])
    check(out2["coverage"]["duplicate_concepts"] == ["t"], out2["coverage"])
    check(out2["coverage"]["coverage_status"] == "estimated", out2["coverage"])


def test_storyboard_cache_version():
    import config
    import tempfile
    tmp = tempfile.mkdtemp()
    original = config.STORYBOARD_CACHE
    config.STORYBOARD_CACHE = tmp
    try:
        pdf_hash = "testhash123"
        payload = {"reels": [{"title": "x", "beats": []}]}
        store.cache_storyboard(pdf_hash, payload)
        check(store.get_cached_storyboard(pdf_hash) == payload, "cache miss after store")
        path = store.storyboard_cache_path(pdf_hash)
        import json
        with open(path) as handle:
            data = json.load(handle)
        check(data.get("storyboard_version") == config.STORYBOARD_VERSION, data)
    finally:
        config.STORYBOARD_CACHE = original


def main():
    test_invalid_pdf()
    test_real_pdf_extraction()
    test_long_page_not_truncated()
    test_normalize_reel_structure()
    test_storyboard_coverage_fields()
    test_storyboard_cache_version()
    print("OFFLINE_UNIT_TESTS_OK")


if __name__ == "__main__":
    main()
