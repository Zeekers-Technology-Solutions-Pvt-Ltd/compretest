'use client'

import React from 'react'
import { Select } from './Shared'

/**
 * Drop-in replacement for a native <select>: same props (value, onChange(e),
 * <option> children), but renders the app's own themed dropdown so forms never
 * fall back to the browser's blue system menu.
 */
export default function NativeSelect({
  value, onChange, children, className = '', disabled, name, id, label, placeholder, required, style, title,
}) {
  const options = []
  React.Children.forEach(children, child => {
    if (!child || child.type !== 'option') return
    const text = React.Children.toArray(child.props.children).join('')
    const val = child.props.value !== undefined ? String(child.props.value) : text
    options.push({ value: val, label: text, disabled: child.props.disabled })
  })

  const cleaned = options.filter(o => o.value !== '' || o.label)
  const placeholderOpt = cleaned.find(o => o.value === '')
  const real = cleaned.filter(o => o.value !== '')

  return (
    <Select
      label={label}
      value={value === undefined || value === null ? '' : String(value)}
      options={real}
      placeholder={placeholderOpt?.label || placeholder || 'Select…'}
      disabled={disabled}
      className={className.replace(/\binput\b/g, '').trim()}
      onChange={v => onChange?.({ target: { value: v, name }, currentTarget: { value: v, name } })}
    />
  )
}
