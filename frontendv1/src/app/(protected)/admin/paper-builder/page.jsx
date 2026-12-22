'use client'

import { useEffect, useMemo, useRef, useState } from 'react'

import { useAuth } from '../../../../context/AuthContext'
import { useToast } from '../../../../context/ToastContext'
import { Loading, Modal, Select, Spinner, EmptyState, DiffBadge } from '../../../../components/Shared'
import { QUESTION_TYPES, questionTypeLabel } from '../../../../components/QuestionEditor'
import QuestionText, { renderMathText } from '../../../../components/QuestionText'
import { api } from '../../../../api'
import PaperEditor from './PaperEditor'
import EmojiIcon from '@/components/EmojiIcon'
import { appConfirm, appPrompt } from '@/components/AppDialog'

const DIFFICULTIES = ['easy', 'medium', 'hard']
const K_LEVELS = ['K1', 'K2', 'K3', 'K4', 'K5', 'K6']
const KEYS = ['A', 'B', 'C', 'D', 'E', 'F']

const STATUS_LABELS = {
  uploaded: 'Uploaded. Needs structure',
  analyzed: 'Ready',
  failed: 'Analysis failed',
}

function statusBadgeClass(status) {
  if (status === 'analyzed') return 'badge-easy'
  if (status === 'failed') return 'badge-hard'
  return 'badge-gray'
}

// Triggers a browser save-as for a blob the API returned (Word/PDF export,
// original template download) -- nothing in this app downloads a raw
// binary blob yet (CSV exports go through downloadCsvAsXlsx instead), so
// this is the plain anchor-click pattern.
function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

// ============================================================
// Compact read-only question preview (for the live generation stream and
// batch history) -- trimmed version of the AnswerSummary/QuestionSummary
// pattern used on the AI Question Generator / Papers review pages.
// ============================================================

function QuestionPreview({ q }) {
  const type = q.question_type || 'multiple_choice'

  return (
    <div className="card qs-form">
      <div style={{ display: 'flex', gap: '0.375rem', flexWrap: 'wrap', marginBottom: '0.5rem' }}>
        <span className="badge badge-gray">{questionTypeLabel(type)}</span>
        {q.difficulty && <DiffBadge level={q.difficulty} />}
        {q.points != null && <span className="badge badge-gray">{q.points} pt{q.points === 1 ? '' : 's'}</span>}
        {q.negative_marks > 0 && <span className="badge badge-gray">-{q.negative_marks} wrong</span>}
      </div>
      <QuestionText text={q.text} className="question-list-body" />
      {(type === 'multiple_choice' || type === 'true_false') && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.3rem', marginTop: '0.625rem' }}>
          {(q.options || []).map((opt, i) => {
            const correct = q.correct_option === i
            return (
              <div key={i} style={{
                display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.3rem 0.55rem',
                background: correct ? 'rgba(52,211,153,0.1)' : 'var(--bg3)',
                border: `1px solid ${correct ? 'rgba(52,211,153,0.3)' : 'var(--border)'}`,
                borderRadius: 6, fontSize: '0.78rem',
              }}>
                <span style={{
                  width: 18, height: 18, borderRadius: 4, flexShrink: 0,
                  background: correct ? 'var(--accent2)' : 'var(--card2)',
                  color: correct ? '#0a0a0f' : 'var(--text3)',
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  fontSize: '0.6rem', fontWeight: 700,
                }}>{KEYS[i] || i + 1}</span>
                <span style={{ color: correct ? 'var(--accent2)' : 'var(--text2)' }}>{renderMathText(opt, `pb-opt-${q.id}-${i}`)}</span>
              </div>
            )
          })}
        </div>
      )}
      {type === 'multiple_select' && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.3rem', marginTop: '0.625rem' }}>
          {(q.options || []).map((opt, i) => {
            const correct = (q.correct_options || []).includes(i)
            return (
              <div key={i} style={{
                display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.3rem 0.55rem',
                background: correct ? 'rgba(52,211,153,0.1)' : 'var(--bg3)',
                border: `1px solid ${correct ? 'rgba(52,211,153,0.3)' : 'var(--border)'}`,
                borderRadius: 6, fontSize: '0.78rem',
              }}>
                <span style={{ color: correct ? 'var(--accent2)' : 'var(--text2)' }}>{correct ? '✓ ' : ''}{renderMathText(opt, `pb-mopt-${q.id}-${i}`)}</span>
              </div>
            )
          })}
        </div>
      )}
      {type === 'short_answer' && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.3rem', marginTop: '0.625rem' }}>
          {(q.expected_answers || []).map((a, i) => (
            <span key={i} style={{ padding: '0.2rem 0.55rem', background: 'var(--bg3)', border: '1px solid var(--border)', borderRadius: 999, fontSize: '0.75rem' }}>{a}</span>
          ))}
        </div>
      )}
    </div>
  )
}

// ============================================================
// UPLOAD / CREATE-MANUALLY MODAL
// ============================================================

