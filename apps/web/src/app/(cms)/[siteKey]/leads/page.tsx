'use client'

import { useEffect, useState } from 'react'
import { useActiveSite } from '@/components/ActiveSite'
import { SelectField, StatusBanner } from '@/components/ui'
import { apiFetch } from '@/lib/api'
import { siteApiPath } from '@/lib/site'
import { storefrontUrl } from '@/lib/storefront'
import styles from './leads.module.css'

const forms = {
  consultation: 'Консультация', request: 'Заявка', callback: 'Обратный звонок',
  product: 'Заявка на товар', equipment: 'Подбор оборудования',
}

const sourceNames: Record<string, string> = {
  '/': 'Главная', '/services': 'Услуги', '/catalog': 'Каталог',
  '/services/ts-piot': 'Подключение и настройка ТС ПИоТ',
  '/contacts': 'Контакты', '/offers': 'Акции',
}

const states = [
  { value: 'new', label: 'Новая' }, { value: 'working', label: 'В работе' },
  { value: 'done', label: 'Обработана' }, { value: 'spam', label: 'Спам' },
]
type Lead = {
  id: string
  status: string
  created_at: string
  payload: {
    name: string; city: string; phone: string; email?: string; comment?: string
    formType: keyof typeof forms
    productName?: string; productSlug?: string; serviceTopic?: string; sourcePage?: string
    emailOk?: boolean; crmOk?: boolean; conversationId?: string
  }
}
type Page = { items: Lead[]; more: boolean }

function LeadCard({ row, saving, onChange }: {
  row: Lead
  saving: boolean
  onChange: (value: string) => void
}) {
  const { siteKey, site } = useActiveSite()
  const p = row.payload
  const source = storefrontUrl(site.origins.production, p.sourcePage)
  const path = source?.pathname.replace(/\/$/, '') || '/'
  const pageName = siteKey === 'evobox' && source ? sourceNames[path] : undefined
  const subject = [p.productName || p.productSlug, p.serviceTopic].filter(Boolean).join(' · ')
  const phone = p.phone.replace(/[^\d+]/g, '')
  return (
    <article className={styles.card}>
      <header className={styles.header}>
        <div>
          <time className="sites-meta" dateTime={row.created_at}>
            {new Date(row.created_at).toLocaleString('ru-RU', { dateStyle: 'long', timeStyle: 'short' })}
          </time>
          <h2>{forms[p.formType] || 'Заявка'}{subject && ' · ' + subject}</h2>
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
        <span>Сохранено в CMS</span>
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
  const [offset, setOffset] = useState(0)
  const [page, setPage] = useState<Page>()
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [version, refresh] = useState(0)

  useEffect(() => {
    let active = true
    setPage(undefined)
    setError('')
    apiFetch<Page>(path + '?offset=' + offset, { cache: 'no-store' })
      .then(data => { if (active) setPage(data) })
      .catch(() => { if (active) setError('Не удалось получить заявки. Проверьте доступ администратора.') })
    return () => { active = false }
  }, [path, offset, version])

  async function change(row: Lead, status: string) {
    setSaving(true)
    setError('')
    try {
      await apiFetch(path + '/' + row.id, {
        method: 'PATCH', body: JSON.stringify({ previous: row.status, status }),
      })
      refresh(v => v + 1)
    } catch {
      setError('Статус не сохранён. Обновите список и повторите попытку.')
    } finally {
      setSaving(false)
    }
  }

  return <div style={{ display: 'grid', gap: 16, overflowWrap: 'anywhere' }}>
    <div>
      <button className="btn btn-ghost" disabled={saving} onClick={() => refresh(v => v + 1)}>Обновить</button>
      {offset > 0 && <button className="btn btn-ghost" disabled={saving} onClick={() => setOffset(offset - 50)}>Назад</button>}
      {page?.more && <button className="btn btn-ghost" disabled={saving} onClick={() => setOffset(offset + 50)}>Далее</button>}
    </div>
    {error && <StatusBanner tone="error">{error}</StatusBanner>}
    {!page && !error && <p>Загрузка заявок…</p>}
    {page?.items.length === 0 && <p>Заявок пока нет.</p>}
    {page?.items.map(row => (
      <LeadCard key={row.id} row={row} saving={saving} onChange={status => void change(row, status)} />
    ))}
  </div>
}
