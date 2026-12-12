
import json
import re
import hashlib
import time

from dotenv import load_dotenv
from adaption import Adaption

load_dotenv()

client = Adaption()
MODEL_NAME = "gemma-4-31b-it"

MAX_TIMEOUT_RETRIES = 2
RETRY_DELAY_SECONDS = 2

# Smaller Pass 2 batches reduce the risk of truncated JSON.
TOPICS_PER_REQUEST = 2
QUESTIONS_PER_REQUEST = 4

PASS1_MAX_TOKENS = 6000
PASS2_MAX_TOKENS = 3000
ACTIVITY_MAX_TOKENS = 2000

ALLOWED_VISUAL_TYPES = {
    "text", "diagram", "formula", "graph", "code",
    "flowchart", "comparison", "illustration",
    "timeline", "process"
}

ALLOWED_ACTIVITY_TYPES = {
    "simulation", "arrange", "matching",
    "diagram", "visual_challenge", "comparison"
}


# ==================================================
# COMMON HELPERS
# ==================================================

def clean_text(value):
    if not isinstance(value, str):
        return ""

    return (
        value.replace("\\rightarrow", "→")
        .replace("\\to", "→")
        .strip()
    )


def normalize_text(value):
    if not isinstance(value, str):
        return ""

    value = value.lower()
    value = re.sub(r"[^a-z0-9]+", " ", value)

    return re.sub(r"\s+", " ", value).strip()


def make_id(prefix, text, pages):
    normalized = normalize_text(text)
    page_string = ",".join(
        map(str, sorted(set(pages)))
    )

    raw = f"{normalized}|{page_string}"

    digest = hashlib.sha256(
        raw.encode("utf-8")
    ).hexdigest()[:12]

    return f"{prefix}_{digest}"


def parse_json(raw_text):
    """
    Parse one JSON object without attempting to repair
    incomplete AI responses.

    A truncated response must be reported, not guessed.
    """

    if not raw_text or not isinstance(raw_text, str):
        raise ValueError("AI returned an empty response.")

    text = raw_text.strip()

    # Remove Markdown code fences.
    text = re.sub(
        r"^\s*```(?:json)?\s*",
        "",
        text,
        flags=re.IGNORECASE
    )

    text = re.sub(
        r"\s*```\s*$",
        "",
        text
    ).strip()

    start = text.find("{")

    if start == -1:
        raise ValueError(
            "AI response does not contain a JSON object."
        )

    decoder = json.JSONDecoder()

    try:
        result, end_position = decoder.raw_decode(
            text[start:]
        )

    except json.JSONDecodeError as error:

        actual_position = start + error.pos

        line = text.count(
            "\n", 0, actual_position
        ) + 1

        last_newline = text.rfind(
            "\n", 0, actual_position
        )

        column = actual_position - last_newline

        ending = text[-250:]

        raise ValueError(
            "AI returned incomplete or invalid JSON. "
            f"Line: {line}, column: {column}. "
            f"Response length: {len(text)} characters. "
            f"Ending: {ending!r}"
        ) from error

    if not isinstance(result, dict):
        raise ValueError(
            "AI response must contain a JSON object."
        )

    remaining = text[start + end_position:].strip()

    if remaining:
        # Ignore harmless trailing Markdown or text,
        # but do not accept a second JSON object.
        if remaining.startswith("{"):
            raise ValueError(
                "AI returned more than one JSON object."
            )

    return result


def is_timeout_error(error):
    name = type(error).__name__.lower()
    message = str(error).lower()

    return (
        "timeout" in name
        or "timed out" in message
        or "timeout" in message
        or "deadline exceeded" in message
    )


