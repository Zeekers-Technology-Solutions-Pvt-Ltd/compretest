"""Gemini-backed question generation for the Admin AI Question Generator.

Adapted from the prototype at the project root (genai.py): same idea
(ask Gemini for a batch of questions across the six question types, get
JSON back), but:

- Uses the `google-genai` SDK's structured-output mode
  (response_mime_type="application/json" + a Pydantic response_schema)
  instead of manually stripping markdown fences / hunting for brackets --
  far less likely to hand back unparsable text. The old strip-and-find
  approach is kept as a fallback for SDK/model combinations that don't
  honor response_schema.
- Runs as a single non-streaming call (this is a backend request/response
  endpoint, not a CLI script watching tokens arrive).
- Every parsed item is converted into the same QuestionCreate shape the
  rest of the app already validates and grades against, and run through
  validate_question_data() (see app/services/question_types.py) -- a
  question the model gets wrong (bad option count, missing correct
  answer, etc.) is dropped with a reason rather than corrupting the bank
  or blowing up the whole request.

Model: defaults to GEMINI_MODEL env var, falling back to
"gemini-2.5-flash" if unset. Set GEMINI_MODEL if you want to point this at
a different Gemini model (e.g. the one genai.py at the project root
already uses).
"""
import asyncio
import json
import logging
import os
import re
import threading
from typing import AsyncIterator, Dict, List, Optional, Tuple

from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.models.quiz import DifficultyLevel
from app.schemas.ai_quiz import AIGenerateRequest
from app.schemas.quiz import QuestionCreate
from app.services.academic_mapping import AcademicContext
from app.services.question_types import VALIDATORS, validate_question_data

logger = logging.getLogger(__name__)

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
ALLOWED_TYPES = set(VALIDATORS.keys())

# Shared by every question-writing prompt (admin generator, admin chat, student
# AI Practice). The frontend (components/QuestionText.jsx -> renderMathText /
# MathText) turns exactly these plain-text conventions into real superscripts,
# subscripts, roots and integrals, and stacks multi-part questions line by
# line -- so the model must write in this notation instead of LaTeX/markdown.
NOTATION_RULES = r"""
Formatting of question_text, every option and the explanation (plain text only:
no LaTeX, no $...$, no markdown, no HTML):
- Powers: x^2, x^(n+1), 10^-3. Ion charges: Fe^3+, Ca^2+, SO_4^2-.
- Subscripts: use an underscore, e.g. H_2O, H_2SO_4, CO_2, Ca(OH)_2, v_0, a_n, x_(i+1).
- Roots and calculus: sqrt(x), root(3)(x), integral(0 to x) f(t) dt, lim(x->a), dy/dx.
  Never type the √ character directly by itself -- always spell it out as sqrt(...)
  or root(n)(...) so it renders with a proper bar over the radicand.
- Fractions: a/b is fine ONLY when both sides are a single token (m/s, v_0/t). As soon as
  either side has more than one factor or term, wrap THAT side in parentheses so it comes
  out as a real stacked fraction instead of an ambiguous run of characters -- e.g. write
  sqrt((k*R^4)/(8*m_e*ε_0)), never sqrt(kR^4/8m_eε_0) or √kR^4/8m_eε_0. Use * for
  multiplication (not × or a raised dot) inside such expressions -- it is typeset
  automatically.
- Use real symbols for Greek letters and operators: α β γ δ ε η θ κ λ μ ν π ρ σ τ φ χ ω Δ Σ Φ Ω × ÷ ± ≤ ≥ ≠ ≈ ∝ ∞ → ⇌ °.
  Never spell a Greek letter out as a word (write ε_0, not epsilon_0).
- Chemical structures (organic compounds, reaction schemes) -- there is no diagram/image
  renderer, so represent them as condensed structural formulas in the SAME plain-text style
  as everything else: bonds as hyphens (CH_3-CH_2-OH), C=C for a double bond, C#C or C≡C
  for a triple bond, branches in parentheses (CH_3-CH(CH_3)-CH_2-OH), rings named in words
  ("cyclohexane ring", "benzene ring with a -NO_2 at the meta position") rather than drawn,
  and multi-step reactions as one step per line, e.g.
  "CH_3-CH_2-OH --(PCC, CH_2Cl_2)--> CH_3-CHO". NEVER write "as shown in the figure/diagram"
  or skip the structure -- always write it out. Only skip a question if it truly cannot be
  conveyed without an actual picture (a real photograph, graph, spectrum, circuit diagram or
  lab-apparatus drawing) -- a molecule or reaction scheme is never a reason to skip.
- Always leave a space between a number and its unit and around operators:
  5 m/s^2, 2.5 mol, 3 × 10^8 m/s, x + y = 10.
- Multi-part questions: put every part on its own line (a \n inside the JSON string), e.g.
  "Statement I: ...\nStatement II: ...", "Assertion (A): ...\nReason (R): ...", or
  List-I / List-II with one item per line labelled (A), (B)... and (I), (II)...
- Use the same notation in the options and the explanation. Never put a caret or
  underscore inside ordinary words.
"""


