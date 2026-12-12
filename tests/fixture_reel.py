"""A hand-written reel used to test the renderer with zero API calls.

Mirrors the storyboard schema produced by ``content_ai``.
"""

FIXTURE_REEL = {
    "title": "Sedimentation",
    "topic": "Water Treatment",
    "hook": "Muddy water clears itself - if you wait.",
    "accent": "teal",
    "source_pages": [2, 3],
    "beats": [
        {
            "kind": "hook",
            "heading": "Why does muddy water clear itself?",
            "caption": "Gravity does the work",
            "narration": "Leave a glass of muddy water on the table and come back tomorrow. "
                         "The mud is gone from the top. Why?",
            "visual": {"kind": "hook", "words": ["Muddy", "water", "clears", "itself"]},
        },
        {
            "kind": "definition",
            "heading": "What sedimentation is",
            "caption": "Particles settle under gravity",
            "narration": "Sedimentation is the process where suspended solid particles settle "
                         "down from a liquid because of gravity.",
            "visual": {
                "kind": "definition",
                "term": "Sedimentation",
                "lines": [
                    "Suspended solids fall out of the liquid",
                    "Driven by gravity, not by filters",
                    "Happens after coagulation clumps the particles",
                ],
            },
        },
        {
            "kind": "process",
            "heading": "Where it sits in water treatment",
            "caption": "Stage three of five",
            "narration": "Water treatment runs screening, then coagulation, then sedimentation, "
                         "then filtration and finally disinfection.",
            "visual": {
                "kind": "process",
                "steps": [
                    {"title": "Screening", "detail": "Removes large debris"},
                    {"title": "Coagulation", "detail": "Chemicals clump small particles"},
                    {"title": "Sedimentation", "detail": "Clumps settle as sludge"},
                    {"title": "Filtration", "detail": "Traps remaining fines"},
                ],
            },
        },
        {
            "kind": "formula",
            "heading": "The settling law",
            "caption": "Bigger, denser particles settle faster",
            "narration": "Stokes law tells us settling speed grows with the square of particle "
                         "diameter and with the density difference.",
            "visual": {
                "kind": "formula",
                "equation": "v = (2/9) * (rho_p - rho_f) * g * r^2 / mu",
                "lines": [
                    "r is particle radius - double it, settle four times faster",
                    "mu is viscosity - warmer water settles faster",
                ],
            },
        },
        {
            "kind": "compare",
            "heading": "Sedimentation vs filtration",
            "caption": "Two different jobs",
            "narration": "Sedimentation removes the heavy, settleable solids. Filtration catches "
                         "the fine particles that never settle.",
            "visual": {
                "kind": "compare",
                "left": {"title": "Sedimentation",
                         "items": ["Uses gravity", "Removes settleable solids", "Produces sludge"]},
                "right": {"title": "Filtration",
                          "items": ["Uses a barrier", "Removes fine particles", "Needs backwashing"]},
            },
        },
        {
            "kind": "takeaway",
            "heading": "Remember this",
            "caption": "Gravity is the cheapest filter",
            "narration": "Remember: sedimentation is gravity doing the cleaning, and it always "
                         "comes before filtration.",
            "visual": {
                "kind": "takeaway",
                "items": [
                    "Gravity settles suspended solids",
                    "Coagulation makes particles settle faster",
                    "Sludge must be removed and treated",
                ],
            },
        },
    ],
}
