"""Syllabus text -> Unit/Topic structure parsing.

Replaces the frontend's old `.split('-')` topic creation (still kept for
quick manual entry -- see AdminCourses.jsx) with a real parser for pasted
university syllabus text, e.g.:

    INTRODUCTION TO PROBLEM SOLVING AND C BASICS

    Introduction to C Language: structure of the C program, application of
    C Language (case studies) - data types - variables - operators and
    expressions - input and output operations - control flow using if and
    else statements.

Two parsing strategies, both producing the same (units, warnings) shape:

- parse_syllabus_deterministic(text) -- regex/heuristic based. Always
  available, no external dependency, and used as-is when use_ai=False AND
  as the fallback/hint source when AI parsing is requested.
- parse_syllabus_with_ai(units_hint) -- optional Gemini-assisted refinement
  of the *topics* within each deterministically-detected unit (unit
  detection itself stays deterministic -- far more reliable than trusting
  an LLM to also get unit boundaries right, and cheaper/faster since the
  prompt only has to solve the hard part: semantic topic splitting).

Recommended call flow (see POST /admin/courses/{id}/syllabus/parse in
app/routers/courses.py):

    raw text
      -> parse_syllabus_deterministic()          (always)
      -> parse_syllabus_with_ai(hint)             (only if use_ai=True)
      -> validate_and_clean_units()               (always, on whichever
                                                     result is used)
      -> SyllabusParseResponse (preview, NOT saved)

Nothing in this module writes to the database -- see the separate
POST /admin/courses/{id}/syllabus/save endpoint for that, which only
persists whatever units/topics the admin has reviewed and kept in the
preview UI.
"""
import json
import logging
import os
import re
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel

logger = logging.getLogger(__name__)

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

MAX_TOPIC_WORDS = 12  # a "topic" this long is probably an unsplit paragraph
MIN_TOPIC_CHARS = 3

# Connector/filler words that are never meaningful on their own (Requirement 5).
_STOPWORD_FRAGMENTS = {
    "and", "using", "of", "the", "a", "an", "with", "statements", "statement",
    "in", "on", "to", "for", "or", "vs", "etc", "techniques", "technique",
}

_LOWER_IN_TITLE = {
    "and", "of", "in", "on", "to", "or", "vs", "for", "the", "a", "an", "with", "using",
}

_UNIT_RE = re.compile(r"^\s*unit[\s\-]*([0-9ivxlc]+)\s*[:\.\-]?\s*(.*)$", re.IGNORECASE)

# "A and B of C" -> "C A", "C B"  (e.g. "Definition and Initialization of Strings")
_AND_OF_RE = re.compile(r"^([A-Za-z][\w']*) and ([A-Za-z][\w']*) of (.+)$", re.IGNORECASE)

# "Head Mod1 and Mod2" -> "Head Mod1", "Head Mod2"  (e.g. "Pointer operations and arithmetic")
_HEAD_AND_RE = re.compile(r"^([A-Za-z][\w']*) ([A-Za-z][\w']*) and ([A-Za-z][\w']*)$", re.IGNORECASE)

# "<phrase> (<parenthetical>)" -> two topics (Requirement covering case-study style asides)
_PAREN_RE = re.compile(r"^(.*?)\(([^)]+)\)\s*$")


# ── Small text helpers ──────────────────────────────────────────────────

def normalize_title(title: str) -> str:
    """Collapse whitespace + lowercase, for duplicate comparison
    (Requirement 10) -- "Data Types" / "data types" / " Data Types " all
    normalize to the same string."""
    return re.sub(r"\s+", " ", (title or "").strip()).lower()


def _smart_title_case(phrase: str) -> str:
    """Title-cases a phrase while leaving existing acronyms (C, DBMS, I/O)
    alone and lowercasing minor connector words unless they're first."""
    words = phrase.split()
    out = []
    for i, w in enumerate(words):
        core = w.strip(".,;:")
        if not core:
            continue
        if core.isupper() and len(core) <= 5:
            out.append(w)  # acronym, keep as-is
        elif i > 0 and core.lower() in _LOWER_IN_TITLE:
            out.append(core.lower())
        else:
            out.append(core[:1].upper() + core[1:])
    return " ".join(out)


def _is_meaningless(fragment: str) -> bool:
    f = fragment.strip().strip(".,;:").lower()
    if len(f) < MIN_TOPIC_CHARS:
        return True
    if f in _STOPWORD_FRAGMENTS:
        return True
    if not any(c.isalpha() for c in f):
        return True
    return False


