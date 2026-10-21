"""Pydantic schemas for previous-year paper ingestion
(app/routers/paper_ingestion.py, app/models/paper_source.py).
"""
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator


class ExamPaperSourceCreate(BaseModel):
    """The admin either pastes a public PDF URL directly, or picks one
    from discovery-search results (a later slice) -- either way it lands
    here as a plain URL. source_url is never treated as trusted/safe
    until fetch_pdf() has actually validated its content-type and size
    (see app/services/paper_ingestion.py)."""
    exam_id: int
    exam_subject_id: Optional[int] = None
    year: int = Field(ge=1990, le=2100)
    shift: Optional[str] = None
    title: Optional[str] = None
    source_url: str
    answer_key_url: Optional[str] = None

    @field_validator("source_url", "answer_key_url")
    @classmethod
    def _must_be_http_url(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not (v.startswith("http://") or v.startswith("https://")):
            raise ValueError("Must be a public http(s) URL")
        return v


class ExamPaperSourceOut(BaseModel):
    id: int
    exam_id: int
    exam_subject_id: Optional[int] = None
    year: int
    shift: Optional[str] = None
    title: Optional[str] = None
    source_url: str
    source_domain: Optional[str] = None
    answer_key_url: Optional[str] = None
    status: str
    error_message: Optional[str] = None
    fetched_at: Optional[datetime] = None
    parsed_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True


class AutoImportSourceOut(BaseModel):
    """One exam that has a registered automatic-import adapter (see
    app/services/exam_sources/__init__.py::ADAPTERS) -- what GET
    /admin/papers/auto-import/sources returns, so the Super Admin
    frontend can show the "Start Automatic Import" panel only for exams
    that actually have one, instead of guessing from the exam list
    alone. An exam missing from this list simply has no automatic
    resolver yet -- the existing manual "Register Paper" (paste a URL)
    flow remains the only option for it.
    """
    exam_id: int
    exam_slug: str
    exam_name: str


class AutoImportRequest(BaseModel):
    """Body for POST /admin/papers/auto-import -- the Super Admin picks
    only Exam + Year (see AutoImportSourceOut above for which exams are
    eligible); everything else (finding the official PDF(s), validating
    them, registering them) happens server-side via that exam's adapter.
    """
    exam_id: int
    year: int = Field(ge=1990, le=2100)


class AutoImportResponse(BaseModel):
    """Summary of one POST /admin/papers/auto-import call. `papers` are
    the registered ExamPaperSource rows (status="discovered" or further
    along if this exam/year was already imported before) -- fetching and
    parsing continue in the background after this response returns; the
    frontend polls GET /admin/papers/{id} (or re-lists) to watch each
    paper's status advance, same as it already does after a manual
    fetch/parse.
    """
    exam_id: int
    year: int
    papers: List[ExamPaperSourceOut]


class AutoImportBulkRequest(BaseModel):
    """Body for POST /admin/papers/auto-import/bulk -- the Super Admin
    picks only Exam + a year RANGE (defaulting to the widest sensible
    range if omitted), instead of triggering one year at a time via
    AutoImportRequest. Every year in [start_year, end_year] is resolved
    against that exam's adapter, registered, and scheduled for
    background fetch+parse in one call -- see
    app/services/auto_import.py::resolve_and_register_range.
    """
    exam_id: int
    start_year: int = Field(ge=1990, le=2100)
    end_year: int = Field(ge=1990, le=2100)

    @field_validator("end_year")
    @classmethod
    def _end_not_before_start(cls, v: int, info):
        start = info.data.get("start_year")
        if start is not None and v < start:
            raise ValueError("end_year must be >= start_year")
        return v


class AutoImportBulkResponse(BaseModel):
    """Summary of one POST /admin/papers/auto-import/bulk call -- same
    shape/semantics as AutoImportResponse, just across the whole range
    rather than one year.
    """
    exam_id: int
    start_year: int
    end_year: int
    papers: List[ExamPaperSourceOut]


class ParsePaperRequest(BaseModel):
    """Optional body for POST /admin/papers/{id}/parse.

    allowed_chapters is the closed chapter list this paper's questions
    may be classified against -- see the "Known gap" note on
    app/services/paper_persistence.py::persist_parsed_paper: there is no
    Chapter/taxonomy table anywhere in this project yet, so (unlike
    subject, which is resolved automatically from the existing
    ExamSubject table) the admin supplies the allowed chapter list by
    hand. Omitted/empty means every question's chapter comes back null
    with needs_review=True -- the safe default already enforced two
    layers deep in app/schemas/paper_extraction.py -- never an invented
    chapter.

    force_page_images: when True, every chunk's Gemini call gets its
    covering page(s) rendered to an image and attached, not just pages
    that tripped the likely_scanned/likely_garbled text-quality heuristic
    (app/services/paper_ingestion.py). That heuristic only catches decode
    failures (replacement chars / Private-Use-Area glyphs) -- it does NOT
    catch a page whose characters all decoded correctly but whose reading
    ORDER is scrambled, which is exactly what typeset math/physics/
    chemistry content (fractions, exponents, subscripts laid out as
    individually-positioned glyphs, not flowing text) does to PyMuPDF's
    plain-text extraction. Set this for papers where the extracted text
    shows valid-looking but out-of-order fragments around equations --
    it costs one extra Gemini image per affected page but sidesteps the
    text layer's reading-order problem entirely. Defaults False since the
    extra image cost is only worth it for formula-heavy subjects.
    """
    allowed_chapters: Optional[List[str]] = None
    force_page_images: bool = False


class AnswerKeyEntryIn(BaseModel):
    """One line of an official answer key, as posted to
    POST /admin/papers/{paper_id}/answer-key.

    Structured rather than free text on purpose: turning an answer-key
    PDF's raw text into (subject, number, option) triples is itself a
    guess-prone parsing step, and doing it server-side would put an
    inferred mapping behind the answer_source="official_key" label --
    the exact thing that label is supposed to rule out. The admin (or the
    review UI) supplies an explicit mapping; this endpoint only ever
    confirms it against real questions.

    subject is optional for a single-subject paper, where an answer key
    rarely repeats it on every line. On a mixed-subject booklet it is
    required in practice: a subject-less entry is only applied when its
    question number belongs to exactly one subject in the paper,
    otherwise it matches nothing (see _resolve_entry in
    app/services/answer_key_matching.py).
    """
    question_number: int = Field(ge=1)
    option: str
    subject: Optional[str] = None


class ApplyAnswerKeyRequest(BaseModel):
    entries: List[AnswerKeyEntryIn] = Field(default_factory=list)

    @field_validator("entries")
    @classmethod
    def _entries_not_empty(cls, v: List[AnswerKeyEntryIn]) -> List[AnswerKeyEntryIn]:
        if not v:
            raise ValueError("At least one answer key entry is required")
        return v


class ApplyAnswerKeyResponse(BaseModel):
    """Summary of one POST /admin/papers/{id}/answer-key call.

    matched   -- questions that got a verified correct_option and
                 answer_source="official_key"
    unmatched -- questions this key did NOT resolve: left with whatever
                 correct_option they already had (never invented) and
                 flagged needs_review. Expected to be non-zero on a real
                 paper whose key includes multiple-correct ("A, C"),
                 integer ("105") or numeric-range ("[1.15 to 1.25]")
                 answers, none of which a single correct_option can
                 represent -- those are deliberately left unmatched
                 rather than truncated to their first letter.
    total     -- questions considered (those with a known question
                 number; order_index == 0 rows are never touched).
    """
    paper_id: int
    matched: int
    unmatched: int
    total: int


class AutoExtractAnswerKeyRequest(BaseModel):
    """Optional body for POST /admin/papers/{paper_id}/answer-key/auto-extract.

    tail_page_count only matters when this paper's own text has no
    "Answer Key" heading to anchor on (see
    app/services/answer_key_extraction.py::_locate_answer_key_section) --
    it's how many trailing pages of the paper's own extracted text get
    sent to Gemini as the fallback guess. Omitted uses that module's own
    DEFAULT_TAIL_PAGE_COUNT. Ignored entirely when a heading IS found,
    since that locates the section itself rather than guessing by page
    count.
    """
    tail_page_count: Optional[int] = Field(default=None, ge=1, le=20)


class AutoExtractAnswerKeyResponse(BaseModel):
    """Summary of one POST /admin/papers/{paper_id}/answer-key/auto-extract
    call -- same matched/unmatched/total vocabulary as
    ApplyAnswerKeyResponse (the manual-entry endpoint this reuses under
    the hood), plus the transcription step's own diagnostics.

    key_found          -- whether Gemini judged the located section to
                           actually be a real answer-key table at all.
                           False (with entries_extracted/matched/
                           unmatched/total all 0) means nothing was
                           applied -- not a failure, just "couldn't find
                           one in this paper's own text"; the admin can
                           still use POST /answer-key with hand-typed
                           entries instead.
    entries_extracted  -- how many (subject, question_number, answer)
                           rows Gemini transcribed, before matching.
    located_via        -- "heading" (an "Answer Key"-style heading was
                           found and used) or "tail_pages" (fallback: the
                           last few pages of the paper's own text).
    pages_used         -- which source-PDF page number(s) were sent for
                           transcription, when known.
    matched/unmatched/total -- identical meaning to ApplyAnswerKeyResponse.
    """
    paper_id: int
    key_found: bool
    entries_extracted: int
    located_via: str
    pages_used: List[int] = Field(default_factory=list)
    matched: int
    unmatched: int
    total: int


class PaperQuestionOut(BaseModel):
    """One paper-ingested draft/approved Question, shaped for the Super
    Admin paper review screen (GET /admin/papers/{paper_id}/questions).

    Deliberately a narrower, review-specific read shape rather than
    reusing QuestionOut/QuestionOutWithAnswer as-is: this surfaces a few
    fields those don't expose at all -- confidence_score and
    answer_source (both already persisted on Question, see
    app/models/quiz.py -- just never serialized anywhere until now) --
    without changing what any other, unrelated screen already receives
    from those shared schemas.

    subject/chapter are Question.category/topic under the hood (see the
    existing convention documented on app/services/paper_persistence.py)
    -- exposed here under their paper-review names since that's the
    vocabulary this screen/task uses, via the `category`/`topic` aliases
    kept as the actual field names so `Question.__dict__` still populates
    them directly (from_attributes).
    """
    id: int
    paper_source_id: Optional[int] = None
    generation_batch_id: Optional[int] = None
    # The paper's own question number (see Question.order_index's reuse
    # for this, documented in build_question_kwargs) -- 0 means the
    # parser couldn't determine one.
    order_index: int = 0
    text: str
    options: List[str] = Field(default_factory=list)
    correct_option: Optional[int] = None
    category: Optional[str] = None  # subject
    topic: Optional[str] = None     # chapter
    difficulty: Optional[str] = None
    confidence_score: Optional[float] = None
    answer_source: str = "manual"
    status: str = "draft"
    tags: List[str] = Field(default_factory=list)
    # Page(s) of the source PDF this question was extracted from, when
    # known -- lets the review screen link to "{paper.source_url}#page=N"
    # (a plain PDF URL fragment, so this needs no dedicated file-serving
    # endpoint). Null for anything the parser couldn't place a page for.
    source_page_start: Optional[int] = None
    source_page_end: Optional[int] = None
    # Set when app/services/paper_persistence.py::_attach_diagram_image
    # successfully cropped a diagram out of the source PDF and uploaded
    # it to ImageKit (see ExtractedQuestion.diagram_bbox/diagram_page in
    # app/schemas/paper_extraction.py for how the crop region is
    # determined). None whenever no diagram was found, the crop/upload
    # failed, or -- for a "has_diagram" tagged question with no image --
    # the page it's on was never rendered as an image in the first
    # place: the review screen should still fall back to its existing
    # "has_diagram" tag + source_page_start link to the PDF in that case.
    image_url: Optional[str] = None

    class Config:
        from_attributes = True


class PaperQuestionUpdate(BaseModel):
    """Partial update for one paper-ingested draft question -- only the
    fields the Super Admin review screen actually edits (question text,
    options, correct answer, subject, chapter, difficulty). Deliberately
    narrower than QuestionCreate (used by the AI Question Generator's own
    draft-edit endpoint) so saving a review edit here can never blank out
    a field this screen doesn't show -- every field is optional and only
    ever applied when explicitly provided (see PUT
    /admin/papers/{paper_id}/questions/{question_id}, which uses
    model_dump(exclude_unset=True)).
    """
    text: Optional[str] = None
    options: Optional[List[str]] = None
    correct_option: Optional[int] = None
    category: Optional[str] = None  # subject
    topic: Optional[str] = None     # chapter
    difficulty: Optional[str] = None

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.strip():
            raise ValueError("Question text cannot be blank")
        return v

    @field_validator("options")
    @classmethod
    def _options_valid(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return v
        if len(v) < 2:
            raise ValueError("At least 2 options are required")
        if any(not o.strip() for o in v):
            raise ValueError("Options cannot be empty")
        return v


class DiscardDraftQuestionsResponse(BaseModel):
    """Summary of one DELETE /admin/papers/{id}/questions/drafts call.

    Exists specifically to unblock a clean re-parse: is_duplicate() in
    app/services/paper_persistence.py matches an incoming extraction
    against EVERY existing Question row for a paper (draft or approved)
    by (subject, question_number) -- so a bad early draft (e.g. one
    extracted before force_page_images/the notation rules existed) is
    never overwritten by a better re-parse; it's silently treated as
    "already have this one" and the corrected version is dropped. This
    endpoint clears the bad drafts out of the way first so the next
    POST /{id}/parse call actually creates fresh ones instead of skipping
    them as duplicates.

    Only ever touches status="draft" rows -- an already-approved question
    is real, reviewed content and is never deleted by this route; if an
    approved question also needs correcting, that's a manual edit via PUT
    /{paper_id}/questions/{question_id}, not a bulk discard.
    """
    paper_id: int
    discarded_count: int


class ParsePaperResponse(BaseModel):
    """Summary of one POST /admin/papers/{id}/parse call.

    Field names deliberately mirror the vocabulary already used elsewhere
    in this project rather than inventing a parallel one:
        - status           -- same three-value AIQuestionBatch.status
                               convention ("completed"/"partial"/"failed")
                               already used by AI-generation batches.
        - created_questions -- same idea as AIQuestionBatch.generated_count.
        - duplicate_questions -- questions this run's extraction re-found
                               that were already persisted for this paper
                               (see is_duplicate() in
                               app/services/paper_persistence.py) --
                               skipped, not created, and not a failure.
        - chunk_errors      -- one entry per chunk whose own extraction
                               call failed outright (network/parsing
                               error) -- see PersistResult.chunk_errors.
                               A failed chunk's questions are simply
                               missing from total_questions (nothing was
                               extracted to count), not represented as
                               synthetic "failed question" entries, since
                               this pipeline has no way to know how many
                               questions a chunk it couldn't read
                               actually contained.
    """
    paper_id: int
    batch_id: Optional[int] = None
    status: str
    total_questions: int
    created_questions: int
    needs_review: int
    duplicate_questions: int
    chunk_errors: List[str] = Field(default_factory=list)
    error_message: Optional[str] = None