# ── Raw shape Gemini is asked to return (one entry per question) ───────────

class _RawMatchPair(BaseModel):
    left: str = ""
    right: str = ""


class _RawQuestion(BaseModel):
    question_type: str = ""
    question_text: str = ""
    options: List[str] = []
    correct_option_index: Optional[int] = None
    correct_option_indices: List[int] = []
    correct_boolean: Optional[bool] = None
    expected_answers: List[str] = []
    match_pairs: List[_RawMatchPair] = []
    explanation: Optional[str] = None
    model_answer: Optional[str] = None


def _academic_context_block(
    request: AIGenerateRequest,
    academic_context: Optional[AcademicContext] = None,
) -> str:
    """Renders the Course/Topic/Course-Outcome/K-Level/Assessment-type
    context block shared by _build_prompt and _build_stream_prompt.

    Only ever emits lines for fields the caller actually supplied -- a
    request with none of course_id/topic/co_code/k_level/assessment_type
    set renders an empty string, so a plain subject/difficulty/type/count
    request (i.e. every request shaped the way this endpoint worked before
    the academic-mapping fields existed) sees the prompt unchanged.

    course_name/co_description come from AcademicContext -- resolved and
    validated against the DB in app/services/academic_mapping.py, NOT from
    anything the frontend sent directly, since a course/CO can be renamed
    or reworded after the id/code was chosen. topic/co_code/k_level/
    assessment_type themselves are read straight off `request` since
    they're already DB-validated (topic/co_code) or fixed-choice-validated
    (k_level/assessment_type) by this point -- see AIGenerateRequest in
    app/schemas/ai_quiz.py and validate_academic_mapping().
    """
    academic_context = academic_context or {}
    course_name = academic_context.get("course_name")
    co_description = academic_context.get("co_description")

    lines: List[str] = []
    if course_name:
        lines.append(f"Course: {course_name}")
    if request.topic:
        lines.append(f"Topic: {request.topic}")
    if request.co_code:
        co_line = f"Course Outcome (CO): {request.co_code}"
        if co_description:
            co_line += f' - "{co_description}"'
        lines.append(co_line)
    if request.k_level:
        lines.append(f"K-Level (Bloom's level): {request.k_level}")
    if request.assessment_type:
        lines.append(f"Assessment Type: {request.assessment_type}")
    if request.marks is not None:
        lines.append(f"Marks per question: {request.marks}")

    # Exam Paper Builder guidance (see AIGenerateRequest.paper_context).
    # Kept separate from the academic-mapping lines below: it is plain
    # context for the model, not an authoritative CO / K-level mapping.
    paper_block = ""
    if request.paper_context and request.paper_context.strip():
        paper_block = (
            "Exam paper context (follow this closely):\n"
            + request.paper_context.strip()
            + "\n\n"
        )

    if not lines:
        return paper_block

    return paper_block + (
        "\n".join(lines)
        + "\n\n"
        "The Course Outcome (CO) and K-Level given above were selected by "
        "the system (not by you) and are AUTHORITATIVE. Do not change, "
        "reinterpret, relabel, broaden, or ignore them, and do not "
        "substitute a different CO or K-Level even if you think another one "
        "fits the subject better. Every generated question must genuinely "
        "assess this exact CO at exactly this K-Level (Bloom's level) -- "
        "not an easier, harder, or merely adjacent one. If a marks value is "
        "given above, scope each question's depth/complexity to genuinely "
        "warrant that many marks -- a 1-mark question should be quick and "
        "narrow, a 5-mark question should require real depth or multiple "
        "steps.\n"
    )


