"""LLM structured-extraction step for previous-year paper ingestion.

Takes one ParsedChunk (app/services/paper_parser.py) of raw extracted
paper text and asks Gemini -- the project's existing and only LLM
provider, same `google-genai` SDK / GEMINI_API_KEY / GEMINI_MODEL setup
already used by app/services/ai_question_generator.py and
app/services/syllabus_parser.py -- to pull out the questions it contains
as strict, schema-validated JSON.

This is extraction, not generation: the model is never asked to invent,
rewrite, solve, or grade anything -- only to transcribe what's already in
the chunk's text and classify subject/chapter/difficulty from
caller-supplied closed lists (or say it doesn't know). See
_build_extraction_prompt() for the exact rules given to the model, and
app/schemas/paper_extraction.py's validate_against_allowed() for the
second, non-LLM-trusting enforcement of the subject/chapter constraint.

Page-image fallback: when a chunk's page range overlaps one or more
pages upstream flagged as likely_scanned/likely_garbled (see
app/services/paper_ingestion.py's per-page info, and
app/services/paper_persistence.py's force_page_images option which can
flag every page), a rendered image of EACH such page
(app/services/paper_page_render.py) is attached to the same Gemini call
alongside the chunk's text, and the prompt is told to treat the images
as authoritative for anything on those pages where the text looks
unreliable. This is the STEP 7 "text extraction -> problem detected ->
render page -> send image" fallback -- triggered by the text-extraction-
time heuristics (or force_page_images), not a second confidence-
triggered pass (a low-confidence result the *first* pass still produces
after seeing the image(s) is left as needs_review=True same as any other
uncertain extraction, not retried again -- see the module docstring's
"OUT of scope" list below for why a reactive second pass isn't built
here). Renders every flagged page within a chunk's range (not just the
first) -- a multi-page chunk with more than one flagged page previously
only got the first page's image, silently leaving the rest text-only;
see extract_questions_from_chunk's docstring for why that undercounted
for force_page_images specifically.

Explicitly OUT of scope for this slice (same boundary as
paper_parser.py's docstring):
    - No AIQuestionBatch / Question rows are created here -- this module
      only returns validated Pydantic objects in memory.
    - No new API route.
    - No second AI provider -- google-genai only, matching the rest of
      the codebase.
    - No confidence-triggered *second* extraction pass (render an image
      only after seeing a low-confidence text-only result) -- only the
      pre-emptive, page-flag-triggered fallback described above. Worth
      revisiting if the page-level heuristics prove to miss real cases
      in practice.
"""
import json
import logging
import os
import re
import time
from typing import List, Optional, Set

from fastapi.concurrency import run_in_threadpool

from app.schemas.paper_extraction import (
    ExtractedQuestionsResponse,
    validate_against_allowed,
)
from app.services.paper_page_render import PageRenderError, render_page_to_png_bytes
from app.services.paper_parser import ParsedChunk

logger = logging.getLogger(__name__)

# Same env var / default as app/services/ai_question_generator.py --
# deliberately not a second config knob, so pointing the whole app at a
# different Gemini model is still one env var.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")


class PaperExtractionError(RuntimeError):
    """Raised for total extraction failure for a chunk -- missing
    package/API key, network error, or a response that couldn't be
    parsed/validated into ExtractedQuestionsResponse at all. Never raised
    for "the model was uncertain about a field" -- that's exactly what
    null + needs_review=True is for, not an error."""


