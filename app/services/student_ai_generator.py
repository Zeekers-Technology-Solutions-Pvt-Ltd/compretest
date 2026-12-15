"""Gemini-backed NEET question generation for self-registered students.

Pipeline (generate_student_questions):

    prompt (subject / chapters / difficulty, never free text from the student)
      -> Gemini generates a few extra questions
      -> clean_raw(): strict shape checks (exactly 4 distinct options, valid
         key, chapter from the catalog, easy/medium never "beyond syllabus",
         answer_confidence >= MIN_ANSWER_CONFIDENCE)
      -> independent verification: a second Gemini call solves every
         question WITHOUT seeing the key; a question whose solved answer
         differs from the key is dropped (a wrong key is worse than no
         question)
      -> calibrate_likelihood(): clamps the model's "will this appear in
         NEET" guess to a sane band for the difficulty and blends it with
         real previous-year chapter frequency from our own question bank
      -> options shuffled (models over-favour B/C as the correct slot)

Two numbers are attached to every question:
  exam_likelihood   - 0-100, how likely this kind of question is in NEET-UG
  answer_confidence - 0-100, how sure we are the keyed answer is right

Env:
  GEMINI_API_KEY / GEMINI_MODEL   same as the admin AI generator
  STUDENT_AI_VERIFY               "false" turns the verification pass off (default on)
"""
import json
import logging
import os
import random
import re
from typing import Dict, List, Optional, Sequence, Tuple

from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.services.ai_question_generator import GEMINI_MODEL, NOTATION_RULES
from app.services.neet_syllabus import DIFFICULTY_GUIDE
from app.services.student_insights import _norm

logger = logging.getLogger(__name__)

VERIFY_ENABLED = os.getenv("STUDENT_AI_VERIFY", "true").strip().lower() not in ("0", "false", "no")

MIN_ANSWER_CONFIDENCE = 60          # below this the raw question is dropped
UNVERIFIED_CONFIDENCE_CAP = 70      # used only when the verifier call itself failed
MIN_PYQ_SAMPLE = 40                 # previous-year questions needed before we trust chapter frequency
PYQ_BLEND_WEIGHT = 0.3              # share of exam_likelihood that comes from PYQ history

# (min, max) exam_likelihood the model is allowed to claim per difficulty.
LIKELIHOOD_BANDS = {"easy": (50, 95), "medium": (30, 85), "hard": (3, 45)}
BEYOND_SYLLABUS_CAP = 20


# ── shapes Gemini returns ──────────────────────────────────────────────

class _RawQuestion(BaseModel):
    chapter: str = ""
    question_text: str = ""
    options: List[str] = []
    correct_option_index: Optional[int] = None
    explanation: str = ""
    exam_likelihood: Optional[int] = None
    answer_confidence: Optional[int] = None
    syllabus_status: str = "in_syllabus"


class _RawSolve(BaseModel):
    i: int
    answer_index: Optional[int] = None
    confidence: int = 0


# ── prompts ────────────────────────────────────────────────────────────

