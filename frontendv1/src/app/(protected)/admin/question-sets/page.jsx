'use client'

import { useEffect, useMemo, useState, useCallback } from 'react'

import { useAuth } from '../../../../context/AuthContext'
import { useToast } from '../../../../context/ToastContext'

import { Loading, Modal, Spinner, Select } from '../../../../components/Shared'
import QuestionText from '../../../../components/QuestionText'
import TourButton from '../../../../components/tutorial/TourButton'
import { questionSetsTutorialSteps } from '../../../../components/tutorial/questionSetsTutorialSteps'
import { api } from '../../../../api'
import EmojiIcon from '@/components/EmojiIcon'

// ============================================================
// RULE ROW (difficulty + how many questions) -- lives inside a section
// ============================================================

function RuleRow({ rule, available, onChange, onRemove, removable }) {
  const short = available != null && rule.count > available
  return (
    <div
      className="grid grid-cols-1 sm:grid-cols-[1fr_1fr_auto]"
      style={{
        gap: '0.625rem',
        alignItems: 'end',
      }}
    >
      <Select
        label="Difficulty"
        value={rule.difficulty}
        onChange={value => onChange({ ...rule, difficulty: value })}
        options={[
          { value: 'easy', label: 'Easy' },
          { value: 'medium', label: 'Medium' },
          { value: 'hard', label: 'Hard' },
        ]}
      />

      <div className="input-group">
        <label className="input-label">
          How many questions{available != null ? ` (${available} in bank)` : ''}
        </label>
        <input
          className="input"
          type="number"
          min={1}
          value={rule.count}
          onChange={e =>
            onChange({ ...rule, count: Number(e.target.value) || 1 })
          }
          style={short ? { borderColor: 'var(--danger, #f87171)' } : undefined}
        />
      </div>

      <button
        className="btn btn-ghost btn-sm"
        onClick={onRemove}
        disabled={!removable}
        style={{ opacity: removable ? 1 : 0.4 }}
      >
        ✕
      </button>
    </div>
  )
}

// ============================================================
// SECTION CARD (section -> unit -> rules -> how many questions)
// ============================================================

function SectionCard({
  section,
  units,
  bankQuestions,
  bankCategory,
  onChange,
  onRemove,
  removable,
}) {
  const total = section.rules.reduce((sum, r) => sum + (Number(r.count) || 0), 0)

  const availableFor = difficulty => {
    const tag = section.unit_tag.trim()
    if (!tag || !bankCategory) return null
    return bankQuestions.filter(
      q =>
        q.category === bankCategory &&
        q.difficulty === difficulty &&
        (q.tags || []).includes(tag)
    ).length
  }

  const chooseUnit = unitId => {
    const unit = units.find(u => String(u.id) === String(unitId))
    onChange({
      ...section,
      unitId,
      unit_tag: unit ? `unit${unit.unit_no}` : section.unit_tag,
    })
  }

  const updateRule = (i, next) =>
    onChange({ ...section, rules: section.rules.map((r, idx) => (idx === i ? next : r)) })
  const addRule = () =>
    onChange({ ...section, rules: [...section.rules, { difficulty: 'easy', count: 5 }] })
  const removeRule = i =>
    onChange({ ...section, rules: section.rules.filter((_, idx) => idx !== i) })

  return (
    <div className="card" style={{ padding: '0.875rem' }}>
      <div
        className="grid grid-cols-1 sm:grid-cols-[1fr_1fr_auto]"
        style={{ gap: '0.625rem', alignItems: 'end', marginBottom: '0.75rem' }}
      >
        <div className="input-group">
          <label className="input-label">Section name</label>
          <input
            className="input"
            value={section.name}
            onChange={e => onChange({ ...section, name: e.target.value })}
          />
        </div>

        {units.length > 0 ? (
          <Select
            label="Unit (from Course Management)"
            value={section.unitId}
            onChange={chooseUnit}
            options={units.map(u => ({
              value: String(u.id),
              label: `Unit ${u.unit_no}: ${u.title}`,
            }))}
            placeholder="Select unit"
          />
        ) : (
          <div className="input-group">
            <label className="input-label">Unit tag</label>
            <input
              className="input"
              value={section.unit_tag}
              onChange={e => onChange({ ...section, unit_tag: e.target.value })}
              placeholder="unit1"
            />
          </div>
        )}

        <button
          className="btn btn-ghost btn-sm"
          onClick={onRemove}
          disabled={!removable}
          style={{ opacity: removable ? 1 : 0.4 }}
        ><EmojiIcon value="🗑️" /></button>
      </div>

      {units.length > 0 && (
        <div className="input-group" style={{ marginBottom: '0.75rem' }}>
          <label className="input-label">Question tag used to match this unit</label>
          <input
            className="input"
            value={section.unit_tag}
            onChange={e => onChange({ ...section, unit_tag: e.target.value })}
            placeholder="unit1"
          />
        </div>
      )}

      <div
        style={{
          fontSize: '0.72rem',
          color: 'var(--text3)',
          textTransform: 'uppercase',
          letterSpacing: '0.05em',
          marginBottom: '0.5rem',
        }}
      >
        Rules — {total} question{total === 1 ? '' : 's'} per set
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.625rem', marginBottom: '0.625rem' }}>
        {section.rules.map((rule, i) => (
          <RuleRow
            key={i}
            rule={rule}
            available={availableFor(rule.difficulty)}
            onChange={next => updateRule(i, next)}
            onRemove={() => removeRule(i)}
            removable={section.rules.length > 1}
          />
        ))}
      </div>

      <button className="btn btn-ghost btn-sm" onClick={addRule}>
        + Add rule
      </button>
    </div>
  )
}

