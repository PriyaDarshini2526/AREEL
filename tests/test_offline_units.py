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
    lines = [f"Line number {i} with some padding content to grow the text." for i in range(300)]
    text = "\n".join(lines)
    check(len(text) > content_ai.config.PAGE_SEGMENT_CHARS, "test text must exceed segment limit")
    segments = content_ai._split_page_text(text)
    joined = "\n".join(segments)
    check(joined == text, "page text changed")
    units = content_ai.page_units([{"page_number": 1, "text": text}])
    block = content_ai._page_block(units)
    check("part 1/" in block, "expected split markers in page block")
    # Every character of the page must reach a call, in order.
    check("\n".join(unit["text"] for unit in units) == text, "units lost page text")
    check(all(len(unit["text"]) <= content_ai.config.PAGE_SEGMENT_CHARS for unit in units),
          "a unit exceeds the segment limit")


def test_call_planner_keeps_every_page():
    pages = [
        {"page_number": number, "text": f"Page {number} text. " * 120}
        for number in range(1, 13)
    ]
    groups = content_ai.plan_calls(pages)
    check(bool(groups), "expected at least one planned call")
    planned = [unit["page_number"] for group in groups for unit in group]
    check(planned == [page["page_number"] for page in pages], f"pages lost or reordered: {planned}")
    for group in groups:
        chars = sum(len(unit["text"]) for unit in group)
        check(chars <= content_ai.config.CALL_CHAR_BUDGET or len(group) == 1,
              f"call over budget: {chars}")
        check(len(group) <= content_ai.config.PAGES_PER_AI_CALL, "call over page limit")


def test_concept_budget_scales_with_content():
    short = content_ai.page_units([{"page_number": 1, "text": "Short paragraph. " * 20}])
    long = content_ai.page_units([{"page_number": 1, "text": "Long paragraph. " * 700}])
    check(content_ai.concept_budget(short) < content_ai.concept_budget(long),
          "a short chunk must not ask for as many reels as a long one")
    check(content_ai.concept_budget(long) <= content_ai.config.CONCEPTS_PER_AI_CALL,
          "concept budget must respect the configured ceiling")
    check(content_ai.concept_budget(short) >= 1, "concept budget must never be zero")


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


def test_takeaway_survives_truncation():
    beats = [
        {"kind": "definition", "narration": f"Definition sentence {index} explains part of the idea.",
         "visual": {"kind": "definition", "term": "T", "lines": ["x"]}}
        for index in range(9)
    ]
    beats.append({"kind": "takeaway", "narration": "Remember the key idea about this process.",
                  "visual": {"kind": "takeaway", "items": ["key idea"]}})
    reel = sb.normalize_reel({"title": "Process Safety", "source_pages": [1], "beats": beats}, [1], 0)
    kinds = [beat["kind"] for beat in reel["beats"]]
    check(kinds[0] == "hook", f"hook must be first, got {kinds}")
    check(kinds[-1] == "takeaway", f"takeaway must survive truncation, got {kinds}")
    check(len(kinds) <= sb.config.MAX_BEATS, f"beat limit exceeded: {len(kinds)}")
    check(reel["beats"][-1]["narration"].startswith("Remember the key idea"),
          "the model's own takeaway must be kept, not replaced")


def test_single_beat_reel_is_recovered():
    raw = {
        "title": "Sedimentation",
        "source_pages": [3],
        "beats": [{
            "kind": "definition",
            "narration": ("Sedimentation lets heavy particles settle out of water. "
                          "Gravity drives the settling, so the water above becomes clearer."),
            "visual": {"kind": "definition", "term": "Sedimentation", "lines": ["particles settle"]},
        }],
    }
    stats = {}
    reel = sb.normalize_reel(raw, [3], 0, stats)
    check(reel is not None, "a reel with one usable beat must not be dropped")
    kinds = [beat["kind"] for beat in reel["beats"]]
    check(kinds[0] == "hook" and kinds[-1] == "takeaway", kinds)
    check(reel["recovered"] is True, "a repaired reel must be flagged")
    check(len(kinds) >= 3, f"recovered reel too thin: {kinds}")
    for beat in reel["beats"]:
        check(bool(beat["narration"].strip()), "every recovered beat needs narration")
        check(beat["source_pages"] == [3], f"beat page references must be accurate: {beat}")
        check(bool((beat.get("visual") or {}).get("kind")), "every beat needs a usable visual")


