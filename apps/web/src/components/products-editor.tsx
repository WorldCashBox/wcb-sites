'use client'

import { FormEvent, useEffect, useMemo, useState } from 'react'
import { ApiError, apiFetch } from '@/lib/api'
import { ActionRow, Field, Panel, StatusBanner } from '@/components/ui'
import { MediaPicker, type MediaRef } from '@/components/media-picker'

type ProductPayload = {
  id: string
  name: string
  category: string
  subcategory?: string
  description: string
  features: string[]
  gallery: MediaRef[]
  price?: number
  image?: string
  images?: string[]
}

type Revision = { id: string; number: number; payload: ProductPayload }
type Entry = {
  id: string
  entry_key: string
  current_revision: Revision | null
}

function emptyProduct(): ProductPayload {
  return {
    id: '',
    name: '',
    category: '',
    description: '',
    features: [],
    gallery: [],
  }
}

export function ProductsEditor() {
  const [entries, setEntries] = useState<Entry[]>([])
  const [entry, setEntry] = useState<Entry | null>(null)
  const [form, setForm] = useState<ProductPayload>(emptyProduct())
  const [filter, setFilter] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [tone, setTone] = useState<'info' | 'success' | 'warning' | 'error'>('info')

  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase()
    if (!q) return entries
    return entries.filter((item) => {
      const payload = item.current_revision?.payload
      return (
        item.entry_key.toLowerCase().includes(q) ||
        payload?.name?.toLowerCase().includes(q) ||
        payload?.id?.toLowerCase().includes(q)
      )
    })
  }, [entries, filter])

  async function load(selectId?: string) {
    const loaded = await apiFetch<Entry[]>('/api/v1/sites/worldcashbox/products')
    setEntries(loaded)
    if (selectId) {
      const selected = loaded.find(
        (item) => item.current_revision?.payload.id === selectId,
      )
      if (selected?.current_revision) {
        setEntry(selected)
        setForm(structuredClone(selected.current_revision.payload))
      }
    }
  }

  useEffect(() => {
    void load().catch((error: Error & { body?: ApiError }) => {
      setTone('error')
      setMessage(error.body?.error?.message || error.message)
    })
  }, [])

  function select(item: Entry) {
    if (!item.current_revision) return
    setEntry(item)
    setForm(structuredClone(item.current_revision.payload))
    setMessage('')
  }

  function createDraft() {
    setEntry(null)
    setForm(emptyProduct())
    setMessage('Новый товар. id фиксируется после первого сохранения.')
    setTone('info')
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setMessage('')
    try {
      const path = entry
        ? `/api/v1/sites/worldcashbox/products/${form.id}/revisions`
        : '/api/v1/sites/worldcashbox/products'
      const revision = await apiFetch<Revision>(path, {
        method: 'POST',
        body: JSON.stringify({
          base_revision_id: entry?.current_revision?.id || null,
          payload: form,
        }),
      })
      await load(form.id)
      setTone('success')
      setMessage(`Товар сохранён как revision #${revision.number}.`)
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      if (err.status === 409 && entry) {
        try {
          const fresh = await apiFetch<Entry>(
            `/api/v1/sites/worldcashbox/products/${form.id}`,
          )
          if (fresh.current_revision) {
            setEntry(fresh)
            setForm(structuredClone(fresh.current_revision.payload))
          }
          setTone('warning')
          setMessage('Конфликт revision — загружена актуальная версия.')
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

  async function archive() {
    if (!entry?.current_revision || busy) return
    setBusy(true)
    try {
      await apiFetch(`/api/v1/sites/worldcashbox/products/${form.id}/archive`, {
        method: 'POST',
        body: JSON.stringify({
          expected_revision_id: entry.current_revision.id,
        }),
      })
      setEntry(null)
      setForm(emptyProduct())
      await load()
      setTone('success')
      setMessage('Товар архивирован.')
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      setTone('error')
      setMessage(err.body?.error?.message || err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel
      title="Товары"
      lead={`Всего: ${entries.length}. Публичный cutover — Slice 08.`}
      headingId="products-heading"
      wide
    >
      {message ? <StatusBanner tone={tone}>{message}</StatusBanner> : null}
      <div className="sites-toolbar">
        <input
          className="input"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
          placeholder="Фильтр по id/названию"
        />
        <button type="button" className="btn" onClick={createDraft}>
          Новый товар
        </button>
      </div>
      <div className="sites-split">
        <div className="sites-picker">
          {filtered.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`sites-picker__item${entry?.id === item.id ? ' is-active' : ''}`}
              onClick={() => select(item)}
            >
              <strong>{item.current_revision?.payload.id}</strong>
              <div className="sites-picker__meta">
                {item.current_revision?.payload.name}
              </div>
            </button>
          ))}
        </div>
        <form onSubmit={save}>
          <Field
            label="id"
            value={form.id}
            onChange={(value) => setForm((current) => ({ ...current, id: value }))}
          />
          <Field
            label="name"
            value={form.name}
            onChange={(value) =>
              setForm((current) => ({ ...current, name: value }))
            }
          />
          <Field
            label="category"
            value={form.category}
            onChange={(value) =>
              setForm((current) => ({ ...current, category: value }))
            }
          />
          <Field
            label="subcategory"
            value={form.subcategory || ''}
            onChange={(value) =>
              setForm((current) => ({
                ...current,
                subcategory: value || undefined,
              }))
            }
          />
          <Field
            label="description"
            value={form.description}
            onChange={(value) =>
              setForm((current) => ({ ...current, description: value }))
            }
            multiline
          />
          <Field
            label="features (по строке)"
            value={(form.features || []).join('\n')}
            onChange={(value) =>
              setForm((current) => ({
                ...current,
                features: value
                  .split('\n')
                  .map((line) => line.trim())
                  .filter(Boolean),
              }))
            }
            multiline
          />
          <MediaPicker
            label="gallery[0]"
            value={form.gallery?.[0] || null}
            onChange={(media) =>
              setForm((current) => ({
                ...current,
                gallery: media ? [media] : [],
              }))
            }
          />
          <ActionRow>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              Сохранить revision
            </button>
            {entry ? (
              <button
                type="button"
                className="btn btn-danger"
                disabled={busy}
                onClick={archive}
              >
                Архив
              </button>
            ) : null}
          </ActionRow>
        </form>
      </div>
    </Panel>
  )
}
