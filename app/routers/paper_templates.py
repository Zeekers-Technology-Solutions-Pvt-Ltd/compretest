"""Exam Paper Builder.

    Admin uploads a model question paper (PDF / Word) for an exam
        POST /admin/paper-templates          -> stored + text extracted +
                                                Gemini works out the STRUCTURE
                                                (sections, question counts,
                                                marks, negative marking...)
        PUT  /admin/paper-templates/{id}     -> admin corrects the structure
    Admin picks an exam pattern and generates a new paper with AI
        POST /admin/paper-templates/{id}/generate   (NDJSON stream)
                                             -> section by section, saved as
                                                draft Questions under one
                                                AIQuestionBatch that remembers
                                                the paper layout. Optionally
                                                tied to a Course Management
                                                course (course_id): its
                                                Course Outcomes default the
                                                CO list, and chosen K-levels
                                                (Bloom's) are spread across
                                                the generated questions the
                                                same way COs are.
    Admin prints / downloads it
        GET  /admin/ai/batches/{id}/export?format=docx|pdf&answers=true|false

Who can use it: any admin-side user (Super Admin, org Admin, Manager).
Templates are scoped like every other admin resource (scope_owned), plus
templates a Super Admin creates with no organization are visible read-only
to everyone as shared "platform" patterns.
"""
import json
import logging
import re
from typing import Dict, List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import get_admin_user
from app.database import get_db
from app.models.course import Course, SyllabusUnit
from app.models.exam import Exam
from app.models.organization import Organization
from app.models.paper_template import ExamPaperTemplate
from app.models.quiz import AIQuestionBatch, Question, now_ist
from app.models.user import User, UserRole
from app.schemas.ai_quiz import ALLOWED_K_LEVELS, AIQuestionDraftOut
from app.schemas.paper_template import (
    GeneratePaperRequest,
    PaperTemplateOut,
    PaperTemplateUpdate,
    TemplateStructure,
)
from app.services import paper_export, paper_format_layout as pfl, paper_template as pt
from app.services.ai_question_generator import generate_ai_questions_stream
from app.services.paper_text import PaperTextError, detect_file_type, extract_text, normalize_upload
from app.services.rbac import scope_owned

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/paper-templates", tags=["Exam Paper Builder"])
export_router = APIRouter(prefix="/admin/ai", tags=["Exam Paper Builder"])


# ── helpers ────────────────────────────────────────────────────────────

def _assert_exam_usable(exam: Exam, user: User):
    """An org admin may only build patterns for their own organization's
    exams (CAT1/CAT2/Model/Terminal...), not the shared catalog or another
    org's. Super Admin: anything."""
    if user.role == UserRole.SUPER_ADMIN:
        return
    if exam.organization_id is None or exam.organization_id != user.organization_id:
        raise HTTPException(400, "Exam not found")


def _out(t: ExamPaperTemplate, exam_name: Optional[str] = None) -> PaperTemplateOut:
    structure = t.structure or {}
    sections = structure.get("sections") or []
    if exam_name is None and "exam" in t.__dict__ and t.exam is not None:
        exam_name = t.exam.name
    return PaperTemplateOut(
        id=t.id,
        exam_id=t.exam_id,
        exam_name=exam_name,
        name=t.name,
        original_filename=t.original_filename,
        file_type=t.file_type,
        file_size=t.file_size,
        status=t.status,
        error_message=t.error_message,
        structure=structure,
        section_count=len(sections),
        question_count=sum(int(s.get("question_count") or 0) for s in sections),
        created_at=t.created_at,
        updated_at=t.updated_at,
    )


def _visible(query, user: User):
    """Own scope (see scope_owned) + shared org-less platform templates."""
    if user.role == UserRole.SUPER_ADMIN:
        return query
    mine = (
        ExamPaperTemplate.organization_id == user.organization_id
        if user.role == UserRole.ADMIN
        else ExamPaperTemplate.owner_id == user.id
    )
    return query.where(or_(mine, ExamPaperTemplate.organization_id.is_(None)))


async def _get_visible_or_404(db: AsyncSession, template_id: int, user: User) -> ExamPaperTemplate:
    t = (await db.execute(
        _visible(
            select(ExamPaperTemplate)
            .options(selectinload(ExamPaperTemplate.exam))
            .where(ExamPaperTemplate.id == template_id),
            user,
        )
    )).scalar_one_or_none()
    if not t:
        raise HTTPException(404, "Template not found")
    return t


