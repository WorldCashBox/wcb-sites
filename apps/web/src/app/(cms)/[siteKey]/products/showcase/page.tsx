'use client'

import { useEffect, useMemo, useState } from 'react'
import { CatalogProgress } from '@/components/CatalogProgress'
import { useActiveSite } from '@/components/ActiveSite'
import { apiFetch } from '@/lib/api'
import { siteApiPath } from '@/lib/site'
import { publishConfirmMessage, publishStream } from '@/lib/publish'
import { RELEASE_POLL_MS, type DeploymentState } from '@/lib/releases'
import type { Showcase, TaxonomyPayload } from '@/lib/slug'
import type { MediaAsset, MediaRef } from '@/components/media-picker'
import styles from './showcase.module.css'

type Product = {
  id: string
  name: string
  category: string
  price?: number
  variantGroupId?: string
  sbisId?: string
  gallery: MediaRef[]
}
type Revision = { id: string; payload: TaxonomyPayload }
type Row = { website_visible: boolean; current_revision?: { payload: Product } }
const group = (p: Product) => p.variantGroupId ? 'group:' + p.variantGroupId : 'id:' + p.id

export default function ShowcasePage() {
  const { siteKey } = useActiveSite()
  const [revision, setRevision] = useState<Revision>()
  const [products, setProducts] = useState<Product[]>([])
  const [assets, setAssets] = useState<MediaAsset[]>([])
  const [scope, setScope] = useState('')
  const [query, setQuery] = useState('')
  const [saving, setSaving] = useState(false)
  const [publishing, setPublishing] = useState(false)
  const busy = saving || publishing
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [limit, setLimit] = useState(20)
  const [drag, setDrag] = useState<number | null>(null)
  const path = (suffix: string) => siteApiPath(siteKey, suffix)

  useEffect(() => {
    if (siteKey !== 'worldcashbox') return
    let cancelled = false
    const url = (suffix: string) => siteApiPath(siteKey, suffix)
    Promise.all([
      apiFetch<{ current_revision: Revision | null }>(url('/catalog/taxonomy')),
      apiFetch<Row[]>(url('/products')),
    ]).then(([taxonomy, rows]) => {
      if (cancelled) return
      if (!taxonomy.current_revision) return setError('Сначала создайте категории каталога.')
      setRevision(taxonomy.current_revision)
      setProducts(rows.flatMap(row =>
        row.website_visible && row.current_revision && row.current_revision.payload.category !== 'video' ? [row.current_revision.payload] : []))
    }).catch(() => { if (!cancelled) setError('Не удалось загрузить каталог. Обновите страницу.') })
    apiFetch<MediaAsset[]>(url('/media')).then(data => {
      if (!cancelled) setAssets(data)
    }).catch(() => {})
    return () => { cancelled = true }
  }, [siteKey])

  const media = useMemo(() => new Map(assets.map(asset => [asset.id, asset])), [assets])
  const eligible = useMemo(() => products.filter(p => !scope || p.category === scope), [products, scope])
  const byId = useMemo(() => new Map(eligible.map(p => [p.id, p])), [eligible])
  if (siteKey !== 'worldcashbox') return <p>Витрина доступна для WorldCashBox.</p>
  if (!revision) return <p role="status">{error || 'Загружаем витрину…'}</p>

  const showcase: Showcase = revision.payload.showcase ?? { home: [], categories: {} }
  const selection = scope ? showcase.categories[scope] : showcase.home
  const ids = Array.isArray(selection) ? selection : []
  const maximum = scope ? 30 : 8
  const groups = new Set<string>()
  const pinned = ids.flatMap(id => {
    const p = byId.get(id)
    if (!p || groups.has(group(p))) return []
    groups.add(group(p))
    return [p]
  })
  const available = eligible.filter(p => !groups.has(group(p)))
  const search = query.trim().toLowerCase()
  const matches = available.filter(p =>
    [p.name, p.id, p.sbisId].some(value => String(value ?? '').toLowerCase().includes(search)))
  const preview = [...pinned]
  for (const p of available) {
    if (preview.length >= 8) break
    if (groups.has(group(p))) continue
    groups.add(group(p))
    preview.push(p)
  }

  async function save(next: Product[]) {
    if (!revision || busy) return
    const ordered = next.map(p => p.id)
    const updated = scope
      ? { ...showcase, categories: { ...showcase.categories, [scope]: ordered } }
      : { ...showcase, home: ordered }
    setSaving(true)
    setError('')
    setNotice('')
    try {
      setRevision(await apiFetch<Revision>(path('/catalog/taxonomy/revisions'), {
        method: 'POST',
        body: JSON.stringify({
          base_revision_id: revision.id,
          payload: { ...revision.payload, showcase: updated },
        }),
      }))
      setNotice('Сохранено в черновике')
    } catch (e) {
      setError((e as {status?: number}).status === 409
        ? 'Каталог изменился. Обновите страницу перед следующей правкой.'
        : 'Не удалось сохранить витрину. Попробуйте ещё раз.')
    } finally { setSaving(false) }
  }

  function move(from: number, to: number) {
    if (from === to || !pinned[from] || !pinned[to]) return
    const next = [...pinned]
    next.splice(to, 0, ...next.splice(from, 1))
    void save(next)
  }

  async function publish() {
    if (busy || !window.confirm(publishConfirmMessage('catalog'))) return
    setPublishing(true)
    setNotice('')
    setError('')
    try {
      const release = await publishStream(siteKey, 'catalog')
      // A queued release is not yet a confirmation from the public site.
      for (let attempt = 0; attempt < 15; attempt++) {
        await new Promise(resolve => setTimeout(resolve, RELEASE_POLL_MS))
        const state = await apiFetch<DeploymentState>(path('/catalog/deployment'))
        if (state.observed?.release_id === release.id) {
          setNotice('Каталог опубликован. Сайт обновился автоматически.')
          return
        }
        if (state.desired?.id !== release.id) break
        if (state.desired.status === 'failed') {
          setNotice('Не удалось опубликовать каталог. Черновик сохранён. Повторите публикацию.')
          return
        }
        if (state.desired.status === 'unknown') break
      }
      setNotice('Сайт пока не подтвердил обновление. Проверьте статус в разделе «Публикация».')
    } catch (e) {
      setNotice((e as {status?: number}).status === 403
        ? 'Для публикации нужны права менеджера или администратора.'
        : 'Не удалось подтвердить обновление. Проверьте статус в разделе «Публикация».')
    } finally { setPublishing(false) }
  }

  function photo(p: Product) {
    const ref = p.gallery?.[0]
    const src = ref && media.get(ref.asset_id)?.versions.find(v => v.id === ref.version_id)
      ?.variants.find(v => v.name === ref.variant)?.url
    // eslint-disable-next-line @next/next/no-img-element
    return src ? <img draggable={false} src={src} alt="" loading="lazy" /> : <small>Нет фото</small>
  }

  return <div className={styles.root}>
    <header>
      <select aria-label="Где показать товары" disabled={busy} value={scope}
        onChange={e => { setScope(e.target.value); setQuery(''); setLimit(20); setNotice('') }}>
        <option value="">Главная страница</option>
        <optgroup label="Категории">
          {revision.payload.categories.filter(c => c.id !== 'video').map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
        </optgroup>
      </select>
      <span role="status">{publishing ? <CatalogProgress /> : saving ? 'Сохраняем…' : notice}</span>
      <button className="btn btn-primary" disabled={busy || !!error} aria-busy={publishing} onClick={publish}>Опубликовать каталог</button>
    </header>
    {error && <p role="alert">{error}</p>}
    <div className={styles.layout}>
      <section>
        <h2>Закреплено {pinned.length} из {maximum}</h2>
        <p>Перетаскивайте карточки или используйте стрелки. {scope
          ? 'После закреплённых товаров идёт остальной каталог.'
          : 'Свободные места заполняются по порядку каталога.'}</p>
        {ids.length > pinned.length && <p>Некоторые товары недоступны или объединены в одну карточку. При сохранении останутся только видимые позиции.</p>}
        <div className={styles.grid}>
          {preview.map((p, i) => {
            const fixed = i < pinned.length
            return <article key={p.id} draggable={fixed && !busy} data-fixed={fixed}
              onDragStart={e => { setDrag(i); e.dataTransfer.setData('text/plain', p.id) }}
              onDragEnd={() => setDrag(null)}
              onDragOver={e => { if (fixed && drag !== null) e.preventDefault() }}
              onDrop={e => {
                e.preventDefault()
                if (fixed && drag !== null) move(drag, i)
                setDrag(null)
              }}>
              <div className={styles.tag}>{i + 1} · {fixed ? 'Закреплено' : 'Авто'}</div>
              <div className={styles.photo}>{photo(p)}</div>
              <strong>{p.name}</strong>
              <small>{p.price != null ? p.price.toLocaleString('ru-RU') + ' ₽' : 'Цена по запросу'}</small>
              <div className={styles.actions}>
                {fixed ? <>
                  <button disabled={busy || !i} aria-label={'Раньше ' + p.name} onClick={() => move(i, i - 1)}>←</button>
                  <button disabled={busy || i === pinned.length - 1} aria-label={'Позже ' + p.name} onClick={() => move(i, i + 1)}>→</button>
                  <button disabled={busy} aria-label={'Открепить ' + p.name} onClick={() => save(pinned.filter(x => x !== p))}>Убрать</button>
                </> : <button disabled={busy} onClick={() => save([...pinned, p])}>Закрепить</button>}
              </div>
            </article>
          })}
        </div>
        {!preview.length && <p>Выберите товары для сайта в разделе «Товары».</p>}
      </section>
      <aside>
        <h2>Добавить товар</h2>
        <input type="search" placeholder="Название или код" aria-label="Поиск товаров" value={query}
          onChange={e => { setQuery(e.target.value); setLimit(20) }} />
        {pinned.length >= maximum ? <p>Чтобы добавить товар, открепите один из выбранных.</p> : <>
          {!matches.length && <p>Нет подходящих товаров среди выбранных для сайта.</p>}
          {matches.slice(0, limit).map(p => <button key={p.id} disabled={busy} className={styles.result}
            onClick={() => save([...pinned, p])}>
            <span className={styles.thumb}>{photo(p)}</span>
            <span>{p.name}<small>{p.id}</small></span><b>＋</b>
          </button>)}
          {matches.length > limit && <button className="btn btn-ghost" onClick={() => setLimit(limit + 20)}>Показать ещё</button>}
        </>}
      </aside>
    </div>
  </div>
}
