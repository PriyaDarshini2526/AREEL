
from ai_service import generate_reels

sample_text = """
Water treatment is the process of removing impurities
from water to make it safe for use.

The main stages include:
1. Screening
2. Coagulation
3. Sedimentation
4. Filtration
5. Disinfection

During sedimentation, heavy particles settle at the
bottom of a tank due to gravity.
"""

print("AREEL is creating your learning reels...")

try:
    result = generate_reels(sample_text, page_number=1)

    for index, reel in enumerate(result["reels"], start=1):
        print(f"\n--- REEL {index} ---")
        print("Title:", reel["title"])
        print("Hook:", reel["hook"])
        print("Explanation:", reel["explanation"])
        print("Example:", reel["example"])
        print("Memory tip:", reel["memory_tip"])
        print("Source pages:", reel["source_pages"])

    print("\nAREEL reel generation successful!")

except Exception as error:
    print("Error:", error)
