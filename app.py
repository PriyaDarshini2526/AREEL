
import os
import re
import uuid
from datetime import datetime

try:
    import pymupdf as fitz
except ImportError:
    import fitz

from flask import (
    Flask,
    abort,
    flash,
    get_flashed_messages,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from werkzeug.utils import secure_filename

import config
import jobs
import lesson
import pipeline
import quick_check
import store
import study

from ai_service import (
    extract_curriculum,
    generate_learning_content,
    verify_coverage,
)



# ==================================================
# FLASK CONFIGURATION
# ==================================================

app = Flask(__name__)

app.secret_key = os.getenv(
    "FLASK_SECRET_KEY",
    "areel-local-development-key"
)

app.config["MAX_CONTENT_LENGTH"] = 15 * 1024 * 1024

UPLOAD_FOLDER = "uploads"
ALLOWED_EXTENSIONS = {"pdf"}

# Keep batches small because AI requests can time out.
BATCH_SIZE = 3

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

DOCUMENTS = {}


# ==================================================
# COMMON HELPERS
# ==================================================

def allowed_file(filename):

    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower()
        in ALLOWED_EXTENSIONS
    )


def normalize_text(value):

    value = str(value or "").lower()

    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"[^\w\s]", "", value)

    return value.strip()


def safe_list(value):

    return value if isinstance(value, list) else []


def make_batches(pages, batch_size=BATCH_SIZE):

    return [
        pages[start:start + batch_size]
        for start in range(0, len(pages), batch_size)
    ]


def prepare_page_batch(batch):

    page_numbers = []
    page_text_parts = []

    for page in batch:

        page_numbers.append(page["page_number"])

        page_text_parts.append(
            f"\n--- SOURCE PAGE {page['page_number']} ---\n"
            f"{page['text']}"
        )

    return "\n".join(page_text_parts), page_numbers


def merge_page_numbers(first, second):

    return sorted(
        set(
            safe_list(first) + safe_list(second)
        )
    )


# ==================================================
# MERGE EXAM QUESTIONS
# ==================================================

def merge_unique_questions(existing, incoming):

    lookup = {
        normalize_text(item.get("question", "")): item
        for item in existing
        if isinstance(item, dict)
    }

    for question in incoming:

        if not isinstance(question, dict):
            continue

        question_text = str(
            question.get("question", "")
        ).strip()

        if not question_text:
            continue

        key = normalize_text(question_text)

        incoming_id = question.get("id")

        if key in lookup:

            current = lookup[key]

            current["source_pages"] = merge_page_numbers(
                current.get("source_pages", []),
                question.get("source_pages", [])
            )

            # Preserve IDs from every batch.
            # Pass 2 activities may refer to any of them.

            aliases = current.setdefault(
                "source_question_ids",
                [current.get("id")]
            )

            if incoming_id and incoming_id not in aliases:
                aliases.append(incoming_id)

        else:

            copied = dict(question)

            copied["source_pages"] = merge_page_numbers(
                copied.get("source_pages", []),
                []
            )

            copied["source_question_ids"] = (
                [incoming_id] if incoming_id else []
            )

            existing.append(copied)
            lookup[key] = copied

    return existing


# ==================================================
# MERGE UNCLEAR CONTENT
# ==================================================

def merge_unique_unclear(existing, incoming):

    lookup = {
        normalize_text(item.get("description", "")): item
        for item in existing
        if isinstance(item, dict)
    }

    for item in incoming:

        if not isinstance(item, dict):
            continue

        description = str(
            item.get("description", "")
        ).strip()

        if not description:
            continue

        key = normalize_text(description)

        if key in lookup:

            current = lookup[key]

            current["source_pages"] = merge_page_numbers(
                current.get("source_pages", []),
                item.get("source_pages", [])
            )

        else:

            copied = dict(item)

            copied["source_pages"] = merge_page_numbers(
                copied.get("source_pages", []),
                []
            )

            existing.append(copied)
            lookup[key] = copied

    return existing