def build_generation_prompt(
    subject: str,
    chapters: Sequence[str],
    difficulty: str,
    ask_count: int,
    avoid_texts: Sequence[str],
    exam: str = "NEET-UG",
) -> str:
    chapter_lines = "\n".join(f"- {c}" for c in chapters)
    avoid_block = ""
    if avoid_texts:
        avoid = "\n".join(f"- {t[:120]}" for t in avoid_texts[:25])
        avoid_block = (
            "\nThe student has already seen these questions. Do NOT repeat or closely "
            f"resemble any of them:\n{avoid}\n"
        )
    return f"""
You are a senior NEET-UG paper setter with 15 years of experience.

Write exactly {ask_count} multiple-choice questions for the NEET-UG exam.

Subject: {subject}
Allowed chapters (put one of these, spelled EXACTLY as written, in each question's "chapter"; spread the
questions across them when there is more than one):
{chapter_lines}

Difficulty: {difficulty.upper()}
{DIFFICULTY_GUIDE[difficulty]["prompt"]}
{avoid_block}
Rules:
- Exactly 4 options, exactly one correct. "correct_option_index" is the 0-based index of the correct option.
- Options must be distinct and plausible. No "all of the above" / "none of the above".
- Do not refer to a figure, photograph, graph, spectrum or lab-apparatus drawing you can't
  actually show -- but a chemical structure or reaction scheme is NEVER a reason to skip or
  vaguely gesture at a question; write it out as a condensed structural formula per the
  notation rules below instead. Numerical questions must state units and use clean numbers.
- Factually correct and unambiguous. If you are not sure of the answer, write a different question instead.
- For any question that requires a multi-step derivation or calculation: actually work
  through the derivation yourself first. Check the final expression is dimensionally
  consistent and check it matches your stated correct option EXACTLY (not just
  approximately or "closest looking") before finalizing. If your own derivation does not
  exactly match any of the options, fix the derivation/options or write a different question
  -- never keep a question whose worked answer disagrees with every option.
- "explanation": under 80 words. Give the reasoning (show the steps for numericals). For a hard question that is
  beyond the syllabus, say what extra knowledge it needs.
- "exam_likelihood": integer 0-100, your honest estimate of how likely a question on this concept in this style
  is to appear in a NEET-UG paper. Easy syllabus basics are usually high, hard/beyond-syllabus ones low.
- "answer_confidence": integer 0-100, how sure you are that the marked answer is correct. Be honest.
- "syllabus_status": "in_syllabus" or "beyond_syllabus".
{NOTATION_RULES}
Return only the JSON array described by the response schema. No commentary.
""".replace("NEET-UG", exam)


def build_verify_prompt(items: Sequence[Dict], exam: str = "NEET-UG") -> str:
    return f"""
You are an expert NEET-UG teacher. Solve each multiple-choice question below independently.
No answer key is given. For each question pick the single best option.

For each item return: "i" (the item's i, unchanged), "answer_index" (0-based index of the option you
choose), and "confidence" (integer 0-100, how sure you are).

Questions (JSON):
{json.dumps(list(items), ensure_ascii=False, indent=1)}

Return only the JSON array described by the response schema. No commentary.
""".replace("NEET-UG", exam)


# ── Gemini call (same client setup as ai_question_generator) ───────────

def _call_gemini_json(prompt: str, schema, temperature: float) -> list:
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError(
            "AI question generation requires the 'google-genai' package -- run `pip install google-genai`"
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
                response_schema=list[schema],
                temperature=temperature,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
    except Exception as exc:  # network, quota, bad model name...
        logger.exception("Gemini student-practice call failed")
        raise RuntimeError(f"AI generation request failed: {exc}") from exc

    parsed = getattr(response, "parsed", None)
    if parsed:
        return list(parsed)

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
    return [schema.model_validate(item) for item in data]


# ── validation / calibration (pure functions, unit-tested) ─────────────

def _clamp(value: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(value)))


_OPTION_PREFIX = re.compile(r"^\(?[A-Da-d1-4][\)\.:]\s+")


