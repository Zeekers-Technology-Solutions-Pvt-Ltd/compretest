import { useEffect, useMemo, useState, useCallback } from 'react'
import * as XLSX from 'xlsx'

import { downloadCsvAsXlsx } from '../../utils/csvToXlsx'
import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'
import TourButton from '../../components/tutorial/TourButton'
import { questionBankTutorialSteps } from '../../components/tutorial/questionBankTutorialSteps'

import {
  Loading,
  DiffBadge,
  Modal,
  Spinner,
  Select,
} from '../../components/Shared'

import QuestionEditor, {
  questionTypeLabel,
} from '../../components/QuestionEditor'

import QuestionText from '../../components/QuestionText'
import { api } from '../../api'

const KEYS = ['A', 'B', 'C', 'D']

// ============================================================
// QUESTION SUMMARY
// ============================================================

function QuestionSummary({ q }) {
  const type = q.question_type || 'multiple_choice'

  // Multiple choice / True false
  if (type === 'multiple_choice' || type === 'true_false') {
    return (
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
          gap: '0.375rem',
        }}
      >
        {(q.options || []).map((opt, index) => {
          const correct = q.correct_option === index

          return (
            <div
              key={index}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '0.5rem',
                padding: '0.375rem 0.625rem',
                background: correct ? 'rgba(52,211,153,0.1)' : 'var(--bg3)',
                border: `1px solid ${
                  correct ? 'rgba(52,211,153,0.3)' : 'var(--border)'
                }`,
                borderRadius: 6,
                fontSize: '0.8rem',
              }}
            >
              <span
                style={{
                  width: 20,
                  height: 20,
                  borderRadius: 4,
                  flexShrink: 0,
                  background: correct ? 'var(--accent2)' : 'var(--card2)',
                  color: correct ? '#0a0a0f' : 'var(--text3)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: '0.65rem',
                  fontWeight: 700,
                  fontFamily: 'var(--font-head)',
                }}
              >
                {KEYS[index] || index + 1}
              </span>

              <span
                style={{
                  color: correct ? 'var(--accent2)' : 'var(--text2)',
                  flex: 1,
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {opt}
              </span>

              {q.option_images?.[index] && (
                <img
                  src={q.option_images[index]}
                  alt={`Option ${KEYS[index] || index + 1}`}
                  style={{
                    width: 40,
                    height: 40,
                    objectFit: 'cover',
                    borderRadius: 4,
                  }}
                />
              )}
            </div>
          )
        })}
      </div>
    )
  }

  // Multiple select
  if (type === 'multiple_select') {
    return (
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
          gap: '0.375rem',
        }}
      >
        {(q.options || []).map((opt, index) => {
          const correct = (q.correct_options || []).includes(index)

          return (
            <div
              key={index}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '0.5rem',
                padding: '0.375rem 0.625rem',
                background: correct ? 'rgba(52,211,153,0.1)' : 'var(--bg3)',
                border: `1px solid ${
                  correct ? 'rgba(52,211,153,0.3)' : 'var(--border)'
                }`,
                borderRadius: 6,
                fontSize: '0.8rem',
              }}
            >
              <span
                style={{
                  width: 20,
                  height: 20,
                  borderRadius: 4,
                  flexShrink: 0,
                  background: correct ? 'var(--accent2)' : 'var(--card2)',
                  color: correct ? '#0a0a0f' : 'var(--text3)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: '0.65rem',
                  fontWeight: 700,
                }}
              >
                {correct ? '✓' : ''}
              </span>

              <span
                style={{
                  color: correct ? 'var(--accent2)' : 'var(--text2)',
                  flex: 1,
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {opt}
              </span>
            </div>
          )
        })}

        {q.partial_scoring && (
          <div
            style={{
              gridColumn: '1 / -1',
              fontSize: '0.72rem',
              color: 'var(--text3)',
            }}
          >
            Partial credit enabled
          </div>
        )}
      </div>
    )
  }

  // Short answer
  if (type === 'short_answer') {
    return (
      <div style={{ fontSize: '0.8rem', color: 'var(--text2)' }}>
        <div
          style={{
            marginBottom: '0.25rem',
            color: 'var(--text3)',
            fontSize: '0.72rem',
            textTransform: 'uppercase',
            letterSpacing: '0.05em',
          }}
        >
          Accepted answers
        </div>

        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.375rem' }}>
          {(q.expected_answers || []).map((answer, index) => (
            <span
              key={index}
              style={{
                padding: '0.25rem 0.625rem',
                background: 'var(--bg3)',
                border: '1px solid var(--border)',
                borderRadius: 999,
                fontSize: '0.78rem',
              }}
            >
              {answer}
            </span>
          ))}
        </div>

        {q.case_sensitive && (
          <div
            style={{
              marginTop: '0.375rem',
              fontSize: '0.72rem',
              color: 'var(--text3)',
            }}
          >
            Case-sensitive
          </div>
        )}
      </div>
    )
  }

  // Essay
  if (type === 'essay') {
    return (
      <div
        style={{
          fontSize: '0.8rem',
          color: 'var(--text3)',
          fontStyle: 'italic',
        }}
      >
        Free-text response — graded manually.
      </div>
    )
  }

  // Matching
  if (type === 'matching') {
    const { left = [], right = [], correct_mapping = {} } =
      q.matching_data || {}

    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.3rem' }}>
        {left.map((item, index) => (
          <div
            key={index}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '0.5rem',
              fontSize: '0.8rem',
            }}
          >
            <span style={{ color: 'var(--text2)' }}>{item}</span>
            <span style={{ color: 'var(--text3)' }}>→</span>
            <span style={{ color: 'var(--accent2)' }}>
              {right[correct_mapping[index]] ?? '—'}
            </span>
          </div>
        ))}
      </div>
    )
  }

  return null
}