# ==================================================
# ATTACH QUESTION ACTIVITIES
# ==================================================

def attach_question_activities(questions, activities):

    activity_lookup = {}

    for item in activities:

        if not isinstance(item, dict):
            continue

        question_id = item.get("question_id")
        activity = item.get("activity")

        if question_id and isinstance(activity, dict):
            activity_lookup[question_id] = activity

    for question in questions:

        aliases = question.get(
            "source_question_ids",
            [question.get("id")]
        )

        for question_id in aliases:

            if question_id in activity_lookup:

                question["activity"] = (
                    activity_lookup[question_id]
                )

                break

        question.setdefault("activity", None)

    return questions


# ==================================================
# PAGE PROCESSING STATUS
# ==================================================

def calculate_page_status(
    total_pages,
    pass1_success,
    pass2_success,
    unreadable_pages
):

    status = {}

    for page in range(1, total_pages + 1):

        status[page] = {
            "pass1": False,
            "pass2": False,
            "unreadable": page in unreadable_pages
        }

    for pages in pass1_success:

        for page in pages:

            if page in status:
                status[page]["pass1"] = True

    for pages in pass2_success:

        for page in pages:

            if page in status:
                status[page]["pass2"] = True

    return status


# ==================================================
# PDF EXTRACTION
# ==================================================

def extract_pdf_pages(pdf_path):

    pages = []
    unreadable_pages = []

    try:
        pdf = fitz.open(pdf_path)
    except Exception as error:
        raise ValueError(
            f"Could not open PDF: {type(error).__name__}: {error}"
        ) from error

    try:

        for index, page in enumerate(pdf):

            page_number = index + 1

            try:

                text = page.get_text("text").strip()

            except Exception as error:

                print(
                    f"[PDF WARNING] Page {page_number}: {error}"
                )

                text = ""

            if not text:
                unreadable_pages.append(page_number)

            pages.append({
                "page_number": page_number,
                "text": text
            })

    finally:

        pdf.close()

    return pages, unreadable_pages


# ==================================================
# DOCUMENT PROCESSING
# ==================================================

