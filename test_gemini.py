import os
from dotenv import load_dotenv
from google import genai

print("Connecting to Gemini...")

load_dotenv()
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

print("Generating explanation...")

response = client.models.generate_content(
    model="gemini-3.8-flash",
    contents="""
    Explain water treatment to a first-year engineering student.

    Give exactly three sections:
    1. SIMPLE EXPLANATION
    2. EVERYDAY EXAMPLE
    3. MEMORY TIP

    Use simple English. Explain water treatment itself.
    Do not suggest a different topic.
    """,
    config={
    "max_output_tokens": 1500,
    "thinking_config": {
        "thinking_budget": 0
    }
}
)

print(response.text)
print("\n--- RESPONSE DETAILS ---")
print("Finish reason:", response.candidates[0].finish_reason)
print("Usage:", response.usage_metadata)
print("\n--- TEST COMPLETE ---")