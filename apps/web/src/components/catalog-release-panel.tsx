'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { ActionRow, Panel, StatusBanner } from '@/components/ui'
import { ApiError, apiFetch } from '@/lib/api'
import { CatalogProgress } from '@/components/CatalogProgress'
import { useActiveSite } from '@/components/ActiveSite'
import { publishConfirmMessage } from '@/lib/publish'
import { siteApiPath } from '@/lib/site'
import {
  ACTIVE_RELEASE_STATUSES,
  DeploymentState,
  RELEASE_POLL_MS,
  ReleaseRow,
  statusLabel,
  syncLabel,
  syncTone,
} from '@/lib/releases'

type ActionBusy = 'publish' | 'retry' | 'rollback' | null
type LoadState = 'loading' | 'ready' | 'error'

function formatError(error: unknown): string {
  const err = error as Error & { body?: ApiError; status?: number }
  if (err.status === 403) {
    return (
      err.body?.error?.message ||
      'Для публикации нужны права менеджера или администратора.'
    )
  }
  return err.body?.error?.message || err.message || 'Ошибка запроса'
}

export function CatalogReleasePanel() {
  const { siteKey } = useActiveSite()
  const [loadState, setLoadState] = useState<LoadState>('loading')
  const [message, setMessage] = useState('')
  const [actionError, setActionError] = useState('')
  const [releases, setReleases] = useState<ReleaseRow[]>([])
  const [deployment, setDeployment] = useState<DeploymentState | null>(null)
  const [busy, setBusy] = useState<ActionBusy>(null)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)

  const refresh = useCallback(async (silent = false) => {
    if (!silent) {
      setLoadState('loading')
      setMessage('')
    }
    try {
      const [list, deploy] = await Promise.all([
        apiFetch<ReleaseRow[]>(siteApiPath(siteKey, '/catalog/releases')),
        apiFetch<DeploymentState>(siteApiPath(siteKey, '/catalog/deployment')),
      ])
      setReleases(list)
      setDeployment(deploy)
      setLoadState('ready')
    } catch (error) {
      setLoadState('error')
      setMessage(formatError(error))
    }
  }, [siteKey])

  useEffect(() => {
    void refresh()
  }, [refresh])

  useEffect(() => {
    const needsPoll = releases.some((item) => ACTIVE_RELEASE_STATUSES.has(item.status))
    if (!needsPoll) {
      if (pollRef.current) {
        clearInterval(pollRef.current)
        pollRef.current = null
      }
      return
    }
    if (pollRef.current) return
    pollRef.current = setInterval(() => {
      void refresh(true)
    }, RELEASE_POLL_MS)
    return () => {
      if (pollRef.current) {
        clearInterval(pollRef.current)
        pollRef.current = null
      }
    }
  }, [releases, refresh])

  const publishing = busy === 'publish' || releases.some(row => ACTIVE_RELEASE_STATUSES.has(row.status))

  async function publish() {
    if (busy || !window.confirm(publishConfirmMessage('catalog'))) return
    setBusy('publish')
    setActionError('')
    try {
      await apiFetch<ReleaseRow>(siteApiPath(siteKey, '/catalog/releases'), {
        method: 'POST',
        body: JSON.stringify({
          expected_observed_release_id: deployment?.observed?.release_id || null,
        }),
      })
      await refresh(true)
      setMessage('')
    } catch (error) {
      setActionError(formatError(error))
    } finally {
      setBusy(null)
    }
  }

  async function retry(releaseId: string) {
    if (busy) return
    setBusy('retry')
    setActionError('')
    try {
      await apiFetch(
        siteApiPath(siteKey, `/catalog/releases/${releaseId}/retry`),
        { method: 'POST', body: '{}' },
      )
      await refresh(true)
    } catch (error) {
      setActionError(formatError(error))
    } finally {
      setBusy(null)
    }
  }

  async function rollback(releaseId: string) {
    if (busy) return
    setBusy('rollback')
    setActionError('')
    try {
      await apiFetch(
        siteApiPath(siteKey, `/catalog/releases/${releaseId}/rollback`),
        {
          method: 'POST',
          body: JSON.stringify({
            expected_observed_release_id: deployment?.observed?.release_id || null,
          }),
        },
      )
      await refresh(true)
    } catch (error) {
      setActionError(formatError(error))
    } finally {
      setBusy(null)
    }
  }

  return (
    <Panel
      title="История публикаций каталога"
      lead="Здесь можно проверить публикацию, повторить отправку или вернуть предыдущую версию каталога."
      headingId="catalog-release-heading"
    >
      {loadState === 'loading' ? (
        <StatusBanner tone="info">Загрузка…</StatusBanner>
      ) : null}
      {message ? <StatusBanner tone="info">{message}</StatusBanner> : null}
      {actionError ? (
        <StatusBanner tone="error">{actionError}</StatusBanner>
      ) : null}
      {deployment ? (
        <StatusBanner tone={syncTone(deployment.sync_state)}>
          {`Статус: ${syncLabel(deployment.sync_state)}`}
        </StatusBanner>
      ) : null}
      <ActionRow>
        <button
          type="button"
          className="btn btn-primary"
          disabled={!!busy || publishing}
          aria-busy={publishing}
          onClick={publish}
        >
          {publishing ? <CatalogProgress /> : 'Опубликовать каталог'}
        </button>
      </ActionRow>
      <ul className="sites-list">
        {releases.map((release) => (
          <li key={release.id} className="sites-list__item">
            <div>
              #{release.number} · {statusLabel(release.status)} ·{' '}
              <code>{release.stream || 'catalog'}</code>
            </div>
            <div className="sites-meta">{release.manifest_checksum}</div>
            <ActionRow>
              {(release.status === 'failed' ||
                release.status === 'unknown') && (
                <button
                  type="button"
                  className="btn"
                  disabled={!!busy}
                  onClick={() => retry(release.id)}
                >
                  Повторить отправку
                </button>
              )}
              {release.status === 'succeeded' && (
                <button
                  type="button"
                  className="btn"
                  disabled={!!busy}
                  onClick={() => rollback(release.id)}
                >
                  Вернуть эту версию
                </button>
              )}
            </ActionRow>
          </li>
        ))}
      </ul>
    </Panel>
  )
}
