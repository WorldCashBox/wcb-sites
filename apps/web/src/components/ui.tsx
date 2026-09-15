import type { CSSProperties, ReactNode } from 'react'

export function PageShell({
  title,
  children,
}: {
  title: string
  children: ReactNode
}) {
  return (
    <main style={styles.main}>
      <header style={styles.header}>
        <p style={styles.brand}>WCB Sites</p>
        <h1 style={styles.title}>{title}</h1>
      </header>
      {children}
    </main>
  )
}

export function StatusBanner({
  tone,
  children,
}: {
  tone: 'info' | 'error' | 'success' | 'warning'
  children: ReactNode
}) {
  const background =
    tone === 'error'
      ? '#fde8e8'
      : tone === 'success'
        ? '#e7f6ed'
        : tone === 'warning'
          ? '#fff6e5'
          : '#eef3f8'
  return <div style={{ ...styles.banner, background }}>{children}</div>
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
    <label style={styles.field}>
      <span style={styles.label}>{label}</span>
      {multiline ? (
        <textarea
          style={styles.textarea}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          rows={3}
        />
      ) : (
        <input
          style={styles.input}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </label>
  )
}

const styles: Record<string, CSSProperties> = {
  main: {
    maxWidth: 720,
    margin: '0 auto',
    padding: '32px 20px 64px',
    fontFamily: '"Segoe UI", "Helvetica Neue", sans-serif',
    color: '#162029',
    background:
      'linear-gradient(180deg, #f4f7fa 0%, #eef2f6 40%, #f7f5f1 100%)',
    minHeight: '100vh',
  },
  header: {
    marginBottom: 24,
  },
  brand: {
    margin: 0,
    fontSize: 13,
    letterSpacing: '0.08em',
    textTransform: 'uppercase',
    color: '#5b6b7c',
  },
  title: {
    margin: '6px 0 0',
    fontSize: 28,
    fontWeight: 650,
  },
  banner: {
    padding: '12px 14px',
    marginBottom: 16,
    borderRadius: 8,
    border: '1px solid rgba(22, 32, 41, 0.08)',
    lineHeight: 1.45,
  },
  field: {
    display: 'flex',
    flexDirection: 'column',
    gap: 6,
    marginBottom: 14,
  },
  label: {
    fontSize: 13,
    color: '#445466',
  },
  input: {
    border: '1px solid #c5d0da',
    borderRadius: 8,
    padding: '10px 12px',
    fontSize: 15,
    background: '#fff',
  },
  textarea: {
    border: '1px solid #c5d0da',
    borderRadius: 8,
    padding: '10px 12px',
    fontSize: 15,
    background: '#fff',
    resize: 'vertical',
  },
}
