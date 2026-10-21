"""Pydantic models for the structured-extraction step of previous-year
paper ingestion (app/services/paper_extraction.py).

These describe the JSON shape a Gemini call is asked to return for one
ParsedChunk (see app/services/paper_parser.py) -- NOT the eventual
Question ORM row. Turning a validated ExtractedQuestion into an actual
draft Question (options[]/correct_option/etc., app/models/quiz.py) is a
separate, later step (persisting to the DB is explicitly out of scope for
this slice).

Two layers of "never invent a subject/chapter" are enforced here:
    1. The prompt (see paper_extraction.py) tells the model the closed
       allowed_subjects/allowed_chapters lists and to return null rather
       than guess.
    2. field_validator on ExtractedQuestion re-checks that anyway (never
       trusts the model's output at face value) and forces
       subject/chapter to None + needs_review=True if the model returned
       anything outside the supplied list. This validator needs the
       allowed lists at validation time -- see validate_against_allowed()
       below, called explicitly by the caller after parsing the model's
       raw response, since Pydantic v2 field/model validators don't have
       a clean way to receive external context without ValidationInfo
       plumbing through every construction site (including the mocked
       tests).
"""
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

ALLOWED_DIFFICULTIES = {"easy", "medium", "hard"}
ALLOWED_OPTION_KEYS = {"A", "B", "C", "D", "E", "F"}


class ExtractedOption(BaseModel):
    """One answer option, exactly as it appeared in the source paper --
    key ("A"/"B"/"C"/"D") and text verbatim. Never reordered relative to
    the source (see the "do not change option ordering" rule) -- the
    list order on ExtractedQuestion.options IS the source order; `key` is
    just a label, not something callers should sort by.
    """

    key: str
    text: str

    @field_validator("key")
    @classmethod
    def _key_is_a_plausible_label(cls, v: str) -> str:
        v = (v or "").strip().upper()
        if not v:
            raise ValueError("option key must not be empty")
        return v

    @field_validator("text")
    @classmethod
    def _normalize_text(cls, v: str) -> str:
        # Deliberately NOT raising on blank text here (unlike the key
        # validator above) -- an empty option text is a real, fairly
        # common OCR/extraction gap (a faint/cut-off option on a scanned
        # or garbled page), and this model is validated as part of one
        # Gemini call's WHOLE response (ExtractedQuestionsResponse, see
        # app/services/paper_extraction.py). A pydantic ValidationError
        # raised here propagates all the way out of that single-shot
        # model_validate() call and discards EVERY question in the
        # response, not just the one with the blank option -- confirmed
        # in production logs as a chunk that lost 19 real questions to
        # 16 blank-option-text errors on just 4 of them. Leaving this
        # non-fatal and instead dropping/flagging the affected option at
        # the ExtractedQuestion level (see
        # ExtractedQuestion._drop_blank_options_and_flag_for_review
        # below) contains the damage to the one option/question actually
        # affected.
        return (v or "").strip()


