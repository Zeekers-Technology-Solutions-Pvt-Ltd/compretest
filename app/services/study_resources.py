"""Gemini-backed narrative summary for the student "Complete Analysis"
overview (GET /user/analysis/ai-summary).

Deliberately separate from the numeric analysis in
app/services/student_insights.py: that module computes everything
(subjects, chapters, question types, trend) from pure arithmetic and never
touches the network, so it's fast, free, and always available. This module
takes that already-computed `analyze()` dict and asks Gemini for a short,
readable narrative on top of it (what's going well, what needs work, and
concrete next steps) -- called on demand (a button in the UI) rather than
on every page load, so a student browsing their stats never pays the
Gemini latency/cost unless they actually ask for the write-up.

Same google-genai client/model/env-var conventions as
app/services/ai_question_generator.py -- see that module's docstring for
why (structured SDK, GEMINI_API_KEY / GEMINI_MODEL env vars).
"""
import json
import logging
import os

from fastapi.concurrency import run_in_threadpool

logger = logging.getLogger(__name__)

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

# Keep the prompt payload small and free of anything sensitive -- just the
# numbers a student would already see rendered on the page, trimmed to
# what actually helps Gemini write a useful paragraph.
_MAX_WEAK_CHAPTERS = 8
_MAX_STRONG_CHAPTERS = 5
_MAX_RULE_INSIGHTS = 6


def _compact_payload(analysis: dict, student_name: str) -> dict:
    ov = analysis.get("overall") or {}
    return {
        "student_name": student_name,
        "overall": {
            "tests_taken": ov.get("attempts"),
            "questions_seen": ov.get("questions_seen"),
            "accuracy": ov.get("accuracy"),
            "average_score_pct": ov.get("average_percentage"),
            "best_score_pct": ov.get("best_percentage"),
            "latest_score_pct": ov.get("latest_percentage"),
            "trend_delta": ov.get("trend_delta"),
            "skip_rate_pct": ov.get("skip_rate"),
            "marks_lost_to_negative_marking": ov.get("marks_lost_to_negative"),
        },
        "subjects": [
            {"name": s["name"], "status": s["status"], "accuracy": s["accuracy"], "attempted": s["attempted"]}
            for s in analysis.get("subjects", []) if s["status"] != "not_covered"
        ],
        "weak_chapters": [
            {"chapter": c["chapter"], "subject": c["subject"], "accuracy": c["accuracy"], "status": c["status"]}
            for c in analysis.get("weak_chapters", [])[:_MAX_WEAK_CHAPTERS]
        ],
        "strong_chapters": [
            {"chapter": c["chapter"], "subject": c["subject"], "accuracy": c["accuracy"]}
            for c in analysis.get("strong_chapters", [])[:_MAX_STRONG_CHAPTERS]
        ],
        "question_types": [
            {"type": t["type"], "accuracy": t["accuracy"], "attempted": t["attempted"]}
            for t in analysis.get("question_types", [])
        ],
        "difficulty": [
            {"level": d["level"], "accuracy": d["accuracy"], "attempted": d["attempted"]}
            for d in analysis.get("difficulty", [])
        ],
        "uncovered_subjects": analysis.get("uncovered_subjects", []),
        "rule_based_observations": (analysis.get("insights") or [])[:_MAX_RULE_INSIGHTS],
    }


def _build_prompt(payload: dict) -> str:
    return f"""
You are an encouraging but honest academic coach writing a short performance
analysis for a student, based on their quiz/test data below (JSON).

Data:
{json.dumps(payload, indent=2)}

Write a complete analysis with these sections, using short paragraphs and
plain language (no jargon, no markdown tables):

1. **Overall summary** -- how many tests taken, overall accuracy/score, and
   whether they're improving, steady, or declining.
2. **Subject-by-subject** -- call out which subjects are strong and which
   are weak, with the actual accuracy numbers.
3. **Topics that need the most improvement** -- name the specific weak
   chapters/topics from the data and, for each, one concrete, actionable
   suggestion for how to improve (not generic advice -- tie it to the
   subject/chapter named).
4. **Question-type & habits** -- mention anything notable about question
   types (e.g. weaker on multiple_select vs multiple_choice), skipped
   questions, or marks lost to negative marking, only if the data shows
   something worth flagging.
5. **What to do next** -- 3 to 5 concrete, prioritized action items for the
   next study session, most important first.

Rules:
- Base every claim strictly on the numbers given -- never invent a subject,
  chapter, or number that isn't in the data.
- If a section's data is empty or not meaningful (e.g. too few tests taken
  to see a trend), say so briefly instead of making something up.
- Address the student directly ("You...").
- Keep the whole thing under 350 words.
- Use markdown headings (##) for the five section titles above, and plain
  paragraphs/bullet points underneath -- no code fences.
"""


def _call_gemini_sync(prompt: str) -> str:
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError(
            "AI analysis requires the 'google-genai' package -- "
            "run `pip install google-genai` (or add it to requirements.txt "
            "and reinstall) and restart the server"
        ) from exc

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set on the server")

    client = genai.Client(api_key=api_key, http_options={"timeout": 60000})

    try:
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
    except Exception as exc:
        logger.exception("Gemini student-analysis call failed")
        raise RuntimeError(f"AI analysis request failed: {exc}") from exc

    text = (getattr(response, "text", None) or "").strip()
    if not text:
        raise RuntimeError("Gemini returned an empty response")
    return text


async def generate_ai_study_summary(analysis: dict, student_name: str) -> str:
    """analysis is the dict returned by student_insights.analyze() (run
    against load_all_records, for the cross-exam "Complete Analysis"
    overview). Raises RuntimeError on total failure (missing package/key,
    network error, empty response) -- the caller (GET /user/analysis/
    ai-summary in app/routers/user.py) turns that into a 502."""
    payload = _compact_payload(analysis, student_name)
    prompt = _build_prompt(payload)
    return await run_in_threadpool(_call_gemini_sync, prompt)
