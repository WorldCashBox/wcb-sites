import type { ReactNode } from 'react'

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
}: {
  label: string
  value: string
  onChange: (value: string) => void
  multiline?: boolean
}) {
  return (
    <label className="field">
      {label}
      {multiline ? (
        <textarea
          value={value}
          onChange={(event) => onChange(event.target.value)}
          rows={4}
        />
      ) : (
        <input
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </label>
  )
}

export function Panel({
  title,
  lead,
  children,
  headingId,
  wide = false,
}: {
  title?: string
  lead?: string
  children: ReactNode
  headingId?: string
  wide?: boolean
}) {
  return (
    <section
      className={`sites-panel${wide ? ' sites-panel--wide' : ''}`}
      aria-labelledby={headingId}
    >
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