def _build_extraction_prompt(
    chunk: ParsedChunk,
    *,
    exam_name: str,
    allowed_subjects: List[str],
    allowed_chapters: List[str],
    image_pages: Optional[List[int]] = None,
) -> str:
    subjects_list = ", ".join(allowed_subjects) if allowed_subjects else "(none supplied)"
    chapters_list = ", ".join(allowed_chapters) if allowed_chapters else "(none supplied)"
    page_hint = ""
    if chunk.start_page is not None:
        page_range = (
            str(chunk.start_page)
            if chunk.end_page in (None, chunk.start_page)
            else f"{chunk.start_page}-{chunk.end_page}"
        )
        page_hint = f"This excerpt was extracted from page(s) {page_range} of the source PDF.\n"

    image_note = ""
    if image_pages:
        pages_desc = ", ".join(str(p) for p in image_pages)
        plural = "s" if len(image_pages) > 1 else ""
        image_note = (
            f"\nImage{plural} of page{plural} {pages_desc} of the source PDF (in that "
            f"order) {'are' if len(image_pages) > 1 else 'is'} attached to this request, "
            f"because that page{plural}' extracted text layer looked unreliable "
            "-- either very little extractable text, characters/layout that suggest a "
            "broken/embedded font or scrambled reading order (common on equation-, "
            "formula-, or symbol-heavy pages such as fractions, exponents, subscripts, "
            "chemical structures, and bracketed expressions), OR a bordered List-I/"
            "List-II (or Column-I/Column-II) matching-question table, whose row "
            "alignment plain-text extraction is especially prone to scrambling when one "
            "column's cells span more than one line while the other column's don't -- "
            "a roman numeral can end up textually adjacent to the WRONG row's item/"
            "property purely from extraction order, producing a plausible-looking but "
            "wrong pairing. "
            f"For anything on page{plural} {pages_desc} where the text excerpt below looks "
            "garbled, out of order, incomplete, or is missing a symbol/equation, treat the "
            "corresponding image as the authoritative source instead -- read the equation/"
            "formula/notation directly off the image as it visually appears (correct "
            "fraction numerator/denominator placement -- write as \"a/b\" per rule 15 "
            "below, correct exponent/subscript attachment, correct bracket nesting), "
            "not from the possibly-reordered text excerpt. If a List-I/List-II or "
            "Column-I/Column-II table appears on one of these pages, re-derive EVERY "
            "row's pairing (which roman numeral/letter sits next to which item, and "
            "therefore which A-D answer-combination options are actually correct "
            "transcriptions) directly from the image's visual row alignment, not from "
            "the text excerpt's order -- do not assume the text below already has the "
            "rows in the right order just because it looks complete. This does NOT relax "
            "rules 2-11 below -- if something is still unclear even from the image, leave "
            "it null/omit it and set needs_review=true exactly as you would for unclear "
            "text; never invent from the image any more than you would from text.\n"
        )

    return f"""
You are transcribing and classifying questions from a real previous-year
exam paper. You are NOT a question generator here -- you are extracting
and classifying content that already exists in the text below.

Exam: {exam_name}
{page_hint}{image_note}
Source text (may contain OCR/extraction noise, page markers, or partial
formatting -- work only from what is actually present):
---
{chunk.text}
---

Allowed subjects (choose ONLY from this exact list, or use null):
{subjects_list}

Allowed chapters (choose ONLY from this exact list, or use null):
{chapters_list}

STRICT RULES -- read every one carefully:
1. Return structured data only, matching the requested schema exactly.
2. NEVER invent a subject. If the correct subject is not clearly
   determinable, or does not exactly match one of the allowed subjects
   above, set "subject" to null.
3. NEVER invent a chapter. If the correct chapter is not clearly
   determinable, or does not exactly match one of the allowed chapters
   above, set "chapter" to null.
4. "subject" must be copied verbatim from the allowed subjects list
   above, or null -- never a paraphrase, abbreviation, or a value not in
   that list.
5. "chapter" must be copied verbatim from the allowed chapters list
   above, or null -- never a paraphrase, abbreviation, or a value not in
   that list.
6. If you are uncertain about ANY field, set it to null and set
   "needs_review" to true. Do not guess to fill a field in.
7. Do NOT rewrite, paraphrase, correct, or clean up the original question
   text -- transcribe it as it appears in the source, including its
   original wording.
8. Do NOT reorder, renumber, merge, or drop answer options -- preserve
   the exact order the options appeared in the source text.
8a. NUMERICAL-VALUE / INTEGER-TYPE QUESTIONS -- many exams (JEE Main in
    particular) print a mix of two question formats: ordinary
    multiple-choice questions with lettered options (A/B/C/D...), AND
    numerical-value questions with NO options at all, where the
    candidate is meant to compute and fill in a plain number (these are
    usually grouped under a heading like "Section B", "Numerical Value
    Questions", or similar, and have no A/B/C/D choices printed anywhere
    near them -- just the question stem, sometimes followed by a blank
    answer box or line). A numerical-value question is STILL A REAL
    QUESTION and MUST be extracted exactly like any other one -- set
    "options" to an empty list ([]) for it rather than skipping it,
    inventing options for it, or treating the absence of options as a
    sign that it isn't a real/complete question. Do not filter these out
    just because they don't fit the usual lettered-option shape.
9. Do NOT invent text that is not present in the source (e.g. do not
   fill in a missing option, a cut-off sentence, or a diagram's content)
   -- if something is missing or illegible, leave it out or note it via
   "has_diagram"/"needs_review" rather than fabricating it.
10. Do NOT solve the question. Do not compute, derive, or figure out
    what the correct answer would be.
11. Do NOT include or assert any correct answer, and do not assume any
    option is correct -- this schema has no field for a correct answer
    for exactly this reason; do not add one.
12. "confidence_score" (0.0-1.0) reflects how confident you are in the
    ACCURACY of this transcription/classification, not any answer.
13. Set "has_diagram" to true if the question depends on a figure/image/
    diagram/graph that isn't reproducible as text.
13a. When "has_diagram" is true AND a page image is attached to this
    request (see below) covering the page the diagram is actually on,
    ALSO return "diagram_bbox": a 4-number bounding box
    [ymin, xmin, ymax, xmax] of just the figure/diagram itself (not the
    surrounding question text) within that page image, each value an
    integer 0-1000 normalized to that image's own width/height (0,0 is
    the image's top-left corner; 1000,1000 is its bottom-right corner) --
    and "diagram_page", the specific page number (matching one of the
    attached image page numbers) that box is relative to. Draw the box
    tightly around the figure's actual extent (axes/labels that are part
    of the figure included; the surrounding question text excluded). If
    no page image is attached at all, or you are not confident of the
    box's location, leave both "diagram_bbox" and "diagram_page" as null
    -- same "never guess" posture as rule 6 -- has_diagram alone (with
    no box) is still useful and is never a reason to invent coordinates.
14. "source_page_start"/"source_page_end" should reflect the page(s) this
    specific question appears on if you can tell from the text/page
    markers, otherwise null.
15. MATH/PHYSICS/CHEMISTRY NOTATION -- write it in plain text, since
    this platform has no formula renderer (no LaTeX, no MathML). This
    rule applies EQUALLY to "question_text" AND every option's "text" in
    "options" -- an option is just as likely to contain a fraction,
    exponent, or chemical formula as the question stem, and the same
    reconstruction rules below apply to both without exception.

    The source PDF typesets math as 2-D layout, not linear text: a
    fraction is a numerator stacked above a denominator with a horizontal
    bar (no literal "/" character exists anywhere in the PDF for it), an
    exponent is a raised digit, a subscript is a lowered one, and an
    infinity symbol, integral sign, summation sign, or Greek letter is
    its own glyph with no ASCII equivalent in the source at all -- none
    of this survives as plain text on its own. Reconstruct it using these
    exact conventions rather than dropping, blanking, or replacing it
    with a space/question-mark:
      - Fraction: "a/b" (a stacked numerator/denominator with bar becomes
        "a/b", not two disconnected numbers with no operator at all).
      - Exponent/power: "x^2", "x^(n+1)" -- parenthesize a multi-symbol
        exponent so it isn't misread as trailing text.
      - Subscript: "x_1", "a_n", "H_2O" when the source visually
        subscripts it (plain "H2O"/"H2SO4" without visual subscripting is
        also fine, exactly as printed).
      - Square root: "sqrt(x)"; nth root: "root(n)(x)".
      - Limit: "lim(x->a) f(x)"; derivative: "dy/dx", "d^2y/dx^2";
        integral: "integral(a to b) f(x) dx" or "∫ f(x) dx" (the ∫ glyph
        itself is fine to keep, since it's a single standard symbol, not
        a 2-D layout problem).
      - Summation/product: "Σ" / "Π" with limits written adjacent, e.g.
        "Σ(n=1 to N) a_n".
      - Permutation/combination: "nCr", "nPr", "C(n,r)", exactly as the
        source uses.
      - Vectors: keep an arrow/bold notation as printed, or write as
        "vector(A)" if the source's vector marking can't be represented
        with a plain arrow character.
      - Matrix: represent it row-by-row using square brackets, with each
        row comma-separated and rows separated by semicolons, e.g. a 3x3
        matrix becomes "[[a,b,c];[d,e,f];[g,h,i]]" (a 2x2 matrix becomes
        "[[a,b];[c,d]]"). If entries use subscript notation (a_11, a_12,
        a_21, ...), keep that same subscript convention from above for
        each entry. This is still a single-line transcription of a 2-D
        layout, same idea as the fraction rule above -- never drop a
        matrix's structure or collapse it into an ambiguous flat list of
        numbers with no bracket/row structure at all.
      - Chemical equilibrium/reaction arrows: "->", "<->", "⇌" -- keep
        whichever the source shows; do not collapse a reversible-reaction
        double arrow into a single arrow. Prefer the actual "⇌" symbol
        (rightwards/leftwards harpoons) for a genuine two-way equilibrium
        when the source uses it and you can read it reliably (including
        from an attached page image) -- only fall back to the ASCII
        "<->" when the proper symbol genuinely can't be determined from
        either the text or an image.
      - Rate/equilibrium constant labelling a reaction arrow: the source
        often prints a rate constant (k1, k2, k-1, Ka, Kc, etc.) as a
        small label positioned directly above (forward direction) and/or
        below (reverse direction) a reaction arrow, rather than inline
        with the reaction's own text -- this frequently extracts as a
        separate, disconnected line sitting near the reaction rather than
        part of it. Reattach it to the arrow it labels: write the
        constant(s) in parentheses immediately after that reaction line,
        e.g. a one-way step becomes "N2O2(g) + H2(g) -> N2O(g) + H2O(g)
        (k2, slow reaction)", and a two-way/equilibrium step with
        distinct forward/reverse constants becomes "2NO(g) ⇌ N2O2(g)
        (k1 forward, k-1 reverse, fast equilibrium)" -- using whichever
        arrow form the arrow-symbol rule above resolved to, not
        necessarily "<->". Never leave a rate-constant label as its own
        isolated line disconnected from the reaction it labels -- if it's
        genuinely unclear which reaction a given constant belongs to,
        keep the constant attached to your best-supported reading of it
        rather than dropping it, and set needs_review=true instead.
      - Ionic charge / oxidation state: "Fe^3+", "SO4^2-", "Na+" -- keep
        the charge attached via "^" as with any other exponent-position
        mark.
      - Keep every standard inline symbol exactly as printed and NEVER
        drop, blank, or silently omit one: parentheses (), brackets [],
        braces {{}}, +, −/-, ×/*, ÷, =, <, >, ≤, ≥, ≠, °, %, π, θ, φ, α,
        β, γ, λ, μ, ω, Δ, √, ±, →, ↔, ∞ (infinity), ∈, ∉, ∀, ∃, ∂, ∇, and
        chemical formula subscripts/coefficients (e.g. "H2SO4", "2NaOH",
        "CO2"). ∞ in particular must always be transcribed as the
        infinity symbol or the word "infinity" -- never dropped, and
        never silently turned into a blank/8/0.
      - This is transcription of what the source visually shows, NOT
        rewriting/inventing (rules 7/9 still apply) -- if you genuinely
        cannot tell what an expression says even from an attached image,
        leave the surrounding text intact and do not guess the unclear
        part; set needs_review=true instead of omitting or fabricating
        the whole expression.

GENERAL PRINCIPLE BEHIND RULES 16-18 BELOW -- VERTICAL LAYOUT -> LINE
BREAKS: whenever the source PDF uses vertical spacing/alignment to
visually separate distinct elements (list items, lettered/numbered
sub-steps, reaction/mechanism equations, or any other sequence of
discrete parts), that separation is meaningful and must be preserved as
a real newline ("\n") in "question_text" -- never compress it into one
flowing run-on sentence just because the extracted text layer lost the
vertical gaps. Rules 16-18 below give the exact per-case formatting;
treat this same principle as the fallback for any similar vertically-
separated construct they don't explicitly name.

16. MATCHING / LIST-I-LIST-II QUESTIONS -- when a question asks to match
    entries between two lists (phrases like "match the following",
    "match each entry in List-I to the correct entry in List-II", or
    two columns often labelled List-I/List-II, Column-I/Column-II, or
    List-A/List-B), the platform renders these as a two-column table,
    but ONLY if each list item is on its own line -- so "question_text"
    must NOT flatten the lists into one run-on paragraph the way the
    source PDF's layout might visually suggest. Structure it like this:
      - The introductory/setup sentence(s) (everything before the first
        list item) stay as ordinary prose, exactly as transcribed.
      - Immediately after that, insert a real newline ("\n") before the
        first list item, and another real newline between every
        subsequent item -- one item per line, no items sharing a line.
      - Keep each item's original label exactly as printed, in its
        original bracket/punctuation style (e.g. "(P)", "(a)", "(A)",
        "I."), immediately followed by that item's own text on the same
        line.
      - List every entry of the first list first, in its original order,
        then every entry of the second list, in its original order --
        never interleaved.
      - Do NOT invent or insert your own "List-I:"/"List-II:" or
        "Column A:"/"Column B:" header lines -- the display already
        labels the two columns; just the intro sentence(s) followed
        directly by the labelled item lines, one per line.
      - This is a formatting/line-break fix only -- rules 7-9 (never
        rewrite, reorder, or invent list-item text) still apply
        unchanged.
      - Always leave at least one plain space between the end of one
        list item's own text and the opening parenthesis of the next
        item's label, even where the source's column layout makes them
        look like they run together with no space at all -- never emit
        "...text(NextLabel)" glued together with zero space.

17. SEQUENTIAL SUB-STEPS -- separate from rule 16's List-I/List-II
    match tables: many questions (multi-step synthesis/reaction
    sequences, multi-part numerical problems) present a sequence of
    labelled sub-steps within a SINGLE item's own text, most often as
    lowercase roman numerals -- "i)", "ii)", "iii)", "iv)" and so on --
    but sometimes lettered -- "a)", "b)", "c)". A List-I entry can itself
    contain one of these (e.g. "(P) i) O3, Zn ii) aq. NaOH, Δ iii)
    ethylene glycol, PTSA"), or a whole question can be built from one
    without any List-I/List-II structure at all. Apply the exact same
    formatting fix as rule 16 to these: insert a real newline ("\n")
    before each sub-step label, one step per line, keeping each step's
    own original label exactly as printed -- never flatten a multi-step
    sequence into one run-on sentence just because the source's column
    layout visually squeezed it that way. Same caveat as rule 16: this
    is formatting only, rules 7-9 (never rewrite/reorder/invent) still
    apply unchanged, and it nests inside a List-I item's own line when
    that's where the sequence appears (the List-I label itself still
    starts that item's first line, exactly as rule 16 describes).

18. MULTI-STEP REACTION MECHANISMS -- when a question presents a
    sequence of mechanism/reaction steps (commonly introduced by a
    phrase like "which follows the mechanism given below:", followed by
    two or more separate chemical equations, typically each with its own
    rate constant per the rule above), format it as follows:

    a. The introductory sentence(s) ("Consider the following
       reaction... which follows the mechanism given below:") go on
       their own line(s), exactly as transcribed. Do not merge them
       into the first mechanism step's line.

    b. Each mechanism step gets its own line (real newline "\n") --
       same one-item-per-line principle as rules 16/17. Never merge
       two or more separate reaction-equation steps into one run-on
       sentence just because the source's vertical layout squeezed
       them close together.

    c. Any parenthetical descriptor printed alongside a step (e.g.
       "(fast equilibrium)", "(slow reaction)", "(fast reaction)") --
       together with that step's rate constant(s), per the rate-
       constant-labelling rule above -- stays attached to THAT same
       step's line, never merged into the next step's line or dropped.

    d. Preserve original mathematical/chemical notation on each step
       per rule 15 above -- in particular, equilibrium arrows (⇌) and
       one-way reaction arrows (->) should be transcribed as the source
       actually shows them, not silently normalized to a single arrow
       style across all steps.

    e. Any closing question text that follows the mechanism (e.g. "The
       order of the reaction is ___.") goes on its own separate
       trailing line -- do not fold it into the last mechanism step's
       line just because it appears close to it in the source.

    Same caveat as rules 16/17: this is formatting only, rules 7-9
    (never rewrite/reorder/invent) still apply unchanged.

Extract every question you can find in the source text above -- including
numerical-value/no-option questions per rule 8a -- do not skip any, and
do not extract anything that isn't a real question found in the text
(e.g. instructions, headers).

Return only the JSON object described by the response schema -- no
markdown fences, no commentary, no extra fields.
"""


