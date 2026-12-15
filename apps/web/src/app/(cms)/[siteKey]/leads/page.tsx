'use client'

import { useEffect, useState } from 'react'
import { useActiveSite } from '@/components/ActiveSite'
import { Panel, SelectField, StatusBanner } from '@/components/ui'
import { apiFetch } from '@/lib/api'
import { siteApiPath } from '@/lib/site'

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
    productName?: string; serviceTopic?: string; sourcePage?: string
    emailOk?: boolean; crmOk?: boolean; conversationId?: string
  }
}
type Page = { items: Lead[]; more: boolean }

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
    {page?.items.map(row => {
      const p = row.payload
      return <Panel key={row.id} title={p.name + ' · ' + p.city}
        lead={new Date(row.created_at).toLocaleString('ru-RU')}>
        <p>{[p.phone, p.email].filter(Boolean).join(' · ')}</p>
        <strong>{p.productName || p.serviceTopic}</strong>
        {p.comment && <p style={{ whiteSpace: 'pre-wrap' }}>{p.comment}</p>}
        {p.sourcePage && <p>Страница обращения — {p.sourcePage}</p>}
        {p.conversationId && <p>Диалог — {p.conversationId}</p>}
        <p>{[p.emailOk == null ? '' : p.emailOk ? 'Письмо отправлено' : 'Ошибка почты',
          p.crmOk == null ? '' : p.crmOk ? 'Передано в СБИС' : 'Ошибка СБИС'].filter(Boolean).join(' · ')}</p>
        <SelectField label="Статус" options={states} value={row.status} disabled={saving}
          onChange={status => void change(row, status)} />
      </Panel>
    })}
  </div>
}
