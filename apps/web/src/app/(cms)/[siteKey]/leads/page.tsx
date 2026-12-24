'use client'

import { useEffect, useState } from 'react'
import { useSearchParams } from 'next/navigation'
import { leadTitle, shortDate, states, type Lead, type InboxPage } from '@/lib/inbox'
import { useActiveSite } from '@/components/ActiveSite'
import { SelectField, StatusBanner } from '@/components/ui'
import { apiFetch } from '@/lib/api'
import { siteApiPath } from '@/lib/site'
import { storefrontUrl } from '@/lib/storefront'
import styles from './leads.module.css'

const sourceNames: Record<string, string> = {
  '/': 'Главная', '/services': 'Услуги', '/catalog': 'Каталог',
  '/services/ts-piot': 'Подключение и настройка ТС ПИоТ',
  '/blog': 'Блог', '/promotions': 'Акции', '/about': 'О компании', '/spisokuslug': 'Услуги',
  '/contacts': 'Контакты', '/offers': 'Акции',
}

function LeadCard({ row, saving, onChange }: {
  row: Lead
  saving: boolean
  onChange: (value: string) => void
}) {
  const { site } = useActiveSite()
  const p = row.payload
  const source = storefrontUrl(site.origins.production, p.sourcePage)
  const path = source?.pathname.replace(/\/$/, '') || '/'
  const pageName = source ? sourceNames[path] : undefined
  const phone = p.phone.replace(/[^\d+]/g, '')
  return (
    <article className={styles.card}>
      <header className={styles.header}>
        <div>
          <time className="sites-meta" dateTime={row.created_at}>
            {new Date(row.created_at).toLocaleString('ru-RU', { dateStyle: 'long', timeStyle: 'short' })}
          </time>
          <h2>{leadTitle(p)}</h2>
          {p.sourcePage && (
            <div className={styles.source}>
              Со страницы{' '}
              {source ? <a href={source.href} target="_blank" rel="noreferrer">
                {pageName || source.pathname} ↗
              </a> : p.sourcePage}
            </div>
          )}
        </div>
        <SelectField label="Статус" options={states} value={row.status} disabled={saving} onChange={onChange} />
      </header>
      <div className={styles.body}>
        <div>
          <div className="sites-meta">Сообщение клиента</div>
          {p.comment?.trim()
            ? <p className={styles.message}>{p.comment}</p>
            : <p className={styles.empty}>Клиент не оставил комментарий.</p>}
        </div>
        <div className={styles.contact}>
          <strong>{p.name}</strong>
          {p.city && <span className="sites-meta">{p.city}</span>}
          {phone ? <a href={'tel:' + phone}>{p.phone}</a> : p.phone}
          {p.email && <a href={'mailto:' + encodeURIComponent(p.email).replace('%40', '@')}>{p.email}</a>}
        </div>
      </div>
      <footer className={styles.footer}>
        <span>{row.revision ? 'Заявка Office' : 'Сохранено в CMS'}</span>
        {p.pageSeconds != null && <span className={p.pageSeconds < 3 ? styles.failed : undefined}>
          {p.pageSeconds < 3 && 'Возможный спам. '}До отправки с загрузки страницы — {p.pageSeconds} с
        </span>}
        {p.emailOk && <span>Письмо отправлено</span>}
        {p.crmOk && <span>Передано в СБИС</span>}
        {(p.emailOk === false || p.crmOk === false) && (
          <span className={styles.failed}>
            {p.emailOk === false && p.crmOk === false ? 'Не отправлено на почту и в СБИС'
              : p.emailOk === false ? 'Письмо не отправлено' : 'Не передано в СБИС'}
          </span>
        )}
        {p.conversationId && (
          <details className="sites-meta">
            <summary>Код диалога</summary>
            {p.conversationId}
          </details>
        )}
      </footer>
    </article>
  )
}

export default function LeadsPage() {
  const { siteKey } = useActiveSite()
  return <Inbox key={siteKey} path={siteApiPath(siteKey, '/leads')} />
}

