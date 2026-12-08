'use client'

import { useEffect, useRef, useState } from 'react'
import { sanitizeHtml } from '../utils/sanitizeHtml'
import EmojiIcon from '@/components/EmojiIcon'

// ─────────────────────────────────────────────────────────────────────────
// Lightweight rich-text editor for question bodies.
//
// Deliberately built on the browser's own contentEditable + execCommand
// instead of pulling in TipTap/ProseMirror/Quill — those need `npm install`
// to run in the deployment environment before they'd work at all, and this
// editor only needs a handful of formatting actions. Everything it produces
// is passed through sanitizeHtml.js before it's ever rendered elsewhere
// (see QuestionText.jsx), so a script tag pasted in here can't execute.
//
// Images are inlined as base64 data URIs directly in the stored HTML —
// there's no generic "upload an image into question body text" endpoint on
// the backend (only the per-question/option image slots), and adding one
// was out of scope for this frontend-only pass. Kept under a size cap so a
// careless paste doesn't blow up the question's stored text.
// ─────────────────────────────────────────────────────────────────────────

const MAX_INLINE_IMAGE_BYTES = 2 * 1024 * 1024 // 2MB — inline body images stay small; use the dedicated question/option image upload for anything larger
const ALLOWED_IMAGE_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp', 'image/gif'])

function ToolbarButton({ label, title, onClick, active }) {
  return (
    <button
      type="button"
      title={title || label}
      // mousedown (not click) so the editor's text selection survives —
      // a click first fires blur/selectionchange and execCommand would
      // then have nothing selected to act on.
      onMouseDown={e => { e.preventDefault(); onClick() }}
      className={`btn btn-ghost btn-sm ${active ? '!bg-white/10 !text-white' : ''}`}
      style={{ minWidth: 32, padding: '0.3rem 0.5rem', fontSize: '0.85rem' }}
    >{label}</button>
  )
}

// Preset display widths (px) offered by the image resize toolbar. `null`
// means "full width" — clear the `width` attribute and let the existing
// `.rich-text-body img { max-width: 100% }` CSS rule size it responsively.
const IMAGE_SIZE_PRESETS = [
  { label: 'S', width: 150 },
  { label: 'M', width: 300 },
  { label: 'L', width: 500 },
  { label: 'Full', width: null },
]

