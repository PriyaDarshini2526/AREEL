"""Offline Quick Check tests. No AI or network calls are made.

Run:
    py tests\\test_quick_check.py
"""

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import app as areel_app  # noqa: E402
import config  # noqa: E402
import quick_check  # noqa: E402
import store  # noqa: E402


TMP = tempfile.mkdtemp(prefix="areel_quiz_")
quick_check.QUIZ_DIR = TMP

CONCEPTS = [
    ("Cellular Respiration", "Cells release energy from glucose.", 1),
    ("Photosynthesis", "Plants use light to make glucose and oxygen.", 2),
    ("Osmosis", "Water moves across a membrane to equalise concentration.", 3),
    ("Enzymes", "Proteins speed up reactions by lowering activation energy.", 4),
]


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def make_document(document_id="a" * 16):
    reels = []
    for title, narration, page in CONCEPTS:
        reels.append(
            {
                "title": title,
                "topic": "Biology",
                "hook": f"Why does {title} matter?",
                "source_pages": [page],
                "beats": [
                    {
                        "kind": "hook",
                        "heading": "Hook",
                        "narration": f"Why does {title} matter?",
                        "visual": {"kind": "hook", "words": [title]},
                        "source_pages": [],
                    },
                    {
                        "kind": "definition",
                        "heading": title,
                        "narration": narration,
                        "visual": {"kind": "definition", "term": title, "lines": [narration]},
                        "source_pages": [page],
                    },
                    {
                        "kind": "takeaway",
                        "heading": "Key Point",
                        "narration": narration,
                        "visual": {"kind": "takeaway", "items": [title]},
                        "source_pages": [page],
                    },
                ],
            }
        )
    return {
        "id": document_id,
        "filename": "biology.pdf",
        "total_pages": 4,
        "reels": reels,
    }


def valid_ai_question(question, correct, explanation, page):
    options = [correct, "Osmosis", "Enzymes", "Photosynthesis"]
    options = list(dict.fromkeys(options))
    while len(options) < 4:
        options.append(f"Distractor {len(options)}")
    return {
        "question": question,
        "options": options,
        "answer": options.index(correct),
        "explanation": explanation,
        "source_pages": [page],
    }


def test_ai_path_and_cache():
    document = make_document("a" * 16)
    calls = {"ai": 0}

    def fake_ai(kind, source, count, valid_pages):
        calls["ai"] += 1
        first = valid_ai_question(
            "Which process releases energy from glucose?",
            "Cellular Respiration",
            "Cells release energy from glucose.",
            1,
        )
        duplicate = dict(first)
        second = valid_ai_question(
            "What do plants use light to make?",
            "Photosynthesis",
            "Plants use light to make glucose and oxygen.",
            2,
        )
        return [first, duplicate, second]

    original = quick_check._ask_ai
    quick_check._ask_ai = fake_ai
    try:
        payload = quick_check.get_or_build(document, count=5)
    finally:
        quick_check._ask_ai = original

    check(payload["generated_by"] == "ai", payload["generated_by"])
    check(payload["source_kind"] == "reels", payload["source_kind"])
    check(len(payload["questions"]) == 2, f"expected dedupe to 2, got {len(payload['questions'])}")
    check(len({item["id"] for item in payload["questions"]}) == 2, "question ids must be unique")
    for item in payload["questions"]:
        check(len(item["options"]) == 4, "AI questions must keep 4 options")
        check(item["options"][item["answer"]] in {"Cellular Respiration", "Photosynthesis"}, item)
        check(item["source_pages"], "AI questions must keep page references")

    check(quick_check.read_cache(document, 5) is not None, "cache should be written")

    boom = {"ai": 0}

    def explode(kind, source, count, valid_pages):
        boom["ai"] += 1
        raise AssertionError("AI must not run when a valid cache exists")

    original = quick_check._ask_ai
    quick_check._ask_ai = explode
    try:
        again = quick_check.get_or_build(document, count=5)
    finally:
        quick_check._ask_ai = original

    check(boom["ai"] == 0, "cached request must not call the AI")
    check(again["generated_by"] == "ai", "cache must preserve provenance")
    print("test_ai_path_and_cache: OK")