# ── Semantic segment splitting (Requirements 2-5) ───────────────────────

def _split_segment(segment: str) -> List[str]:
    """Turns one dash/comma-delimited chunk of syllabus prose into one or
    more topic strings (title-cased, not yet deduped). This is the piece
    that replaces blind `.split('-')` -- it looks for the semantic
    patterns syllabi actually use (colon sub-lists, "X and Y of Z",
    "Head A and B", parenthetical asides, "A using B") instead of treating
    the whole segment as one topic or exploding every word."""
    seg = re.sub(r"\s+", " ", segment).strip(" -\u2013\u2014")
    if not seg:
        return []

    # Parenthetical aside, e.g. "application of C Language (case studies)"
    m = _PAREN_RE.match(seg)
    if m:
        main = m.group(1).strip(" -")
        paren = m.group(2).strip()
        results = _split_segment(main) if main else []
        if paren and not _is_meaningless(paren):
            # Prefix the aside with the nearest proper-noun-ish head from
            # `main` (its last 1-2 capitalized-looking words) if there is
            # one, so "C Language (case studies)" -> "C Language Case Studies"
            head_words = main.split()
            head = " ".join(head_words[-2:]) if len(head_words) >= 2 else main
            results.append(_smart_title_case(f"{head} {paren}"))
        return [r for r in results if r]

    # "A using B" -> two topics (drops the connector itself)
    if re.search(r"\busing\b", seg, re.IGNORECASE):
        left, right = re.split(r"\busing\b", seg, maxsplit=1, flags=re.IGNORECASE)
        parts = []
        if left.strip():
            parts.extend(_split_segment(left))
        if right.strip():
            parts.extend(_split_segment(right))
        if parts:
            return parts

    # "A and B of C" -> "C A", "C B"
    m = _AND_OF_RE.match(seg)
    if m:
        a, b, c = m.group(1), m.group(2), m.group(3).strip()
        return [_smart_title_case(f"{c} {a}"), _smart_title_case(f"{c} {b}")]

    # "Head Mod1 and Mod2" -> "Head Mod1", "Head Mod2"
    m = _HEAD_AND_RE.match(seg)
    if m:
        head, mod1, mod2 = m.group(1), m.group(2), m.group(3)
        return [_smart_title_case(f"{head} {mod1}"), _smart_title_case(f"{head} {mod2}")]

    return [_smart_title_case(seg)]


def _process_chunk(chunk: str) -> List[str]:
    """Recursively breaks one chunk of syllabus prose into topic strings,
    honoring the three list-separator styles syllabi actually mix
    together (Requirement 3): a colon introducing a sub-list, dashes
    separating top-level items, and commas separating a short flat list
    (e.g. "for, do, while, break, continue, switch statements"). Each
    branch recurses so a colon nested inside a later dash-segment (e.g.
    "Parameter Passing Techniques in Function: Pass by value, Pass by
    pointer" appearing after other dash-separated items) is still handled
    correctly instead of only the first colon in a sentence ever being
    recognized.
    """
    chunk = chunk.strip(" \u2013\u2014,-")
    if not chunk:
        return []

    if ":" in chunk:
        head, tail = chunk.split(":", 1)
        results: List[str] = []
        head = head.strip()
        if head and not _is_meaningless(head):
            results.append(_smart_title_case(head))
        results.extend(_process_chunk(tail))
        return results

    dash_parts = re.split(r"\s[-\u2013\u2014]\s", chunk)
    if len(dash_parts) > 1:
        results = []
        for part in dash_parts:
            results.extend(_process_chunk(part))
        return results

    if "," in chunk:
        comma_parts = [p.strip() for p in chunk.split(",") if p.strip()]
        # Only treat commas as a flat-list separator when every item is
        # short (a real list of terms) -- otherwise the comma is normal
        # prose punctuation (e.g. "structure of the program, application
        # of C") and each side still needs full segment-level splitting,
        # which _split_segment below (via the fallback) does not lose --
        # the two comma halves are simply passed through it together.
        if len(comma_parts) > 1 and all(len(p.split()) <= 6 for p in comma_parts):
            results = []
            for part in comma_parts:
                results.extend(_split_segment(part))
            return results

    return _split_segment(chunk)


