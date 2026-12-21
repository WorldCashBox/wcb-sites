'use client'

import { useEffect, useRef, useState, type ComponentProps } from 'react'
import { apiFetch } from '@/lib/api'
import { ProductFields, readProductFields } from './OfficeProductFields'
import styles from './ProductsEditor.module.css'

type Product = NonNullable<ComponentProps<typeof ProductFields>['current']> & {
  id: string
  local_revision: number | null
}
type Preview = {
  site_revision: string | null
  recover_entry?: string
  card_key: string
  changes: Record<string, { before: unknown; after: unknown }>
}
export type Bindings = {
  org_id: string
  can_edit: boolean
  items: Record<string, { product_id: string; pending: boolean }>
}
export async function fetchBindings(siteKey: string, orgId: string): Promise<Bindings | null> {
  try {
    const result = await apiFetch<Bindings>('/office-products/sites/' + encodeURIComponent(siteKey) + '/bindings',
      { signal: AbortSignal.timeout(6000), cache: 'no-store' })
    return result?.org_id === orgId && result.items ? result : null
  } catch (error) {
    // Older Office installations do not expose placements yet.
    if ((error as {status?: number}).status === 404 && (error as Error).message === 'Not Found') {
      return {org_id: orgId, can_edit: false, items: {}}
    }
    return null
  }
}
type Props = {
  siteKey: string
  bindings: Bindings
  productId?: string
  revision?: string
  categories: {value: string; label: string}[]
  onClose: () => void
  onComplete: (code: string) => Promise<void>
}
const labels: Record<string, string> = {
  name: 'Название', price: 'Цена', stock: 'Остаток', variantLabel: 'Вариант',
  specifications: 'Характеристики', inStock: 'В наличии',
}
function display(value: unknown) {
  if (value == null) return '—'
  if (typeof value === 'boolean') return value ? 'Да' : 'Нет'
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}