def test_invalid_ai_falls_back_to_source():
    document = make_document("b" * 16)
    titles = {title for title, _, _ in CONCEPTS}
    page_for = {title: page for title, _, page in CONCEPTS}

    def bad_ai(kind, source, count, valid_pages):
        return [
            {"question": "Only two options here", "options": ["A", "B"], "answer": 0, "source_pages": [1]},
            {"question": "Answer is out of range", "options": ["A", "B", "C", "D"], "answer": 9, "source_pages": [1]},
            {"question": "Page does not exist", "options": ["A", "B", "C", "D"], "answer": 0, "source_pages": [99]},
        ]

    original = quick_check._ask_ai
    quick_check._ask_ai = bad_ai
    try:
        payload = quick_check.get_or_build(document, count=5)
    finally:
        quick_check._ask_ai = original

    check(payload["generated_by"] == "source", payload["generated_by"])
    check(payload["questions"], "fallback must still produce questions")
    for item in payload["questions"]:
        check(2 <= len(item["options"]) <= 4, item["options"])
        correct = item["options"][item["answer"]]
        check(correct in titles, f"fallback answer {correct!r} must be a reel title")
        check(item["source_pages"], "fallback must keep page references")
        check(page_for[correct] in item["source_pages"], item)
        check(all(option.strip() for option in item["options"]), "options must not be blank")
        check(item["explanation"].strip(), "explanation must not be blank")
    print("test_invalid_ai_falls_back_to_source: OK")


def test_validation_rules():
    valid = [
        {
            "question": "Which process releases energy from glucose?",
            "options": ["Cellular Respiration", "Osmosis", "Enzymes", "Photosynthesis"],
            "answer": "A",
            "explanation": "Cells release energy from glucose.",
            "source_pages": [1],
        },
        {
            "question": "Which process releases energy from glucose?",
            "options": ["Osmosis", "Enzymes", "Photosynthesis", "Cellular Respiration"],
            "answer": 0,
            "explanation": "Duplicate question.",
            "source_pages": [1],
        },
        {
            "question": "What do plants use light to make?",
            "options": ["Osmosis", "Photosynthesis", "Enzymes", "Cellular Respiration"],
            "answer": "B",
            "explanation": "Plants use light to make glucose.",
            "source_pages": [2],
        },
        {
            "question": "What moves across a membrane?",
            "options": ["Water", "Light", "Protein", "Glucose"],
            "answer": True,
            "explanation": "Water moves by osmosis.",
            "source_pages": [3],
        },
        {
            "question": "Which protein speeds up reactions?",
            "options": ["Enzyme", "Water", "Light", "Glucose"],
            "answer": 0,
            "explanation": "Enzymes lower activation energy.",
            "source_pages": [4],
        },
        {
            "question": "Three options only",
            "options": ["A", "B", "C"],
            "answer": 0,
            "explanation": "Invalid.",
            "source_pages": [1],
        },
    ]
    cleaned = quick_check._validate(valid, {1, 2, 3, 4}, 3)
    check(len(cleaned) == 3, f"expected 3 valid questions, got {len(cleaned)}")
    check(cleaned[0]["options"][cleaned[0]["answer"]] == "Cellular Respiration", cleaned[0])
    check(cleaned[1]["options"][cleaned[1]["answer"]] == "Photosynthesis", cleaned[1])
    check(cleaned[2]["options"][cleaned[2]["answer"]] == "Enzyme", cleaned[2])
    check(len({item["id"] for item in cleaned}) == 3, "ids must be unique")
    check(len(quick_check._validate(valid, {1, 2, 3, 4}, 2)) == 2, "count must clamp results")

    letter = quick_check._validate(
        [{
            "question": "Pick C please",
            "options": ["A", "B", "C", "D"],
            "answer": "C",
            "explanation": "C is correct.",
            "source_pages": [1],
        }],
        {1},
        5,
    )
    check(letter and letter[0]["answer"] == 2, "letter answers must map to indexes")
    print("test_validation_rules: OK")


