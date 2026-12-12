from dotenv import load_dotenv
load_dotenv()

from ai_service import generate_reels

sample_text = """
Sedimentation is the process by which suspended solid particles
settle down from a liquid due to gravity.

For example, mud settles at the bottom of muddy water
when left undisturbed.
"""

print("Testing AREEL reel generation...")

result = generate_reels(sample_text, [1])

print("\n--- GENERATED REELS ---")

for reel in result["reels"]:
    print(reel)