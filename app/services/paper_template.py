"""Exam Paper Builder -- template storage, structure analysis and the
per-section generation plan.

    upload (PDF/Word/txt)
        -> save_template_file()          keeps the original on disk
        -> paper_text.extract_text()      text layer / paragraphs + tables
        -> analyze_structure()            Gemini reads it and returns a
                                          TemplateStructure: duration, total
                                          marks, instructions and one entry
                                          per section (question count, marks,
                                          negative marking, question types,
                                          topics)
    generate paper
        -> plan_generation()              turns each section into one or more
                                          AIGenerateRequest chunks (<= 20
                                          questions per Gemini call keeps
                                          output reliable) which the router
                                          feeds to the existing streaming
                                          generator (app/services/
                                          ai_question_generator.py)

Nothing here touches the database; app/routers/paper_templates.py owns all
persistence, RBAC and the HTTP layer.

Storage convention mirrors app/services/paper_ingestion.py /
evidence_service.py: a local, day-partitioned directory under an
env-configured root, uuid filenames. Swap for blob storage later without
touching callers -- only file paths cross the boundary.
"""
from __future__ import annotations

import json
import logging
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.models.quiz import DifficultyLevel
from app.schemas.ai_quiz import AIGenerateRequest
from app.schemas.paper_template import (
    ALLOWED_QUESTION_TYPES,
    MAX_QUESTIONS_PER_PAPER,
    PaperFormat,
    TemplateSection,
    TemplateStructure,
)
from app.services.paper_text import looks_scanned

logger = logging.getLogger(__name__)

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

TEMPLATE_STORAGE_DIR = Path(os.getenv("PAPER_TEMPLATE_DIR", "storage/paper_templates"))
MAX_UPLOAD_BYTES = 25 * 1024 * 1024

# A PDF this big is not sent inline to Gemini (scanned-PDF fallback).
MAX_INLINE_PDF_BYTES = 18 * 1024 * 1024

# Questions requested per Gemini call. Smaller calls are faster to first
# result, easier for the model to keep distinct, and a failure only loses
# one chunk.
CHUNK_SIZE = 5

# How many previously generated question stems are shown to the model so
# later chunks of the same section don't repeat earlier ones.
MAX_AVOID_STEMS = 40


class TemplateAnalysisError(Exception):
    """Analysis couldn't produce a usable structure (message is admin-safe)."""


# ── File storage ───────────────────────────────────────────────────────

def save_template_file(data: bytes, file_type: str) -> str:
    """Writes the uploaded bytes under a day-partitioned folder and returns
    the path (relative to the process working dir, as configured)."""
    folder = TEMPLATE_STORAGE_DIR / datetime.now().strftime("%Y-%m-%d")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4().hex}.{file_type}"
    path.write_bytes(data)
    return str(path)


def read_template_file(path: Optional[str]) -> Optional[bytes]:
    if not path:
        return None
    try:
        return Path(path).read_bytes()
    except OSError:
        return None


def delete_template_file(path: Optional[str]) -> None:
    if not path:
        return
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        logger.warning("Couldn't delete template file %s", path, exc_info=True)


# ── Gemini structure analysis ──────────────────────────────────────────
# Lenient "raw" shapes: everything optional so one odd value from the
# model never fails the whole response; TemplateStructure then normalises.

class _RawSection(BaseModel):
    name: str = ""
    label_prefix: Optional[str] = None
    choice: Optional[str] = None
    subject: Optional[str] = None
    question_count: Optional[int] = None
    marks_per_question: Optional[float] = None
    negative_marks: Optional[float] = None
    question_types: List[str] = []
    difficulty: Optional[str] = None
    topics: List[str] = []
    instructions: Optional[str] = None


class _RawFormat(BaseModel):
    institution: Optional[str] = None
    department: Optional[str] = None
    test_title: Optional[str] = None
    header_rows: List[List[str]] = []
    answer_instruction: Optional[str] = None
    show_marks_column: Optional[bool] = None
    show_co_column: Optional[bool] = None
    include_co_sheet: Optional[bool] = None
    footer_instructions: List[str] = []


