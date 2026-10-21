import { useEffect, useMemo, useState, useCallback } from 'react'

import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'

import { Loading, Modal, Spinner, Select } from '../../components/Shared'
import QuestionText from '../../components/QuestionText'
import TourButton from '../../components/tutorial/TourButton'
import { questionSetsTutorialSteps } from '../../components/tutorial/questionSetsTutorialSteps'
import { api } from '../../api'

// ============================================================
// RULE ROW (unit_tag / difficulty / count)
// ============================================================

function RuleRow({ rule, onChange, onRemove, removable }) {
  return (
    <div
      className="grid grid-cols-1 sm:grid-cols-[2fr_1fr_1fr_auto]"
      style={{
        gap: '0.625rem',
        alignItems: 'end',
      }}
    >
      <div className="input-group">
        <label className="input-label">Unit tag</label>
        <input
          className="input"
          value={rule.unit_tag}
          onChange={e => onChange({ ...rule, unit_tag: e.target.value })}
          placeholder="unit1"
        />
      </div>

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
        <label className="input-label">Count</label>
        <input
          className="input"
          type="number"
          min={1}
          value={rule.count}
          onChange={e =>
            onChange({ ...rule, count: Number(e.target.value) || 1 })
          }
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
  const [rules, setRules] = useState([
    { unit_tag: '', difficulty: 'easy', count: 5 },
  ])
  const [generating, setGenerating] = useState(false)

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
      const data = await api.questionBank(token)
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

  const updateRule = (index, next) => {
    setRules(current => current.map((r, i) => (i === index ? next : r)))
  }

  const addRule = () => {
    setRules(current => [...current, { unit_tag: '', difficulty: 'easy', count: 5 }])
  }

  const removeRule = index => {
    setRules(current => current.filter((_, i) => i !== index))
  }

  const generate = async () => {
    if (!bankCategory) {
      toast('Choose a bank category first', 'error')
      return
    }
    if (!rules.length || rules.some(r => !r.unit_tag.trim() || r.count < 1)) {
      toast('Every rule needs a unit tag and a count of at least 1', 'error')
      return
    }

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
          Rules (unit / difficulty / how many per set)
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.625rem', marginBottom: '0.875rem' }}>
          {rules.map((rule, index) => (
            <RuleRow
              key={index}
              rule={rule}
              onChange={next => updateRule(index, next)}
              onRemove={() => removeRule(index)}
              removable={rules.length > 1}
            />
          ))}
        </div>

        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <button className="btn btn-ghost btn-sm" onClick={addRule}>
            + Add rule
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
          <div style={{ fontSize: '3rem', marginBottom: '1rem' }}>🗂️</div>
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
