'use client'

import { useEffect, useMemo, useState, useCallback } from 'react'
import * as XLSX from 'xlsx'

import { downloadCsvAsXlsx } from '../../../../utils/csvToXlsx'
import { useAuth } from '../../../../context/AuthContext'
import { useToast } from '../../../../context/ToastContext'
import TourButton from '../../../../components/tutorial/TourButton'
import { questionBankTutorialSteps } from '../../../../components/tutorial/questionBankTutorialSteps'

import {
  Loading,
  DiffBadge,
  Modal,
  Spinner,
  Select,
} from '../../../../components/Shared'

import ImportResult from '@/components/ImportResult'
import QuestionEditor, {
  questionTypeLabel,
} from '../../../../components/QuestionEditor'

import QuestionText, { MathText } from '../../../../components/QuestionText'
import { api } from '../../../../api'
import { usePlatformScope } from '../../../../components/PlatformScope'
import EmojiIcon from '@/components/EmojiIcon'
import { appConfirm, appPrompt } from '@/components/AppDialog'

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
                  lineHeight: 1.7,
                  wordBreak: 'break-word',
                }}
              >
                <MathText text={opt} />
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
                  lineHeight: 1.7,
                  wordBreak: 'break-word',
                }}
              >
                <MathText text={opt} />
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
              <MathText text={answer} />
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
  if ((type === 'essay' || type === 'coding')) {
    return (
      <div
        style={{
          fontSize: '0.8rem',
          color: 'var(--text3)',
          fontStyle: 'italic',
        }}
      >
        Free-text response. Graded manually.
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
            <span style={{ color: 'var(--text2)', lineHeight: 1.7 }}><MathText text={item} /></span>
            <span style={{ color: 'var(--text3)' }}>→</span>
            <span style={{ color: 'var(--accent2)', lineHeight: 1.7 }}>
              {right[correct_mapping[index]] !== undefined ? <MathText text={right[correct_mapping[index]]} /> : '—'}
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
  onRefresh,
}) {
  const [current, setCurrent] = useState(editQ)
  const [pendingFile, setPendingFile] = useState(null)
  const [busy, setBusy] = useState(false)
  const optionKeys = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H']

  const applyResult = res => {
    setCurrent(c => ({ ...c, ...res }))
    onRefresh?.()
  }

  const uploadImage = async (file, optionIndex = null) => {
    if (!file || !current?.id) return
    setBusy(true)
    try {
      const res = optionIndex === null
        ? await api.uploadQuestionImage(token, current.id, file)
        : await api.uploadOptionImage(token, current.id, optionIndex, file)
      applyResult(res)
      toast('Image uploaded', 'success')
    } catch (error) {
      toast(error.message || 'Image upload failed', 'error')
    } finally {
      setBusy(false)
    }
  }

  const removeImage = async (optionIndex = null) => {
    setBusy(true)
    try {
      const res = optionIndex === null
        ? await api.removeQuestionImage(token, current.id)
        : await api.removeOptionImage(token, current.id, optionIndex)
      applyResult(res)
      toast('Image removed', 'success')
    } catch (error) {
      toast(error.message || 'Could not remove image', 'error')
    } finally {
      setBusy(false)
    }
  }

  const submit = async payload => {
    try {
      if (editQ) {
        await api.updateQuestion(token, editQ.id, payload)
        toast('Question updated!', 'success')
      } else {
        const created = await api.addBankQuestion(token, payload)
        if (pendingFile && created?.id) {
          try {
            await api.uploadQuestionImage(token, created.id, pendingFile)
          } catch (error) {
            toast(error.message || 'Question saved, but the image could not be uploaded', 'error')
          }
        }
        toast('Question created!', 'success')
      }

      onSaved()
    } catch (error) {
      toast(error.message || 'Unable to save question', 'error')
    }
  }

  const options = current?.options || []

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

      <div className="qb-images">
        <div className="qs-section-label"><span>Images</span><span className="qs-pill">Optional</span></div>
        {editQ ? (
          <>
            <div className="qb-image-row">
              {current?.image_url && <img src={current.image_url} alt="Question" className="qb-image-preview" />}
              <div className="flex gap-2 flex-wrap">
                <label className="btn btn-ghost btn-sm">
                  {current?.image_url ? 'Replace question image' : 'Upload question image'}
                  <input type="file" accept="image/jpeg,image/png,image/webp,image/gif" style={{ display: 'none' }} disabled={busy}
                    onChange={e => { uploadImage(e.target.files?.[0]); e.target.value = '' }} />
                </label>
                {current?.image_url && (
                  <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => removeImage()}>Remove</button>
                )}
              </div>
            </div>
            {options.length > 0 && (
              <div className="qb-option-images">
                {options.map((_, index) => (
                  <div key={index} className="qb-option-image">
                    <span className="qb-option-key">{optionKeys[index] || index + 1}</span>
                    {current?.option_images?.[index] && <img src={current.option_images[index]} alt={`Option ${optionKeys[index]}`} />}
                    <label className="btn btn-ghost btn-sm">
                      {current?.option_images?.[index] ? 'Replace' : 'Add image'}
                      <input type="file" accept="image/jpeg,image/png,image/webp,image/gif" style={{ display: 'none' }} disabled={busy}
                        onChange={e => { uploadImage(e.target.files?.[0], index); e.target.value = '' }} />
                    </label>
                    {current?.option_images?.[index] && (
                      <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => removeImage(index)}>Remove</button>
                    )}
                  </div>
                ))}
              </div>
            )}
            <p className="qs-help">Image changes are saved straight away. JPEG, PNG, WEBP or GIF.</p>
          </>
        ) : (
          <>
            <div className="qb-image-row">
              {pendingFile && <img src={URL.createObjectURL(pendingFile)} alt="Selected" className="qb-image-preview" />}
              <div className="flex gap-2 flex-wrap">
                <label className="btn btn-ghost btn-sm">
                  {pendingFile ? 'Change question image' : 'Choose question image'}
                  <input type="file" accept="image/jpeg,image/png,image/webp,image/gif" style={{ display: 'none' }}
                    onChange={e => { setPendingFile(e.target.files?.[0] || null); e.target.value = '' }} />
                </label>
                {pendingFile && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setPendingFile(null)}>Remove</button>}
              </div>
            </div>
            <p className="qs-help">The image uploads when you save. To add images to individual options, save the question, then open it with Edit.</p>
          </>
        )}
      </div>
    </Modal>
  )
}

