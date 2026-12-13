"""Quarantined probe.

This ad-hoc Gemini script depends on google-genai, which is not in
requirements.txt, and has nothing to do with the Adaption-based pipeline.
Kept as a tombstone so nobody runs it by accident.
"""

raise SystemExit(
    "test_gemini.py is quarantined: AREEL content generation uses Adaption "
    "(see ai_service.py); for tests use tests/test_offline_units.py."
)