def test_visual_kind_consistency():
    for kind in sb.BEAT_KINDS:
        mapped = sb.BEAT_TO_VISUAL.get(kind)
        check(mapped in sb.VISUAL_KINDS, f"beat kind {kind} maps to unknown visual {mapped}")
    check("timeline" in sb.VISUAL_KINDS, "timeline must be a visual kind")
    raw = {
        "title": "Timeline of Treatment",
        "source_pages": [2],
        "beats": [{
            "kind": "timeline",
            "narration": "Screening comes first, then sedimentation, then filtration.",
            "visual": {"kind": "timeline", "steps": [
                {"title": "Screening", "detail": "removes debris"},
                {"title": "Sedimentation", "detail": "settles solids"},
            ]},
        }],
    }
    reel = sb.normalize_reel(raw, [2], 0)
    timeline = [beat for beat in reel["beats"] if beat["kind"] == "timeline"]
    check(bool(timeline), "the timeline beat must survive")
    check(timeline[0]["visual"]["kind"] == "timeline", "timeline beat must keep a timeline visual")
    check(len(timeline[0]["visual"]["steps"]) >= 2, "timeline visual needs its steps")


def test_source_page_validation():
    raw = {
        "title": "Filtration",
        "beats": [
            {"kind": "hook", "narration": "Filters trap particles that gravity left behind.",
             "visual": {"kind": "hook", "words": ["filters", "trap"]}, "source_pages": [4]},
            {"kind": "takeaway", "narration": "Filtration removes what settling could not.",
             "visual": {"kind": "takeaway", "items": ["removes fines"]}, "source_pages": [99]},
        ],
    }
    reel = sb.normalize_reel(raw, [4], 0)
    check(reel["source_pages"] == [4], f"reel pages must come from real pages: {reel['source_pages']}")
    check(reel["source_pages_missing"] is False, "reel has a real page")
    for beat in reel["beats"]:
        check(beat["source_pages"] == [4], f"invented page kept on a beat: {beat}")

    stats = {}
    lonely = {"title": "Unpaged", "beats": [{
        "kind": "definition", "narration": "Some explanation of a thing that exists.",
        "visual": {"kind": "definition", "term": "x", "lines": ["y"]}}]}
    reel2 = sb.normalize_reel(lonely, [4], 0, stats)
    check(reel2["source_pages"] == [], "no page may be invented")
    check(reel2["source_pages_missing"] is True, "missing pages must be flagged")
    check(stats.get("reels_without_pages") == 1, stats)