def call_ai(prompt, instructions, max_tokens=3000):

    for attempt in range(MAX_TIMEOUT_RETRIES + 1):

        try:
            print(
                f"\nAREEL: Adaption request "
                f"{attempt + 1}/{MAX_TIMEOUT_RETRIES + 1}"
            )

            response = client.responses.create(
                model=MODEL_NAME,
                instructions=instructions,
                input=prompt,
                max_output_tokens=max_tokens
            )

            if hasattr(response, "usage"):
                print(
                    "AREEL AI usage:",
                    response.usage
                )

            return parse_json(
                response.output_text
            )

        except Exception as error:

            # Only retry timeouts.
            # Do not repeat malformed JSON requests automatically,
            # because that can consume additional credits.

            if (
                is_timeout_error(error)
                and attempt < MAX_TIMEOUT_RETRIES
            ):
                delay = RETRY_DELAY_SECONDS * (
                    2 ** attempt
                )

                print(
                    "AREEL WARNING: Timeout. "
                    f"Retrying in {delay} seconds."
                )

                time.sleep(delay)
                continue

            if is_timeout_error(error):
                raise TimeoutError(
                    "Adaption request timed out after "
                    f"{MAX_TIMEOUT_RETRIES + 1} attempts."
                ) from error

            raise


def validate_sections(result, required_sections):

    if not isinstance(result, dict):
        raise ValueError(
            "AI response must be a JSON object."
        )

    for section in required_sections:

        if not isinstance(result.get(section), list):
            raise ValueError(
                f"Missing or invalid section: {section}"
            )

    return result


def clean_string_list(values, limit=30):

    if not isinstance(values, list):
        return []

    cleaned = []

    for value in values[:limit]:

        if isinstance(value, str):
            value = clean_text(value)

            if value:
                cleaned.append(value)

    return cleaned


def add_issue(
    issues,
    stage,
    message,
    pages=None,
    item=None
):

    issues.append({
        "stage": stage,
        "message": str(message),
        "source_pages": pages or [],
        "item": item or ""
    })


def split_into_batches(items, batch_size):

    if batch_size < 1:
        raise ValueError(
            "Batch size must be at least 1."
        )

    return [
        items[index:index + batch_size]
        for index in range(0, len(items), batch_size)
    ]


# ==================================================
# SOURCE PAGE VALIDATION
# ==================================================

def validate_pages(item, valid_pages):

    pages = item.get("source_pages", [])

    if not isinstance(pages, list) or not pages:
        raise ValueError(
            "Content is missing source page references."
        )

    valid = []
    invalid = []

    for page in pages:

        if (
            type(page) is int
            and page in valid_pages
        ):
            valid.append(page)
        else:
            invalid.append(page)

    if invalid:
        raise ValueError(
            f"Invalid source page references: {invalid}"
        )

    if not valid:
        raise ValueError(
            "No valid source pages."
        )

    return sorted(set(valid))


def clean_unclear_content(
    items,
    valid_pages,
    issues
):

    cleaned = []

    for item in items:

        if not isinstance(item, dict):
            continue

        description = clean_text(
            item.get("description", "")
        )

        if not description:
            continue

        try:
            pages = validate_pages(
                item,
                valid_pages
            )

        except ValueError as error:

            add_issue(
                issues,
                "unclear_content",
                error,
                item=description
            )

            continue

        cleaned.append({
            "description": description,
            "source_pages": pages
        })

    return cleaned


# ==================================================
# PASS 1: CURRICULUM EXTRACTION
# ==================================================