async def _get_editable_or_404(db: AsyncSession, template_id: int, user: User) -> ExamPaperTemplate:
    t = (await db.execute(
        scope_owned(
            select(ExamPaperTemplate)
            .options(selectinload(ExamPaperTemplate.exam))
            .where(ExamPaperTemplate.id == template_id),
            ExamPaperTemplate,
            user,
        )
    )).scalar_one_or_none()
    if not t:
        raise HTTPException(404, "Template not found (or it's a shared template you can't change)")
    return t


async def _get_exam_or_400(db: AsyncSession, exam_id: int, user: User) -> Exam:
    exam = await db.get(Exam, exam_id)
    if not exam:
        raise HTTPException(400, "Exam not found")
    _assert_exam_usable(exam, user)
    return exam


async def _get_course_or_400(db: AsyncSession, course_id: int, user: User) -> Course:
    """Course is an org-wide resource with no owner_id column (see
    app/models/course.py) -- same organization_id-only scoping
    validate_academic_mapping() uses in app/services/academic_mapping.py.
    Outcomes are eager-loaded since the caller needs them to default
    co_codes/co_descriptions when the admin picks a course instead of
    typing COs by hand."""
    course = (await db.execute(
        select(Course)
        .where(Course.id == course_id, Course.organization_id == user.organization_id)
        .options(
            selectinload(Course.outcomes),
            selectinload(Course.units).selectinload(SyllabusUnit.topics),
        )
    )).scalar_one_or_none()
    if not course:
        raise HTTPException(400, "Course not found")
    return course


def _touch(t: ExamPaperTemplate) -> None:
    t.updated_at = now_ist()


# ── Templates: upload / list / read / edit / delete ────────────────────