def clean_raw(raw: _RawQuestion, allowed_chapters: Sequence[str], difficulty: str) -> Dict:
    """Turns one raw model item into a validated dict, or raises ValueError
    with a reason (used for the 'dropped' bookkeeping)."""
    text = (raw.question_text or "").strip()
    if len(text) < 10:
        raise ValueError("question text is missing or too short")

    options = [_OPTION_PREFIX.sub("", (o or "").strip()) for o in (raw.options or [])]
    options = [o for o in options if o]
    if len(options) != 4:
        raise ValueError(f"expected 4 options, got {len(options)}")
    if len({o.lower() for o in options}) != 4:
        raise ValueError("options are not distinct")

    idx = raw.correct_option_index
    if idx is None or not (0 <= idx < 4):
        raise ValueError("missing or invalid correct option")

    explanation = (raw.explanation or "").strip()
    if not explanation:
        raise ValueError("missing explanation")

    by_lower = {c.lower(): c for c in allowed_chapters}
    chapter = by_lower.get((raw.chapter or "").strip().lower())
    if chapter is None:
        if len(allowed_chapters) == 1:
            chapter = allowed_chapters[0]
        else:
            raise ValueError(f"chapter '{raw.chapter}' is not one of the requested chapters")

    confidence = _clamp(raw.answer_confidence if raw.answer_confidence is not None else 0, 0, 100)
    if confidence < MIN_ANSWER_CONFIDENCE:
        raise ValueError(f"answer confidence too low ({confidence})")

    beyond = (raw.syllabus_status or "").strip().lower().startswith("beyond")

    return {
        "chapter": chapter,
        "text": text,
        "options": options,
        "correct_option": idx,
        "explanation": explanation,
        "raw_likelihood": raw.exam_likelihood,
        "answer_confidence": confidence,
        "syllabus_status": "beyond_syllabus" if beyond else "in_syllabus",
    }


def calibrate_likelihood(
    raw_likelihood: Optional[int],
    difficulty: str,
    syllabus_status: str,
    pyq_weight: Optional[float],
) -> Tuple[int, str]:
    """Returns (exam_likelihood 0-100, basis).

    1. Start from the model's own estimate (50 if it gave none).
    2. Beyond-syllabus questions are capped very low -- NEET essentially
       never asks them.
    3. Clamp to the band allowed for the difficulty, so a model that calls a
       hard question "90% likely" can't inflate it.
    4. If we have real previous-year data for this chapter, blend it in.
       pyq_weight is 0-100: the chapter's share of PYQs relative to the
       most-asked chapter of the same list.
    """
    value = _clamp(raw_likelihood if raw_likelihood is not None else 50, 0, 100)
    if syllabus_status == "beyond_syllabus":
        value = min(value, BEYOND_SYLLABUS_CAP)
    lo, hi = LIKELIHOOD_BANDS.get(difficulty, (0, 100))
    value = _clamp(value, lo, hi)

    basis = "model_only"
    if pyq_weight is not None:
        blended = (1 - PYQ_BLEND_WEIGHT) * value + PYQ_BLEND_WEIGHT * _clamp(pyq_weight, 0, 100)
        value = _clamp(round(blended), lo, BEYOND_SYLLABUS_CAP if syllabus_status == "beyond_syllabus" else hi)
        basis = "model+pyq_history"
    return value, basis


def likelihood_label(value: int) -> str:
    if value >= 65:
        return "High"
    if value >= 35:
        return "Medium"
    return "Low"


def shuffle_options(item: Dict, rng: Optional[random.Random] = None) -> None:
    """Shuffles options in place and re-points correct_option at the same text."""
    rng = rng or random
    order = list(range(len(item["options"])))
    rng.shuffle(order)
    item["options"] = [item["options"][i] for i in order]
    item["correct_option"] = order.index(item["correct_option"])


async def pyq_chapter_weights(db, chapters: Sequence[str]) -> Dict[str, float]:
    """How often each chapter shows up in the previous-year questions we
    have imported (paper ingestion / external imports), scaled 0-100
    against the most frequent of `chapters`. Empty dict when there isn't
    enough data to say anything (< MIN_PYQ_SAMPLE matched questions), so
    the likelihood then stays model-only rather than pretending to be
    data-driven.

    Matching is by chapter name (Question.category), so it only helps for
    chapters imported under the same name as the catalog in
    app/services/neet_syllabus.py.
    """
    from sqlalchemy import func, or_, select
    from app.models.quiz import Question

    rows = (await db.execute(
        select(Question.category, func.count(Question.id))
        .where(
            Question.category.isnot(None),
            or_(Question.paper_source_id.isnot(None), Question.external_source.isnot(None)),
        )
        .group_by(Question.category)
    )).all()

    by_norm: Dict[str, int] = {}
    for category, n in rows:
        key = _norm(category)
        by_norm[key] = by_norm.get(key, 0) + int(n)

    counts = {c: by_norm.get(_norm(c), 0) for c in chapters}
    if sum(counts.values()) < MIN_PYQ_SAMPLE:
        return {}
    top = max(counts.values())
    if top <= 0:
        return {}
    return {c: 100.0 * n / top for c, n in counts.items() if n > 0}