def extract_curriculum(page_text, page_numbers):

    page_numbers = sorted(set(page_numbers))
    valid_pages = set(page_numbers)

    issues = []

    prompt = f"""
You are AREEL's academic curriculum extraction engine.

THIS IS PASS 1. DO NOT GENERATE REELS.

Inspect EVERY supplied PDF page and create a detailed
learning inventory.

CONTENT COVERAGE IS THE HIGHEST PRIORITY.

Extract:
- Main topics and subtopics.
- Individual concepts and definitions.
- Principles, laws and terminology.
- Formulas, equations and derivations.
- Chemical reactions and formulae.
- Processes, mechanisms and sequences.
- Classifications, types and comparisons.
- Advantages and disadvantages.
- Applications and examples.
- Conditions, assumptions and exceptions.
- Diagrams and labelled components.
- Meaningful information from tables.
- Actual exam questions.

RULES:
- Do not extract headings alone.
- Include important details under each concept.
- Keep unrelated concepts separate.
- Preserve technical terminology and equations.
- Do not invent information.
- Use only supplied PDF content.
- Record exact source page numbers.
- Include all pages when a concept continues across pages.
- Keep exam questions separate.

Each concept needs:
title, parent_topic, type, key_points,
source_pages and exam_relevance.

Return valid JSON only:

{{
  "coverage_items": [
    {{
      "title": "Concept title",
      "parent_topic": "Main topic",
      "type": "definition",
      "key_points": ["Important detail"],
      "source_pages": [1],
      "exam_relevance": "Part A"
    }}
  ],
  "exam_questions": [
    {{
      "question": "Original question",
      "question_type": "Part A",
      "source_pages": [1]
    }}
  ],
  "unclear_content": [
    {{
      "description": "Unclear information",
      "source_pages": [1]
    }}
  ]
}}

VALID SOURCE PAGES:
{json.dumps(page_numbers)}

PDF CONTENT:
{page_text}
"""

    result = call_ai(
        prompt,
        instructions=(
            "You are a meticulous academic extractor. "
            "Preserve useful details and exact source references. "
            "Never invent facts. Return valid JSON only."
        ),
        max_tokens=PASS1_MAX_TOKENS
    )

    validate_sections(
        result,
        [
            "coverage_items",
            "exam_questions",
            "unclear_content"
        ]
    )

    clean_coverage = []
    seen_concepts = set()

    for item in result["coverage_items"]:

        if not isinstance(item, dict):
            continue

        title = clean_text(
            item.get("title", "")
        )

        if not title:
            continue

        try:
            pages = validate_pages(
                item,
                valid_pages
            )

        except ValueError as error:

            add_issue(
                issues,
                "curriculum",
                error,
                item=title
            )

            continue

        key = (
            normalize_text(title),
            tuple(pages)
        )

        if key in seen_concepts:
            continue

        seen_concepts.add(key)

        clean_coverage.append({
            "id": make_id(
                "T",
                title,
                pages
            ),
            "title": title,
            "parent_topic": clean_text(
                item.get("parent_topic", "")
            ),
            "type": clean_text(
                item.get("type", "concept")
            ),
            "key_points": clean_string_list(
                item.get("key_points", []),
                limit=100
            ),
            "source_pages": pages,
            "exam_relevance": clean_text(
                item.get("exam_relevance", "General")
            )
        })

    clean_questions = []
    seen_questions = set()

    for question in result["exam_questions"]:

        if not isinstance(question, dict):
            continue

        question_text = clean_text(
            question.get("question", "")
        )

        if not question_text:
            continue

        try:
            pages = validate_pages(
                question,
                valid_pages
            )

        except ValueError as error:

            add_issue(
                issues,
                "exam_question",
                error,
                item=question_text
            )

            continue

        normalized = normalize_text(
            question_text
        )

        if normalized in seen_questions:
            continue

        seen_questions.add(normalized)

        clean_questions.append({
            "id": make_id(
                "Q",
                question_text,
                pages
            ),
            "question": question_text,
            "question_type": clean_text(
                question.get(
                    "question_type",
                    "Unknown"
                )
            ),
            "source_pages": pages
        })

    clean_unclear = clean_unclear_content(
        result["unclear_content"],
        valid_pages,
        issues
    )

    final_result = {
        "coverage_items": clean_coverage,
        "exam_questions": clean_questions,
        "unclear_content": clean_unclear,
        "validation_issues": issues
    }

    print("\n========== AREEL PASS 1 ==========")
    print("Concepts:", len(clean_coverage))
    print("Exam questions:", len(clean_questions))
    print("Unclear items:", len(clean_unclear))
    print("Validation issues:", len(issues))
    print("=================================")

    return final_result


# ==================================================
# STRUCTURED VISUAL DATA
# ==================================================

