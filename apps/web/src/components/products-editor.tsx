'use client'

import { FormEvent, useEffect, useMemo, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { ApiError, apiFetch } from '@/lib/api'
import { useActiveSite } from '@/components/ActiveSite'
import { siteApiPath, siteAppPath } from '@/lib/site'
import {
  ActionRow,
  Field,
  Panel,
  SelectField,
  StatusBanner,
} from '@/components/ui'
import { MediaPicker, type MediaRef } from '@/components/media-picker'
import {
  categoryNameMap,
  type TaxonomyCategory,
  type TaxonomyPayload,
} from '@/lib/slug'
import { useEditorChrome } from '@/components/EditorChrome'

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
  const { register, unregister } = useEditorChrome()

  const [entries, setEntries] = useState<Entry[]>([])
  const [categories, setCategories] = useState<TaxonomyCategory[]>([])
  const [entry, setEntry] = useState<Entry | null>(null)
  const [form, setForm] = useState<ProductPayload>(emptyProduct())
  const [baseline, setBaseline] = useState<ProductPayload>(emptyProduct())
  const [filter, setFilter] = useState('')
  const [categoryFilter, setCategoryFilter] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [tone, setTone] = useState<'info' | 'success' | 'warning' | 'error'>(
    'info',
  )
  const [savedFlash, setSavedFlash] = useState(false)

  const names = useMemo(() => categoryNameMap(categories), [categories])

  const categoryOptions = useMemo(
    () =>
      [...categories]
        .sort((a, b) => a.order - b.order)
        .map((cat) => ({ value: cat.id, label: cat.name })),
    [categories],
  )

  const subcategoryOptions = useMemo(() => {
    const cat = categories.find((item) => item.id === form.category)
    if (!cat) return []
    return [...cat.subcategories]
      .sort((a, b) => a.order - b.order)
      .map((sub) => ({ value: sub.id, label: sub.name }))
  }, [categories, form.category])

  const dirty = JSON.stringify(form) !== JSON.stringify(baseline)

  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase()
    return entries.filter((item) => {
      const payload = item.current_revision?.payload
      if (!payload) return false
      if (categoryFilter && payload.category !== categoryFilter) return false
      if (!q) return true
      const catName = names.get(payload.category) || ''
      return (
        item.entry_key.toLowerCase().includes(q) ||
        payload.name?.toLowerCase().includes(q) ||
        payload.id?.toLowerCase().includes(q) ||
        catName.toLowerCase().includes(q)
      )
    })
  }, [entries, filter, categoryFilter, names])

  function selectInUrl(productId: string | null) {
    const params = new URLSearchParams(searchParams.toString())
    if (productId) params.set('id', productId)
    else params.delete('id')
    const qs = params.toString()
    const base = siteAppPath(siteKey, '/catalog/products')
    router.replace(qs ? `${base}?${qs}` : base)
  }

  async function load(selectId?: string) {
    const [loaded, taxonomy] = await Promise.all([
      apiFetch<Entry[]>(siteApiPath(siteKey, '/products')),
      apiFetch<{ current_revision: { payload: TaxonomyPayload } | null }>(
        siteApiPath(siteKey, '/catalog/taxonomy'),
      ),
    ])
    setEntries(loaded)
    setCategories(taxonomy.current_revision?.payload.categories || [])
    const want = selectId || selectedParam || undefined
    if (want) {
      const selected = loaded.find(
        (item) => item.current_revision?.payload.id === want,
      )
      if (selected?.current_revision) {
        const payload = structuredClone(selected.current_revision.payload)
        setEntry(selected)
        setForm(payload)
        setBaseline(structuredClone(payload))
        return
      }
    }
    if (!want && loaded[0]?.current_revision) {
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

  useEffect(() => {
    if (!selectedParam || entries.length === 0) return
    const selected = entries.find(
      (item) => item.current_revision?.payload.id === selectedParam,
    )
    if (selected?.current_revision && selected.id !== entry?.id) {
      const payload = structuredClone(selected.current_revision.payload)
      setEntry(selected)
      setForm(payload)
      setBaseline(structuredClone(payload))
      setMessage('')
      setSavedFlash(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedParam, entries])

  async function saveDraft() {
    if (busy) return false
    if (!entry && !form.id.trim()) {
      setTone('error')
      setMessage('Укажите код товара перед первым сохранением.')
      return false
    }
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
      setSavedFlash(true)
      setMessage(
        `Товар сохранён (черновик #${revision.number}). Опубликуйте каталог, чтобы увидеть на сайте.`,
      )
      return true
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
            setBaseline(structuredClone(fresh.current_revision.payload))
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
      return false
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    register({
      stream: 'catalog',
      dirty,
      saved: savedFlash && !dirty,
      busy,
      onSave: () => saveDraft(),
    })
    return () => unregister()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dirty, savedFlash, busy, form, entry, siteKey])

  function select(item: Entry) {
    if (!item.current_revision) return
    const payload = structuredClone(item.current_revision.payload)
    setEntry(item)
    setForm(payload)
    setBaseline(structuredClone(payload))
    selectInUrl(item.current_revision.payload.id)
    setMessage('')
    setSavedFlash(false)
  }

  function createDraft() {
    setEntry(null)
    const empty = emptyProduct()
    setForm(empty)
    setBaseline(structuredClone(empty))
    selectInUrl(null)
    setMessage('Новый товар. Код фиксируется после первого сохранения.')
    setTone('info')
    setSavedFlash(false)
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    await saveDraft()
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
      const empty = emptyProduct()
      setForm(empty)
      setBaseline(structuredClone(empty))
      selectInUrl(null)
      await load()
      setTone('success')
      setMessage('Товар архивирован.')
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
          placeholder="Поиск по названию"
        />
        <select
          className="input"
          value={categoryFilter}
          onChange={(event) => setCategoryFilter(event.target.value)}
          aria-label="Фильтр по категории"
        >
          <option value="">Все категории</option>
          {categoryOptions.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <button type="button" className="btn" onClick={createDraft}>
          Новый товар
        </button>
      </div>
      <div className="sites-split">
        <div className="sites-picker">
          {filtered.map((item) => {
            const payload = item.current_revision?.payload
            const catLabel = payload
              ? names.get(payload.category) || payload.category
              : ''
            return (
              <button
                key={item.id}
                type="button"
                className={`sites-picker__item${entry?.id === item.id ? ' is-active' : ''}`}
                onClick={() => select(item)}
              >
                <strong>{payload?.name || 'Без названия'}</strong>
                <div className="sites-picker__meta">{catLabel || 'Без категории'}</div>
              </button>
            )
          })}
        </div>
        <form onSubmit={save}>
          <Field
            label="Название"
            value={form.name}
            onChange={(value) =>
              setForm((current) => ({ ...current, name: value }))
            }
          />
          <SelectField
            label="Категория"
            value={form.category}
            onChange={(value) =>
              setForm((current) => ({
                ...current,
                category: value,
                subcategory: undefined,
              }))
            }
            options={categoryOptions}
            placeholder="Выберите категорию"
          />
          <SelectField
            label="Подкатегория"
            value={form.subcategory || ''}
            onChange={(value) =>
              setForm((current) => ({
                ...current,
                subcategory: value || undefined,
              }))
            }
            options={subcategoryOptions}
            placeholder="Не указана"
            disabled={!form.category}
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
          {entry ? (
            <details className="sites-support">
              <summary>Для поддержки</summary>
              <Field label="Код (id)" value={form.id} onChange={() => {}} disabled />
            </details>
          ) : (
            <Field
              label="Код (id)"
              value={form.id}
              onChange={(value) =>
                setForm((current) => ({ ...current, id: value }))
              }
            />
          )}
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
