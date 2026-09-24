'use client'

import { FormEvent, useEffect, useState } from 'react'
import { ApiError, apiFetch } from '@/lib/api'
import { useActiveSite } from '@/components/ActiveSite'
import { siteApiPath } from '@/lib/site'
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
  const { siteKey } = useActiveSite()
  const [entries, setEntries] = useState<Entry[]>([])
  const [entry, setEntry] = useState<Entry | null>(null)
  const [form, setForm] = useState<PromotionPayload>(emptyPromotion(1))
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [tone, setTone] = useState<'info' | 'success' | 'warning' | 'error'>(
    'info',
  )

  async function load(selectId?: number) {
    const loaded = await apiFetch<Entry[]>(
      siteApiPath(siteKey, '/promotions'),
    )
    setEntries(loaded)
    if (selectId !== undefined) {
      const selected = loaded.find(
        (item) => item.current_revision?.payload.id === selectId,
      )
      if (selected?.current_revision) {
        setEntry(selected)
        setForm(structuredClone(selected.current_revision.payload))
      }
    } else if (loaded[0]?.current_revision && !entry) {
      setEntry(loaded[0])
      setForm(structuredClone(loaded[0].current_revision.payload))
    }
  }

  useEffect(() => {
    void load().catch((error: Error & { body?: ApiError }) => {
      setTone('error')
      setMessage(error.body?.error?.message || error.message)
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [siteKey])

  function select(item: Entry) {
    if (!item.current_revision) return
    setEntry(item)
    setForm(structuredClone(item.current_revision.payload))
    setMessage('')
  }

  function createDraft() {
    const maxId = Math.max(
      0,
      ...entries.map((item) => item.current_revision?.payload.id || 0),
    )
    setEntry(null)
    setForm(emptyPromotion(maxId + 1))
    setMessage('Новая акция. Номер фиксируется после первого сохранения.')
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
        ? siteApiPath(siteKey, `/promotions/${form.id}/revisions`)
        : siteApiPath(siteKey, '/promotions')
      const revision = await apiFetch<Revision>(path, {
        method: 'POST',
        body: JSON.stringify({
          base_revision_id: entry?.current_revision?.id || null,
          payload: form,
        }),
      })
      await load(form.id)
      setTone('success')
      setMessage(
        `Акция сохранена (черновик #${revision.number}). Опубликуйте через «Публикация».`,
      )
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      if (err.status === 409 && entry) {
        const local = structuredClone(form)
        try {
          const fresh = await apiFetch<Entry>(
            siteApiPath(siteKey, `/promotions/${form.id}`),
          )
          setEntry(fresh)
          setForm(local)
          setTone('warning')
          setMessage(
            'Конфликт: серверная база обновлена, локальная форма сохранена. Проверьте и сохраните снова.',
          )
        } catch {
          setTone('error')
          setMessage(
            'Конфликт версий; не удалось загрузить актуальную базу.',
          )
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
    if (!window.confirm(`Архивировать акцию «${form.title}»?`)) return
    setBusy(true)
    try {
      await apiFetch(
        siteApiPath(siteKey, `/promotions/${form.id}/archive`),
        {
          method: 'POST',
          body: JSON.stringify({
            expected_revision_id: entry.current_revision.id,
          }),
        },
      )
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
    <Panel
      title="Акции"
      lead="Карточки акций. Сохранение — черновик; на сайт — через Публикацию."
      headingId="promotions-heading"
    >
      <div className="sites-toolbar">
        <button type="button" className="btn" onClick={createDraft}>
          Новая акция
        </button>
      </div>
      {message && <StatusBanner tone={tone}>{message}</StatusBanner>}
      <div className="sites-split">
        <div className="sites-picker">
          {entries.length === 0 && (
            <p className="empty-hint" style={{ padding: '0.75rem' }}>
              Акций пока нет
            </p>
          )}
          {entries.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`sites-picker__item${entry?.id === item.id ? ' is-active' : ''}`}
              onClick={() => select(item)}
            >
              <strong>
                {item.current_revision?.payload.title || 'Без названия'}
              </strong>
              <div className="sites-picker__meta">
                #{item.current_revision?.payload.id}
              </div>
            </button>
          ))}
        </div>
        <form onSubmit={save}>
          <Field
            label="Номер"
            value={String(form.id)}
            onChange={(value) => !entry && setField('id', value)}
          />
          <Field
            label="Заголовок"
            value={form.title}
            onChange={(value) => setField('title', value)}
          />
          <Field
            label="Описание"
            value={form.description}
            onChange={(value) => setField('description', value)}
            multiline
          />
          <Field
            label="Дата начала (ISO)"
            value={form.date}
            onChange={(value) => setField('date', value)}
          />
          <Field
            label="Действует до (ISO)"
            value={form.validUntil}
            onChange={(value) => setField('validUntil', value)}
          />
          <Field
            label="Бейдж"
            value={form.badge}
            onChange={(value) => setField('badge', value)}
          />
          <Field
            label="Связанный товар"
            value={form.productName}
            onChange={(value) => setField('productName', value)}
          />
          <Field
            label="Порядок"
            value={String(form.order)}
            onChange={(value) => setField('order', value)}
          />
          <details className="sites-support">
            <summary>Legacy-путь изображения</summary>
            <Field
              label="Путь (старый формат)"
              value={form.image}
              onChange={(value) => setField('image', value)}
            />
          </details>
          <MediaPicker
            label="Изображение"
            value={form.media}
            onChange={(media) =>
              setForm((current) => ({ ...current, media }))
            }
          />
          <ActionRow>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={busy || !form.media}
            >
              {busy ? 'Сохранение…' : 'Сохранить черновик'}
            </button>
            {entry && (
              <button
                type="button"
                className="btn btn-danger"
                disabled={busy}
                onClick={() => void archive()}
              >
                В архив
              </button>
            )}
          </ActionRow>
          {!form.media && (
            <p className="sites-meta">Чтобы сохранить, выберите изображение.</p>
          )}
        </form>
      </div>
    </Panel>
  )
}
