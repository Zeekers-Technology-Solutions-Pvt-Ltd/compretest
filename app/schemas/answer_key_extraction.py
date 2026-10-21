"""Pydantic models for the LLM answer-key extraction step
(app/services/answer_key_extraction.py) -- transcribing an official
answer-key table (frequently printed on a previous-year paper's own
trailing page(s), e.g. JEE Main's mathongo-sourced PDFs) into
(subject, question_number, answer) entries.

Deliberately NOT the same shape as
app/services/answer_key_matching.py::AnswerKeyEntry -- that dataclass is
the DETERMINISTIC matcher's input, hand-typed by an admin or (via this
module) machine-transcribed; this schema is what the LLM extraction call
itself is asked to return, validated once here, then converted 1:1 into
AnswerKeyEntry objects by app/services/answer_key_extraction.py. Keeping
them separate means widening this schema later (e.g. to eventually
capture multi-correct/numeric answers as their own structured fields)
never has to touch the deterministic matcher's own contract.
"""
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator


class ExtractedAnswerKeyEntry(BaseModel):
    """One row of a transcribed answer key: which question, and what its
    key says the answer is. `answer` is transcribed EXACTLY as printed --
    a single letter (A-F), several letters, a number, or a range -- never
    normalized or interpreted here; see app/services/
    answer_key_extraction.py for which of these the deterministic
    single-option matcher (app/services/answer_key_matching.py) can
    actually use -- anything else is simply left unmatched there, same as
    a hand-pasted key with the same shape already is.
    """

    subject: Optional[str] = None
    question_number: int
    answer: str

    @field_validator("answer")
    @classmethod
    def _answer_not_empty(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError("answer must not be empty")
        return v


class ExtractedAnswerKeyResponse(BaseModel):
    """Top-level shape for one answer-key extraction call."""

    entries: List[ExtractedAnswerKeyEntry] = Field(default_factory=list)
    # True unless the model looked at the given text and could not find
    # a recognizable answer-key table/section in it at all -- lets the
    # caller log/report a clear "no key present" rather than silently
    # treating that the same as "a key section was found but every row
    # was too unclear to transcribe".
    key_found: bool = True
