'use client'

import { FormEvent, useEffect, useState } from 'react'
import { ApiError, apiFetch } from '@/lib/api'
import { Field, StatusBanner } from '@/components/ui'

type TaxonomyPayload = {
  categories: Array<{
    id: string
    name: string
    icon: string
    order: number
    subcategories: Array<{ id: string; name: string; order: number }>
  }>
}

type Revision = { id: string; number: number; payload: TaxonomyPayload }
type Entry = {
  id: string
  entry_key: string
  current_revision: Revision | null
}

export function TaxonomyEditor() {
  const [entry, setEntry] = useState<Entry | null>(null)
  const [raw, setRaw] = useState('{"categories":[]}')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [tone, setTone] = useState<'info' | 'success' | 'warning' | 'error'>('info')

  async function load() {
    const loaded = await apiFetch<Entry>('/api/v1/sites/worldcashbox/catalog/taxonomy')
    setEntry(loaded)
    if (loaded.current_revision) {
      setRaw(JSON.stringify(loaded.current_revision.payload, null, 2))
    }
  }

  useEffect(() => {
    void load().catch((error: Error & { body?: ApiError }) => {
      setTone('error')
      setMessage(error.body?.error?.message || error.message)
    })
  }, [])

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setMessage('')
    try {
      const payload = JSON.parse(raw) as TaxonomyPayload
      const revision = await apiFetch<Revision>(
        '/api/v1/sites/worldcashbox/catalog/taxonomy/revisions',
        {
          method: 'POST',
          body: JSON.stringify({
            base_revision_id: entry?.current_revision?.id || null,
            payload,
          }),
        },
      )
      await load()
      setTone('success')
      setMessage(`Taxonomy сохранена как revision #${revision.number}.`)
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      if (err.status === 409) {
        try {
          await load()
          setTone('warning')
          setMessage('Конфликт revision — загружена актуальная taxonomy.')
        } catch {
          setTone('error')
          setMessage(err.body?.error?.message || err.message)
        }
      } else {
        setTone('error')
        setMessage(err.body?.error?.message || err.message)
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <section style={{ marginTop: 40 }} aria-labelledby="taxonomy-heading">
      <h2 id="taxonomy-heading" style={{ fontSize: 20 }}>
        Каталог — taxonomy
      </h2>
      {message ? <StatusBanner tone={tone}>{message}</StatusBanner> : null}
      <form onSubmit={save} style={{ display: 'grid', gap: 12, marginTop: 12 }}>
        <Field
          label="categories JSON"
          value={raw}
          onChange={setRaw}
          multiline
        />
        <button type="submit" style={buttonStyle} disabled={busy}>
          Сохранить taxonomy revision
        </button>
      </form>
    </section>
  )
}

const buttonStyle = {
  border: 'none',
  borderRadius: 8,
  padding: '10px 14px',
  background: '#1f4b6e',
  color: '#fff',
  fontSize: 14,
  cursor: 'pointer',
} as const