class _RawStructure(BaseModel):
    title: Optional[str] = None
    duration_minutes: Optional[int] = None
    total_marks: Optional[float] = None
    instructions: List[str] = []
    sections: List[_RawSection] = []
    paper_format: Optional[_RawFormat] = None


def _analysis_prompt(exam_name: str, text: Optional[str]) -> str:
    source = (
        f"\nThe paper's extracted text follows between the markers.\n"
        f"=====PAPER TEXT=====\n{text}\n=====END PAPER TEXT=====\n"
        if text
        else "\nThe paper is attached as a PDF file.\n"
    )
    allowed = ", ".join(sorted(ALLOWED_QUESTION_TYPES))
    return f"""
You are an expert at reading exam question papers and describing their STRUCTURE.

The document below is a model / sample question paper (or a description of
the paper pattern) for the exam "{exam_name}". Work out how a full paper of
this exam is organised so that a new paper with the same structure can be
generated later. Do NOT reproduce the actual questions.
{source}
Return:
- title: a short name for this paper pattern (e.g. "CAT 2024 Paper Pattern").
- duration_minutes: total time allowed, in minutes (null if not stated).
- total_marks: maximum marks (null if not stated).
- instructions: the general instructions to candidates, one per list item
  (marking scheme, time limits, what is allowed...). Keep them short.
- sections: one entry per section/part/subject of the paper, in order. For
  each: name (as printed, e.g. "Section A - Physics"), subject (short
  subject/area label), question_count (how many questions the paper has in
  this section -- count them if it is a full paper), marks_per_question,
  negative_marks (marks deducted per wrong answer, 0 if none),
  question_types, difficulty, topics (main topics/chapters the section
  tests, at most 12) and instructions (section-specific instructions, if any).

Rules:
- LAYOUT (paper_format). Many colleges give a printable question-paper
  TEMPLATE (blank or filled) rather than a model paper. Capture how it looks
  so the same layout can be printed again:
  * institution: the institution name line exactly as printed.
  * department: the department line (keep placeholders like <<Department Name>> as printed).
  * test_title: the test heading (e.g. "Continuous Assessment Test - <<I/II>>").
  * header_rows: the info table at the top -- one list of LABELS per printed
    row, in order, e.g. [["Course Code","Course Name"],["Degree","Programme",
    "Semester"],["Date","Duration","Max. Marks"],["Faculty-in-Charge"]].
    Labels only, never the filled-in values.
  * answer_instruction: the line such as "Answer all Questions".
  * show_marks_column / show_co_column: true if each part's table has a
    Marks / COs (course outcomes) column.
  * include_co_sheet: true if the document also has a page for assessing
    course outcomes / Bloom's levels.
  * footer_instructions: instructions to the question setter printed at the
    end (one per item).
  If the document is only a model paper with no template layout, leave
  paper_format null.
- Sections for a template: one per Part (Part A, Part B, Part C...).
  name = "Part A" etc., label_prefix = the letter used in the question labels
  (A1, A2 -> "A"), question_count = how many labelled question boxes the part
  has (A1..A5 = 5; B1..B4 = 4). choice = "either_or" if the part's questions
  are alternatives joined by "(OR)" (B1 OR B2, B3 OR B4), otherwise "all".
  If marks are blank in a template, leave marks_per_question null.
- question_types must use ONLY these values: {allowed}.
  Map: single-answer MCQ -> multiple_choice; "one or more correct" ->
  multiple_select; numerical / integer / type-in-the-answer / fill in the
  blank -> short_answer; descriptive / long answer / subjective -> essay;
  true or false -> true_false; match the following -> matching.
  Assertion-reason and passage-based questions are multiple_choice.
- difficulty must be easy, medium or hard (use medium if unclear).
- If a value is not stated or cannot be worked out, leave it null/empty --
  never invent numbers. If marks differ between questions in one section,
  use the most common value, or split it into two sections if the paper
  itself presents them separately.
- Write names/instructions in the language they appear in the paper.
"""


