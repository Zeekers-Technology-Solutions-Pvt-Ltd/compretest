'use client'

import { useEffect, useState, useRef } from 'react'
import { createPortal } from 'react-dom'
import * as XLSX from 'xlsx'
import { downloadCsvAsXlsx } from '../../../../utils/csvToXlsx'
import { getSubjects, addSubject } from '../../../../utils/subjects'
import { api } from '../../../../api'
import { useAuth } from '../../../../context/AuthContext'
import { useToast } from '../../../../context/ToastContext'
import { Loading, DiffBadge, Modal, Spinner, CopyButton, Select } from '../../../../components/Shared'
import QuestionEditor, { questionTypeLabel } from '../../../../components/QuestionEditor'
import QuestionBankPicker from '../../../../components/QuestionBankPicker'
import QuestionText, { MathText } from '../../../../components/QuestionText'
import { usePlatformScope } from '../../../../components/PlatformScope'
import TourButton from '../../../../components/tutorial/TourButton'
import { manageQuizzesListTutorialSteps, manageQuizzesDetailTutorialSteps } from '../../../../components/tutorial/manageQuizzesTutorialSteps'
import EmojiIcon from '@/components/EmojiIcon'

// Falls back to the current origin when NEXT_PUBLIC_APP_URL isn't set.
const FRONTEND_BASE = (process.env.NEXT_PUBLIC_APP_URL || (typeof window !== 'undefined' ? window.location.origin : '')).replace(/\/*$/, '/')

const DIFFS = ['easy', 'medium', 'hard']
const KEYS = ['A', 'B', 'C', 'D']
const QUIZ_TYPES = ['scheduled', 'live']
// Quiz.paper_type values the public exam catalog filters on -- see
// app/routers/exams.py's /exams/{slug}/quizzes. Only meaningful on a
// quiz whose audience is 'public_catalog'.
const PAPER_TYPES = [
  { value: 'full_mock', label: 'Full mock test' },
  { value: 'subject_wise', label: 'Subject-wise test' },
  { value: 'previous_year', label: 'Previous year paper' },
  { value: 'predicted', label: 'Predicted paper' },
  { value: 'ai_generated', label: 'AI generated' },
]
// Draft quizzes are never shown/available to students, regardless of
// group assignment or scheduled_start/scheduled_end (see
// effective_quiz_status() in app/services/quiz_lifecycle.py). Ready is
// the normal "visible, gated only by schedule/group" state; Archived/Ended
// are set automatically by the backend and aren't picked here.
const QUIZ_STATUSES = ['draft', 'ready']
const emptyQuiz = {
  title: '',
  description: '',
  subject: 'Python',
  topic: '',
  difficulty: 'medium',
  quiz_type: 'scheduled',
  status: 'ready',
  audience: 'all',

  // Public exam-catalog tagging (Super Admin only -- see app/models/exam.py
  // and the /exams/* pages). Only sent when audience === 'public_catalog';
  // left blank for an ordinary org quiz.
  exam_id: '',
  exam_subject_id: '',
  paper_type: '',
  year: '',
  scheduled_start: '',
  scheduled_end: '',
  randomize_questions: false,
  randomize_answers: false,
  random_question_count: '',
  random_question_categories: '',
  allow_navigation: true,
  allow_bookmarking: true,
  allow_question_review: true,
  show_results: true,
  show_answers: false,
  send_result_email: false,
  before_you_begin_notes: '',
  duration_minutes: '',
  passing_percentage: 0,
  max_attempts: 1,
  allow_retakes: false,
  proctoring_mode: 'easy',
  proctoring_camera: false,
  proctoring_fullscreen: false,
  proctoring_tab_switch_detect: true,
  proctoring_tab_switch_limit: 0,
  proctoring_multi_monitor: false,
  proctoring_multi_face: false,
  proctoring_object_detection: false,
  proctoring_face_identity: false,
  proctoring_warn_threshold: 40,
  proctoring_auto_submit_threshold: 70,

  // Device availability -- which device categories may take this quiz at
  // all (checked client-side on the "Ready to start?" screen, before any
  // proctoring permission prompt -- see QuizPermissions.jsx). All three
  // default to allowed so an admin who never touches this section behaves
  // exactly like before this feature existed.
  device_desktop: true,
  device_tablet: true,
  device_mobile: true,
}

// Presets mirrored from app/services/proctoring_config.py's PRESETS so the
// "Easy"/"Strict" cards in the form can preview what they'll apply without
// a round trip -- "Manual" is the only mode where these fields are actually
// editable/sent as-is; for Easy/Strict the backend ignores the manual
// sub-fields entirely and always applies its own preset.
const PROCTORING_PRESETS = {
  easy: {
    camera: false, fullscreen: false, tab_switch_detect: true, tab_switch_limit: 0,
    multi_monitor: false, multi_face: false, object_detection: false, face_identity: false,
    warn_threshold: 60, auto_submit_threshold: 90,
  },
  strict: {
    camera: true, fullscreen: true, tab_switch_detect: true, tab_switch_limit: 2,
    multi_monitor: true, multi_face: true, object_detection: true, face_identity: true,
    warn_threshold: 30, auto_submit_threshold: 60,
  },
}

// ── Attempts modal ───────────────────────────────────────────────────────────
function AttemptsModal({ quizId, quizTitle, token, onClose }) {
  const [attempts, setAttempts] = useState([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.quizAttempts(token, quizId).then(setAttempts).catch(() => setAttempts([])).finally(() => setLoading(false))
  }, [quizId])

  return (
    <Modal title={`Attempts — ${quizTitle}`} onClose={onClose}>
      {loading ? <Loading /> : attempts.length === 0
        ? <div style={{ textAlign: 'center', padding: '2rem', color: 'var(--text3)' }}>No attempts yet.</div>
        : <div className="table-wrap">
          <table>
            <thead><tr><th>User</th><th>Score</th><th>%</th><th>Submitted</th></tr></thead>
            <tbody>
              {attempts.map(a => {
                const pct = a.total ? Math.round((a.score / a.total) * 100) : null
                const color = pct == null ? 'var(--text3)' : pct >= 80 ? 'var(--accent)' : pct >= 60 ? 'var(--blue)' : pct >= 40 ? 'var(--yellow)' : 'var(--red)'
                return (
                  <tr key={a.id}>
                    <td style={{ color: 'var(--text)', fontWeight: 500 }}>{a.user?.username || a.guest_name || '—'}{!a.user && a.guest_name ? <span style={{ marginLeft: 6, fontSize: '0.68rem', color: 'var(--text3)' }}>guest</span> : null}</td>
                    <td>{a.submitted_at ? `${a.score}/${a.total}` : <span style={{ color: 'var(--accent)', fontSize: '0.75rem' }}>In progress</span>}</td>
                    <td>{pct != null && a.submitted_at ? <span style={{ fontFamily: 'var(--font-head)', fontWeight: 700, color }}>{pct}%</span> : '—'}</td>
                    <td>{a.submitted_at ? new Date(a.submitted_at).toLocaleString() : '—'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      }
    </Modal>
  )
}

// ── Question editor modal ────────────────────────────────────────────────────
// Thin wrapper around the shared, extensible QuestionEditor (see
// src/components/QuestionEditor.jsx) — handles all 6 question types.
function QuestionModal({ quizId, editQ, token, toast, onClose, onSaved, categories }) {
  const submit = async (payload) => {
    if (editQ) await api.updateQuestion(token, editQ.id, payload)
    else await api.addQuestion(token, quizId, payload)
    toast(editQ ? 'Question updated!' : 'Question added!', 'success')
    onSaved()
  }

  return (
    <Modal title={editQ ? 'Edit Question' : 'Add Question'} onClose={onClose} size="wide">
      <QuestionEditor
        initial={editQ}
        onSubmit={submit}
        onCancel={onClose}
        toast={toast}
        categories={categories}
      />
    </Modal>
  )
}

// ── Question card body — renders each question type appropriately ──────────
function QuestionSummary({ q }) {
  const type = q.question_type || 'multiple_choice'

  if (type === 'multiple_choice' || type === 'true_false') {
    return (
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.375rem' }}>
        {q.options.map((opt, j) => (
          <div key={j} style={{
            display: 'flex', alignItems: 'center', gap: '0.5rem',
            padding: '0.375rem 0.625rem',
            background: q.correct_option === j ? 'rgba(52,211,153,0.1)' : 'var(--bg3)',
            border: `1px solid ${q.correct_option === j ? 'rgba(52,211,153,0.3)' : 'var(--border)'}`,
            borderRadius: 6, fontSize: '0.8rem',
          }}>
            <span style={{
              width: 20, height: 20, borderRadius: 4, flexShrink: 0,
              background: q.correct_option === j ? 'var(--accent2)' : 'var(--card2)',
              color: q.correct_option === j ? '#0a0a0f' : 'var(--text3)',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              fontSize: '0.65rem', fontWeight: 700, fontFamily: 'var(--font-head)',
            }}>{KEYS[j] || j + 1}</span>
            <span style={{ color: q.correct_option === j ? 'var(--accent2)' : 'var(--text2)', flex: 1, minWidth: 0, lineHeight: 1.7, overflowWrap: 'anywhere' }}><MathText text={opt} /></span>
            {q.option_images?.[j] && <img src={q.option_images[j]} alt={`Option ${KEYS[j]}`} style={{ width: 40, height: 40, objectFit: 'cover', borderRadius: 4 }} />}
          </div>
        ))}
      </div>
    )
  }

  if (type === 'multiple_select') {
    return (
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.375rem' }}>
        {q.options.map((opt, j) => {
          const correct = (q.correct_options || []).includes(j)
          return (
            <div key={j} style={{
              display: 'flex', alignItems: 'center', gap: '0.5rem',
              padding: '0.375rem 0.625rem',
              background: correct ? 'rgba(52,211,153,0.1)' : 'var(--bg3)',
              border: `1px solid ${correct ? 'rgba(52,211,153,0.3)' : 'var(--border)'}`,
              borderRadius: 6, fontSize: '0.8rem',
            }}>
              <span style={{
                width: 20, height: 20, borderRadius: 4, flexShrink: 0,
                background: correct ? 'var(--accent2)' : 'var(--card2)',
                color: correct ? '#0a0a0f' : 'var(--text3)',
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                fontSize: '0.65rem', fontWeight: 700, fontFamily: 'var(--font-head)',
              }}>{correct ? '✓' : ''}</span>
              <span style={{ color: correct ? 'var(--accent2)' : 'var(--text2)', flex: 1, minWidth: 0, lineHeight: 1.7, overflowWrap: 'anywhere' }}><MathText text={opt} /></span>
            </div>
          )
        })}
        {q.partial_scoring && (
          <div style={{ gridColumn: '1 / -1', fontSize: '0.72rem', color: 'var(--text3)' }}>Partial credit enabled</div>
        )}
      </div>
    )
  }

  if (type === 'short_answer') {
    return (
      <div style={{ fontSize: '0.8rem', color: 'var(--text2)' }}>
        <div style={{ marginBottom: '0.25rem', color: 'var(--text3)', fontSize: '0.72rem', textTransform: 'uppercase', letterSpacing: '0.05em' }}>Accepted answers</div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.375rem' }}>
          {(q.expected_answers || []).map((a, j) => (
            <span key={j} style={{ padding: '0.25rem 0.7rem', background: 'var(--bg3)', border: '1px solid var(--border)', borderRadius: 999, fontSize: '0.78rem', lineHeight: 1.7 }}><MathText text={a} /></span>
          ))}
        </div>
        {q.case_sensitive && <div style={{ marginTop: '0.375rem', fontSize: '0.72rem', color: 'var(--text3)' }}>Case-sensitive</div>}
      </div>
    )
  }

  if (type === 'essay') {
    return (
      <div style={{ fontSize: '0.8rem', color: 'var(--text3)', fontStyle: 'italic' }}>
        Free-text response — graded manually.
      </div>
    )
  }

  if (type === 'matching') {
    const { left = [], right = [], correct_mapping = {} } = q.matching_data || {}
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.3rem' }}>
        {left.map((item, i) => (
          <div key={i} style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.8rem', lineHeight: 1.7 }}>
            <span style={{ color: 'var(--text2)' }}><MathText text={item} /></span>
            <span style={{ color: 'var(--text3)' }}>→</span>
            <span style={{ color: 'var(--accent2)' }}>{right[correct_mapping[i]] != null ? <MathText text={right[correct_mapping[i]]} /> : '—'}</span>
          </div>
        ))}
      </div>
    )
  }

  return null
}

// ── Quiz detail / question manager ───────────────────────────────────────────
export function QuizDetail({ quiz, token, toast, onBack, onUpdated }) {
  const [questions, setQuestions] = useState(quiz.questions || [])
  const [showAddQ, setShowAddQ] = useState(false)
  const [showBankPicker, setShowBankPicker] = useState(false)
  const [editQ, setEditQ] = useState(null)
  const [deleting, setDeleting] = useState(null)
  const [unlinking, setUnlinking] = useState(null)
  // Drag-and-drop question reorder (mirrors the matching-editor row drag in
  // QuestionEditor.jsx). Kept alongside the existing up/down buttons rather
  // than replacing them -- arrow buttons stay keyboard/screen-reader
  // reachable, drag is just a faster path for mouse users re-ordering a
  // long test.
  const [dragState, setDragState] = useState({ from: null, over: null })
  const [importing, setImporting] = useState(false)
  const [importErrors, setImportErrors] = useState([])
  const [downloadingTemplate, setDownloadingTemplate] = useState(false)
  const [groups, setGroups] = useState([])
  const [assignments, setAssignments] = useState([])
  const [selectedGroupId, setSelectedGroupId] = useState('')
  const [assigning, setAssigning] = useState(false)
  const reload = async () => {
    try {
      const q = await api.adminQuiz(token, quiz.id)
      setQuestions(q.questions || [])
      console.log(q)
    }
    catch (e) {
      toast(e.message, 'error')
    }
  }

  const deleteQ = async (qId) => {
    if (!window.confirm('Delete this question from the bank entirely? It will be removed from every quiz it appears in, not just this one.')) return
    setDeleting(qId)
    try { await api.deleteQuestion(token, qId); toast('Question deleted', 'success'); setQuestions(qs => qs.filter(q => q.id !== qId)) }
    catch (e) { toast(e.message, 'error') }
    finally { setDeleting(null) }
  }
  // Detach from this quiz only (Test Editor "Remove") -- the question stays
  // in the bank and in any other quiz it's linked into. Distinct from
  // deleteQ above, which is a hard delete everywhere (see DELETE
  // .../questions/{id} vs DELETE .../questions/{id}/link in admin.py).
  const unlinkQ = async (qId) => {
    setUnlinking(qId)
    try {
      await api.unlinkQuestionFromQuiz(token, quiz.id, qId)
      toast('Removed from this quiz', 'success')
      setQuestions(qs => qs.filter(q => q.id !== qId))
      onUpdated()
    } catch (e) { toast(e.message, 'error') }
    finally { setUnlinking(null) }
  }
  const loadAssignments = async () => {
    try {
      const [allGroups, quizAssignments] = await Promise.all([api.adminGroups(token), api.quizAssignments(token, quiz.id)])
      setGroups(allGroups)
      setAssignments(quizAssignments)
    } catch (e) { toast(e.message, 'error') }
  }
  useEffect(() => { loadAssignments() }, [quiz.id, token])
  const assignGroup = async () => {
    if (!selectedGroupId) return
    setAssigning(true)
    try {
      await api.assignQuizToGroup(token, quiz.id, { quiz_id: quiz.id, group_id: Number(selectedGroupId) })
      setSelectedGroupId('')
      await loadAssignments()
      toast('Quiz assigned to group', 'success')
    } catch (e) { toast(e.message, 'error') }
    finally { setAssigning(false) }
  }
  const removeAssignment = async (assignmentId) => {
    try {
      await api.removeQuizAssignment(token, assignmentId)
      await loadAssignments()
      toast('Group assignment removed', 'success')
    } catch (e) { toast(e.message, 'error') }
  }
  const moveQuestion = async (from, to) => {
    if (to < 0 || to >= questions.length) return
    const next = [...questions]
    const [moved] = next.splice(from, 1)
    next.splice(to, 0, moved)
    setQuestions(next)
    try {
      await api.reorderQuestions(token, quiz.id, next.map(q => q.id))
    } catch (e) {
      toast(e.message, 'error')
      await reload()
    }
  }
  const uploadQuestionImage = async (questionId, file, optionIndex = null) => {
    if (!file) return
    try {
      if (optionIndex === null) await api.uploadQuestionImage(token, questionId, file)
      else await api.uploadOptionImage(token, questionId, optionIndex, file)
      await reload()
      toast('Image uploaded', 'success')
    } catch (e) { toast(e.message, 'error') }
  }
  const removeImage = async (questionId, optionIndex = null) => {
    try {
      if (optionIndex === null) await api.removeQuestionImage(token, questionId)
      else await api.removeOptionImage(token, questionId, optionIndex)
      await reload()
    } catch (e) { toast(e.message, 'error') }
  }

  // Backend only parses CSV, so a real .xlsx/.xls upload is converted to a
  // CSV blob client-side first (same SheetJS lib already used for the
  // attempts-export button) -- lets admins use either format from one input.
  const toCsvFile = async (file) => {
    const isExcel = /\.(xlsx|xls)$/i.test(file.name)
    if (!isExcel) return file
    const buf = await file.arrayBuffer()
    const wb = XLSX.read(buf, { type: 'array' })
    const sheet = wb.Sheets[wb.SheetNames[0]]
    const csv = XLSX.utils.sheet_to_csv(sheet)
    return new File([csv], file.name.replace(/\.(xlsx|xls)$/i, '.csv'), { type: 'text/csv' })
  }

  const importCsv = async (file) => {
    if (!file) return
    setImporting(true)
    try {
      const csvFile = await toCsvFile(file)
      const res = await api.importQuestionsCsv(token, quiz.id, csvFile)
      if (res.errors?.length) {
        setImportErrors(res.errors)
        const first = res.errors[0]
        toast(`Import blocked. Row ${first.row}: ${first.error}`, 'error')
      } else {
        setImportErrors([])
        toast(`Imported ${res.inserted} questions`, 'success')
        await reload()
        onUpdated()
      }
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setImporting(false)
    }
  }

  const downloadTemplate = async () => {
    setDownloadingTemplate(true)
    try {
      const blob = await api.downloadQuestionImportTemplate(token, quiz.id)
      const csvText = await blob.text()
      downloadCsvAsXlsx(csvText, 'question_import_template.xlsx', 'Questions')
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setDownloadingTemplate(false)
    }
  }

  // Known categories across this quiz's questions, offered as autocomplete
  // in the editor rather than forcing free-text guesses each time.
  const categories = [...new Set(questions.map(q => q.category).filter(Boolean))]

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-3" style={{ marginBottom: '1.5rem' }}>
        <div className="flex items-center gap-3 min-w-0">
          <button className="btn btn-ghost btn-sm shrink-0" onClick={onBack}>← Back</button>
          <div className="min-w-0">
            <h2 className="truncate" style={{ fontFamily: 'var(--font-head)', fontWeight: 700, fontSize: '1.25rem' }}>{quiz.title}</h2>
            <div style={{ fontSize: '0.8rem', color: 'var(--text3)', marginTop: '0.2rem' }}>{questions.length} question{questions.length !== 1 ? 's' : ''}</div>
          </div>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <label className="btn btn-ghost btn-sm" data-tutorial-id="quiz-detail-import-csv">
            {importing ? 'Importing…' : 'Import CSV / Excel'}
            <input
              type="file"
              accept=".csv,.xlsx,.xls,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.ms-excel"
              style={{ display: 'none' }}
              onChange={e => { importCsv(e.target.files?.[0]); e.target.value = '' }}
            />
          </label>
          <button className="btn btn-ghost btn-sm" onClick={downloadTemplate} disabled={downloadingTemplate}>
            {downloadingTemplate ? <Spinner sm /> : 'Download Excel Template'}
          </button>
          <button className="btn btn-ghost btn-sm" data-tutorial-id="quiz-detail-add-from-bank" onClick={() => setShowBankPicker(true)}>+ Add from Bank</button>
          <button className="btn btn-primary btn-sm" data-tutorial-id="quiz-detail-add-question" onClick={() => setShowAddQ(true)}>+ Add Question</button>
          <TourButton steps={manageQuizzesDetailTutorialSteps} storageKey="cm_manage_quizzes_detail_tour_seen_v1" />
        </div>
      </div>

      <div className="card" data-tutorial-id="quiz-detail-groups" style={{ marginBottom: '1rem', padding: '1rem' }}>
        <div style={{ fontWeight: 650, marginBottom: '0.75rem' }}>Assigned groups</div>
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'end' }}>
          <Select label="Assign to group" value={selectedGroupId} onChange={setSelectedGroupId}
            options={[{ value: '', label: 'Select a group…' }, ...groups.filter(g => !assignments.some(a => a.group_id === g.id)).map(g => ({ value: String(g.id), label: g.name }))]} />
          <button className="btn btn-primary btn-sm" disabled={!selectedGroupId || assigning} onClick={assignGroup}>{assigning ? 'Assigning…' : 'Assign'}</button>
        </div>
        {assignments.length === 0
          ? <div style={{ color: 'var(--text3)', fontSize: '0.8rem', marginTop: '0.75rem' }}>No group restriction — all signed-in users can access this quiz.</div>
          : <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', marginTop: '0.75rem' }}>
              {assignments.map(a => {
                const fullGroup = groups.find(g => g.id === a.group_id)
                const memberNames = (fullGroup?.members || []).map(m => m.name || m.username)
                return (
                  <div key={a.id} style={{ display: 'flex', alignItems: 'flex-start', gap: '0.5rem', flexWrap: 'wrap' }}>
                    <span className="badge badge-gray" style={{ display: 'inline-flex', gap: '0.4rem', alignItems: 'center' }}>
                      {a.group_name}
                      <button type="button" aria-label={`Remove ${a.group_name}`} onClick={() => removeAssignment(a.id)} style={{ border: 0, background: 'transparent', color: 'inherit', cursor: 'pointer' }}>×</button>
                    </span>
                    <span style={{ fontSize: '0.78rem', color: 'var(--text3)' }}>
                      {memberNames.length === 0
                        ? 'No students in this group yet — assigning it grants no one access.'
                        : `${memberNames.length} student${memberNames.length === 1 ? '' : 's'}: ${memberNames.join(', ')}`}
                    </span>
                  </div>
                )
              })}
            </div>}
      </div>

      {importErrors.length > 0 && (
        <div className="card mb-4" style={{ borderColor: 'rgba(248,113,113,0.35)' }}>
          <div style={{ fontWeight: 700, marginBottom: '0.75rem' }}>Import errors</div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem', color: 'var(--text2)' }}>
            {importErrors.map((err, i) => (
              <div key={i} style={{ fontSize: '0.85rem' }}>
                Row {err.row}: {err.error}
              </div>
            ))}
          </div>
        </div>
      )}

      {questions.length === 0
        ? <div style={{ textAlign: 'center', padding: '3rem', color: 'var(--text3)' }}>
          <div style={{ fontSize: '2rem', marginBottom: '0.75rem' }}><EmojiIcon value="📝" /></div>
          No questions yet — add the first one!
        </div>
        : <div style={{ display: 'flex', flexDirection: 'column', gap: '0.875rem' }}>
          {questions.map((q, i) => (
            <div
              key={q.id}
              className={`card fade-up ${dragState.from === i ? 'dragging' : ''} ${dragState.over === i && dragState.from !== i ? 'drag-over' : ''}`}
              style={{ animationDelay: `${i * 0.03}s` }}
              draggable
              onDragStart={() => setDragState({ from: i, over: null })}
              onDragOver={e => { e.preventDefault(); setDragState(s => ({ ...s, over: i })) }}
              onDrop={e => {
                e.preventDefault()
                if (dragState.from !== null && dragState.from !== i) moveQuestion(dragState.from, i)
                setDragState({ from: null, over: null })
              }}
              onDragEnd={() => setDragState({ from: null, over: null })}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: '1rem', alignItems: 'flex-start' }}>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.375rem', flexWrap: 'wrap' }}>
                    <span className="drag-handle" title="Drag to reorder">⠿</span>
                    <span style={{ fontSize: '0.72rem', color: 'var(--text3)', fontWeight: 600, letterSpacing: '0.05em', textTransform: 'uppercase' }}>Q{i + 1}</span>
                    <span className="badge badge-gray" style={{ fontSize: '0.68rem' }}>{questionTypeLabel(q.question_type)}</span>
                    {q.category && <span className="badge badge-gray" style={{ fontSize: '0.68rem' }}>{q.category}</span>}
                    {q.difficulty && <DiffBadge level={q.difficulty} />}
                    <span style={{ fontSize: '0.68rem', color: 'var(--text3)' }}>{q.points} pt{q.points === 1 ? '' : 's'}</span>
                    {q.is_active === false && <span className="badge badge-gray" style={{ fontSize: '0.68rem' }}>Inactive</span>}
                  </div>
                  <QuestionText text={q.text} className="question-list-body" />
                  {q.image_url && <img src={q.image_url} alt="Question" style={{ display: 'block', maxWidth: '100%', maxHeight: 240, objectFit: 'contain', borderRadius: 8, marginTop: '0.5rem', marginBottom: '0.75rem' }} />}
                  <QuestionSummary q={q} />
                  {q.explanation && (
                    <div style={{ marginTop: '0.625rem', padding: '0.5rem 0.75rem', background: 'var(--bg3)', borderRadius: 6, fontSize: '0.8rem', lineHeight: 1.8, color: 'var(--text3)', borderLeft: '2px solid var(--accent)' }}>
                      <MathText text={q.explanation} />
                    </div>
                  )}
                  <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.75rem', flexWrap: 'wrap' }}>
                    <label className="btn btn-ghost btn-sm">{q.image_url ? 'Replace question image' : 'Upload question image'}
                      <input type="file" accept="image/jpeg,image/png,image/webp,image/gif" style={{ display: 'none' }} onChange={e => uploadQuestionImage(q.id, e.target.files?.[0])} />
                    </label>
                    {q.image_url && <button className="btn btn-ghost btn-sm" onClick={() => removeImage(q.id)}>Remove image</button>}
                    {(q.options || []).map((_, optionIndex) => (
                      <label key={optionIndex} className="btn btn-ghost btn-sm">Option {KEYS[optionIndex] || optionIndex + 1} image
                        <input type="file" accept="image/jpeg,image/png,image/webp,image/gif" style={{ display: 'none' }} onChange={e => uploadQuestionImage(q.id, e.target.files?.[0], optionIndex)} />
                      </label>
                    ))}
                  </div>
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, auto)', gap: '0.375rem', flexShrink: 0 }} data-tutorial-id={i === 0 ? 'quiz-detail-question-actions' : undefined}>
                  <button className="btn btn-ghost btn-sm" disabled={i === 0} onClick={() => moveQuestion(i, i - 1)} aria-label="Move question up">↑</button>
                  <button className="btn btn-ghost btn-sm" disabled={i === questions.length - 1} onClick={() => moveQuestion(i, i + 1)} aria-label="Move question down">↓</button>
                  <button className="btn btn-ghost btn-sm" onClick={() => setEditQ(q)}>Edit</button>
                  <button className="btn btn-ghost btn-sm" onClick={() => unlinkQ(q.id)} disabled={unlinking === q.id} title="Remove from this quiz only — keeps it in the bank">
                    {unlinking === q.id ? <Spinner sm /> : 'Remove'}
                  </button>
                  <button className="btn btn-danger btn-sm" onClick={() => deleteQ(q.id)} disabled={deleting === q.id} title="Delete from the bank entirely" style={{ gridColumn: '1 / -1' }}>
                    {deleting === q.id ? <Spinner sm /> : 'Del'}
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      }

      {(showAddQ || editQ) && (
        <QuestionModal
          quizId={quiz.id} editQ={editQ} token={token} toast={toast}
          categories={categories}
          onClose={() => { setShowAddQ(false); setEditQ(null) }}
          onSaved={() => { setShowAddQ(false); setEditQ(null); reload(); onUpdated() }}
        />
      )}

      {showBankPicker && (
        <QuestionBankPicker
          quizId={quiz.id} existingIds={questions.map(q => q.id)} token={token} toast={toast}
          onClose={() => setShowBankPicker(false)}
          onAdded={() => { setShowBankPicker(false); reload(); onUpdated() }}
        />
      )}
    </div>
  )
}

// ── Quiz form modal ──────────────────────────────────────────────────────────
function QuizFormModal({ editQuiz, token, toast, onClose, onSaved, subjects, onAddSubject }) {
  // Only a Super Admin can publish into the public exam catalog (every
  // /admin/exams route is gated on get_super_admin_user -- see
  // app/core/security.py), so the catalog controls below are theirs only.
  const { user } = useAuth()
  const isSuperAdmin = user?.role === 'super_admin'
  const [exams, setExams] = useState([])
  const [examDetail, setExamDetail] = useState(null)
  const [form, setForm] = useState(
    editQuiz
      ? {
          title: editQuiz.title,
          description: editQuiz.description || '',
          before_you_begin_notes: (editQuiz.before_you_begin_notes || []).join('\n'),
          subject: editQuiz.subject,
          topic: editQuiz.topic || '',
          difficulty: editQuiz.difficulty,

          quiz_type: editQuiz.quiz_type || 'scheduled',
          status: editQuiz.status || 'ready',
          audience: editQuiz.audience || 'all',

          exam_id: editQuiz.exam_id ?? '',
          exam_subject_id: editQuiz.exam_subject_id ?? '',
          paper_type: editQuiz.paper_type || '',
          year: editQuiz.year ?? '',

          scheduled_start: editQuiz.scheduled_start
            ? editQuiz.scheduled_start.slice(0, 16)
            : '',

          scheduled_end: editQuiz.scheduled_end
            ? editQuiz.scheduled_end.slice(0, 16)
            : '',

          randomize_questions:
            !!editQuiz.randomize_questions,

          randomize_answers:
            !!editQuiz.randomize_answers,

          random_question_count:
            editQuiz.random_question_count ?? '',

          random_question_categories:
            (editQuiz.random_question_categories || []).join(', '),

          allow_navigation:
            editQuiz.allow_navigation ?? true,

          allow_bookmarking:
            editQuiz.allow_bookmarking ?? true,

          allow_question_review:
            editQuiz.allow_question_review ?? true,

          show_results:
            editQuiz.show_results ?? true,

          show_answers:
            editQuiz.show_answers ?? false,

          send_result_email:
            editQuiz.send_result_email ?? false,

          duration_minutes:
            editQuiz.duration_minutes ?? '',

          passing_percentage:
            editQuiz.passing_percentage ?? 0,

          max_attempts:
            editQuiz.max_attempts ?? 1,

          allow_retakes:
            !!editQuiz.allow_retakes,

          proctoring_mode:
            editQuiz.security_settings?.proctoring_mode || 'easy',

          proctoring_camera:
            editQuiz.security_settings?.proctoring?.camera ?? false,

          proctoring_fullscreen:
            editQuiz.security_settings?.proctoring?.fullscreen ?? false,

          proctoring_tab_switch_detect:
            editQuiz.security_settings?.proctoring?.tab_switch_detect ?? true,

          proctoring_tab_switch_limit:
            editQuiz.security_settings?.proctoring?.tab_switch_limit ?? 0,

          proctoring_multi_monitor:
            editQuiz.security_settings?.proctoring?.multi_monitor ?? false,

          proctoring_multi_face:
            editQuiz.security_settings?.proctoring?.multi_face ?? false,

          proctoring_object_detection:
            editQuiz.security_settings?.proctoring?.object_detection ?? false,

          proctoring_face_identity:
            editQuiz.security_settings?.proctoring?.face_identity ?? false,

          proctoring_warn_threshold:
            editQuiz.security_settings?.proctoring?.warn_threshold ?? 40,

          proctoring_auto_submit_threshold:
            editQuiz.security_settings?.proctoring?.auto_submit_threshold ?? 70,

          device_desktop:
            editQuiz.security_settings?.allowed_devices?.desktop ?? true,

          device_tablet:
            editQuiz.security_settings?.allowed_devices?.tablet ?? true,

          device_mobile:
            editQuiz.security_settings?.allowed_devices?.mobile ?? true,
        }
      : { ...emptyQuiz }
  )

  const [saving, setSaving] = useState(false)
  const [addingSubject, setAddingSubject] = useState(false)
  const [newSubject, setNewSubject] = useState('')
  const [groups, setGroups] = useState([])
  const [assignmentsByGroup, setAssignmentsByGroup] = useState({})
  const [selectedGroupIds, setSelectedGroupIds] = useState([])
  const [initialGroupIds, setInitialGroupIds] = useState([])
  const [loadingGroups, setLoadingGroups] = useState(false)
  const [titleError, setTitleError] = useState('')

  // Tabbed sections -- one section is shown at a time instead of a long
  // stacked two-column form, so the modal reads like a short wizard
  // instead of a wall of cards.
  const TABS = [
    { key: 'basic', label: 'Basic Info', icon: '\u2139\ufe0f' },
    { key: 'availability', label: 'Availability', icon: '\ud83d\uddd3\ufe0f' },
    { key: 'questions', label: 'Questions', icon: '\ud83c\udfaf' },
    { key: 'controls', label: 'Student Controls', icon: '\u2699\ufe0f' },
    { key: 'proctoring', label: 'Proctoring', icon: '\ud83d\udee1\ufe0f' },
    { key: 'scoring', label: 'Scoring', icon: '\ud83c\udfc6' },
  ]
  const [activeTab, setActiveTab] = useState('basic')
  const tabHasError = key => key === 'basic' && !!titleError

  const f = k => e =>
    setForm(prev => ({
      ...prev,
      [k]: e.target.value,
    }))

  useEffect(() => {
    let cancelled = false
    setLoadingGroups(true)
    const loadGroups = editQuiz
      ? Promise.all([api.adminGroups(token), api.quizAssignments(token, editQuiz.id)])
      : api.adminGroups(token).then(allGroups => [allGroups, []])

    loadGroups
      .then(([allGroups, assignments]) => {
        if (cancelled) return
        const byGroup = {}
        const ids = []
        assignments.forEach(assignment => {
          if (assignment.group_id != null) {
            byGroup[assignment.group_id] = assignment.id
            ids.push(assignment.group_id)
          }
        })
        setGroups(allGroups)
        setAssignmentsByGroup(byGroup)
        setSelectedGroupIds(ids)
        setInitialGroupIds(ids)
      })
      .catch(error => { if (!cancelled) toast(error.message, 'error') })
      .finally(() => { if (!cancelled) setLoadingGroups(false) })

    return () => { cancelled = true }
  }, [editQuiz?.id, token])

  // Exam list for the tagging picker -- fetched once per admin. Backend's
  // GET /admin/exams is gated on get_admin_user (any admin-side account),
  // not Super Admin -- _exam_visible_to there scopes what comes back: a
  // Super Admin sees the shared platform catalog (NEET, JEE...), an org
  // Admin/Manager sees only their own organization's exams. So this fetch
  // (and the picker below) is available to every admin, not just Super
  // Admin -- isSuperAdmin only still gates the public_catalog AUDIENCE
  // option itself, further down.
  useEffect(() => {
    if (!token) return
    let cancelled = false
    api.adminListExams(token)
      .then(list => { if (!cancelled) setExams(list) })
      .catch(() => { /* catalog picker just stays empty */ })
    return () => { cancelled = true }
  }, [token])

  // Subjects live on the exam's detail payload (ExamDetailOut), not the
  // list shape, so the subject dropdown needs a second fetch per exam.
  useEffect(() => {
    if (!token || !form.exam_id) { setExamDetail(null); return }
    let cancelled = false
    api.adminGetExam(token, Number(form.exam_id))
      .then(detail => { if (!cancelled) setExamDetail(detail) })
      .catch(() => { if (!cancelled) setExamDetail(null) })
    return () => { cancelled = true }
  }, [token, form.exam_id])

  const toggleGroup = groupId => {
    setSelectedGroupIds(ids => ids.includes(groupId)
      ? ids.filter(id => id !== groupId)
      : [...ids, groupId])
  }

  const save = async () => {
    if (!form.title.trim()) {
      setTitleError('Title is required')
      setActiveTab('basic')
      return toast('Title is required', 'error')
    }
    setTitleError('')
    if (form.status === 'ready' && form.audience === 'group' && selectedGroupIds.length === 0) {
      setActiveTab('availability')
      return toast('Select at least one group, or choose All students', 'error')
    }
    const isCatalog = form.audience === 'public_catalog'
    if (isCatalog && !form.exam_id) {
      setActiveTab('availability')
      return toast('Pick which exam this practice test belongs to', 'error')
    }

    setSaving(true)

    try {
      const payload = {
        ...form,

        scheduled_start:
          form.scheduled_start || null,

        scheduled_end:
          form.scheduled_end || null,

        // exam_id/exam_subject_id can now be set for ANY audience -- an
        // org's own quiz (audience 'all'/'group') can be tagged to an
        // exam (e.g. "NEET") purely for internal purposes (the
        // negative-marking choice on Test Instructions, exam insights --
        // see TestInstructionsOut.exam_slug / GET /user/exams/{slug}/insights)
        // without ever appearing on the public /exams catalog. paper_type
        // and year stay catalog-only -- they only mean anything to the
        // public /exams/{slug}/quizzes browse/filter UI.
        exam_id: form.exam_id ? Number(form.exam_id) : null,
        exam_subject_id: form.exam_subject_id ? Number(form.exam_subject_id) : null,
        paper_type: isCatalog ? (form.paper_type || null) : null,
        year: isCatalog && form.year ? Number(form.year) : null,

        before_you_begin_notes:
          (form.before_you_begin_notes || '')
            .split('\n')
            .map(s => s.trim())
            .filter(Boolean),

        random_question_count:
          form.random_question_count === ''
            ? null
            : Number(form.random_question_count),

        random_question_categories:
          (form.random_question_categories || '')
            .split(',')
            .map(s => s.trim())
            .filter(Boolean),

        duration_minutes:
          form.duration_minutes === '' || form.duration_minutes === null
            ? null
            : Number(form.duration_minutes),

        passing_percentage:
          form.passing_percentage === '' || form.passing_percentage === null
            ? 0
            : Number(form.passing_percentage),

        max_attempts:
          form.max_attempts === '' || form.max_attempts === null
            ? 1
            : Number(form.max_attempts),

        security_settings: {
          proctoring_mode: form.proctoring_mode,
          proctoring: {
            camera: !!form.proctoring_camera,
            fullscreen: !!form.proctoring_fullscreen,
            tab_switch_detect: !!form.proctoring_tab_switch_detect,
            tab_switch_limit: Number(form.proctoring_tab_switch_limit) || 0,
            multi_monitor: !!form.proctoring_multi_monitor,
            multi_face: !!form.proctoring_multi_face,
            object_detection: !!form.proctoring_object_detection,
            face_identity: !!form.proctoring_face_identity,
            warn_threshold: Number(form.proctoring_warn_threshold) || 40,
            auto_submit_threshold: Number(form.proctoring_auto_submit_threshold) || 70,
          },
          allowed_devices: {
            desktop: !!form.device_desktop,
            tablet: !!form.device_tablet,
            mobile: !!form.device_mobile,
          },
        },
      }

      // The proctoring_*/device_* scalar fields above only exist to drive
      // this form's UI -- the backend's QuizCreate/QuizUpdate schemas don't
      // know them, they're folded into security_settings just above instead.
      for (const key of Object.keys(payload)) {
        if (key.startsWith('proctoring_') || key.startsWith('device_')) delete payload[key]
      }

      let savedQuiz
      if (editQuiz) {
        savedQuiz = await api.updateQuiz(
          token,
          editQuiz.id,
          payload
        )
      } else {
        savedQuiz = await api.createQuiz(
          token,
          payload
        )
      }

      const targetGroupIds = form.audience === 'group' ? selectedGroupIds : []
      const toAdd = targetGroupIds.filter(id => !initialGroupIds.includes(id))
      const toRemove = initialGroupIds.filter(id => !targetGroupIds.includes(id))
      await Promise.all([
        ...toAdd.map(groupId => api.assignQuizToGroup(token, savedQuiz.id, {
          quiz_id: savedQuiz.id,
          group_id: groupId,
        })),
        ...toRemove.map(groupId => api.removeQuizAssignment(token, assignmentsByGroup[groupId])),
      ])

      toast(
        editQuiz
          ? 'Quiz updated!'
          : 'Quiz created!',
        'success'
      )

      onSaved()
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      title={
        editQuiz
          ? 'Edit Quiz'
          : 'Create New Quiz'
      }
      onClose={onClose}
      size="wide"
    >
      <div className="space-y-5">

        {/* =====================================================
            HEADER
        ====================================================== */}

        <div className="border-b border-[var(--border)] pb-4">

          <div className="flex items-center gap-3">

            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-[var(--border)] bg-[var(--bg3)] text-lg"><EmojiIcon value="📝" /></div>

            <div>
              <h2 className="font-[var(--font-head)] text-base font-bold text-[var(--text)]">
                {editQuiz
                  ? 'Edit Quiz'
                  : 'Create New Quiz'}
              </h2>

              <p className="mt-0.5 text-xs text-[var(--text3)]">
                Configure quiz details, availability,
                questions and student behaviour.
              </p>
            </div>

          </div>

        </div>


        {/* =====================================================
            TABS + CONTENT
        ====================================================== */}

        <div className="flex flex-col gap-5 lg:flex-row">


          {/* ===================================================
              TAB SIDEBAR
          ==================================================== */}

          <div className="flex gap-1.5 overflow-x-auto pb-1 lg:w-48 lg:shrink-0 lg:flex-col lg:overflow-visible lg:pb-0">
            {TABS.map(tab => (
              <button
                key={tab.key}
                type="button"
                onClick={() => setActiveTab(tab.key)}
                className={`flex shrink-0 items-center gap-2 whitespace-nowrap rounded-xl border px-3 py-2.5 text-left text-[13px] font-medium transition-colors ${
                  activeTab === tab.key
                    ? 'border-[var(--accent)]/50 bg-[var(--accent)]/10 text-[var(--text)]'
                    : 'border-transparent text-[var(--text3)] hover:bg-[var(--bg3)] hover:text-[var(--text2)]'
                }`}
              >
                <span><EmojiIcon value={tab.icon} /></span>
                <span>{tab.label}</span>
                {tabHasError(tab.key) && <span className="ml-auto h-1.5 w-1.5 shrink-0 rounded-full bg-rose-400" />}
              </button>
            ))}
          </div>


          {/* ===================================================
              ACTIVE SECTION
          ==================================================== */}

          <div className="min-w-0 flex-1 space-y-5">

            {activeTab === 'basic' && (
            /* BASIC INFORMATION */
            <section className="rounded-2xl border border-[var(--border)] bg-[var(--bg2)] p-5">

              <div className="mb-5">

                <div className="flex items-center gap-2">

                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[var(--bg3)] text-sm">
                    ℹ️
                  </div>

                  <div>
                    <h3 className="font-[var(--font-head)] text-sm font-bold text-[var(--text)]">
                      Basic Information
                    </h3>

                    <p className="text-[11px] text-[var(--text3)]">
                      Give your quiz a clear identity.
                    </p>
                  </div>

                </div>

              </div>


              <div className="space-y-4">


                {/* Quiz title */}

                <div className="input-group">

                  <label className="input-label">
                    Quiz Title <span className="text-rose-400">*</span>
                  </label>

                  <input
                    className={`input ${titleError ? '!border-rose-400/60' : ''}`}
                    value={form.title}
                    onChange={e => {
                      if (titleError) setTitleError('')
                      f('title')(e)
                    }}
                    placeholder="e.g. Python Fundamentals"
                    autoFocus
                  />

                  {titleError && (
                    <p className="mt-1.5 text-[11px] font-medium text-rose-400">
                      {titleError}
                    </p>
                  )}

                </div>


                {/* Description */}

                <div className="input-group">

                  <label className="input-label">
                    Description
                  </label>

                  <textarea
                    className="input min-h-[110px] resize-y"
                    rows={4}
                    value={form.description}
                    onChange={f('description')}
                    placeholder="Briefly describe what this quiz covers..."
                  />

                </div>


                {/* Before you begin -- custom notes appended to the Test
                    Instructions screen's checklist, alongside the automatic
                    bullets derived from this quiz's own settings (timer,
                    bookmarking, etc.) which stay computed and aren't edited
                    here. */}

                <div className="input-group">

                  <label className="input-label">
                    Before You Begin — custom notes
                  </label>

                  <textarea
                    className="input min-h-[90px] resize-y"
                    rows={3}
                    value={form.before_you_begin_notes}
                    onChange={f('before_you_begin_notes')}
                    placeholder={'One note per line, e.g.\nNo calculators allowed.\nKeep your ID card visible.'}
                  />

                  <p className="mt-1.5 text-[11px] text-[var(--text3)]">
                    Shown to students on the Test Instructions screen, added after the automatic checklist items. One note per line.
                  </p>

                </div>


                {/* Subject + Topic */}

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">

                  <div className="input-group">
                    <div className="flex items-end gap-2">
                      <div className="flex-1">
                        <Select
                          label="Subject"
                          value={form.subject}
                          onChange={value =>
                            setForm(prev => ({
                              ...prev,
                              subject: value,
                            }))
                          }
                          options={subjects.map(value => ({
                            value,
                            label: value,
                          }))}
                        />
                      </div>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm shrink-0"
                        onClick={() => setAddingSubject(v => !v)}
                        title="Add a new subject"
                      >
                        + New
                      </button>
                    </div>

                    {addingSubject && (
                      <div className="mt-2 flex items-center gap-2">
                        <input
                          className="input"
                          value={newSubject}
                          onChange={e => setNewSubject(e.target.value)}
                          placeholder="e.g. Data Structures"
                          autoFocus
                          onKeyDown={e => {
                            if (e.key === 'Enter') {
                              e.preventDefault()
                              const added = newSubject.trim()
                              if (!added) return
                              onAddSubject(added)
                              setForm(prev => ({ ...prev, subject: added }))
                              setNewSubject('')
                              setAddingSubject(false)
                            }
                          }}
                        />
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          disabled={!newSubject.trim()}
                          onClick={() => {
                            const added = newSubject.trim()
                            if (!added) return
                            onAddSubject(added)
                            setForm(prev => ({ ...prev, subject: added }))
                            setNewSubject('')
                            setAddingSubject(false)
                          }}
                        >
                          Add
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => { setAddingSubject(false); setNewSubject('') }}
                        >
                          Cancel
                        </button>
                      </div>
                    )}
                    <p className="mt-1.5 text-[11px] text-[var(--text3)]">
                      New subjects are saved on this browser and appear in the Subject list right away.
                    </p>
                  </div>

                  <div className="input-group">

                    <label className="input-label">
                      Topic
                    </label>

                    <input
                      className="input"
                      value={form.topic}
                      onChange={f('topic')}
                      placeholder="e.g. Loops"
                    />

                  </div>

                </div>


                {/* Difficulty */}

                <Select
                  label="Difficulty"
                  value={form.difficulty}
                  onChange={value =>
                    setForm(prev => ({
                      ...prev,
                      difficulty: value,
                    }))
                  }
                  options={DIFFS.map(value => ({
                    value,
                    label:
                      value[0].toUpperCase() +
                      value.slice(1),
                  }))}
                />


                {/* Quiz summary */}

                <div className="rounded-xl border border-[var(--border)] bg-[var(--bg3)] p-3">

                  <div className="mb-2 text-[10px] font-bold uppercase tracking-wider text-[var(--text3)]">
                    Quiz Summary
                  </div>

                  <div className="truncate text-sm font-semibold text-[var(--text)]">
                    {form.title.trim() ||
                      'Untitled quiz'}
                  </div>

                  <div className="mt-1 flex flex-wrap gap-x-2 gap-y-1 text-[11px] text-[var(--text3)]">

                    <span>
                      {form.subject}
                    </span>

                    <span>•</span>

                    <span>
                      {form.topic || 'No topic'}
                    </span>

                    <span>•</span>

                    <span className="capitalize">
                      {form.difficulty}
                    </span>

                  </div>

                </div>

              </div>

            </section>
            )}

            {activeTab === 'availability' && (
            /* AVAILABILITY */
            <section className="rounded-2xl border border-[var(--border)] bg-[var(--bg2)] p-5">

              <div className="mb-5">

                <div className="flex items-center gap-2">

                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[var(--bg3)] text-sm"><EmojiIcon value="🗓️" /></div>

                  <div>
                    <h3 className="font-[var(--font-head)] text-sm font-bold text-[var(--text)]">
                      Availability
                    </h3>

                    <p className="text-[11px] text-[var(--text3)]">
                      Control how and when students access the quiz.
                    </p>
                  </div>

                </div>

              </div>


              <div className="space-y-4">


                {/* Type + Status */}

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">

                  <Select
                    label="Quiz Type"
                    value={form.quiz_type}
                    onChange={value =>
                      setForm(prev => ({
                        ...prev,
                        quiz_type: value,
                      }))
                    }
                    options={QUIZ_TYPES.map(value => ({
                      value,
                      label:
                        value === 'live'
                          ? 'Live'
                          : 'Scheduled',
                    }))}
                  />


                  <Select
                    label="Status"
                    value={form.status}
                    onChange={value =>
                      setForm(prev => ({
                        ...prev,
                        status: value,
                      }))
                    }
                    options={QUIZ_STATUSES.map(value => ({
                      value,
                      label:
                        value === 'draft'
                          ? 'Draft'
                          : 'Ready',
                    }))}
                  />

                </div>

                <div className="space-y-2">
                  <Select
                    label="Who can take this quiz?"
                    value={form.audience}
                    onChange={value => setForm(prev => ({ ...prev, audience: value }))}
                    options={[
                      { value: 'all', label: 'All students' },
                      { value: 'group', label: 'Selected groups' },
                      // Public-catalog quizzes are org-less and discoverable
                      // anonymously via /exams -- Super Admin only.
                      ...(isSuperAdmin ? [{ value: 'public_catalog', label: 'Public exam catalog' }] : []),
                    ]}
                  />

                  {form.audience === 'public_catalog' && (
                    <div className="rounded-xl border border-[var(--border)] bg-[var(--bg3)] p-3 space-y-3">
                      <p className="text-xs font-medium text-[var(--text2)]">
                        Listed publicly on /exams once this quiz is Ready — no group or student roster applies.
                      </p>
                      <Select
                        label="Exam"
                        value={form.exam_id}
                        placeholder={exams.length ? 'Select an exam…' : 'No exams in the catalog yet'}
                        onChange={value => setForm(prev => ({ ...prev, exam_id: value, exam_subject_id: '' }))}
                        options={exams.map(exam => ({ value: exam.id, label: exam.name }))}
                      />
                      <Select
                        label="Subject"
                        value={form.exam_subject_id}
                        placeholder={form.exam_id ? 'Whole exam — no single subject' : 'Pick an exam first'}
                        disabled={!form.exam_id}
                        onChange={value => setForm(prev => ({ ...prev, exam_subject_id: value }))}
                        options={[
                          { value: '', label: 'Whole exam — no single subject' },
                          ...(examDetail?.subjects || []).map(s => ({ value: s.id, label: s.name })),
                        ]}
                      />
                      <Select
                        label="Paper type"
                        value={form.paper_type}
                        placeholder="Select a paper type…"
                        onChange={value => setForm(prev => ({ ...prev, paper_type: value }))}
                        options={PAPER_TYPES}
                      />
                      <div>
                        <label className="input-label">Year</label>
                        <input
                          className="input"
                          type="number"
                          value={form.year}
                          onChange={f('year')}
                          placeholder="e.g. 2025 — used by the previous-years filter"
                        />
                      </div>
                    </div>
                  )}

                  {form.audience !== 'public_catalog' && (
                    <div className="rounded-xl border border-[var(--border)] bg-[var(--bg3)] p-3 space-y-3">
                      <p className="text-xs font-medium text-[var(--text2)]">
                        Optional: tag this quiz to an exam (e.g. NEET). Purely internal --
                        it never appears on the public exam catalog, it just powers
                        exam-specific behaviour like the negative-marking choice students
                        get before starting, and exam-scoped progress insights.
                      </p>
                      <Select
                        label="Exam"
                        value={form.exam_id}
                        placeholder={exams.length ? 'No exam tag (optional)' : 'No exams available to tag yet'}
                        onChange={value => setForm(prev => ({ ...prev, exam_id: value, exam_subject_id: '' }))}
                        options={[
                          { value: '', label: 'No exam tag' },
                          ...exams.map(exam => ({ value: exam.id, label: exam.name })),
                        ]}
                      />
                      {form.exam_id && (
                        <Select
                          label="Subject (optional)"
                          value={form.exam_subject_id}
                          placeholder="Whole exam — no single subject"
                          onChange={value => setForm(prev => ({ ...prev, exam_subject_id: value }))}
                          options={[
                            { value: '', label: 'Whole exam — no single subject' },
                            ...(examDetail?.subjects || []).map(s => ({ value: s.id, label: s.name })),
                          ]}
                        />
                      )}
                    </div>
                  )}

                  {form.audience === 'group' && (
                    <div className="rounded-xl border border-[var(--border)] bg-[var(--bg3)] p-3">
                      <p className="mb-2 text-xs font-medium text-[var(--text2)]">Choose groups</p>
                      {loadingGroups ? (
                        <p className="text-xs text-[var(--text3)]">Loading groups…</p>
                      ) : groups.length === 0 ? (
                        <p className="text-xs text-[var(--text3)]">No groups have been created yet.</p>
                      ) : (
                        <div className="space-y-2">
                          {groups.map(group => (
                            <label key={group.id} className="flex cursor-pointer items-center gap-2 text-sm text-[var(--text2)]">
                              <input
                                type="checkbox"
                                checked={selectedGroupIds.includes(group.id)}
                                onChange={() => toggleGroup(group.id)}
                              />
                              {group.name}
                            </label>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>


                {/* Type information */}

                <div className="rounded-xl border border-[var(--border)] bg-[var(--bg3)] px-3.5 py-3 text-xs leading-relaxed text-[var(--text3)]">

                  {form.quiz_type === 'live' ? (
                    <>
                      <span className="mr-1"><EmojiIcon value="📡" /></span>

                      <span className="font-medium text-[var(--text2)]">
                        Live quiz:
                      </span>{' '}

                      Hosted by the instructor and hidden
                      from normal student discovery.
                    </>
                  ) : (
                    <>
                      <span className="mr-1"><EmojiIcon value="🗓️" /></span>

                      <span className="font-medium text-[var(--text2)]">
                        Scheduled quiz:
                      </span>{' '}

                      Self-paced and available during the
                      configured time window.
                    </>
                  )}

                </div>


                {/* Schedule */}

                <div>

                  <div className="mb-2.5 text-[10px] font-bold uppercase tracking-wider text-[var(--text3)]">
                    Schedule
                  </div>

                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">

                    <div className="input-group">

                      <label className="input-label">
                        Start
                      </label>

                      <input
                        className="input"
                        type="datetime-local"
                        value={form.scheduled_start}
                        onChange={f('scheduled_start')}
                      />

                    </div>


                    <div className="input-group">

                      <label className="input-label">
                        End
                      </label>

                      <input
                        className="input"
                        type="datetime-local"
                        value={form.scheduled_end}
                        onChange={f('scheduled_end')}
                      />

                    </div>

                  </div>

                </div>

              </div>

            </section>
            )}

            {activeTab === 'questions' && (
            /* QUESTION BEHAVIOUR */
            <section className="rounded-2xl border border-[var(--border)] bg-[var(--bg2)] p-5">

              <div className="mb-5">

                <div className="flex items-center gap-2">

                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[var(--bg3)] text-sm"><EmojiIcon value="🎯" /></div>

                  <div>
                    <h3 className="font-[var(--font-head)] text-sm font-bold text-[var(--text)]">
                      Question Behaviour
                    </h3>

                    <p className="text-[11px] text-[var(--text3)]">
                      Configure question order and randomization.
                    </p>
                  </div>

                </div>

              </div>


              <div className="space-y-4">


                {/* Randomization */}

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">

                  <Select
                    label="Randomize Questions"
                    value={String(
                      !!form.randomize_questions
                    )}
                    onChange={value =>
                      setForm(prev => ({
                        ...prev,
                        randomize_questions:
                          value === 'true',
                      }))
                    }
                    options={[
                      {
                        value: 'false',
                        label: 'No',
                      },
                      {
                        value: 'true',
                        label: 'Yes',
                      },
                    ]}
                  />


                  <Select
                    label="Randomize Answers"
                    value={String(
                      !!form.randomize_answers
                    )}
                    onChange={value =>
                      setForm(prev => ({
                        ...prev,
                        randomize_answers:
                          value === 'true',
                      }))
                    }
                    options={[
                      {
                        value: 'false',
                        label: 'No',
                      },
                      {
                        value: 'true',
                        label: 'Yes',
                      },
                    ]}
                  />

                </div>


                {/* Question pool */}

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">

                  <div className="input-group">

                    <label className="input-label">
                      Random Questions
                    </label>

                    <input
                      className="input"
                      type="number"
                      min="0"
                      placeholder="All questions"
                      value={
                        form.random_question_count
                      }
                      onChange={f(
                        'random_question_count'
                      )}
                    />

                  </div>


                  <div className="input-group">

                    <label className="input-label">
                      Categories
                    </label>

                    <input
                      className="input"
                      value={
                        form.random_question_categories
                      }
                      onChange={f(
                        'random_question_categories'
                      )}
                      placeholder="Algebra, Geometry"
                    />

                  </div>

                </div>


                <div className="rounded-lg bg-[var(--bg3)] px-3 py-2 text-[11px] leading-relaxed text-[var(--text3)]">
                  Leave the question count empty to use
                  every question in the quiz.
                </div>

              </div>

            </section>
            )}

            {activeTab === 'controls' && (
            /* STUDENT CONTROLS */
            <section className="rounded-2xl border border-[var(--border)] bg-[var(--bg2)] p-5">

              <div className="mb-5">

                <div className="flex items-center gap-2">

                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[var(--bg3)] text-sm"><EmojiIcon value="⚙️" /></div>

                  <div>
                    <h3 className="font-[var(--font-head)] text-sm font-bold text-[var(--text)]">
                      Student Controls
                    </h3>

                    <p className="text-[11px] text-[var(--text3)]">
                      Configure what students can do.
                    </p>
                  </div>

                </div>

              </div>


              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">

                <Select
                  label="Navigation"
                  value={String(
                    !!form.allow_navigation
                  )}
                  onChange={value =>
                    setForm(prev => ({
                      ...prev,
                      allow_navigation:
                        value === 'true',
                    }))
                  }
                  options={[
                    {
                      value: 'true',
                      label: 'Allowed',
                    },
                    {
                      value: 'false',
                      label: 'Disabled',
                    },
                  ]}
                />


                <Select
                  label="Bookmarking"
                  value={String(
                    !!form.allow_bookmarking
                  )}
                  onChange={value =>
                    setForm(prev => ({
                      ...prev,
                      allow_bookmarking:
                        value === 'true',
                    }))
                  }
                  options={[
                    {
                      value: 'true',
                      label: 'Allowed',
                    },
                    {
                      value: 'false',
                      label: 'Disabled',
                    },
                  ]}
                />


                <Select
                  label="Question Review"
                  value={String(
                    !!form.allow_question_review
                  )}
                  onChange={value =>
                    setForm(prev => ({
                      ...prev,
                      allow_question_review:
                        value === 'true',
                    }))
                  }
                  options={[
                    {
                      value: 'true',
                      label: 'Allowed',
                    },
                    {
                      value: 'false',
                      label: 'Disabled',
                    },
                  ]}
                />


                <Select
                  label="Show Results"
                  value={String(
                    !!form.show_results
                  )}
                  onChange={value =>
                    setForm(prev => ({
                      ...prev,
                      show_results:
                        value === 'true',
                    }))
                  }
                  options={[
                    {
                      value: 'true',
                      label: 'Yes',
                    },
                    {
                      value: 'false',
                      label: 'No',
                    },
                  ]}
                />


                <Select
                  label="Show Correct Answers"
                  value={String(
                    !!form.show_answers
                  )}
                  onChange={value =>
                    setForm(prev => ({
                      ...prev,
                      show_answers:
                        value === 'true',
                    }))
                  }
                  options={[
                    {
                      value: 'false',
                      label: 'No',
                    },
                    {
                      value: 'true',
                      label: 'Yes',
                    },
                  ]}
                />


                <Select
                  label="Email Result"
                  value={String(
                    !!form.send_result_email
                  )}
                  onChange={value =>
                    setForm(prev => ({
                      ...prev,
                      send_result_email:
                        value === 'true',
                    }))
                  }
                  options={[
                    {
                      value: 'false',
                      label: 'No',
                    },
                    {
                      value: 'true',
                      label: 'Yes',
                    },
                  ]}
                />

              </div>


              {/* Email information */}

              {form.send_result_email && (
                <div className="mt-4 rounded-xl border border-[var(--border)] bg-[var(--bg3)] px-3.5 py-3 text-xs leading-relaxed text-[var(--text3)]">

                  <span className="mr-1"><EmojiIcon value="✉️" /></span>

                  A result summary will be sent after the
                  student's submission is graded.

                  <div className="mt-1 text-[10px] text-[var(--text3)]">
                    Requires SMTP configuration on the server.
                  </div>

                </div>
              )}

            </section>
            )}

            {activeTab === 'proctoring' && (
            /* PROCTORING & INTEGRITY */
            <section className="rounded-2xl border border-[var(--border)] bg-[var(--bg2)] p-5">

              <div className="mb-5">

                <div className="flex items-center gap-2">

                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[var(--bg3)] text-sm"><EmojiIcon value="🛡️" /></div>

                  <div>
                    <h3 className="font-[var(--font-head)] text-sm font-bold text-[var(--text)]">
                      Proctoring & Integrity
                    </h3>

                    <p className="text-[11px] text-[var(--text3)]">
                      Choose how closely this quiz monitors test-takers.
                    </p>
                  </div>

                </div>

              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3 mb-4">
                {[
                  { value: 'easy', label: 'Easy', desc: 'Minimal friction — no camera, no fullscreen. Tab switches are just logged.' },
                  { value: 'strict', label: 'Strict', desc: 'Camera + fullscreen required, low tolerance, all detections on.' },
                  { value: 'manual', label: 'Manual', desc: 'Set every check below yourself.' },
                ].map(opt => (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setForm(prev => ({ ...prev, proctoring_mode: opt.value }))}
                    className={`text-left rounded-xl border p-3 transition-all ${
                      form.proctoring_mode === opt.value
                        ? 'border-[var(--accent)]/50 bg-[var(--accent)]/10'
                        : 'border-[var(--border)] bg-[var(--bg3)] hover:border-white/20'
                    }`}
                  >
                    <div className="text-sm font-semibold text-[var(--text)]">{opt.label}</div>
                    <div className="mt-1 text-[11px] text-[var(--text3)] leading-relaxed">{opt.desc}</div>
                  </button>
                ))}
              </div>

              {form.proctoring_mode !== 'manual' ? (
                <div className="rounded-xl border border-[var(--border)] bg-[var(--bg3)] px-3.5 py-3 text-xs leading-relaxed text-[var(--text3)]">
                  {(() => {
                    const p = PROCTORING_PRESETS[form.proctoring_mode]
                    return (
                      <>
                        Camera: <b className="text-[var(--text2)]">{p.camera ? 'Required' : 'Off'}</b> ·{' '}
                        Fullscreen: <b className="text-[var(--text2)]">{p.fullscreen ? 'Required' : 'Off'}</b> ·{' '}
                        Tab-switch limit: <b className="text-[var(--text2)]">{p.tab_switch_limit || 'Unlimited (logged only)'}</b> ·{' '}
                        Multi-monitor: <b className="text-[var(--text2)]">{p.multi_monitor ? 'On' : 'Off'}</b> ·{' '}
                        Multi-face: <b className="text-[var(--text2)]">{p.multi_face ? 'On' : 'Off'}</b> ·{' '}
                        Object detection: <b className="text-[var(--text2)]">{p.object_detection ? 'On' : 'Off'}</b> ·{' '}
                        Auto-submits at risk score <b className="text-[var(--text2)]">{p.auto_submit_threshold}</b>
                      </>
                    )
                  })()}
                </div>
              ) : (
                <div className="space-y-4">

                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">

                    <Select
                      label="Camera"
                      value={String(!!form.proctoring_camera)}
                      onChange={value => setForm(prev => ({ ...prev, proctoring_camera: value === 'true' }))}
                      options={[{ value: 'false', label: 'Off' }, { value: 'true', label: 'Required' }]}
                    />

                    <Select
                      label="Fullscreen"
                      value={String(!!form.proctoring_fullscreen)}
                      onChange={value => setForm(prev => ({ ...prev, proctoring_fullscreen: value === 'true' }))}
                      options={[{ value: 'false', label: 'Off' }, { value: 'true', label: 'Required' }]}
                    />

                    <Select
                      label="Tab-switch detection"
                      value={String(!!form.proctoring_tab_switch_detect)}
                      onChange={value => setForm(prev => ({ ...prev, proctoring_tab_switch_detect: value === 'true' }))}
                      options={[{ value: 'true', label: 'On' }, { value: 'false', label: 'Off' }]}
                    />

                    <div className="input-group">
                      <label className="input-label">Tab-switch limit (0 = unlimited/logged only)</label>
                      <input
                        className="input"
                        type="number"
                        min="0"
                        value={form.proctoring_tab_switch_limit}
                        onChange={e => setForm(prev => ({ ...prev, proctoring_tab_switch_limit: e.target.value }))}
                        disabled={!form.proctoring_tab_switch_detect}
                      />
                    </div>

                    <Select
                      label="Multi-monitor detection"
                      value={String(!!form.proctoring_multi_monitor)}
                      onChange={value => setForm(prev => ({ ...prev, proctoring_multi_monitor: value === 'true' }))}
                      options={[{ value: 'false', label: 'Off' }, { value: 'true', label: 'On' }]}
                    />

                    <Select
                      label="Multi-face detection"
                      value={String(!!form.proctoring_multi_face)}
                      onChange={value => setForm(prev => ({ ...prev, proctoring_multi_face: value === 'true' }))}
                      options={[{ value: 'false', label: 'Off' }, { value: 'true', label: 'On' }]}
                    />

                    <Select
                      label="Mobile / object detection"
                      value={String(!!form.proctoring_object_detection)}
                      onChange={value => setForm(prev => ({ ...prev, proctoring_object_detection: value === 'true' }))}
                      options={[{ value: 'false', label: 'Off' }, { value: 'true', label: 'On' }]}
                    />

                    <Select
                      label="Face identity match"
                      value={String(!!form.proctoring_face_identity)}
                      onChange={value => setForm(prev => ({ ...prev, proctoring_face_identity: value === 'true' }))}
                      options={[{ value: 'false', label: 'Off' }, { value: 'true', label: 'On' }]}
                    />

                  </div>

                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">

                    <div className="input-group">
                      <label className="input-label">Warn threshold (risk score)</label>
                      <input
                        className="input"
                        type="number"
                        min="0"
                        max="100"
                        value={form.proctoring_warn_threshold}
                        onChange={e => setForm(prev => ({ ...prev, proctoring_warn_threshold: e.target.value }))}
                      />
                    </div>

                    <div className="input-group">
                      <label className="input-label">Auto-submit threshold (risk score)</label>
                      <input
                        className="input"
                        type="number"
                        min="0"
                        max="100"
                        value={form.proctoring_auto_submit_threshold}
                        onChange={e => setForm(prev => ({ ...prev, proctoring_auto_submit_threshold: e.target.value }))}
                      />
                    </div>

                  </div>

                  {!form.proctoring_camera && (form.proctoring_multi_face || form.proctoring_object_detection || form.proctoring_face_identity) && (
                    <div className="rounded-xl border border-amber-400/15 bg-amber-400/[0.06] px-3.5 py-3 text-xs leading-relaxed text-amber-300">
                      Multi-face / object / identity detection all require the camera. Turn Camera on above for these to take effect.
                    </div>
                  )}

                </div>
              )}

              <div className="mt-6 border-t border-[var(--border)] pt-5">
                <div className="mb-3">
                  <h4 className="text-[13px] font-semibold text-[var(--text)]">Device Availability</h4>
                  <p className="text-[11px] text-[var(--text3)]">Which device types may take this quiz.</p>
                </div>

                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  {[
                    { key: 'device_desktop', icon: '🖥️', label: 'Desktop', desc: 'Laptops & desktop computers' },
                    { key: 'device_tablet', icon: '📱', label: 'Tablet', desc: 'iPad & Android tablets' },
                    { key: 'device_mobile', icon: '📲', label: 'Mobile', desc: 'Phones' },
                  ].map(opt => (
                    <button
                      key={opt.key}
                      type="button"
                      onClick={() => setForm(prev => ({ ...prev, [opt.key]: !prev[opt.key] }))}
                      className={`text-left rounded-xl border p-3 transition-all ${
                        form[opt.key]
                          ? 'border-[var(--accent)]/50 bg-[var(--accent)]/10'
                          : 'border-[var(--border)] bg-[var(--bg3)] hover:border-white/20'
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <div className="text-sm font-semibold text-[var(--text)]"><EmojiIcon value={opt.icon} /> {opt.label}</div>
                        <div className={`h-4 w-4 rounded-full border ${form[opt.key] ? 'border-[var(--accent)] bg-[var(--accent)]' : 'border-[var(--border)]'}`} />
                      </div>
                      <div className="mt-1 text-[11px] text-[var(--text3)] leading-relaxed">{opt.desc}</div>
                    </button>
                  ))}
                </div>

                {!form.device_desktop && !form.device_tablet && !form.device_mobile && (
                  <div className="mt-3 rounded-xl border border-rose-400/15 bg-rose-400/[0.06] px-3.5 py-3 text-xs leading-relaxed text-rose-300">
                    At least one device type must stay allowed, or no one will be able to take this quiz.
                  </div>
                )}
              </div>

            </section>
            )}

            {activeTab === 'scoring' && (
            /* SCORING & ATTEMPTS */
            <section className="rounded-2xl border border-[var(--border)] bg-[var(--bg2)] p-5">

              <div className="mb-5">

                <div className="flex items-center gap-2">

                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[var(--bg3)] text-sm"><EmojiIcon value="🎯" /></div>

                  <div>
                    <h3 className="font-[var(--font-head)] text-sm font-bold text-[var(--text)]">
                      Scoring &amp; Attempts
                    </h3>

                    <p className="text-[11px] text-[var(--text3)]">
                      Time limit, pass mark, and retake rules.
                    </p>
                  </div>

                </div>

              </div>


              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">

                <div className="input-group">

                  <label className="input-label">
                    Duration (minutes)
                  </label>

                  <input
                    className="input"
                    type="number"
                    min="0"
                    placeholder="No time limit"
                    value={form.duration_minutes}
                    onChange={f('duration_minutes')}
                  />

                </div>


                <div className="input-group">

                  <label className="input-label">
                    Passing Percentage
                  </label>

                  <input
                    className="input"
                    type="number"
                    min="0"
                    max="100"
                    step="0.01"
                    placeholder="0"
                    value={form.passing_percentage}
                    onChange={f('passing_percentage')}
                  />

                </div>


                <div className="input-group">

                  <label className="input-label">
                    Max Attempts
                  </label>

                  <input
                    className="input"
                    type="number"
                    min="1"
                    value={form.max_attempts}
                    onChange={f('max_attempts')}
                    disabled={!form.allow_retakes}
                  />

                </div>


                <Select
                  label="Allow Retakes"
                  value={String(!!form.allow_retakes)}
                  onChange={value =>
                    setForm(prev => ({
                      ...prev,
                      allow_retakes: value === 'true',
                    }))
                  }
                  options={[
                    { value: 'false', label: 'No' },
                    { value: 'true', label: 'Yes' },
                  ]}
                />

              </div>


              <div className="mt-4 rounded-lg bg-[var(--bg3)] px-3 py-2 text-[11px] leading-relaxed text-[var(--text3)]">
                Passing Percentage decides pass/fail on
                every attempt and drives the pass-rate stat on
                Analytics. Leave it at 0 if you don't want a
                pass/fail cutoff. With Allow Retakes off, every
                student gets exactly one attempt regardless of
                Max Attempts.
              </div>

            </section>
            )}


            {/* =================================================
                QUICK STATUS (always visible)
            ================================================== */}

            <section className="rounded-2xl border border-[var(--border)] bg-[var(--bg2)] p-4">

              <div className="mb-3 text-[10px] font-bold uppercase tracking-wider text-[var(--text3)]">
                Configuration Summary
              </div>

              <div className="grid grid-cols-2 gap-2">

                <div className="rounded-lg bg-[var(--bg3)] px-3 py-2">

                  <div className="text-[10px] text-[var(--text3)]">
                    Type
                  </div>

                  <div className="mt-0.5 text-xs font-semibold capitalize text-[var(--text2)]">
                    {form.quiz_type}
                  </div>

                </div>


                <div className="rounded-lg bg-[var(--bg3)] px-3 py-2">

                  <div className="text-[10px] text-[var(--text3)]">
                    Status
                  </div>

                  <div className="mt-0.5 text-xs font-semibold capitalize text-[var(--text2)]">
                    {form.status}
                  </div>

                </div>


                <div className="rounded-lg bg-[var(--bg3)] px-3 py-2">

                  <div className="text-[10px] text-[var(--text3)]">
                    Questions
                  </div>

                  <div className="mt-0.5 text-xs font-semibold text-[var(--text2)]">
                    {form.random_question_count ||
                      'All'}
                  </div>

                </div>


                <div className="rounded-lg bg-[var(--bg3)] px-3 py-2">

                  <div className="text-[10px] text-[var(--text3)]">
                    Difficulty
                  </div>

                  <div className="mt-0.5 text-xs font-semibold capitalize text-[var(--text2)]">
                    {form.difficulty}
                  </div>

                </div>

              </div>

            </section>

          </div>

        </div>


        {/* =====================================================
            FOOTER
        ====================================================== */}

        <div className="sticky bottom-0 -mx-7 -mb-7 flex flex-col-reverse gap-3 border-t border-[var(--border)] bg-[var(--bg1,#0d0e13)]/95 px-7 py-5 backdrop-blur-md sm:flex-row sm:items-center sm:justify-between">

          <p className="text-[11px] text-[var(--text3)]">
            {editQuiz
              ? 'Changes will be applied to this quiz.'
              : 'You can add questions after creating the quiz.'}
          </p>


          <div className="flex gap-2">

            <button
              type="button"
              className="btn btn-ghost"
              onClick={onClose}
              disabled={saving}
            >
              Cancel
            </button>


            <button
              type="button"
              className="btn btn-primary min-w-[130px]"
              onClick={save}
              disabled={saving}
            >
              {saving ? (
                <span className="flex items-center justify-center gap-2">
                  <Spinner sm />
                  Saving...
                </span>
              ) : editQuiz ? (
                'Save Changes'
              ) : (
                'Create Quiz'
              )}
            </button>

          </div>

        </div>

      </div>
    </Modal>
  )
}
// ── Row actions menu ─────────────────────────────────────────────────────────
function RowActions({ quiz, onQuestions, onAttempts, onPublicLink, onSendLink, onEdit, onDelete, deleting }) {
  const [open, setOpen] = useState(false)
  const [menuPos, setMenuPos] = useState(null)
  const btnRef = useRef(null)
  const menuRef = useRef(null)

  // The menu is portaled to <body> and positioned with fixed coords —
  // rendering it inline would get clipped by .table-wrap's overflow-x:
  // auto (which forces overflow-y to clip too), no matter the z-index.
  const openMenu = () => {
    const r = btnRef.current?.getBoundingClientRect()
    if (r) setMenuPos({ top: r.bottom + 4, left: r.right - 192 })
    setOpen(true)
  }

  useEffect(() => {
    if (!open) return
    const onClick = e => {
      if (menuRef.current?.contains(e.target) || btnRef.current?.contains(e.target)) return
      setOpen(false)
    }
    const onScrollOrResize = () => setOpen(false)
    document.addEventListener('mousedown', onClick)
    window.addEventListener('scroll', onScrollOrResize, true)
    window.addEventListener('resize', onScrollOrResize)
    return () => {
      document.removeEventListener('mousedown', onClick)
      window.removeEventListener('scroll', onScrollOrResize, true)
      window.removeEventListener('resize', onScrollOrResize)
    }
  }, [open])

  return (
    <div className="flex items-center gap-1.5 justify-end">
      <button className="btn btn-primary btn-sm" onClick={onQuestions}>Questions</button>
      <button className="btn btn-ghost btn-sm" onClick={onEdit}>Edit</button>

      <button
        ref={btnRef}
        className="btn btn-ghost btn-sm !px-2"
        aria-label="More actions"
        onClick={() => (open ? setOpen(false) : openMenu())}
      >
        ⋯
      </button>

      {open && menuPos && createPortal(
        <div
          ref={menuRef}
          className="fixed z-[999] w-48 rounded-xl border border-[var(--border)] bg-[var(--bg2)] shadow-lg py-1"
          style={{ top: menuPos.top, left: menuPos.left }}
        >
          <button
            className="w-full text-left px-3 py-2 text-sm text-[var(--text2)] hover:bg-[var(--bg3)]"
            onClick={() => { setOpen(false); onAttempts() }}
          >
            Attempts
          </button>
          <button
            className="w-full text-left px-3 py-2 text-sm text-[var(--text2)] hover:bg-[var(--bg3)]"
            onClick={() => { setOpen(false); onPublicLink() }}
          >
            {quiz.is_public ? 'Public link (on)' : 'Public link'}
          </button>
          <button
            className="w-full text-left px-3 py-2 text-sm text-[var(--text2)] hover:bg-[var(--bg3)]"
            onClick={() => { setOpen(false); onSendLink() }}
          >
            Send link to students
          </button>
          <div className="my-1 border-t border-[var(--border)]" />
          <button
            className="w-full text-left px-3 py-2 text-sm text-rose-400 hover:bg-rose-500/10 disabled:opacity-50"
            onClick={() => { setOpen(false); onDelete() }}
            disabled={deleting}
          >
            {deleting ? 'Deleting…' : 'Delete quiz'}
          </button>
        </div>,
        document.body
      )}
    </div>
  )
}

// ── Public link modal ────────────────────────────────────────────────────────
function PublicLinkModal({ quiz, token, toast, onClose, onUpdated }) {
  const [isPublic, setIsPublic] = useState(!!quiz.is_public)
  const [slug, setSlug] = useState(quiz.public_slug || '')
  const [working, setWorking] = useState(false)

  const enable = async () => {
    setWorking(true)
    try {
      const res = await api.enablePublicLink(token, quiz.id)
      setIsPublic(res.is_public)
      setSlug(res.public_slug)
      onUpdated()
      toast('Public link enabled', 'success')
    } catch (e) { toast(e.message, 'error') }
    finally { setWorking(false) }
  }

  const disable = async () => {
    setWorking(true)
    try {
      const res = await api.disablePublicLink(token, quiz.id)
      setIsPublic(res.is_public)
      onUpdated()
      toast('Public link disabled', 'success')
    } catch (e) { toast(e.message, 'error') }
    finally { setWorking(false) }
  }

  const link = slug ? `${FRONTEND_BASE}public/${slug}` : ''

  return (
    <Modal title={`Public Link — ${quiz.title}`} onClose={onClose}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
        <p style={{ fontSize: '0.85rem', color: 'var(--text3)' }}>
          Anyone with this link can take the quiz without an account. They'll enter their name (and
          optionally email) before starting.
        </p>

        {isPublic && link ? (
          <div className="input-group">
            <label className="input-label">Shareable link</label>
            <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
              <input className="input" readOnly value={link} style={{ flex: 1 }} />
              <CopyButton value={link} label="Copy" />
            </div>
          </div>
        ) : (
          <div style={{ fontSize: '0.85rem', color: 'var(--text3)' }}>Link is currently off.</div>
        )}

        <div style={{ display: 'flex', gap: '0.75rem', justifyContent: 'flex-end' }}>
          <button className="btn btn-ghost" onClick={onClose}>Close</button>
          {isPublic ? (
            <button className="btn btn-danger" onClick={disable} disabled={working}>
              {working ? <Spinner sm /> : 'Disable link'}
            </button>
          ) : (
            <button className="btn btn-primary" onClick={enable} disabled={working}>
              {working ? <Spinner sm /> : 'Enable public link'}
            </button>
          )}
        </div>
      </div>
    </Modal>
  )
}

// ── Send test link modal ─────────────────────────────────────────────────────
// Lets an admin pick specific students (search + checkboxes + "select all")
// and email them a direct link to take this quiz right now -- see POST
// /admin/quizzes/{id}/send-link in app/routers/admin.py. Independent of the
// automatic notify-on-publish email and the automatic 1-hour-before-start
// reminder, both of which follow the quiz's audience/assignment rules
// instead of an arbitrary admin pick.
function SendLinkModal({ quiz, token, toast, onClose }) {
  const [students, setStudents] = useState([])
  const [loading, setLoading] = useState(true)
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState(() => new Set())
  const [sending, setSending] = useState(false)
  const [results, setResults] = useState(null)

  useEffect(() => {
    let cancelled = false
    api.adminUsers(token)
      .then(all => { if (!cancelled) setStudents(all.filter(u => u.role !== 'admin' && u.role !== 'manager')) })
      .catch(e => toast(e.message, 'error'))
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [token])

  const filtered = students.filter(s => {
    const q = search.trim().toLowerCase()
    if (!q) return true
    return (s.name || '').toLowerCase().includes(q) || (s.username || '').toLowerCase().includes(q) || (s.email || '').toLowerCase().includes(q)
  })

  const allFilteredSelected = filtered.length > 0 && filtered.every(s => selected.has(s.id))
  const toggle = id => setSelected(prev => {
    const next = new Set(prev)
    next.has(id) ? next.delete(id) : next.add(id)
    return next
  })
  const toggleAllFiltered = () => setSelected(prev => {
    if (filtered.every(s => prev.has(s.id))) {
      const next = new Set(prev)
      filtered.forEach(s => next.delete(s.id))
      return next
    }
    const next = new Set(prev)
    filtered.forEach(s => next.add(s.id))
    return next
  })

  const send = async () => {
    if (selected.size === 0) {
      toast('Select at least one student', 'error')
      return
    }
    setSending(true)
    setResults(null)
    try {
      const res = await api.sendQuizLink(token, quiz.id, Array.from(selected))
      setResults(res.results)
      const sent = res.results.filter(r => r.sent).length
      const failed = res.results.filter(r => !r.sent)
      if (failed.length === 0) toast(`Link sent to ${sent} student${sent === 1 ? '' : 's'}`, 'success')
      else toast(`Sent ${sent}, ${failed.length} failed (${failed[0].error})`, sent ? 'info' : 'error')
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setSending(false)
    }
  }

  return (
    <Modal title={`Send Test Link — ${quiz.title}`} onClose={onClose} size="large">
      <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
        <p style={{ fontSize: '0.85rem', color: 'var(--text3)' }}>
          Emails a direct link to take this quiz to whichever students you select below, right now.
        </p>

        <input
          className="input"
          placeholder="Search by name, username, or email"
          value={search}
          onChange={e => setSearch(e.target.value)}
        />

        {loading ? <Loading /> : (
          <div style={{ maxHeight: 320, overflowY: 'auto', border: '1px solid var(--border)', borderRadius: 8 }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', padding: '0.6rem 0.9rem', borderBottom: '1px solid var(--border)', background: 'var(--bg3)', fontSize: '0.82rem', fontWeight: 600 }}>
              <input type="checkbox" checked={allFilteredSelected} onChange={toggleAllFiltered} />
              Select all {filtered.length ? `(${filtered.length})` : ''}
            </label>
            {filtered.length === 0 ? (
              <div style={{ padding: '1.5rem', textAlign: 'center', color: 'var(--text3)', fontSize: '0.85rem' }}>No students match.</div>
            ) : filtered.map(s => (
              <label key={s.id} style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', padding: '0.55rem 0.9rem', borderBottom: '1px solid var(--border)', fontSize: '0.85rem' }}>
                <input type="checkbox" checked={selected.has(s.id)} onChange={() => toggle(s.id)} />
                <span style={{ fontWeight: 500, color: 'var(--text)' }}>{s.name || s.username}</span>
                <span style={{ color: 'var(--text3)', marginLeft: 'auto', fontSize: '0.78rem' }}>{s.email || 'No email'}</span>
              </label>
            ))}
          </div>
        )}

        {results && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.3rem', fontSize: '0.78rem' }}>
            {results.filter(r => !r.sent).map(r => {
              const student = students.find(s => s.id === r.user_id)
              return <div key={r.user_id} style={{ color: 'var(--red)' }}>✗ {student?.name || student?.username || r.user_id}: {r.error}</div>
            })}
          </div>
        )}

        <div style={{ display: 'flex', gap: '0.75rem', justifyContent: 'flex-end' }}>
          <button className="btn btn-ghost" onClick={onClose} disabled={sending}>Close</button>
          <button className="btn btn-primary" onClick={send} disabled={sending || selected.size === 0}>
            {sending ? <Spinner sm /> : `Send to ${selected.size || ''} student${selected.size === 1 ? '' : 's'}`}
          </button>
        </div>
      </div>
    </Modal>
  )
}

// ── Main page ─────────────────────────────────────────────────────────────────
export default function AdminQuizzes() {
  const { token } = useAuth()
  const toast = useToast()
  const [quizzes, setQuizzes] = useState([])
  const [loading, setLoading] = useState(true)
  const [filterDiff, setFilterDiff] = useState('All')
  const [filterSubject, setFilterSubject] = useState('All')
  const [filterType, setFilterType] = useState('All')
  const [showCreate, setShowCreate] = useState(false)
  const [editQuiz, setEditQuiz] = useState(null)
  const [attemptsModal, setAttemptsModal] = useState(null)
  const [detailQuiz, setDetailQuiz] = useState(null)
  const [publicLinkModal, setPublicLinkModal] = useState(null)
  const [sendLinkModal, setSendLinkModal] = useState(null)
  const [deleting, setDeleting] = useState(null)
  const [subjects, setSubjects] = useState(() => getSubjects())
  // Bulk public-link generation (checkbox select + "Generate Public
  // Links" toolbar button) and client-side pagination -- GET /admin/quizzes
  // already returns the full filtered list in one shot, so paginating here
  // avoids a backend contract change; only what fits PAGE_SIZE is rendered
  // at a time. selectedIds/page reset whenever the underlying list reloads
  // (see load() below) so a stale selection or an out-of-range page never
  // survives a filter change.
  const [selectedIds, setSelectedIds] = useState(() => new Set())
  const [bulkLinking, setBulkLinking] = useState(false)
  const [page, setPage] = useState(1)
  const PAGE_SIZE = 20
  // Super Admin only -- narrows this platform-wide listing to one
  // organization or to the public catalog. Renders nothing (and changes
  // nothing) for an Admin or Manager.
  const { scopeControl, applyScope, scopeKey } = usePlatformScope()

  const handleAddSubject = (name) => {
    setSubjects(addSubject(name))
  }

  const load = async () => {
    setLoading(true)

    const params = new URLSearchParams()

    if (filterDiff !== 'All') {
      params.set('difficulty', filterDiff)
    }

    if (filterSubject !== 'All') {
      params.set('subject', filterSubject)
    }

    if (filterType !== 'All') {
      params.set('quiz_type', filterType)
    }

    applyScope(params)

    const q = params.toString() ? `?${params}` : ''

    try {
      const data = await api.adminQuizzes(token, q)
      setQuizzes(data)
      // A reloaded list can drop ids the selection referenced (filtered
      // out, deleted) and the old page can run past the new list's end --
      // reset both rather than risk a bulk action firing against ids that
      // no longer make sense for what's on screen.
      setSelectedIds(new Set())
      setPage(1)
    }
    catch (e) {
      toast(e.message, 'error')
    }
    finally {
      setLoading(false)
    }
  }
  useEffect(() => { load() }, [filterDiff, filterSubject, filterType, scopeKey])

  const pageCount = Math.max(1, Math.ceil(quizzes.length / PAGE_SIZE))
  const pageQuizzes = quizzes.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE)

  const toggleSelect = (id) => setSelectedIds(prev => {
    const next = new Set(prev)
    next.has(id) ? next.delete(id) : next.add(id)
    return next
  })
  const allPageSelected = pageQuizzes.length > 0 && pageQuizzes.every(q => selectedIds.has(q.id))
  const toggleSelectPage = () => setSelectedIds(prev => {
    const next = new Set(prev)
    if (pageQuizzes.every(q => next.has(q.id))) pageQuizzes.forEach(q => next.delete(q.id))
    else pageQuizzes.forEach(q => next.add(q.id))
    return next
  })

  const bulkGenerateLinks = async () => {
    if (selectedIds.size === 0) return
    setBulkLinking(true)
    try {
      const res = await api.bulkEnablePublicLink(token, Array.from(selectedIds))
      const failed = res.results.filter(r => r.error)
      toast(
        failed.length === 0
          ? `Public link generated for ${res.succeeded} quiz${res.succeeded === 1 ? '' : 'zes'}`
          : `${res.succeeded} succeeded, ${res.failed} failed (${failed[0].error})`,
        failed.length === 0 ? 'success' : (res.succeeded ? 'info' : 'error'),
      )
      setSelectedIds(new Set())
      load()
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setBulkLinking(false)
    }
  }

 const getQuetions = async (id) => {
  try {
     setLoading(true)
    const q = await api.adminQuiz(token, id)
    setDetailQuiz(q)
  }
  catch (e) {
    toast(e.message, 'error')
  }
  finally{
    setLoading(false)
  }
}

  const deleteQuiz = async (id) => {
    if (!window.confirm('Delete this quiz and all its questions?')) return
    setDeleting(id)
    try { await api.deleteQuiz(token, id); toast('Quiz deleted', 'success'); setQuizzes(qs => qs.filter(q => q.id !== id)) }
    catch (e) { toast(e.message, 'error') }
    finally { setDeleting(null) }
  }

  if (detailQuiz) return (
    <div className="page-wrap">
      <QuizDetail quiz={detailQuiz} token={token} toast={toast}
        onBack={() => { setDetailQuiz(null); load() }} onUpdated={load} />
    </div>
  )

  return (
    <div className="page-wrap">
      <div className="flex flex-wrap justify-between items-center gap-3 fade-up" style={{ marginBottom: '2rem' }}>
        <div>
          <h1 className="page-title">Manage Quizzes</h1>
          <p className="page-sub">Create, edit, and manage quiz content</p>
        </div>
        <div className="flex items-center gap-2">
          <TourButton steps={manageQuizzesListTutorialSteps} storageKey="cm_manage_quizzes_list_tour_seen_v1" />
          <button className="btn btn-primary" data-tutorial-id="quizzes-new-btn" onClick={() => setShowCreate(true)}>+ New Quiz</button>
        </div>
      </div>

      <div className="flex gap-2 fade-up-1" data-tutorial-id="quizzes-filters" style={{ marginBottom: '1.5rem', flexWrap: 'wrap' }}>
        <Select label="Subject" value={filterSubject} onChange={setFilterSubject} className="min-w-[150px]" options={['All', ...subjects].map(value => ({ value, label: value }))} />
        <Select label="Difficulty" value={filterDiff} onChange={setFilterDiff} className="min-w-[145px]" options={['All', ...DIFFS].map(value => ({ value, label: value === 'All' ? value : value[0].toUpperCase() + value.slice(1) }))} />
        <Select label="Type" value={filterType} onChange={setFilterType} className="min-w-[135px]" options={['All', ...QUIZ_TYPES].map(value => ({ value, label: value === 'All' ? value : value[0].toUpperCase() + value.slice(1) }))} />
        {scopeControl}
      </div>

      {!loading && quizzes.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 fade-up-1" style={{ marginBottom: '0.75rem' }}>
          <span style={{ fontSize: '0.8rem', color: 'var(--text3)' }}>
            {selectedIds.size > 0 ? `${selectedIds.size} selected` : `${quizzes.length} quiz${quizzes.length === 1 ? '' : 'zes'}`}
          </span>
          {selectedIds.size > 0 && (
            <div className="flex items-center gap-2">
              <button className="btn btn-ghost btn-sm" onClick={() => setSelectedIds(new Set())} disabled={bulkLinking}>Clear selection</button>
              <button className="btn btn-primary btn-sm" onClick={bulkGenerateLinks} disabled={bulkLinking} title="Turn on a public shareable link for every selected quiz">
                {bulkLinking ? <Spinner sm /> : `Generate Public Link${selectedIds.size === 1 ? '' : 's'} (${selectedIds.size})`}
              </button>
            </div>
          )}
        </div>
      )}

      {loading ? <Loading /> : quizzes.length === 0
        ? <div style={{ textAlign: 'center', padding: '4rem', color: 'var(--text3)' }}>
          <div style={{ fontSize: '3rem', marginBottom: '1rem' }}><EmojiIcon value="📋" /></div>
          <div style={{ fontSize: '1.1rem', color: 'var(--text2)', marginBottom: '0.5rem' }}>No quizzes found</div>
          <div style={{ fontSize: '0.875rem', marginBottom: '1.5rem' }}>Create your first quiz to get started.</div>
          <button className="btn btn-primary" onClick={() => setShowCreate(true)}>+ Create Quiz</button>
        </div>
        : <div className="card fade-up-2" style={{ padding: 0 }}>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th style={{ width: 36 }}>
                    <input type="checkbox" checked={allPageSelected} onChange={toggleSelectPage} aria-label="Select all on this page" />
                  </th>
                  <th>Title</th><th>Subject / Topic</th><th>Difficulty</th><th>Type</th>
                  <th>Questions</th><th>Status</th><th style={{ textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {pageQuizzes.map((q, i) => {
                  const now = new Date()
                  const start = q.scheduled_start ? new Date(q.scheduled_start) : null
                  const end = q.scheduled_end ? new Date(q.scheduled_end) : null
                  const isLive = (!start || now >= start) && (!end || now <= end)
                  const isUpcoming = start && now < start
                  const isEnded = end && now > end
                  return (
                    <tr key={q.id} className="fade-up" style={{ animationDelay: `${i * 0.03}s` }}>
                      <td>
                        <input type="checkbox" checked={selectedIds.has(q.id)} onChange={() => toggleSelect(q.id)} aria-label={`Select ${q.title}`} />
                      </td>
                      <td>
                        <div style={{ fontWeight: 600, color: 'var(--text)', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                          {q.title}
                          {q.is_public && <span className="badge badge-blue" style={{ fontSize: '0.62rem' }} title="Public link is on"><EmojiIcon value="🔗" /></span>}
                        </div>
                      </td>
                      <td>
                        <div style={{ fontSize: '0.875rem' }}>{q.subject}</div>
                        {q.topic && <div style={{ fontSize: '0.75rem', color: 'var(--text3)' }}>{q.topic}</div>}
                      </td>
                      <td><DiffBadge level={q.difficulty} /></td>
                      <td>
                        <span className={`badge ${q.quiz_type === 'live' ? 'badge-blue' : 'badge-gray'}`}>
                          {q.quiz_type === 'live' ? 'Live' : 'Scheduled'}
                        </span>
                      </td>
                      <td>
                        <span style={{ fontFamily: 'var(--font-head)', fontWeight: 700 }}>{q.question_count ?? 0}</span>
                        <span style={{ color: 'var(--text3)', fontSize: '0.8rem' }}> Qs</span>
                      </td>
                      <td>
                        {isUpcoming && <span className="badge badge-blue">Upcoming</span>}
                        {isLive && !isEnded && (
                          <span style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: '0.72rem', color: 'var(--accent)' }}>
                            <span className="live-dot" />LIVE
                          </span>
                        )}
                        {isEnded && <span className="badge badge-gray">Ended</span>}
                        {!start && !end && <span style={{ color: 'var(--text3)', fontSize: '0.8rem' }}>Always open</span>}
                      </td>
                      <td data-tutorial-id={i === 0 ? 'quizzes-row-actions' : undefined}>
                        <RowActions
                          quiz={q}
                          onQuestions={() => getQuetions(q.id)}
                          onAttempts={() => setAttemptsModal(q)}
                          onPublicLink={() => setPublicLinkModal(q)}
                          onSendLink={() => setSendLinkModal(q)}
                          onEdit={() => setEditQuiz(q)}
                          onDelete={() => deleteQuiz(q.id)}
                          deleting={deleting === q.id}
                        />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {pageCount > 1 && (
            <div className="flex items-center justify-between gap-3 flex-wrap" style={{ padding: '0.875rem 1rem', borderTop: '1px solid var(--border)' }}>
              <span style={{ fontSize: '0.78rem', color: 'var(--text3)' }}>
                Page {page} of {pageCount} — showing {pageQuizzes.length} of {quizzes.length}
              </span>
              <div className="flex items-center gap-1.5">
                <button className="btn btn-ghost btn-sm" onClick={() => setPage(p => Math.max(1, p - 1))} disabled={page === 1}>← Prev</button>
                <span style={{ fontSize: '0.78rem', color: 'var(--text3)', padding: '0 0.25rem' }}>{page} / {pageCount}</span>
                <button className="btn btn-ghost btn-sm" onClick={() => setPage(p => Math.min(pageCount, p + 1))} disabled={page === pageCount}>Next →</button>
              </div>
            </div>
          )}
        </div>
      }

      {(showCreate || editQuiz) && (
        <QuizFormModal editQuiz={editQuiz} token={token} toast={toast}
          subjects={subjects} onAddSubject={handleAddSubject}
          onClose={() => { setShowCreate(false); setEditQuiz(null) }}
          onSaved={() => { setShowCreate(false); setEditQuiz(null); load() }}
        />
      )}

      {attemptsModal && (
        <AttemptsModal quizId={attemptsModal.id} quizTitle={attemptsModal.title}
          token={token} onClose={() => setAttemptsModal(null)} />
      )}

      {publicLinkModal && (
        <PublicLinkModal quiz={publicLinkModal} token={token} toast={toast}
          onClose={() => setPublicLinkModal(null)} onUpdated={load} />
      )}

      {sendLinkModal && (
        <SendLinkModal quiz={sendLinkModal} token={token} toast={toast}
          onClose={() => setSendLinkModal(null)} />
      )}
    </div>
  )
}

