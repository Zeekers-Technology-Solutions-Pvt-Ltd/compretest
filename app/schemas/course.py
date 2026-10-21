"""Schemas for the academic-mapping (OBE) structure -- Course /
CourseOutcome / SyllabusUnit / SyllabusTopic (see app/models/course.py).

The *Out shapes back the GET endpoints in app/routers/courses.py that the
AI Question Generator UI (frontend/src/pages/admin/AdminAiQuestions.jsx)
and AI Chat (AdminAiChat.jsx) use to populate their Course/Course-Outcome/
Unit/Topic dropdowns. validate_academic_mapping() in
app/services/academic_mapping.py already re-validates whatever the
frontend sends against the DB before Gemini is ever called, so nothing
here needs to be trusted beyond "what to show in a dropdown".

The *Create/*Update shapes back the write endpoints (also in
app/routers/courses.py) that let an admin actually author this structure
from a Course Management page, instead of it only ever being
seeded/managed directly in the DB.
"""
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class CourseOutcomeOut(BaseModel):
    id: int
    code: str
    description: Optional[str] = None

    class Config:
        from_attributes = True


class SyllabusTopicOut(BaseModel):
    id: int
    title: str
    description: Optional[str] = None

    class Config:
        from_attributes = True


class SyllabusUnitOut(BaseModel):
    id: int
    unit_no: int
    title: str
    topics: List[SyllabusTopicOut] = []
    # CO codes mapped to this unit (e.g. ['CO1', 'CO2']) via the
    # syllabus_unit_outcomes junction table -- backed by SyllabusUnit's
    # co_codes property (app/models/course.py), not a DB column, so it's
    # always derived fresh from whatever the mapping currently is.
    co_codes: List[str] = []

    class Config:
        from_attributes = True


class CourseOut(BaseModel):
    """Summary shape for the course-picker dropdown's option list."""
    id: int
    name: str
    code: Optional[str] = None

    class Config:
        from_attributes = True


class CourseDetailOut(CourseOut):
    """Full shape for GET /admin/courses/{id} -- everything the generator
    form needs once a course is selected: its outcomes (for the CO
    dropdown + description display) and its units/topics (for the
    Unit -> Topic cascade). Also the response shape every write endpoint
    below returns, so the Course Management page can just replace its
    state with whatever comes back rather than re-fetching separately."""
    description: Optional[str] = None
    created_at: datetime
    outcomes: List[CourseOutcomeOut] = []
    units: List[SyllabusUnitOut] = []

    class Config:
        from_attributes = True


# ── Write schemas (Course Management page) ──────────────────────────────

class CourseCreate(BaseModel):
    name: str
    code: Optional[str] = None
    description: Optional[str] = None


class CourseUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    description: Optional[str] = None


class CourseOutcomeCreate(BaseModel):
    code: str
    description: Optional[str] = None
    proficiency_scale: int = 3
    expected_proficiency: Optional[float] = None
    expected_attainment: Optional[float] = None


class CourseOutcomeUpdate(BaseModel):
    code: Optional[str] = None
    description: Optional[str] = None
    proficiency_scale: Optional[int] = None
    expected_proficiency: Optional[float] = None
    expected_attainment: Optional[float] = None


class SyllabusUnitCreate(BaseModel):
    unit_no: int
    title: str
    # Optional CourseOutcome ids to map this unit to at creation time (IDs
    # not belonging to this course are silently ignored server-side --
    # see _set_unit_outcomes in app/routers/courses.py). Omit/None to
    # leave the unit unmapped for now; map it later via PATCH.
    co_ids: Optional[List[int]] = None


class SyllabusUnitUpdate(BaseModel):
    unit_no: Optional[int] = None
    title: Optional[str] = None
    # None (the default) leaves the existing CO mapping untouched -- same
    # "only touch what's provided" convention as unit_no/title above. Pass
    # an explicit [] to clear every mapped CO from this unit.
    co_ids: Optional[List[int]] = None


class SyllabusTopicCreate(BaseModel):
    title: str
    description: Optional[str] = None


class SyllabusTopicUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None


# ── Syllabus import / parse (Requirement 13, app/services/syllabus_parser.py) ──

class SyllabusParseRequest(BaseModel):
    """Body for POST /admin/courses/{id}/syllabus/parse. Nothing here is
    saved to the database -- this endpoint only returns a preview."""
    text: str
    use_ai: bool = False


class ParsedUnitOut(BaseModel):
    unit_no: int
    title: str
    topics: List[str] = []


class SyllabusParseResponse(BaseModel):
    units: List[ParsedUnitOut] = []
    warnings: List[str] = []
    used_ai: bool = False


class SyllabusSaveUnit(BaseModel):
    """One admin-reviewed unit from the import preview -- only topics the
    admin left checked/kept should be included here."""
    unit_no: int
    title: str
    topics: List[str] = []


class SyllabusSaveRequest(BaseModel):
    """Body for POST /admin/courses/{id}/syllabus/save -- the admin-confirmed
    result of a parse preview, persisted as SyllabusUnit/SyllabusTopic rows.
    Existing units (matched by unit_no) are updated in place; new unit_no
    values create new units. Existing manual Add-Unit/Add-Topic flows are
    untouched by this endpoint."""
    units: List[SyllabusSaveUnit] = []