def _build_prompt(
    request: AIGenerateRequest,
    academic_context: Optional[AcademicContext] = None,
) -> str:
    types_list = ", ".join(request.question_types)
    context_block = _academic_context_block(request, academic_context)
    keywords_line = f"Keywords/tags: {', '.join(request.tags)}\n" if request.tags else ""
    return f"""
You are a senior subject-matter expert and professional question-bank creator.

Generate exactly {request.question_count} high-quality quiz questions.

Subject: {request.subject}
Difficulty: {request.difficulty.value}
{context_block}{keywords_line}
Question types to use (ONLY these, distributed as evenly as possible across
the {request.question_count} questions): {types_list}

Rules:
- Do not generate any question type outside the list above.
- Do not generate duplicate or near-duplicate questions.
- Every question must be technically accurate, clear, and unambiguous.
- For any question that requires a multi-step derivation or calculation (physics/chemistry/
  maths numericals): actually work through the derivation yourself first. Check the final
  expression is dimensionally consistent and check it matches your stated correct option
  EXACTLY (not just approximately or "closest looking") before finalizing. If your own
  derivation does not exactly match any of the options, fix the derivation/options or write
  a different question -- never keep a question whose worked answer disagrees with every
  option.
{NOTATION_RULES}
Per-type field rules:
- multiple_choice: exactly 4 entries in "options"; exactly one correct
  answer given as "correct_option_index" (0-based index into options).
- multiple_select: exactly 4 entries in "options"; two or more correct
  answers listed in "correct_option_indices" (0-based indices).
- true_false: set "correct_boolean" to true or false; leave "options" empty.
- short_answer: 1-3 short acceptable answers in "expected_answers"; leave
  "options" empty.
- matching: provide 3-5 "match_pairs", each with a "left" term and its
  matching "right" definition; leave "options" empty.
- essay: leave "options" and every answer field empty; put a concise
  reference answer in "model_answer".
- Every question may optionally include a short "explanation".

Return only the JSON array described by the response schema -- no
markdown fences, no commentary, no extra fields.
"""