def test_coverage_counts_drops_and_invalid_beats():
    raw = {"reels": [
        {"title": "Kept Concept", "source_pages": [1], "beats": [
            {"kind": "hook", "narration": "Start with the first idea here.", "source_pages": [1],
             "visual": {"kind": "hook", "words": ["first", "idea"]}},
            {"kind": "definition", "narration": "The definition sentence of the kept concept.",
             "source_pages": [1], "visual": {"kind": "definition", "term": "Kept", "lines": ["x"]}},
            {"kind": "takeaway", "narration": "Remember the kept concept.", "source_pages": [1],
             "visual": {"kind": "takeaway", "items": ["kept"]}},
            {"kind": "cards", "narration": "", "visual": {"kind": "cards"}},
            {"kind": "definition", "narration": "The definition sentence of the kept concept.",
             "source_pages": [1], "visual": {"kind": "definition", "term": "Kept", "lines": ["x"]}},
        ]},
        {"title": "Empty Concept", "beats": []},
        {"title": "Kept Concept", "source_pages": [1], "beats": [
            {"kind": "hook", "narration": "Another hook line for the same concept.", "source_pages": [1]},
            {"kind": "takeaway", "narration": "Another takeaway for it.", "source_pages": [1]},
        ]},
    ]}
    out = sb.normalize_storyboard(
        raw, [1, 2], "t.pdf",
        [{"title": "Kept Concept", "source_pages": [1]}, {"title": "Absent Concept", "source_pages": [2]}],
    )
    cov = out["coverage"]
    check(cov["reels_generated"] == 1, cov)
    check(cov["reels_dropped"] == ["Empty Concept"], cov["reels_dropped"])
    check(cov["duplicate_reels"] == ["Kept Concept"], cov["duplicate_reels"])
    check(cov["invalid_beats"] == 2, cov["invalid_beats"])
    check(cov["concepts_taught"] == ["Kept Concept"], cov["concepts_taught"])
    check(cov["concepts_missing"] == ["Absent Concept"], cov["concepts_missing"])
    check(cov["missing_source_pages"] == [2], cov["missing_source_pages"])
    check(cov["coverage_status"] == "estimated", cov["coverage_status"])
    check(cov["coverage_verified"] is False, "a run with dropped reels cannot be verified")


def test_stale_storyboard_cache_is_not_reused():
    import config
    import json
    tmp = tempfile.mkdtemp()
    original = config.STORYBOARD_CACHE
    config.STORYBOARD_CACHE = tmp
    try:
        pdf_hash = "stalehash123"
        store.cache_storyboard(pdf_hash, {"reels": [], "coverage": {}})
        path = store.storyboard_cache_path(pdf_hash)
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        data["storyboard_version"] = "areel-story-0"
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        check(store.get_cached_storyboard(pdf_hash) is None,
              "a storyboard from an older generator must not be reused silently")
    finally:
        config.STORYBOARD_CACHE = original


def test_render_cache_ignores_storyboard_version():
    import config
    reel = {"title": "T", "accent": "teal", "source_pages": [1], "beats": [
        {"kind": "hook", "narration": "x", "visual": {"kind": "hook", "words": ["x"]}}]}
    before = store.reel_hash(reel)
    original = config.STORYBOARD_VERSION
    config.STORYBOARD_VERSION = original + "-changed"
    try:
        after = store.reel_hash(reel)
    finally:
        config.STORYBOARD_VERSION = original
    check(before == after,
          "changing the storyboard generator must not invalidate rendered videos")


def _fake_pages(count=3):
    body = " ".join(["Sedimentation removes suspended solids from water."] * 6)
    return [
        {"page_number": number,
         "text": f"Sedimentation Basin {number}\n{body}\n{body}"}
        for number in range(1, count + 1)
    ]


def _fake_reel(title="Sedimentation Basin 1", page=1):
    return {
        "title": title,
        "topic": "Water Treatment",
        "source_pages": [page],
        "beats": [
            {"kind": "hook", "narration": "Heavy particles sink when the water stops moving.",
             "visual": {"kind": "hook", "words": ["particles", "sink"]}, "source_pages": [page]},
            {"kind": "definition", "narration": "Sedimentation is gravity settling solids out of water.",
             "visual": {"kind": "definition", "term": "Sedimentation",
                        "lines": ["solids settle"]}, "source_pages": [page]},
            {"kind": "takeaway", "narration": "Remember that still water lets solids settle.",
             "visual": {"kind": "takeaway", "items": ["still water settles solids"]},
             "source_pages": [page]},
        ],
    }