// ============================================================
// NEET TEST LIBRARY IMPORT MODAL
// ============================================================
// Two-step flow: preview (no-write, GET .../import/mpcashews/preview)
// lets the admin see what a real import would do to their bank before
// anything is written; import (POST .../import/mpcashews) then does the
// actual upsert and hands back created_ids/updated_ids so the admin can
// immediately link the results into a quiz, same as any other
// bank-question flow (QuestionBank's existing linkQuestionToQuiz).

function MpcashewsImportModal({ token, toast, onClose, onImported }) {
  const [testId, setTestId] = useState('')
  const [category, setCategory] = useState('')
  const [courseId, setCourseId] = useState('')

  // Search-as-you-type test lookup. Debounced so we're not firing a
  // request per keystroke; searchMpcashewsTests already no-ops server
  // side for queries under 2 chars, this just avoids the extra
  // round-trips while someone is still typing.
  const [searchQuery, setSearchQuery] = useState('')
  const [searching, setSearching] = useState(false)
  const [searchResults, setSearchResults] = useState([])
  const [searchError, setSearchError] = useState('')
  const [selectedTest, setSelectedTest] = useState(null) // { test_id, name } | null
  const [showManualId, setShowManualId] = useState(false)

  useEffect(() => {
    const query = searchQuery.trim()
    if (query.length < 2) {
      setSearchResults([])
      setSearchError('')
      setSearching(false)
      return
    }

    setSearching(true)
    const timer = setTimeout(async () => {
      try {
        const results = await api.searchMpcashewsTests(token, query, courseId.trim() || undefined)
        setSearchResults(results || [])
        setSearchError('')
      } catch (error) {
        // mpcashews has no confirmed "search tests" query yet (see the
        // backend's own search_tests() docstring) -- surface this as an
        // inline note rather than a toast, and let the admin fall back
        // to a raw test ID below rather than getting stuck.
        setSearchResults([])
        setSearchError(error.message || 'Search is unavailable right now')
      } finally {
        setSearching(false)
      }
    }, 350)

    return () => clearTimeout(timer)
  }, [searchQuery, courseId, token])

  const pickTest = (test) => {
    setSelectedTest(test)
    setTestId(test.test_id)
    setSearchQuery(test.name)
    setSearchResults([])
  }

  const clearSelectedTest = () => {
    setSelectedTest(null)
    setTestId('')
    setSearchQuery('')
  }

  const [previewing, setPreviewing] = useState(false)
  const [preview, setPreview] = useState(null)

  const [importing, setImporting] = useState(false)
  const [result, setResult] = useState(null)

  const [quizzes, setQuizzes] = useState([])
  const [selectedQuizId, setSelectedQuizId] = useState('')
  const [linking, setLinking] = useState(false)
  const [linkedCount, setLinkedCount] = useState(0)

  const runPreview = async () => {
    const trimmed = testId.trim()
    if (!trimmed) {
      toast('Search for a test above, or enter a test ID manually', 'error')
      return
    }

    setPreviewing(true)
    setPreview(null)
    setResult(null)

    try {
      const data = await api.previewMpcashewsTest(token, trimmed, courseId.trim() || undefined)
      setPreview(data)
      if (data.total_fetched === 0) {
        toast('returned no questions for that test ID', 'error')
      }
    } catch (error) {
      toast(error.message || 'Unable to preview that test', 'error')
    } finally {
      setPreviewing(false)
    }
  }

  const runImport = async () => {
    const trimmed = testId.trim()
    if (!trimmed) return

    setImporting(true)

    try {
      const data = await api.importMpcashewsTest(token, {
        test_id: trimmed,
        category: category.trim() || undefined,
        course_id: courseId.trim() || undefined,
      })
      setResult(data)
      onImported()

      // Load quizzes lazily, only once there's something to link.
      if ((data.created_ids?.length || 0) + (data.updated_ids?.length || 0) > 0) {
        try {
          const list = await api.adminQuizzes(token)
          setQuizzes(Array.isArray(list) ? list : list?.quizzes || [])
        } catch {
          // Quiz list is a nice-to-have here -- the import itself already
          // succeeded, so don't surface this as an import failure.
        }
      }

      toast(
        `Imported: ${data.created} created, ${data.updated} updated${data.skipped ? `, ${data.skipped} skipped` : ''}`,
        'success'
      )
    } catch (error) {
      toast(error.message || 'Import failed', 'error')
    } finally {
      setImporting(false)
    }
  }

  const linkToQuiz = async () => {
    if (!selectedQuizId || !result) return
    const ids = [...(result.created_ids || []), ...(result.updated_ids || [])]
    if (!ids.length) return

    setLinking(true)
    let linked = 0

    try {
      for (const id of ids) {
        try {
          await api.linkQuestionToQuiz(token, selectedQuizId, id)
          linked++
        } catch (error) {
          console.error('Link question to quiz failed:', id, error)
        }
      }
      setLinkedCount(linked)
      toast(`Linked ${linked} of ${ids.length} question${ids.length === 1 ? '' : 's'} to the quiz`, linked > 0 ? 'success' : 'error')
    } finally {
      setLinking(false)
    }
  }

  const importableCount = preview ? preview.to_create + preview.to_update : 0

  return (
    <Modal title="Import NEET Tests" onClose={onClose} size="wide">
      <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
        <p style={{ margin: 0, fontSize: '0.85rem', lineHeight: 1.5, color: 'var(--text3)' }}>
          Bring ready-made NEET practice questions into your Question Bank. Search the NEET test library, preview
          what will be added, then import. Optionally tag every imported question with a category.
        </p>
        {/* SEARCH / TEST ID */}
        <div
          className="grid grid-cols-1 sm:grid-cols-3"
          style={{ gap: '0.75rem', alignItems: 'start' }}
        >
          <div className="input-group" style={{ position: 'relative' }}>
            <label className="input-label">Search NEET test library</label>

            {selectedTest ? (
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: '0.5rem',
                  padding: '0.5rem 0.75rem',
                  background: 'var(--bg3)',
                  border: '1px solid var(--border)',
                  borderRadius: 8,
                }}
              >
                <span style={{ fontSize: '0.85rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {selectedTest.name} <span style={{ color: 'var(--text3)' }}>(#{selectedTest.test_id})</span>
                </span>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={clearSelectedTest}
                  disabled={previewing || importing}
                >
                  Change
                </button>
              </div>
            ) : (
              <>
                <input
                  className="input"
                  value={searchQuery}
                  onChange={e => setSearchQuery(e.target.value)}
                  placeholder="Type a test name to search..."
                  disabled={previewing || importing}
                  autoComplete="off"
                />

                {searching && (
                  <div style={{ position: 'absolute', right: 10, top: 34 }}>
                    <Spinner sm />
                  </div>
                )}

                {searchResults.length > 0 && (
                  <div
                    style={{
                      position: 'absolute',
                      top: '100%',
                      left: 0,
                      right: 0,
                      zIndex: 20,
                      marginTop: 4,
                      maxHeight: 220,
                      overflowY: 'auto',
                      background: 'var(--card2)',
                      border: '1px solid var(--border)',
                      borderRadius: 8,
                      boxShadow: '0 8px 24px rgba(0,0,0,0.25)',
                    }}
                  >
                    {searchResults.map(t => (
                      <div
                        key={t.test_id}
                        onClick={() => pickTest(t)}
                        style={{
                          padding: '0.5rem 0.75rem',
                          fontSize: '0.82rem',
                          cursor: 'pointer',
                          borderBottom: '1px solid var(--border)',
                        }}
                        onMouseDown={e => e.preventDefault()}
                      >
                        {t.name} <span style={{ color: 'var(--text3)' }}>(#{t.test_id})</span>
                      </div>
                    ))}
                  </div>
                )}

                {!searching && searchQuery.trim().length >= 2 && searchResults.length === 0 && !searchError && (
                  <div style={{ fontSize: '0.72rem', color: 'var(--text3)', marginTop: '0.375rem' }}>
                    No matching tests found.
                  </div>
                )}

                {searchError && (
                  <div style={{ fontSize: '0.72rem', color: '#f87171', marginTop: '0.375rem' }}>
                    Search isn't available right now ({searchError}). Enter the test ID manually below instead.
                  </div>
                )}

                <button
                  type="button"
                  onClick={() => setShowManualId(v => !v)}
                  style={{
                    background: 'none',
                    border: 'none',
                    color: 'var(--text3)',
                    fontSize: '0.72rem',
                    textDecoration: 'underline',
                    cursor: 'pointer',
                    padding: 0,
                    marginTop: '0.375rem',
                  }}
                >
                  {showManualId ? 'Hide manual ID entry' : "Can't find it? Enter test ID manually"}
                </button>

                {showManualId && (
                  <input
                    className="input"
                    value={testId}
                    onChange={e => setTestId(e.target.value)}
                    placeholder="Test ID, e.g. 8784866"
                    disabled={previewing || importing}
                    style={{ marginTop: '0.375rem' }}
                  />
                )}
              </>
            )}
          </div>

          <div className="input-group">
            <label className="input-label">Category (optional)</label>
            <input
              className="input"
              value={category}
              onChange={e => setCategory(e.target.value)}
              placeholder="Tag every imported question"
              disabled={previewing || importing}
            />
          </div>

          <div className="input-group">
            <label className="input-label">Course ID (optional)</label>
            <input
              className="input"
              value={courseId}
              onChange={e => setCourseId(e.target.value)}
              placeholder="Uses the default course"
              disabled={previewing || importing}
            />
          </div>
        </div>

        <div style={{ display: 'flex', gap: '0.5rem' }}>
          <button className="btn btn-ghost" onClick={runPreview} disabled={previewing || importing || !testId.trim()}>
            {previewing ? <Spinner sm /> : 'Preview'}
          </button>

          {preview && (
            <button
              className="btn btn-primary"
              onClick={runImport}
              disabled={importing || importableCount === 0 || !!result}
            >
              {importing ? <Spinner sm /> : `Import ${importableCount} question${importableCount === 1 ? '' : 's'}`}
            </button>
          )}
        </div>

        {/* PREVIEW RESULTS */}
        {preview && !result && (
          <div className="card" style={{ padding: '0.875rem' }}>
            <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', marginBottom: '0.75rem', fontSize: '0.8rem' }}>
              <span>Fetched: <strong>{preview.total_fetched}</strong></span>
              <span style={{ color: 'var(--accent2)' }}>New: <strong>{preview.to_create}</strong></span>
              <span style={{ color: 'var(--text3)' }}>Already imported: <strong>{preview.to_update}</strong></span>
              {preview.invalid > 0 && (
                <span style={{ color: '#f87171' }}>Invalid: <strong>{preview.invalid}</strong></span>
              )}
            </div>

            <div style={{ maxHeight: 320, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
              {preview.questions.map(q => (
                <div
                  key={q.external_id}
                  style={{
                    padding: '0.5rem 0.625rem',
                    background: 'var(--bg3)',
                    border: '1px solid var(--border)',
                    borderRadius: 6,
                    fontSize: '0.8rem',
                  }}
                >
                  <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', marginBottom: '0.25rem' }}>
                    <span className={`badge ${q.valid ? (q.already_imported ? 'badge-gray' : 'badge-easy') : 'badge-hard'}`}>
                      {q.valid ? (q.already_imported ? 'Already imported' : 'New') : `Invalid: ${q.issue}`}
                    </span>
                    {q.exam && <span style={{ color: 'var(--text3)' }}>{q.exam}{q.year ? ` · ${q.year}` : ''}</span>}
                  </div>
                  <div style={{ color: 'var(--text2)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {q.question_text || '(no text)'}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* IMPORT RESULT + LINK TO QUIZ */}
        {result && (
          <div className="card" style={{ padding: '0.875rem' }}>
            <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', marginBottom: '0.75rem', fontSize: '0.8rem' }}>
              <span>Created: <strong>{result.created}</strong></span>
              <span>Updated: <strong>{result.updated}</strong></span>
              {result.skipped > 0 && <span>Skipped: <strong>{result.skipped}</strong></span>}
            </div>

            {result.errors?.length > 0 && (
              <div style={{ fontSize: '0.75rem', color: '#f87171', marginBottom: '0.75rem' }}>
                {result.errors.map((err, i) => <div key={i}>{err}</div>)}
              </div>
            )}

            {(result.created_ids?.length || 0) + (result.updated_ids?.length || 0) > 0 && (
              <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'end', flexWrap: 'wrap' }}>
                <div style={{ minWidth: 220 }}>
                  <Select
                    label="Add these questions to a quiz"
                    value={selectedQuizId}
                    onChange={setSelectedQuizId}
                    options={[
                      { value: '', label: 'Select a quiz...' },
                      ...quizzes.map(quiz => ({ value: String(quiz.id), label: quiz.title || `Quiz #${quiz.id}` })),
                    ]}
                  />
                </div>
                <button
                  className="btn btn-primary"
                  onClick={linkToQuiz}
                  disabled={!selectedQuizId || linking || linkedCount > 0}
                >
                  {linking ? <Spinner sm /> : linkedCount > 0 ? `Linked ${linkedCount}` : 'Link to quiz'}
                </button>
              </div>
            )}
          </div>
        )}

        <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
          <button className="btn btn-ghost" onClick={onClose}>
            {result ? 'Done' : 'Cancel'}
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
  // Super Admin only -- the bank is platform-wide for them by default;
  // this narrows it to one organization or to the public catalog.
  const { scopeControl, applyScope } = usePlatformScope()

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
        // applyScope is a no-op for anyone but a Super Admin -- see
        // components/PlatformScope.jsx.
        const params = applyScope(new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) }))
        const data = await api.questionBank(token, `?${params}`)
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
  }, [token, toast, applyScope])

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
    const confirmed = await appConfirm(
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

    const confirmed = await appConfirm(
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
  const [bankImportResult, setBankImportResult] = useState(null)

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

      const importErrorsList = []
      let rowNumber = 1
      for (const row of rows) {
        rowNumber++
        if (!row || Object.values(row).every(v => String(v ?? '').trim() === '')) continue
        try {
          const question = parseImportedQuestion(row)

          if (!question) {
            failedCount++
            importErrorsList.push({ row: rowNumber, error: 'Missing question text or options' })
            continue
          }

          await api.addBankQuestion(token, question)
          successCount++
        } catch (error) {
          console.error('Import question error:', error)
          failedCount++
          importErrorsList.push({ row: rowNumber, error: error.message || 'Could not import this row' })
        }
      }

      await loadQuestions()
      setBankImportResult({ inserted: successCount, errors: importErrorsList })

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
      <div className="page-header fade-up">
        {onBack && (
          <button className="btn btn-ghost btn-sm" onClick={onBack}>
            ← Back
          </button>
        )}

        <div>
          <h1 className="page-title">Question Bank</h1>
          <p className="page-sub">All questions created by you</p>
        </div>

        {/* ACTIONS */}
        <div className="page-header-actions">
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

          <a className="btn btn-ghost" href="/admin/ai-questions">Generate with AI</a>
          {process.env.NEXT_PUBLIC_ENABLE_NEET_IMPORT === 'true' && (
            <button className="btn btn-ghost" onClick={() => setShowMpcashewsImport(true)}>
              Import NEET tests (experimental)
            </button>
          )}

          {selected.size > 0 && (
            <button
              className="btn btn-danger"
              onClick={bulkDeleteSelected}
              disabled={bulkDeleting}
            >
              {bulkDeleting ? <Spinner sm /> : `Delete Selected (${selected.size})`}
            </button>
          )}
          </div>
        </div>
      </div>

      {/* STATISTICS */}
      {bankImportResult && (
        <div style={{ marginBottom: '1.25rem' }}>
          <ImportResult
            title={bankImportResult.inserted > 0 ? `Imported ${bankImportResult.inserted} question${bankImportResult.inserted === 1 ? '' : 's'}` : 'Import blocked'}
            subtitle={bankImportResult.errors.length
              ? (bankImportResult.inserted > 0 ? `${bankImportResult.errors.length} row${bankImportResult.errors.length === 1 ? ' was' : 's were'} skipped. Details below.` : 'No questions were added. Fix the rows below and upload again.')
              : 'All rows were added to your Question Bank.'}
            errors={bankImportResult.errors}
            successCount={bankImportResult.inserted}
            onDismiss={() => setBankImportResult(null)}
          />
        </div>
      )}

      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))',
          gap: '0.75rem',
          marginBottom: '1.25rem',
        }}
      >
        <div className="stat-card" style={{ borderLeft: '3px solid var(--accent)' }}>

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

        <div className="stat-card" style={{ borderLeft: '3px solid var(--blue)' }}>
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
          className={`grid grid-cols-1 ${scopeControl
            ? 'sm:grid-cols-[minmax(200px,2fr)_repeat(4,minmax(140px,1fr))]'
            : 'sm:grid-cols-[minmax(220px,2fr)_repeat(3,minmax(140px,1fr))]'}`}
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

          {scopeControl}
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
          <div style={{ fontSize: '3rem', marginBottom: '1rem' }}><EmojiIcon value="📝" /></div>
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
                      <MathText text={q.explanation} />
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

      {/* MPCASHEWS IMPORT MODAL */}
      {showMpcashewsImport && (
        <MpcashewsImportModal
          token={token}
          toast={toast}
          onClose={() => setShowMpcashewsImport(false)}
          onImported={loadQuestions}
        />
      )}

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
          onRefresh={loadQuestions}
          onSaved={() => {
            setShowAdd(false)
            setEditQ(null)
            loadQuestions()
          }}
        />
      )}
    </div>
  )
}