// ============================================================
// QUESTION MODAL
// ============================================================

function QuestionBankModal({
  editQ,
  token,
  toast,
  categories,
  onClose,
  onSaved,
}) {
  const submit = async payload => {
    try {
      if (editQ) {
        await api.updateQuestion(token, editQ.id, payload)
        toast('Question updated!', 'success')
      } else {
        await api.addBankQuestion(token, payload)
        toast('Question created!', 'success')
      }

      onSaved()
    } catch (error) {
      toast(error.message || 'Unable to save question', 'error')
    }
  }

  return (
    <Modal
      title={editQ ? 'Edit Question' : 'Add Question'}
      onClose={onClose}
      size="wide"
    >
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

// ============================================================
// MPCASHEWS IMPORT MODAL
// ============================================================

function MpcashewsImportModal({ token, toast, onClose, onImported }) {
  const [testId, setTestId] = useState('')
  const [category, setCategory] = useState('')
  const [importing, setImporting] = useState(false)
  const [result, setResult] = useState(null)

  const runImport = async () => {
    if (!testId.trim()) {
      toast('Enter a test id first.', 'error')
      return
    }

    setImporting(true)
    setResult(null)

    try {
      const summary = await api.importMpcashewsTest(token, {
        test_id: testId.trim(),
        category: category.trim() || undefined,
      })
      setResult(summary)
      toast(
        `${summary.created} created, ${summary.updated} updated, ${summary.skipped} skipped.`,
        'success'
      )
      onImported()
    } catch (error) {
      toast(error.message || 'Import failed.', 'error')
    } finally {
      setImporting(false)
    }
  }

  return (
    <Modal title="Import from mpcashews" onClose={onClose}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.875rem' }}>
        <p style={{ fontSize: '0.85rem', color: 'var(--text3)', marginTop: 0 }}>
          Pulls every question from one mpcashews test into this Question
          Bank. Re-running the same test id updates the existing questions
          instead of duplicating them.
        </p>

        <div className="input-group">
          <label className="input-label">mpcashews test id</label>
          <input
            className="input"
            value={testId}
            onChange={e => setTestId(e.target.value)}
            placeholder="e.g. 8784866"
            disabled={importing}
          />
        </div>

        <div className="input-group">
          <label className="input-label">Category (optional)</label>
          <input
            className="input"
            value={category}
            onChange={e => setCategory(e.target.value)}
            placeholder="Tag every imported question with this category"
            disabled={importing}
          />
        </div>

        {result && (
          <div
            className="card"
            style={{ padding: '0.75rem 1rem', fontSize: '0.82rem', color: 'var(--text2)' }}
          >
            <div>Fetched: {result.total_fetched}</div>
            <div>Created: {result.created}</div>
            <div>Updated: {result.updated}</div>
            <div>Skipped: {result.skipped}</div>
            {result.errors?.length > 0 && (
              <div style={{ marginTop: '0.5rem', color: 'var(--text3)' }}>
                {result.errors.slice(0, 5).map((line, i) => (
                  <div key={i}>{line}</div>
                ))}
                {result.errors.length > 5 && (
                  <div>...and {result.errors.length - 5} more</div>
                )}
              </div>
            )}
          </div>
        )}

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
          <button className="btn btn-ghost" onClick={onClose} disabled={importing}>
            Close
          </button>
          <button className="btn btn-primary" onClick={runImport} disabled={importing}>
            {importing ? <Spinner sm /> : 'Import'}
          </button>
        </div>
      </div>
    </Modal>
  )
}

// ============================================================
// QUESTIONS -> EXPORT ROWS
// ============================================================

function questionsToRows(questions) {
  return questions.map(q => ({
    question: q.text || '',
    question_type: q.question_type || 'multiple_choice',
    subject: q.subject || '',
    category: q.category || '',
    difficulty: q.difficulty || '',
    points: q.points != null ? q.points : 1,
    option_a: q.options?.[0] || '',
    option_b: q.options?.[1] || '',
    option_c: q.options?.[2] || '',
    option_d: q.options?.[3] || '',
    correct_option: q.correct_option != null ? q.correct_option : '',
    correct_options: Array.isArray(q.correct_options)
      ? q.correct_options.join(',')
      : '',
    expected_answers: Array.isArray(q.expected_answers)
      ? q.expected_answers.join('|')
      : '',
    tags: Array.isArray(q.tags) ? q.tags.join(',') : '',
    explanation: q.explanation || '',
    case_sensitive: q.case_sensitive ? 'true' : 'false',
    partial_scoring: q.partial_scoring ? 'true' : 'false',
  }))
}

// ============================================================
// DOWNLOAD CSV
// ============================================================

function downloadCSV(questions) {
  if (!questions.length) {
    throw new Error('No questions available to export.')
  }

  const rows = questionsToRows(questions)
  const headers = Object.keys(rows[0])

  const csv = [
    headers.join(','),
    ...rows.map(row =>
      headers
        .map(header => {
          const value = row[header] ?? ''
          const escaped = String(value).replace(/"/g, '""')
          return `"${escaped}"`
        })
        .join(',')
    ),
  ].join('\n')

  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')

  link.href = url
  link.download = `question-bank-${new Date().toISOString().slice(0, 10)}.csv`
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  URL.revokeObjectURL(url)
}

// ============================================================
// DOWNLOAD EXCEL
// ============================================================

function downloadExcel(questions) {
  if (!questions.length) {
    throw new Error('No questions available to export.')
  }

  const rows = questionsToRows(questions)
  const worksheet = XLSX.utils.json_to_sheet(rows)
  const workbook = XLSX.utils.book_new()

  XLSX.utils.book_append_sheet(workbook, worksheet, 'Questions')
  XLSX.writeFile(
    workbook,
    `question-bank-${new Date().toISOString().slice(0, 10)}.xlsx`
  )
}

function parseImportedQuestion(row) {
  const get = (...keys) => {
    for (const key of keys) {
      if (
        row[key] !== undefined &&
        row[key] !== null &&
        String(row[key]).trim() !== ''
      ) {
        return String(row[key]).trim()
      }
    }
    return ''
  }

  const question = get('question', 'text', 'Question')
  if (!question) return null

  const type =
    get('question_type', 'type', 'Question Type') || 'multiple_choice'

  const options = [
    get('option_a', 'A', 'Option A'),
    get('option_b', 'B', 'Option B'),
    get('option_c', 'C', 'Option C'),
    get('option_d', 'D', 'Option D'),
  ].filter(Boolean)

  const correctOptionRaw = get(
    'correct_option',
    'correct_answer',
    'Correct Option'
  )

  let correctOption = null
  if (correctOptionRaw !== '') {
    const value = correctOptionRaw.toUpperCase()
    if (value === 'TRUE') correctOption = 0
    else if (value === 'FALSE') correctOption = 1
    else if (value === 'A') correctOption = 0
    else if (value === 'B') correctOption = 1
    else if (value === 'C') correctOption = 2
    else if (value === 'D') correctOption = 3
    else if (!Number.isNaN(Number(correctOptionRaw))) {
      correctOption = Number(correctOptionRaw)
    }
  }

  // multiple_select: the template writes indices into the SAME
  // correct_answer column, pipe-separated (e.g. "0|1|3") -- not a
  // separate correct_options column. Support both, and both delimiters,
  // so hand-edited files using commas still work too.
  const correctOptionsRaw = get(
    'correct_options',
    'correct_answer',
    'Correct Options'
  )
  let correctOptions = []

  if (correctOptionsRaw) {
    correctOptions = correctOptionsRaw
      .split(/[|,]/)
      .map(val => val.trim())
      .filter(Boolean)
      .map(val => {
        const upper = val.toUpperCase()
        if (upper === 'A') return 0
        if (upper === 'B') return 1
        if (upper === 'C') return 2
        if (upper === 'D') return 3
        return Number(val)
      })
      .filter(val => !Number.isNaN(val))
  }

  // short_answer: accepted answers also live in correct_answer,
  // pipe-separated (e.g. "Paris|paris") -- not a separate
  // expected_answers column.
  const expectedAnswersRaw = get(
    'expected_answers',
    'correct_answer',
    'accepted_answers',
    'Expected Answers'
  )

  const expectedAnswers = expectedAnswersRaw
    ? expectedAnswersRaw
        .split('|')
        .map(val => val.trim())
        .filter(Boolean)
    : []

  // matching: match_pairs is pipe-separated "term:definition" pairs, e.g.
  // "Python:Language|Git:Version Control|Docker:Container". Repeated
  // right-hand definitions are deduped into one option, mirroring the
  // backend's _parse_match_pairs (app/routers/admin.py) and the Matching
  // question editor's own behaviour.
  const matchPairsRaw = get('match_pairs', 'Match Pairs')
  let matchingData = { left: [], right: [], correct_mapping: {} }

  if (matchPairsRaw) {
    const left = []
    const right = []
    const correct_mapping = {}

    matchPairsRaw
      .split('|')
      .map(pair => pair.trim())
      .filter(Boolean)
      .forEach(pair => {
        const sepIndex = pair.indexOf(':')
        if (sepIndex === -1) return
        const term = pair.slice(0, sepIndex).trim()
        const definition = pair.slice(sepIndex + 1).trim()
        if (!term || !definition) return

        left.push(term)
        let rightIndex = right.indexOf(definition)
        if (rightIndex === -1) {
          right.push(definition)
          rightIndex = right.length - 1
        }
        correct_mapping[String(left.length - 1)] = rightIndex
      })

    matchingData = { left, right, correct_mapping }
  }

  const pointsRaw = get('points', 'Points')
  const points = pointsRaw !== '' ? Number(pointsRaw) : 1

  const subject = get('subject', 'Subject')
  const category = get('category', 'Category')
  const difficulty = get('difficulty', 'Difficulty')
  const explanation = get('explanation', 'Explanation')
  const tagsRaw = get('tags', 'Tags')
  const tags = tagsRaw
    ? tagsRaw.split(',').map(t => t.trim()).filter(Boolean)
    : []
  const caseSensitive =
    get('case_sensitive', 'Case Sensitive').toLowerCase() === 'true'
  const partialScoring =
    get('partial_scoring', 'Partial Scoring').toLowerCase() === 'true'

  return {
    text: question,
    question_type: type,
    subject: subject || null,
    category: category || null,
    difficulty: difficulty || null,
    points: Number.isFinite(points) ? points : 1,
    options,
    correct_option: correctOption,
    correct_options: correctOptions,
    expected_answers: expectedAnswers,
    matching_data: matchingData,
    tags,
    explanation: explanation || null,
    case_sensitive: caseSensitive,
    partial_scoring: partialScoring,
  }
}

// ============================================================
// READ CSV / EXCEL
// ============================================================

async function readQuestionFile(file) {
  const extension = file.name.split('.').pop().toLowerCase()

  if (extension === 'csv') {
    const text = await file.text()
    const workbook = XLSX.read(text, { type: 'string' })
    const firstSheet = workbook.Sheets[workbook.SheetNames[0]]
    return XLSX.utils.sheet_to_json(firstSheet, { defval: '' })
  }

  if (extension === 'xlsx' || extension === 'xls') {
    const buffer = await file.arrayBuffer()
    const workbook = XLSX.read(buffer, { type: 'array' })
    const firstSheet = workbook.Sheets[workbook.SheetNames[0]]
    return XLSX.utils.sheet_to_json(firstSheet, { defval: '' })
  }

  throw new Error('Only CSV, XLS and XLSX files are supported.')
}

// ============================================================
// MAIN QUESTION BANK
// ============================================================

export default function QuestionBank({ onBack }) {
  const { token } = useAuth()
  const toast = useToast()

  const [questions, setQuestions] = useState([])
  const [loading, setLoading] = useState(true)
  const [search, setSearch] = useState('')
  const [filterSubject, setFilterSubject] = useState('All')
  const [filterDifficulty, setFilterDifficulty] = useState('All')
  const [filterType, setFilterType] = useState('All')
  const [showAdd, setShowAdd] = useState(false)
  const [showMpcashewsImport, setShowMpcashewsImport] = useState(false)
  const [editQ, setEditQ] = useState(null)
  const [deleting, setDeleting] = useState(null)
  const [selected, setSelected] = useState(() => new Set())
  const [bulkDeleting, setBulkDeleting] = useState(false)
  const [importing, setImporting] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [downloadingTemplate, setDownloadingTemplate] = useState(false)
  const [importInputKey, setImportInputKey] = useState(0)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)

  // LOAD ALL QUESTIONS
  // GET /admin/question-bank paginates server-side (limit defaults to 50)
  // -- a bank with more than 50 questions (e.g. after a large import) would
  // otherwise silently show only the most recent 50. Page through with a
  // large limit until a short page tells us we've reached the end.
  const loadQuestions = useCallback(async () => {
    if (!token) return
    setLoading(true)

    try {
      const PAGE_SIZE = 200
      let offset = 0
      let all = []
      for (;;) {
        const data = await api.questionBank(token, `?limit=${PAGE_SIZE}&offset=${offset}`)
        const page = Array.isArray(data) ? data : data?.questions || []
        all = all.concat(page)
        if (page.length < PAGE_SIZE) break
        offset += PAGE_SIZE
      }
      setQuestions(all)
    } catch (error) {
      toast(error.message || 'Unable to load question bank', 'error')
    } finally {
      setLoading(false)
    }
  }, [token, toast])

  useEffect(() => {
    loadQuestions()
  }, [loadQuestions])

  // DOWNLOAD IMPORT TEMPLATE
  const downloadTemplate = async () => {
    setDownloadingTemplate(true)

    try {
      const blob = await api.downloadBankQuestionImportTemplate(token)
      const csvText = await blob.text()

      downloadCsvAsXlsx(
        csvText,
        'question_import_template.xlsx',
        'Questions'
      )

      toast('Question import template downloaded.', 'success')
    } catch (error) {
      toast(
        error.message || 'Unable to download question import template.',
        'error'
      )
    } finally {
      setDownloadingTemplate(false)
    }
  }

  // DELETE QUESTION
  const deleteQuestion = async id => {
    const confirmed = window.confirm(
      'Delete this question permanently? This will remove it from every quiz that uses it.'
    )

    if (!confirmed) return

    setDeleting(id)

    try {
      await api.deleteQuestion(token, id)
      setQuestions(current => current.filter(q => q.id !== id))
      toast('Question deleted', 'success')
    } catch (error) {
      toast(error.message || 'Unable to delete question', 'error')
    } finally {
      setDeleting(null)
    }
  }

  // SELECTION HELPERS
  const toggleSelect = id => {
    setSelected(current => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const toggleSelectAllVisible = () => {
    setSelected(current => {
      const visibleIds = filteredQuestions.map(q => q.id)
      const allSelected = visibleIds.length > 0 && visibleIds.every(id => current.has(id))
      if (allSelected) {
        const next = new Set(current)
        visibleIds.forEach(id => next.delete(id))
        return next
      }
      return new Set([...current, ...visibleIds])
    })
  }

  const clearSelection = () => setSelected(new Set())

  // BULK DELETE
  const bulkDeleteSelected = async () => {
    const ids = [...selected]
    if (!ids.length) return

    const confirmed = window.confirm(
      `Delete ${ids.length} question${ids.length === 1 ? '' : 's'} permanently? This will remove ${
        ids.length === 1 ? 'it' : 'them'
      } from every quiz that uses ${ids.length === 1 ? 'it' : 'them'}.`
    )
    if (!confirmed) return

    setBulkDeleting(true)
    try {
      const result = await api.bulkDeleteQuestions(token, ids)
      setQuestions(current => current.filter(q => !ids.includes(q.id)))
      clearSelection()
      if (result?.not_found?.length) {
        toast(
          `${result.deleted} deleted, ${result.not_found.length} could not be found.`,
          result.deleted > 0 ? 'success' : 'error'
        )
      } else {
        toast(`${result?.deleted ?? ids.length} question${(result?.deleted ?? ids.length) === 1 ? '' : 's'} deleted`, 'success')
      }
    } catch (error) {
      toast(error.message || 'Unable to delete selected questions', 'error')
    } finally {
      setBulkDeleting(false)
    }
  }

  // IMPORT CSV / EXCEL
  const importQuestions = async event => {
    const file = event.target.files?.[0]
    if (!file) return

    setImporting(true)

    try {
      const rows = await readQuestionFile(file)

      if (!rows.length) {
        throw new Error('The selected file is empty.')
      }

      let successCount = 0
      let failedCount = 0

      for (const row of rows) {
        try {
          const question = parseImportedQuestion(row)

          if (!question) {
            failedCount++
            continue
          }

          await api.addBankQuestion(token, question)
          successCount++
        } catch (error) {
          console.error('Import question error:', error)
          failedCount++
        }
      }

      await loadQuestions()

      if (failedCount === 0) {
        toast(
          `${successCount} question${
            successCount === 1 ? '' : 's'
          } imported successfully.`,
          'success'
        )
      } else {
        toast(
          `${successCount} imported, ${failedCount} failed.`,
          successCount > 0 ? 'success' : 'error'
        )
      }
    } catch (error) {
      toast(error.message || 'Unable to import questions.', 'error')
    } finally {
      setImporting(false)
      setImportInputKey(current => current + 1)
    }
  }

  // FILTER OPTIONS
  const subjects = useMemo(() => {
    return [
      'All',
      ...new Set(questions.map(q => q.subject).filter(Boolean)),
    ]
  }, [questions])

  const difficulties = useMemo(() => {
    return [
      'All',
      ...new Set(questions.map(q => q.difficulty).filter(Boolean)),
    ]
  }, [questions])

  const questionTypes = useMemo(() => {
    return [
      'All',
      ...new Set(
        questions
          .map(q => q.question_type || 'multiple_choice')
          .filter(Boolean)
      ),
    ]
  }, [questions])

  // FILTER QUESTIONS
  const filteredQuestions = useMemo(() => {
    const term = search.trim().toLowerCase()

    return questions.filter(q => {
      const text = String(q.text || '').toLowerCase()
      const category = String(q.category || '').toLowerCase()

      const matchesSearch =
        !term || text.includes(term) || category.includes(term)

      const matchesSubject =
        filterSubject === 'All' || q.subject === filterSubject

      const matchesDifficulty =
        filterDifficulty === 'All' || q.difficulty === filterDifficulty

      const matchesType =
        filterType === 'All' ||
        (q.question_type || 'multiple_choice') === filterType

      return (
        matchesSearch && matchesSubject && matchesDifficulty && matchesType
      )
    })
  }, [questions, search, filterSubject, filterDifficulty, filterType])

  const categories = useMemo(() => {
    return [...new Set(questions.map(q => q.category).filter(Boolean))]
  }, [questions])

  // PAGINATION (client-side, over the already-filtered set) -- keeps
  // search/filter/select-all operating on the full matching set, while
  // only rendering one page's worth of cards at a time.
  const totalPages = Math.max(1, Math.ceil(filteredQuestions.length / pageSize))

  useEffect(() => {
    setPage(1)
  }, [search, filterSubject, filterDifficulty, filterType, pageSize])

  useEffect(() => {
    if (page > totalPages) setPage(totalPages)
  }, [page, totalPages])

  const pagedQuestions = useMemo(() => {
    const start = (page - 1) * pageSize
    return filteredQuestions.slice(start, start + pageSize)
  }, [filteredQuestions, page, pageSize])

  const handleExportCSV = () => {
    try {
      setExporting(true)
      downloadCSV(filteredQuestions)
      toast('Questions exported as CSV.', 'success')
    } catch (error) {
      toast(error.message || 'Unable to export CSV.', 'error')
    } finally {
      setExporting(false)
    }
  }

  const handleExportExcel = () => {
    try {
      setExporting(true)
      downloadExcel(filteredQuestions)
      toast('Questions exported as Excel.', 'success')
    } catch (error) {
      toast(error.message || 'Unable to export Excel.', 'error')
    } finally {
      setExporting(false)
    }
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
            Question Bank
          </h1>
          <p className="page-sub" style={{ marginTop: '0.25rem' }}>
            All questions created by you
          </p>
        </div>

        {/* ACTIONS */}
        <div
          style={{
            marginLeft: 'auto',
            display: 'flex',
            gap: '0.75rem',
            alignItems: 'center',
            flexWrap: 'wrap',
          }}
        >
          <TourButton steps={questionBankTutorialSteps} storageKey="cm_question_bank_tour_seen_v1" />

          <div
            data-tutorial-id="qb-actions"
            style={{
              display: 'flex',
              gap: '0.5rem',
              flexWrap: 'wrap',
            }}
          >
          <input
            key={importInputKey}
            id="question-bank-import"
            type="file"
            accept=".csv,.xlsx,.xls"
            onChange={importQuestions}
            style={{ display: 'none' }}
          />

          <label
            htmlFor="question-bank-import"
            className="btn btn-ghost"
            style={{
              cursor: importing ? 'not-allowed' : 'pointer',
              opacity: importing ? 0.6 : 1,
              pointerEvents: importing ? 'none' : 'auto',
            }}
          >
            {importing ? 'Importing...' : '↑ Import CSV / Excel'}
          </label>

          <button className="btn btn-ghost" onClick={downloadTemplate}>
            {downloadingTemplate ? 'Downloading...' : '↓ Template'}
          </button>

          <button className="btn btn-ghost" onClick={() => setShowMpcashewsImport(true)}>
            ↑ Import from mpcashews
          </button>

          <button
            className="btn btn-ghost"
            onClick={handleExportCSV}
            disabled={exporting || filteredQuestions.length === 0}
          >
            ↓ CSV
          </button>

          <button
            className="btn btn-ghost"
            onClick={handleExportExcel}
            disabled={exporting || filteredQuestions.length === 0}
          >
            ↓ Excel
          </button>

          <button className="btn btn-primary" onClick={() => setShowAdd(true)}>
            + Add Question
          </button>

          {selected.size > 0 && (
            <button
              className="btn btn-danger"
              onClick={bulkDeleteSelected}
              disabled={bulkDeleting}
            >
              {bulkDeleting ? <Spinner sm /> : `🗑 Delete Selected (${selected.size})`}
            </button>
          )}
          </div>
        </div>
      </div>

      {/* STATISTICS */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))',
          gap: '0.75rem',
          marginBottom: '1.25rem',
        }}
      >
        <div className="card" style={{ padding: '1rem' }}>
          <div
            style={{
              color: 'var(--text3)',
              fontSize: '0.72rem',
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
            }}
          >
            Total Questions
          </div>
          <div
            style={{
              fontSize: '1.5rem',
              fontWeight: 700,
              fontFamily: 'var(--font-head)',
              marginTop: '0.25rem',
            }}
          >
            {questions.length}
          </div>
        </div>

        <div className="card" style={{ padding: '1rem' }}>
          <div
            style={{
              color: 'var(--text3)',
              fontSize: '0.72rem',
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
            }}
          >
            Showing
          </div>
          <div
            style={{
              fontSize: '1.5rem',
              fontWeight: 700,
              fontFamily: 'var(--font-head)',
              marginTop: '0.25rem',
            }}
          >
            {filteredQuestions.length}
          </div>
        </div>
      </div>

      {/* FILTERS */}
      <div className="card" data-tutorial-id="qb-filters" style={{ padding: '1rem', marginBottom: '1.25rem' }}>
        <div
          className="grid grid-cols-1 sm:grid-cols-[minmax(220px,2fr)_repeat(3,minmax(140px,1fr))]"
          style={{
            gap: '0.75rem',
            alignItems: 'end',
          }}
        >
          <div className="input-group">
            <label className="input-label">Search</label>
            <input
              className="input"
              value={search}
              onChange={e => setSearch(e.target.value)}
              placeholder="Search question or category..."
            />
          </div>

          <Select
            label="Subject"
            value={filterSubject}
            onChange={setFilterSubject}
            options={subjects.map(value => ({
              value,
              label: value,
            }))}
          />

          <Select
            label="Difficulty"
            value={filterDifficulty}
            onChange={setFilterDifficulty}
            options={difficulties.map(value => ({
              value,
              label:
                value === 'All'
                  ? value
                  : value.charAt(0).toUpperCase() + value.slice(1),
            }))}
          />

          <Select
            label="Type"
            value={filterType}
            onChange={setFilterType}
            options={questionTypes.map(value => ({
              value,
              label:
                value === 'All' ? value : questionTypeLabel(value),
            }))}
          />
        </div>
      </div>

      {/* SELECT ALL / BULK BAR */}
      {!loading && filteredQuestions.length > 0 && (
        <div
          data-tutorial-id="qb-bulk-select"
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '0.625rem',
            marginBottom: '0.75rem',
          }}
        >
          <label
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '0.5rem',
              fontSize: '0.8rem',
              color: 'var(--text3)',
              cursor: 'pointer',
            }}
          >
            <input
              type="checkbox"
              checked={
                filteredQuestions.length > 0 &&
                filteredQuestions.every(q => selected.has(q.id))
              }
              onChange={toggleSelectAllVisible}
            />
            Select all {filteredQuestions.length} matching
          </label>

          {selected.size > 0 && (
            <button className="btn btn-ghost btn-sm" onClick={clearSelection}>
              Clear selection ({selected.size})
            </button>
          )}
        </div>
      )}

      {/* PAGINATION */}
      {!loading && filteredQuestions.length > pageSize && (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '0.75rem',
            marginBottom: '0.875rem',
          }}
        >
          <div style={{ fontSize: '0.8rem', color: 'var(--text3)' }}>
            Showing {(page - 1) * pageSize + 1}–{Math.min(page * pageSize, filteredQuestions.length)} of {filteredQuestions.length}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <Select
              value={String(pageSize)}
              onChange={value => setPageSize(Number(value))}
              options={[10, 20, 50, 100].map(size => ({
                value: String(size),
                label: `${size} / page`,
              }))}
            />

            <button
              className="btn btn-ghost btn-sm"
              onClick={() => setPage(p => Math.max(1, p - 1))}
              disabled={page <= 1}
            >
              ← Prev
            </button>

            <span style={{ fontSize: '0.8rem', color: 'var(--text3)', padding: '0 0.25rem' }}>
              Page {page} of {totalPages}
            </span>

            <button
              className="btn btn-ghost btn-sm"
              onClick={() => setPage(p => Math.min(totalPages, p + 1))}
              disabled={page >= totalPages}
            >
              Next →
            </button>
          </div>
        </div>
      )}

      {/* QUESTIONS */}
      <div data-tutorial-id="qb-list">
      {loading ? (
        <Loading />
      ) : filteredQuestions.length === 0 ? (
        <div
          className="card"
          style={{
            textAlign: 'center',
            padding: '4rem 2rem',
          }}
        >
          <div style={{ fontSize: '3rem', marginBottom: '1rem' }}>📝</div>
          <div
            style={{
              fontSize: '1.1rem',
              color: 'var(--text2)',
              marginBottom: '0.5rem',
            }}
          >
            {questions.length === 0
              ? 'Question Bank is empty'
              : 'No questions found'}
          </div>
          <div
            style={{
              fontSize: '0.875rem',
              color: 'var(--text3)',
              marginBottom: '1.5rem',
            }}
          >
            {questions.length === 0
              ? 'Create your first question.'
              : 'Try changing your filters or search.'}
          </div>
          {questions.length === 0 && (
            <button className="btn btn-primary" onClick={() => setShowAdd(true)}>
              + Add Question
            </button>
          )}
        </div>
      ) : (
        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            gap: '0.875rem',
          }}
        >
          {pagedQuestions.map((q, pageIndex) => {
            const index = (page - 1) * pageSize + pageIndex
            return (
            <div
              key={q.id}
              className="card fade-up"
              style={{
                padding: '1.25rem',
                animationDelay: `${pageIndex * 0.02}s`,
              }}
            >
              <div
                style={{
                  display: 'flex',
                  gap: '0.75rem',
                  alignItems: 'flex-start',
                }}
              >
                <input
                  type="checkbox"
                  checked={selected.has(q.id)}
                  onChange={() => toggleSelect(q.id)}
                  style={{ marginTop: '0.3rem', flexShrink: 0, cursor: 'pointer' }}
                />

                <div style={{ flex: 1, minWidth: 0 }}>
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '0.5rem',
                      marginBottom: '0.5rem',
                      flexWrap: 'wrap',
                    }}
                  >
                    <span
                      style={{
                        fontSize: '0.72rem',
                        color: 'var(--text3)',
                        fontWeight: 600,
                        letterSpacing: '0.05em',
                      }}
                    >
                      #{index + 1}
                    </span>

                    <span className="badge badge-gray">
                      {questionTypeLabel(q.question_type || 'multiple_choice')}
                    </span>

                    {q.subject && (
                      <span className="badge badge-gray">{q.subject}</span>
                    )}

                    {q.category && (
                      <span className="badge badge-gray">{q.category}</span>
                    )}

                    {q.difficulty && <DiffBadge level={q.difficulty} />}

                    {q.points != null && (
                      <span
                        style={{
                          fontSize: '0.68rem',
                          color: 'var(--text3)',
                        }}
                      >
                        {q.points} pt{q.points === 1 ? '' : 's'}
                      </span>
                    )}

                    {q.is_active === false && (
                      <span className="badge badge-gray">Inactive</span>
                    )}
                  </div>

                  <QuestionText
                    text={q.text}
                    className="question-list-body"
                  />

                  {q.image_url && (
                    <img
                      src={q.image_url}
                      alt="Question"
                      style={{
                        display: 'block',
                        maxWidth: '100%',
                        maxHeight: 240,
                        objectFit: 'contain',
                        borderRadius: 8,
                        marginTop: '0.75rem',
                        marginBottom: '0.75rem',
                      }}
                    />
                  )}

                  <QuestionSummary q={q} />

                  {q.explanation && (
                    <div
                      style={{
                        marginTop: '0.625rem',
                        padding: '0.5rem 0.75rem',
                        background: 'var(--bg3)',
                        borderRadius: 6,
                        fontSize: '0.8rem',
                        color: 'var(--text3)',
                        borderLeft: '2px solid var(--accent)',
                      }}
                    >
                      💡 {q.explanation}
                    </div>
                  )}
                </div>
              </div>

              <div
                data-tutorial-id="qb-row-actions"
                style={{
                  display: 'flex',
                  justifyContent: 'flex-end',
                  gap: '0.5rem',
                  marginTop: '0.875rem',
                  paddingTop: '0.75rem',
                  borderTop: '1px solid var(--border)',
                }}
              >
                <button
                  className="btn btn-ghost btn-sm"
                  onClick={() => setEditQ(q)}
                >
                  Edit
                </button>

                <button
                  className="btn btn-danger btn-sm"
                  onClick={() => deleteQuestion(q.id)}
                  disabled={deleting === q.id}
                >
                  {deleting === q.id ? <Spinner sm /> : 'Delete'}
                </button>
              </div>
            </div>
            )
          })}
        </div>
      )}
      </div>

      {/* ADD / EDIT MODAL */}
      {(showAdd || editQ) && (
        <QuestionBankModal
          editQ={editQ}
          token={token}
          toast={toast}
          categories={categories}
          onClose={() => {
            setShowAdd(false)
            setEditQ(null)
          }}
          onSaved={() => {
            setShowAdd(false)
            setEditQ(null)
            loadQuestions()
          }}
        />
      )}

      {/* MPCASHEWS IMPORT MODAL */}
      {showMpcashewsImport && (
        <MpcashewsImportModal
          token={token}
          toast={toast}
          onClose={() => setShowMpcashewsImport(false)}
          onImported={loadQuestions}
        />
      )}
    </div>
  )
}