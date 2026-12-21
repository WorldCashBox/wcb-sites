'use client'

import Link from 'next/link'
import { useCallback, useEffect, useState } from 'react'
import { useActiveSite } from '@/components/ActiveSite'
import { Panel, StatusBanner } from '@/components/ui'
import { Select } from '@/components/Select'
import { apiFetch } from '@/lib/api'
import { siteApiPath, siteAppPath } from '@/lib/site'
import styles from './ProductsEditor.module.css'
import layout from './placements.module.css'

type Card = {
  entry: string
  site_key: string
  site_name: string
  product_id: string
  revision: string
  website_visible: boolean
}
type Result = {
  total: number
  can_edit: boolean
  items: { id: string; name: string; price?: number; stock?: number; cards: Card[] }[]
}
const size = 50

export function Placements() {
  const { siteKey, sites } = useActiveSite()
  const [filters, setFilters] = useState({ q: '', target: '', state: 'all', offset: 0 })
  const { q, target, state, offset } = filters
  const [data, setData] = useState<Result>()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [selected, setSelected] = useState<string[]>([])
  const [saving, setSaving] = useState(false)

  const refresh = useCallback((change: Partial<typeof filters> = {}) => {
    setFilters(prev => ({ ...prev, ...change }))
    setSelected([])
    setData(undefined)
    setError('')
    setNotice('')
  }, [])

  useEffect(() => {
    let cancelled = false
    const timer = window.setTimeout(async () => {
      const params = new URLSearchParams({ q, target, state, limit: String(size), offset: String(offset) })
      try {
        const result = await apiFetch<Result>(siteApiPath(siteKey, '/catalog/control/placements?' + params))
        if (cancelled) return
        if (offset && offset >= result.total) refresh({ offset: 0 })
        else setData(result)
      } catch {
        if (!cancelled) setError('Не удалось загрузить размещения. Проверьте доступ к каталогу компании.')
      }
    }, 250)
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [siteKey, filters, q, target, state, offset, refresh])

  const cards = data?.items.flatMap(item => item.cards.filter(c => c.site_key === target)) ?? []
  const marked = cards.filter(c => selected.includes(c.entry))
  const editable = Boolean(target && data?.can_edit)
  async function apply(visible: boolean) {
    const changes = marked.filter(c => c.website_visible !== visible)
    if (!editable || saving || !changes.length) return
    setSaving(true)
    try {
      await apiFetch(siteApiPath(target, '/products/visibility'), {
        method: 'POST',
        body: JSON.stringify({ items: changes.map(c => ({
          product_id: c.product_id, expected_revision_id: c.revision,
          expected_website_visible: c.website_visible, website_visible: visible,
        })) }),
      })
      refresh()
      setNotice('Изменено карточек — ' + changes.length + '. Для сайта потребуется отдельный выпуск.')
    } catch (e) {
      setError((e as {status?: number}).status === 409
        ? 'Карточки изменились. Обновите список и повторите выбор.'
        : 'Не удалось подтвердить сохранение. Обновите список.')
    } finally {
      setSaving(false)
    }
  }

  return <Panel>
    <div className={styles.resultsHead}>
      <strong>Размещения товаров</strong>
      <Link className="btn btn-ghost" href={siteAppPath(siteKey, '/products')}>К товарам сайта</Link>
    </div>
    <p>Показан выбор для следующего выпуска. Откройте карточку сайта, чтобы изменить её описание или фотографии.</p>
    <div className={layout.filters}>
      <input className="input" type="search" aria-label="Поиск по каталогу" placeholder="Название, код или ID СБИС"
        disabled={saving} value={q} maxLength={160} onChange={e => refresh({ q: e.target.value, offset: 0 })} />
      <Select aria-label="Сайт" value={target} disabled={saving}
        options={[{ value: '', label: 'Все сайты' }, ...sites.filter(s => s.active).map(s => ({ value: s.site_key, label: s.name }))]}
        onChange={value => refresh({ target: value, offset: 0 })} />
      <Select aria-label="Размещение" value={state} disabled={saving}
        options={[{ value: 'all', label: 'Все карточки' }, { value: 'selected', label: 'Выбраны для выпуска' },
          { value: 'hidden', label: 'Скрыты' }]}
        onChange={value => refresh({ state: value, offset: 0 })} />
    </div>
    {error && <StatusBanner tone="error">{error} <button className="btn btn-ghost" onClick={() => refresh()}>Обновить</button></StatusBanner>}
    {notice && <StatusBanner tone="success">{notice}</StatusBanner>}
    {!data && !error && <p role="status">Загружаем размещения…</p>}
    {data && <>
      {data.can_edit && !target && <p>Для массового выбора укажите один сайт.</p>}
      {editable && cards.length > 0 && <div className={layout.actions}>
        <button className="btn btn-ghost" disabled={saving} onClick={() =>
          setSelected(marked.length === cards.length ? [] : cards.map(c => c.entry))}>
          {marked.length === cards.length ? 'Снять отметки' : 'Отметить страницу'} ({marked.length})
        </button>
        <button className="btn btn-ghost" disabled={saving || !!error || !marked.some(c => !c.website_visible)}
          onClick={() => apply(true)}>Выбрать для выпуска</button>
        <button className="btn btn-ghost" disabled={saving || !!error || !marked.some(c => c.website_visible)}
          onClick={() => apply(false)}>Скрыть</button>
      </div>}
      {!data.total && <p>Карточки не найдены. Проверьте фильтры.</p>}
      {data.items.map(item => <div key={item.id} className={layout.row}>
        <div><strong>{item.name}</strong>
          <div>{item.price == null ? 'По запросу' : item.price.toLocaleString('ru-RU') + ' ₽'}
            {item.stock != null && ' · Остаток ' + item.stock}</div>
        </div>
        <div>{item.cards.map(card => <div key={card.entry} className={layout.card}>
          {editable && card.site_key === target && <input type="checkbox" disabled={saving}
            aria-label={'Отметить ' + item.name + ' · ' + card.site_name}
            checked={selected.includes(card.entry)} onChange={e => setSelected(e.target.checked
              ? [...selected, card.entry] : selected.filter(id => id !== card.entry))} />}
          <Link href={siteAppPath(card.site_key, '/products?id=' + encodeURIComponent(card.product_id))}>
            {card.site_name} · {card.product_id}
          </Link>
          <span>{card.website_visible ? 'Для выпуска' : 'Скрыт'}</span>
        </div>)}</div>
      </div>)}
      <nav className={styles.pagination} aria-label="Страницы размещений">
        <span>{data.total ? (offset + 1) + '–' + (offset + data.items.length) + ' из ' + data.total : '0 товаров'}</span>
        <div>
          <button className="btn btn-ghost" disabled={saving || !offset} onClick={() => refresh({ offset: offset - size })}>Назад</button>
          <button className="btn btn-ghost" disabled={saving || offset + size >= data.total} onClick={() => refresh({ offset: offset + size })}>Далее</button>
        </div>
      </nav>
    </>}
  </Panel>
}