def process_document(pdf_path, filename):

    print("\n===================================")
    print("AREEL: DOCUMENT PROCESSING STARTED")
    print("===================================")

    pages, unreadable_pages = extract_pdf_pages(pdf_path)

    readable_pages = [
        page for page in pages
        if page["text"].strip()
    ]

    if not readable_pages:

        raise ValueError(
            "No readable text was found in this PDF. "
            "Scanned PDFs may require OCR."
        )

    batches = make_batches(readable_pages)

    # ----------------------------------------------
    # GLOBAL DATA
    # ----------------------------------------------

    coverage_items = []
    exam_questions = []
    unclear_content = []
    reels = []

    pass1_success = []
    pass2_success = []

    failed_pass1 = []
    failed_pass2 = []

    pass1_issues = []
    pass2_issues = []

    batch_curriculums = []

    # ==============================================
    # PASS 1: EXTRACT ALL CONCEPTS
    # ==============================================

    print("\n========== PASS 1 ==========")

    for batch_number, batch in enumerate(batches, start=1):

        page_text, page_numbers = prepare_page_batch(batch)

        print(
            f"\n[PASS 1] Batch {batch_number}/{len(batches)}"
        )

        print("Pages:", page_numbers)

        try:

            result = extract_curriculum(
                page_text,
                page_numbers
            )

            if not isinstance(result, dict):
                raise ValueError("Pass 1 returned an invalid result.")

            batch_coverage = safe_list(
                result.get("coverage_items")
            )

            batch_questions = safe_list(
                result.get("exam_questions")
            )

            batch_unclear = safe_list(
                result.get("unclear_content")
            )

            batch_issues = safe_list(
                result.get("validation_issues")
            )

            # Preserve concept IDs because Pass 2
            # uses these IDs to connect reels.

            coverage_items.extend(batch_coverage)

            exam_questions = merge_unique_questions(
                exam_questions,
                batch_questions
            )

            unclear_content = merge_unique_unclear(
                unclear_content,
                batch_unclear
            )

            pass1_issues.extend(batch_issues)

            pass1_success.append(page_numbers)

            batch_curriculums.append({
                "page_numbers": page_numbers,
                "page_text": page_text,
                "coverage_items": batch_coverage,
                "exam_questions": batch_questions
            })

            print(
                "[PASS 1 SUCCESS]",
                len(batch_coverage),
                "concepts,",
                len(batch_questions),
                "questions"
            )

        except Exception as error:

            print(
                "[PASS 1 FAILED]",
                page_numbers,
                error
            )

            failed_pass1.append({
                "batch": batch_number,
                "pages": page_numbers,
                "error": str(error)
            })

    # ==============================================
    # PASS 2: GENERATE LEARNING REELS
    # ==============================================

    print("\n========== PASS 2 ==========")

    for batch_number, batch_data in enumerate(
        batch_curriculums,
        start=1
    ):

        page_numbers = batch_data["page_numbers"]

        print(
            f"\n[PASS 2] Batch "
            f"{batch_number}/{len(batch_curriculums)}"
        )

        print("Pages:", page_numbers)

        batch_curriculum = {
            "coverage_items": batch_data["coverage_items"],
            "exam_questions": batch_data["exam_questions"]
        }

        try:

            result = generate_learning_content(
                batch_data["page_text"],
                batch_curriculum,
                page_numbers
            )

            if not isinstance(result, dict):
                raise ValueError("Pass 2 returned an invalid result.")

            batch_reels = safe_list(
                result.get("reels")
            )

            batch_activities = safe_list(
                result.get("question_activities")
            )

            batch_unclear = safe_list(
                result.get("unclear_content")
            )

            batch_issues = safe_list(
                result.get("validation_issues")
            )

            batch_missing_topics = safe_list(
                result.get("missing_topics")
            )

            batch_missing_questions = safe_list(
                result.get("missing_questions")
            )

            reels.extend(batch_reels)

            unclear_content = merge_unique_unclear(
                unclear_content,
                batch_unclear
            )

            pass2_issues.extend(batch_issues)

            # Attach activities using IDs from the
            # original batch questions.

            batch_question_ids = {
                question.get("id")
                for question in batch_data["exam_questions"]
                if isinstance(question, dict)
            }

            activity_lookup = {
                item.get("question_id"): item.get("activity")
                for item in batch_activities
                if isinstance(item, dict)
                and item.get("question_id")
            }

            for question in exam_questions:

                aliases = question.get(
                    "source_question_ids",
                    [question.get("id")]
                )

                matching_id = next(
                    (
                        question_id
                        for question_id in aliases
                        if (
                            question_id in batch_question_ids
                            and question_id in activity_lookup
                        )
                    ),
                    None
                )

                if matching_id:

                    question["activity"] = (
                        activity_lookup[matching_id]
                    )

            pass2_success.append(page_numbers)

            print(
                "[PASS 2 SUCCESS]",
                len(batch_reels),
                "reels,",
                len(batch_activities),
                "activities"
            )

            if batch_missing_topics:
                print(
                    "[PASS 2 WARNING] Missing topics:",
                    len(batch_missing_topics)
                )

            if batch_missing_questions:
                print(
                    "[PASS 2 WARNING] Missing activities:",
                    len(batch_missing_questions)
                )

        except Exception as error:

            print(
                "[PASS 2 FAILED]",
                page_numbers,
                error
            )

            failed_pass2.append({
                "batch": batch_number,
                "pages": page_numbers,
                "error": str(error)
            })

    # ==============================================
    # COVERAGE VERIFICATION
    # ==============================================

    print("\n========== COVERAGE CHECK ==========")

    curriculum = {
        "coverage_items": coverage_items,
        "exam_questions": exam_questions,
        "unclear_content": unclear_content
    }

    try:

        coverage_report = verify_coverage(
            curriculum,
            {"reels": reels}
        )

        if not isinstance(coverage_report, dict):
            raise ValueError(
                "Coverage checker returned invalid data."
            )

    except Exception as error:

        print("[COVERAGE CHECK FAILED]", error)

        coverage_report = {
            "total_topics": len(coverage_items),
            "covered_count": 0,
            "missing_count": len(coverage_items),
            "coverage_percentage": 0,
            "covered_topics": [],
            "missing_topics": coverage_items,
            "error": str(error)
        }

    # ==============================================
    # QUESTION ACTIVITY REPORT
    # ==============================================

    attach_question_activities(
        exam_questions,
        []
    )

    questions_with_activities = [
        question
        for question in exam_questions
        if isinstance(question.get("activity"), dict)
    ]

    questions_without_activities = [
        question
        for question in exam_questions
        if not isinstance(question.get("activity"), dict)
    ]

    # ==============================================
    # PAGE PROCESSING REPORT
    # ==============================================

    page_status = calculate_page_status(
        len(pages),
        pass1_success,
        pass2_success,
        unreadable_pages
    )

    pass1_failed_pages = sorted({
        page
        for item in failed_pass1
        for page in item["pages"]
    })

    pass2_failed_pages = sorted({
        page
        for item in failed_pass2
        for page in item["pages"]
    })

    pass1_success_pages = sorted({
        page
        for batch in pass1_success
        for page in batch
    })

    pass2_success_pages = sorted({
        page
        for batch in pass2_success
        for page in batch
    })

    all_readable_page_numbers = {
        page["page_number"]
        for page in readable_pages
    }

    fully_processed_pages = sorted(
        all_readable_page_numbers
        & set(pass1_success_pages)
        & set(pass2_success_pages)
    )

    unprocessed_readable_pages = sorted(
        all_readable_page_numbers
        - set(fully_processed_pages)
    )

    # ==============================================
    # FINAL STATUS
    # ==============================================

    missing_topics = safe_list(
        coverage_report.get("missing_topics")
    )

    processing_complete = (
        not failed_pass1
        and not failed_pass2
        and not unreadable_pages
        and not missing_topics
        and not unprocessed_readable_pages
    )

    if processing_complete:
        status = "complete"

    elif not pass1_success:
        status = "failed"

    else:
        status = "partial"

    # ==============================================
    # FINAL DOCUMENT OBJECT
    # ==============================================

    document_id = str(uuid.uuid4())

    document = {

        "id": document_id,

        "filename": filename,

        "created_at": datetime.now().strftime(
            "%d %b %Y, %I:%M %p"
        ),

        # PDF information

        "total_pages": len(pages),

        "readable_pages": len(readable_pages),

        "unreadable_pages": unreadable_pages,

        "pages": pages,

        # Learning content

        "coverage_items": coverage_items,

        "exam_questions": exam_questions,

        "unclear_content": unclear_content,

        "reels": reels,

        # Coverage report

        "coverage_report": coverage_report,

        "coverage_percentage": coverage_report.get(
            "coverage_percentage",
            0
        ),

        "missing_topics": missing_topics,

        # Question activity report

        "questions_with_activities": (
            questions_with_activities
        ),

        "questions_without_activities": (
            questions_without_activities
        ),

        # Validation reports

        "pass1_validation_issues": pass1_issues,

        "pass2_validation_issues": pass2_issues,

        "total_validation_issues": (
            len(pass1_issues) + len(pass2_issues)
        ),

        # Page processing

        "page_status": page_status,

        "pass1_success": pass1_success,

        "pass2_success": pass2_success,

        "fully_processed_pages": fully_processed_pages,

        "unprocessed_readable_pages": (
            unprocessed_readable_pages
        ),

        # Failure reporting

        "failed_pass1": failed_pass1,

        "failed_pass2": failed_pass2,

        "failed_batches": failed_pass1 + failed_pass2,

        "failed_pass1_pages": pass1_failed_pages,

        "failed_pass2_pages": pass2_failed_pages,

        "failed_pages": sorted(
            set(
                pass1_failed_pages
                + pass2_failed_pages
                + unreadable_pages
            )
        ),

        # Counts

        "total_topics": len(coverage_items),

        "total_questions": len(exam_questions),

        "total_reels": len(reels),

        "total_activities": len(questions_with_activities),

        # Status

        "processing_complete": processing_complete,

        "status": status
    }

    DOCUMENTS[document_id] = document

    # ==============================================
    # FINAL CONSOLE REPORT
    # ==============================================

    print("\n===================================")
    print("         AREEL FINAL REPORT")
    print("===================================")

    print("PDF pages:", len(pages))
    print("Readable pages:", len(readable_pages))

    print("Fully processed pages:", fully_processed_pages)

    print(
        "Unprocessed readable pages:",
        unprocessed_readable_pages
    )

    print("Unreadable pages:", unreadable_pages)

    print("Extracted concepts:", len(coverage_items))

    print("Exam questions:", len(exam_questions))

    print("Learning reels:", len(reels))

    print(
        "Interactive activities:",
        len(questions_with_activities)
    )

    print(
        "Questions without activities:",
        len(questions_without_activities)
    )

    print(
        "Reel coverage:",
        document["coverage_percentage"],
        "%"
    )

    print("Missing concepts:", len(missing_topics))

    print(
        "Validation issues:",
        document["total_validation_issues"]
    )

    print("Processing status:", status)

    print("===================================")

    return document


