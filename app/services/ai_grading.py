"""AI-assisted essay grading (Admin Grading Queue "AI Grade" button).

Calls Gemini to score a student's free-text ("essay") answer against the
question (and its stored reference answer, if any) at an admin-chosen
leniency level, and to explain why it landed on that score. Purely
advisory: nothing here writes to the database. The caller (see
POST /admin/attempts/{id}/grade/ai in app/routers/admin.py) hands the
suggestions back to the admin UI, which pre-fills the points/feedback
fields for review -- saving still goes through the existing
POST /admin/attempts/{id}/grade route, exactly like a fully-manual grade.

Same google-genai calling pattern as app/services/ai_question_generator.py
(structured-output mode with a Pydantic response_schema, plus a
strip-fences-then-find-brackets fallback for SDK/model combinations that
don't honor response_schema).
"""
import json
import logging
import os
import re
from typing import Dict, List

from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

logger = logging.getLogger(__name__)

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

# Instruction text injected into the prompt per leniency level -- the three
# options the admin picks between in the Grading Queue UI.
LENIENCY_INSTRUCTIONS = {
    "liberal": (
        "Grade LIBERALLY / leniently. Give generous credit to any answer "
        "that shows genuine understanding of the core idea, even if it is "
        "incomplete, loosely worded, missing minor details, or phrased "
        "differently from the model answer. Only award 0 for answers that "
        "are blank, entirely off-topic, or entirely wrong."
    ),
    "strict": (
        "Grade with NORMAL/STRICT rigor -- the default for exam-style "
        "grading. Award full points only for answers that are accurate "
        "and reasonably complete. Deduct proportionally for missing key "
        "points, factual errors, or vague/incomplete explanations."
    ),
    "hard": (
        "Grade VERY STRICTLY / harshly. Only award points close to the "
        "maximum for an answer that is thorough, precise, and covers "
        "every key point in the model answer with correct terminology. "
        "Deduct heavily for any omission, imprecision, vagueness, or "
        "loosely-worded reasoning -- when in doubt, score lower rather "
        "than higher."
    ),
}


class _RawGrade(BaseModel):
    question_id: int
    points: float = 0
    reasoning: str = ""


def _build_prompt(items: List[Dict], leniency: str) -> str:
    instruction = LENIENCY_INSTRUCTIONS.get(leniency, LENIENCY_INSTRUCTIONS["strict"])
    blocks = []
    for item in items:
        blocks.append(
            f"""Question ID: {item['question_id']}
Question: {item['question_text']}
Model / reference answer: {item.get('model_answer') or '(none provided -- use your own subject expertise)'}
Maximum points for this question: {item['max_points']}
Student's answer: {item['student_answer']}"""
        )
    joined = "\n---\n".join(blocks)
    return f"""
You are an experienced exam grader scoring free-response ("essay") answers.

Grading strictness for this pass: {instruction}

For EACH question below, decide how many points (out of that question's
maximum) the student's answer deserves, and give a short (1-3 sentence)
reason a student could read as feedback -- specific to what they got right
or missed, not generic filler.

{joined}

Return a JSON array with one object per question above, in this exact shape:
{{"question_id": <int>, "points": <number, 0 to that question's maximum>, "reasoning": "<short explanation>"}}

Rules:
- points must never exceed that question's maximum, and never go below 0.
- Base every score only on the student's answer, the question, and the
  model answer -- do not invent facts not evidenced in the student's text.
- Return exactly one object per question above, no extras, no markdown
  fences, no commentary outside the JSON array.
"""


def _call_gemini_sync(prompt: str) -> List[_RawGrade]:
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError(
            "AI grading requires the 'google-genai' package -- run "
            "`pip install google-genai` (or add it to requirements.txt and "
            "reinstall) and restart the server"
        ) from exc

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set on the server")

    client = genai.Client(api_key=api_key, http_options={"timeout": 120000})

    try:
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=list[_RawGrade],
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
    except Exception as exc:  # network error, bad model name, quota, etc.
        logger.exception("Gemini AI-grading call failed")
        raise RuntimeError(f"AI grading request failed: {exc}") from exc

    parsed = getattr(response, "parsed", None)
    if parsed:
        return list(parsed)

    # Fallback for SDK/model combinations that still return plain text even
    # when a response_schema was requested.
    raw_text = (getattr(response, "text", None) or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", raw_text, flags=re.MULTILINE)
    cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE).strip()
    start, end = cleaned.find("["), cleaned.rfind("]")
    if start != -1 and end != -1:
        cleaned = cleaned[start : end + 1]
    if not cleaned:
        raise RuntimeError("Gemini returned an empty response")
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Gemini did not return valid JSON: {exc}") from exc
    return [_RawGrade.model_validate(item) for item in data]


async def grade_essay_answers_with_ai(items: List[Dict], leniency: str) -> List[Dict]:
    """items: [{question_id, question_text, model_answer, student_answer, max_points}, ...]

    Returns [{question_id, points, reasoning}, ...] -- one per input item
    that Gemini actually returned a usable score for. points is clamped
    into [0, max_points] regardless of what Gemini says, so a model slip
    can never suggest an out-of-range score. Any question_id Gemini omits
    from its response is simply left out of the result -- the admin still
    sees that question in the grading form, just without a suggestion, and
    can grade it manually.

    Raises RuntimeError only for total failure (missing package/key,
    network error, or completely unparsable output) -- the caller (see
    app/routers/admin.py) turns that into a 502.
    """
    prompt = _build_prompt(items, leniency)
    raw_grades = await run_in_threadpool(_call_gemini_sync, prompt)

    max_by_id = {item["question_id"]: item["max_points"] for item in items}
    out: List[Dict] = []
    for g in raw_grades:
        if g.question_id not in max_by_id:
            continue
        capped = max(0.0, min(float(g.points), float(max_by_id[g.question_id])))
        out.append({
            "question_id": g.question_id,
            "points": round(capped, 2),
            "reasoning": g.reasoning.strip() or "No specific reasoning given.",
        })
    return out