def clean_visual_data(
    value,
    fallback_type="illustration"
):

    if not isinstance(value, dict):
        value = {}

    kind = clean_text(
        value.get("kind", fallback_type)
    ).lower()

    if kind not in ALLOWED_VISUAL_TYPES:
        kind = "illustration"

    result = {
        "kind": kind,
        "title": clean_text(
            value.get("title", "")
        ),
        "items": [],
        "nodes": [],
        "connections": [],
        "steps": [],
        "bullets": clean_string_list(
            value.get("bullets", []),
            20
        ),
        "equation": clean_text(
            value.get("equation", "")
        ),
        "code": clean_text(
            value.get("code", "")
        ),
        "language": clean_text(
            value.get("language", "")
        ),
        "output": clean_text(
            value.get("output", "")
        ),
        "x_label": clean_text(
            value.get("x_label", "")
        ),
        "y_label": clean_text(
            value.get("y_label", "")
        ),
        "points": []
    }

    # ITEMS

    items = value.get("items", [])

    if isinstance(items, list):

        for item in items[:8]:

            if not isinstance(item, dict):
                continue

            cleaned = {
                "label": clean_text(
                    item.get("label", "")
                ),
                "heading": clean_text(
                    item.get("heading", "")
                ),
                "detail": clean_text(
                    item.get("detail", "")
                ),
                "symbol": clean_text(
                    item.get("symbol", "")
                )
            }

            if any(cleaned.values()):
                result["items"].append(cleaned)

    # NODES

    nodes = value.get("nodes", [])

    if isinstance(nodes, list):

        seen_node_ids = set()

        for node in nodes[:12]:

            if not isinstance(node, dict):
                continue

            node_id = clean_text(
                node.get("id", "")
            )

            label = clean_text(
                node.get("label", "")
            )

            if not node_id or not label:
                continue

            if node_id in seen_node_ids:
                continue

            seen_node_ids.add(node_id)

            result["nodes"].append({
                "id": node_id,
                "label": label,
                "detail": clean_text(
                    node.get("detail", "")
                )
            })

    # CONNECTIONS

    valid_node_ids = {
        node["id"]
        for node in result["nodes"]
    }

    connections = value.get(
        "connections",
        []
    )

    if isinstance(connections, list):

        seen_connections = set()

        for connection in connections[:16]:

            if not isinstance(connection, dict):
                continue

            source = clean_text(
                connection.get("from", "")
            )

            target = clean_text(
                connection.get("to", "")
            )

            if (
                source not in valid_node_ids
                or target not in valid_node_ids
            ):
                continue

            key = (source, target)

            if key in seen_connections:
                continue

            seen_connections.add(key)

            result["connections"].append({
                "from": source,
                "to": target,
                "label": clean_text(
                    connection.get("label", "")
                )
            })

    # STEPS

    steps = value.get("steps", [])

    if isinstance(steps, list):

        for step in steps[:10]:

            if isinstance(step, str):

                title = clean_text(step)

                if title:
                    result["steps"].append({
                        "title": title,
                        "detail": ""
                    })

            elif isinstance(step, dict):

                title = clean_text(
                    step.get("title", "")
                )

                detail = clean_text(
                    step.get("detail", "")
                )

                if title or detail:
                    result["steps"].append({
                        "title": title,
                        "detail": detail
                    })

    # GRAPH POINTS

    points = value.get("points", [])

    if isinstance(points, list):

        for point in points[:20]:

            if not isinstance(point, dict):
                continue

            try:
                x = float(point.get("x"))
                y = float(point.get("y"))

            except (TypeError, ValueError):
                continue

            result["points"].append({
                "x": x,
                "y": y,
                "label": clean_text(
                    point.get("label", "")
                )
            })

    return result


def has_visual_content(data):

    if not isinstance(data, dict):
        return False

    return any([
        data.get("items"),
        data.get("nodes"),
        data.get("steps"),
        data.get("bullets"),
        data.get("equation"),
        data.get("code"),
        data.get("points")
    ])


# ==================================================
# PASS 2: ONE SMALL CONCEPT BATCH
# ==================================================