export default function RichTextEditor({ value, onChange, placeholder = 'Write the question students will see...' }) {
  const ref = useRef(null)
  const wrapperRef = useRef(null)
  const [focused, setFocused] = useState(false)
  // Deliberately NOT initialized to `value` — starting it at a sentinel
  // that can't equal any real value forces the sync effect below to run
  // on mount and actually paint the incoming text/HTML into the
  // contentEditable DOM. Initializing this to `value` (the previous code)
  // made the mount-time check `value !== lastValueRef.current` false, so
  // opening "Edit" on an existing question rendered an empty editor even
  // though `value` held the question's real text.
  const lastValueRef = useRef(undefined)
  // Click-to-select image resizing. `selectedImg` holds the actual <img>
  // DOM node (not React state data) so we can mutate its `width`
  // attribute directly — the same node execCommand('insertImage') put in
  // the contentEditable DOM. `imgRect` is the overlay/toolbar position,
  // computed from getBoundingClientRect() rather than storing anything on
  // the element itself, so the selection highlight never leaks a stray
  // class/style attribute into the HTML that gets saved.
  const [selectedImg, setSelectedImg] = useState(null)
  const [imgRect, setImgRect] = useState(null)

  // Only push `value` into the DOM when it changed from *outside* this
  // component (e.g. switching question type resets the form) — otherwise
  // every keystroke would reset the cursor to the start of the field.
  useEffect(() => {
    if (ref.current && value !== lastValueRef.current && value !== ref.current.innerHTML) {
      ref.current.innerHTML = value || ''
      setSelectedImg(null)
      setImgRect(null)
    }
    lastValueRef.current = value
  }, [value])

  const updateImgRect = (img) => {
    if (!img || !wrapperRef.current) { setImgRect(null); return }
    const imgBox = img.getBoundingClientRect()
    const wrapBox = wrapperRef.current.getBoundingClientRect()
    setImgRect({ top: imgBox.top - wrapBox.top, left: imgBox.left - wrapBox.left, width: imgBox.width, height: imgBox.height })
  }

  const handleEditorClick = (e) => {
    if (e.target.tagName === 'IMG') {
      setSelectedImg(e.target)
      updateImgRect(e.target)
    } else if (selectedImg) {
      setSelectedImg(null)
      setImgRect(null)
    }
  }

  const resizeSelectedImage = (width) => {
    if (!selectedImg) return
    if (width) selectedImg.setAttribute('width', String(width))
    else selectedImg.removeAttribute('width')
    selectedImg.removeAttribute('height') // let height follow the aspect ratio
    emit()
    updateImgRect(selectedImg)
  }

  const removeSelectedImage = () => {
    if (!selectedImg) return
    selectedImg.remove()
    emit()
    setSelectedImg(null)
    setImgRect(null)
  }

  const emit = () => {
    if (!ref.current) return
    const html = ref.current.innerHTML === '<br>' ? '' : ref.current.innerHTML
    lastValueRef.current = html
    onChange(html)
  }

  const exec = (command, arg = null) => {
    ref.current?.focus()
    document.execCommand(command, false, arg)
    emit()
  }

  const insertTable = () => {
    const rows = 2, cols = 2
    let html = '<table style="border-collapse:collapse;width:100%;margin:0.5rem 0;">'
    for (let r = 0; r < rows; r++) {
      html += '<tr>'
      for (let c = 0; c < cols; c++) {
        html += '<td style="border:1px solid rgba(255,255,255,0.25);padding:0.4rem 0.6rem;min-width:60px;">&nbsp;</td>'
      }
      html += '</tr>'
    }
    html += '</table><p><br></p>'
    exec('insertHTML', html)
  }

  const addTableRow = () => {
    ref.current?.focus()
    const sel = window.getSelection()
    const node = sel?.anchorNode
    const table = node && (node.nodeType === 1 ? node : node.parentElement)?.closest('table')
    if (!table) return
    const cols = table.rows[0]?.cells.length || 2
    const row = table.insertRow(-1)
    for (let c = 0; c < cols; c++) {
      const cell = row.insertCell(-1)
      cell.style.border = '1px solid rgba(255,255,255,0.25)'
      cell.style.padding = '0.4rem 0.6rem'
      cell.innerHTML = '&nbsp;'
    }
    emit()
  }

  const addTableCol = () => {
    ref.current?.focus()
    const sel = window.getSelection()
    const node = sel?.anchorNode
    const table = node && (node.nodeType === 1 ? node : node.parentElement)?.closest('table')
    if (!table) return
    for (const row of table.rows) {
      const cell = row.insertCell(-1)
      cell.style.border = '1px solid rgba(255,255,255,0.25)'
      cell.style.padding = '0.4rem 0.6rem'
      cell.innerHTML = '&nbsp;'
    }
    emit()
  }

  const insertImage = (file) => {
    if (!file) return
    if (!ALLOWED_IMAGE_TYPES.has(file.type)) return
    if (file.size > MAX_INLINE_IMAGE_BYTES) return
    const reader = new FileReader()
    reader.onload = () => {
      exec('insertImage', reader.result)
      // insertImage's inserted <img> has no explicit sizing — give it a
      // sane default display width via the `width` attribute (not inline
      // style: sanitizeHtml.js only allows src/alt/width/height on <img>,
      // so a style-based size would silently vanish the moment the
      // question is rendered anywhere else). Admins can click the image
      // afterwards to resize it with the toolbar below.
      const imgs = ref.current?.querySelectorAll('img:not([data-sized])') || []
      imgs.forEach(img => {
        img.setAttribute('data-sized', '1')
        if (!img.getAttribute('width')) img.setAttribute('width', '400')
      })
      emit()
    }
    reader.readAsDataURL(file)
  }

  return (
    <div className="rich-text-editor" ref={wrapperRef} style={{ position: 'relative' }}>
      <div
        className="rich-text-toolbar"
        style={{ display: 'flex', flexWrap: 'wrap', gap: '0.25rem', marginBottom: '0.4rem' }}
      >
        <ToolbarButton label="B" title="Bold" onClick={() => exec('bold')} />
        <ToolbarButton label="I" title="Italic" onClick={() => exec('italic')} />
        <ToolbarButton label="U" title="Underline" onClick={() => exec('underline')} />
        <ToolbarButton label="•—" title="Bullet list" onClick={() => exec('insertUnorderedList')} />
        <ToolbarButton label="1—" title="Numbered list" onClick={() => exec('insertOrderedList')} />
        <ToolbarButton label="⊞" title="Insert table" onClick={insertTable} />
        <ToolbarButton label="+row" title="Add table row (cursor must be in a table)" onClick={addTableRow} />
        <ToolbarButton label="+col" title="Add table column (cursor must be in a table)" onClick={addTableCol} />
        <label className="btn btn-ghost btn-sm" style={{ minWidth: 32, padding: '0.3rem 0.5rem', fontSize: '0.85rem', cursor: 'pointer' }} title="Insert image">
          <EmojiIcon value="🖼" />
          <input
            type="file" accept="image/jpeg,image/png,image/webp,image/gif"
            style={{ display: 'none' }}
            onChange={e => { insertImage(e.target.files?.[0]); e.target.value = '' }}
          />
        </label>
        <ToolbarButton label="✕" title="Clear formatting" onClick={() => exec('removeFormat')} />
      </div>

      <div
        ref={ref}
        className="input rich-text-body"
        contentEditable
        suppressContentEditableWarning
        onInput={emit}
        onClick={handleEditorClick}
        onBlur={() => { setFocused(false); emit() }}
        onFocus={() => setFocused(true)}
        onPaste={e => {
          // Strip formatting from pasted content down to plain text, then
          // let the browser insert it — avoids importing an external
          // page's markup (styles, scripts-as-attributes, tracking spans)
          // wholesale into the question body. sanitizeHtml() is still the
          // authoritative guard at render time regardless.
          e.preventDefault()
          const text = e.clipboardData.getData('text/plain')
          document.execCommand('insertText', false, text)
          emit()
        }}
        style={{
          minHeight: 120, maxHeight: 360, overflowY: 'auto',
          resize: 'vertical', whiteSpace: 'pre-wrap',
        }}
        data-placeholder={placeholder}
      />

      {imgRect && (
        <div
          style={{
            position: 'absolute', pointerEvents: 'none', borderRadius: 8,
            top: imgRect.top, left: imgRect.left, width: imgRect.width, height: imgRect.height,
            outline: '2px solid var(--accent)', outlineOffset: 2,
          }}
        />
      )}
      {selectedImg && imgRect && (
        <div
          className="rte-image-toolbar"
          style={{ position: 'absolute', top: Math.max(0, imgRect.top - 38), left: imgRect.left, zIndex: 5 }}
        >
          {IMAGE_SIZE_PRESETS.map(({ label, width }) => {
            const current = selectedImg.getAttribute('width')
            const isActive = width ? current === String(width) : !current
            return (
              <button
                key={label} type="button" title={width ? `Resize to ${width}px` : 'Full width'}
                className={isActive ? 'is-active' : ''}
                onMouseDown={e => e.preventDefault()}
                onClick={() => resizeSelectedImage(width)}
              >{label}</button>
            )
          })}
          <button type="button" title="Remove image" onMouseDown={e => e.preventDefault()} onClick={removeSelectedImage}>✕</button>
        </div>
      )}

      <p style={{ fontSize: '0.7rem', color: 'var(--text3)', marginTop: '0.3rem' }}>
        Formatting is sanitized before it's shown to students — scripts and unsafe links are stripped automatically.
        Click an inserted image to resize or remove it — drag it to reposition within the text.
      </p>
    </div>
  )
}

// Re-exported so callers (e.g. a preview) can reuse the same sanitize pass
// without importing straight from utils/.
export { sanitizeHtml }