// ============================================================
// PUBLISH MODAL
// ============================================================

function PublishModal({ set, token, toast, onClose, onPublished }) {
  const [title, setTitle] = useState(`Question Set ${set.set_number}`)
  const [scheduledStart, setScheduledStart] = useState('')
  const [scheduledEnd, setScheduledEnd] = useState('')
  const [saving, setSaving] = useState(false)

  const submit = async () => {
    if (!title.trim()) {
      toast('Title is required', 'error')
      return
    }

    setSaving(true)

    try {
      const quiz = await api.publishQuestionSet(token, set.id, {
        title: title.trim(),
        scheduled_start: scheduledStart
          ? new Date(scheduledStart).toISOString()
          : null,
        scheduled_end: scheduledEnd ? new Date(scheduledEnd).toISOString() : null,
      })

      toast('Question set published as a quiz!', 'success')
      onPublished(set.id, quiz)
    } catch (error) {
      toast(error.message || 'Unable to publish question set', 'error')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal title={`Publish Set ${set.set_number}`} onClose={onClose}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.875rem' }}>
        <div className="input-group">
          <label className="input-label">Quiz title</label>
          <input
            className="input"
            value={title}
            onChange={e => setTitle(e.target.value)}
          />
        </div>

        <div
          className="grid grid-cols-1 sm:grid-cols-2"
          style={{
            gap: '0.75rem',
          }}
        >
          <div className="input-group">
            <label className="input-label">Scheduled start (optional)</label>
            <input
              className="input"
              type="datetime-local"
              value={scheduledStart}
              onChange={e => setScheduledStart(e.target.value)}
            />
          </div>

          <div className="input-group">
            <label className="input-label">Scheduled end (optional)</label>
            <input
              className="input"
              type="datetime-local"
              value={scheduledEnd}
              onChange={e => setScheduledEnd(e.target.value)}
            />
          </div>
        </div>

        <p style={{ fontSize: '0.78rem', color: 'var(--text3)' }}>
          The quiz is created as a draft — duration, passing percentage, and
          audience can be configured afterwards from Quizzes.
        </p>

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
          <button className="btn btn-ghost" onClick={onClose} disabled={saving}>
            Cancel
          </button>
          <button className="btn btn-primary" onClick={submit} disabled={saving}>
            {saving ? <Spinner sm /> : 'Publish'}
          </button>
        </div>
      </div>
    </Modal>
  )
}

// ============================================================
// SET CARD
// ============================================================

function SetCard({ set, questionsById, onPublishClick }) {
  const grouped = useMemo(() => {
    const byRule = {}
    for (const item of set.items) {
      const key = `${item.unit_tag} · ${item.difficulty}`
      if (!byRule[key]) byRule[key] = []
      byRule[key].push(item)
    }
    return byRule
  }, [set.items])

  return (
    <div className="card" style={{ padding: '1.25rem' }}>
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: '0.75rem',
          marginBottom: '0.875rem',
          flexWrap: 'wrap',
        }}
      >
        <h3 style={{ margin: 0, fontFamily: 'var(--font-head)' }}>
          Set {set.set_number}
        </h3>

        <span className="badge badge-gray">{set.items.length} questions</span>

        <div data-tutorial-id="qs-set-actions" style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
          {set.quiz_id ? (
            <span className="badge badge-gray" style={{ color: 'var(--accent2)' }}>
              Published → Quiz #{set.quiz_id}
            </span>
          ) : (
            <button
              className="btn btn-primary btn-sm"
              onClick={() => onPublishClick(set)}
            >
              Publish as Quiz
            </button>
          )}
        </div>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.875rem' }}>
        {Object.entries(grouped).map(([key, items]) => (
          <div key={key}>
            <div
              style={{
                fontSize: '0.72rem',
                color: 'var(--text3)',
                textTransform: 'uppercase',
                letterSpacing: '0.05em',
                marginBottom: '0.375rem',
              }}
            >
              {key}
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
              {items.map(item => {
                const q = questionsById[item.question_id]
                return (
                  <div
                    key={item.question_id}
                    style={{
                      padding: '0.5rem 0.75rem',
                      background: 'var(--bg3)',
                      border: '1px solid var(--border)',
                      borderRadius: 6,
                      fontSize: '0.85rem',
                    }}
                  >
                    {q ? (
                      <QuestionText text={q.text} className="question-list-body" />
                    ) : (
                      <span style={{ color: 'var(--text3)' }}>
                        Question #{item.question_id}
                      </span>
                    )}
                  </div>
                )
              })}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

// ============================================================
// MAIN
// ============================================================

export default function AdminQuestionSets({ onBack }) {
  const { token } = useAuth()
  const toast = useToast()

  const [bankQuestions, setBankQuestions] = useState([])
  const [loadingBank, setLoadingBank] = useState(true)

  const [bankCategory, setBankCategory] = useState('')
  const [numSets, setNumSets] = useState(2)
  const [generating, setGenerating] = useState(false)

  // COURSE -> SECTIONS -> RULES (difficulty + how many questions)
  const makeSection = n => ({
    key: `sec-${Date.now()}-${n}`,
    name: `Section ${n}`,
    unitId: '',
    unit_tag: '',
    rules: [{ difficulty: 'easy', count: 5 }],
  })
  const [courses, setCourses] = useState([])
  const [courseId, setCourseId] = useState('')
  const [courseDetail, setCourseDetail] = useState(null)
  const [sectionsForm, setSectionsForm] = useState(() => [makeSection(1)])

  const [sets, setSets] = useState([])
  const [loadingSets, setLoadingSets] = useState(true)
  const [batches, setBatches] = useState([])
  const [activeBatch, setActiveBatch] = useState('')

  const [publishSet, setPublishSet] = useState(null)

  // LOAD BANK QUESTIONS (for category options + question text lookups)
  const loadBank = useCallback(async () => {
    if (!token) return
    setLoadingBank(true)
    try {
      // The endpoint defaults to 50 rows, which would hide categories/tags
      // beyond the first page -- ask for the whole bank.
      const data = await api.questionBank(token, '?limit=5000')
      const list = Array.isArray(data) ? data : data?.questions || []
      setBankQuestions(list)
    } catch (error) {
      toast(error.message || 'Unable to load question bank', 'error')
    } finally {
      setLoadingBank(false)
    }
  }, [token, toast])

  // LOAD EXISTING SETS
  const loadSets = useCallback(async () => {
    if (!token) return
    setLoadingSets(true)
    try {
      const data = await api.questionSets(token)
      const list = Array.isArray(data) ? data : []
      setSets(list)

      const uniqueBatches = [...new Set(list.map(s => s.batch_id))].sort().reverse()
      setBatches(uniqueBatches)
      setActiveBatch(current => current || uniqueBatches[0] || '')
    } catch (error) {
      toast(error.message || 'Unable to load question sets', 'error')
    } finally {
      setLoadingSets(false)
    }
  }, [token, toast])

  useEffect(() => {
    loadBank()
    loadSets()
  }, [loadBank, loadSets])

  const categories = useMemo(
    () => [...new Set(bankQuestions.map(q => q.category).filter(Boolean))],
    [bankQuestions]
  )

  const questionsById = useMemo(() => {
    const map = {}
    for (const q of bankQuestions) map[q.id] = q
    return map
  }, [bankQuestions])

  useEffect(() => {
    if (!bankCategory && categories.length) setBankCategory(categories[0])
  }, [categories, bankCategory])

  // COURSES (Course Management)
  useEffect(() => {
    if (!token) return
    api
      .adminCourses(token)
      .then(data => setCourses(Array.isArray(data) ? data : []))
      .catch(() => {})
  }, [token])

  useEffect(() => {
    // Units belong to the previously chosen course, so clear the picks.
    setSectionsForm(cur => cur.map(s => ({ ...s, unitId: '' })))
    if (!courseId) {
      setCourseDetail(null)
      return
    }
    let cancelled = false
    api
      .adminCourse(token, courseId)
      .then(data => {
        if (cancelled) return
        setCourseDetail(data)
        // Preselect the bank category that matches the course name/code.
        const match = categories.find(
          c =>
            c.toLowerCase() === (data?.name || '').toLowerCase() ||
            c.toLowerCase() === (data?.code || '').toLowerCase()
        )
        if (match) setBankCategory(match)
      })
      .catch(error => {
        if (cancelled) return
        toast(error.message || 'Unable to load course details', 'error')
        setCourseDetail(null)
      })
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [courseId, token])

  const units = courseDetail?.units || []
  const courseOptions = useMemo(
    () => [
      { value: '', label: '— No course (type unit tags by hand) —' },
      ...courses.map(c => ({
        value: String(c.id),
        label: c.code ? `${c.name} (${c.code})` : c.name,
      })),
    ],
    [courses]
  )

  const questionsPerSet = sectionsForm.reduce(
    (sum, s) => sum + s.rules.reduce((a, r) => a + (Number(r.count) || 0), 0),
    0
  )

  const updateSection = (index, next) => {
    setSectionsForm(current => current.map((s, i) => (i === index ? next : s)))
  }

  const addSection = () => {
    setSectionsForm(current => [...current, makeSection(current.length + 1)])
  }

  const removeSection = index => {
    setSectionsForm(current => current.filter((_, i) => i !== index))
  }

  const generate = async () => {
    if (!bankCategory) {
      toast('Choose a bank category first', 'error')
      return
    }
    if (
      !sectionsForm.length ||
      sectionsForm.some(
        s =>
          !s.unit_tag.trim() ||
          !s.rules.length ||
          s.rules.some(r => !(Number(r.count) >= 1))
      )
    ) {
      toast('Every section needs a unit and every rule a question count of at least 1', 'error')
      return
    }

    // Flatten sections -> rules for the API. Rules that hit the same unit +
    // difficulty (even across sections) are merged into one, since the
    // backend draws each unit/difficulty pool once per rule.
    const merged = new Map()
    for (const section of sectionsForm) {
      for (const rule of section.rules) {
        const unit_tag = section.unit_tag.trim()
        const key = `${unit_tag}|${rule.difficulty}`
        const existing = merged.get(key)
        if (existing) existing.count += Number(rule.count)
        else merged.set(key, { unit_tag, difficulty: rule.difficulty, count: Number(rule.count) })
      }
    }
    const rules = [...merged.values()]

    setGenerating(true)

    try {
      const response = await api.generateQuestionSets(token, {
        bank_category: bankCategory,
        rules,
        num_sets: numSets,
      })

      toast(
        `Generated ${response.sets.length} set${response.sets.length === 1 ? '' : 's'}.`,
        'success'
      )

      await loadSets()
      setActiveBatch(response.batch_id)
    } catch (error) {
      toast(error.message || 'Unable to generate question sets', 'error')
    } finally {
      setGenerating(false)
    }
  }

  const visibleSets = useMemo(
    () => sets.filter(s => !activeBatch || s.batch_id === activeBatch),
    [sets, activeBatch]
  )

  const handlePublished = (setId, quiz) => {
    setSets(current =>
      current.map(s => (s.id === setId ? { ...s, quiz_id: quiz.id } : s))
    )
    setPublishSet(null)
  }

  return (
    <div className="page-wrap">
      {/* HEADER */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: '1rem',
          marginBottom: '1.5rem',
          flexWrap: 'wrap',
        }}
      >
        {onBack && (
          <button className="btn btn-ghost btn-sm" onClick={onBack}>
            ← Back
          </button>
        )}

        <div>
          <h1 className="page-title" style={{ marginBottom: 0 }}>
            Question Sets
          </h1>
          <p className="page-sub" style={{ marginTop: '0.25rem' }}>
            Generate non-overlapping exam sets from the Question Bank, review
            them, and publish as quizzes.
          </p>
        </div>

        <div style={{ marginLeft: 'auto' }}>
          <TourButton steps={questionSetsTutorialSteps} storageKey="cm_question_sets_tour_seen_v1" />
        </div>
      </div>

      {/* GENERATE FORM */}
      <div className="card" data-tutorial-id="qs-generate-form" style={{ padding: '1.25rem', marginBottom: '1.5rem' }}>
        <h3 style={{ marginTop: 0, fontFamily: 'var(--font-head)' }}>
          Generate Sets
        </h3>

        <div style={{ marginBottom: '0.75rem' }}>
          <Select
            label="Course"
            value={courseId}
            onChange={setCourseId}
            options={courseOptions}
          />
        </div>

        <div
          className="grid grid-cols-1 sm:grid-cols-[2fr_1fr]"
          style={{
            gap: '0.75rem',
            marginBottom: '1rem',
          }}
        >
          <Select
            label="Bank category"
            value={bankCategory}
            onChange={setBankCategory}
            options={categories.map(value => ({ value, label: value }))}
          />

          <div className="input-group">
            <label className="input-label">Number of sets</label>
            <input
              className="input"
              type="number"
              min={1}
              max={50}
              value={numSets}
              onChange={e => setNumSets(Number(e.target.value) || 1)}
            />
          </div>
        </div>

        <div
          style={{
            fontSize: '0.72rem',
            color: 'var(--text3)',
            textTransform: 'uppercase',
            letterSpacing: '0.05em',
            marginBottom: '0.5rem',
          }}
        >
          Sections — {questionsPerSet} question{questionsPerSet === 1 ? '' : 's'} per set
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem', marginBottom: '0.875rem' }}>
          {sectionsForm.map((section, index) => (
            <SectionCard
              key={section.key}
              section={section}
              units={units}
              bankQuestions={bankQuestions}
              bankCategory={bankCategory}
              onChange={next => updateSection(index, next)}
              onRemove={() => removeSection(index)}
              removable={sectionsForm.length > 1}
            />
          ))}
        </div>

        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <button className="btn btn-ghost btn-sm" onClick={addSection}>
            + Add section
          </button>

          <button className="btn btn-primary" onClick={generate} disabled={generating || loadingBank}>
            {generating ? <Spinner sm /> : 'Generate Sets'}
          </button>
        </div>
      </div>

      {/* BATCH TABS */}
      {batches.length > 0 && (
        <div data-tutorial-id="qs-batch-tabs" style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', flexWrap: 'wrap' }}>
          {batches.map(b => (
            <button
              key={b}
              className={activeBatch === b ? 'btn btn-primary btn-sm' : 'btn btn-ghost btn-sm'}
              onClick={() => setActiveBatch(b)}
            >
              Batch {b.slice(0, 8)}
            </button>
          ))}
        </div>
      )}

      {/* SETS */}
      <div data-tutorial-id="qs-list">
      {loadingSets || loadingBank ? (
        <Loading />
      ) : visibleSets.length === 0 ? (
        <div className="card" style={{ textAlign: 'center', padding: '4rem 2rem' }}>
          <div style={{ fontSize: '3rem', marginBottom: '1rem' }}><EmojiIcon value="🗂️" /></div>
          <div style={{ fontSize: '1.1rem', color: 'var(--text2)', marginBottom: '0.5rem' }}>
            No question sets yet
          </div>
          <div style={{ fontSize: '0.875rem', color: 'var(--text3)' }}>
            Fill out the form above and generate your first batch.
          </div>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
          {visibleSets.map(set => (
            <SetCard
              key={set.id}
              set={set}
              questionsById={questionsById}
              onPublishClick={setPublishSet}
            />
          ))}
        </div>
      )}
      </div>

      {publishSet && (
        <PublishModal
          set={publishSet}
          token={token}
          toast={toast}
          onClose={() => setPublishSet(null)}
          onPublished={handlePublished}
        />
      )}
    </div>
  )
}