function Inbox({ path }: { path: string }) {
  const id = useSearchParams().get('id')
  const [expanded, setExpanded] = useState<string | null>(id)
  const [compact, setCompact] = useState<boolean>()
  const [offset, setOffset] = useState(0)
  const [page, setPage] = useState<InboxPage>()
  const list = compact ?? (page?.items.length || 0) > 5
  const rows = page?.items || []
  const selected = rows.find(row => row.id === id)
  const ordered = selected && offset === 0 ? [selected, ...rows.filter(row => row !== selected)] : rows
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [version, refresh] = useState(0)

  useEffect(() => {
    let active = true
    setPage(undefined)
    setError('')
    apiFetch<InboxPage>(path + '?offset=' + offset, { cache: 'no-store' })
      .then(data => { if (active) setPage(data) })
      .catch(() => { if (active) setError('Не удалось получить заявки. Проверьте доступ к заявкам.') })
    return () => { active = false }
  }, [path, offset, version])

  async function change(row: Lead, status: string) {
    setSaving(true)
    setError('')
    try {
      await apiFetch(path + '/' + row.id, {
        method: 'PATCH', body: JSON.stringify({ previous: row.status, status, revision: row.revision }),
      })
      refresh(v => v + 1)
    } catch (error) {
      const code = (error as { status?: number }).status
      setError(code === 409 ? 'Статус уже изменился. Обновите список.'
        : code === 403 ? 'Для смены статуса нужен доступ к заявкам.'
        : 'Не удалось сохранить статус. Повторите попытку.')
    } finally {
      setSaving(false)
    }
  }

  return <div style={{ display: 'grid', gap: 16, overflowWrap: 'anywhere' }}>
    <div className="sites-actions">
      {rows.length > 1 && <button className="btn btn-ghost" onClick={() => setCompact(!list)}
        aria-label={list ? 'Показать карточки' : 'Компактный список'}
        title={list ? 'Показать карточки' : 'Компактный список'}>
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
          {list ? <><rect x="3" y="3" width="18" height="7" rx="1.5"/><rect x="3" y="14" width="18" height="7" rx="1.5"/></>
            : <path d="M4 5h1m4 0h11M4 12h1m4 0h11M4 19h1m4 0h11"/>}
        </svg>
      </button>}
      <button className="btn btn-ghost" disabled={saving} onClick={() => refresh(v => v + 1)} aria-label="Обновить заявки" title="Обновить заявки">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 10a8 8 0 1 0-1 6M20 4v6h-6"/></svg>
      </button>
      {offset > 0 && <button className="btn btn-ghost" disabled={saving} onClick={() => setOffset(offset - 50)}>Назад</button>}
      {page?.more && <button className="btn btn-ghost" disabled={saving} onClick={() => setOffset(offset + 50)}>Далее</button>}
    </div>
    {error && <StatusBanner tone="error">{error}</StatusBanner>}
    {!page && !error && <p>Загрузка заявок…</p>}
    {page?.items.length === 0 && <p>Заявок пока нет.</p>}
    {id && page && !selected && !offset && <p className="sites-meta">Выбранной заявки нет на первой странице.</p>}
    {ordered.map(row => {
      const card = <LeadCard key={row.id} row={row} saving={saving} onChange={status => void change(row, status)} />
      if (!list) return card
      const open = expanded === row.id
      return <div key={row.id} className={styles.item}>
        <button className={styles.summary} aria-expanded={open}
          onClick={() => setExpanded(open ? null : row.id)}>
          <span>
            <strong>{leadTitle(row.payload)}</strong>
            <small>{[row.payload.name, row.payload.city, row.payload.comment].filter(Boolean).join(', ')}</small>
          </span>
          <time dateTime={row.created_at}>{shortDate(row.created_at)}</time>
          <b>{states.find(state => state.value === row.status)?.label}</b>
          <span aria-hidden="true">{open ? '−' : '+'}</span>
        </button>
        {open && card}
      </div>
    })}
  </div>
}
