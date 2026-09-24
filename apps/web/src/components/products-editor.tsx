'use client'

import { FormEvent, useEffect, useMemo, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { ApiError, apiFetch } from '@/lib/api'
import { useActiveSite } from '@/components/ActiveSite'
import { siteApiPath, siteAppPath } from '@/lib/site'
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
  const { siteKey } = useActiveSite()
  const router = useRouter()
  const searchParams = useSearchParams()
  const selectedParam = searchParams.get('id')

  const [entries, setEntries] = useState<Entry[]>([])
  const [entry, setEntry] = useState<Entry | null>(null)
  const [form, setForm] = useState<ProductPayload>(emptyProduct())
  const [filter, setFilter] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [tone, setTone] = useState<'info' | 'success' | 'warning' | 'error'>(
    'info',
  )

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

  function selectInUrl(productId: string | null) {
    const params = new URLSearchParams(searchParams.toString())
    if (productId) params.set('id', productId)
    else params.delete('id')
    const qs = params.toString()
    const base = siteAppPath(siteKey, '/catalog/products')
    router.replace(qs ? `${base}?${qs}` : base)
  }

  async function load(selectId?: string) {
    const loaded = await apiFetch<Entry[]>(siteApiPath(siteKey, '/products'))
    setEntries(loaded)
    const want = selectId || selectedParam || undefined
    if (want) {
      const selected = loaded.find(
        (item) => item.current_revision?.payload.id === want,
      )
      if (selected?.current_revision) {
        setEntry(selected)
        setForm(structuredClone(selected.current_revision.payload))
        return
      }
    }
    if (!want && loaded[0]?.current_revision) {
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

  useEffect(() => {
    if (!selectedParam || entries.length === 0) return
    const selected = entries.find(
      (item) => item.current_revision?.payload.id === selectedParam,
    )
    if (selected?.current_revision && selected.id !== entry?.id) {
      setEntry(selected)
      setForm(structuredClone(selected.current_revision.payload))
      setMessage('')
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedParam, entries])

  function select(item: Entry) {
    if (!item.current_revision) return
    setEntry(item)
    setForm(structuredClone(item.current_revision.payload))
    selectInUrl(item.current_revision.payload.id)
    setMessage('')
  }

  function createDraft() {
    setEntry(null)
    setForm(emptyProduct())
    selectInUrl(null)
    setMessage('Новый товар. Код (id) фиксируется после первого сохранения.')
    setTone('info')
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setMessage('')
    try {
      const path = entry
        ? siteApiPath(siteKey, `/products/${form.id}/revisions`)
        : siteApiPath(siteKey, '/products')
      const revision = await apiFetch<Revision>(path, {
        method: 'POST',
        body: JSON.stringify({
          base_revision_id: entry?.current_revision?.id || null,
          payload: form,
        }),
      })
      await load(form.id)
      selectInUrl(form.id)
      setTone('success')
      setMessage(
        `Товар сохранён (черновик #${revision.number}). Опубликуйте каталог, чтобы увидеть на сайте.`,
      )
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      if (err.status === 409 && entry) {
        try {
          const fresh = await apiFetch<Entry>(
            siteApiPath(siteKey, `/products/${form.id}`),
          )
          if (fresh.current_revision) {
            setEntry(fresh)
            setForm(structuredClone(fresh.current_revision.payload))
          }
          setTone('warning')
          setMessage(
            'Конфликт: загружена актуальная версия. Проверьте и сохраните снова.',
          )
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
    if (!window.confirm(`Архивировать товар «${form.name || form.id}»?`)) return
    setBusy(true)
    try {
      await apiFetch(siteApiPath(siteKey, `/products/${form.id}/archive`), {
        method: 'POST',
        body: JSON.stringify({
          expected_revision_id: entry.current_revision.id,
        }),
      })
      setEntry(null)
      setForm(emptyProduct())
      selectInUrl(null)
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
      lead={`Всего: ${entries.length}. Сохранение — черновик; на сайт — через Публикацию.`}
      headingId="products-heading"
    >
      {message ? <StatusBanner tone={tone}>{message}</StatusBanner> : null}
      <div className="sites-toolbar">
        <input
          className="input"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
          placeholder="Поиск по коду или названию"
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
              <strong>{item.current_revision?.payload.name || 'Без названия'}</strong>
              <div className="sites-picker__meta">
                {item.current_revision?.payload.id}
              </div>
            </button>
          ))}
        </div>
        <form onSubmit={save}>
          <Field
            label="Код (id)"
            value={form.id}
            onChange={(value) =>
              setForm((current) => ({ ...current, id: value }))
            }
          />
          <Field
            label="Название"
            value={form.name}
            onChange={(value) =>
              setForm((current) => ({ ...current, name: value }))
            }
          />
          <Field
            label="Категория"
            value={form.category}
            onChange={(value) =>
              setForm((current) => ({ ...current, category: value }))
            }
          />
          <Field
            label="Подкатегория"
            value={form.subcategory || ''}
            onChange={(value) =>
              setForm((current) => ({
                ...current,
                subcategory: value || undefined,
              }))
            }
          />
          <Field
            label="Описание"
            value={form.description}
            onChange={(value) =>
              setForm((current) => ({ ...current, description: value }))
            }
            multiline
          />
          <Field
            label="Особенности (по строке)"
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
            label="Главное фото"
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
              Сохранить черновик
            </button>
            {entry ? (
              <button
                type="button"
                className="btn btn-danger"
                disabled={busy}
                onClick={() => void archive()}
              >
                В архив
              </button>
            ) : null}
          </ActionRow>
        </form>
      </div>
    </Panel>
  )
}