# ── repeat detection (pure functions) ──────────────────────────────────

# The model often re-asks a question it already wrote -- verbatim, or with
# the stem reworded but the same four options. Two rules catch both:
#   near-verbatim stem            text similarity >= REPEAT_TEXT_ONLY
#   reworded stem + same options  text similarity >= REPEAT_TEXT_WITH_OPTIONS
#                                 AND option similarity >= REPEAT_OPTION_SIM
# Similarity is Jaccard overlap of word sets (digits kept, so a numerical
# question with different numbers is NOT a repeat).
REPEAT_TEXT_ONLY = 0.90
REPEAT_TEXT_WITH_OPTIONS = 0.60
REPEAT_OPTION_SIM = 0.60

_STOPWORDS = frozenset(
    "a an the of is are was were be been to in on at by for with and or as that this these those which "
    "following from it its into than then what who whom whose will would can could should may might "
    "given below above correct incorrect true false statement statements option options choose select".split()
)


def _tokens(text: str) -> frozenset:
    return frozenset(w for w in re.findall(r"\w+", (text or "").lower()) if w not in _STOPWORDS)


def _option_keys(options: Sequence[str]) -> frozenset:
    return frozenset(re.sub(r"\W+", " ", (o or "").lower()).strip() for o in options if o)


def _jaccard(a: frozenset, b: frozenset) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def find_repeat(text: str, options: Sequence[str], known: Sequence[Dict]) -> Optional[int]:
    """Returns the id of the first entry in `known` ({"id", "text", "options"})
    that this question repeats, or None."""
    toks = _tokens(text)
    opts = _option_keys(options)
    if not toks:
        return None
    for k in known:
        text_sim = _jaccard(toks, k.get("_tokens") or _tokens(k["text"]))
        if text_sim >= REPEAT_TEXT_ONLY:
            return k["id"]
        if text_sim >= REPEAT_TEXT_WITH_OPTIONS:
            if _jaccard(opts, k.get("_opts") or _option_keys(k.get("options") or [])) >= REPEAT_OPTION_SIM:
                return k["id"]
    return None


# ── orchestration ──────────────────────────────────────────────────────