export function OfficeCatalog({ siteKey, bindings, productId, revision, categories, onClose, onComplete }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [query, setQuery] = useState('')
  const [offset, setOffset] = useState(0)
  const [page, setPage] = useState<{items: Product[]; has_more: boolean}>()
  const [current, setCurrent] = useState<Product | 'new' | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const [category, setCategory] = useState('')
  const [description, setDescription] = useState('')
  const [preview, setPreview] = useState<Preview>()
  const dirty = useRef(false)
  const [localDirty, setLocalDirty] = useState(false)
  const item = current === 'new' ? null : current
  const placed = new Set(Object.values(bindings.items).map(b => b.product_id))
  useEffect(() => {
    const node = dialog.current!
    node.showModal()
    return () => node.close()
  }, [])
  useEffect(() => {
    if (current) return
    let cancelled = false
    setError('')
    setPage(undefined)
    const timer = window.setTimeout(async () => {
      try {
        if (productId) {
          const result = await apiFetch<Product>('/office-products/directory/' + productId)
          if (!cancelled) setCurrent(result)
        } else {
          const params = new URLSearchParams({q: query.trim(), limit: '25', offset: String(offset)})
          const result = await apiFetch<{items: Product[]; has_more: boolean}>('/office-products/directory?' + params)
          if (!cancelled) setPage(result)
        }
      } catch (e) { if (!cancelled) setError((e as Error).message) }
    }, productId ? 0 : 220)
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [productId, current, query, offset])

  function close() {
    if (!busy && (!(dirty.current || localDirty) || window.confirm('Закрыть без сохранения изменений?'))) onClose()
  }

  async function save(form: FormData) {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const updated = await apiFetch<Product>('/office-products/' + (item?.id ?? ''), {
        method: item ? 'PUT' : 'POST',
        body: JSON.stringify({ ...readProductFields(form), expected_revision: item?.local_revision }),
      })
      setCurrent(updated)
      setSaved(true)
      dirty.current = false
      setPreview(undefined)
    } catch (e) { setError(e instanceof TypeError ? 'Связь с каталогом прервана. Проверьте товар перед повторной записью.' : (e as Error).message) }
    finally { setBusy(false) }
  }

  async function sync() {
    if (!item || busy) return
    setBusy(true)
    setError('')
    try {
      const result = await apiFetch<Preview>('/office-products/' + item.id + '/sites/' + siteKey + '/draft', {
        method: 'POST',
        body: JSON.stringify({
          expected_revision: item.local_revision, apply: !!preview,
          site_revision: preview?.site_revision, recover_entry: preview?.recover_entry,
          ...(!productId && { category, description }),
        }),
      })
      if (preview) {
        dirty.current = false
        await onComplete(result.card_key)
      } else {
        if (revision && revision !== result.site_revision) throw new Error('Витрина изменилась. Обновите карточку и сверьте заново.')
        setPreview(result)
      }
    } catch (e) {
      setPreview(undefined)
      setError(e instanceof TypeError ? 'Связь прервана. Повторите сверку с витриной.' : (e as Error).message)
    } finally { setBusy(false) }
  }

  return <dialog ref={dialog} className={styles.officeCatalog} aria-label="Товары организации"
    onCancel={event => { event.preventDefault(); close() }}>
    <div className={styles.controlRow}>
      <span><strong>Товары организации</strong> · {siteKey}</span>
      <button type="button" className="btn btn-ghost" disabled={busy} onClick={close}>Закрыть</button>
    </div>
    {!current && !productId && <>
      <div className={styles.controlRow}>
        <input type="search" className="input" placeholder="Название, код или ID СБИС" maxLength={200}
          aria-label="Поиск по организации" value={query} onChange={e => { setQuery(e.target.value); setOffset(0) }} />
        <button className="btn btn-primary" onClick={() => setCurrent('new')}>Создать товар</button>
      </div>
      {page?.items.map(row => <div key={row.id} className={styles.controlRow}>
        <span>{row.name} · {row.code}</span>
        {!row.local_revision ? 'Из Sites' : placed.has(row.id) ? 'На этой витрине' :
          <button className="btn btn-ghost" onClick={() => setCurrent(row)}>Выбрать</button>}
      </div>)}
      {page && !page.items.length && <span>Товары не найдены</span>}
      <div className={styles.controlRow}>
        <button className="btn btn-ghost" disabled={!offset} onClick={() => setOffset(offset - 25)}>Назад</button>
        <button className="btn btn-ghost" disabled={!page?.has_more} onClick={() => setOffset(offset + 25)}>Далее</button>
      </div>
    </>}
    {!current && !error && !page && <span role="status">Загружаем товары…</span>}
    {current && <>
      <form className={styles.officeForm} onSubmit={e => { e.preventDefault(); void save(new FormData(e.currentTarget)) }}
        onChange={() => { dirty.current = true; setPreview(undefined); setSaved(false) }}
        onClick={e => {
          if ((e.target as HTMLElement).closest('button[type="button"]')) {
            dirty.current = true; setPreview(undefined); setSaved(false)
          }
        }}>
        <ProductFields key={item?.local_revision ?? 'new'} current={item} busy={busy} />
        <button type="submit" className="btn btn-primary" disabled={busy}>Сохранить товар организации</button>
      </form>
      {saved && <span role="status">Общие поля сохранены. Для обновления этой витрины сверьте черновик.</span>}
      {item && <section className={styles.controlBox}>
        <strong>Черновик витрины · {siteKey}</strong>
        {!productId && <>
          <label className="field">Категория<select className="input" value={category} disabled={busy}
            onChange={e => { setCategory(e.target.value); setLocalDirty(true); setPreview(undefined) }}>
            <option value="">Выберите категорию</option>
            {categories.map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
          </select></label>
          <label className="field">Описание на сайте<textarea className="input" value={description} maxLength={20000}
            disabled={busy} onChange={e => { setDescription(e.target.value); setLocalDirty(true); setPreview(undefined) }} /></label>
        </>}
        {preview && (productId ? Object.entries(preview.changes).map(([field, change]) =>
          <span key={field}>{labels[field] ?? field} · {display(change.before)} → {display(change.after)}</span>
        ) : <span>{preview.recover_entry ? 'Восстановим связь со скрытой карточкой.' : 'Будет создана скрытая карточка.'}</span>)}
        {preview && productId && !Object.keys(preview.changes).length && <span>Общие поля уже совпадают.</span>}
        <button className="btn btn-ghost" disabled={busy || (!productId && (!category || !description.trim()))}
          onClick={() => dirty.current ? setError('Сначала сохраните общие поля.') : void sync()}>
          {preview ? 'Подтвердить без публикации' : 'Сверить с витриной'}
        </button>
      </section>}
    </>}
    {error && <span role="alert">{error}</span>}
  </dialog>
}