def test_source_hash_invalidates():
    document = make_document("c" * 16)

    def fake_ai(kind, source, count, valid_pages):
        return [valid_ai_question(
            "Which process releases energy from glucose?",
            "Cellular Respiration",
            "Cells release energy from glucose.",
            1,
        )]

    check(quick_check.read_cache(document, 5) is None, "new document must not have a cache")
    original = quick_check._ask_ai
    quick_check._ask_ai = fake_ai
    try:
        quick_check.get_or_build(document, count=5)
    finally:
        quick_check._ask_ai = original
    check(quick_check.read_cache(document, 5) is not None, "cache should exist after build")

    document["reels"][0]["beats"][1]["narration"] = "Updated source content that changes the quiz."
    check(quick_check.read_cache(document, 5) is None, "changed reel content must invalidate cache")
    print("test_source_hash_invalidates: OK")


def test_pages_source_without_reels():
    original_pages = config.PAGES_DIR
    config.PAGES_DIR = tempfile.mkdtemp(prefix="areel_pages_")
    try:
        document = make_document("h" * 16)
        document["reels"] = []
        store.save_pages(
            document["id"],
            [
                {"page_number": 1, "text": "Cellular respiration releases energy from glucose."},
                {"page_number": 2, "text": "Photosynthesis uses light to make glucose and oxygen."},
            ],
        )
        check(quick_check.can_generate(document), "pages must unlock Quick Check without reels")
        check(quick_check.source_kind(document) == "pages", quick_check.source_kind(document))

        seen = {}

        def fake_ai(kind, source, count, valid_pages):
            seen["kind"] = kind
            seen["source"] = source
            seen["pages"] = valid_pages
            return [{
                "question": "Which process releases energy from glucose?",
                "options": ["Cellular respiration", "Osmosis", "Enzymes", "Photosynthesis"],
                "answer": 0,
                "explanation": "Cellular respiration releases energy from glucose.",
                "source_pages": [1],
            }]

        original_ai = quick_check._ask_ai
        quick_check._ask_ai = fake_ai
        try:
            payload = quick_check.get_or_build(document)
        finally:
            quick_check._ask_ai = original_ai

        check(seen.get("kind") == "pages", seen.get("kind"))
        check(seen.get("pages") == {1, 2}, seen.get("pages"))
        check([entry["page"] for entry in seen.get("source", [])] == [1, 2], seen.get("source"))
        check(payload["source_kind"] == "pages", payload.get("source_kind"))
        check(payload["generated_by"] == "ai", payload.get("generated_by"))
        check(payload["questions"][0]["source_pages"] == [1], payload["questions"][0])
        check(quick_check.read_cache(document) is not None, "page quiz must cache")
    finally:
        config.PAGES_DIR = original_pages
    print("test_pages_source_without_reels: OK")