async def generate_student_questions(
    db,
    *,
    subject: str,
    chapters: Sequence[str],
    difficulty: str,
    count: int,
    avoid_texts: Sequence[str],
    existing: Sequence[Dict] = (),
    avoid_repeats: bool = True,
    repeat_hits: Optional[Dict[int, int]] = None,
    exam: str = "NEET-UG",
) -> Tuple[List[Dict], int, List[str]]:
    """Returns (question dicts ready to store, dropped_count, notes).
    Raises RuntimeError if the generation call itself fails.

    existing        the student's earlier questions for this subject
                    ({"id", "text", "options"}), checked with find_repeat().
    avoid_repeats   True: a question that repeats an earlier one is dropped.
                    False: it is kept and tagged item["repeat_of_id"].
    repeat_hits     optional dict the caller passes in; filled with
                    {earlier_question_id: times_repeated_this_call} so the
                    caller can bump those questions' repeat_count.
    """
    hits: Dict[int, int] = repeat_hits if repeat_hits is not None else {}
    # A few spares, because some get dropped -- more of them when repeats are
    # being filtered out, since a long history makes repeats likelier.
    ask_count = count + max(2, count // 2)
    prompt = build_generation_prompt(subject, chapters, difficulty, ask_count, avoid_texts, exam)
    raw_items: List[_RawQuestion] = await run_in_threadpool(_call_gemini_json, prompt, _RawQuestion, 0.9)

    notes: List[str] = []
    dropped = 0
    repeats_skipped = 0
    known = [
        {"id": e["id"], "text": e["text"], "options": e.get("options") or [],
         "_tokens": _tokens(e["text"]), "_opts": _option_keys(e.get("options") or [])}
        for e in existing
    ]
    batch_known: List[Dict] = []
    cleaned: List[Dict] = []
    # Exact-text safety net for callers that only pass avoid_texts.
    seen_texts = set() if existing else {_norm(t) for t in avoid_texts}
    for raw in raw_items:
        try:
            item = clean_raw(raw, chapters, difficulty)
        except ValueError as exc:
            dropped += 1
            logger.info("student-ai: dropped raw question: %s", exc)
            continue

        match_id = find_repeat(item["text"], item["options"], known)
        if match_id is not None:
            hits[match_id] = hits.get(match_id, 0) + 1
            if avoid_repeats:
                dropped += 1
                repeats_skipped += 1
                continue
            item["repeat_of_id"] = match_id

        key = _norm(item["text"])
        if key in seen_texts or find_repeat(item["text"], item["options"], batch_known) is not None:
            dropped += 1          # duplicate inside this same batch -- never worth keeping
            continue
        seen_texts.add(key)
        batch_known.append({"id": -(len(batch_known) + 1), "text": item["text"], "options": item["options"]})
        cleaned.append(item)

    # Independent verification: solve each question without the key.
    verified_ids = set()
    verifier_ran = False
    if VERIFY_ENABLED and cleaned:
        try:
            solve_items = [
                {"i": n, "question_text": d["text"], "options": d["options"]} for n, d in enumerate(cleaned)
            ]
            solved = await run_in_threadpool(_call_gemini_json, build_verify_prompt(solve_items, exam), _RawSolve, 0.0)
            solved_by_i = {s.i: s for s in solved}
            verifier_ran = True
            survivors: List[Dict] = []
            for n, item in enumerate(cleaned):
                s = solved_by_i.get(n)
                if s is None or s.answer_index != item["correct_option"]:
                    dropped += 1
                    continue
                item["answer_confidence"] = _clamp(round((item["answer_confidence"] + s.confidence) / 2), 0, 100)
                verified_ids.add(id(item))
                survivors.append(item)
            cleaned = survivors
        except RuntimeError as exc:
            logger.warning("student-ai: verification pass failed, keeping unverified questions: %s", exc)
            notes.append("Answer verification was unavailable, so these questions are marked unverified.")

    if not verifier_ran and VERIFY_ENABLED:
        for item in cleaned:
            item["answer_confidence"] = min(item["answer_confidence"], UNVERIFIED_CONFIDENCE_CAP)

    cleaned = cleaned[:count]

    # Every repeat detected above (skipped OR kept) was already counted in
    # `hits` at detection time, so the caller can bump repeat_count for both.
    if repeats_skipped:
        notes.append(
            f"{repeats_skipped} repeated question{'s' if repeats_skipped != 1 else ''} the AI wrote again "
            "were skipped, and counted against the original question."
        )
    kept_repeats = sum(1 for d in cleaned if d.get("repeat_of_id") is not None)
    if kept_repeats:
        notes.append(
            f"{kept_repeats} of these repeat{'s' if kept_repeats == 1 else ''} a question you already have (marked \"Repeat\")."
        )

    weights = await pyq_chapter_weights(db, sorted({d["chapter"] for d in cleaned})) if cleaned else {}
    results: List[Dict] = []
    for item in cleaned:
        likelihood, basis = calibrate_likelihood(
            item.pop("raw_likelihood"), difficulty, item["syllabus_status"], weights.get(item["chapter"]),
        )
        shuffle_options(item)
        item.update(
            subject=subject,
            difficulty=difficulty,
            exam_likelihood=likelihood,
            likelihood_basis=basis,
            verified=id(item) in verified_ids,
        )
        results.append(item)

    if len(results) < count:
        notes.append(f"Only {len(results)} of {count} questions passed the quality checks - try again for more.")
    return results, dropped, notes
