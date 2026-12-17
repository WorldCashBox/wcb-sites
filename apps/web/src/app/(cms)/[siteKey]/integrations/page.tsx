'use client'

import { HubIntegrationPanel } from '@/components/HubIntegrationPanel'
import { Panel, StatusBanner } from '@/components/ui'
import { useActiveSite } from '@/components/ActiveSite'
import { useEffect, useState } from 'react'
import { apiFetch } from '@/lib/api'
import { siteApiPath } from '@/lib/site'

type ChatbotProfile = { name: string; welcome: string; history_enabled: boolean; version: number }

function ChatbotStatusPanel() {
  const { siteKey } = useActiveSite()
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [profile, setProfile] = useState<ChatbotProfile | null>(null)
  useEffect(() => {
    void apiFetch<ChatbotProfile>(siteApiPath(siteKey, '/chatbot'), { cache: 'no-store' })
      .then((value) => { setProfile(value); setState('ready') })
      .catch(() => setState('error'))
  }, [siteKey])
  return (
    <Panel title="Чат-бот" lead="Профиль и история диалогов">
      {state === 'loading' && <StatusBanner tone="info">Проверяем статус…</StatusBanner>}
      {state === 'error' && <StatusBanner tone="error">Статус чат-бота недоступен</StatusBanner>}
      {state === 'ready' && profile && <StatusBanner tone={profile.name && profile.welcome ? 'success' : 'warning'}>
        {profile.name && profile.welcome ? `Настроен: ${profile.name}` : 'Не настроен'} · история: {profile.history_enabled ? 'включена' : 'выключена'}
      </StatusBanner>}
    </Panel>
  )
}

export default function IntegrationsPage() {
  return (
    <div className="sites-stack">
      <Panel
        title="Интеграции"
        lead="Связи CMS с внешними сервисами WorldCash"
        headingId="integrations-heading"
      >
        <p className="muted">
          Редакторский канон статей — Content Hub. Здесь видно, настроена ли
          machine-синхронизация и когда она последний раз прошла успешно.
        </p>
      </Panel>
      <HubIntegrationPanel headingId="integrations-hub" />
      <ChatbotStatusPanel />
    </div>
  )
}