# ==================================================
# FLASK ROUTES
# ==================================================

@app.route("/")
def index():

    return render_template(
        "index.html",
        documents=store.list_documents(6),
        messages=get_flashed_messages()
    )


@app.route("/upload", methods=["POST"])
def upload():

    if "pdf" not in request.files:

        flash("Please select a PDF file.")

        return redirect(url_for("index"))

    file = request.files["pdf"]

    if not file or not file.filename:

        flash("No file was selected.")

        return redirect(url_for("index"))

    if not allowed_file(file.filename):

        flash("Only PDF files are supported.")

        return redirect(url_for("index"))

    original_filename = secure_filename(
        file.filename
    )

    if not original_filename:

        flash("Invalid filename.")

        return redirect(url_for("index"))

    safe_filename = f"{uuid.uuid4().hex}.pdf"

    pdf_path = os.path.join(
        UPLOAD_FOLDER,
        safe_filename
    )

    try:

        file.save(pdf_path)

        print(
            "\n[AREEL] Processing:",
            original_filename
        )

        if config.LEGACY_PIPELINE:

            document = process_document(
                pdf_path,
                original_filename
            )

            return redirect(
                url_for("dashboard", document_id=document["id"])
            )

        pdf_hash = store.sha256_file(pdf_path)

        pages, unreadable_pages = extract_pdf_pages(pdf_path)

        readable_pages = [
            page for page in pages
            if (page.get("text") or "").strip()
        ]

        if not readable_pages:

            flash(
                "No readable text was found in this PDF. "
                "Scanned pages need OCR before AREEL can build reels."
            )

            return redirect(url_for("index"))

        document_id = store.new_document_id(pdf_hash, original_filename)
        store.save_pages(document_id, pages)
        existing = store.get_document(document_id)

        # Re-uploading a PDF that already has reels: reuse it and finish any
        # missing renders. No storyboard is ever re-bought for the same file.
        if existing and existing.get("reels"):

            if pipeline.document_stage(existing) != pipeline.READY:
                existing["status"] = pipeline.READY
                existing["status_error"] = None
                store.save_document(existing)

            try:
                jobs.start(existing)
            except Exception as error:
                print("[AREEL] auto-render failed:", error)

            flash(
                f"Reopened {len(existing['reels'])} reels. "
                "Any missing videos render automatically."
            )

            return redirect(url_for("watch", document_id=document_id))

        cached_storyboard = store.get_cached_storyboard(pdf_hash)

        # The storyboard is already paid for: attach it now and render.
        if cached_storyboard:

            document = pipeline.shell_document(
                pages, unreadable_pages, original_filename, pdf_hash
            )
            pipeline.apply_storyboard(document, cached_storyboard, cached=True)

            try:
                jobs.start(document)
            except Exception as error:
                print("[AREEL] auto-render failed:", error)

            print(
                f"[AREEL] {len(document['reels'])} reels from cached storyboard"
            )
            flash(
                f"{len(document['reels'])} learning reels ready from cache. "
                "Rendering now."
            )

            return redirect(url_for("watch", document_id=document["id"]))

        # Study While You Wait: save the shell and return immediately. The
        # storyboard builds in the background and rendering starts by itself.
        document = study.start_build(
            pages, unreadable_pages, original_filename, pdf_hash
        )

        print(
            f"[AREEL] Storyboard building in background for {document['id']}"
        )
        flash(
            "Your PDF is read. Building concept reels in the background — "
            "this page updates automatically, and videos start rendering as soon as they appear."
        )

        return redirect(url_for("watch", document_id=document["id"]))

    except Exception as error:

        print("[UPLOAD ERROR]", error)

        flash(
            f"PDF processing failed: {error}"
        )

        return redirect(url_for("index"))


