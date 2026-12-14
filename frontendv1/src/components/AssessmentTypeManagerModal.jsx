'use client'

import { useEffect, useState } from 'react'
import { api } from '../api'
import { Modal, Spinner, Loading } from './Shared'
import EmojiIcon from '@/components/EmojiIcon'
import { appConfirm, appPrompt } from '@/components/AppDialog'

// Admin CRUD for the org's Assessment Type list (CAT1, CAT2, OCR, MODEL,
// TERMINAL, ...) -- see app/models/assessment_type.py /
// app/routers/assessment_types.py. Used from both AdminAiQuestions.jsx and
// AdminAiChat.jsx (each had its own hardcoded ASSESSMENT_TYPES array
// before this existed), via a "Manage" link next to their Assessment Type
// dropdown. onChange(list) is called after every successful mutation so
// the caller can refresh its own dropdown options without a full re-fetch.
export default function AssessmentTypeManagerModal({ token, toast, onClose, onChange }) {
  const [types, setTypes] = useState([])
  const [loading, setLoading] = useState(true)
  const [newName, setNewName] = useState('')
  const [adding, setAdding] = useState(false)
  const [busyId, setBusyId] = useState(null)

  const load = async () => {
    setLoading(true)
    try {
      const list = await api.assessmentTypes(token)
      setTypes(list)
      onChange?.(list)
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [])

  const addType = async () => {
    const name = newName.trim()
    if (!name) return
    setAdding(true)
    try {
      await api.createAssessmentType(token, { name })
      setNewName('')
      toast('Assessment type added', 'success')
      await load()
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setAdding(false)
    }
  }

  const renameType = async (t) => {
    const name = await appPrompt('Assessment type name', t.name)
    if (name === null || !name.trim() || name.trim().toUpperCase() === t.name) return
    setBusyId(t.id)
    try {
      await api.updateAssessmentType(token, t.id, { name: name.trim() })
      toast('Assessment type updated', 'success')
      await load()
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setBusyId(null)
    }
  }

  const deleteType = async (t) => {
    if (!await appConfirm(`Delete assessment type "${t.name}"? Questions/batches already tagged with it keep their label.`)) return
    setBusyId(t.id)
    try {
      await api.deleteAssessmentType(token, t.id)
      toast('Assessment type deleted', 'success')
      await load()
    } catch (e) {
      toast(e.message, 'error')
      setBusyId(null)
    }
  }

  return (
    <Modal title="Manage Assessment Types" onClose={onClose}>
      <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem' }}>
        <input
          className="input"
          style={{ flex: 1 }}
          placeholder="e.g. CAT3"
          value={newName}
          onChange={e => setNewName(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && addType()}
        />
        <button className="btn btn-primary btn-sm" onClick={addType} disabled={adding || !newName.trim()}>
          {adding ? <Spinner sm /> : '+ Add'}
        </button>
      </div>

      {loading ? (
        <Loading />
      ) : types.length === 0 ? (
        <div style={{ fontSize: '0.85rem', color: 'var(--text3)', textAlign: 'center', padding: '1.5rem 0' }}>
          No assessment types yet -- add one above.
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
          {types.map(t => (
            <div key={t.id} className="card" style={{
              padding: '0.625rem 0.875rem', display: 'flex', alignItems: 'center',
              justifyContent: 'space-between', gap: '0.5rem',
            }}>
              <span style={{ fontWeight: 600 }}>{t.name}</span>
              <div style={{ display: 'flex', gap: '0.375rem' }}>
                <button className="btn btn-ghost btn-sm" onClick={() => renameType(t)} disabled={busyId === t.id}><EmojiIcon value="✏️" /></button>
                <button className="btn btn-ghost btn-sm" onClick={() => deleteType(t)} disabled={busyId === t.id}>
                  {busyId === t.id ? <Spinner sm /> : <EmojiIcon value="🗑️" />}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </Modal>
  )
}