# Retry policy for a rate-limited (429 RESOURCE_EXHAUSTED) Gemini call.
# Without this, a paper with enough chunks to cross the API key's
# requests-per-minute quota (the free tier's 15 RPM in particular -- a
# 75-question paper alone splits into roughly 8-15 chunks at MIN/MAX_
# QUESTIONS_PER_CHUNK, i.e. 8-15 Gemini calls for ONE paper) would
# previously just lose every chunk past the quota as a silently-dropped
# PaperExtractionError (see extract_questions_from_chunk's caller in
# app/services/paper_persistence.py, which continues past a failed chunk
# rather than aborting the whole paper) -- producing an inconsistent,
# incomplete question count that looks like a parsing bug but is really
# just an unretried rate limit. Retrying the SAME chunk after Gemini's
# own suggested delay turns that into "the parse takes a bit longer",
# not "some questions never show up".
_RATE_LIMIT_MAX_RETRIES = 5
# Used only when the API's own error didn't include a parseable
# RetryInfo.retryDelay (see _extract_retry_delay_seconds) -- a
# conservative default given the free tier's per-minute (not per-second)
# window, so a guessed wait is at least in the right order of magnitude.
_RATE_LIMIT_DEFAULT_DELAY_SECONDS = 20.0

_RETRY_DELAY_RE = re.compile(r"'retryDelay':\s*'(\d+(?:\.\d+)?)s'")


