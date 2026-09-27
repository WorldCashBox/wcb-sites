'use client'

import { useEffect, useState } from 'react'
import { ActionRow, Panel, StatusBanner } from '@/components/ui'
import { ApiError, apiFetch } from '@/lib/api'
import { useActiveSite } from '@/components/ActiveSite'
import { siteApiPath } from '@/lib/site'

export type HubIntegration = {
  status: 'connected' | 'not_configured' | string
  site_key: string
  hub_url: string
  deep_link: string
  last_success_at: string | null
}

export function hubStatusLabel(status: string): string {
  if (status === 'connected') return 'Подключено'
  if (status === 'not_configured') return 'Не настроено'
  return status
}

export function hubStatusTone(
  status: string,
): 'success' | 'warning' | 'info' | 'error' {
  if (status === 'connected') return 'success'
  if (status === 'not_configured') return 'warning'
  return 'info'
}

export function formatLastSync(iso: string | null): string {
  if (!iso) return 'Ещё не было успешных синхронизаций'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleString('ru-RU')
}

type Props = {
  headingId?: string
  compact?: boolean
}

export function HubIntegrationPanel({
  headingId = 'hub-integration',
  compact = false,
}: Props) {
  const { siteKey } = useActiveSite()
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [message, setMessage] = useState('')
  const [data, setData] = useState<HubIntegration | null>(null)

  useEffect(() => {
    async function load() {
      setState('loading')
      try {
        const next = await apiFetch<HubIntegration>(
          siteApiPath(siteKey, '/integrations/hub'),
        )
        setData(next)
        setState('ready')
      } catch (error) {
        const err = error as Error & { body?: ApiError; status?: number }
        if (err.status === 401) return
        setState('error')
        setMessage(err.body?.error?.message || err.message || 'Ошибка загрузки')
      }
    }
    void load()
  }, [siteKey])

  return (
    <Panel title="Content Hub" headingId={headingId}>
      {state === 'loading' && (
        <StatusBanner tone="info">Загрузка…</StatusBanner>
      )}
      {state === 'error' && (
        <StatusBanner tone="error">{message}</StatusBanner>
      )}
      {state === 'ready' && data ? (
        <>
          <StatusBanner tone={hubStatusTone(data.status)}>
            {hubStatusLabel(data.status)}
          </StatusBanner>
          {!compact ? (
            <p className="muted">
              Последняя синхронизация: {formatLastSync(data.last_success_at)}
            </p>
          ) : (
            <p className="muted" style={{ marginTop: 8 }}>
              {formatLastSync(data.last_success_at)}
            </p>
          )}
          <ActionRow>
            <a
              className="btn btn-primary"
              href={data.deep_link}
              target="_blank"
              rel="noreferrer"
            >
              Открыть Hub
            </a>
          </ActionRow>
        </>
      ) : null}
    </Panel>
  )
}
