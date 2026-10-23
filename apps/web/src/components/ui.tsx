import type { ReactNode } from 'react'
import { Select } from '@/components/Select'

export function StatusBanner({
  tone,
  children,
}: {
  tone: 'info' | 'error' | 'success' | 'warning'
  children: ReactNode
}) {
  return <div className={`notice notice--${tone}`}>{children}</div>
}

export function Field({
  label,
  value,
  onChange,
  multiline = false,
  type = 'text',
  disabled = false,
  min,
  step,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  multiline?: boolean
  type?: string
  disabled?: boolean
  min?: number
  step?: number | 'any'
}) {
  return (
    <label className="field">
      {label}
      {multiline ? (
        <textarea
          value={value}
          onChange={(event) => onChange(event.target.value)}
          rows={4}
          disabled={disabled}
        />
      ) : (
        <input
          type={type}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          disabled={disabled}
          min={min}
          step={step}
        />
      )}
    </label>
  )
}

export function SelectField({
  label,
  value,
  onChange,
  options,
  placeholder,
  disabled = false,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  options: Array<{ value: string; label: string }>
  placeholder?: string
  disabled?: boolean
}) {
  return (
    <label className="field">
      <span>{label}</span>
      <Select
        value={value}
        onChange={onChange}
        options={options}
        placeholder={placeholder || 'Выберите…'}
        disabled={disabled}
        aria-label={label}
      />
    </label>
  )
}

export function Panel({
  title,
  lead,
  children,
  headingId,
}: {
  title?: string
  lead?: string
  children: ReactNode
  headingId?: string
}) {
  return (
    <section className="sites-panel" aria-labelledby={headingId}>
      {title ? (
        <div className="sites-panel__head">
          <h2 id={headingId} className="section-title">
            {title}
          </h2>
          {lead ? <p className="muted sites-panel__lead">{lead}</p> : null}
        </div>
      ) : null}
      {children}
    </section>
  )
}

export function ActionRow({ children }: { children: ReactNode }) {
  return <div className="sites-actions">{children}</div>
}