def test_build_storyboard_with_mocked_model():
    pages = _fake_pages()
    prompts = []

    def fake_call(prompt, instructions, max_tokens=None):
        prompts.append(prompt)
        return {"reels": [_fake_reel("Sedimentation Basin 1", 1)]}

    original = content_ai.call_ai
    content_ai.call_ai = fake_call
    try:
        board = content_ai.build_storyboard(pages, [], "notes.pdf")
    finally:
        content_ai.call_ai = original

    coverage = board["coverage"]
    check(len(prompts) == 1, f"expected one planned call, got {len(prompts)}")
    check("PDF PAGE 1" in prompts[0], "the prompt must label its pages")
    check(coverage["ai_calls"] == 1, coverage["ai_calls"])
    check(coverage["reels_generated"] >= 1, coverage)
    check(coverage["total_pages"] == 3, coverage["total_pages"])
    check(coverage["readable_pages"] == 3, coverage["readable_pages"])
    check("Sedimentation Basin" in " ".join(coverage["concepts_identified"]), coverage)
    for reel in board["reels"]:
        kinds = [beat["kind"] for beat in reel["beats"]]
        check(kinds[0] == "hook" and kinds[-1] == "takeaway", kinds)
        check(bool(reel["source_pages"]), "every reel needs a source page")


def test_build_storyboard_reports_ai_failure():
    pages = _fake_pages(1)

    def failing_call(prompt, instructions, max_tokens=None):
        raise RuntimeError("AI is unavailable")

    original = content_ai.call_ai
    content_ai.call_ai = failing_call
    try:
        board = content_ai.build_storyboard(pages, [], "notes.pdf")
    finally:
        content_ai.call_ai = original

    coverage = board["coverage"]
    check(coverage["ai_calls"] == 1, coverage["ai_calls"])
    check(bool(coverage["ai_errors"]), "a failed call must be reported")
    check(coverage["fallback_chunks"] == 1, coverage["fallback_chunks"])
    check(coverage["fallback_reel_count"] >= 1, coverage["fallback_reel_count"])
    check(len(board["reels"]) >= 1, "the fallback must still yield a reel")
    for reel in board["reels"]:
        check(reel["source_pages"], "a fallback reel must still cite its page")
        for beat in reel["beats"]:
            check(bool(beat["narration"].strip()), "a fallback beat must have narration")


def test_invalid_storyboard_json_is_rejected():
    """A response without a reels list is a failed call, not an empty storyboard."""
    original = content_ai.call_ai
    content_ai.call_ai = lambda prompt, instructions, max_tokens=None: {"reels": "nope"}
    try:
        board = content_ai.build_storyboard(_fake_pages(1), [], "notes.pdf")
    finally:
        content_ai.call_ai = original

    coverage = board["coverage"]
    check(any("reels" in error for error in coverage["ai_errors"]),
          f"the invalid response must be reported: {coverage['ai_errors']}")
    check(coverage["fallback_chunks"] == 1, coverage["fallback_chunks"])
    check(len(board["reels"]) >= 1, "the local fallback must still produce a reel")
    for reel in board["reels"]:
        check(reel["title"].startswith("Sedimentation Basin"),
              f"reels must come from the page text, not the invalid payload: {reel['title']}")


def main():
    test_invalid_pdf()
    test_real_pdf_extraction()
    test_long_page_not_truncated()
    test_call_planner_keeps_every_page()
    test_concept_budget_scales_with_content()
    test_normalize_reel_structure()
    test_takeaway_survives_truncation()
    test_single_beat_reel_is_recovered()
    test_visual_kind_consistency()
    test_source_page_validation()
    test_storyboard_coverage_fields()
    test_coverage_counts_drops_and_invalid_beats()
    test_storyboard_cache_version()
    test_stale_storyboard_cache_is_not_reused()
    test_render_cache_ignores_storyboard_version()
    test_build_storyboard_with_mocked_model()
    test_build_storyboard_reports_ai_failure()
    test_invalid_storyboard_json_is_rejected()
    print("OFFLINE_UNIT_TESTS_OK")


if __name__ == "__main__":
    main()
