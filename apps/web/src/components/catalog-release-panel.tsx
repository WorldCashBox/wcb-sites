'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { StatusBanner } from '@/components/ui'
import { ApiError, apiFetch } from '@/lib/api'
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
      'Недостаточно прав (нужна роль publish/admin).'
    )
  }
  return err.body?.error?.message || err.message || 'Ошибка запроса'
}

export function CatalogReleasePanel() {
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
        apiFetch<ReleaseRow[]>('/api/v1/sites/worldcashbox/catalog/releases'),
        apiFetch<DeploymentState>('/api/v1/sites/worldcashbox/catalog/deployment'),
      ])
      setReleases(list)
      setDeployment(deploy)
      setLoadState('ready')
    } catch (error) {
      setLoadState('error')
      setMessage(formatError(error))
    }
  }, [])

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

  async function publish() {
    if (busy) return
    setBusy('publish')
    setActionError('')
    try {
      await apiFetch<ReleaseRow>('/api/v1/sites/worldcashbox/catalog/releases', {
        method: 'POST',
        body: JSON.stringify({
          expected_observed_release_id: deployment?.observed?.release_id || null,
        }),
      })
      await refresh(true)
      setMessage('Catalog release поставлен в очередь (dark delivery).')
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
        `/api/v1/sites/worldcashbox/catalog/releases/${releaseId}/retry`,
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
        `/api/v1/sites/worldcashbox/catalog/releases/${releaseId}/rollback`,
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
    <section style={{ marginTop: 40 }} aria-labelledby="catalog-release-heading">
      <h2 id="catalog-release-heading" style={{ fontSize: 20 }}>
        Catalog release (dark)
      </h2>
      <p style={{ fontSize: 13, color: '#5b6b7c' }}>
        stream=catalog · worldcashbox-catalog@1 · не пишет products.json
      </p>
      {loadState === 'loading' ? <StatusBanner tone="info">Загрузка…</StatusBanner> : null}
      {message ? <StatusBanner tone="info">{message}</StatusBanner> : null}
      {actionError ? <StatusBanner tone="error">{actionError}</StatusBanner> : null}
      {deployment ? (
        <StatusBanner tone={syncTone(deployment.sync_state)}>
          {`Deployment: ${syncLabel(deployment.sync_state)}`}
        </StatusBanner>
      ) : null}
      <button type="button" style={buttonStyle} disabled={!!busy} onClick={publish}>
        Создать catalog release
      </button>
      <ul style={{ listStyle: 'none', padding: 0, marginTop: 16 }}>
        {releases.map((release) => (
          <li
            key={release.id}
            style={{
              border: '1px solid #d7dee7',
              borderRadius: 8,
              padding: 12,
              marginBottom: 8,
            }}
          >
            <div>
              #{release.number} · {statusLabel(release.status)} ·{' '}
              <code>{release.stream || 'catalog'}</code>
            </div>
            <div style={{ fontSize: 12, color: '#5b6b7c' }}>
              {release.manifest_checksum}
            </div>
            <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
              {(release.status === 'failed' || release.status === 'unknown') && (
                <button
                  type="button"
                  style={buttonStyle}
                  disabled={!!busy}
                  onClick={() => retry(release.id)}
                >
                  Retry
                </button>
              )}
              {release.status === 'succeeded' && (
                <button
                  type="button"
                  style={buttonStyle}
                  disabled={!!busy}
                  onClick={() => rollback(release.id)}
                >
                  Rollback
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}

const buttonStyle = {
  border: 'none',
  borderRadius: 8,
  padding: '10px 14px',
  background: '#1f4b6e',
  color: '#fff',
  fontSize: 14,
  cursor: 'pointer',
} as const