@router.post("", response_model=PaperTemplateOut, status_code=201)
async def upload_template(
    exam_id: int = Form(...),
    name: Optional[str] = Form(None),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Stores a model paper for an exam and tries to work out its structure.

    The upload is kept even if the AI analysis fails (no API key, unreadable
    scan, ...): the response then has status="uploaded" and an
    error_message, and the admin can fill the structure in by hand
    (PUT /{id}) or retry (POST /{id}/reanalyze).
    """
    exam = await _get_exam_or_400(db, exam_id, current_user)

    data = await file.read()
    if not data:
        raise HTTPException(400, "The uploaded file is empty")
    if len(data) > pt.MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"File too large (max {pt.MAX_UPLOAD_BYTES // (1024 * 1024)} MB)")

    try:
        file_type = detect_file_type(file.filename)
        # .doc is converted to .docx here, so only PDF/DOCX/TXT are ever stored.
        data, file_type = await run_in_threadpool(normalize_upload, data, file_type)
        text = await run_in_threadpool(extract_text, data, file_type)
    except PaperTextError as exc:
        raise HTTPException(400, str(exc))

    display_name = (name or "").strip() or re.sub(r"\.[^.]+$", "", file.filename or "") or f"{exam.name} paper pattern"

    template = ExamPaperTemplate(
        owner_id=current_user.id,
        organization_id=current_user.organization_id,
        exam_id=exam.id,
        name=display_name,
        original_filename=file.filename,
        file_path=pt.save_template_file(data, file_type),
        file_type=file_type,
        file_size=len(data),
        extracted_text=text,
        structure={},
        status="uploaded",
    )

    try:
        structure = await pt.analyze_structure(exam.name, text, file_type, data)
        template.structure = structure.model_dump()
        template.status = "analyzed"
    except pt.TemplateAnalysisError as exc:
        template.error_message = str(exc)
        logger.info("Template analysis failed for exam %s: %s", exam.slug, exc)

    db.add(template)
    await db.commit()
    await db.refresh(template)
    return _out(template, exam.name)


@router.post("/manual", response_model=PaperTemplateOut, status_code=201)
async def create_manual_template(
    data: PaperTemplateUpdate,
    exam_id: int = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """A template with no file -- the admin types the structure in
    themselves (useful with no Gemini key, or for a pattern they know by
    heart)."""
    exam = await _get_exam_or_400(db, exam_id, current_user)
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(400, "Template name is required")
    if data.structure is None or not data.structure.sections:
        raise HTTPException(400, "Add at least one section")

    template = ExamPaperTemplate(
        owner_id=current_user.id,
        organization_id=current_user.organization_id,
        exam_id=exam.id,
        name=name,
        structure=data.structure.model_dump(),
        status="analyzed",
    )
    db.add(template)
    await db.commit()
    await db.refresh(template)
    return _out(template, exam.name)


@router.get("", response_model=List[PaperTemplateOut])
async def list_templates(
    exam_id: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    q = _visible(select(ExamPaperTemplate).options(selectinload(ExamPaperTemplate.exam)), current_user)
    if exam_id is not None:
        q = q.where(ExamPaperTemplate.exam_id == exam_id)
    q = q.order_by(ExamPaperTemplate.created_at.desc())
    return [_out(t) for t in (await db.execute(q)).scalars().all()]


@router.get("/{template_id}", response_model=PaperTemplateOut)
async def get_template(
    template_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    return _out(await _get_visible_or_404(db, template_id, current_user))


@router.put("/{template_id}", response_model=PaperTemplateOut)
async def update_template(
    template_id: int,
    data: PaperTemplateUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Rename and/or replace the structure (the admin's corrections to what
    the AI read from the paper). The structure is re-validated/normalised."""
    t = await _get_editable_or_404(db, template_id, current_user)
    exam_name = t.exam.name if t.exam else None
    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HTTPException(400, "Template name can't be empty")
        t.name = name
    if data.structure is not None:
        t.structure = data.structure.model_dump()
        if data.structure.sections:
            t.status = "analyzed"
            t.error_message = None
    _touch(t)
    await db.commit()
    await db.refresh(t)
    return _out(t, exam_name)


@router.post("/{template_id}/reanalyze", response_model=PaperTemplateOut)
async def reanalyze_template(
    template_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Re-reads the stored file with the AI and REPLACES the structure --
    any manual edits to it are lost."""
    t = await _get_editable_or_404(db, template_id, current_user)
    exam_name = t.exam.name
    if not t.extracted_text and not t.file_path:
        raise HTTPException(409, "This template has no uploaded file to analyse")
    try:
        structure = await pt.analyze_structure(
            exam_name, t.extracted_text or "", t.file_type or "txt", pt.read_template_file(t.file_path),
        )
    except pt.TemplateAnalysisError as exc:
        raise HTTPException(422, str(exc))
    t.structure = structure.model_dump()
    t.status = "analyzed"
    t.error_message = None
    _touch(t)
    await db.commit()
    await db.refresh(t)
    return _out(t, exam_name)


@router.get("/{template_id}/file")
async def download_template_file(
    template_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """The originally uploaded model paper."""
    t = await _get_visible_or_404(db, template_id, current_user)
    data = pt.read_template_file(t.file_path)
    if data is None:
        raise HTTPException(404, "The original file is no longer available")
    media = {
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "txt": "text/plain; charset=utf-8",
    }.get(t.file_type or "", "application/octet-stream")
    filename = t.original_filename or f"{t.name}.{t.file_type or 'bin'}"
    return Response(
        content=data,
        media_type=media,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.delete("/{template_id}", status_code=204)
async def delete_template(
    template_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Deletes the template and its file. Papers already generated from it
    are untouched (their layout is snapshotted on the batch)."""
    t = await _get_editable_or_404(db, template_id, current_user)
    path = t.file_path
    await db.delete(t)
    await db.commit()
    pt.delete_template_file(path)


# ── Generate a paper from a template (streamed) ────────────────────────

def _event(payload: dict) -> str:
    return json.dumps(payload) + "\n"


@router.post("/{template_id}/generate")
async def generate_paper(
    template_id: int,
    data: GeneratePaperRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Generates a whole paper following the template, section by section,
    streaming NDJSON (one JSON object per line) so the UI can show progress
    and each question as soon as it exists:

      {"type": "start",         "batch_id", "total", "sections": [{"index","name","count"}]}
      {"type": "section_start", "batch_id", "section_index", "name", "count"}
      {"type": "question",      "batch_id", "section_index", "question": <AIQuestionDraftOut>}
      {"type": "skipped",       "batch_id", "section_index", "reason"}
      {"type": "section_done",  "batch_id", "section_index", "generated", "requested"}
      {"type": "error",         "batch_id", "message"}
      {"type": "done",          "batch_id", "requested", "generated", "status"}

    Everything lands as status="draft" questions in one AIQuestionBatch
    (review/approve/edit it on the AI Question Generator page like any
    other batch). The batch stores the paper layout, which is what lets
    GET /admin/ai/batches/{id}/export print it with the right sections.
    """
    template = await _get_visible_or_404(db, template_id, current_user)
    exam = template.exam
    try:
        structure = TemplateStructure.model_validate(template.structure or {})
    except ValueError:
        raise HTTPException(409, "This template's structure is invalid -- open it and fix the sections first.")

    try:
        chosen = pt.validate_generation_size(structure, data.section_indexes)
    except ValueError as exc:
        raise HTTPException(400, str(exc))

    # Course Management (app/models/course.py) integration: an admin can
    # pick an existing course instead of typing CO codes/descriptions by
    # hand. When co_codes/co_descriptions are left empty, they default to
    # that course's own Course Outcomes -- explicit values on the request
    # always win, same "only fill in what's missing" convention used
    # elsewhere in this module.
    course: Optional[Course] = None
    if data.course_id is not None:
        course = await _get_course_or_400(db, data.course_id, current_user)
    co_codes = data.co_codes
    co_descriptions = data.co_descriptions

    # Per-section mapping (course / unit / topics / COs / K-levels for one
    # section). Validated up front so a bad request fails before a batch
    # is created. A section's course is its subject; it falls back to the
    # paper-level course.
    mappings = {m.section_index: m for m in data.section_mappings}
    courses_cache: Dict[int, Course] = {course.id: course} if course else {}
    section_courses: Dict[int, Course] = {}
    section_units: Dict[int, List[SyllabusUnit]] = {}
    for idx, m in mappings.items():
        if idx not in chosen:
            raise HTTPException(400, f"Section {idx + 1} has a mapping but isn't being generated")
        if m.course_id is not None and m.course_id not in courses_cache:
            courses_cache[m.course_id] = await _get_course_or_400(db, m.course_id, current_user)
        cid = m.course_id if m.course_id is not None else (course.id if course else None)
        wanted_unit_ids = list(dict.fromkeys(list(m.unit_ids) + ([m.unit_id] if m.unit_id is not None else [])))
        if (wanted_unit_ids or m.topics) and cid is None:
            raise HTTPException(400, f"Pick a course for the paper before choosing units/topics (section {idx + 1})")
        sec_course = courses_cache.get(cid) if cid is not None else None
        if sec_course is not None:
            section_courses[idx] = sec_course
        if wanted_unit_ids:
            by_id = {u.id: u for u in sec_course.units}
            missing = [uid for uid in wanted_unit_ids if uid not in by_id]
            if missing:
                raise HTTPException(400, f"Unit {missing[0]} doesn't belong to the course chosen for section {idx + 1}")
            section_units[idx] = [by_id[uid] for uid in wanted_unit_ids]

    # One paper = one course: every generated section defaults to it.
    if course is not None:
        for i in chosen:
            section_courses.setdefault(i, course)

    # The CO sheet lists every CO any section assesses: the paper-level
    # list plus whatever individual sections add through their own mapping.
    # fallback_cos is what a section WITHOUT its own COs spreads over.
    any_section_cos = any(m.co_codes for m in mappings.values())
    if co_codes:
        fallback_cos = list(co_codes)
    elif course is not None and not any_section_cos:
        fallback_cos = [o.code for o in course.outcomes][:12]
    else:
        fallback_cos = []
    union: List[str] = list(fallback_cos)
    for m in mappings.values():
        for c in m.co_codes:
            if c not in union:
                union.append(c)
    if union:
        co_codes = union[:12]
    if course is not None and not co_descriptions:
        co_descriptions = {
            o.code: o.description for o in course.outcomes
            if o.description and (not co_codes or o.code in co_codes)
        }
    k_levels_all = list(data.k_levels)
    for m in mappings.values():
        for k in m.k_levels:
            if k not in k_levels_all:
                k_levels_all.append(k)
    k_levels_all = k_levels_all[:12]

    total = sum(structure.sections[i].question_count for i in chosen)
    all_types = sorted({t for i in chosen for t in structure.sections[i].question_types})
    title = (data.title or "").strip() or structure.title or template.name

    batch = AIQuestionBatch(
        owner_id=current_user.id,
        organization_id=current_user.organization_id,
        subject=exam.name,
        difficulty=data.difficulty or "medium",
        category=exam.name,
        question_types=all_types,
        requested_count=total,
        generated_count=0,
        tags=[exam.slug],
        status="generating",
        template_id=template.id,
        course_id=course.id if course else None,
    )
    db.add(batch)
    await db.commit()
    await db.refresh(batch)

    all_sections_chosen = len(chosen) == len(structure.sections)
    layout = {
        "title": title,
        "exam_name": exam.name,
        "exam_full_name": exam.full_name,
        "duration_minutes": structure.duration_minutes,
        "total_marks": structure.total_marks if all_sections_chosen else None,
        "instructions": structure.instructions,
        "paper_format": pfl.snapshot_format(
            structure.paper_format.model_dump() if structure.paper_format else None,
            data.header_values, co_codes, co_descriptions, k_levels_all,
            course_id=course.id if course else None,
            course_name=course.name if course else None,
            course_code=course.code if course else None,
        ),
        "sections": [],
    }

    async def event_stream():
        generated_total = 0
        yield _event({
            "type": "start",
            "batch_id": batch.id,
            "total": total,
            "sections": [
                {"index": i, "name": structure.sections[i].name, "count": structure.sections[i].question_count}
                for i in chosen
            ],
        })

        try:
            for i in chosen:
                section = structure.sections[i]
                yield _event({
                    "type": "section_start", "batch_id": batch.id,
                    "section_index": i, "name": section.name, "count": section.question_count,
                })

                section_ids: List[int] = []
                stems: List[str] = []
                # Course outcome + K-level per question slot (institution layout only).
                # A section's own mapping (unit/topic/COs/K-levels) wins over
                # the paper-level lists.
                mapping = mappings.get(i)
                units_i = section_units.get(i) or []
                sec_course = section_courses.get(i)
                sec_cos = (mapping.co_codes if mapping and mapping.co_codes else fallback_cos)
                sec_ks = (mapping.k_levels if mapping and mapping.k_levels else data.k_levels)
                topic_label = None
                prompt_section = section
                if mapping and (mapping.topics or units_i):
                    if mapping.topics:
                        topics = [f"{units_i[0].title} - {t}" if len(units_i) == 1 else t for t in mapping.topics]
                        topic_label = ", ".join(mapping.topics)[:200]
                    else:
                        topics = []
                        for u in units_i:
                            unit_topics = [t.title for t in u.topics] or [u.title]
                            topics.extend(unit_topics if len(units_i) == 1 else [f"{u.title} - {t}" for t in unit_topics])
                        topics = topics[:40]
                        topic_label = ", ".join(u.title for u in units_i)[:200]
                    prompt_section = section.model_copy(update={"topics": topics})
                if sec_course is not None:
                    # The section's subject is its course.
                    prompt_section = prompt_section.model_copy(update={"subject": sec_course.name})
                slot_cos = pfl.spread_cos(sec_cos, section.question_count, section.choice == "either_or")
                slot_ks = pfl.spread_k_levels(sec_ks, section.question_count, section.choice == "either_or")

                async def run_chunk(count: int, rule_difficulty: Optional[str] = None):
                    """Generates `count` questions for this section, yielding
                    NDJSON event strings and recording ids/stems."""
                    req = pt.build_chunk_request(
                        exam_name=exam.name, exam_full_name=exam.full_name, exam_slug=exam.slug,
                        template_name=template.name, section=prompt_section, count=count,
                        difficulty=data.difficulty or rule_difficulty, extra_instructions=data.extra_instructions,
                        avoid=stems,
                    )
                    async for kind, payload in generate_ai_questions_stream(req):
                        if kind == "question":
                            fields = payload.model_dump()
                            # Marks come from the model paper's pattern, not from the AI.
                            fields["points"] = section.marks_per_question
                            fields["negative_marks"] = section.negative_marks
                            if topic_label and not fields.get("topic"):
                                fields["topic"] = topic_label
                            if sec_course is not None:
                                fields["category"] = sec_course.name
                            if len(section_ids) < len(slot_cos) and slot_cos[len(section_ids)]:
                                fields["co_code"] = slot_cos[len(section_ids)]
                            if len(section_ids) < len(slot_ks) and slot_ks[len(section_ids)]:
                                fields["k_level"] = slot_ks[len(section_ids)]
                            q = Question(
                                quiz_id=None,
                                owner_id=current_user.id,
                                organization_id=current_user.organization_id,
                                status="draft",
                                generation_batch_id=batch.id,
                                **fields,
                            )
                            db.add(q)
                            await db.commit()
                            await db.refresh(q)
                            section_ids.append(q.id)
                            stems.append(pt.question_stem(q.text))
                            yield _event({
                                "type": "question", "batch_id": batch.id, "section_index": i,
                                "question": AIQuestionDraftOut.model_validate(q).model_dump(mode="json"),
                            })
                        else:
                            yield _event({
                                "type": "skipped", "batch_id": batch.id,
                                "section_index": i, "reason": payload,
                            })

                # Rules (difficulty + count each) split the section into
                # differently-difficult batches; without rules it's one
                # batch at the section's own difficulty.
                if section.rules:
                    plan = [(size, rule.difficulty) for rule in section.rules for size in pt.chunk_sizes(rule.count)]
                else:
                    plan = [(size, None) for size in pt.chunk_sizes(section.question_count)]
                for size, rule_difficulty in plan:
                    async for line in run_chunk(size, rule_difficulty):
                        yield line

                # One top-up pass if some questions were rejected by validation.
                shortfall = section.question_count - len(section_ids)
                if shortfall > 0:
                    async for line in run_chunk(min(shortfall, pt.CHUNK_SIZE)):
                        yield line

                generated_total += len(section_ids)
                layout["sections"].append({
                    "name": section.name,
                    "instructions": section.instructions,
                    "label_prefix": section.label_prefix or pfl.default_prefix(i),
                    "choice": section.choice,
                    "marks_per_question": section.marks_per_question,
                    "question_ids": section_ids,
                })
                # Saved after every section so a dropped connection still
                # leaves a printable layout for what was generated.
                batch.paper_layout = dict(layout)
                batch.generated_count = generated_total
                await db.commit()

                yield _event({
                    "type": "section_done", "batch_id": batch.id, "section_index": i,
                    "generated": len(section_ids), "requested": section.question_count,
                })
        except RuntimeError as exc:
            batch.status = "failed" if not generated_total else "partial"
            batch.error_message = str(exc)
            batch.generated_count = generated_total
            if layout["sections"]:
                batch.paper_layout = dict(layout)
            await db.commit()
            yield _event({"type": "error", "batch_id": batch.id, "message": str(exc)})
            return

        if not generated_total:
            batch.status = "failed"
            batch.error_message = "The model returned no usable questions"
        elif generated_total < total:
            batch.status = "partial"
        else:
            batch.status = "completed"
        await db.commit()

        yield _event({
            "type": "done", "batch_id": batch.id,
            "requested": total, "generated": generated_total, "status": batch.status,
        })

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")


# ── Export a batch as a printable Word / PDF paper ─────────────────────

def _safe_filename(title: str, ext: str) -> str:
    base = re.sub(r"[^\w\- ]+", "", title, flags=re.UNICODE).strip().replace(" ", "_")
    return f"{base or 'question_paper'}.{ext}"


class PaperDetailsUpdate(BaseModel):
    """Values printed in the org's paper header, editable after generation."""
    header_values: Optional[dict] = None
    co_codes: Optional[List[str]] = Field(default=None, max_length=12)
    co_descriptions: Optional[dict] = None
    # Bloom's/Knowledge levels listed in the CO sheet's Assessment Pattern
    # header -- editing this does NOT retag already-generated questions'
    # Question.k_level (same convention as co_codes above: editing the
    # paper's CO list doesn't retag Question.co_code either -- individual
    # drafts are corrected via the normal AI Question Generator review UI).
    k_levels: Optional[List[str]] = Field(default=None, max_length=12)


@export_router.patch("/batches/{batch_id}/paper-details")
async def update_paper_details(
    batch_id: int,
    data: PaperDetailsUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Course code / date / faculty / CO descriptions for a generated paper
    (shown in the header + CO sheet of the exported PDF / Word)."""
    batch = (await db.execute(
        scope_owned(select(AIQuestionBatch).where(AIQuestionBatch.id == batch_id), AIQuestionBatch, current_user)
    )).scalar_one_or_none()
    if not batch:
        raise HTTPException(404, "Batch not found")
    layout = dict(batch.paper_layout or {})
    snap = dict(layout.get("paper_format") or {})
    if not snap:
        raise HTTPException(409, "This paper was not generated from an organization layout")
    if data.header_values is not None:
        snap["header_values"] = {str(k)[:80]: str(v)[:300] for k, v in data.header_values.items()}
    if data.co_codes is not None:
        snap["co_codes"] = [c.strip().upper() for c in data.co_codes if c and c.strip()]
    if data.co_descriptions is not None:
        snap["co_descriptions"] = {str(k)[:20]: str(v)[:300] for k, v in data.co_descriptions.items()}
    if data.k_levels is not None:
        snap["k_levels"] = [k.strip().upper() for k in data.k_levels if k and k.strip().upper() in ALLOWED_K_LEVELS]
    layout["paper_format"] = snap
    batch.paper_layout = layout  # reassign so SQLAlchemy sees the JSON change
    await db.commit()
    return {"paper_format": snap}


# ── Preview / edit a generated paper ───────────────────────────────────

class PaperSectionEdit(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    instructions: Optional[str] = Field(default=None, max_length=1000)
    label_prefix: Optional[str] = Field(default=None, max_length=3)
    choice: str = "all"                      # "all" | "either_or"
    marks_per_question: float = Field(default=1, ge=0, le=100)
    # True when the admin changed this section's marks: the new value is then
    # written onto its (draft) questions' points.
    apply_marks: bool = False
    question_ids: List[int] = Field(default_factory=list, max_length=400)


class PaperEdit(BaseModel):
    title: Optional[str] = Field(default=None, max_length=200)
    duration_minutes: Optional[int] = Field(default=None, ge=1, le=1440)
    total_marks: Optional[float] = Field(default=None, ge=0)
    instructions: List[str] = Field(default_factory=list, max_length=40)
    sections: List[PaperSectionEdit] = Field(default_factory=list, max_length=20)


async def _batch_with_questions(db: AsyncSession, batch_id: int, user: User):
    batch = (await db.execute(
        scope_owned(select(AIQuestionBatch).where(AIQuestionBatch.id == batch_id), AIQuestionBatch, user)
    )).scalar_one_or_none()
    if not batch:
        raise HTTPException(404, "Batch not found")
    questions = (await db.execute(
        scope_owned(select(Question).where(Question.generation_batch_id == batch_id), Question, user)
        .order_by(Question.id)
    )).scalars().all()
    return batch, questions


@export_router.get("/batches/{batch_id}/paper")
async def get_batch_paper(
    batch_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """The paper exactly as it will print: header details plus every section
    with its questions in order. Questions that belong to the batch but to no
    section come back in `unassigned` (they are not printed once the paper has
    been saved from the editor)."""
    batch, questions = await _batch_with_questions(db, batch_id, current_user)
    by_id = {q.id: q for q in questions}
    layout = batch.paper_layout or {}

    def out(q):
        return AIQuestionDraftOut.model_validate(q).model_dump(mode="json")

    used: set = set()
    sections = []
    for idx, s in enumerate(layout.get("sections") or []):
        ids = [qid for qid in (s.get("question_ids") or []) if qid in by_id and qid not in used]
        used.update(ids)
        sections.append({
            "name": s.get("name") or f"Section {idx + 1}",
            "instructions": s.get("instructions"),
            "label_prefix": s.get("label_prefix") or pfl.default_prefix(idx),
            "choice": s.get("choice") or "all",
            "marks_per_question": s.get("marks_per_question") or 1,
            "questions": [out(by_id[i]) for i in ids],
        })
    rest = [q for q in questions if q.id not in used]
    unassigned = []
    if not sections:
        sections.append({
            "name": batch.topic or batch.subject or "Questions",
            "instructions": None,
            "label_prefix": "A",
            "choice": "all",
            "marks_per_question": float(rest[0].points) if rest and rest[0].points else 1,
            "questions": [out(q) for q in rest],
        })
    else:
        unassigned = [out(q) for q in rest]

    return {
        "batch_id": batch.id,
        "status": batch.status,
        "title": layout.get("title") or f"{batch.subject} Question Paper",
        "duration_minutes": layout.get("duration_minutes"),
        "total_marks": layout.get("total_marks"),
        "instructions": list(layout.get("instructions") or []),
        "has_format": bool(layout.get("paper_format")),
        "format": layout.get("paper_format"),
        "sections": sections,
        "unassigned": unassigned,
    }


@export_router.put("/batches/{batch_id}/paper")
async def save_batch_paper(
    batch_id: int,
    data: PaperEdit,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Saves the editor's arrangement: paper title/duration/marks/instructions,
    the sections (name, letter, either/or, marks, order) and which questions
    sit in which section, in order. Question TEXT is edited through the normal
    draft endpoints; this only stores the layout."""
    batch, questions = await _batch_with_questions(db, batch_id, current_user)
    by_id = {q.id: q for q in questions}
    if not data.sections:
        raise HTTPException(400, "A paper needs at least one section")

    seen: set = set()
    sections = []
    for idx, s in enumerate(data.sections):
        for qid in s.question_ids:
            if qid not in by_id:
                raise HTTPException(400, f"Question {qid} isn't part of this paper")
            if qid in seen:
                raise HTTPException(400, "A question can only be in one section")
            seen.add(qid)
        prefix = (s.label_prefix or "").strip().upper()[:3] or pfl.default_prefix(idx)
        if s.apply_marks:
            for qid in s.question_ids:
                if by_id[qid].status == "draft":
                    by_id[qid].points = s.marks_per_question
        sections.append({
            "name": s.name.strip(),
            "instructions": (s.instructions or "").strip() or None,
            "label_prefix": prefix,
            "choice": "either_or" if s.choice == "either_or" else "all",
            "marks_per_question": s.marks_per_question,
            "question_ids": list(s.question_ids),
        })

    layout = dict(batch.paper_layout or {})
    layout["title"] = (data.title or "").strip() or layout.get("title") or f"{batch.subject} Question Paper"
    layout["duration_minutes"] = data.duration_minutes
    layout["total_marks"] = data.total_marks
    layout["instructions"] = [i.strip() for i in data.instructions if i and i.strip()]
    layout["sections"] = sections
    layout["edited"] = True   # unassigned questions are no longer printed as "Additional questions"
    batch.paper_layout = layout  # reassign so SQLAlchemy sees the JSON change
    await db.commit()
    return {"ok": True, "sections": len(sections)}


@export_router.get("/batches/{batch_id}/export")
async def export_batch_paper(
    batch_id: int,
    format: str = Query("pdf", pattern="^(pdf|docx)$"),
    answers: bool = Query(False, description="Append an answer key (with explanations) on a new page"),
    title: Optional[str] = Query(None, max_length=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Downloads an AI batch as a print-ready question paper.

    A batch generated from an exam pattern (Exam Paper Builder) is laid out
    with that pattern's header, instructions and sections. Any other AI
    batch is exported as a single section. Draft and approved questions are
    both included -- review/approve first if you only want vetted ones.
    Question images are not embedded (text only).
    """
    batch = (await db.execute(
        scope_owned(select(AIQuestionBatch).where(AIQuestionBatch.id == batch_id), AIQuestionBatch, current_user)
    )).scalar_one_or_none()
    if not batch:
        raise HTTPException(404, "Batch not found")

    questions = (await db.execute(
        scope_owned(select(Question).where(Question.generation_batch_id == batch_id), Question, current_user)
        .order_by(Question.id)
    )).scalars().all()
    if not questions:
        raise HTTPException(409, "This batch has no questions to export")
    by_id = {q.id: q for q in questions}

    layout = batch.paper_layout or {}
    org_name = None
    if current_user.organization_id:
        org = await db.get(Organization, current_user.organization_id)
        org_name = org.name if org else None

    number = 0
    sections: List[paper_export.PaperSection] = []
    used: set = set()
    # Organization layout (college header, Part tables, CO sheet...), if the
    # batch was generated from a template that had one.
    fmt = pfl.build_format_spec(layout.get("paper_format"))

    def make_section(name: str, instructions: Optional[str], ids: List[int],
                     prefix: Optional[str] = None, choice: str = "all",
                     marks: float = 0) -> Optional[paper_export.PaperSection]:
        nonlocal number
        items = []
        for qid in ids:
            q = by_id.get(qid)
            if q is None or qid in used:
                continue
            used.add(qid)
            number += 1
            pq = paper_export.build_paper_question(q, number)
            if prefix:
                pq.label = f"{prefix}{len(items) + 1}"
            items.append(pq)
        if not items:
            return None
        if fmt:
            name = pfl.part_title(name, choice, len(items), marks)
        return paper_export.PaperSection(name=name, instructions=instructions, questions=items, choice=choice)

    if layout.get("sections"):
        for idx, s in enumerate(layout["sections"]):
            sec = make_section(
                s.get("name") or "Section", s.get("instructions"), s.get("question_ids") or [],
                prefix=s.get("label_prefix") or pfl.default_prefix(idx),
                choice=s.get("choice") or "all",
                marks=float(s.get("marks_per_question") or 0),
            )
            if sec:
                sections.append(sec)
        leftovers = [q.id for q in questions if q.id not in used]  # added by hand after generation
        if leftovers and not layout.get("edited"):
            sec = make_section("Additional questions", None, leftovers)
            if sec:
                sections.append(sec)
    else:
        sec = make_section(batch.topic or batch.subject or "Questions", None, [q.id for q in questions])
        if sec:
            sections.append(sec)

    doc_title = (title or "").strip() or layout.get("title") or f"{batch.subject} Question Paper"
    doc = paper_export.PaperDocument(
        title=doc_title,
        subtitle=layout.get("exam_full_name") or layout.get("exam_name"),
        organization=org_name,
        duration_minutes=layout.get("duration_minutes"),
        total_marks=layout.get("total_marks"),
        instructions=list(layout.get("instructions") or []),
        sections=sections,
        include_answer_key=answers,
        fmt=fmt,
    )

    try:
        if format == "docx":
            content = await run_in_threadpool(paper_export.build_docx, doc)
            media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        else:
            content = await run_in_threadpool(paper_export.build_pdf, doc)
            media = "application/pdf"
    except Exception as exc:  # layout/lib failure -- surface a clean error
        logger.exception("Paper export failed for batch %s", batch_id)
        raise HTTPException(500, f"Couldn't build the {format.upper()} file: {exc}")

    filename = _safe_filename(doc_title, format)
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