def generate_reel_batch(
    page_text,
    topics,
    page_numbers
):

    valid_pages = set(page_numbers)

    topic_ids = {
        item["id"]
        for item in topics
    }

    topic_pages = {
        item["id"]: set(item["source_pages"])
        for item in topics
    }

    prompt = f"""
You are AREEL's academic reel-generation engine.

Generate reels for ALL concepts in this small batch.

Do not skip a supplied concept.
Use the exact topic IDs.
Use only the supplied PDF as the factual source.
Do not invent equations, examples or facts.

Each concept must have a reel with:
- An interesting hook.
- A complete beginner-friendly explanation.
- A relevant example.
- A memory tip.
- 2 to 4 meaningful scenes.
- Exact source page references.

Each scene needs:
visual_type, visual_description, visual_data,
animation, caption and narration.

Allowed visual types:
text, diagram, formula, graph, code, flowchart,
comparison, illustration, timeline, process.

Use subject-appropriate visuals.

The visual_data object must use this structure:

{{
  "kind": "diagram",
  "title": "Visual title",
  "items": [],
  "nodes": [],
  "connections": [],
  "steps": [],
  "bullets": [],
  "equation": "",
  "code": "",
  "language": "",
  "output": "",
  "x_label": "",
  "y_label": "",
  "points": []
}}

Use items for comparison cards.
Use nodes and connections for diagrams.
Use steps for processes.
Use equation for mathematics.
Use code for programming.
Use points only when actual graph values are available.

Return JSON only:

{{
  "reels": [
    {{
      "topic_id": "EXACT_TOPIC_ID",
      "title": "Concept title",
      "hook": "Interesting hook",
      "explanation": "Complete explanation",
      "example": "Relevant example",
      "memory_tip": "Memory tip",
      "visual_type": "diagram",
      "duration_seconds": 45,
      "source_pages": [1],
      "scenes": [
        {{
          "scene_number": 1,
          "visual_type": "diagram",
          "visual_description": "What the student sees",
          "visual_data": {{
            "kind": "diagram",
            "title": "Diagram title",
            "items": [],
            "nodes": [],
            "connections": [],
            "steps": [],
            "bullets": [],
            "equation": "",
            "code": "",
            "language": "",
            "output": "",
            "x_label": "",
            "y_label": "",
            "points": []
          }},
          "animation": "Animation instruction",
          "caption": "Short caption",
          "narration": "Spoken explanation"
        }}
      ]
    }}
  ]
}}

CONCEPTS:
{json.dumps(topics, ensure_ascii=False)}

VALID TOPIC IDS:
{json.dumps(sorted(topic_ids))}

VALID SOURCE PAGES:
{json.dumps(sorted(valid_pages))}

ORIGINAL PDF CONTENT:
{page_text}
"""

    result = call_ai(
        prompt,
        instructions=(
            "You are a careful academic educator and "
            "visual designer. Generate accurate concept-specific "
            "reels. Return valid JSON only."
        ),
        max_tokens=PASS2_MAX_TOKENS
    )

    validate_sections(result, ["reels"])

    clean_reels = []
    issues = []
    seen_reels = set()

    for reel in result["reels"]:

        if not isinstance(reel, dict):
            continue

        topic_id = str(
            reel.get("topic_id", "")
        )

        if topic_id not in topic_ids:

            add_issue(
                issues,
                "reel",
                "Unknown topic ID.",
                item=topic_id
            )

            continue

        title = clean_text(
            reel.get("title", "")
        )

        explanation = clean_text(
            reel.get("explanation", "")
        )

        if not title or not explanation:

            add_issue(
                issues,
                "reel",
                "Missing title or explanation.",
                item=topic_id
            )

            continue

        try:
            pages = validate_pages(
                reel,
                valid_pages
            )

        except ValueError as error:

            add_issue(
                issues,
                "reel",
                error,
                item=title
            )

            continue

        if not set(pages).issubset(
            topic_pages[topic_id]
        ):

            add_issue(
                issues,
                "reel",
                "Reel pages do not belong to its topic.",
                pages,
                title
            )

            continue

        duplicate_key = (
            topic_id,
            normalize_text(title)
        )

        if duplicate_key in seen_reels:
            continue

        scenes = reel.get("scenes", [])

        if not isinstance(scenes, list) or not scenes:

            add_issue(
                issues,
                "reel",
                "Reel has no scenes.",
                pages,
                title
            )

            continue

        clean_scenes = []

        for scene in scenes[:4]:

            if not isinstance(scene, dict):
                continue

            visual_type = clean_text(
                scene.get(
                    "visual_type",
                    "illustration"
                )
            ).lower()

            if visual_type not in ALLOWED_VISUAL_TYPES:
                visual_type = "illustration"

            visual_data = clean_visual_data(
                scene.get("visual_data"),
                visual_type
            )

            if not has_visual_content(visual_data):

                add_issue(
                    issues,
                    "scene",
                    "Scene has no structured visual content.",
                    pages,
                    title
                )

            clean_scenes.append({
                "scene_number": len(clean_scenes) + 1,
                "visual_type": visual_type,
                "visual_description": clean_text(
                    scene.get(
                        "visual_description",
                        ""
                    )
                ),
                "visual_data": visual_data,
                "animation": clean_text(
                    scene.get("animation", "")
                ),
                "caption": clean_text(
                    scene.get("caption", "")
                ),
                "narration": clean_text(
                    scene.get("narration", "")
                )
            })

        if not clean_scenes:

            add_issue(
                issues,
                "reel",
                "No usable scenes after validation.",
                pages,
                title
            )

            continue

        duration = reel.get(
            "duration_seconds",
            45
        )

        if (
            type(duration) is not int
            or duration < 10
            or duration > 180
        ):
            duration = 45

        seen_reels.add(duplicate_key)

        clean_reels.append({
            "topic_id": topic_id,
            "title": title,
            "hook": clean_text(
                reel.get("hook", "")
            ),
            "explanation": explanation,
            "example": clean_text(
                reel.get("example", "")
            ),
            "memory_tip": clean_text(
                reel.get("memory_tip", "")
            ),
            "visual_type": clean_text(
                reel.get("visual_type", "illustration")
            ),
            "duration_seconds": duration,
            "source_pages": pages,
            "scenes": clean_scenes
        })

    return clean_reels, issues