def _build_stream_prompt(
    request: AIGenerateRequest,
    academic_context: Optional[AcademicContext] = None,
) -> str:
    """Same content as _build_prompt, but asks for NDJSON (one complete
    JSON object per line, no enclosing array) instead of a single JSON
    array.

    This matters for real live streaming: when we ask Gemini for a strict
    response_schema=list[...] JSON array, the API has to validate the
    whole array against the schema before it's confident any prefix is
    committable, so generate_content_stream tends to hand the entire
    response back in one or two large bursts near the end -- functionally
    non-streaming even though we're calling the streaming API. Dropping
    the schema/array constraint and asking for one bare object per line
    lets the model's tokens flush progressively, and our own
    _iter_complete_objects() parser (brace-balance based, not
    comma/array-syntax based) picks up each object the instant its
    closing brace appears -- whether or not there's a newline, comma, or
    array bracket around it.
    """
    types_list = ", ".join(request.question_types)
    context_block = _academic_context_block(request, academic_context)
    keywords_line = f"Keywords/tags: {', '.join(request.tags)}\n" if request.tags else ""
    return f"""
You are a senior subject-matter expert and professional question-bank creator.

Generate exactly {request.question_count} high-quality quiz questions.

Subject: {request.subject}
Difficulty: {request.difficulty.value}
{context_block}{keywords_line}
Question types to use (ONLY these, distributed as evenly as possible across
the {request.question_count} questions): {types_list}

Rules:
- Do not generate any question type outside the list above.
- Do not generate duplicate or near-duplicate questions.
- Every question must be technically accurate, clear, and unambiguous.
- For any question that requires a multi-step derivation or calculation (physics/chemistry/
  maths numericals): actually work through the derivation yourself first. Check the final
  expression is dimensionally consistent and check it matches your stated correct option
  EXACTLY (not just approximately or "closest looking") before finalizing. If your own
  derivation does not exactly match any of the options, fix the derivation/options or write
  a different question -- never keep a question whose worked answer disagrees with every
  option.
{NOTATION_RULES}
Each question must have these fields: question_type, question_text, options,
correct_option_index, correct_option_indices, correct_boolean,
expected_answers, match_pairs, explanation, model_answer. Omit/empty any
field that doesn't apply to that question's type.

Per-type field rules:
- multiple_choice: exactly 4 entries in "options"; exactly one correct
  answer given as "correct_option_index" (0-based index into options).
- multiple_select: exactly 4 entries in "options"; two or more correct
  answers listed in "correct_option_indices" (0-based indices).
- true_false: set "correct_boolean" to true or false; leave "options" empty.
- short_answer: 1-3 short acceptable answers in "expected_answers"; leave
  "options" empty.
- matching: provide 3-5 "match_pairs", each with a "left" term and its
  matching "right" definition; leave "options" empty.
- essay: leave "options" and every answer field empty; put a concise
  reference answer in "model_answer".
- Every question may optionally include a short "explanation".

CRITICAL OUTPUT FORMAT -- read carefully, this is different from normal JSON:
- Output ONE complete, self-contained JSON object per question.
- Put each object on its own line.
- Do NOT wrap the objects in a JSON array (no leading "[" or trailing "]").
- Do NOT put commas between objects.
- Do NOT use markdown code fences.
- Do NOT add any commentary, numbering, or text outside the JSON objects.
- Emit each question's object as soon as it is fully formed -- do not wait
  until you have generated all {request.question_count} questions.

Example of the exact shape (illustrative only, use real content):
{{"question_type": "true_false", "question_text": "...", "options": [], "correct_option_index": null, "correct_option_indices": [], "correct_boolean": true, "expected_answers": [], "match_pairs": [], "explanation": "...", "model_answer": null}}
{{"question_type": "multiple_choice", "question_text": "...", "options": ["...", "...", "...", "..."], "correct_option_index": 2, "correct_option_indices": [], "correct_boolean": null, "expected_answers": [], "match_pairs": [], "explanation": "...", "model_answer": null}}
"""