@app.route("/watch/<document_id>")
def watch(document_id):

    document = store.get_document(document_id)

    if not document:

        flash("Document not found. Please upload it again.")

        return redirect(url_for("index"))

    try:
        quick_progress = quick_check.progress_for(document)
    except Exception as error:
        print("[AREEL] Quick Check progress check failed:", error)
        quick_progress = quick_check.read_progress(document, {})

    try:
        learning = lesson.build(document)
    except Exception as error:
        print("[AREEL] Lesson flow could not be built:", error)
        learning = {"concepts": [], "next": 0, "stages": list(lesson.STAGES)}

    return render_template(
        "feed.html",
        document=pipeline.document_view(document),
        job=jobs.latest(document_id),
        quick_ready=quick_check.can_generate(document),
        quick_progress=quick_progress,
        learning=learning,
        messages=get_flashed_messages()
    )


@app.route("/dashboard/<document_id>")
def dashboard(document_id):
    """Legacy deep-dive view, kept for documents built by the legacy pipeline."""

    document = store.get_document(document_id) or DOCUMENTS.get(document_id)

    if not document:

        flash("Document not found. Please upload it again.")

        return redirect(url_for("index"))

    if "coverage_items" not in document:

        return redirect(url_for("watch", document_id=document["id"]))

    return render_template(
        "dashboard.html",
        document=document
    )