def _extract_topics_from_text(body: str) -> List[str]:
    """Extracts topics from one unit's free-text body (already stripped of
    its heading line)."""
    topics: List[str] = []
    body = re.sub(r"\s+", " ", body).strip()
    if not body:
        return topics

    # Sentences first (a syllabus paragraph is usually several
    # colon/dash-delimited sentences run together).
    sentences = [s.strip() for s in re.split(r"(?<=[.;])\s+", body) if s.strip()]
    for sentence in sentences:
        sentence = sentence.rstrip(".;").strip()
        if not sentence:
            continue
        for t in _process_chunk(sentence):
            if t and not _is_meaningless(t):
                topics.append(t)

    return topics


# ── Unit-boundary detection (Requirement 1) ─────────────────────────────

def _looks_like_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 100 or s.endswith("."):
        return False
    letters = [c for c in s if c.isalpha()]
    if len(letters) < 4:
        return False
    if not all(c.isupper() for c in letters):
        return False
    return len(s.split()) >= 2


def parse_syllabus_deterministic(text: str) -> Tuple[List[Dict], List[str]]:
    """Splits raw syllabus text into units + topics without calling any AI.
    Returns (units, warnings) where each unit is
    {"unit_no": int, "title": str, "topics": [str, ...]}.
    """
    warnings: List[str] = []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]

    units: List[Dict] = []
    current: Optional[Dict] = None
    unit_no = 0

    for para in paragraphs:
        joined = " ".join(line.strip() for line in para.splitlines() if line.strip())

        m = _UNIT_RE.match(joined)
        is_heading = bool(m) or _looks_like_heading(joined)

        if is_heading:
            unit_no += 1
            title = (m.group(2).strip() if m and m.group(2).strip() else joined)
            current = {"unit_no": unit_no, "title": title, "_body": []}
            units.append(current)
        else:
            if current is None:
                unit_no += 1
                current = {"unit_no": unit_no, "title": f"Unit {unit_no}", "_body": []}
                units.append(current)
            current["_body"].append(joined)

    for unit in units:
        body = " ".join(unit.pop("_body"))
        topics = _extract_topics_from_text(body)
        unit["topics"] = topics
        if not topics:
            warnings.append(f"Unit {unit['unit_no']} ('{unit['title']}'): no topics detected")
        elif len(topics) > 25:
            warnings.append(
                f"Unit {unit['unit_no']} ('{unit['title']}'): {len(topics)} topics detected -- "
                "check for over-fragmentation"
            )

    if not units:
        warnings.append("Could not detect any unit headings or content in the supplied text")

    return units, warnings


# ── Validation (Requirement 7, applies to deterministic AND AI output) ──

def validate_and_clean_units(units: List[Dict]) -> Tuple[List[Dict], List[str]]:
    """Backend-side sanity pass -- never trusts parser/AI output as final.
    Drops empty/duplicate/meaningless entries, renumbers bad unit_no
    values, and returns human-readable warnings for anything it had to fix
    or drop."""
    warnings: List[str] = []
    cleaned: List[Dict] = []
    seen_unit_nos = set()
    next_auto_no = 1

    for raw_unit in units:
        title = (raw_unit.get("title") or "").strip()
        unit_no = raw_unit.get("unit_no")
        if not isinstance(unit_no, int) or unit_no < 1:
            warnings.append(f"Unit with invalid unit_no ({unit_no!r}) renumbered")
            unit_no = next_auto_no
        while unit_no in seen_unit_nos:
            unit_no += 1
        seen_unit_nos.add(unit_no)
        next_auto_no = max(next_auto_no, unit_no + 1)

        if not title:
            warnings.append(f"Unit {unit_no}: empty title dropped from preview")
            continue

        seen_topics = set()
        topics: List[str] = []
        for raw_topic in raw_unit.get("topics") or []:
            t = (raw_topic or "").strip()
            if not t:
                continue
            if _is_meaningless(t):
                warnings.append(f"Unit {unit_no}: dropped meaningless fragment '{t}'")
                continue
            if len(t.split()) > MAX_TOPIC_WORDS:
                warnings.append(
                    f"Unit {unit_no}: '{t[:40]}...' looks like an unsplit paragraph, kept as-is -- please edit"
                )
            norm = normalize_title(t)
            if norm in seen_topics:
                continue
            seen_topics.add(norm)
            topics.append(t)

        cleaned.append({"unit_no": unit_no, "title": title, "topics": topics})

    return cleaned, warnings


# ── AI-assisted refinement (Requirements 6, 14) ─────────────────────────

class GeminiQuotaError(RuntimeError):
    """Gemini rejected the request for quota/rate-limit reasons (HTTP 429 /
    RESOURCE_EXHAUSTED). Callers should fall back to the deterministic
    parse rather than surfacing a generic 500."""


