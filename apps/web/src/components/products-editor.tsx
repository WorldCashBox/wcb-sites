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
import { OfficeCheckbox } from '@/components/OfficeCheckbox'
import { Select } from '@/components/Select'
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
  website_visible: boolean
  current_revision: Revision | null
}

function formatProductCount(count: number) {
  const mod10 = count % 10
  const mod100 = count % 100
  const noun =
    mod10 === 1 && mod100 !== 11
      ? 'товар'
      : mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)
        ? 'товара'
        : 'товаров'
  return `${count} ${noun}`
}

function formatProductCountAfterPreposition(count: number) {
  const mod10 = count % 10
  const mod100 = count % 100
  const noun =
    mod10 >= 1 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)
      ? 'товара'
      : 'товаров'
  return `${count} ${noun}`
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
  const [visibilityFilter, setVisibilityFilter] = useState<'all' | 'visible' | 'hidden'>('all')
  const [visibilityAction, setVisibilityAction] = useState<'show' | 'hide'>('hide')
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())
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
      if (visibilityFilter === 'visible' && !item.website_visible) return false
      if (visibilityFilter === 'hidden' && item.website_visible) return false
      if (!q) return true
      const catName = names.get(payload.category) || ''
      return (
        item.entry_key.toLowerCase().includes(q) ||
        payload.name?.toLowerCase().includes(q) ||
        payload.id?.toLowerCase().includes(q) ||
        catName.toLowerCase().includes(q)
      )
    })
  }, [entries, filter, categoryFilter, visibilityFilter, names])

  const filteredProductIds = useMemo(
    () =>
      filtered.flatMap((item) => {
        const id = item.current_revision?.payload.id
        return id ? [id] : []
      }),
    [filtered],
  )
  const allFilteredSelected =
    filteredProductIds.length > 0 &&
    filteredProductIds.every((id) => selectedIds.has(id))
  const someFilteredSelected =
    filteredProductIds.some((id) => selectedIds.has(id)) && !allFilteredSelected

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

  function toggleProductSelection(productId: string, checked: boolean) {
    setSelectedIds((current) => {
      const next = new Set(current)
      if (checked) next.add(productId)
      else next.delete(productId)
      return next
    })
  }

  function toggleFilteredSelection() {
    setSelectedIds((current) => {
      const next = new Set(current)
      if (allFilteredSelected) {
        filteredProductIds.forEach((id) => next.delete(id))
      } else {
        filteredProductIds.forEach((id) => next.add(id))
      }
      return next
    })
  }

  async function updateWebsiteVisibility() {
    if (busy || dirty || selectedIds.size === 0) return
    const selectedEntries = entries.filter((item) => {
      const id = item.current_revision?.payload.id
      return id ? selectedIds.has(id) : false
    })
    if (selectedEntries.length !== selectedIds.size) {
      setSelectedIds(new Set())
      setTone('warning')
      setMessage('Список изменился. Обновите страницу и выберите товары снова.')
      return
    }

    const websiteVisible = visibilityAction === 'show'
    setBusy(true)
    setMessage('')
    try {
      const result = await apiFetch<{ updated: number; unchanged: number }>(
        siteApiPath(siteKey, '/products/visibility'),
        {
          method: 'POST',
          body: JSON.stringify({
            items: selectedEntries.map((item) => ({
              product_id: item.current_revision!.payload.id,
              expected_revision_id: item.current_revision!.id,
              expected_website_visible: item.website_visible,
              website_visible: websiteVisible,
            })),
          }),
        },
      )
      const selectedProductId = entry?.current_revision?.payload.id
      setSelectedIds(new Set())
      await load(selectedProductId)
      setTone('success')
      setMessage(
        result.updated === 0
          ? 'У выбранных товаров этот статус уже установлен.'
          : `Статус обновлён для ${formatProductCountAfterPreposition(result.updated)}. Опубликуйте каталог и попросите оператора закрепить новую версию, чтобы изменения появились на сайте.`,
      )
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      if (err.status === 409) {
        setSelectedIds(new Set())
        await load(entry?.current_revision?.payload.id)
        setTone('warning')
        setMessage('Карточки изменились. Список обновлён. Выберите товары снова.')
      } else {
        setTone('error')
        setMessage(err.body?.error?.message || err.message)
      }
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    setSelectedIds(new Set())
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
    if (
      form.price !== undefined &&
      (!Number.isFinite(form.price) || form.price < 0)
    ) {
      setTone('error')
      setMessage('Цена должна быть неотрицательным числом.')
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
    setSelectedIds(new Set())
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
      setSelectedIds(new Set())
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
      lead="Новые товары из СБИС скрыты по умолчанию. Чтобы убрать товары категории с сайта, выберите её в фильтре, нажмите «Выбрать все результаты» и примените действие «Скрыть с сайта». После публикации оператор закрепит новую версию на сайте."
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
        <Select
          value={categoryFilter}
          onChange={setCategoryFilter}
          options={[
            { value: '', label: 'Все категории' },
            ...categoryOptions,
          ]}
          placeholder="Все категории"
          aria-label="Фильтр по категории"
        />
        <Select
          value={visibilityFilter}
          onChange={(value) =>
            setVisibilityFilter(value as 'all' | 'visible' | 'hidden')
          }
          options={[
            { value: 'all', label: 'Все товары' },
            { value: 'visible', label: 'Для сайта' },
            { value: 'hidden', label: 'Скрытые' },
          ]}
          placeholder="Все товары"
          aria-label="Фильтр по видимости на сайте"
        />
        <button type="button" className="btn" onClick={createDraft}>
          Новый товар
        </button>
      </div>
      <div className="sites-product-selection">
        <label className="sites-product-selection__select-all">
          <OfficeCheckbox
            checked={allFilteredSelected}
            indeterminate={someFilteredSelected}
            onChange={toggleFilteredSelection}
            disabled={filteredProductIds.length === 0 || busy}
          />
          <span>Выбрать все результаты: {filteredProductIds.length}</span>
        </label>
        <span className="sites-product-selection__count" aria-live="polite">
          Выбрано {formatProductCount(selectedIds.size)}
        </span>
        <div className="sites-product-selection__actions">
          <label className="sites-product-selection__action">
            <span>Для выбранных товаров</span>
            <Select
              value={visibilityAction}
              onChange={(value) => setVisibilityAction(value as 'show' | 'hide')}
              options={[
                { value: 'hide', label: 'Скрыть с сайта' },
                { value: 'show', label: 'Показывать на сайте' },
              ]}
              aria-label="Действие для выбранных товаров"
            />
          </label>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || dirty || selectedIds.size === 0}
            onClick={() => void updateWebsiteVisibility()}
          >
            Применить действие
          </button>
          {selectedIds.size > 0 ? (
            <button
              type="button"
              className="btn btn-ghost"
              disabled={busy}
              onClick={() => setSelectedIds(new Set())}
            >
              Снять выбор
            </button>
          ) : null}
        </div>
        {dirty ? (
          <p className="sites-product-selection__hint">
            Сначала сохраните изменения открытой карточки.
          </p>
        ) : null}
      </div>
      <div className="sites-split">
        <div className="sites-picker">
          {filtered.map((item) => {
            const payload = item.current_revision?.payload
            const catLabel = payload
              ? names.get(payload.category) || payload.category
              : ''
            return (
              <div className="sites-picker__row" key={item.id}>
                <label className="sites-picker__select">
                  <OfficeCheckbox
                    checked={Boolean(payload?.id && selectedIds.has(payload.id))}
                    onChange={(checked) => {
                      if (payload?.id) {
                        toggleProductSelection(payload.id, checked)
                      }
                    }}
                    aria-label={`Выбрать ${payload?.name || payload?.id || 'товар'}`}
                    disabled={busy}
                  />
                </label>
                <button
                  type="button"
                  className={`sites-picker__item${entry?.id === item.id ? ' is-active' : ''}`}
                  onClick={() => select(item)}
                >
                  <strong>{payload?.name || 'Без названия'}</strong>
                  <div className="sites-picker__meta">
                    <span
                      className={`sites-product-visibility${item.website_visible ? ' is-visible' : ''}`}
                    >
                      {item.website_visible ? 'Для сайта' : 'Скрыт'}
                    </span>
                    <span>{catLabel || 'Без категории'}</span>
                  </div>
                </button>
              </div>
            )
          })}
          {filtered.length === 0 ? (
            <p className="empty-hint sites-product-selection__empty">
              По этим условиям товаров нет.
            </p>
          ) : null}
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
            label="Цена"
            type="number"
            min={0}
            step="any"
            value={form.price === undefined ? '' : String(form.price)}
            onChange={(value) => {
              const normalized = value.trim()
              setForm((current) => ({
                ...current,
                price: normalized === '' ? undefined : Number(normalized),
              }))
            }}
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
