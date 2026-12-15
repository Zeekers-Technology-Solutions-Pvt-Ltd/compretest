'use client'

import { useEffect, useMemo, useState } from 'react'
import { api } from '../../../../api'
import { useAuth } from '../../../../context/AuthContext'
import { useToast } from '../../../../context/ToastContext'
import { Loading, Spinner } from '../../../../components/Shared'
import TourButton from '../../../../components/tutorial/TourButton'
import { courseManagementTutorialSteps } from '../../../../components/tutorial/courseManagementTutorialSteps'
import { appConfirm, appPrompt } from '@/components/AppDialog'
import NativeSelect from '@/components/NativeSelect'

// Course Management — authoring UI for the academic-mapping (OBE)
// structure: Course -> CourseOutcome (CO1, CO2, ...) and Course ->
// SyllabusUnit -> SyllabusTopic (see app/models/course.py). Until this
// page existed, that structure could only be *read* from the frontend
// (to populate the AI Question Generator's / AI Question Chat's Course /
// CO / Unit / Topic dropdowns — see AdminAiQuestions.jsx, AdminAiChat.jsx)
// and had to be seeded/managed directly in the DB. This is the missing
// write side, backed by app/routers/courses.py.
export default function AdminCourses() {
  const { token } = useAuth()
  const toast = useToast()

  const [courses, setCourses] = useState([])
  const [loading, setLoading] = useState(true)
  const [search, setSearch] = useState('')
  const [courseForm, setCourseForm] = useState({ name: '', code: '', description: '' })
  const [creatingCourse, setCreatingCourse] = useState(false)

  const [selectedId, setSelectedId] = useState(null)
  const [detail, setDetail] = useState(null)
  const [detailLoading, setDetailLoading] = useState(false)

  const [outcomeForm, setOutcomeForm] = useState({ code: '', description: '', proficiency_scale: 3 })
  const [addingOutcome, setAddingOutcome] = useState(false)
  const [unitForm, setUnitForm] = useState({ unit_no: '', title: '' })
  const [addingUnit, setAddingUnit] = useState(false)
  const [topicForm, setTopicForm] = useState({})
  const [addingTopicFor, setAddingTopicFor] = useState(null)

  // ── Syllabus Import / Parse ──────────────────────────────
  const [importOpen, setImportOpen] = useState(false)
  const [importText, setImportText] = useState('')
  const [importUseAi, setImportUseAi] = useState(false)
  const [importLoading, setImportLoading] = useState(false)
  const [importUsedAi, setImportUsedAi] = useState(false)
  const [importWarnings, setImportWarnings] = useState([])
  const [importPreview, setImportPreview] = useState(null) // [{unit_no, title, topics:[{title, selected}]}]
  const [importSaving, setImportSaving] = useState(false)
  const [newTopicDraft, setNewTopicDraft] = useState({}) // unitIdx -> string, for the preview's "Add Topic" row

  const loadCourses = async () => {
    setLoading(true)
    try {
      const list = await api.adminCourses(token)
      setCourses(list)
      if (list.length > 0 && !selectedId) {
        setSelectedId(list[0].id)
        loadDetail(list[0].id)
      }
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { loadCourses() }, [token])

  const loadDetail = async (courseId) => {
    setDetailLoading(true)
    try {
      const d = await api.adminCourse(token, courseId)
      setDetail(d)
    } catch (e) {
      toast(e.message, 'error')
      setSelectedId(null)
      setDetail(null)
    } finally {
      setDetailLoading(false)
    }
  }

  const selectCourse = (course) => {
    setSelectedId(course.id)
    loadDetail(course.id)
  }

  const filteredCourses = useMemo(
    () => courses.filter(c => `${c.name} ${c.code || ''}`.toLowerCase().includes(search.toLowerCase())),
    [courses, search]
  )

  // ── Course ──────────────────────────────────────────────
  const createCourse = async () => {
    if (!courseForm.name.trim()) return toast('Course name is required', 'error')
    setCreatingCourse(true)
    try {
      const created = await api.createCourse(token, {
        name: courseForm.name.trim(),
        code: courseForm.code.trim() || null,
        description: courseForm.description.trim() || null,
      })
      setCourseForm({ name: '', code: '', description: '' })
      toast('Course created', 'success')
      await loadCourses()
      setSelectedId(created.id)
      setDetail(created)
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setCreatingCourse(false)
    }
  }

  const renameCourse = async () => {
    if (!detail) return
    const name = await appPrompt('Course name', detail.name)
    if (!name || !name.trim()) return
    try {
      const updated = await api.updateCourse(token, detail.id, { name: name.trim() })
      setDetail(updated)
      loadCourses()
      toast('Course updated', 'success')
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const editCourseCode = async () => {
    if (!detail) return
    const code = await appPrompt('Course code (optional)', detail.code || '')
    if (code === null) return
    try {
      const updated = await api.updateCourse(token, detail.id, { code: code.trim() || null })
      setDetail(updated)
      loadCourses()
      toast('Course updated', 'success')
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const editCourseDescription = async () => {
    if (!detail) return
    const description = await appPrompt('Course description (optional)', detail.description || '')
    if (description === null) return
    try {
      const updated = await api.updateCourse(token, detail.id, { description: description.trim() || null })
      setDetail(updated)
      toast('Course updated', 'success')
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const deleteCourse = async () => {
    if (!detail) return
    if (!await appConfirm(`Delete course "${detail.name}"? This also deletes its outcomes and syllabus (units/topics). Questions already tagged with this course's data keep their labels.`)) return
    try {
      await api.deleteCourse(token, detail.id)
      toast('Course deleted', 'success')
      setSelectedId(null)
      setDetail(null)
      loadCourses()
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  // ── Course Outcomes ─────────────────────────────────────
  const addOutcome = async () => {
    if (!detail) return
    if (!outcomeForm.code.trim()) return toast('Outcome code is required (e.g. CO1)', 'error')
    setAddingOutcome(true)
    try {
      const updated = await api.createCourseOutcome(token, detail.id, {
        code: outcomeForm.code.trim(),
        description: outcomeForm.description.trim() || null,
        proficiency_scale: Number(outcomeForm.proficiency_scale) || 3,
      })
      setDetail(updated)
      setOutcomeForm({ code: '', description: '', proficiency_scale: 3 })
      toast('Outcome added', 'success')
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setAddingOutcome(false)
    }
  }

  const editOutcome = async (outcome) => {
    const code = await appPrompt('Outcome code', outcome.code)
    if (!code || !code.trim()) return
    const description = await appPrompt('Outcome description (optional)', outcome.description || '')
    if (description === null) return
    try {
      const updated = await api.updateCourseOutcome(token, detail.id, outcome.id, {
        code: code.trim(),
        description: description.trim() || null,
      })
      setDetail(updated)
      toast('Outcome updated', 'success')
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const deleteOutcome = async (outcome) => {
    if (!await appConfirm(`Delete outcome "${outcome.code}"?`)) return
    try {
      const updated = await api.deleteCourseOutcome(token, detail.id, outcome.id)
      setDetail(updated)
      toast('Outcome deleted', 'success')
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  // ── Syllabus Units ──────────────────────────────────────
  const addUnit = async () => {
    if (!detail) return
    const unitNo = Number(unitForm.unit_no)
    if (!unitNo || unitNo < 1) return toast('Unit number is required', 'error')
    if (!unitForm.title.trim()) return toast('Unit title is required', 'error')
    setAddingUnit(true)
    try {
      const updated = await api.createSyllabusUnit(token, detail.id, {
        unit_no: unitNo,
        title: unitForm.title.trim(),
      })
      setDetail(updated)
      setUnitForm({ unit_no: '', title: '' })
      toast('Unit added', 'success')
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setAddingUnit(false)
    }
  }

  const editUnit = async (unit) => {
    const title = await appPrompt('Unit title', unit.title)
    if (!title || !title.trim()) return
    try {
      const updated = await api.updateSyllabusUnit(token, detail.id, unit.id, { title: title.trim() })
      setDetail(updated)
      toast('Unit updated', 'success')
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const deleteUnit = async (unit) => {
    if (!await appConfirm(`Delete "${unit.title}"? This also deletes its topics.`)) return
    try {
      const updated = await api.deleteSyllabusUnit(token, detail.id, unit.id)
      setDetail(updated)
      toast('Unit deleted', 'success')
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  // ── Unit ↔ CO mapping ─────────────────────────────────
  // Which Course Outcomes this unit actually covers (syllabus_unit_outcomes
  // junction table -- see app/models/course.py). Purely additive: a course
  // with no mappings set behaves exactly as before everywhere else (the AI
  // Question Generator falls back to showing every CO when a unit has none
  // mapped -- see coOptionsForUnit in AdminAiQuestions.jsx).
  const toggleUnitOutcome = async (unit, outcome) => {
    const currentIds = detail.outcomes
      .filter(o => (unit.co_codes || []).includes(o.code))
      .map(o => o.id)
    const nextIds = currentIds.includes(outcome.id)
      ? currentIds.filter(id => id !== outcome.id)
      : [...currentIds, outcome.id]
    try {
      const updated = await api.updateSyllabusUnit(token, detail.id, unit.id, { co_ids: nextIds })
      setDetail(updated)
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  // ── Syllabus Topics ─────────────────────────────────────
  // Accepts one topic OR several, dash-separated (e.g. "Arrays - Linked
  // Lists - Stacks") -- each one is created as its own SyllabusTopic in
  // turn rather than the whole string becoming a single topic's title.
  // Sequential (not Promise.all) so a failure partway through still keeps
  // whatever succeeded before it (reflected in `detail`) instead of
  // losing the whole batch.
  const addTopic = async (unitId) => {
    const titles = (topicForm[unitId] || '')
      .split('-')
      .map(t => t.trim())
      .filter(Boolean)
    if (titles.length === 0) return toast('Topic title is required', 'error')
    setAddingTopicFor(unitId)
    let updated = detail
    let added = 0
    try {
      for (const title of titles) {
        updated = await api.createSyllabusTopic(token, updated.id, unitId, { title })
        setDetail(updated)
        added += 1
      }
      setTopicForm(prev => ({ ...prev, [unitId]: '' }))
      toast(added === 1 ? 'Topic added' : `${added} topics added`, 'success')
    } catch (e) {
      toast(added > 0 ? `Added ${added} of ${titles.length} topics · ${e.message}` : e.message, 'error')
    } finally {
      setAddingTopicFor(null)
    }
  }

  const editTopic = async (unit, topic) => {
    const title = await appPrompt('Topic title', topic.title)
    if (!title || !title.trim()) return
    try {
      const updated = await api.updateSyllabusTopic(token, detail.id, unit.id, topic.id, { title: title.trim() })
      setDetail(updated)
      toast('Topic updated', 'success')
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const deleteTopic = async (unit, topic) => {
    if (!await appConfirm(`Delete topic "${topic.title}"?`)) return
    try {
      const updated = await api.deleteSyllabusTopic(token, detail.id, unit.id, topic.id)
      setDetail(updated)
      toast('Topic deleted', 'success')
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  // ── Syllabus Import / Parse ─────────────────────────────
  // Full flow: paste syllabus text -> POST .../syllabus/parse (preview
  // only, nothing saved) -> admin edits the preview in-place (unit/topic
  // titles, checkboxes, add/remove/move topics, reorder) -> POST
  // .../syllabus/save persists only the checked topics. Does not touch
  // the manual Add Unit / Add Topic flow above.
  const openImport = () => {
    setImportText('')
    setImportUseAi(false)
    setImportUsedAi(false)
    setImportWarnings([])
    setImportPreview(null)
    setNewTopicDraft({})
    setImportOpen(true)
  }

  const closeImport = () => {
    if (importLoading || importSaving) return
    setImportOpen(false)
  }

  const runParseSyllabus = async () => {
    if (!detail) return
    if (!importText.trim()) return toast('Paste the syllabus text first', 'error')
    setImportLoading(true)
    try {
      const res = await api.parseSyllabus(token, detail.id, importText, importUseAi)
      setImportPreview(
        res.units.map(u => ({
          unit_no: u.unit_no,
          title: u.title,
          topics: u.topics.map(t => ({ title: t, selected: true })),
        }))
      )
      setImportWarnings(res.warnings || [])
      setImportUsedAi(!!res.used_ai)
      setNewTopicDraft({})
      if (res.used_ai !== importUseAi && importUseAi) {
        toast('AI parsing was unavailable. Showing deterministic parsing instead', 'error')
      } else {
        toast('Syllabus parsed. Review the preview below', 'success')
      }
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setImportLoading(false)
    }
  }

  const updatePreviewUnitTitle = (unitIdx, title) => {
    setImportPreview(prev => prev.map((u, i) => (i === unitIdx ? { ...u, title } : u)))
  }

  const toggleTopicSelected = (unitIdx, topicIdx) => {
    setImportPreview(prev => prev.map((u, i) => (
      i !== unitIdx ? u : {
        ...u,
        topics: u.topics.map((t, j) => (j === topicIdx ? { ...t, selected: !t.selected } : t)),
      }
    )))
  }

  const updatePreviewTopicTitle = (unitIdx, topicIdx, title) => {
    setImportPreview(prev => prev.map((u, i) => (
      i !== unitIdx ? u : {
        ...u,
        topics: u.topics.map((t, j) => (j === topicIdx ? { ...t, title } : t)),
      }
    )))
  }

  const removePreviewTopic = (unitIdx, topicIdx) => {
    setImportPreview(prev => prev.map((u, i) => (
      i !== unitIdx ? u : { ...u, topics: u.topics.filter((_, j) => j !== topicIdx) }
    )))
  }

  const addPreviewTopic = (unitIdx) => {
    const title = (newTopicDraft[unitIdx] || '').trim()
    if (!title) return
    setImportPreview(prev => prev.map((u, i) => (
      i !== unitIdx ? u : { ...u, topics: [...u.topics, { title, selected: true }] }
    )))
    setNewTopicDraft(prev => ({ ...prev, [unitIdx]: '' }))
  }

  const reorderPreviewTopic = (unitIdx, topicIdx, direction) => {
    setImportPreview(prev => prev.map((u, i) => {
      if (i !== unitIdx) return u
      const topics = [...u.topics]
      const target = topicIdx + direction
      if (target < 0 || target >= topics.length) return u
      ;[topics[topicIdx], topics[target]] = [topics[target], topics[topicIdx]]
      return { ...u, topics }
    }))
  }

  const moveTopicToUnit = (fromUnitIdx, topicIdx, toUnitIdx) => {
    if (fromUnitIdx === toUnitIdx) return
    setImportPreview(prev => {
      const topic = prev[fromUnitIdx].topics[topicIdx]
      if (!topic) return prev
      return prev.map((u, i) => {
        if (i === fromUnitIdx) return { ...u, topics: u.topics.filter((_, j) => j !== topicIdx) }
        if (i === toUnitIdx) return { ...u, topics: [...u.topics, topic] }
        return u
      })
    })
  }

  const saveImportedSyllabus = async () => {
    if (!detail || !importPreview) return
    const units = importPreview
      .map(u => ({
        unit_no: u.unit_no,
        title: u.title.trim(),
        topics: u.topics.filter(t => t.selected && t.title.trim()).map(t => t.title.trim()),
      }))
      .filter(u => u.title)
    if (units.length === 0) return toast('Nothing to save. Check at least one topic', 'error')
    setImportSaving(true)
    try {
      const updated = await api.saveSyllabus(token, detail.id, units)
      setDetail(updated)
      toast('Syllabus saved', 'success')
      setImportOpen(false)
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setImportSaving(false)
    }
  }

  return (
    <div className="page-wrap">
      <div className="page-header fade-up flex justify-between items-start gap-3">
        <div>
          <h1 className="page-title">Course Management</h1>
          <p className="page-sub">Create courses, define Course Outcomes, and build out syllabus units/topics for academic mapping (used by the AI Question Generator &amp; AI Question Chat)</p>
        </div>
        <TourButton steps={courseManagementTutorialSteps} storageKey="cm_course_mgmt_tour_seen_v1" />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-[340px_1fr] gap-5">
        {/* Left: create + list */}
        <div className="card h-fit" data-tutorial-id="course-mgmt-create-panel">
          <h2 className="font-head font-bold text-lg mb-4">Create Course</h2>
          <div className="grid gap-3">
            <input className="input" placeholder="Course name" value={courseForm.name} onChange={e => setCourseForm(prev => ({ ...prev, name: e.target.value }))} />
            <input className="input" placeholder="Course code (optional)" value={courseForm.code} onChange={e => setCourseForm(prev => ({ ...prev, code: e.target.value }))} />
            <textarea className="input" rows={3} placeholder="Description (optional)" value={courseForm.description} onChange={e => setCourseForm(prev => ({ ...prev, description: e.target.value }))} />
            <button className="btn btn-primary" onClick={createCourse} disabled={creatingCourse}>
              {creatingCourse ? <Spinner sm /> : 'Create Course'}
            </button>
          </div>
          <hr className="my-4 border-0 border-t border-[var(--border2)]" />
          <input className="input mb-3" data-tutorial-id="course-mgmt-search" placeholder="Search courses" value={search} onChange={e => setSearch(e.target.value)} />
          <div data-tutorial-id="course-mgmt-list">
            {loading ? <Loading /> : filteredCourses.length === 0 ? (
              <div className="text-sm meta-text text-center py-6">No courses yet. Create one above.</div>
            ) : (
              <div className="grid gap-2">
                {filteredCourses.map(course => {
                  const active = selectedId === course.id
                  return (
                    <button
                      key={course.id}
                      type="button"
                      onClick={() => selectCourse(course)}
                      className={`w-full text-left px-3.5 py-3 rounded-2xl text-sm font-medium transition-all duration-200 border ${
                        active
                          ? 'border-[var(--accent)] bg-[var(--accent-dim)] text-[var(--text)] shadow-sm ring-1 ring-[var(--accent)]/40'
                          : 'border-[var(--border2)] bg-[var(--bg3)]/40 text-[var(--text2)] hover:border-[var(--accent)]/50 hover:bg-[var(--card2)] hover:text-[var(--text)]'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold">{course.name}</span>
                        {active && <span className="w-2 h-2 rounded-full bg-[var(--accent)] shrink-0" />}
                      </div>
                      {course.code && <div className="text-xs meta-text mt-0.5">{course.code}</div>}
                    </button>
                  )
                })}
              </div>
            )}
          </div>
        </div>

        {/* Right: course detail */}
        <div className="grid gap-4">
          {!selectedId ? (
            <div className="glass-panel p-10 text-center text-white/45">Select a course on the left, or create one to get started.</div>
          ) : detailLoading || !detail ? (
            <Loading />
          ) : (
            <>
              <div className="card">
                <div className="flex flex-wrap justify-between items-start gap-3 mb-2">
                  <div className="min-w-0">
                    <h3 className="font-head text-xl font-bold">{detail.name}</h3>
                    {detail.code && <div className="text-sm text-white/45 mt-0.5">{detail.code}</div>}
                  </div>
                  <div className="flex gap-2 flex-wrap shrink-0" data-tutorial-id="course-mgmt-detail-actions">
                    <button className="btn btn-ghost btn-sm" onClick={renameCourse}>Rename</button>
                    <button className="btn btn-ghost btn-sm" onClick={editCourseCode}>Edit Code</button>
                    <button className="btn btn-danger btn-sm" onClick={deleteCourse}>Delete</button>
                  </div>
                </div>
                <div className="text-sm text-white/50 mt-2">
                  {detail.description || 'No description'}
                  <button className="btn btn-ghost btn-sm ml-2" onClick={editCourseDescription}>Edit</button>
                </div>
              </div>

              {/* Course Outcomes */}
              <div className="card" data-tutorial-id="course-mgmt-outcomes">
                <h3 className="font-head font-bold text-lg mb-4">Course Outcomes</h3>
                <div className="grid grid-cols-1 md:grid-cols-[140px_1fr_100px_auto] gap-2 mb-4">
                  <input className="input" placeholder="Code (CO1)" value={outcomeForm.code} onChange={e => setOutcomeForm(prev => ({ ...prev, code: e.target.value }))} />
                  <input className="input" placeholder="Description" value={outcomeForm.description} onChange={e => setOutcomeForm(prev => ({ ...prev, description: e.target.value }))} />
                  <input className="input" type="number" min="1" placeholder="Scale" value={outcomeForm.proficiency_scale} onChange={e => setOutcomeForm(prev => ({ ...prev, proficiency_scale: e.target.value }))} />
                  <button className="btn btn-primary" onClick={addOutcome} disabled={addingOutcome}>
                    {addingOutcome ? <Spinner sm /> : 'Add'}
                  </button>
                </div>
                {detail.outcomes.length === 0 ? (
                  <div className="text-sm text-white/40">No outcomes yet.</div>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {detail.outcomes.map(outcome => (
                      <span key={outcome.id} className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1.5 text-sm">
                        <span className="font-semibold">{outcome.code}</span>
                        {outcome.description && <span className="text-white/45 truncate max-w-[220px]">{outcome.description}</span>}
                        <button className="text-white/35 hover:text-white/80" onClick={() => editOutcome(outcome)}>✎</button>
                        <button className="text-white/35 hover:text-rose-300" onClick={() => deleteOutcome(outcome)}>×</button>
                      </span>
                    ))}
                  </div>
                )}
              </div>

              {/* Syllabus Units + Topics */}
              <div className="card">
                <div className="flex justify-between items-center mb-4">
                  <h3 className="font-head font-bold text-lg">Syllabus</h3>
                  <button className="btn btn-ghost btn-sm" data-tutorial-id="course-mgmt-syllabus-import" onClick={openImport}>Import / Parse Syllabus</button>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-[100px_1fr_auto] gap-2 mb-5" data-tutorial-id="course-mgmt-add-unit">
                  <input className="input" type="number" min="1" placeholder="Unit #" value={unitForm.unit_no} onChange={e => setUnitForm(prev => ({ ...prev, unit_no: e.target.value }))} />
                  <input className="input" placeholder="Unit title" value={unitForm.title} onChange={e => setUnitForm(prev => ({ ...prev, title: e.target.value }))} />
                  <button className="btn btn-primary" onClick={addUnit} disabled={addingUnit}>
                    {addingUnit ? <Spinner sm /> : 'Add Unit'}
                  </button>
                </div>

                {detail.units.length === 0 ? (
                  <div className="text-sm text-white/40">No syllabus units yet.</div>
                ) : (
                  <div className="grid gap-4">
                    {detail.units.map(unit => (
                      <div key={unit.id} className="rounded-2xl border border-white/10 bg-white/[0.03] p-4">
                        <div className="flex flex-wrap justify-between items-start gap-3 mb-3">
                          <div className="font-semibold min-w-0">
                            <span className="text-white/40 mr-2">Unit {unit.unit_no}</span>
                            {unit.title}
                          </div>
                          <div className="flex gap-2 flex-wrap shrink-0">
                            <button className="btn btn-ghost btn-sm" onClick={() => editUnit(unit)}>Edit</button>
                            <button className="btn btn-danger btn-sm" onClick={() => deleteUnit(unit)}>Delete</button>
                          </div>
                        </div>

                        <div className="flex flex-wrap items-center gap-1.5 mb-3">
                          <span className="text-xs text-white/35 mr-1">Maps to:</span>
                          {detail.outcomes.length === 0 ? (
                            <span className="text-xs text-white/30">No Course Outcomes defined yet</span>
                          ) : detail.outcomes.map(outcome => {
                            const active = (unit.co_codes || []).includes(outcome.code)
                            return (
                              <button
                                key={outcome.id}
                                type="button"
                                title={outcome.description || outcome.code}
                                onClick={() => toggleUnitOutcome(unit, outcome)}
                                className={`text-xs px-2.5 py-1 rounded-full border transition-colors ${
                                  active
                                    ? 'bg-emerald-400/15 border-emerald-400/40 text-emerald-200'
                                    : 'border-white/10 text-white/40 hover:text-white/70'
                                }`}
                              >
                                {outcome.code}
                              </button>
                            )
                          })}
                        </div>

                        <div className="flex flex-wrap gap-2 mb-3">
                          {unit.topics.length === 0 ? (
                            <span className="text-sm text-white/35">No topics yet.</span>
                          ) : unit.topics.map(topic => (
                            <span key={topic.id} className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1.5 text-sm">
                              <span>{topic.title}</span>
                              <button className="text-white/35 hover:text-white/80" onClick={() => editTopic(unit, topic)}>✎</button>
                              <button className="text-white/35 hover:text-rose-300" onClick={() => deleteTopic(unit, topic)}>×</button>
                            </span>
                          ))}
                        </div>

                        <div className="flex gap-2">
                          <input
                            className="input flex-1"
                            placeholder="New topic title (or dash-separated: Arrays - Stacks - Queues)"
                            value={topicForm[unit.id] || ''}
                            onChange={e => setTopicForm(prev => ({ ...prev, [unit.id]: e.target.value }))}
                            onKeyDown={e => { if (e.key === 'Enter') addTopic(unit.id) }}
                          />
                          <button className="btn btn-ghost btn-sm" onClick={() => addTopic(unit.id)} disabled={addingTopicFor === unit.id}>
                            {addingTopicFor === unit.id ? <Spinner sm /> : 'Add Topic'}
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </div>

      {importOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={closeImport}>
          <div
            className="glass-panel w-full max-w-4xl max-h-[90vh] overflow-y-auto p-6"
            onClick={e => e.stopPropagation()}
          >
            <div className="flex justify-between items-start gap-3 mb-4">
              <div>
                <h3 className="font-head text-xl font-bold">Import / Parse Syllabus</h3>
                <p className="text-sm text-white/45 mt-1">Paste the full syllabus text below. This detects units and semantically extracts topics. Nothing is saved until you review the preview and click Save Syllabus.</p>
              </div>
              <button className="btn btn-ghost btn-sm" onClick={closeImport} disabled={importLoading || importSaving}>Close</button>
            </div>

            {!importPreview ? (
              <div className="grid gap-3">
                <textarea
                  className="input"
                  rows={14}
                  placeholder="Paste the entire syllabus text here (unit headings + topic descriptions)..."
                  value={importText}
                  onChange={e => setImportText(e.target.value)}
                />
                <label className="flex items-center gap-2 text-sm text-white/60">
                  <input type="checkbox" checked={importUseAi} onChange={e => setImportUseAi(e.target.checked)} />
                  Use AI-assisted parsing (Gemini) to refine topic extraction
                </label>
                <button className="btn btn-primary" onClick={runParseSyllabus} disabled={importLoading}>
                  {importLoading ? <Spinner sm /> : 'Parse Syllabus'}
                </button>
              </div>
            ) : (
              <div className="grid gap-4">
                <div className="flex justify-between items-center flex-wrap gap-2">
                  <div className="text-sm text-white/50">
                    {importPreview.length} unit{importPreview.length === 1 ? '' : 's'} detected
                    {importUsedAi && <span className="ml-2 text-emerald-300">· AI-refined</span>}
                  </div>
                  <div className="flex gap-2">
                    <button className="btn btn-ghost btn-sm" onClick={runParseSyllabus} disabled={importLoading}>
                      {importLoading ? <Spinner sm /> : 'Regenerate'}
                    </button>
                    <button className="btn btn-ghost btn-sm" onClick={() => setImportPreview(null)} disabled={importLoading}>Edit Text</button>
                  </div>
                </div>

                {importWarnings.length > 0 && (
                  <div className="syllabus-warnings">
                    <div className="font-semibold mb-1">Warnings</div>
                    <ul className="list-disc list-inside space-y-0.5">
                      {importWarnings.map((w, i) => <li key={i}>{w}</li>)}
                    </ul>
                  </div>
                )}

                <div className="grid gap-4">
                  {importPreview.map((unit, unitIdx) => (
                    <div key={unitIdx} className="rounded-2xl border border-white/10 bg-white/[0.03] p-4">
                      <div className="flex items-center gap-2 mb-3">
                        <span className="text-white/40 text-sm shrink-0">Unit {unit.unit_no}</span>
                        <input
                          className="input flex-1"
                          value={unit.title}
                          onChange={e => updatePreviewUnitTitle(unitIdx, e.target.value)}
                        />
                      </div>

                      <div className="grid gap-1.5">
                        {unit.topics.length === 0 ? (
                          <div className="text-sm text-white/35">No topics detected for this unit.</div>
                        ) : unit.topics.map((topic, topicIdx) => (
                          <div key={topicIdx} className="flex flex-wrap items-center gap-2">
                            <input
                              type="checkbox"
                              checked={topic.selected}
                              onChange={() => toggleTopicSelected(unitIdx, topicIdx)}
                            />
                            <input
                              className="input flex-1 min-w-[140px] py-1.5"
                              value={topic.title}
                              onChange={e => updatePreviewTopicTitle(unitIdx, topicIdx, e.target.value)}
                            />
                            <div className="flex items-center gap-2 shrink-0">
                              <button className="text-white/35 hover:text-white/80" title="Move up" onClick={() => reorderPreviewTopic(unitIdx, topicIdx, -1)}>↑</button>
                              <button className="text-white/35 hover:text-white/80" title="Move down" onClick={() => reorderPreviewTopic(unitIdx, topicIdx, 1)}>↓</button>
                              {importPreview.length > 1 && (
                                <NativeSelect
                                  className="input py-1.5 text-xs w-auto"
                                  value={unitIdx}
                                  onChange={e => moveTopicToUnit(unitIdx, topicIdx, Number(e.target.value))}
                                  title="Move to unit"
                                >
                                  {importPreview.map((u2, i2) => (
                                    <option key={i2} value={i2}>Unit {u2.unit_no}</option>
                                  ))}
                                </NativeSelect>
                              )}
                              <button className="text-white/35 hover:text-rose-300" onClick={() => removePreviewTopic(unitIdx, topicIdx)}>×</button>
                            </div>
                          </div>
                        ))}
                      </div>

                      <div className="flex gap-2 mt-3">
                        <input
                          className="input flex-1"
                          placeholder="Add topic"
                          value={newTopicDraft[unitIdx] || ''}
                          onChange={e => setNewTopicDraft(prev => ({ ...prev, [unitIdx]: e.target.value }))}
                          onKeyDown={e => { if (e.key === 'Enter') addPreviewTopic(unitIdx) }}
                        />
                        <button className="btn btn-ghost btn-sm" onClick={() => addPreviewTopic(unitIdx)}>Add Topic</button>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="flex justify-end gap-2">
                  <button className="btn btn-ghost" onClick={closeImport} disabled={importSaving}>Cancel</button>
                  <button className="btn btn-primary" onClick={saveImportedSyllabus} disabled={importSaving}>
                    {importSaving ? <Spinner sm /> : 'Save Syllabus'}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