def test_pages_preferred_and_page_failure_without_reels():
    original_pages = config.PAGES_DIR
    config.PAGES_DIR = tempfile.mkdtemp(prefix="areel_pages_")
    try:
        document = make_document("i" * 16)
        store.save_pages(
            document["id"],
            [{"page_number": 1, "text": "Source page one text for the quiz."}],
        )
        kinds = []

        def fake_ai(kind, source, count, valid_pages):
            kinds.append(kind)
            return [{
                "question": "What is on page one?",
                "options": ["Source text", "Nothing", "A picture", "A table"],
                "answer": 0,
                "explanation": "Page one holds source text.",
                "source_pages": [1],
            }]

        original_ai = quick_check._ask_ai
        quick_check._ask_ai = fake_ai
        try:
            payload = quick_check.get_or_build(document)
        finally:
            quick_check._ask_ai = original_ai
        check(kinds == ["pages"], kinds)
        check(payload["source_kind"] == "pages", payload["source_kind"])

        page_only = {"id": "j" * 16, "filename": "j.pdf", "total_pages": 1, "reels": []}
        store.save_pages(
            page_only["id"],
            [{"page_number": 1, "text": "Readable source text for a page-only document."}],
        )

        def explode(kind, source, count, valid_pages):
            raise ValueError("AI is unavailable")

        original_ai = quick_check._ask_ai
        quick_check._ask_ai = explode
        try:
            try:
                quick_check.get_or_build(page_only)
                raise AssertionError("page-only source without AI must not invent questions")
            except quick_check.QuickCheckError:
                pass
        finally:
            quick_check._ask_ai = original_ai
    finally:
        config.PAGES_DIR = original_pages
    print("test_pages_preferred_and_page_failure_without_reels: OK")


def test_routes():
    document = make_document("d" * 16)
    page_document = {"id": "k" * 16, "filename": "pages.pdf", "total_pages": 1, "reels": []}
    empty = make_document("e" * 16)
    empty["reels"] = []

    client = areel_app.app.test_client()
    original_get = store.get_document
    original_build = quick_check.get_or_build
    original_pages = config.PAGES_DIR
    config.PAGES_DIR = tempfile.mkdtemp(prefix="areel_pages_route_")
    store.save_pages(
        page_document["id"],
        [{"page_number": 1, "text": "Readable text for the route test."}],
    )
    lookup = {
        document["id"]: document,
        page_document["id"]: page_document,
        empty["id"]: empty,
    }
    store.get_document = lambda document_id: lookup.get(document_id)
    try:
        page = client.get("/quick-check/" + document["id"])
        check(page.status_code == 200, page.status_code)
        body = page.get_data(as_text=True)
        check("Quick Check" in body, "quiz page must render")
        check("/watch/" + document["id"] in body, "quiz page must link back to the document")

        page_only = client.get("/quick-check/" + page_document["id"])
        check(page_only.status_code == 200, page_only.status_code)
        check("PDF" in page_only.get_data(as_text=True), "page source must render")

        wait = client.get("/watch/" + page_document["id"])
        check(wait.status_code == 200, wait.status_code)
        check(
            "Start a Quick Check now" in wait.get_data(as_text=True),
            "wait page must offer Quick Check while the storyboard builds",
        )

        quick_check.get_or_build = lambda doc, count=5: {
            "questions": [{
                "id": "qc_test000001",
                "question": "Sample question?",
                "options": ["A", "B", "C", "D"],
                "answer": 0,
                "explanation": "Sample explanation.",
                "source_pages": [1],
            }]
        }
        response = client.post("/quick-check/" + document["id"])
        check(response.status_code == 200, response.status_code)
        data = response.get_json()
        check(data["questions"][0]["id"] == "qc_test000001", data)

        response = client.post("/quick-check/" + page_document["id"])
        check(response.status_code == 200, response.status_code)

        response = client.post("/quick-check/" + empty["id"])
        check(response.status_code == 409, response.status_code)

        missing = client.get("/quick-check/" + "f" * 16)
        check(missing.status_code in (302, 303), missing.status_code)
    finally:
        store.get_document = original_get
        quick_check.get_or_build = original_build
        config.PAGES_DIR = original_pages
    print("test_routes: OK")


def main():
    test_ai_path_and_cache()
    test_invalid_ai_falls_back_to_source()
    test_validation_rules()
    test_source_hash_invalidates()
    test_pages_source_without_reels()
    test_pages_preferred_and_page_failure_without_reels()
    test_routes()
    print("QUICK_CHECK_TESTS_OK")


if __name__ == "__main__":
    main()
