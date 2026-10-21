// Allowlist-based HTML sanitizer for question-body rich text.
//
// Zero dependencies (no DOMPurify etc. to install) — walks the DOM tree
// built by the browser's own DOMParser and drops anything not on the
// allowlist. Used any time admin-authored rich text (QuestionEditor's
// RichTextEditor) is rendered with dangerouslySetInnerHTML, so a
// malicious <script>/onclick/javascript: URL pasted into the editor can
// never execute in a student's or another admin's browser.

const ALLOWED_TAGS = new Set([
  'p', 'br', 'strong', 'b', 'em', 'i', 'u', 's', 'span',
  'ul', 'ol', 'li',
  'table', 'thead', 'tbody', 'tr', 'td', 'th',
  'img', 'a', 'code', 'pre', 'blockquote', 'div',
])

// Attributes allowed per tag. '*' applies to every allowed tag.
const ALLOWED_ATTRS = {
  '*': [],
  img: ['src', 'alt', 'width', 'height'],
  a: ['href', 'target', 'rel'],
  td: ['colspan', 'rowspan'],
  th: ['colspan', 'rowspan'],
}

function isSafeUrl(value) {
  if (!value) return false
  const trimmed = value.trim()
  // Allow http(s), mailto, relative paths/fragments, and data:image/* (the
  // RichTextEditor inlines uploaded images as base64 data URIs since there's
  // no generic body-image upload endpoint on the backend).
  return (
    /^https?:\/\//i.test(trimmed) ||
    /^mailto:/i.test(trimmed) ||
    /^data:image\//i.test(trimmed) ||
    /^[/#.]/.test(trimmed)
  )
}

function sanitizeNode(node, doc) {
  // Text nodes are always safe as-is.
  if (node.nodeType === Node.TEXT_NODE) return node.cloneNode(true)
  if (node.nodeType !== Node.ELEMENT_NODE) return null

  const tag = node.tagName.toLowerCase()
  if (!ALLOWED_TAGS.has(tag)) {
    // Not an allowed element — drop the tag but keep sanitized children
    // (e.g. a stray <font> around real text shouldn't eat the text).
    const frag = doc.createDocumentFragment()
    node.childNodes.forEach(child => {
      const cleaned = sanitizeNode(child, doc)
      if (cleaned) frag.appendChild(cleaned)
    })
    return frag
  }

  const el = doc.createElement(tag)
  const allowed = new Set([...(ALLOWED_ATTRS['*'] || []), ...(ALLOWED_ATTRS[tag] || [])])
  for (const attr of Array.from(node.attributes)) {
    const name = attr.name.toLowerCase()
    if (!allowed.has(name)) continue
    if ((name === 'src' || name === 'href') && !isSafeUrl(attr.value)) continue
    el.setAttribute(name, attr.value)
  }
  if (tag === 'a') {
    // Never let admin-authored content control window.opener.
    el.setAttribute('target', '_blank')
    el.setAttribute('rel', 'noopener noreferrer nofollow')
  }
  node.childNodes.forEach(child => {
    const cleaned = sanitizeNode(child, doc)
    if (cleaned) el.appendChild(cleaned)
  })
  return el
}

export function sanitizeHtml(html) {
  if (!html) return ''
  const parser = new DOMParser()
  const doc = parser.parseFromString(html, 'text/html')
  const container = doc.createElement('div')
  doc.body.childNodes.forEach(child => {
    const cleaned = sanitizeNode(child, doc)
    if (cleaned) container.appendChild(cleaned)
  })
  return container.innerHTML
}

// A question's `text` is HTML (authored via RichTextEditor) once it
// contains a real tag — legacy plain-text questions never do, so they
// keep falling through to QuestionText.jsx's heuristic renderer.
export function looksLikeHtml(text) {
  return typeof text === 'string' && /<[a-z][\s\S]*>/i.test(text)
}
