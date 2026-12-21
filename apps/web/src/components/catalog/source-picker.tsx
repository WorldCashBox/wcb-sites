'use client'

import { useEffect, useState } from 'react'
import { apiFetch } from '@/lib/api'
import { siteApiPath } from '@/lib/site'
import { SelectField } from '@/components/ui'

type Source = {
  id: string
  revision: string
  key: string
  name: string
  site_name: string
  price?: number
}

const limit = 25
const format = (row: Source) => row.price == null ? 'По запросу' : row.price.toLocaleString('ru-RU') + ' ₽'

export function SourcePicker({ siteKey, disabled, name, price, onLink }: {
  siteKey: string
  disabled: boolean
  name: string
  price: string
  onLink: (row: Source) => void
}) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const [rows, setRows] = useState<Source[]>()
  const [error, setError] = useState(false)

  useEffect(() => {
    if (!open) return
    let cancelled = false
    setError(false)
    setRows(undefined)
    const timer = window.setTimeout(async () => {
      const params = new URLSearchParams({ q, limit: String(limit), offset: String(offset) })
      try {
        const page = await apiFetch<Source[]>(siteApiPath(siteKey, '/catalog/control/sources?' + params))
        if (!cancelled) setRows(page)
      } catch {
        if (!cancelled) setError(true)
      }
    }, 250)
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [open, siteKey, q, offset])

  return <>
    <button className="btn btn-ghost" type="button" disabled={disabled} aria-expanded={open}
      onClick={() => setOpen(!open)}>{open ? 'Закрыть поиск' : 'Связать с товаром другого сайта'}</button>
    {open && <>
      <span>Фото, описание, категории и выбор для выпуска останутся на этом сайте.</span>
      <input type="search" className="input" value={q} maxLength={160} disabled={disabled}
        aria-label="Поиск основной карточки" placeholder="Название, код или ID СБИС"
        onChange={event => { setQ(event.target.value); setOffset(0) }} />
      {error ? <span role="alert">Поиск недоступен. Закройте поиск и попробуйте снова.</span>
        : !rows ? <span role="status">Ищем товары…</span>
        : !rows.length ? <span>{offset ? 'Больше товаров нет.' : 'Нет подходящих карточек на других сайтах.'}</span>
        : <SelectField label="Основная карточка" value="" disabled={disabled}
          options={[{ value: '', label: 'Выберите товар' }, ...rows.map(row => ({
            value: row.id, label: [row.site_name, row.name, row.key, format(row)].join(' · '),
          }))]}
          onChange={id => {
            const row = rows.find(candidate => candidate.id === id)
            if (row && window.confirm('Связать «' + name + '» с «' + row.name + '» (' + row.site_name +
              ', ' + row.key + ')? Цена изменится с «' + price + '» на «' + format(row) +
              '». Название, остатки и условия продаж также будут браться из основной карточки.')) onLink(row)
          }} />}
      {(offset > 0 || rows?.length === limit) && <div>
        <button className="btn btn-ghost" type="button" disabled={disabled || !offset}
          onClick={() => setOffset(offset - limit)}>Назад</button>
        <button className="btn btn-ghost" type="button" disabled={disabled || rows?.length !== limit}
          onClick={() => setOffset(offset + limit)}>Далее</button>
      </div>}
    </>}
  </>
}
