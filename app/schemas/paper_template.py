"""Schemas for the Exam Paper Builder (app/routers/paper_templates.py).

TemplateStructure is BOTH what Gemini extracts from an uploaded model paper
AND what an admin can edit afterwards, so the same validators normalise
either source: free-text question types ("MCQ", "TITA", "Numerical"...) are
mapped onto the app's real question types, counts/marks are clamped to sane
ranges, and blanks are dropped -- a slightly-off Gemini answer never blocks
saving a template.
"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.quiz import QuestionType
from app.schemas.ai_quiz import ALLOWED_K_LEVELS

ALLOWED_QUESTION_TYPES = {t.value for t in QuestionType}
ALLOWED_DIFFICULTIES = {"easy", "medium", "hard"}

MAX_SECTIONS = 20
MAX_QUESTIONS_PER_SECTION = 200
MAX_QUESTIONS_PER_PAPER = 400

# Words a model paper (or Gemini) may use for a question type -> the
# app's own type. Anything unrecognised is dropped rather than rejected.
_TYPE_ALIASES = {
    "mcq": "multiple_choice", "single": "multiple_choice", "single_correct": "multiple_choice",
    "single_choice": "multiple_choice", "objective": "multiple_choice", "multiple choice": "multiple_choice",
    "assertion_reason": "multiple_choice", "assertion-reason": "multiple_choice",
    "comprehension": "multiple_choice", "passage": "multiple_choice",
    "msq": "multiple_select", "multiple_correct": "multiple_select", "multi_select": "multiple_select",
    "multiple correct": "multiple_select", "multi": "multiple_select",
    "tita": "short_answer", "type_in": "short_answer", "type in the answer": "short_answer",
    "numerical": "short_answer", "numeric": "short_answer", "integer": "short_answer",
    "integer_type": "short_answer", "fill_in_the_blank": "short_answer", "fill_blank": "short_answer",
    "fill in the blanks": "short_answer", "one_word": "short_answer", "very_short": "short_answer",
    "short": "short_answer", "short answer": "short_answer",
    "subjective": "essay", "descriptive": "essay", "long_answer": "essay", "long answer": "essay",
    "long": "essay", "theory": "essay", "written": "essay", "essay_type": "essay",
    "true/false": "true_false", "truefalse": "true_false", "boolean": "true_false",
    "match": "matching", "match_the_following": "matching", "match the following": "matching",
}


def normalize_question_type(value: str) -> Optional[str]:
    key = (value or "").strip().lower().replace("-", "_")
    if key in ALLOWED_QUESTION_TYPES:
        return key
    return _TYPE_ALIASES.get(key) or _TYPE_ALIASES.get(key.replace("_", " "))


class PaperFormat(BaseModel):
    """How an organization's OWN printed question paper looks -- captured
    from the uploaded template (e.g. a college's CAT question paper).
    Absent/None = the app's generic layout.

    header_rows: the labels of the info table at the top, one inner list per
    printed row, e.g. [["Course Code","Course Name"],["Degree","Programme",
    "Semester"],["Date","Duration","Max. Marks"],["Faculty-in-Charge"]].
    The VALUES are typed in at generation time (GeneratePaperRequest.
    header_values), so one template serves every course.
    """
    institution: Optional[str] = None
    department: Optional[str] = None
    test_title: Optional[str] = None
    header_rows: List[List[str]] = Field(default_factory=list)
    answer_instruction: Optional[str] = None
    show_marks_column: bool = True
    show_co_column: bool = False
    include_co_sheet: bool = False
    bloom_levels: List[str] = Field(
        default_factory=lambda: ["Remember", "Understand", "Apply", "Analyze", "Evaluate", "Create"]
    )
    footer_instructions: List[str] = Field(default_factory=list)

    @field_validator("institution", "department", "test_title", "answer_instruction")
    @classmethod
    def _blank_to_none(cls, v: Optional[str]) -> Optional[str]:
        v = (v or "").strip()
        return v or None

    @field_validator("header_rows", mode="before")
    @classmethod
    def _clean_rows(cls, v: Any) -> List[List[str]]:
        rows: List[List[str]] = []
        for row in (v or [])[:12]:
            if isinstance(row, str):
                row = [c for c in row.split(",")]
            cells = [str(c).strip() for c in (row or []) if c and str(c).strip()][:6]
            if cells:
                rows.append(cells)
        return rows

    @field_validator("bloom_levels", "footer_instructions", mode="before")
    @classmethod
    def _clean_list(cls, v: Any) -> List[str]:
        if isinstance(v, str):
            v = v.replace(",", "\n").splitlines() if "," in v and "\n" not in v else v.splitlines()
        return [str(i).strip() for i in (v or []) if i and str(i).strip()][:40]


class SectionRule(BaseModel):
    """One rule inside a section: how many questions of one difficulty.
    A section's question_count is the sum of its rules' counts."""
    difficulty: str = "medium"
    count: int = Field(default=5, ge=1, le=MAX_QUESTIONS_PER_SECTION)

    @field_validator("difficulty", mode="before")
    @classmethod
    def _normalise_difficulty(cls, v: Any) -> str:
        v = str(v or "medium").strip().lower()
        return v if v in ALLOWED_DIFFICULTIES else "medium"


class TemplateSection(BaseModel):
    name: str
    # Printed label prefix for this part's questions: "A" -> A1, A2, ...
    # (None = derived from the section's position: A, B, C ...).
    label_prefix: Optional[str] = Field(default=None, max_length=3)
    # "all"       -> answer every question in the part
    # "either_or" -> questions come in consecutive pairs (B1 OR B2, B3 OR B4)
    choice: str = "all"
    subject: Optional[str] = None
    question_count: int = Field(default=10, ge=1, le=MAX_QUESTIONS_PER_SECTION)
    marks_per_question: float = Field(default=1, gt=0, le=100)
    negative_marks: float = Field(default=0, ge=0, le=100)
    question_types: List[str] = Field(default_factory=lambda: ["multiple_choice"])
    difficulty: str = "medium"
    topics: List[str] = Field(default_factory=list)
    instructions: Optional[str] = None
    # Optional rules (difficulty + count each). When present they define the
    # section: question_count = sum of counts, difficulty = first rule's.
    rules: List[SectionRule] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _sync_with_rules(self):
        if self.rules:
            self.question_count = min(sum(r.count for r in self.rules), MAX_QUESTIONS_PER_SECTION)
            self.difficulty = self.rules[0].difficulty
        return self

    @field_validator("name")
    @classmethod
    def _name_required(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("Section name is required")
        return v

    @field_validator("subject", "instructions", "label_prefix")
    @classmethod
    def _blank_to_none(cls, v: Optional[str]) -> Optional[str]:
        v = (v or "").strip()
        return v or None

    @field_validator("choice", mode="before")
    @classmethod
    def _normalise_choice(cls, v: Any) -> str:
        v = str(v or "all").strip().lower().replace("-", "_").replace(" ", "_")
        return "either_or" if v in ("either_or", "or", "either", "choice") else "all"

    @field_validator("question_types", mode="before")
    @classmethod
    def _normalise_types(cls, v: Any) -> List[str]:
        if isinstance(v, str):
            v = [v]
        out: List[str] = []
        for item in v or []:
            mapped = normalize_question_type(str(item))
            if mapped and mapped not in out:
                out.append(mapped)
        return out or ["multiple_choice"]

    @field_validator("difficulty", mode="before")
    @classmethod
    def _normalise_difficulty(cls, v: Any) -> str:
        v = str(v or "medium").strip().lower()
        return v if v in ALLOWED_DIFFICULTIES else "medium"

    @field_validator("topics", mode="before")
    @classmethod
    def _clean_topics(cls, v: Any) -> List[str]:
        if isinstance(v, str):
            v = [t for t in v.replace(";", ",").split(",")]
        return [t.strip() for t in (v or []) if t and str(t).strip()][:30]


class TemplateStructure(BaseModel):
    title: Optional[str] = None
    duration_minutes: Optional[int] = Field(default=None, ge=1, le=1440)
    total_marks: Optional[float] = Field(default=None, ge=0)
    instructions: List[str] = Field(default_factory=list)
    sections: List[TemplateSection] = Field(default_factory=list, max_length=MAX_SECTIONS)
    # The organization's own paper layout (college header, info table,
    # Marks/CO columns, OR choices, CO sheet...). None = generic layout.
    paper_format: Optional[PaperFormat] = None

    @field_validator("title")
    @classmethod
    def _blank_title(cls, v: Optional[str]) -> Optional[str]:
        v = (v or "").strip()
        return v or None

    @field_validator("instructions", mode="before")
    @classmethod
    def _clean_instructions(cls, v: Any) -> List[str]:
        if isinstance(v, str):
            v = [line for line in v.splitlines()]
        return [str(i).strip() for i in (v or []) if i and str(i).strip()][:40]

    @property
    def total_questions(self) -> int:
        return sum(s.question_count for s in self.sections)

    def computed_total_marks(self) -> float:
        return sum(s.question_count * s.marks_per_question for s in self.sections)


# ── API shapes ─────────────────────────────────────────────────────────

class PaperTemplateOut(BaseModel):
    id: int
    exam_id: int
    exam_name: Optional[str] = None
    name: str
    original_filename: Optional[str] = None
    file_type: Optional[str] = None
    file_size: Optional[int] = None
    status: str
    error_message: Optional[str] = None
    structure: Dict[str, Any] = Field(default_factory=dict)
    section_count: int = 0
    question_count: int = 0
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class PaperTemplateUpdate(BaseModel):
    name: Optional[str] = None
    structure: Optional[TemplateStructure] = None


class SectionMapping(BaseModel):
    """Per-section academic mapping for POST .../generate: which course
    (= the section's subject), unit and topics a section draws its
    questions from, and which COs / K-levels its questions are spread
    across. Anything left empty falls back to the paper-level course /
    co_codes / k_levels (and to the template section's own topics). The
    header's Course Code / Name and the CO sheet still come from the
    paper-level course."""
    section_index: int = Field(ge=0)
    # Subject of this section = a Course Management course. None = use the
    # paper-level course (GeneratePaperRequest.course_id).
    course_id: Optional[int] = None
    unit_id: Optional[int] = None
    # Several units in one section (e.g. a full terminal exam covering every
    # unit). unit_id above is kept for older clients.
    unit_ids: List[int] = Field(default_factory=list, max_length=50)
    topics: List[str] = Field(default_factory=list, max_length=30)
    co_codes: List[str] = Field(default_factory=list, max_length=12)
    k_levels: List[str] = Field(default_factory=list, max_length=12)

    @field_validator("topics", mode="before")
    @classmethod
    def _clean_topics(cls, v: Any) -> List[str]:
        if isinstance(v, str):
            v = [v]
        out: List[str] = []
        for t in (v or []):
            t = str(t).strip()[:200]
            if t and t not in out:
                out.append(t)
        return out[:30]

    @field_validator("co_codes", mode="before")
    @classmethod
    def _clean_cos(cls, v: Any) -> List[str]:
        if isinstance(v, str):
            v = v.replace(";", ",").split(",")
        out: List[str] = []
        for c in (v or []):
            c = str(c).strip().upper()
            if c and c not in out:
                out.append(c)
        return out[:12]

    @field_validator("k_levels", mode="before")
    @classmethod
    def _clean_ks(cls, v: Any) -> List[str]:
        if isinstance(v, str):
            v = v.replace(";", ",").split(",")
        out: List[str] = []
        for k in (v or []):
            k = str(k).strip().upper()
            if k in ALLOWED_K_LEVELS and k not in out:
                out.append(k)
        return out[:12]


class GeneratePaperRequest(BaseModel):
    """Body of POST /admin/paper-templates/{id}/generate."""
    # Heading printed on the paper; defaults to "<template name>".
    title: Optional[str] = None
    # Override every section's difficulty (default: use each section's own).
    difficulty: Optional[str] = None
    # Only generate these sections (0-based indexes into structure.sections);
    # None/empty = all of them.
    section_indexes: Optional[List[int]] = None
    # Free text added to every section's prompt, e.g. "Focus on 2024-25
    # syllabus" or "Write questions in Tamil".
    extra_instructions: Optional[str] = Field(default=None, max_length=1000)
    # Values for the paper's info table, keyed by the label printed in the
    # template: {"Course Code": "18CS41", "Date": "12-10-2026", ...}. Also
    # accepts "Department" and "Test No" (I/II) for the title lines.
    header_values: Dict[str, str] = Field(default_factory=dict)
    # Which Course Management course (app/models/course.py) this paper is
    # for -- re-validated against the DB in the router before use. When
    # set and co_codes/co_descriptions below are left empty, they default
    # to that course's own Course Outcomes instead of being typed by hand.
    course_id: Optional[int] = None
    # Course outcomes this paper assesses, e.g. ["CO1","CO2","CO3"]; questions
    # are spread across them (editable afterwards) and the CO sheet lists them.
    co_codes: List[str] = Field(default_factory=list, max_length=12)
    co_descriptions: Dict[str, str] = Field(default_factory=dict)
    # Bloom's/Knowledge levels this paper assesses, e.g. ["K1","K2","K3"];
    # spread across each section's questions round-robin (same pattern as
    # co_codes) and stamped onto Question.k_level. Fixed set -- see
    # ALLOWED_K_LEVELS in app/schemas/ai_quiz.py.
    k_levels: List[str] = Field(default_factory=list, max_length=12)
    # Optional per-section unit/topic/CO/K-level overrides (see SectionMapping).
    section_mappings: List[SectionMapping] = Field(default_factory=list, max_length=MAX_SECTIONS)

    @field_validator("header_values", "co_descriptions", mode="before")
    @classmethod
    def _clean_map(cls, v: Any) -> Dict[str, str]:
        if not isinstance(v, dict):
            return {}
        return {str(k).strip()[:80]: str(val).strip()[:300] for k, val in list(v.items())[:30] if str(k).strip()}

    @field_validator("co_codes", mode="before")
    @classmethod
    def _clean_cos(cls, v: Any) -> List[str]:
        if isinstance(v, str):
            v = v.replace(";", ",").split(",")
        return [str(c).strip().upper() for c in (v or []) if c and str(c).strip()][:12]

    @field_validator("k_levels", mode="before")
    @classmethod
    def _clean_k_levels(cls, v: Any) -> List[str]:
        if isinstance(v, str):
            v = v.replace(";", ",").split(",")
        out: List[str] = []
        for k in (v or []):
            k = str(k).strip().upper()
            if k in ALLOWED_K_LEVELS and k not in out:
                out.append(k)
        return out[:12]

    @field_validator("difficulty")
    @classmethod
    def _difficulty(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        v = v.strip().lower()
        if v not in ALLOWED_DIFFICULTIES:
            raise ValueError("difficulty must be easy, medium or hard")
        return v