# ==================================================
# RENDER API
# ==================================================

@app.post("/render/<document_id>")
def render_document(document_id):

    document = store.get_document(document_id)

    if not document:

        return jsonify({"error": "document not found"}), 404

    index = request.args.get("index", type=int)

    indices = [index] if index is not None else None

    try:

        job = jobs.start(document, indices)

    except Exception as error:

        return jsonify({"error": str(error)}), 500

    if job is None:

        return jsonify({"error": "nothing to render"}), 400

    return jsonify(job)


@app.get("/render/<document_id>/status")
def render_status(document_id):

    job = jobs.latest(document_id)

    if not job:

        return jsonify({"status": "idle", "percent": 0})

    return jsonify(job)


@app.get("/document/<document_id>/status")
def document_status(document_id):
    """Lightweight status used by Study While You Wait polling."""

    document = store.get_document(document_id)

    if not document:
        return jsonify({"error": "document not found"}), 404

    reels = document.get("reels") or []

    return jsonify(
        {
            "id": document_id,
            "stage": pipeline.document_stage(document),
            "status_error": document.get("status_error"),
            "reels": len(reels),
            "ready_count": sum(
                1 for reel in reels if store.media_ready(document_id, reel)
            ),
            "building": study.is_building(document_id),
            "job": jobs.latest(document_id),
        }
    )


