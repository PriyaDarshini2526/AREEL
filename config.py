"""Central configuration for AREEL.

Everything that affects the look or cost of a generated reel lives here so a
single value can be changed in one place. ``STYLE_VERSION`` is part of every
render cache key: bump it and existing MP4s are considered stale.
"""

import os

ROOT = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- directories
DATA_DIR = os.path.join(ROOT, "data")
DOCUMENT_DIR = os.path.join(DATA_DIR, "documents")
STORYBOARD_CACHE = os.path.join(DATA_DIR, "storyboards")
MEDIA_DIR = os.path.join(ROOT, "media")
UPLOAD_DIR = os.path.join(ROOT, "uploads")
TEMP_DIR = os.path.join(DATA_DIR, "tmp")
JOBS_DIR = os.path.join(DATA_DIR, "jobs")
PENDING_DIR = os.path.join(DATA_DIR, "pending")
PAGES_DIR = os.path.join(DATA_DIR, "pages")
QUIZ_DIR = os.path.join(DATA_DIR, "quiz")
PROGRESS_DIR = os.path.join(DATA_DIR, "progress")
# Meme reward cards are kept apart from quiz progress so a card is written once
# and reused, never regenerated on refresh.
REWARD_DIR = os.path.join(DATA_DIR, "rewards")

for _path in (
    DATA_DIR, DOCUMENT_DIR, STORYBOARD_CACHE, MEDIA_DIR,
    UPLOAD_DIR, TEMP_DIR, JOBS_DIR, PENDING_DIR, PAGES_DIR, QUIZ_DIR,
    PROGRESS_DIR, REWARD_DIR,
):
    os.makedirs(_path, exist_ok=True)

# ------------------------------------------------------------------- pipeline
# The original exhaustive two-pass pipeline is kept and selectable with
# AREEL_PIPELINE=legacy. The default is the video-first pipeline.
PIPELINE = os.getenv("AREEL_PIPELINE", "video").strip().lower()
LEGACY_PIPELINE = PIPELINE == "legacy"

# Pages of PDF text sent to one storyboard request. Bigger chunks mean fewer
# API calls but risk truncated JSON; 5 pages is the tested sweet spot.
PAGES_PER_AI_CALL = int(os.getenv("AREEL_PAGES_PER_CALL", "5"))
CONCEPTS_PER_AI_CALL = int(os.getenv("AREEL_CONCEPTS_PER_CALL", "4"))
STORYBOARD_MAX_TOKENS = int(os.getenv("AREEL_STORYBOARD_TOKENS", "4200"))
AI_TIMEOUT_RETRIES = 1

# A single PDF page can hold thousands of words. Rather than truncate it, the
# page is split into segments at line boundaries and every segment is sent in
# its own call, so trailing text is never silently lost. 4000 characters is
# above the largest page measured in this project's own uploads (3132), so a
# normal textbook page stays whole and the call count does not grow; only a
# pathologically long page is split.
PAGE_SEGMENT_CHARS = int(os.getenv("AREEL_PAGE_SEGMENT_CHARS", "4000"))
CALL_CHAR_BUDGET = int(os.getenv("AREEL_CALL_CHAR_BUDGET", "12000"))
# Characters of source text that one requested reel is expected to cover.
CHARS_PER_CONCEPT = int(os.getenv("AREEL_CHARS_PER_CONCEPT", "1500"))

# ---------------------------------------------------------------------- video
VIDEO_W = 1080
VIDEO_H = 1920
FPS = int(os.getenv("AREEL_FPS", "30"))
CRF = int(os.getenv("AREEL_CRF", "23"))
PRESET = os.getenv("AREEL_PRESET", "veryfast")

# Two independent versions, on purpose:
#   STORYBOARD_VERSION - bump when the *educational* logic changes (prompts,
#                        chunking, normalization). Invalidates storyboard cache.
#   STYLE_VERSION      - bump when the *look* of the video changes (palette,
#                        typography, pacing). Invalidates rendered MP4s only.
# Changing how content is generated must never force a re-encode of videos that
# are already correct, and a new video style must never re-buy a storyboard.
STORYBOARD_VERSION = "areel-story-3"
STYLE_VERSION = "areel-video-5"  # bumped for the pastel Candy video theme

# Scene pacing (seconds).
SCENE_MIN = 2.6
SCENE_PAD = 0.55          # silence after the narration of a beat
SCENE_LEAD = 0.18         # silence before the narration starts
TRANSITION = 0.42         # crossfade between beats
ELEMENT_STAGGER = 0.13    # delay between consecutive visual elements
ELEMENT_ENTER = 0.46      # entrance animation length

MAX_BEATS = 8
MIN_BEATS = 4

# ----------------------------------------------------------------------- voice
TTS_VOICE = os.getenv("AREEL_VOICE", "en-US-AriaNeural")
TTS_RATE = os.getenv("AREEL_VOICE_RATE", "+10%")
TTS_SAMPLE_RATE = 24000
TTS_ENABLED = os.getenv("AREEL_TTS", "1") != "0"

# ----------------------------------------------------------------------- cache
# Storyboard cache is keyed by PDF content hash; media cache by reel hash.
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
ALLOWED_EXTENSIONS = {"pdf"}

# Study While You Wait: resume in-flight work after a restart. Storyboards are
# always resumed; renders are only resumed if one had actually started before
# the server stopped (so simply opening the app never kicks off heavy work).
AUTO_RESUME_RENDERS = os.getenv("AREEL_AUTO_RESUME", "1") != "0"

# Branding shown in every frame.
BRAND = "areel."
TAGLINE = "YOUR PDF. REIMAGINED."