def _call_gemini_sync(prompt: str) -> List[_RawQuestion]:
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError(
            "AI question generation requires the 'google-genai' package -- "
            "run `pip install google-genai` (or add it to requirements.txt "
            "and reinstall) and restart the server"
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
                response_schema=list[_RawQuestion],
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
    except Exception as exc:  # network error, bad model name, quota, etc.
        logger.exception("Gemini generation call failed")
        raise RuntimeError(f"AI generation request failed: {exc}") from exc

    parsed = getattr(response, "parsed", None)
    if parsed:
        return list(parsed)

    # Fallback: some SDK/model combinations still return plain text even
    # when a response_schema was requested -- same defensive
    # strip-fences-then-find-brackets approach as the prototype script.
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
    return [_RawQuestion.model_validate(item) for item in data]


def _iter_complete_objects(text_chunks):
    """Consumes an iterable of text chunks that together form a JSON array
    of objects ("[ {...}, {...}, ... ]") -- exactly what generate_content_stream
    hands back piece by piece when response_mime_type="application/json" --
    and yields each parsed dict the moment its closing brace arrives, rather
    than waiting for the whole array to finish.

    Scans char-by-char across the accumulated buffer (not per-chunk) so a
    chunk boundary landing mid-token/mid-string never breaks parsing.
    """
    buf = ""
    depth = 0
    in_string = False
    escape = False
    obj_start: Optional[int] = None
    scanned = 0

    for chunk in text_chunks:
        buf += chunk
        i = scanned
        while i < len(buf):
            ch = buf[i]
            if in_string:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_string = False
            else:
                if ch == '"':
                    in_string = True
                elif ch == "{":
                    if depth == 0:
                        obj_start = i
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0 and obj_start is not None:
                        raw = buf[obj_start : i + 1]
                        obj_start = None
                        yield json.loads(raw)
            i += 1
        scanned = i


def _call_gemini_stream_sync(prompt: str):
    """Same setup as _call_gemini_sync, but calls generate_content_stream
    and yields one _RawQuestion at a time as Gemini finishes each object in
    the JSON array, instead of blocking for the full response.

    NOTE: unlike _call_gemini_sync there is no strip-fences-then-find-brackets
    fallback here -- true incremental parsing only works when the model is
    actually honoring response_schema/response_mime_type and streaming a
    clean JSON array, which is the case this function is for.
    """
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError(
            "AI question generation requires the 'google-genai' package -- "
            "run `pip install google-genai` (or add it to requirements.txt "
            "and reinstall) and restart the server"
        ) from exc

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set on the server")

    client = genai.Client(api_key=api_key, http_options={"timeout": 300000})

    def make_stream():
        return client.models.generate_content_stream(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                # Deliberately NOT response_mime_type="application/json" /
                # response_schema here -- constrained/schema-validated JSON
                # decoding makes the API buffer internally and emit the
                # stream in one or two big bursts instead of progressively.
                # Plain-text generation with explicit NDJSON instructions in
                # the prompt (see _build_stream_prompt) streams token-by-
                # token like normal text does.
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )

    max_attempts = 3
    transient_markers = ("503", "504", "429", "UNAVAILABLE", "DEADLINE_EXCEEDED", "RESOURCE_EXHAUSTED")

    def text_chunks():
        import time
        for attempt in range(1, max_attempts + 1):
            got_text = False
            try:
                for event in make_stream():
                    if event.text:
                        got_text = True
                        yield event.text
                return
            except Exception as exc:  # connection drop, overload, etc.
                transient = any(m in str(exc) for m in transient_markers)
                # Retry only if nothing was streamed yet -- once questions
                # have started arriving we can't resume without duplicates.
                if transient and not got_text and attempt < max_attempts:
                    wait = 5 * attempt
                    logger.warning("Gemini transient error (attempt %d/%d), retrying in %ds: %s",
                                   attempt, max_attempts, wait, exc)
                    time.sleep(wait)
                    continue
                logger.exception("Gemini streaming failed")
                raise RuntimeError(f"AI generation stream failed: {exc}") from exc

    for obj in _iter_complete_objects(text_chunks()):
        try:
            yield _RawQuestion.model_validate(obj)
        except Exception:
            # A malformed one-off object (e.g. the model emitted stray
            # commentary that happened to brace-balance) shouldn't kill
            # the rest of the stream.
            logger.warning("Skipping an unparsable streamed question object", exc_info=True)


def _raw_to_question_create(raw: _RawQuestion, request: AIGenerateRequest) -> QuestionCreate:
    """Raises ValueError for anything structurally wrong -- caller turns
    that into a per-question "skipped" reason rather than failing the
    whole batch."""
    qtype = (raw.question_type or "").strip()
    if qtype not in ALLOWED_TYPES:
        raise ValueError(f"unknown question_type '{qtype}'")
    if qtype not in request.question_types:
        raise ValueError(f"'{qtype}' was not one of the requested types")
    if not (raw.question_text or "").strip():
        raise ValueError("empty question text")

    data = QuestionCreate(
        text=raw.question_text.strip(),
        question_type=qtype,
        explanation=(raw.explanation or raw.model_answer or "").strip() or None,
        points=request.marks if request.marks is not None else 1,
        tags=list(request.tags),
        category=request.category or request.subject,
        difficulty=request.difficulty.value,
        is_active=True,
    )

    if qtype == "multiple_choice":
        data.options = [o.strip() for o in raw.options[:4] if o and o.strip()]
        data.correct_option = raw.correct_option_index
    elif qtype == "multiple_select":
        data.options = [o.strip() for o in raw.options[:4] if o and o.strip()]
        data.correct_options = list(raw.correct_option_indices)
    elif qtype == "true_false":
        data.options = ["True", "False"]
        if raw.correct_boolean is None:
            raise ValueError("missing correct_boolean for a true_false question")
        data.correct_option = 0 if raw.correct_boolean else 1
    elif qtype == "short_answer":
        data.expected_answers = [a.strip() for a in raw.expected_answers if a and a.strip()]
    elif qtype == "matching":
        left: List[str] = []
        right: List[str] = []
        mapping: Dict[str, int] = {}
        for pair in raw.match_pairs:
            term = (pair.left or "").strip()
            definition = (pair.right or "").strip()
            if not term or not definition:
                continue
            left.append(term)
            if definition not in right:
                right.append(definition)
            mapping[str(len(left) - 1)] = right.index(definition)
        data.matching_data = {"left": left, "right": right, "correct_mapping": mapping}
    # essay needs no options / correct-answer fields at all

    return data


# ── Single-question regeneration (Admin AI Question Chat) ──────────────
# Used by app/services/ai_chat.py when the admin asks to change one
# existing question in place ("make question 3 harder", "change option B
# to...") instead of generating a whole new batch.

def _build_update_prompt(existing_question: Dict, instruction: str) -> str:
    """Prompt for revising exactly one existing question per a plain-English
    instruction from the chat. Returns the same _RawQuestion JSON shape as
    normal generation so it can go through the same conversion/validation
    path (_raw_to_question_create) as any other generated question."""
    return f"""
You are editing ONE existing quiz question based on an admin's instruction,
given as a chat message in an AI question-generation assistant.

Current question (JSON):
{json.dumps(existing_question, indent=2)}

Admin's instruction: {instruction}

Apply the instruction and return the FULL updated question as a single JSON
object in the same shape as the current question above. Keep the same
"question_type" unless the instruction explicitly asks to change it.
{NOTATION_RULES}
Per-type field rules:
- multiple_choice: exactly 4 entries in "options"; exactly one correct
  answer given as "correct_option_index" (0-based index into options).
- multiple_select: exactly 4 entries in "options"; two or more correct
  answers listed in "correct_option_indices" (0-based indices).
- true_false: set "correct_boolean" to true or false; leave "options" empty.
- short_answer: 1-3 short acceptable answers in "expected_answers"; leave
  "options" empty.
- matching: provide 3-5 "match_pairs", each with a "left" term and its
  matching "right" definition; leave "options" empty.
- essay: leave "options" and every answer field empty; put a concise
  reference answer in "model_answer".
- Keep or refine the "explanation" field as appropriate.

Return only the JSON object described -- no markdown fences, no commentary,
no extra fields, no enclosing array.
"""


def _call_gemini_update_sync(prompt: str) -> _RawQuestion:
    """Same client/model setup as _call_gemini_sync, just against a single-
    object response_schema instead of list[_RawQuestion]."""
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError(
            "AI question generation requires the 'google-genai' package -- "
            "run `pip install google-genai` (or add it to requirements.txt "
            "and reinstall) and restart the server"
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
                response_schema=_RawQuestion,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
    except Exception as exc:
        logger.exception("Gemini single-question update call failed")
        raise RuntimeError(f"AI update request failed: {exc}") from exc

    parsed = getattr(response, "parsed", None)
    if parsed is not None:
        return parsed

    raw_text = (getattr(response, "text", None) or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", raw_text, flags=re.MULTILINE)
    cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE).strip()
    if not cleaned:
        raise RuntimeError("Gemini returned an empty response")
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Gemini did not return valid JSON: {exc}") from exc
    return _RawQuestion.model_validate(data)


async def regenerate_ai_question(
    existing: Dict,
    instruction: str,
    *,
    category: Optional[str] = None,
    difficulty: Optional[str] = None,
    tags: Optional[List[str]] = None,
) -> QuestionCreate:
    """Regenerates ONE question in place per a plain-English `instruction`,
    reusing the exact same per-type conversion/validation path as batch
    generation (_raw_to_question_create + validate_question_data).

    `existing` is the current question's fields in the same shape
    _RawQuestion expects (question_type/question_text/options/etc.) -- see
    app/services/ai_chat.py for how a Question row is turned into this.

    Raises RuntimeError for total failure (missing package/key, network
    error, unparsable output) and ValueError/HTTPException for a
    structurally-invalid result -- both are turned into a chat-visible
    error by the caller rather than silently keeping the old question.
    """
    prompt = _build_update_prompt(existing, instruction)
    raw = await run_in_threadpool(_call_gemini_update_sync, prompt)

    safe_difficulty = difficulty if difficulty in {"easy", "medium", "hard"} else "medium"
    # question_types intentionally covers every allowed type (not just the
    # question's current one) -- the instruction is allowed to change the
    # type, and _raw_to_question_create only needs this list to confirm
    # whatever type comes back is one we know how to handle.
    synthetic_request = AIGenerateRequest(
        subject=category or existing.get("category") or "General",
        difficulty=DifficultyLevel(safe_difficulty),
        question_count=1,
        question_types=sorted(ALLOWED_TYPES),
        category=category,
        tags=tags or [],
    )
    data = _raw_to_question_create(raw, synthetic_request)
    validate_question_data(data)
    return data


async def generate_ai_questions(
    request: AIGenerateRequest,
    academic_context: Optional[AcademicContext] = None,
) -> Tuple[List[QuestionCreate], List[str]]:
    """Calls Gemini off the event loop and returns
    (validated QuestionCreate drafts, human-readable skip reasons).

    `academic_context` is the AcademicContext returned by
    validate_academic_mapping() (see app/services/academic_mapping.py) --
    resolved Course/CourseOutcome names/descriptions for the optional
    course_id/co_code/topic/k_level/assessment_type fields on `request`.
    None (the default) renders no academic-mapping block in the prompt at
    all, so calling this without it behaves exactly as before those fields
    existed.

    Raises RuntimeError only for total failure (missing package/key,
    network error, or completely unparsable output) -- the caller (see
    app/routers/ai_admin.py) turns that into a 502. A single malformed
    question from the model never aborts the rest of the batch; it's
    recorded in `skipped` instead.
    """
    prompt = _build_prompt(request, academic_context)
    raw_questions = await run_in_threadpool(_call_gemini_sync, prompt)

    drafts: List[QuestionCreate] = []
    skipped: List[str] = []
    for idx, raw in enumerate(raw_questions[: request.question_count], start=1):
        try:
            data = _raw_to_question_create(raw, request)
            validate_question_data(data)
            drafts.append(data)
        except HTTPException as exc:
            skipped.append(f"Question {idx} ({raw.question_type or '?'}): {exc.detail}")
        except (ValueError, TypeError) as exc:
            skipped.append(f"Question {idx}: {exc}")
    return drafts, skipped


async def generate_ai_questions_stream(
    request: AIGenerateRequest,
    academic_context: Optional[AcademicContext] = None,
) -> AsyncIterator[Tuple[str, object]]:
    """Streaming counterpart to generate_ai_questions.

    Same `academic_context` contract as generate_ai_questions above --
    None renders no academic-mapping block in the prompt.

    Yields ("question", QuestionCreate) or ("skipped", reason: str) as soon
    as each raw question comes back from Gemini and is validated -- instead
    of buffering the whole batch and returning once at the end. The caller
    (see POST /admin/ai/generate/stream in app/routers/ai_admin.py) saves
    each question to the DB and pushes it to the client the moment it
    arrives here.

    _call_gemini_stream_sync is a blocking/sync generator (the google-genai
    SDK has no native asyncio streaming API), so it's run on a background
    thread that feeds an asyncio.Queue -- run_in_threadpool can't be used
    here since that awaits a single return value, not a stream of them.

    Raises RuntimeError only for total failure (missing package/key,
    network error, or a stream that dies mid-response), same contract as
    generate_ai_questions.
    """
    prompt = _build_stream_prompt(request, academic_context)
    loop = asyncio.get_event_loop()
    queue: "asyncio.Queue[Tuple[str, object]]" = asyncio.Queue()

    def worker() -> None:
        try:
            for raw in _call_gemini_stream_sync(prompt):
                loop.call_soon_threadsafe(queue.put_nowait, ("raw", raw))
        except Exception as exc:  # noqa: BLE001 -- forwarded to the async side
            loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, ("end", None))

    threading.Thread(target=worker, daemon=True).start()

    idx = 0
    while True:
        kind, payload = await queue.get()
        if kind == "end":
            return
        if kind == "error":
            logger.exception("Gemini streaming generation failed", exc_info=payload)
            raise RuntimeError(f"AI generation stream failed: {payload}") from payload

        idx += 1
        raw = payload  # a _RawQuestion
        try:
            data = _raw_to_question_create(raw, request)
            validate_question_data(data)
            yield ("question", data)
        except HTTPException as exc:
            yield ("skipped", f"Question {idx} ({raw.question_type or '?'}): {exc.detail}")
        except (ValueError, TypeError) as exc:
            yield ("skipped", f"Question {idx}: {exc}")
