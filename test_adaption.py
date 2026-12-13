"""Quarantined probe (superseded by tests/test_e2e.py and tests/test_offline_units.py).

This script called generate_reels() with a signature that no longer exists and,
if "fixed" naively, would spend Adaption credits on a hard-coded sample.
Kept as a tombstone so nobody runs it by accident.
"""

raise SystemExit(
    "test_adaption.py is quarantined: use tests/test_e2e.py (one cached call) "
    "or tests/test_offline_units.py (zero API calls) instead."
)