# ==================================================
# QUICK CHECK
# ==================================================

@app.get("/quick-check/<document_id>")
def quick_check_page(document_id):
    document = store.get_document(document_id)

    if not document:
        flash("Document not found. Please upload it again.")
        return redirect(url_for("index"))

    if not quick_check.can_generate(document):
        flash("Quick Check needs readable PDF text. Upload a text-based PDF to use it.")
        return redirect(url_for("watch", document_id=document_id))

    cached = None
    try:
        cached = quick_check.read_cache(document)
    except Exception as error:
        print("[AREEL] Quick Check cache check failed:", error)

    return render_template(
        "quick_check.html",
        document=pipeline.document_view(document),
        cached=cached,
        progress=quick_check.read_progress(document, cached or {}),
        source_kind=(cached or {}).get("source_kind") or quick_check.source_kind(document),
        messages=get_flashed_messages()
    )


@app.post("/quick-check/<document_id>")
def quick_check_generate(document_id):
    document = store.get_document(document_id)

    if not document:
        return jsonify({"error": "document not found"}), 404

    if not quick_check.can_generate(document):
        return jsonify({"error": "readable PDF text is not available yet"}), 409

    count = request.args.get("count", type=int) or quick_check.DEFAULT_COUNT

    try:
        payload = quick_check.get_or_build(document, count=count)
    except quick_check.QuickCheckError as error:
        return jsonify({"error": str(error)}), 422
    except Exception as error:
        print("[AREEL] Quick Check generation failed:", error)
        return jsonify({"error": "Quick Check could not be generated right now."}), 502

    payload = dict(payload)
    payload["progress"] = quick_check.read_progress(document, payload)
    return jsonify(payload)


@app.post("/quick-check/<document_id>/answer")
def quick_check_answer(document_id):
    document = store.get_document(document_id)

    if not document:
        return jsonify({"error": "document not found"}), 404

    data = request.get_json(silent=True) or {}
    question_id = data.get("question_id")
    correct = data.get("correct")

    if not isinstance(question_id, str) or not question_id or not isinstance(correct, bool):
        return jsonify({"error": "question_id and correct are required"}), 400

    try:
        cached = quick_check.read_cache(document)
    except Exception as error:
        print("[AREEL] Quick Check cache check failed:", error)
        cached = None

    if not cached:
        return jsonify({"error": "start the Quick Check first"}), 409

    try:
        result = quick_check.record_answer(document, cached, question_id, correct)
    except quick_check.QuickCheckError as error:
        return jsonify({"error": str(error)}), 422
    except Exception as error:
        print("[AREEL] Quick Check answer failed:", error)
        return jsonify({"error": "the answer could not be saved"}), 500

    return jsonify(result)


# ==================================================
# MEDIA
# ==================================================

MEDIA_PATTERN = re.compile(r"^[a-f0-9]{16}\.(mp4|jpg)$")
ID_PATTERN = re.compile(r"^[a-f0-9]{16}$")


@app.get("/media/<document_id>/<path:filename>")
def media_file(document_id, filename):

    if not ID_PATTERN.match(document_id) or not MEDIA_PATTERN.match(filename):

        abort(404)

    path = os.path.join(store.media_dir(document_id), filename)

    if not os.path.exists(path):

        abort(404)

    response = send_file(
        path,
        conditional=True,
        max_age=86400
    )

    response.headers["Accept-Ranges"] = "bytes"

    return response


# ==================================================
# FILE SIZE ERROR
# ==================================================

@app.errorhandler(413)
def file_too_large(error):

    flash(
        "The PDF is too large. Maximum upload size is 15 MB."
    )

    return redirect(url_for("index"))


# ==================================================
# START APPLICATION
# ==================================================

if __name__ == "__main__":

    # Resume anything that was mid-flight when the server last stopped.
    study.recover()

    print("\nAREEL is starting on http://127.0.0.1:5000")

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False,
        threaded=True
    )