function NewTemplateModal({ token, toast, exams, onClose, onCreated }) {
  const [mode, setMode] = useState('upload') // 'upload' | 'manual'
  const [examId, setExamId] = useState('')
  const [name, setName] = useState('')
  const [file, setFile] = useState(null)
  const [saving, setSaving] = useState(false)

  const examOptions = useMemo(() => exams.map(e => ({ value: String(e.id), label: e.name })), [exams])

  const submit = async (e) => {
    e.preventDefault()
    if (!examId) return toast('Select an exam', 'error')
    if (mode === 'upload' && !file) return toast('Choose a PDF, Word (.docx) or .txt file', 'error')
    setSaving(true)
    try {
      if (mode === 'upload') {
        const template = await api.uploadPaperTemplate(token, Number(examId), name.trim(), file)
        toast(
          template.status === 'analyzed'
            ? 'Uploaded · Gemini worked out the structure, review it below'
            : `Uploaded, but analysis didn't finish: ${template.error_message || 'fill the structure in by hand'}`,
          template.status === 'analyzed' ? 'success' : 'info',
        )
        onCreated(template)
      } else {
        if (!name.trim()) return toast('Give this pattern a name', 'error')
        const template = await api.createManualPaperTemplate(token, Number(examId), {
          name: name.trim(),
          structure: { sections: [{ name: 'Section 1' }] },
        })
        toast('Template created. Fill in the sections', 'success')
        onCreated(template)
      }
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal title="New Exam Pattern" onClose={onClose}>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <div className="flex gap-2">
          <button type="button" className={`btn btn-sm ${mode === 'upload' ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setMode('upload')}>
            Upload a model paper
          </button>
          <button type="button" className={`btn btn-sm ${mode === 'manual' ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setMode('manual')}>
            ✎ Create manually
          </button>
        </div>

        <Select label="Exam" value={examId} onChange={setExamId} options={examOptions} placeholder="Select exam" />

        <div className="input-group">
          <label className="input-label">Name {mode === 'upload' && '(optional. Defaults to the file name)'}</label>
          <input className="input" value={name} onChange={e => setName(e.target.value)} placeholder="e.g. CAT 2025 official pattern" />
        </div>

        {mode === 'upload' ? (
          <div className="input-group">
            <label className="input-label">Model paper (PDF, Word .docx, or .txt. Max 25 MB)</label>
            <input
              className="input"
              type="file"
              accept=".pdf,.docx,.txt,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain"
              onChange={e => setFile(e.target.files?.[0] || null)}
            />
            <p className="text-xs text-white/40 mt-1.5">
              The file is stored and Gemini reads it to work out duration, marks, sections, question counts
              and negative marking. You can correct anything it gets wrong afterwards.
            </p>
          </div>
        ) : (
          <p className="text-xs text-white/40">
            Starts with one empty section. Add the rest and fill in question counts/marks after creating it.
            Useful when there's no Gemini key configured, or you already know the pattern by heart.
          </p>
        )}

        <div className="flex justify-end gap-2 mt-2">
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={saving}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? <Spinner sm /> : mode === 'upload' ? 'Upload' : 'Create'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

// ============================================================
// STRUCTURE EDITOR (sections table)
// ============================================================

// Course Management mapping shared by the structure editor (per-section
// course / unit / topics / CO / K level) and the generate panel (paper-wide
// course, COs, header values + the request payload).
function useCourseMapping(template, token, toast) {
  const paperFormat = template.structure?.paper_format || null
  const headerLabels = useMemo(
    () => [...new Set((paperFormat?.header_rows || []).flat())],
    [paperFormat]
  )
  const [courses, setCourses] = useState([])
  const [courseId, setCourseId] = useState('')
  const [courseDetail, setCourseDetail] = useState(null)
  const [loadingCourse, setLoadingCourse] = useState(false)
  const [selectedCos, setSelectedCos] = useState([])
  const [manualCos, setManualCos] = useState('')
  const [kLevels, setKLevels] = useState([])
  // { [sectionIndex]: { courseId, unitId, topics: [], cos: [], ks: [] } }
  const [sectionMaps, setSectionMaps] = useState({})
  const [courseDetails, setCourseDetails] = useState({})
  const [loadingSectionCourse, setLoadingSectionCourse] = useState({})
  const [headerValues, setHeaderValues] = useState({})
  const [department, setDepartment] = useState('')
  const [testNo, setTestNo] = useState('')

  useEffect(() => {
    api.adminCourses(token)
      .then(data => setCourses(Array.isArray(data) ? data : []))
      .catch(() => {})
  }, [token])

  useEffect(() => {
    // Sections following the paper course lose their unit/topic/CO picks;
    // sections with their own course keep theirs.
    setSectionMaps(cur => Object.fromEntries(Object.entries(cur).map(([k, m]) =>
      [k, { ...m, unitIds: [], topics: [], cos: [] }])))
    if (!courseId) { setCourseDetail(null); setSelectedCos([]); return }
    let cancelled = false
    setLoadingCourse(true)
    api.adminCourse(token, courseId)
      .then(data => {
        if (cancelled) return
        setCourseDetail(data)
        setSelectedCos((data?.outcomes || []).map(o => o.code).slice(0, 12))
      })
      .catch(err => {
        if (cancelled) return
        toast(err.message || 'Unable to load course details', 'error')
        setCourseDetail(null)
        setSelectedCos([])
      })
      .finally(() => { if (!cancelled) setLoadingCourse(false) })
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [courseId, token])

  const courseLabel = (c) => (c.code ? `${c.name} (${c.code})` : c.name)
  const outcomes = courseDetail?.outcomes || []
  const selectedCourseLabel = useMemo(() => {
    const c = courses.find(x => String(x.id) === String(courseId))
    return c ? courseLabel(c) : ''
  }, [courses, courseId])
  const courseOptions = useMemo(
    () => [{ value: '', label: '— No course (type COs by hand) —' }, ...courses.map(c => ({ value: String(c.id), label: courseLabel(c) }))],
    [courses]
  )
  const sectionCourseOptions = useMemo(
    () => [
      { value: '', label: courseId ? `Same as paper (${selectedCourseLabel})` : 'Same as paper / none' },
      ...courses.map(c => ({ value: String(c.id), label: courseLabel(c) })),
    ],
    [courses, courseId, selectedCourseLabel]
  )

  const toggleIn = (setter, value) =>
    setter(cur => (cur.includes(value) ? cur.filter(v => v !== value) : [...cur, value]))

  const EMPTY_MAP = { unitIds: [], topics: [], cos: [], ks: [] }
  const sectionMap = (i) => sectionMaps[i] || EMPTY_MAP
  const updateSection = (i, patch) =>
    setSectionMaps(cur => ({ ...cur, [i]: { ...(cur[i] || EMPTY_MAP), ...patch } }))
  const toggleSectionList = (i, key, value) => {
    const list = sectionMap(i)[key]
    updateSection(i, { [key]: list.includes(value) ? list.filter(v => v !== value) : [...list, value] })
  }
  const effectiveCourseId = (i) => sectionMap(i).courseId || courseId
  const detailFor = (id) => {
    if (!id) return null
    return String(id) === String(courseId) ? courseDetail : courseDetails[String(id)] || null
  }
  const chooseSectionCourse = (i, value) => {
    updateSection(i, { courseId: value, unitId: '', topics: [], cos: [] })
    if (value && String(value) !== String(courseId) && !courseDetails[String(value)]) {
      setLoadingSectionCourse(cur => ({ ...cur, [value]: true }))
      api.adminCourse(token, value)
        .then(data => setCourseDetails(cur => ({ ...cur, [String(value)]: data })))
        .catch(err => toast(err.message || 'Unable to load course details', 'error'))
        .finally(() => setLoadingSectionCourse(cur => ({ ...cur, [value]: false })))
    }
  }
  const unitOptionsFor = (detail) =>
    (detail?.units || []).map(u => ({ value: String(u.id), label: `Unit ${u.unit_no}: ${u.title}` }))
  const topicsFor = (detail, unitIds) =>
    (detail?.units || [])
      .filter(u => unitIds.includes(String(u.id)))
      .flatMap(u => (u.topics || []).map(t => t.title))
  // COs mapped to the chosen units in Course Management, else every CO of the course.
  const coCodesFor = (detail, unitIds) => {
    const mapped = [...new Set(
      (detail?.units || [])
        .filter(u => unitIds.includes(String(u.id)))
        .flatMap(u => u.co_codes || [])
    )]
    return mapped.length > 0 ? mapped : (detail?.outcomes || []).map(o => o.code)
  }

  return {
    headerLabels, courseId, setCourseId, loadingCourse, outcomes,
    selectedCos, setSelectedCos, manualCos, setManualCos, kLevels, setKLevels,
    sectionMaps, headerValues, setHeaderValues, department, setDepartment, testNo, setTestNo,
    courseOptions, sectionCourseOptions, loadingSectionCourse, toggleIn,
    sectionMap, updateSection, toggleSectionList, effectiveCourseId, detailFor,
    chooseSectionCourse, unitOptionsFor, topicsFor, coCodesFor,
  }
}

// Units / Topics / CO / K level for ONE section. The course is paper-wide
// (chosen once at the top of the structure), so sections only pick units --
// any number of them, up to every unit for a full terminal exam.
function SectionCourseMapping({ cm, index }) {
  const m = cm.sectionMap(index)
  const detail = cm.detailFor(cm.courseId)
  const units = detail?.units || []
  const topics = cm.topicsFor(detail, m.unitIds)
  const coCodes = cm.coCodesFor(detail, m.unitIds)
  const chip = (active, label, onClick) => (
    <button key={label} type="button" className={active ? 'btn btn-primary btn-sm' : 'btn btn-ghost btn-sm'} onClick={onClick}>
      {label}
    </button>
  )

  const setUnits = (ids) => {
    const allowed = cm.topicsFor(detail, ids)
    cm.updateSection(index, { unitIds: ids, topics: m.topics.filter(t => allowed.includes(t)) })
  }
  const toggleUnit = (id) =>
    setUnits(m.unitIds.includes(id) ? m.unitIds.filter(x => x !== id) : [...m.unitIds, id])
  const allSelected = units.length > 0 && m.unitIds.length === units.length

  return (
    <div className="mt-3 pt-3" style={{ borderTop: '1px solid var(--border)' }}>
      <div style={{ fontSize: '0.72rem', color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '0.5rem' }}>
        Units, COs and K level for this section
      </div>

      {!cm.courseId ? (
        <p className="text-xs text-white/40">Choose the paper's course above to pick units.</p>
      ) : cm.loadingCourse ? (
        <Spinner sm />
      ) : (
        <>
          <div className="input-group">
            <label className="input-label">Units ({m.unitIds.length} of {units.length} selected)</label>
            <div className="flex flex-wrap gap-1.5">
              {units.length > 0 && chip(allSelected, 'All units', () => setUnits(allSelected ? [] : units.map(u => String(u.id))))}
              {units.map(u => chip(m.unitIds.includes(String(u.id)), `Unit ${u.unit_no}: ${u.title}`, () => toggleUnit(String(u.id))))}
            </div>
          </div>

          {topics.length > 0 && (
            <div className="input-group mt-2.5">
              <label className="input-label">Topics (optional - leave empty to cover all topics of the chosen units)</label>
              <div className="flex flex-wrap gap-1.5">
                {topics.map(t => chip(m.topics.includes(t), t, () => cm.toggleSectionList(index, 'topics', t)))}
              </div>
            </div>
          )}

          {coCodes.length > 0 && (
            <div className="input-group mt-2.5">
              <label className="input-label">Course outcomes (CO)</label>
              <div className="flex flex-wrap gap-1.5">
                {coCodes.map(c => chip(m.cos.includes(c), c, () => cm.toggleSectionList(index, 'cos', c)))}
              </div>
            </div>
          )}
        </>
      )}

      <div className="input-group mt-2.5">
        <label className="input-label">K level</label>
        <div className="flex flex-wrap gap-1.5">
          {K_LEVELS.map(k => chip(m.ks.includes(k), k, () => cm.toggleSectionList(index, 'ks', k)))}
        </div>
      </div>
    </div>
  )
}

function structureToForm(structure) {
  const s = structure || {}
  return {
    paper_format: s.paper_format || null,
    title: s.title || '',
    duration_minutes: s.duration_minutes ?? '',
    total_marks: s.total_marks ?? '',
    instructions: (s.instructions || []).join('\n'),
    sections: (s.sections || []).map((sec, i) => ({
      _key: `s${i}-${Date.now()}`,
      name: sec.name || '',
      subject: sec.subject || '',
      label_prefix: sec.label_prefix || '',
      choice: sec.choice || 'all',
      question_count: sec.question_count ?? 10,
      marks_per_question: sec.marks_per_question ?? 1,
      negative_marks: sec.negative_marks ?? 0,
      question_types: sec.question_types?.length ? sec.question_types : ['multiple_choice'],
      difficulty: sec.difficulty || 'medium',
      rules: (sec.rules && sec.rules.length
        ? sec.rules
        : [{ difficulty: sec.difficulty || 'medium', count: sec.question_count ?? 10 }]
      ).map(r => ({ difficulty: r.difficulty || 'medium', count: r.count ?? 5 })),
      topics: (sec.topics || []).join(', '),
      instructions: sec.instructions || '',
    })),
  }
}

function formToStructure(form) {
  return {
    paper_format: form.paper_format || null,
    title: form.title.trim() || null,
    duration_minutes: form.duration_minutes === '' ? null : Number(form.duration_minutes),
    total_marks: form.total_marks === '' ? null : Number(form.total_marks),
    instructions: form.instructions.split('\n').map(s => s.trim()).filter(Boolean),
    sections: form.sections.map(sec => ({
      name: sec.name.trim() || 'Section',
      subject: sec.subject.trim() || null,
      label_prefix: (sec.label_prefix || '').trim().toUpperCase() || null,
      choice: sec.choice || 'all',
      question_count: sec.rules.reduce((sum, r) => sum + (Number(r.count) || 0), 0) || 1,
      rules: sec.rules.map(r => ({ difficulty: r.difficulty || 'medium', count: Number(r.count) || 1 })),
      marks_per_question: Number(sec.marks_per_question) || 1,
      negative_marks: Number(sec.negative_marks) || 0,
      question_types: sec.question_types.length ? sec.question_types : ['multiple_choice'],
      difficulty: sec.rules[0]?.difficulty || 'medium',
      topics: sec.topics.split(',').map(t => t.trim()).filter(Boolean),
      instructions: sec.instructions.trim() || null,
    })),
  }
}

function StructureEditor({ template, token, toast, onSaved, cm }) {
  const [form, setForm] = useState(() => structureToForm(template.structure))
  const [saving, setSaving] = useState(false)
  const [reanalyzing, setReanalyzing] = useState(false)

  useEffect(() => { setForm(structureToForm(template.structure)) }, [template.id])

  const updateSection = (key, patch) => {
    setForm(f => ({ ...f, sections: f.sections.map(s => (s._key === key ? { ...s, ...patch } : s)) }))
  }
  const toggleSectionType = (key, value) => {
    setForm(f => ({
      ...f,
      sections: f.sections.map(s => (s._key === key
        ? { ...s, question_types: s.question_types.includes(value) ? s.question_types.filter(t => t !== value) : [...s.question_types, value] }
        : s)),
    }))
  }
  const addSection = () => {
    setForm(f => ({
      ...f,
      sections: [...f.sections, {
        _key: `new-${Date.now()}`, name: `Section ${f.sections.length + 1}`, subject: '',
        question_count: 10, marks_per_question: 1, negative_marks: 0,
        question_types: ['multiple_choice'], difficulty: 'medium', topics: '', instructions: '',
        rules: [{ difficulty: 'medium', count: 10 }],
        label_prefix: '', choice: 'all',
      }],
    }))
  }
  const removeSection = (key) => setForm(f => ({ ...f, sections: f.sections.filter(s => s._key !== key) }))

  const updateRule = (key, ri, patch) => {
    setForm(f => ({
      ...f,
      sections: f.sections.map(s => (s._key === key
        ? { ...s, rules: s.rules.map((r, i) => (i === ri ? { ...r, ...patch } : r)) }
        : s)),
    }))
  }
  const removeRule = (key, ri) => {
    setForm(f => ({
      ...f,
      sections: f.sections.map(s => (s._key === key && s.rules.length > 1
        ? { ...s, rules: s.rules.filter((_, i) => i !== ri) }
        : s)),
    }))
  }
  const sectionTotal = (s) => s.rules.reduce((sum, r) => sum + (Number(r.count) || 0), 0)
  // In an either/or part only one question of each pair is answered.
  const sectionAnswered = (s) => (s.choice === 'either_or' ? Math.ceil(sectionTotal(s) / 2) : sectionTotal(s))

  const totalQuestions = form.sections.reduce((sum, s) => sum + sectionTotal(s), 0)
  const computedMarks = form.sections.reduce((sum, s) => sum + sectionAnswered(s) * (Number(s.marks_per_question) || 0), 0)

  const save = async () => {
    if (form.sections.length === 0) return toast('Add at least one section', 'error')
    if (form.sections.some(s => !s.name.trim())) return toast('Every section needs a name', 'error')
    setSaving(true)
    try {
      const updated = await api.updatePaperTemplate(token, template.id, {
        structure: formToStructure(form),
      })
      toast('Structure saved', 'success')
      onSaved(updated)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  const reanalyze = async () => {
    if (!await appConfirm('Re-read the uploaded file with Gemini? This REPLACES the current structure. Any manual edits will be lost.')) return
    setReanalyzing(true)
    try {
      const updated = await api.reanalyzePaperTemplate(token, template.id)
      toast('Re-analyzed', 'success')
      onSaved(updated)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setReanalyzing(false)
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <div className="input-group">
          <label className="input-label">Paper title</label>
          <input className="input" value={form.title} onChange={e => setForm(f => ({ ...f, title: e.target.value }))} placeholder={template.name} />
        </div>
        <div className="input-group">
          <label className="input-label">Duration (minutes)</label>
          <input className="input" type="number" min={1} value={form.duration_minutes} onChange={e => setForm(f => ({ ...f, duration_minutes: e.target.value }))} />
        </div>
        <div className="input-group">
          <label className="input-label">Total marks (blank = computed: {computedMarks})</label>
          <input className="input" type="number" min={0} value={form.total_marks} onChange={e => setForm(f => ({ ...f, total_marks: e.target.value }))} placeholder={String(computedMarks)} />
        </div>
      </div>

      {cm && (
        <div className="input-group">
          <label className="input-label">Course for this paper (one course per paper)</label>
          <Select value={cm.courseId} onChange={cm.setCourseId} options={cm.courseOptions} />
        </div>
      )}

      <div className="input-group">
        <label className="input-label">General instructions (one per line)</label>
        <textarea className="input" rows={3} value={form.instructions} onChange={e => setForm(f => ({ ...f, instructions: e.target.value }))} placeholder={'Each question carries equal marks.\nThere is negative marking for wrong answers.'} />
      </div>

      <div style={{ fontSize: '0.72rem', color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
        Sections · {totalQuestions} question{totalQuestions === 1 ? '' : 's'} total
      </div>

      <div className="flex flex-col gap-3">
        {form.sections.map((sec, secIndex) => (
          <div key={sec._key} className="qs-section">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
              <div className="input-group">
                <label className="input-label">Section name</label>
                <input className="input" value={sec.name} onChange={e => updateSection(sec._key, { name: e.target.value })} />
              </div>
              <div className="input-group">
                <label className="input-label">Marks per question</label>
                <input className="input" type="number" min={0.5} step={0.5} value={sec.marks_per_question} onChange={e => updateSection(sec._key, { marks_per_question: e.target.value })} />
              </div>
              <div className="input-group">
                <label className="input-label">Negative marks</label>
                <input className="input" type="number" min={0} step={0.25} value={sec.negative_marks} onChange={e => updateSection(sec._key, { negative_marks: e.target.value })} />
              </div>
              <Select
                label="Answering"
                value={sec.choice}
                onChange={v => updateSection(sec._key, { choice: v })}
                options={[
                  { value: 'all', label: 'Answer all questions' },
                  { value: 'either_or', label: 'Either / OR pairs' },
                ]}
              />
              <div className="input-group">
                <label className="input-label">Label letter (B → B1, B2…)</label>
                <input className="input" maxLength={3} value={sec.label_prefix} onChange={e => updateSection(sec._key, { label_prefix: e.target.value.toUpperCase() })} placeholder={String.fromCharCode(65 + (secIndex % 26))} />
              </div>
            </div>

            <div className="mt-3 pt-3" style={{ borderTop: '1px solid var(--border)' }}>
              <div style={{ fontSize: '0.72rem', color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '0.5rem' }}>
                Rules · {sectionTotal(sec)} question{sectionTotal(sec) === 1 ? '' : 's'} in this section{sec.choice === 'either_or' ? `. Students answer ${sectionAnswered(sec)} (one from each OR pair: ${(sec.label_prefix || String.fromCharCode(65 + (secIndex % 26)))}1 OR ${(sec.label_prefix || String.fromCharCode(65 + (secIndex % 26)))}2, …)` : ''}
              </div>
              <div className="flex flex-col gap-2">
                {sec.rules.map((rule, ri) => (
                  <div key={ri} className="grid grid-cols-1 sm:grid-cols-[1fr_1fr_auto] gap-2.5 items-end">
                    <Select
                      label="Difficulty"
                      value={rule.difficulty}
                      onChange={v => updateRule(sec._key, ri, { difficulty: v })}
                      options={DIFFICULTIES.map(v => ({ value: v, label: v[0].toUpperCase() + v.slice(1) }))}
                    />
                    <div className="input-group">
                      <label className="input-label">How many questions</label>
                      <input className="input" type="number" min={1} max={200} value={rule.count} onChange={e => updateRule(sec._key, ri, { count: e.target.value })} />
                    </div>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => removeRule(sec._key, ri)} disabled={sec.rules.length < 2} style={{ opacity: sec.rules.length < 2 ? 0.4 : 1 }}>✕</button>
                  </div>
                ))}
              </div>
            </div>

            {cm && <SectionCourseMapping cm={cm} index={secIndex} />}

            <div className="flex flex-wrap gap-1.5 mt-2.5">
              {QUESTION_TYPES.map(t => (
                <button
                  key={t.value}
                  type="button"
                  className={sec.question_types.includes(t.value) ? 'btn btn-primary btn-sm' : 'btn btn-ghost btn-sm'}
                  onClick={() => toggleSectionType(sec._key, t.value)}
                >
                  <EmojiIcon value={t.icon} /> {t.label}
                </button>
              ))}
            </div>

            <div className="input-group mt-2.5">
              <label className="input-label">Section instructions (optional)</label>
              <input className="input" value={sec.instructions} onChange={e => updateSection(sec._key, { instructions: e.target.value })} placeholder="e.g. Questions 1-24 are based on the following passage." />
            </div>

            <div className="flex justify-end mt-2">
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => removeSection(sec._key)}>Remove section</button>
            </div>
          </div>
        ))}
      </div>

      <div className="flex justify-between items-center flex-wrap gap-2">
        <button type="button" className="btn btn-ghost btn-sm" onClick={addSection}>+ Add section</button>
        <div className="flex gap-2">
          {template.file_type && (
            <button type="button" className="btn btn-ghost btn-sm" onClick={reanalyze} disabled={reanalyzing}>
              {reanalyzing ? <Spinner sm /> : '↻ Re-analyze with AI'}
            </button>
          )}
          <button type="button" className="btn btn-primary btn-sm" onClick={save} disabled={saving}>
            {saving ? <Spinner sm /> : 'Save structure'}
          </button>
        </div>
      </div>
    </div>
  )
}

// ============================================================
// GENERATE PANEL (streamed)
// ============================================================

function GeneratePanel({ template, token, toast, onGenerated, onEditBatch, cm }) {
  const {
    headerLabels, courseId, setCourseId, loadingCourse, outcomes,
    selectedCos, setSelectedCos, manualCos, setManualCos, kLevels, setKLevels,
    sectionMaps, headerValues, setHeaderValues, department, setDepartment, testNo, setTestNo,
    courseOptions, toggleIn,
  } = cm
  const sections = template.structure?.sections || []
  const [selectedIndexes, setSelectedIndexes] = useState(() => sections.map((_, i) => i))
  const [title, setTitle] = useState('')
  const [difficulty, setDifficulty] = useState('')
  const [extraInstructions, setExtraInstructions] = useState('')
  const [generating, setGenerating] = useState(false)

  const [progress, setProgress] = useState(null) // {total, sections: [{index,name,count}]}
  const [sectionProgress, setSectionProgress] = useState({}) // index -> generated count
  const [liveQuestions, setLiveQuestions] = useState([])
  const [skipped, setSkipped] = useState([])
  const [resultBatchId, setResultBatchId] = useState(null)
  const [doneStatus, setDoneStatus] = useState(null)

  const buildPayload = () => {
    const header_values = {}
    Object.entries(headerValues).forEach(([k, v]) => { if (v && v.trim()) header_values[k] = v.trim() })
    if (department.trim()) header_values.Department = department.trim()
    if (testNo.trim()) header_values['Test No'] = testNo.trim()

    let co_codes = []
    const co_descriptions = {}
    if (courseId) {
      co_codes = selectedCos
      outcomes.forEach(o => { if (o.description) co_descriptions[o.code] = o.description })
    } else {
      co_codes = manualCos.split(',').map(c => c.trim()).filter(Boolean)
    }

    const section_mappings = selectedIndexes
      .map(i => {
        const m = sectionMaps[i]
        if (!m) return null
        if (!(m.unitIds.length || m.topics.length || m.cos.length || m.ks.length)) return null
        return {
          section_index: i,
          course_id: null,
          unit_ids: m.unitIds.map(Number),
          topics: m.topics,
          co_codes: m.cos,
          k_levels: m.ks,
        }
      })
      .filter(Boolean)

    return {
      title: title.trim() || null,
      difficulty: difficulty || null,
      section_indexes: selectedIndexes.length === sections.length ? null : selectedIndexes,
      extra_instructions: extraInstructions.trim() || null,
      header_values,
      course_id: courseId ? Number(courseId) : null,
      co_codes,
      co_descriptions,
      k_levels: kLevels,
      section_mappings,
    }
  }

  const bottomRef = useRef(null)
  useEffect(() => {
    if (generating) bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [liveQuestions, generating])

  useEffect(() => {
    // Selection resets whenever a different template's sections are shown.
    setSelectedIndexes(sections.map((_, i) => i))
  }, [template.id])

  const toggleSection = (i) => {
    setSelectedIndexes(cur => (cur.includes(i) ? cur.filter(x => x !== i) : [...cur, i].sort((a, b) => a - b)))
  }

  const generate = async () => {
    if (selectedIndexes.length === 0) return toast('Select at least one section', 'error')
    setGenerating(true)
    setProgress(null)
    setSectionProgress({})
    setLiveQuestions([])
    setSkipped([])
    setResultBatchId(null)
    setDoneStatus(null)

    // Local accumulator the onEvent callback closes over -- React state
    // set via setProgress() above won't be visible through this same
    // closure until the next render, so the section_done toast below reads
    // section names from here instead (same pattern as the streamed AI
    // Question Generator page's liveQuestions/liveSkipped locals).
    let sectionsMeta = []

    try {
      await api.generatePaperStream(token, template.id, buildPayload(), (event) => {
        if (event.type === 'start') {
          sectionsMeta = event.sections
          setProgress({ total: event.total, sections: event.sections })
          setResultBatchId(event.batch_id)
        } else if (event.type === 'question') {
          setLiveQuestions(cur => [...cur, event.question])
          setSectionProgress(cur => ({ ...cur, [event.section_index]: (cur[event.section_index] || 0) + 1 }))
        } else if (event.type === 'skipped') {
          setSkipped(cur => [...cur, event.reason])
        } else if (event.type === 'section_done') {
          const name = sectionsMeta.find(s => s.index === event.section_index)?.name || 'Section'
          toast(`"${name}": ${event.generated}/${event.requested} generated`, event.generated > 0 ? 'success' : 'error')
        } else if (event.type === 'error') {
          toast(event.message || 'Generation failed', 'error')
        } else if (event.type === 'done') {
          setDoneStatus(event.status)
          toast(`Paper generated: ${event.generated}/${event.requested} questions (${event.status})`, event.status === 'failed' ? 'error' : 'success')
        }
      })
    } catch (err) {
      toast(err.message || 'Unable to generate paper', 'error')
    } finally {
      setGenerating(false)
      onGenerated()
    }
  }

  if (sections.length === 0) {
    return <p className="text-sm text-white/40">Add at least one section to the structure above before generating a paper.</p>
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div className="input-group">
          <label className="input-label">Paper title (optional)</label>
          <input className="input" value={title} onChange={e => setTitle(e.target.value)} placeholder={template.structure?.title || template.name} />
        </div>
        <Select
          label="Difficulty override (optional)"
          value={difficulty}
          onChange={setDifficulty}
          options={DIFFICULTIES.map(v => ({ value: v, label: v[0].toUpperCase() + v.slice(1) }))}
          placeholder="Use each section's own"
        />
      </div>

      <div className="input-group">
        <label className="input-label">Extra instructions for the AI (optional)</label>
        <textarea className="input" rows={2} value={extraInstructions} onChange={e => setExtraInstructions(e.target.value)} placeholder="e.g. Focus on the 2024-25 syllabus. Write questions in Tamil." />
      </div>

      {/* COURSE / CO / K-LEVEL (paper-wide) */}
      <div className="card qs-form">
        <div style={{ fontSize: '0.72rem', color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '0.5rem' }}>
          Course mapping (paper-wide)
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div className="input-group">
            <label className="input-label">Department</label>
            <input className="input" value={department} onChange={e => setDepartment(e.target.value)} />
          </div>
          <div className="input-group">
            <label className="input-label">Test No</label>
            <input className="input" value={testNo} onChange={e => setTestNo(e.target.value)} />
          </div>
        </div>

        <div className="input-group" style={{ marginTop: '0.75rem' }}>
          <label className="input-label">Course outcomes (CO)</label>
          {courseId ? (
            loadingCourse ? (
              <Spinner sm />
            ) : outcomes.length === 0 ? (
              <p className="text-xs text-white/40">This course has no outcomes yet - add them in Course Management.</p>
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {outcomes.map(o => (
                  <button
                    key={o.code}
                    type="button"
                    title={o.description || ''}
                    className={selectedCos.includes(o.code) ? 'btn btn-primary btn-sm' : 'btn btn-ghost btn-sm'}
                    onClick={() => toggleIn(setSelectedCos, o.code)}
                    disabled={generating}
                  >
                    {o.code}
                  </button>
                ))}
              </div>
            )
          ) : (
            <input className="input" value={manualCos} onChange={e => setManualCos(e.target.value)} placeholder="CO1, CO2, CO3" />
          )}
        </div>

        <div className="input-group" style={{ marginTop: '0.75rem' }}>
          <label className="input-label">K level (Bloom)</label>
          <div className="flex flex-wrap gap-1.5">
            {K_LEVELS.map(k => (
              <button
                key={k}
                type="button"
                className={kLevels.includes(k) ? 'btn btn-primary btn-sm' : 'btn btn-ghost btn-sm'}
                onClick={() => toggleIn(setKLevels, k)}
                disabled={generating}
              >
                {k}
              </button>
            ))}
          </div>
        </div>

        {headerLabels.filter(l => l !== 'Department' && l !== 'Test No').length > 0 && (
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3" style={{ marginTop: '0.75rem' }}>
            {headerLabels.filter(l => l !== 'Department' && l !== 'Test No').map(label => (
              <div className="input-group" key={label}>
                <label className="input-label">{label}</label>
                <input
                  className="input"
                  value={headerValues[label] || ''}
                  onChange={e => setHeaderValues(cur => ({ ...cur, [label]: e.target.value }))}
                />
              </div>
            ))}
          </div>
        )}
      </div>

      <div>
        <div style={{ fontSize: '0.72rem', color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '0.375rem' }}>
          Sections to generate
        </div>
        <div className="flex flex-wrap gap-1.5">
          {sections.map((s, i) => (
            <button
              key={i}
              type="button"
              className={selectedIndexes.includes(i) ? 'btn btn-primary btn-sm' : 'btn btn-ghost btn-sm'}
              onClick={() => toggleSection(i)}
              disabled={generating}
            >
              {s.name} ({s.question_count})
            </button>
          ))}
        </div>
      </div>

      <p className="text-xs text-white/40">
        Per-section course, unit, topic, CO and K level are set inside each section of the Paper structure above.
      </p>

      <div className="flex justify-end">
        <button className="btn btn-primary" onClick={generate} disabled={generating}>
          {generating ? <Spinner sm /> : 'Generate Paper'}
        </button>
      </div>

      {progress && (
        <div className="card" style={{ padding: '1rem' }}>
          <div className="flex flex-wrap gap-2 mb-2">
            {progress.sections.map(s => {
              const done = sectionProgress[s.index] || 0
              return (
                <span key={s.index} className="badge badge-gray">
                  {s.name}: {done}/{s.count}
                </span>
              )
            })}
          </div>
          {generating && (
            <div className="flex items-center gap-2 text-sm text-white/50">
              <Spinner sm /> Generating…
            </div>
          )}
          {doneStatus && !generating && (
            <div className="flex items-center gap-2 flex-wrap">
              <span className={doneStatus === 'failed' ? 'badge-hard' : doneStatus === 'partial' ? 'badge-medium' : 'badge-easy'}>
                {doneStatus === 'completed' ? '✓ Complete' : doneStatus === 'partial' ? '◐ Partial' : '✕ Failed'}
              </span>
              {resultBatchId && (
                <>
                  <button className="btn btn-primary btn-sm" onClick={() => onEditBatch?.(resultBatchId)}>✎ Preview &amp; edit</button>
                  <ExportButtons token={token} toast={toast} batchId={resultBatchId} />
                </>
              )}
            </div>
          )}
        </div>
      )}

      {skipped.length > 0 && (
        <div className="p-3 rounded-xl text-xs text-white/60 border-l-[3px] border-amber-400" style={{ background: 'rgba(251,191,36,0.06)' }}>
          <div className="font-semibold mb-1">{skipped.length} question{skipped.length === 1 ? '' : 's'} skipped:</div>
          <ul style={{ margin: 0, paddingLeft: '1.1rem' }}>
            {skipped.slice(0, 8).map((r, i) => <li key={i}>{r}</li>)}
            {skipped.length > 8 && <li>…and {skipped.length - 8} more</li>}
          </ul>
        </div>
      )}

      {liveQuestions.length > 0 && (
        <div className="flex flex-col gap-2.5">
          {liveQuestions.map((q, i) => <QuestionPreview key={q.id ?? i} q={q} />)}
          <div ref={bottomRef} />
        </div>
      )}
    </div>
  )
}

// ============================================================
// EXPORT BUTTONS (Word / PDF, with or without answer key) -- works for any
// AI batch, template-generated or not.
// ============================================================

function ExportButtons({ token, toast, batchId, defaultTitle }) {
  const [downloading, setDownloading] = useState(null) // 'pdf' | 'docx' | 'pdf-answers' | 'docx-answers' | null

  const doExport = async (format, answers) => {
    const key = `${format}${answers ? '-answers' : ''}`
    setDownloading(key)
    try {
      const { blob, filename } = await api.exportAiBatchPaper(token, batchId, { format, answers, title: defaultTitle })
      downloadBlob(blob, filename)
    } catch (err) {
      toast(err.message || 'Export failed', 'error')
    } finally {
      setDownloading(null)
    }
  }

  return (
    <div className="flex flex-wrap gap-1.5">
      <button className="btn btn-ghost btn-sm" onClick={() => doExport('docx', false)} disabled={!!downloading}>
        {downloading === 'docx' ? <Spinner sm /> : '⬇ Word'}
      </button>
      <button className="btn btn-ghost btn-sm" onClick={() => doExport('pdf', false)} disabled={!!downloading}>
        {downloading === 'pdf' ? <Spinner sm /> : '⬇ PDF'}
      </button>
      <button className="btn btn-ghost btn-sm" onClick={() => doExport('docx', true)} disabled={!!downloading}>
        {downloading === 'docx-answers' ? <Spinner sm /> : '⬇ Word + Answer Key'}
      </button>
      <button className="btn btn-ghost btn-sm" onClick={() => doExport('pdf', true)} disabled={!!downloading}>
        {downloading === 'pdf-answers' ? <Spinner sm /> : '⬇ PDF + Answer Key'}
      </button>
    </div>
  )
}

// ============================================================
// BATCH HISTORY (papers already generated from this template)
// ============================================================

function BatchHistory({ token, toast, batches, onChanged, onEdit }) {
  const [deletingId, setDeletingId] = useState(null)

  const deleteBatch = async (b) => {
    if (!await appConfirm(`Delete "${b.subject}" (${b.generated_count} questions)? Draft questions in it will be removed. This can't be undone.`)) return
    setDeletingId(b.id)
    try {
      await api.discardAiBatch(token, b.id)
      toast('Paper deleted', 'success')
      onChanged?.()
    } catch (err) {
      toast(err.message || 'Unable to delete paper', 'error')
    } finally {
      setDeletingId(null)
    }
  }

  if (batches.length === 0) {
    return <p className="text-sm text-white/40">No papers generated from this pattern yet.</p>
  }
  return (
    <div className="flex flex-col gap-2">
      {batches.map(b => (
        <div key={b.id} className="card flex items-center justify-between gap-3 flex-wrap" style={{ padding: '0.75rem 1rem' }}>
          <div>
            <div style={{ fontWeight: 600 }}>{b.subject}</div>
            <div style={{ fontSize: '0.78rem', color: 'var(--text3)' }}>
              {b.generated_count}/{b.requested_count} questions · {b.draft_count} draft{b.draft_count === 1 ? '' : 's'}
              {b.approved_count > 0 ? `, ${b.approved_count} approved` : ''} · {new Date(b.created_at).toLocaleString()}
            </div>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <span className={b.status === 'failed' ? 'badge-hard' : b.status === 'completed' ? 'badge-easy' : 'badge-gray'}>{b.status}</span>
            <ExportButtons token={token} toast={toast} batchId={b.id} />
            <button className="btn btn-ghost btn-sm" onClick={() => onEdit?.(b.id)} disabled={b.generated_count === 0}>
              ✎ Preview &amp; edit
            </button>
            <button className="btn btn-danger btn-sm" onClick={() => deleteBatch(b)} disabled={deletingId === b.id}>
              {deletingId === b.id ? <Spinner sm /> : 'Delete'}
            </button>
          </div>
        </div>
      ))}
    </div>
  )
}

// ============================================================
// TEMPLATE DETAIL
// ============================================================

const BUILDER_STEPS = [
  { key: 'upload', title: 'Upload', text: 'Add a model paper or describe the pattern' },
  { key: 'review', title: 'Review structure', text: 'Check sections, marks and question counts' },
  { key: 'generate', title: 'Generate', text: 'Create a brand-new paper in the same pattern' },
  { key: 'download', title: 'Download', text: 'Get a print-ready Word or PDF file' },
]

function BuilderSteps({ template, batchCount }) {
  // 0 upload done -> 1 review -> 2 generate -> 3 download
  const current = batchCount > 0 ? 3 : template?.status === 'ready' ? 2 : 1
  return (
    <ol className="builder-steps" aria-label="Paper builder steps">
      {BUILDER_STEPS.map((s, i) => (
        <li key={s.key} className={`builder-step ${i < current ? 'is-done' : i === current ? 'is-current' : ''}`}>
          <span className="builder-step-dot">{i < current ? '✓' : i + 1}</span>
          <span className="builder-step-text"><strong>{s.title}</strong><small>{s.text}</small></span>
        </li>
      ))}
    </ol>
  )
}

function TemplateDetail({ template, token, toast, exams, batches, onTemplateChanged, onDeleted, onBatchesChanged, onEditBatch }) {
  const [downloadingFile, setDownloadingFile] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const exam = exams.find(e => e.id === template.exam_id)
  const cm = useCourseMapping(template, token, toast)

  const downloadFile = async () => {
    setDownloadingFile(true)
    try {
      const { blob, filename } = await api.downloadPaperTemplateFile(token, template.id)
      downloadBlob(blob, filename)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setDownloadingFile(false)
    }
  }

  const doDelete = async () => {
    if (!await appConfirm(`Delete "${template.name}"? Papers already generated from it are kept.`)) return
    setDeleting(true)
    try {
      await api.deletePaperTemplate(token, template.id)
      toast('Template deleted', 'success')
      onDeleted(template.id)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setDeleting(false)
    }
  }

  const templateBatches = batches.filter(b => b.template_id === template.id)

  return (
    <div className="flex flex-col gap-5">
      <div className="card fade-up flex flex-col gap-3" style={{ padding: '1.25rem' }}>
        <div className="flex items-start justify-between gap-3 flex-wrap">
          <div>
            <h2 className="font-head font-bold text-lg">{template.name}</h2>
            <p className="text-sm text-white/45 mt-1">{exam?.name || 'Exam'}{template.original_filename ? ` · ${template.original_filename}` : ''}</p>
          </div>
          <span className={statusBadgeClass(template.status)}>{STATUS_LABELS[template.status] || template.status}</span>
        </div>
        {template.error_message && (
          <div className="p-3 bg-rose-400/10 border border-rose-400/25 rounded-xl text-sm text-rose-300">{template.error_message}</div>
        )}
        <div className="flex items-center gap-2 flex-wrap">
          {template.original_filename && (
            <button className="btn btn-ghost btn-sm" onClick={downloadFile} disabled={downloadingFile}>
              {downloadingFile ? <Spinner sm /> : '⬇ Original file'}
            </button>
          )}
          <button className="btn btn-danger btn-sm" onClick={doDelete} disabled={deleting}>
            {deleting ? <Spinner sm /> : 'Delete template'}
          </button>
        </div>
      </div>

      <BuilderSteps template={template} batchCount={templateBatches.length} />

      <div className="card" style={{ padding: '1.25rem' }}>
        <h3 className="font-head font-bold text-sm mb-3">Paper structure</h3>
        <StructureEditor template={template} token={token} toast={toast} onSaved={onTemplateChanged} cm={cm} />
      </div>

      {template.status === 'analyzed' && (
        <div className="card" style={{ padding: '1.25rem' }}>
          <h3 className="font-head font-bold text-sm mb-3">Generate a new paper</h3>
          <GeneratePanel template={template} token={token} toast={toast} onGenerated={onBatchesChanged} onEditBatch={onEditBatch} cm={cm} />
        </div>
      )}

      <div className="card" style={{ padding: '1.25rem' }}>
        <h3 className="font-head font-bold text-sm mb-3">Papers generated from this pattern</h3>
        <BatchHistory token={token} toast={toast} batches={templateBatches} onChanged={onBatchesChanged} onEdit={onEditBatch} />
      </div>
    </div>
  )
}

// ============================================================
// MAIN
// ============================================================

export default function AdminPaperBuilder() {
  const { token } = useAuth()
  const toast = useToast()
  const [templates, setTemplates] = useState(null)
  const [loading, setLoading] = useState(true)
  const [exams, setExams] = useState([])
  const [examFilter, setExamFilter] = useState('all')
  const [selectedId, setSelectedId] = useState(null)
  const [showNew, setShowNew] = useState(false)
  const [batches, setBatches] = useState([])
  const [editBatchId, setEditBatchId] = useState(null)

  const loadTemplates = async (selectAfter) => {
    setLoading(true)
    try {
      const list = await api.listPaperTemplates(token)
      setTemplates(list)
      if (selectAfter) setSelectedId(selectAfter)
      else if (list.length && selectedId == null) setSelectedId(list[0].id)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  const loadBatches = async () => {
    try {
      const list = await api.aiBatches(token)
      setBatches((Array.isArray(list) ? list : []).filter(b => b.template_id != null))
    } catch {
      // batch history is a nice-to-have, not worth surfacing an error toast for
    }
  }

  useEffect(() => { if (token) { loadTemplates(); loadBatches() } }, [token])

  // Exam dropdown: GET /admin/exams returns the shared platform catalog
  // plus this organization's own exams (see _exam_visible_to in
  // app/routers/admin.py), so an org admin can build patterns for either.
  useEffect(() => {
    if (!token) return
    api.adminListExams(token)
      .then(list => setExams(Array.isArray(list) ? list : []))
      .catch(err => toast(err.message, 'error'))
  }, [token])

  const visible = useMemo(() => {
    const list = templates || []
    if (examFilter === 'all') return list
    return list.filter(t => String(t.exam_id) === examFilter)
  }, [templates, examFilter])

  useEffect(() => {
    if (!visible.length) return
    if (!visible.some(t => t.id === selectedId)) setSelectedId(visible[0].id)
  }, [visible, selectedId])

  const selected = (templates || []).find(t => t.id === selectedId) || null

  const handleTemplateChanged = (updated) => {
    setTemplates(prev => (prev || []).map(t => (t.id === updated.id ? updated : t)))
  }
  const handleDeleted = (id) => {
    const remaining = (templates || []).filter(t => t.id !== id)
    setTemplates(remaining)
    setSelectedId(remaining.length ? remaining[0].id : null)
  }

  if (loading && !templates) return <Loading />

  if (editBatchId != null) {
    // Full width, outside the normal 2-column layout -- the Canva-style
    // editor needs real estate for the outline + A4 page + properties
    // panel that the 300px template-list column would otherwise squeeze.
    return (
      <div className="flex flex-col gap-4" style={{ maxWidth: 1600, margin: '0 auto' }}>
        <PaperEditor
          key={editBatchId}
          token={token}
          toast={toast}
          batchId={editBatchId}
          onClose={() => { setEditBatchId(null); loadBatches() }}
          exportButtons={<ExportButtons token={token} toast={toast} batchId={editBatchId} />}
        />
      </div>
    )
  }

  return (
    <div className="page-wrap">
      <div className="page-header fade-up">
        <h1 className="page-title">Exam Paper Builder</h1>
        <p className="page-sub">
          Upload a model question paper (or describe its pattern by hand), then generate brand-new papers
          that follow the same structure. Download them as a print-ready Word or PDF file.
        </p>
      </div>

      <div className="fade-up flex flex-wrap items-center justify-between gap-3">
        <div className="flex gap-2 flex-wrap">
          <button type="button" className={`btn btn-sm ${examFilter === 'all' ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setExamFilter('all')}>
            All exams
          </button>
          {exams.map(e => (
            <button key={e.id} type="button" className={`btn btn-sm ${examFilter === String(e.id) ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setExamFilter(String(e.id))}>
              {e.name}
            </button>
          ))}
        </div>
        <button className="btn btn-primary" onClick={() => setShowNew(true)}>+ New Exam Pattern</button>
      </div>

      {visible.length === 0 ? (
        <EmptyState
          icon="📝"
          title={(templates || []).length ? 'No patterns for this exam' : 'No exam patterns yet'}
          sub={(templates || []).length
            ? 'Switch the filter above, or create one here.'
            : 'Upload a model question paper · Gemini will work out its structure so you can generate new papers in the same pattern.'}
          action={<button className="btn btn-primary" onClick={() => setShowNew(true)}>+ New Exam Pattern</button>}
        />
      ) : (
        <div className="grid gap-5 xl:grid-cols-[320px_minmax(0,1fr)]">
          <div className="surface p-3 fade-up-1 flex flex-col gap-2" style={{ alignSelf: 'start', maxHeight: '75vh', overflowY: 'auto' }}>
            <div className="px-2 pt-1 pb-1.5 text-[11px] font-semibold uppercase tracking-wider meta-text border-b border-[var(--border)]">
              Exam Patterns ({visible.length})
            </div>
            {visible.map(t => {
              const active = t.id === selectedId
              const exam = exams.find(e => e.id === t.exam_id)
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setSelectedId(t.id)}
                  className={`w-full text-left px-3.5 py-3 rounded-2xl border transition-all duration-200 ${
                    active
                      ? 'border-[var(--accent)] bg-[var(--accent-dim)] shadow-sm ring-1 ring-[var(--accent)]/35'
                      : 'border-[var(--border2)] bg-[var(--bg3)]/40 hover:border-[var(--accent)]/50 hover:bg-[var(--card2)]'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className={`font-head font-bold text-sm truncate ${active ? 'text-[var(--accent)]' : 'heading-text'}`}>
                      {t.name}
                    </span>
                    <span className={`${statusBadgeClass(t.status)} shrink-0`}>{t.status}</span>
                  </div>
                  <div className="flex items-center gap-1.5 text-xs meta-text mt-1.5">
                    {exam?.name && <span className="font-semibold text-[var(--text2)]">{exam.name}</span>}
                    {exam?.name && <span>·</span>}
                    <span>{t.section_count} section{t.section_count === 1 ? '' : 's'}</span>
                    <span>·</span>
                    <span>{t.question_count} Qs</span>
                  </div>
                </button>
              )
            })}
          </div>

          <div>
            {selected ? (
              <TemplateDetail
                key={selected.id}
                template={selected}
                token={token}
                toast={toast}
                exams={exams}
                batches={batches}
                onTemplateChanged={handleTemplateChanged}
                onDeleted={handleDeleted}
                onBatchesChanged={loadBatches}
                onEditBatch={setEditBatchId}
              />
            ) : (
              <p className="text-sm text-white/40">Pick a pattern on the left.</p>
            )}
          </div>
        </div>
      )}

      {showNew && (
        <NewTemplateModal
          token={token}
          toast={toast}
          exams={exams}
          onClose={() => setShowNew(false)}
          onCreated={(template) => { setShowNew(false); loadTemplates(template.id) }}
        />
      )}
    </div>
  )
}
