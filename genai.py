import json
import os
import re
from dotenv import load_dotenv
from google import genai

load_dotenv()

client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY"),
    http_options={"timeout": 120000}
)

subject = "Python"
difficulty = "hard"
question_count = 12

question_types = [
    "multiple_choice",
    "multiple_select",
    "true_false",
    "matching",
    "short_answer",
    "essay"
]

instruction = f"""
You are a senior developer, technical mentor, and professional question-bank creator.

Generate {question_count} high-quality questions for the subject:
{subject}

Difficulty level:
{difficulty}

QUESTION TYPES TO GENERATE:
{question_types}

IMPORTANT:
- Generate questions ONLY from the question types provided above.
- Do not generate any question type that is not in the provided list.
- Distribute the questions as evenly as possible among the requested types.
- Do not generate duplicate or very similar questions.
- Questions must be technically accurate, clear, and unambiguous.

QUESTION TYPE RULES:
1. multiple_choice: Exactly 4 options. Exactly ONE correct answer. Populate option_a, option_b, option_c, option_d.
2. multiple_select: Exactly 4 options. TWO or more options can be correct. correct_answer must contain ALL correct options.
3. true_false: correct_answer must be "True" or "False". Options must be null.
4. matching: Create multiple matching pairs under match_pairs (array of objects with "left" and "right"). Options must be null.
5. short_answer: Single word or short phrase. Options must be null.
6. essay: Detailed open-ended model answer. Options must be null.

OUTPUT:
Return ONLY the raw JSON array without markdown code blocks, text explanations, or thinking blocks.
"""

print("Generating question bank...", flush=True)

response = client.interactions.create(
    model="gemini-3.6-flash",
    input=instruction,
    stream=True
)

collected_text = []

for event in response:
    # 1. Filter out thinking/signature events: only accept content delta chunks
    event_type = getattr(event, "type", None)
    if event_type and event_type not in ("content.delta", "message.delta"):
        continue

    # 2. Extract actual content text
    delta = getattr(event, "delta", None)
    text = None
    if isinstance(delta, str):
        text = delta
    elif hasattr(delta, "text"):
        text = delta.text
    elif hasattr(event, "text"):
        text = event.text

    # Skip any event strings that dump raw python reprs like "signature=..."
    if text and not text.startswith("signature="):
        print(text, end="", flush=True)
        collected_text.append(text)

raw_output = "".join(collected_text).strip()

# 3. Strip Markdown code fences if the model generated them
clean_json_str = re.sub(r"^```(?:json)?\s*", "", raw_output, flags=re.MULTILINE)
clean_json_str = re.sub(r"\s*```$", "", clean_json_str, flags=re.MULTILINE).strip()

# 4. Fallback: extract substring between the first '[' and last ']'
start_idx = clean_json_str.find("[")
end_idx = clean_json_str.rfind("]")

if start_idx != -1 and end_idx != -1:
    clean_json_str = clean_json_str[start_idx : end_idx + 1]

try:
    data = json.loads(clean_json_str)
    print(f"\n\n Successfully parsed {len(data)} questions as JSON!")
except json.JSONDecodeError as err:
    print(f"\n\n Failed to parse JSON: {err}")
    print("\n--- RAW BUFFER PREVIEW ---")
    print(clean_json_str[:300])