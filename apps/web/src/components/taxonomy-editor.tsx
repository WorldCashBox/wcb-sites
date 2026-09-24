'use client'

import { FormEvent, useEffect, useState } from 'react'
import { ApiError, apiFetch } from '@/lib/api'
import { useActiveSite } from '@/components/ActiveSite'
import { siteApiPath } from '@/lib/site'
import { ActionRow, Field, Panel, StatusBanner } from '@/components/ui'

type Subcategory = { id: string; name: string; order: number }
type Category = {
  id: string
  name: string
  icon: string
  order: number
  subcategories: Subcategory[]
}
type TaxonomyPayload = { categories: Category[] }
type Revision = { id: string; number: number; payload: TaxonomyPayload }
type Entry = {
  id: string
  entry_key: string
  current_revision: Revision | null
}

function emptyCategory(order: number): Category {
  return {
    id: '',
    name: '',
    icon: '',
    order,
    subcategories: [],
  }
}

export function TaxonomyEditor() {
  const { siteKey } = useActiveSite()
  const [entry, setEntry] = useState<Entry | null>(null)
  const [categories, setCategories] = useState<Category[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [tone, setTone] = useState<'info' | 'success' | 'warning' | 'error'>(
    'info',
  )
  const [showRaw, setShowRaw] = useState(false)
  const [raw, setRaw] = useState('{"categories":[]}')

  const selected =
    categories.find((item) => item.id === selectedId) ||
    (selectedId === '__new__'
      ? categories.find((item) => !item.id && item.name === '')
      : null) ||
    null

  async function load() {
    const loaded = await apiFetch<Entry>(
      siteApiPath(siteKey, '/catalog/taxonomy'),
    )
    setEntry(loaded)
    const payload = loaded.current_revision?.payload || { categories: [] }
    const sorted = [...payload.categories].sort((a, b) => a.order - b.order)
    setCategories(sorted)
    setRaw(JSON.stringify(payload, null, 2))
    if (sorted.length && !selectedId) {
      setSelectedId(sorted[0].id)
    }
  }

  useEffect(() => {
    void load().catch((error: Error & { body?: ApiError }) => {
      setTone('error')
      setMessage(error.body?.error?.message || error.message)
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [siteKey])

  function updateSelected(patch: Partial<Category>) {
    setCategories((current) =>
      current.map((item) => {
        if (selectedId === '__new__') {
          if (!item.id && item === current.find((c) => !c.id)) {
            return { ...item, ...patch }
          }
          return item
        }
        if (item.id === selectedId) return { ...item, ...patch }
        return item
      }),
    )
  }

  function addCategory() {
    const next = emptyCategory(categories.length)
    setCategories((current) => [...current, next])
    setSelectedId('__new__')
    setMessage('Новая категория. Задайте id и название, затем сохраните.')
    setTone('info')
  }

  function removeCategory(id: string) {
    if (!window.confirm('Удалить категорию из черновика?')) return
    setCategories((current) => current.filter((item) => item.id !== id))
    if (selectedId === id) setSelectedId(null)
  }

  function moveCategory(id: string, dir: -1 | 1) {
    setCategories((current) => {
      const sorted = [...current].sort((a, b) => a.order - b.order)
      const index = sorted.findIndex((item) => item.id === id)
      const swap = index + dir
      if (index < 0 || swap < 0 || swap >= sorted.length) return current
      const next = [...sorted]
      ;[next[index], next[swap]] = [next[swap], next[index]]
      return next.map((item, order) => ({ ...item, order }))
    })
  }

  function addSubcategory() {
    if (!selected) return
    const sub: Subcategory = {
      id: '',
      name: '',
      order: selected.subcategories.length,
    }
    updateSelected({
      subcategories: [...selected.subcategories, sub],
    })
  }

  function updateSub(index: number, patch: Partial<Subcategory>) {
    if (!selected) return
    const subcategories = selected.subcategories.map((item, i) =>
      i === index ? { ...item, ...patch } : item,
    )
    updateSelected({ subcategories })
  }

  function removeSub(index: number) {
    if (!selected) return
    updateSelected({
      subcategories: selected.subcategories.filter((_, i) => i !== index),
    })
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setMessage('')
    try {
      let payload: TaxonomyPayload
      if (showRaw) {
        payload = JSON.parse(raw) as TaxonomyPayload
      } else {
        const normalized = categories.map((item, order) => ({
          ...item,
          order,
          subcategories: item.subcategories.map((sub, subOrder) => ({
            ...sub,
            order: subOrder,
          })),
        }))
        for (const cat of normalized) {
          if (!cat.id.trim() || !cat.name.trim()) {
            throw new Error('У каждой категории нужны id и название.')
          }
          for (const sub of cat.subcategories) {
            if (!sub.id.trim() || !sub.name.trim()) {
              throw new Error('У каждой подкатегории нужны id и название.')
            }
          }
        }
        payload = { categories: normalized }
      }
      const revision = await apiFetch<Revision>(
        siteApiPath(siteKey, '/catalog/taxonomy/revisions'),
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
      setMessage(
        `Категории сохранены (черновик #${revision.number}). Опубликуйте каталог, чтобы увидеть на сайте.`,
      )
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      if (err.status === 409) {
        try {
          await load()
          setTone('warning')
          setMessage(
            'Конфликт: загружена актуальная версия. Проверьте и сохраните снова.',
          )
        } catch {
          setTone('error')
          setMessage(err.body?.error?.message || err.message)
        }
      } else if (error instanceof SyntaxError) {
        setTone('error')
        setMessage('Некорректный JSON.')
      } else {
        setTone('error')
        setMessage(err.body?.error?.message || err.message)
      }
    } finally {
      setBusy(false)
    }
  }

  const sorted = [...categories].sort((a, b) => a.order - b.order)

  return (
    <Panel
      title="Категории"
      lead="Дерево каталога. Сохранение — черновик; на сайт — через Публикацию."
      headingId="taxonomy-heading"
    >
      {message ? <StatusBanner tone={tone}>{message}</StatusBanner> : null}
      <div className="sites-toolbar">
        <button type="button" className="btn" onClick={addCategory}>
          Новая категория
        </button>
        <button
          type="button"
          className="btn"
          onClick={() => {
            setShowRaw((v) => !v)
            if (!showRaw) {
              setRaw(JSON.stringify({ categories }, null, 2))
            }
          }}
        >
          {showRaw ? 'Редактор дерева' : 'JSON (для поддержки)'}
        </button>
      </div>

      {showRaw ? (
        <form onSubmit={save}>
          <Field label="categories JSON" value={raw} onChange={setRaw} multiline />
          <ActionRow>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              Сохранить черновик
            </button>
          </ActionRow>
        </form>
      ) : (
        <form onSubmit={save}>
          <div className="sites-split">
            <div className="sites-picker">
              {sorted.length === 0 && (
                <p className="empty-hint" style={{ padding: '0.75rem' }}>
                  Категорий пока нет
                </p>
              )}
              {sorted.map((item) => (
                <div key={item.id || 'new'} className="sites-tree-row">
                  <button
                    type="button"
                    className={`sites-picker__item${
                      selectedId === item.id ||
                      (selectedId === '__new__' && !item.id)
                        ? ' is-active'
                        : ''
                    }`}
                    onClick={() =>
                      setSelectedId(item.id || '__new__')
                    }
                  >
                    <strong>{item.name || 'Без названия'}</strong>
                    <div className="sites-picker__meta">
                      {item.id || 'новый'} ·{' '}
                      {item.subcategories.length} подкат.
                    </div>
                  </button>
                  {item.id ? (
                    <div className="sites-tree-row__actions">
                      <button
                        type="button"
                        className="btn"
                        aria-label="Выше"
                        onClick={() => moveCategory(item.id, -1)}
                      >
                        ↑
                      </button>
                      <button
                        type="button"
                        className="btn"
                        aria-label="Ниже"
                        onClick={() => moveCategory(item.id, 1)}
                      >
                        ↓
                      </button>
                      <button
                        type="button"
                        className="btn btn-danger"
                        onClick={() => removeCategory(item.id)}
                      >
                        ×
                      </button>
                    </div>
                  ) : null}
                </div>
              ))}
            </div>

            <div>
              {selected ? (
                <>
                  <Field
                    label="Код (id)"
                    value={selected.id}
                    onChange={(value) => updateSelected({ id: value })}
                  />
                  <Field
                    label="Название"
                    value={selected.name}
                    onChange={(value) => updateSelected({ name: value })}
                  />
                  <Field
                    label="Иконка"
                    value={selected.icon}
                    onChange={(value) => updateSelected({ icon: value })}
                  />
                  <fieldset className="sites-fieldset">
                    <legend>Подкатегории</legend>
                    {selected.subcategories.map((sub, index) => (
                      <div key={index} className="sites-sub-row">
                        <Field
                          label="Код"
                          value={sub.id}
                          onChange={(value) =>
                            updateSub(index, { id: value })
                          }
                        />
                        <Field
                          label="Название"
                          value={sub.name}
                          onChange={(value) =>
                            updateSub(index, { name: value })
                          }
                        />
                        <button
                          type="button"
                          className="btn btn-danger"
                          onClick={() => removeSub(index)}
                        >
                          Удалить
                        </button>
                      </div>
                    ))}
                    <button
                      type="button"
                      className="btn"
                      onClick={addSubcategory}
                    >
                      Добавить подкатегорию
                    </button>
                  </fieldset>
                </>
              ) : (
                <p className="empty-hint">Выберите категорию слева</p>
              )}
              <ActionRow>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={busy}
                >
                  Сохранить черновик
                </button>
              </ActionRow>
            </div>
          </div>
        </form>
      )}
    </Panel>
  )
}