def _is_rate_limit_error(exc: Exception) -> bool:
    """True for a 429 RESOURCE_EXHAUSTED quota error -- checked on the
    stringified exception rather than a specific google-genai exception
    class, since different SDK versions have wrapped this error
    differently; the API's own error payload reliably contains both of
    these markers regardless of which exception type carries it."""
    text = str(exc)
    return "RESOURCE_EXHAUSTED" in text or text.lstrip().startswith("429")


def _extract_retry_delay_seconds(exc: Exception) -> float:
    """Pulls the API's own suggested RetryInfo.retryDelay (e.g. "31s")
    out of the stringified error when present, so a retry waits exactly
    as long as Gemini itself says to rather than guessing -- falls back
    to _RATE_LIMIT_DEFAULT_DELAY_SECONDS when the error didn't include
    one (a different/unexpected error shape, or an SDK version that
    formats it differently)."""
    match = _RETRY_DELAY_RE.search(str(exc))
    if match:
        try:
            return float(match.group(1))
        except ValueError:
            pass
    return _RATE_LIMIT_DEFAULT_DELAY_SECONDS


def _call_gemini_sync(prompt: str, image_bytes_list: Optional[List[bytes]] = None) -> ExtractedQuestionsResponse:
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError(
            "Paper extraction requires the 'google-genai' package -- "
            "run `pip install google-genai` (or add it to requirements.txt "
            "and reinstall) and restart the server"
        ) from exc

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set on the server")

    client = genai.Client(api_key=api_key, http_options={"timeout": 120000})

    # Multi-part content (image(s) + text) only when a page-image fallback
    # was actually attached -- see extract_questions_from_chunk. Plain
    # string content for the (overwhelmingly common) text-only case, same
    # call shape as before this fallback existed. Each flagged page's
    # image is its own Part, in page order, followed by the prompt.
    contents = prompt
    if image_bytes_list:
        contents = [
            types.Part.from_bytes(data=img, mime_type="image/png")
            for img in image_bytes_list
        ] + [prompt]

    response = None
    last_exc: Optional[Exception] = None
    # +1 for the initial attempt, so _RATE_LIMIT_MAX_RETRIES is genuinely
    # how many RETRIES happen (not how many total attempts).
    for attempt in range(1, _RATE_LIMIT_MAX_RETRIES + 2):
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=ExtractedQuestionsResponse,
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                ),
            )
            break
        except Exception as exc:  # network error, bad model name, quota, etc.
            last_exc = exc
            if _is_rate_limit_error(exc) and attempt <= _RATE_LIMIT_MAX_RETRIES:
                delay = _extract_retry_delay_seconds(exc)
                logger.warning(
                    "Gemini paper-extraction call rate-limited (attempt %d/%d), "
                    "retrying in %.1fs", attempt, _RATE_LIMIT_MAX_RETRIES + 1, delay,
                )
                time.sleep(delay)
                continue
            logger.exception("Gemini paper-extraction call failed")
            raise RuntimeError(f"AI extraction request failed: {exc}") from exc

    if response is None:
        # Every attempt was rate-limited, including the last retry.
        raise RuntimeError(
            f"AI extraction request failed after {_RATE_LIMIT_MAX_RETRIES} retries "
            f"(still rate-limited): {last_exc}"
        )

    parsed = getattr(response, "parsed", None)
    if parsed is not None:
        if isinstance(parsed, ExtractedQuestionsResponse):
            return parsed
        return ExtractedQuestionsResponse.model_validate(parsed)

    # Fallback for SDK/model combinations that don't honor response_schema
    # -- same strip-fences-then-parse approach as
    # app/services/ai_question_generator.py::_call_gemini_sync.
    raw_text = (getattr(response, "text", None) or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", raw_text, flags=re.MULTILINE)
    cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE).strip()
    if not cleaned:
        raise RuntimeError("Gemini returned an empty response")
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Gemini did not return valid JSON: {exc}") from exc
    return ExtractedQuestionsResponse.model_validate(data)