class ExtractedQuestion(BaseModel):
    """One question as extracted (not rewritten, not solved, not graded)
    from a paper's text. Mirrors the JSON shape requested in the prompt
    field-for-field -- see _build_extraction_prompt() in
    paper_extraction.py.
    """

    question_number: Optional[int] = None
    question_text: str

    # Empty list, not a 4-item default -- extraction must reflect however
    # many options the source paper actually had (never padded/invented).
    options: List[ExtractedOption] = Field(default_factory=list)

    # Only ever a value from the caller-supplied allowed_subjects/
    # allowed_chapters lists, or None -- see validate_against_allowed().
    subject: Optional[str] = None
    chapter: Optional[str] = None

    difficulty: Optional[str] = None

    # 0.0-1.0 -- the model's own confidence in this extraction (text
    # clarity, whether options were legible, etc.), NOT correctness of
    # any answer, since no answer is ever asserted here (see "do not
    # assume an answer is correct" -- no correct_option/answer field
    # exists anywhere on this model).
    confidence_score: float = 0.0

    # Defaults to True -- flipped to False only when validation confirms
    # every required signal (text present, subject/chapter both matched
    # an allowed value, options non-empty, decent confidence) checks out.
    # Never trust the model to set this correctly on its own; see
    # validate_against_allowed().
    needs_review: bool = True

    has_diagram: bool = False

    # The diagram/figure's bounding box within the specific source-PDF
    # page IMAGE that was attached to the Gemini call (see "Page-image
    # fallback" in app/services/paper_extraction.py) -- [ymin, xmin,
    # ymax, xmax], each 0-1000, normalized to that page image's
    # dimensions (Gemini's own object-detection convention, so the
    # prompt can ask for it directly without inventing a new coordinate
    # scheme). Only ever meaningful alongside has_diagram=True AND a
    # diagram_page that was one of the page(s) actually rendered and
    # attached for this chunk -- the model has no way to give real
    # coordinates on a page it was never shown, so
    # extract_questions_from_chunk() clears both back to None whenever
    # diagram_page isn't one of the image_pages actually sent (never
    # trusted from the model's own say-so alone, same non-LLM-trusting-
    # at-face-value posture as subject/chapter above). None -- rather
    # than a guessed box -- means "no diagram found, or found but its
    # box couldn't be determined confidently": the caller (app/services/
    # paper_persistence.py) only attempts a crop when this is a real
    # 4-number list.
    diagram_bbox: Optional[List[float]] = None
    # The absolute source-PDF page number diagram_bbox's coordinates are
    # relative to -- required alongside diagram_bbox since a chunk can
    # span, and have images attached for, more than one page.
    diagram_page: Optional[int] = None

    source_page_start: Optional[int] = None
    source_page_end: Optional[int] = None

    # True when this question's chunk had a page-image attached to the
    # Gemini call as a fallback (see app/services/paper_extraction.py's
    # module docstring, "Page-image fallback") -- purely informational
    # provenance, never itself a reason to trust or distrust the
    # extraction more; needs_review already carries that signal.
    # Defaults False and is only ever set True by
    # extract_questions_from_chunk() after the call returns -- never
    # something the model itself reports.
    verified_with_image: bool = False

    @field_validator("question_text")
    @classmethod
    def _question_text_not_empty(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError("question_text must not be empty")
        return v

    @field_validator("difficulty")
    @classmethod
    def _difficulty_in_allowed_set(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v = v.strip().lower()
        if v not in ALLOWED_DIFFICULTIES:
            # An unrecognised difficulty is treated the same as "the model
            # didn't know" -- null it out rather than raising, since a bad
            # difficulty label shouldn't fail extraction of an otherwise-
            # good question; needs_review will already be True by default.
            return None
        return v

    @field_validator("confidence_score")
    @classmethod
    def _confidence_in_range(cls, v: float) -> float:
        if v is None:
            return 0.0
        return max(0.0, min(1.0, float(v)))

    @field_validator("diagram_bbox")
    @classmethod
    def _diagram_bbox_well_formed(cls, v: Optional[List[float]]) -> Optional[List[float]]:
        # A malformed/degenerate box is treated exactly like "the model
        # didn't give one" (None) rather than raising -- same posture as
        # _difficulty_in_allowed_set above: one bad field shouldn't fail
        # extraction of an otherwise-good question, and a missing crop is
        # a strictly smaller loss than losing the whole question.
        if v is None:
            return None
        if len(v) != 4:
            return None
        ymin, xmin, ymax, xmax = v
        if not all(0 <= c <= 1000 for c in v):
            return None
        if ymax <= ymin or xmax <= xmin:
            return None
        return [float(c) for c in v]

    @model_validator(mode="after")
    def _drop_blank_options_and_flag_for_review(self) -> "ExtractedQuestion":
        """Runs BEFORE _flag_for_review_when_incomplete below (Pydantic v2
        runs "after" model validators in declaration order): removes any
        option whose text came back blank (see ExtractedOption._normalize_text
        above for why that's allowed through at the field level instead of
        raising) rather than keeping an unusable empty-text option in the
        list -- a blank option is never a real answer choice worth
        persisting, and this is a drop, not an invention (rule 9 is about
        never fabricating content, not about discarding unusable content).

        Whenever this actually drops something, the question is flagged
        needs_review=True regardless of what else checks out -- a
        question missing one of its printed options is exactly the kind
        of thing a human should glance at before it's trusted, even if
        confidence_score/subject/chapter all looked fine.
        """
        original_count = len(self.options)
        if original_count:
            self.options = [opt for opt in self.options if opt.text]
            if len(self.options) != original_count:
                self.needs_review = True
        return self

    @model_validator(mode="after")
    def _diagram_fields_consistent(self) -> "ExtractedQuestion":
        """has_diagram=False means diagram_bbox/diagram_page are never
        meaningful, whatever the model put there -- and a box with no
        page to interpret it against is useless on its own. Cheap,
        Pydantic-level half of the same defensive posture as
        extract_questions_from_chunk()'s image_pages check (see
        diagram_bbox's own docstring above) -- this half doesn't need
        image_pages, that half does.
        """
        if not self.has_diagram:
            self.diagram_bbox = None
            self.diagram_page = None
        elif self.diagram_bbox is not None and self.diagram_page is None:
            self.diagram_bbox = None
        return self

    @model_validator(mode="after")
    def _flag_for_review_when_incomplete(self) -> "ExtractedQuestion":
        """Baseline needs_review logic that doesn't depend on the allowed
        subject/chapter lists (that part is validate_against_allowed()
        below, applied after this model is constructed). Anything
        structurally thin gets flagged regardless of what the model
        claimed for needs_review."""
        if (
            not self.options
            or self.subject is None
            or self.chapter is None
            or self.difficulty is None
            or self.confidence_score < 0.5
        ):
            self.needs_review = True
        return self


class ExtractedQuestionsResponse(BaseModel):
    """Top-level shape for one chunk's extraction call -- the exact
    {"questions": [...]} envelope requested in the prompt."""

    questions: List[ExtractedQuestion] = Field(default_factory=list)


def validate_against_allowed(
    response: ExtractedQuestionsResponse,
    *,
    allowed_subjects: List[str],
    allowed_chapters: List[str],
) -> ExtractedQuestionsResponse:
    """Second, authoritative enforcement of "never invent a subject/
    chapter" -- re-checks every question's subject/chapter against the
    caller-supplied allowed lists regardless of what the model returned
    or what the prompt asked for, and forces both to None (+
    needs_review=True) the instant either one doesn't match a supplied
    value exactly.

    Comparison is exact-string (post-strip), not fuzzy/case-insensitive --
    the allowed lists are the caller's authoritative taxonomy (e.g. the
    Exam's configured subjects/chapters), and a near-miss like "Physics "
    or "organic chemistry" vs "Organic Chemistry" is exactly the kind of
    silent substitution rule 2/3 exist to prevent; it's safer to flag it
    for a human than to guess which allowed value was "meant".

    Mutates and returns the same response object (Pydantic models here
    are not frozen) so callers can use either the return value or the
    object they passed in.
    """
    subject_set = {s.strip() for s in allowed_subjects if s and s.strip()}
    chapter_set = {c.strip() for c in allowed_chapters if c and c.strip()}

    for q in response.questions:
        if q.subject is not None and q.subject.strip() not in subject_set:
            q.subject = None
        if q.chapter is not None and q.chapter.strip() not in chapter_set:
            q.chapter = None
        if q.subject is None or q.chapter is None:
            q.needs_review = True

    return response