def _gemini_client():
    try:
        from google import genai
    except ImportError as exc:
        raise TemplateAnalysisError(
            "Paper analysis needs the 'google-genai' package -- pip install google-genai, then restart the server."
        ) from exc
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise TemplateAnalysisError("GEMINI_API_KEY is not set on the server, so the paper can't be analysed automatically.")
    return genai.Client(api_key=api_key, http_options={"timeout": 120000})


def _call_gemini_analyze_sync(prompt: str, pdf_bytes: Optional[bytes]) -> _RawStructure:
    from google.genai import types

    client = _gemini_client()
    contents: list = [prompt]
    if pdf_bytes:
        contents = [types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"), prompt]

    try:
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=_RawStructure,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
    except Exception as exc:  # network, quota, bad model name...
        logger.exception("Gemini paper-structure call failed")
        raise TemplateAnalysisError(f"The AI request failed: {exc}") from exc

    parsed = getattr(response, "parsed", None)
    if parsed is not None:
        return parsed

    raw_text = (getattr(response, "text", None) or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", raw_text, flags=re.MULTILINE)
    cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE).strip()
    if not cleaned:
        raise TemplateAnalysisError("The AI returned an empty response.")
    try:
        return _RawStructure.model_validate(json.loads(cleaned))
    except Exception as exc:
        raise TemplateAnalysisError(f"The AI did not return valid JSON: {exc}") from exc


def structure_from_raw(raw: _RawStructure) -> TemplateStructure:
    """Lenient raw model output -> validated, normalised structure.
    Sections without a name or question count are dropped."""
    sections: List[TemplateSection] = []
    for item in raw.sections:
        name = (item.name or "").strip()
        if not name or not item.question_count or item.question_count < 1:
            continue
        try:
            sections.append(TemplateSection(
                name=name,
                label_prefix=item.label_prefix,
                choice=item.choice or "all",
                subject=item.subject,
                question_count=item.question_count,
                marks_per_question=item.marks_per_question or 1,
                negative_marks=item.negative_marks or 0,
                question_types=item.question_types,
                difficulty=item.difficulty or "medium",
                topics=item.topics,
                instructions=item.instructions,
            ))
        except ValueError:
            logger.warning("Dropping unusable analysed section %r", name, exc_info=True)

    paper_format = None
    if raw.paper_format is not None:
        rf = raw.paper_format
        fmt_data = rf.model_dump(exclude_none=True)
        try:
            paper_format = PaperFormat(**fmt_data)
        except ValueError:
            logger.warning("Dropping unusable analysed paper_format", exc_info=True)

    return TemplateStructure(
        title=raw.title,
        duration_minutes=raw.duration_minutes if raw.duration_minutes and raw.duration_minutes > 0 else None,
        total_marks=raw.total_marks if raw.total_marks and raw.total_marks > 0 else None,
        instructions=raw.instructions,
        sections=sections,
        paper_format=paper_format,
    )


async def analyze_structure(
    exam_name: str,
    text: str,
    file_type: str,
    file_bytes: Optional[bytes] = None,
) -> TemplateStructure:
    """Reads the paper with Gemini and returns its structure. Raises
    TemplateAnalysisError (message safe to show the admin) on any failure --
    the router keeps the uploaded template anyway so the admin can retry or
    fill the structure in by hand."""
    scanned = looks_scanned(text, file_type)
    if scanned and not (file_type == "pdf" and file_bytes and len(file_bytes) <= MAX_INLINE_PDF_BYTES):
        raise TemplateAnalysisError(
            "This PDF looks scanned (no readable text) and is too large to send for reading -- "
            "upload a text-based PDF / Word file, or add the sections by hand."
        )

    prompt = _analysis_prompt(exam_name, None if scanned else text)
    raw = await run_in_threadpool(_call_gemini_analyze_sync, prompt, file_bytes if scanned else None)
    structure = structure_from_raw(raw)
    if not structure.sections:
        raise TemplateAnalysisError(
            "Couldn't find any sections in this paper. Add the sections by hand, or upload a clearer copy."
        )
    return structure


# ── Generation plan ────────────────────────────────────────────────────

@dataclass
class PlannedChunk:
    section_index: int
    section: TemplateSection
    request: AIGenerateRequest


def _section_context(exam_name: str, exam_full_name: Optional[str], template_name: str,
                     section: TemplateSection, extra: Optional[str], avoid: List[str]) -> str:
    exam_label = f"{exam_name} ({exam_full_name})" if exam_full_name and exam_full_name != exam_name else exam_name
    lines = [
        f"These questions are for a full-length {exam_label} question paper "
        f'(pattern: "{template_name}"), section: "{section.name}".',
        "Write them in the style, wording, difficulty and format of real "
        f"{exam_name} exam questions -- as an examiner setting an actual paper would.",
    ]
    if section.subject:
        lines.append(f"Subject / area: {section.subject}")
    if section.topics:
        lines.append("Cover a spread of these topics (do not concentrate on one): " + "; ".join(section.topics))
    if section.instructions:
        lines.append(f"Section instructions from the model paper: {section.instructions}")
    if section.negative_marks:
        lines.append("Questions are negatively marked, so every wrong option must be plausible but clearly incorrect.")
    if extra and extra.strip():
        lines.append(f"Additional instructions from the paper setter: {extra.strip()}")
    if avoid:
        lines.append(
            "These questions were already written for this section. Do NOT repeat them or ask about the "
            "same fact/concept again:\n" + "\n".join(f"- {s}" for s in avoid[-MAX_AVOID_STEMS:])
        )
    return "\n".join(lines)


def question_stem(text: str, limit: int = 110) -> str:
    """Short one-line version of a question, used to tell later chunks what
    has already been asked."""
    cleaned = re.sub(r"<[^>]+>", " ", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:limit]


def build_chunk_request(
    *,
    exam_name: str,
    exam_full_name: Optional[str],
    exam_slug: str,
    template_name: str,
    section: TemplateSection,
    count: int,
    difficulty: Optional[str],
    extra_instructions: Optional[str],
    avoid: List[str],
) -> AIGenerateRequest:
    """One Gemini call's worth of questions for a section.

    Deliberately does NOT set request.marks / request.topic: both would
    switch on the generator's academic-mapping block (which talks about
    Course Outcomes / K-levels that don't exist here). Marks and negative
    marks are stamped onto each saved question by the router instead, and
    the topics travel inside paper_context.
    """
    return AIGenerateRequest(
        subject=f"{exam_name} - {section.subject or section.name}",
        difficulty=DifficultyLevel(difficulty or section.difficulty),
        question_count=count,
        question_types=list(section.question_types),
        category=section.subject or section.name,
        tags=[exam_slug],
        paper_context=_section_context(
            exam_name, exam_full_name, template_name, section, extra_instructions, avoid
        ),
    )


def chunk_sizes(total: int) -> List[int]:
    """45 -> [20, 20, 5]; balanced so the last chunk isn't tiny: 45 -> 15,15,15."""
    if total <= 0:
        return []
    parts = -(-total // CHUNK_SIZE)  # ceil
    base, extra = divmod(total, parts)
    return [base + (1 if i < extra else 0) for i in range(parts)]


def validate_generation_size(structure: TemplateStructure, indexes: Optional[List[int]]) -> List[int]:
    """Resolves which sections to generate and enforces the paper-size cap.
    Raises ValueError (router turns it into a 400)."""
    if not structure.sections:
        raise ValueError("This template has no sections yet -- add at least one section first.")
    chosen = list(range(len(structure.sections))) if not indexes else sorted(set(indexes))
    for i in chosen:
        if not 0 <= i < len(structure.sections):
            raise ValueError(f"Section {i} doesn't exist in this template.")
    total = sum(structure.sections[i].question_count for i in chosen)
    if total > MAX_QUESTIONS_PER_PAPER:
        raise ValueError(
            f"That's {total} questions -- the limit is {MAX_QUESTIONS_PER_PAPER} per paper. "
            "Generate fewer sections at a time."
        )
    return chosen
