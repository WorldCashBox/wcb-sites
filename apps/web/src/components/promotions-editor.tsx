'use client'

import { FormEvent, useEffect, useState } from 'react'
import { ApiError, apiFetch } from '@/lib/api'
import { ActionRow, Field, Panel, StatusBanner } from '@/components/ui'
import { MediaPicker, type MediaRef } from '@/components/media-picker'

type PromotionPayload = {
  id: number
  title: string
  description: string
  date: string
  validUntil: string
  badge: string
  image: string
  productName: string
  order: number
  media: MediaRef | null
}

type Revision = { id: string; number: number; payload: PromotionPayload }
type Entry = {
  id: string
  entry_key: string
  current_revision: Revision | null
}

function emptyPromotion(nextId: number): PromotionPayload {
  return {
    id: nextId,
    title: '',
    description: '',
    date: new Date().toISOString(),
    validUntil: new Date().toISOString(),
    badge: '',
    image: '',
    productName: '',
    order: 0,
    media: null,
  }
}

export function PromotionsEditor() {
  const [entries, setEntries] = useState<Entry[]>([])
  const [entry, setEntry] = useState<Entry | null>(null)
  const [form, setForm] = useState<PromotionPayload>(emptyPromotion(1))
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [tone, setTone] = useState<'info' | 'success' | 'warning' | 'error'>('info')

  async function load(selectId?: number) {
    const loaded = await apiFetch<Entry[]>('/api/v1/sites/worldcashbox/promotions')
    setEntries(loaded)
    if (selectId !== undefined) {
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
    const maxId = Math.max(0, ...entries.map((item) => item.current_revision?.payload.id || 0))
    setEntry(null)
    setForm(emptyPromotion(maxId + 1))
    setMessage('Новая акция. ID становится стабильным после первого сохранения.')
    setTone('info')
  }

  function setField(key: keyof PromotionPayload, value: string) {
    setForm((current) => ({
      ...current,
      [key]: key === 'id' || key === 'order' ? Number(value) : value,
    }))
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setMessage('')
    try {
      const path = entry
        ? `/api/v1/sites/worldcashbox/promotions/${form.id}/revisions`
        : '/api/v1/sites/worldcashbox/promotions'
      const revision = await apiFetch<Revision>(path, {
        method: 'POST',
        body: JSON.stringify({
          base_revision_id: entry?.current_revision?.id || null,
          payload: form,
        }),
      })
      await load(form.id)
      setTone('success')
      setMessage(`Акция сохранена как revision #${revision.number}.`)
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      if (err.status === 409 && entry) {
        const local = structuredClone(form)
        try {
          const fresh = await apiFetch<Entry>(
            `/api/v1/sites/worldcashbox/promotions/${form.id}`,
          )
          setEntry(fresh)
          setForm(local)
          setTone('warning')
          setMessage('Конфликт revision: серверная база обновлена, локальная форма сохранена. Проверьте и сохраните снова.')
        } catch {
          setTone('error')
          setMessage('Конфликт revision; не удалось загрузить новую серверную базу.')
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
    if (!window.confirm(`Архивировать promotion:${form.id}?`)) return
    setBusy(true)
    try {
      await apiFetch(`/api/v1/sites/worldcashbox/promotions/${form.id}/archive`, {
        method: 'POST',
        body: JSON.stringify({ expected_revision_id: entry.current_revision.id }),
      })
      setEntry(null)
      setForm(emptyPromotion(1))
      await load()
      setTone('success')
      setMessage('Акция архивирована.')
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      setTone('error')
      setMessage(err.body?.error?.message || err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel title="Акции" headingId="promotions-heading">
      <ActionRow>
        <button type="button" className="btn" onClick={createDraft}>
          Новая акция
        </button>
      </ActionRow>
      {entries.length > 0 && (
        <div className="sites-picker">
          {entries.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`sites-picker__item${entry?.id === item.id ? ' is-active' : ''}`}
              onClick={() => select(item)}
            >
              #{item.current_revision?.payload.id} ·{' '}
              {item.current_revision?.payload.title}
            </button>
          ))}
        </div>
      )}
      {message && <StatusBanner tone={tone}>{message}</StatusBanner>}
      <form onSubmit={save}>
        <Field
          label="id (legacy, stable)"
          value={String(form.id)}
          onChange={(value) => !entry && setField('id', value)}
        />
        <Field
          label="title"
          value={form.title}
          onChange={(value) => setField('title', value)}
        />
        <Field
          label="description"
          value={form.description}
          onChange={(value) => setField('description', value)}
          multiline
        />
        <Field
          label="date (ISO 8601)"
          value={form.date}
          onChange={(value) => setField('date', value)}
        />
        <Field
          label="validUntil (ISO 8601)"
          value={form.validUntil}
          onChange={(value) => setField('validUntil', value)}
        />
        <Field
          label="badge"
          value={form.badge}
          onChange={(value) => setField('badge', value)}
        />
        <Field
          label="image (legacy path, preserved)"
          value={form.image}
          onChange={(value) => setField('image', value)}
        />
        <Field
          label="productName"
          value={form.productName}
          onChange={(value) => setField('productName', value)}
        />
        <Field
          label="order"
          value={String(form.order)}
          onChange={(value) => setField('order', value)}
        />
        <MediaPicker
          label="media"
          value={form.media}
          onChange={(media) => setForm((current) => ({ ...current, media }))}
        />
        <ActionRow>
          <button
            type="submit"
            className="btn btn-primary"
            disabled={busy || !form.media}
          >
            {busy ? 'Сохранение…' : 'Сохранить revision акции'}
          </button>
          {entry && (
            <button
              type="button"
              className="btn btn-danger"
              disabled={busy}
              onClick={() => void archive()}
            >
              Архивировать
            </button>
          )}
        </ActionRow>
      </form>
    </Panel>
  )
}