async def extract_questions_from_chunk(
    chunk: ParsedChunk,
    *,
    exam_name: str,
    allowed_subjects: List[str],
    allowed_chapters: List[str],
    pdf_path: Optional[str] = None,
    flagged_pages: Optional[Set[int]] = None,
) -> ExtractedQuestionsResponse:
    """Extracts and classifies the questions in one ParsedChunk via
    Gemini, returning a validated ExtractedQuestionsResponse.

    Inputs:
        chunk             -- one ParsedChunk from
                              app/services/paper_parser.py::chunk_text()
        exam_name         -- e.g. "NEET 2023" -- context only, never used
                              to fabricate content.
        allowed_subjects  -- closed list of subject values the model may
                              choose from (typically the exam's configured
                              subjects) -- anything else becomes null.
        allowed_chapters  -- closed list of chapter values the model may
                              choose from -- anything else becomes null.
        pdf_path          -- path to the paper's raw PDF on disk (see
                              ExamPaperSource.raw_pdf_path), needed to
                              render a page-image fallback. Omitted (None)
                              means the fallback is never attempted, even
                              if flagged_pages is given.
        flagged_pages     -- page numbers this paper's text extraction
                              flagged as likely_scanned/likely_garbled
                              (see app/services/paper_ingestion.py), or
                              every page when
                              paper_persistence.py::persist_parsed_paper
                              was called with force_page_images=True.
                              Every page in this chunk's range that's in
                              flagged_pages is rendered to an image and
                              attached to the Gemini call (not just the
                              first one found) -- see the module
                              docstring's "Page-image fallback" section
                              for the full rationale.

    Rules 1-14 (never invent subject/chapter, don't rewrite/solve/reorder,
    null+needs_review when uncertain, etc.) are enforced twice:
    1. In the prompt itself (_build_extraction_prompt).
    2. Independently of what the model actually returned, via
       app/schemas/paper_extraction.py::validate_against_allowed() and
       each ExtractedQuestion's own model_validator -- so a model that
       ignores the prompt still can't slip an unapproved subject/chapter
       past this function or leave needs_review incorrectly false on a
       structurally-incomplete question.

    Does NOT create any database rows -- returns the validated response
    only; persisting extracted questions as draft Question rows is a
    later slice.

    Raises PaperExtractionError for total failure (missing package/key,
    network error, or a response that couldn't be parsed/validated at
    all). Never raises just because individual questions came back
    incomplete/uncertain -- those are represented in the response with
    null fields and needs_review=True instead. A page-image render
    failure (PageRenderError) also never raises past this function -- it
    just logs and falls back to text-only extraction, since an unusable
    fallback image is not itself a reason to fail an otherwise-normal
    chunk.
    """
    if not chunk.text or not chunk.text.strip():
        raise PaperExtractionError("Cannot extract from an empty chunk")

    image_pages: List[int] = []
    if pdf_path and flagged_pages and chunk.start_page is not None:
        chunk_pages = range(chunk.start_page, (chunk.end_page or chunk.start_page) + 1)
        image_pages = [page_no for page_no in chunk_pages if page_no in flagged_pages]

    image_bytes_list: List[bytes] = []
    rendered_pages: List[int] = []
    for page_no in image_pages:
        try:
            image_bytes_list.append(
                await run_in_threadpool(render_page_to_png_bytes, pdf_path, page_no)
            )
            rendered_pages.append(page_no)
        except PageRenderError as exc:
            # One page's render failing doesn't abort the others -- this
            # chunk just proceeds with whichever pages DID render (down to
            # zero, i.e. fully text-only, if all of them failed).
            logger.warning(
                "Could not render page %s for chunk %d's image fallback, "
                "skipping just that page: %s", page_no, chunk.index, exc,
            )
    image_pages = rendered_pages

    prompt = _build_extraction_prompt(
        chunk,
        exam_name=exam_name,
        allowed_subjects=allowed_subjects,
        allowed_chapters=allowed_chapters,
        image_pages=image_pages,
    )

    try:
        response = await run_in_threadpool(_call_gemini_sync, prompt, image_bytes_list)
    except RuntimeError as exc:
        raise PaperExtractionError(str(exc)) from exc
    except Exception as exc:  # malformed structured output, etc.
        raise PaperExtractionError(f"Could not parse extraction response: {exc}") from exc

    response = validate_against_allowed(
        response,
        allowed_subjects=allowed_subjects,
        allowed_chapters=allowed_chapters,
    )

    # Backfill page info from the chunk itself when the model didn't
    # supply per-question pages -- this is NOT the model inventing
    # anything (rule 9): the chunk's page range is ground truth we
    # already have from PyMuPDF extraction (see paper_ingestion.py),
    # not a guess. Only fills in when the model left both null; a
    # model-supplied specific page (e.g. a question spanning only page 4
    # of a 3-5 chunk) is left as-is.
    for q in response.questions:
        if q.source_page_start is None and q.source_page_end is None:
            q.source_page_start = chunk.start_page
            q.source_page_end = chunk.end_page
        if image_pages:
            q.verified_with_image = True
        # Defensive, non-LLM-trusting check (same posture as
        # validate_against_allowed() above): a diagram_bbox is only ever
        # meaningful relative to a page image the model was actually
        # shown. Pydantic's own _diagram_fields_consistent validator
        # already clears the box when has_diagram is False, but it has
        # no way to know WHICH pages actually got an image attached --
        # only this function does. Clears both whenever diagram_page
        # isn't one of the pages really rendered and sent (covers the
        # model hallucinating a page number, or every image failing to
        # render -- image_pages is empty in that case), so
        # paper_persistence.py never attempts a crop against
        # coordinates the model invented for a page it never saw.
        if q.diagram_bbox is not None and q.diagram_page not in image_pages:
            q.diagram_bbox = None
            q.diagram_page = None

    logger.info(
        "Extracted %d question(s) from chunk %d (pages %s-%s), %d flagged needs_review%s",
        len(response.questions),
        chunk.index,
        chunk.start_page,
        chunk.end_page,
        sum(1 for q in response.questions if q.needs_review),
        f", image fallback used for page(s) {', '.join(map(str, image_pages))}" if image_pages else "",
    )
    return response