# ==================================================
# EXAM ACTIVITIES: SMALL BATCHES
# ==================================================

def generate_activity_batch(
    questions,
    page_numbers
):

    valid_pages = set(page_numbers)

    prompt = f"""
You are AREEL's interactive academic activity engine.

Create one useful activity for every supplied exam question.

Use only the question and source context.
Do not invent unsupported facts.

Allowed activity types:
simulation, arrange, matching, diagram,
visual_challenge, comparison.

Return valid JSON only:

{{
  "question_activities": [
    {{
      "question_id": "EXACT_QUESTION_ID",
      "activity": {{
        "activity_title": "Activity title",
        "activity_type": "matching",
        "instructions": "Instructions",
        "interaction_items": [
          {{
            "left": "Concept",
            "right": "Meaning"
          }}
        ],
        "correct_answer": ["Concept → Meaning"],
        "explanation": "Answer explanation",
        "success_message": "Well done!"
      }}
    }}
  ]
}}

Rules:
- Use exact question IDs.
- Include every supplied question if possible.
- Use at least two interaction items.
- Keep activities relevant to the actual question.
- Use exact source page references in your reasoning.
- Return JSON only.

QUESTIONS:
{json.dumps(questions, ensure_ascii=False)}

VALID SOURCE PAGES:
{json.dumps(sorted(valid_pages))}
"""

    result = call_ai(
        prompt,
        instructions=(
            "Create accurate and useful academic "
            "activities. Preserve exact question IDs. "
            "Return valid JSON only."
        ),
        max_tokens=ACTIVITY_MAX_TOKENS
    )

    validate_sections(
        result,
        ["question_activities"]
    )

    valid_question_ids = {
        question["id"]
        for question in questions
    }

    clean_activities = []
    issues = []
    seen_questions = set()

    for item in result["question_activities"]:

        if not isinstance(item, dict):
            continue

        question_id = str(
            item.get("question_id", "")
        )

        if question_id not in valid_question_ids:
            continue

        if question_id in seen_questions:
            continue

        activity = item.get("activity")

        if not isinstance(activity, dict):
            continue

        activity_type = clean_text(
            activity.get("activity_type", "")
        ).lower()

        if activity_type not in ALLOWED_ACTIVITY_TYPES:

            add_issue(
                issues,
                "activity",
                "Unsupported activity type.",
                item=question_id
            )

            continue

        interaction_items = activity.get(
            "interaction_items",
            []
        )

        if not isinstance(interaction_items, list):
            continue

        clean_interactions = []

        for interaction in interaction_items[:20]:

            if not isinstance(interaction, dict):
                continue

            cleaned = {
                "left": clean_text(
                    interaction.get("left", "")
                ),
                "right": clean_text(
                    interaction.get("right", "")
                )
            }

            if cleaned["left"] and cleaned["right"]:
                clean_interactions.append(cleaned)

        if len(clean_interactions) < 2:

            add_issue(
                issues,
                "activity",
                "Activity has fewer than two usable items.",
                item=question_id
            )

            continue

        correct_answer = clean_string_list(
            activity.get("correct_answer", []),
            limit=20
        )

        clean_activities.append({
            "question_id": question_id,
            "activity": {
                "activity_title": clean_text(
                    activity.get("activity_title", "")
                ),
                "activity_type": activity_type,
                "instructions": clean_text(
                    activity.get("instructions", "")
                ),
                "interaction_items": clean_interactions,
                "correct_answer": correct_answer,
                "explanation": clean_text(
                    activity.get("explanation", "")
                ),
                "success_message": clean_text(
                    activity.get(
                        "success_message",
                        "Well done!"
                    )
                )
            }
        })

        seen_questions.add(question_id)

    return clean_activities, issues


