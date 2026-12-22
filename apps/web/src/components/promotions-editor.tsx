'use client'

import { FormEvent, useEffect, useState } from 'react'
import { ApiError, apiFetch } from '@/lib/api'
import { useActiveSite } from '@/components/ActiveSite'
import { siteApiPath } from '@/lib/site'
import { ActionRow, Field, Panel, StatusBanner } from '@/components/ui'
import { MediaPicker } from '@/components/media-picker'
import { useEditorChrome } from '@/components/EditorChrome'
import {
  preparePromotionPayload,
  promotionSaveError,
  type PromotionPayload,
} from '@/lib/promotion-payload'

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

/** ISO → value for `<input type="datetime-local">` in local timezone. */
function toDatetimeLocal(iso: string): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** datetime-local value → ISO for API. */
function fromDatetimeLocal(value: string): string {
  if (!value) return new Date().toISOString()
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return new Date().toISOString()
  return date.toISOString()
}

function formatUntilShort(iso: string | undefined): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `до ${pad(date.getDate())}.${pad(date.getMonth() + 1)}`
}

export function PromotionsEditor() {
  const { siteKey } = useActiveSite()
  const { register, unregister } = useEditorChrome()
  const [entries, setEntries] = useState<Entry[]>([])
  const [entry, setEntry] = useState<Entry | null>(null)
  const [form, setForm] = useState<PromotionPayload>(emptyPromotion(1))
  const [baseline, setBaseline] = useState<PromotionPayload>(emptyPromotion(1))
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [tone, setTone] = useState<'info' | 'success' | 'warning' | 'error'>(
    'info',
  )
  const [savedFlash, setSavedFlash] = useState(false)

  const dirty = JSON.stringify(form) !== JSON.stringify(baseline)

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
        const payload = structuredClone(selected.current_revision.payload)
        setEntry(selected)
        setForm(payload)
        setBaseline(structuredClone(payload))
      }
    } else if (loaded[0]?.current_revision && !entry) {
      const payload = structuredClone(loaded[0].current_revision.payload)
      setEntry(loaded[0])
      setForm(payload)
      setBaseline(structuredClone(payload))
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
    const payload = structuredClone(item.current_revision.payload)
    setEntry(item)
    setForm(payload)
    setBaseline(structuredClone(payload))
    setMessage('')
    setSavedFlash(false)
  }

  function createDraft() {
    const maxId = Math.max(
      0,
      ...entries.map((item) => item.current_revision?.payload.id || 0),
    )
    setEntry(null)
    const empty = emptyPromotion(maxId + 1)
    setForm(empty)
    setBaseline(structuredClone(empty))
    setMessage('Новая акция. Номер фиксируется после первого сохранения.')
    setTone('info')
    setSavedFlash(false)
  }

  function setField(key: keyof PromotionPayload, value: string) {
    setForm((current) => ({
      ...current,
      [key]: key === 'id' || key === 'order' ? Number(value) : value,
    }))
    setSavedFlash(false)
  }

  async function saveDraft() {
    if (busy) return false
    const prepared = preparePromotionPayload(form)
    if ('error' in prepared) {
      setTone('error')
      setMessage(prepared.error)
      return false
    }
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
          payload: prepared.payload,
        }),
      })
      await load(form.id)
      setTone('success')
      setSavedFlash(true)
      setMessage(
        `Акция сохранена (черновик #${revision.number}). Опубликуйте через «Публикация».`,
      )
      return true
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
        setMessage(
          err.body?.error?.code === 'schema_validation_failed'
            ? promotionSaveError(
                err.body.error.message,
                err.body.error.details?.fields,
              )
            : err.body?.error?.message || err.message,
        )
      }
      return false
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    register({
      stream: 'content',
      dirty,
      saved: savedFlash && !dirty,
      busy,
      onSave: () => saveDraft(),
    })
    return () => unregister()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dirty, savedFlash, busy, form, entry, siteKey])

  async function save(event: FormEvent) {
    event.preventDefault()
    await saveDraft()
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
      const empty = emptyPromotion(1)
      setForm(empty)
      setBaseline(structuredClone(empty))
      await load()
      setTone('success')
      setMessage('Акция архивирована.')
      setSavedFlash(false)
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
                {formatUntilShort(item.current_revision?.payload.validUntil) ||
                  'Без срока'}
              </div>
            </button>
          ))}
        </div>
        <form onSubmit={save}>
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
            label="Дата начала"
            type="datetime-local"
            value={toDatetimeLocal(form.date)}
            onChange={(value) => setField('date', fromDatetimeLocal(value))}
          />
          <Field
            label="Действует до"
            type="datetime-local"
            value={toDatetimeLocal(form.validUntil)}
            onChange={(value) =>
              setField('validUntil', fromDatetimeLocal(value))
            }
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
          <MediaPicker
            label="Изображение"
            value={form.media}
            onChange={(media) => {
              setForm((current) => ({ ...current, media }))
              setSavedFlash(false)
            }}
          />
          <details className="sites-support">
            <summary>Для поддержки</summary>
            <Field
              label="Номер"
              value={String(form.id)}
              onChange={(value) => !entry && setField('id', value)}
              disabled={Boolean(entry)}
            />
            <Field
              label="Legacy-путь изображения"
              value={form.image}
              onChange={(value) => setField('image', value)}
            />
          </details>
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
