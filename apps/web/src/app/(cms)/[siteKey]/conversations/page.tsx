'use client'

import { useEffect, useState } from 'react'
import { useActiveSite } from '@/components/ActiveSite'
import { Field, Panel, StatusBanner } from '@/components/ui'
import { apiFetch } from '@/lib/api'
import { siteApiPath } from '@/lib/site'

type Thread = {
  id: string
  name: string | null
  latest: string
  turns: { message: string; answer: string; time: string }[]
}
type Result = { items: Thread[]; more: boolean }
type Profile = { name: string; welcome: string; history_enabled: boolean; version: number }

export default function Conversations() {
  const { siteKey } = useActiveSite()
  return <History key={siteKey} site={siteKey} />
}

function History({ site }: { site: string }) {
  const path = siteApiPath(site, '/chatbot')
  const [profile, setProfile] = useState<Profile>()
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState('')
  useEffect(() => {
    let active = true
    apiFetch<Profile>(path, { cache: 'no-store' }).then(data => {
      if (active) setProfile(data)
    }).catch(() => { if (active) setNotice('Настройки недоступны') })
    return () => { active = false }
  }, [path])
  async function save() {
    setSaving(true)
    try {
      setProfile(await apiFetch<Profile>(path, { method: 'PUT', body: JSON.stringify(profile) }))
      setNotice('Настройки сохранены')
    } catch {
      setNotice('Не удалось сохранить изменения. Проверьте поля и обновите страницу.')
    } finally { setSaving(false) }
  }
  const [offset, setOffset] = useState(0)
  const [version, refresh] = useState(0)
  const [result, setResult] = useState<Result>()
  const [error, setError] = useState(false)
  useEffect(() => {
    let active = true
    setResult(undefined)
    setError(false)
    apiFetch<Result>(siteApiPath(site, '/conversations?offset=' + offset), { cache: 'no-store' })
      .then(data => { if (active) setResult(data) })
      .catch(() => { if (active) setError(true) })
    return () => { active = false }
  }, [site, offset, version])
  return <div style={{ display: 'grid', gap: 16, overflowWrap: 'anywhere' }}>
    {profile && <Panel title="Настройки бота" lead="Для подключения виджета потребуется серверный ключ сайта.">
      <fieldset disabled={saving} style={{ border: 0, padding: 0, display: 'grid', gap: 14 }}>
        <Field label="Имя бота" value={profile.name} onChange={name => setProfile({ ...profile, name })} />
        <Field label="Приветствие" multiline value={profile.welcome} onChange={welcome => setProfile({ ...profile, welcome })} />
        <label><input type="checkbox" checked={profile.history_enabled}
          onChange={e => setProfile({ ...profile, history_enabled: e.target.checked })} /> Сохранять новые диалоги</label>
        <button className="btn btn-primary" disabled={!profile.name.trim() || !profile.welcome.trim() ||
          profile.name.length > 80 || profile.welcome.length > 1000} onClick={save}>Сохранить</button>
      </fieldset>
    </Panel>}
    {notice && <p role="status">{notice}</p>}
    <h2>Диалоги</h2>
    <div>
      <button className="btn btn-ghost" onClick={() => refresh(v => v + 1)}>Обновить</button>
      {offset > 0 && <button className="btn btn-ghost" onClick={() => setOffset(offset - 20)}>Назад</button>}
      {result?.more && <button className="btn btn-ghost" onClick={() => setOffset(offset + 20)}>Далее</button>}
    </div>
    {error && <StatusBanner tone="error">Не удалось загрузить диалоги. Проверьте права администратора.</StatusBanner>}
    {!result && !error && <p>Загрузка диалогов…</p>}
    {result?.items.length === 0 && <p>Диалогов пока нет.</p>}
    {result?.items.map(chat => <Panel key={chat.id}
      title={chat.name ? 'Имя из заявки — ' + chat.name : 'Посетитель ' + chat.id.slice(0, 8)}
      lead={new Date(chat.latest).toLocaleString('ru-RU')}>
      <details>
        <summary style={{ cursor: 'pointer' }}>{chat.turns[0].message}</summary>
        <small>Диалог {chat.id}</small>
        {chat.turns.map((turn, i) => <div key={i} style={{ whiteSpace: 'pre-wrap' }}>
          <p><strong>Посетитель · {new Date(turn.time).toLocaleTimeString('ru-RU')}</strong><br />{turn.message}</p>
          <p><strong>{profile?.name || 'Бот'}</strong><br />{turn.answer}</p>
        </div>)}
      </details>
    </Panel>)}
  </div>
}