# ==================================================
# PASS 2: COMPLETE LEARNING CONTENT
# ==================================================

def generate_learning_content(
    page_text,
    curriculum,
    page_numbers
):

    page_numbers = sorted(set(page_numbers))
    coverage_items = curriculum.get(
        "coverage_items",
        []
    )

    exam_questions = curriculum.get(
        "exam_questions",
        []
    )

    issues = []

    all_reels = []
    all_activities = []
    all_unclear = []

    # ----------------------------------------------
    # GENERATE REELS IN SMALL CONCEPT BATCHES
    # ----------------------------------------------

    topic_batches = split_into_batches(
        coverage_items,
        TOPICS_PER_REQUEST
    )

    for batch_number, topic_batch in enumerate(
        topic_batches,
        start=1
    ):

        batch_ids = [
            item["id"]
            for item in topic_batch
        ]

        print(
            f"\nAREEL: Generating reel batch "
            f"{batch_number}/{len(topic_batches)}"
        )

        print("Concept IDs:", batch_ids)

        try:

            reels, batch_issues = generate_reel_batch(
                page_text,
                topic_batch,
                page_numbers
            )

            all_reels.extend(reels)
            issues.extend(batch_issues)

        except Exception as error:

            add_issue(
                issues,
                "reel_batch",
                error,
                item=", ".join(batch_ids)
            )

            print(
                "AREEL WARNING: Reel batch failed:",
                error
            )

    # ----------------------------------------------
    # GENERATE ACTIVITIES IN SMALL QUESTION BATCHES
    # ----------------------------------------------

    question_batches = split_into_batches(
        exam_questions,
        QUESTIONS_PER_REQUEST
    )

    for batch_number, question_batch in enumerate(
        question_batches,
        start=1
    ):

        question_ids = [
            item["id"]
            for item in question_batch
        ]

        print(
            f"\nAREEL: Generating activity batch "
            f"{batch_number}/{len(question_batches)}"
        )

        try:

            activities, batch_issues = (
                generate_activity_batch(
                    question_batch,
                    page_numbers
                )
            )

            all_activities.extend(activities)
            issues.extend(batch_issues)

        except Exception as error:

            add_issue(
                issues,
                "activity_batch",
                error,
                item=", ".join(question_ids)
            )

            print(
                "AREEL WARNING: Activity batch failed:",
                error
            )

    # ----------------------------------------------
    # FIND MISSING TOPICS AND QUESTIONS
    # ----------------------------------------------

    topic_ids_with_reels = {
        reel["topic_id"]
        for reel in all_reels
    }

    missing_topics = [
        item
        for item in coverage_items
        if item["id"] not in topic_ids_with_reels
    ]

    question_ids_with_activities = {
        item["question_id"]
        for item in all_activities
    }

    missing_questions = [
        item
        for item in exam_questions
        if item["id"] not in question_ids_with_activities
    ]

    print("\n========== AREEL PASS 2 ==========")
    print("Generated reels:", len(all_reels))
    print("Generated activities:", len(all_activities))
    print("Topics without reels:", len(missing_topics))
    print("Questions without activities:", len(missing_questions))
    print("Validation issues:", len(issues))
    print("=================================")

    return {
        "reels": all_reels,
        "question_activities": all_activities,
        "unclear_content": all_unclear,
        "validation_issues": issues,
        "missing_topics": missing_topics,
        "missing_questions": missing_questions
    }