class GeminiTimeoutError(RuntimeError):
    """The Gemini call didn't complete in time."""


class _AIUnit(BaseModel):
    unit_no: int = 0
    title: str = ""
    topics: List[str] = []


class _AIParseResult(BaseModel):
    units: List[_AIUnit] = []


def _build_ai_parse_prompt(units_hint: List[Dict]) -> str:
    hint_json = json.dumps(
        [{"unit_no": u["unit_no"], "title": u["title"], "raw_topics": u.get("topics", [])} for u in units_hint],
        indent=2,
    )
    return f"""
You are refining the TOPIC extraction for a university course syllabus that
has already been split into units by a deterministic parser. Do NOT change
unit_no or unit title. Do NOT merge or reorder units.

For each unit below, `raw_topics` is a first-pass, purely rule-based
extraction from the syllabus prose and may contain topics that are too
coarse (a whole sentence lumped into one topic), too fragmented (single
meaningless words), duplicated, or oddly worded. Rewrite each unit's topic
list into clean, concise, student-facing topic titles that a professor
would recognize as real syllabus topics:

- Split any topic that is really a full sentence/paragraph into its
  distinct sub-topics.
- Merge/drop meaningless fragments (e.g. "and", "using", "of", "statements"
  on their own).
- Remove duplicates (case/whitespace-insensitive).
- Keep topic titles short (a few words), in Title Case.
- Preserve the technical meaning -- do not invent topics that aren't
  implied by raw_topics.
- Aim for roughly the same number of topics as raw_topics per unit unless
  raw_topics is clearly one giant unsplit block or clearly over-fragmented.

Units (JSON):
{hint_json}

Return only JSON matching this shape, no markdown fences, no commentary:
{{"units": [{{"unit_no": 1, "title": "...", "topics": ["...", "..."]}}]}}
"""


def _call_gemini_parse_sync(prompt: str) -> _AIParseResult:
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError(
            "Syllabus AI parsing requires the 'google-genai' package -- "
            "run `pip install google-genai` and restart the server"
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
                response_mime_type="application/json",
                response_schema=_AIParseResult,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
    except Exception as exc:  # network error, bad model name, quota, timeout, etc.
        msg = str(exc)
        if "429" in msg or "RESOURCE_EXHAUSTED" in msg or "quota" in msg.lower():
            raise GeminiQuotaError(f"Gemini quota exceeded: {exc}") from exc
        if "timeout" in msg.lower() or "deadline" in msg.lower():
            raise GeminiTimeoutError(f"Gemini request timed out: {exc}") from exc
        logger.exception("Gemini syllabus parse call failed")
        raise RuntimeError(f"AI syllabus parsing failed: {exc}") from exc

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
    return _AIParseResult.model_validate(data)


async def parse_syllabus_with_ai(units_hint: List[Dict]) -> Tuple[List[Dict], List[str]]:
    """Refines the topics of an already unit-split deterministic parse via
    Gemini. Raises GeminiQuotaError / GeminiTimeoutError / RuntimeError on
    total failure -- the router catches these and falls back to the
    deterministic result rather than failing the whole request."""
    from fastapi.concurrency import run_in_threadpool

    if not units_hint:
        return [], []

    prompt = _build_ai_parse_prompt(units_hint)
    result = await run_in_threadpool(_call_gemini_parse_sync, prompt)

    warnings: List[str] = []
    by_no = {u["unit_no"]: u for u in units_hint}
    out_units: List[Dict] = []
    seen_no = set()

    for ai_unit in result.units:
        hint = by_no.get(ai_unit.unit_no)
        if hint is None:
            warnings.append(f"AI returned unknown unit_no {ai_unit.unit_no}, ignored")
            continue
        seen_no.add(ai_unit.unit_no)
        topics = [t for t in ai_unit.topics if t and t.strip()]
        if not topics:
            # AI gave nothing usable for this unit -- keep the deterministic
            # topics instead of silently emptying it.
            topics = hint.get("topics", [])
            warnings.append(f"Unit {ai_unit.unit_no}: AI returned no topics, kept deterministic parse")
        out_units.append({
            "unit_no": ai_unit.unit_no,
            "title": hint["title"],  # unit title is never AI-authored
            "topics": topics,
        })

    # Any unit the AI dropped entirely falls back to its deterministic parse.
    for no, hint in by_no.items():
        if no not in seen_no:
            warnings.append(f"Unit {no}: AI omitted this unit, kept deterministic parse")
            out_units.append(hint)

    out_units.sort(key=lambda u: u["unit_no"])
    return out_units, warnings
