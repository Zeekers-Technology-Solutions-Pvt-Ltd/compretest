"""ExamPaperSource -- the audit/ingestion record for one previous-year
question paper pulled from a public source (an official exam board's
website, or another publicly-hosted mirror of that same public PDF).

This is deliberately a *separate* table from Question/AIQuestionBatch --
it exists purely to answer "where did this content come from and when",
which matters both for the admin review UI (show the source page image /
PDF next to the OCR'd question) and as a durable compliance record (see
source_url / source_domain / fetched_at below). Nothing here is shown to
students -- see Quiz.paper_type == PaperType.previous_year /
Question.answer_source for the student- and grading-facing side.

Lifecycle (status column):
    discovered  -- a candidate URL was found (search) or entered by hand,
                   nothing fetched yet
    fetching    -- download in progress
    fetched     -- raw PDF saved to raw_pdf_path, ready to parse
    parsing     -- OCR/text-extraction + Gemini structured-extraction in
                   progress (see app/services/paper_ingestion.py, next slice)
    parsed      -- questions have been created as draft Question rows,
                   linked via AIQuestionBatch (source="paper_ocr",
                   paper_source_id=this row's id) and Question.paper_source_id
    review      -- admin is actively reviewing/editing the drafts (informational
                   only -- the Question.status draft/approved split is what
                   actually gates publishing, same as AI-generated questions)
    published   -- the batch has been published as a real Quiz
                   (paper_type=previous_year) via the existing
                   publish_batch_as_quiz() flow
    failed      -- fetch or parse failed; see error_message

Never auto-advances past "fetched" on its own -- every state change is a
deliberate admin action (or the parse job it triggered), so a stuck/failed
row is always visible and re-triggerable rather than silently retried.
"""
from sqlalchemy import (
    Column, Integer, String, Text, ForeignKey, DateTime,
)
from sqlalchemy.orm import relationship

from app.database import Base
from app.models.quiz import now_ist


class ExamPaperSource(Base):
    __tablename__ = "exam_paper_sources"

    id = Column(Integer, primary_key=True, index=True)

    # The admin who initiated discovery/fetch for this paper -- same
    # denormalized owner_id/organization_id pattern used everywhere else
    # in app/models/quiz.py (Quiz.owner_id, AIQuestionBatch.owner_id...),
    # so the existing scope_owned() RBAC helper (app/services/rbac.py)
    # works on this table unchanged.
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)

    # Which exam/subject this paper belongs to -- exam_subject_id is
    # nullable because a full mock paper (e.g. NEET's combined
    # Physics+Chemistry+Biology booklet) isn't a single subject; subject
    # tagging happens per-Question instead once parsed (see
    # Question.subject_id -- not yet a column, subject assignment for now
    # goes through Question.category/tags same as AI-generated questions;
    # a dedicated FK is a follow-up once the parser slice is built).
    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)
    exam_subject_id = Column(Integer, ForeignKey("exam_subjects.id", ondelete="SET NULL"), nullable=True, index=True)

    year = Column(Integer, nullable=False)
    # e.g. "Shift 1", "Morning Shift" -- many exams (NEET, JEE) run
    # multiple shifts per year with different papers. Null when the exam
    # only has one sitting for that year.
    shift = Column(String, nullable=True)
    # Display title for the admin ingestion list, e.g.
    # "NEET 2023 Question Paper (Shift 1)". Free text, not derived.
    title = Column(String, nullable=True)

    # The public URL the admin selected (from search results, or pasted
    # directly) -- always a normal publicly-servable page/file, never a
    # private/authenticated API. source_domain is a denormalized copy for
    # fast display in the ingestion list without re-parsing the URL every
    # render.
    source_url = Column(Text, nullable=False)
    source_domain = Column(String, nullable=True)
    # A separate official answer key PDF, when the admin has one -- lets
    # the parser mark correct answers as answer_source="official_key"
    # (see Question.answer_source) instead of an unverified LLM guess.
    answer_key_url = Column(Text, nullable=True)

    # Local/blob storage paths once fetched -- populated by
    # app/services/paper_ingestion.py (next slice). Nullable until the
    # fetch step actually runs.
    raw_pdf_path = Column(String, nullable=True)
    answer_key_pdf_path = Column(String, nullable=True)
    # Plain-text extraction of the PDF (OCR or direct text layer),
    # persisted so a parse can be re-run/tuned later without re-fetching
    # or re-OCRing the source PDF.
    extracted_text_path = Column(String, nullable=True)

    status = Column(String, nullable=False, default="discovered", server_default="discovered")
    error_message = Column(Text, nullable=True)

    fetched_at = Column(DateTime, nullable=True)
    parsed_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=now_ist, nullable=False)

    owner = relationship("User")
    exam = relationship("Exam")
    exam_subject = relationship("ExamSubject")

    # Every AIQuestionBatch (source="paper_ocr") produced from parsing
    # this paper -- normally exactly one, but kept as a list (not
    # uselist=False) since re-parsing a failed/partial paper creates a
    # fresh batch rather than mutating the old one, preserving history.
    batches = relationship("AIQuestionBatch", back_populates="paper_source")

    # Every Question ever ingested from this paper, regardless of which
    # batch/status it's in -- direct link so a question's provenance
    # survives even if its batch is later deleted (generation_batch_id
    # is ON DELETE SET NULL, but paper_source_id is set independently
    # and is never cleared).
    questions = relationship("Question", back_populates="paper_source")