# ==================================================
# COVERAGE VERIFICATION
# ==================================================

def verify_coverage(
    curriculum,
    learning_content
):

    """
    Checks:
    1. Every extracted topic has a reel.
    2. Extracted key-point phrases appear in reel content.

    Phrase matching is approximate. It is not proof
    of complete teaching or student understanding.
    """

    reels = learning_content.get(
        "reels",
        []
    )

    reels_by_topic = {}

    for reel in reels:

        if not isinstance(reel, dict):
            continue

        topic_id = reel.get("topic_id")

        reels_by_topic.setdefault(
            topic_id,
            []
        ).append(reel)

    covered = []
    missing = []
    key_point_reports = []

    for item in curriculum.get(
        "coverage_items",
        []
    ):

        topic_id = item.get("id")

        topic_reels = reels_by_topic.get(
            topic_id,
            []
        )

        if not topic_reels:
            missing.append(item)
            continue

        covered.append(item)

        reel_text_parts = []

        for reel in topic_reels:

            reel_text_parts.extend([
                reel.get("title", ""),
                reel.get("explanation", ""),
                reel.get("example", ""),
                reel.get("memory_tip", "")
            ])

            for scene in reel.get("scenes", []):

                reel_text_parts.append(
                    scene.get("narration", "")
                )

        normalized_reel_text = normalize_text(
            " ".join(reel_text_parts)
        )

        matched = []
        unmatched = []

        for point in item.get(
            "key_points",
            []
        ):

            normalized_point = normalize_text(
                point
            )

            if (
                normalized_point
                and normalized_point in normalized_reel_text
            ):
                matched.append(point)

            else:
                unmatched.append(point)

        key_point_reports.append({
            "topic_id": topic_id,
            "topic_title": item.get(
                "title",
                ""
            ),
            "total_key_points": len(
                item.get("key_points", [])
            ),
            "matched_key_points": matched,
            "unmatched_key_points": unmatched
        })

    total = len(
        curriculum.get("coverage_items", [])
    )

    topic_percentage = (
        round(
            len(covered) / total * 100,
            1
        )
        if total else 0
    )

    total_points = sum(
        report["total_key_points"]
        for report in key_point_reports
    )

    matched_points = sum(
        len(report["matched_key_points"])
        for report in key_point_reports
    )

    key_point_percentage = (
        round(
            matched_points / total_points * 100,
            1
        )
        if total_points else 0
    )

    return {
        "total_topics": total,
        "covered_count": len(covered),
        "missing_count": len(missing),
        "coverage_percentage": topic_percentage,
        "covered_topics": covered,
        "missing_topics": missing,
        "key_point_total": total_points,
        "key_points_matched": matched_points,
        "key_point_coverage_percentage": key_point_percentage,
        "key_point_reports": key_point_reports,
        "verification_note": (
            "Key-point matching is approximate. "
            "A matched phrase does not prove that the "
            "student understands it or that the reel "
            "teaches it completely."
        )
    }


# ==================================================
# COMPATIBILITY FUNCTION
# ==================================================

def generate_reels(
    page_text,
    curriculum,
    page_numbers
):

    """
    Keeps compatibility with app.py files importing
    generate_reels().
    """

    return generate_learning_content(
        page_text,
        curriculum,
        page_numbers
    )
