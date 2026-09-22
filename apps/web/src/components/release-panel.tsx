'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { StatusBanner } from '@/components/ui'
import { ApiError, apiFetch } from '@/lib/api'

type HomeEntry = {
  current_revision: { id: string; number: number } | null
}

type PromotionEntry = {
  current_revision: { id: string; number: number; payload: { id: number; order: number } } | null
}

export type ReleaseRow = {
  id: string
  number: number
  status: string
  environment: string
  manifest_checksum: string
  rollback_of_id: string | null
  revision_id: string
  items?: Array<{
    content_type: string
    schema_version: number
    entry_key: string
    revision_id: string
  }>
  created_by: string
  created_at: string
  observed_at: string | null
}

type DesiredRelease = {
  id: string
  number: number
  status: string
  manifest_checksum: string
  created_at: string
}

type ObservedDeployment = {
  release_id: string
  manifest_checksum: string
  observed_at: string
}

export type DeploymentState = {
  desired: DesiredRelease | null
  observed: ObservedDeployment | null
  sync_state: string
  environment: string
}

type LoadState = 'loading' | 'ready' | 'error'
type ActionBusy = 'publish' | 'retry' | 'rollback' | null

const POLL_MS = 4000
const ACTIVE_STATUSES = new Set(['queued', 'delivering'])

function statusLabel(status: string): string {
  switch (status) {
    case 'queued':
      return 'queued — в очереди'
    case 'delivering':
      return 'delivering — доставка'
    case 'succeeded':
      return 'succeeded — подтверждён'
    case 'failed':
      return 'failed — ошибка'
    case 'unknown':
      return 'unknown — нужен reconcile'
    default:
      return status
  }
}

function syncLabel(syncState: string): string {
  switch (syncState) {
    case 'in_sync':
      return 'in_sync — desired совпадает с observed'
    case 'pending':
      return 'pending — доставка ещё не подтверждена'
    case 'drift':
      return 'drift — desired и observed расходятся'
    default:
      return syncState
  }
}

function syncTone(syncState: string): 'info' | 'success' | 'warning' | 'error' {
  if (syncState === 'in_sync') return 'success'
  if (syncState === 'drift') return 'error'
  return 'warning'
}

function formatError(error: unknown): string {
  const err = error as Error & { body?: ApiError; status?: number }
  if (err.status === 403) {
    return (
      err.body?.error?.message ||
      'Недостаточно прав (нужна роль publish/admin). Черновик hero не затронут.'
    )
  }
  return err.body?.error?.message || err.message || 'Ошибка запроса'
}

export function ReleasePanel() {
  const [loadState, setLoadState] = useState<LoadState>('loading')
  const [message, setMessage] = useState('')
  const [actionError, setActionError] = useState('')
  const [releases, setReleases] = useState<ReleaseRow[]>([])
  const [deployment, setDeployment] = useState<DeploymentState | null>(null)
  const [revision, setRevision] = useState<{ id: string; number: number } | null>(
    null,
  )
  const [bundleRevision, setBundleRevision] = useState<{ id: string; number: number } | null>(null)
  const [promotionRevisions, setPromotionRevisions] = useState<string[]>([])
  const [busy, setBusy] = useState<ActionBusy>(null)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)

  const refresh = useCallback(async (silent = false) => {
    if (!silent) {
      setLoadState('loading')
      setMessage('')
    }
    try {
      const [home, homeV2, promotions, list, deploy] = await Promise.all([
        apiFetch<HomeEntry>('/api/v1/sites/worldcashbox/entries/home'),
        apiFetch<HomeEntry>('/api/v1/sites/worldcashbox/entries/home-v2'),
        apiFetch<PromotionEntry[]>('/api/v1/sites/worldcashbox/promotions'),
        apiFetch<ReleaseRow[]>('/api/v1/sites/worldcashbox/releases'),
        apiFetch<DeploymentState>('/api/v1/sites/worldcashbox/deployment'),
      ])
      setRevision(home.current_revision)
      setBundleRevision(homeV2.current_revision)
      setPromotionRevisions(
        promotions
          .filter((entry) => entry.current_revision !== null)
          .sort((left, right) =>
            (left.current_revision?.payload.order ?? 0) -
            (right.current_revision?.payload.order ?? 0),
          )
          .map((entry) => entry.current_revision!.id),
      )
      setReleases(list)
      setDeployment(deploy)
      setLoadState('ready')
      if (!silent) setMessage('')
    } catch (error) {
      setLoadState('error')
      setMessage(formatError(error))
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const needsPoll = releases.some((row) => ACTIVE_STATUSES.has(row.status))

  useEffect(() => {
    if (pollRef.current) {
      clearInterval(pollRef.current)
      pollRef.current = null
    }
    if (!needsPoll) return
    pollRef.current = setInterval(() => {
      void refresh(true)
    }, POLL_MS)
    return () => {
      if (pollRef.current) {
        clearInterval(pollRef.current)
        pollRef.current = null
      }
    }
  }, [needsPoll, refresh])

  async function publish() {
    if (!revision || busy) return
    const expected = deployment?.observed?.release_id ?? null
    const confirmText = expected
      ? `Опубликовать production release из revision #${revision.number}?\nОжидаемый observed: ${expected}`
      : `Опубликовать первый production release из revision #${revision.number}?\nObserved на receiver пока пуст.`
    if (!window.confirm(confirmText)) return
    setBusy('publish')
    setActionError('')
    try {
      const created = await apiFetch<ReleaseRow>(
        '/api/v1/sites/worldcashbox/releases',
        {
          method: 'POST',
          body: JSON.stringify({
            revision_id: revision.id,
            expected_observed_release_id: expected,
          }),
        },
      )
      setMessage(
        `Release #${created.number} создан со статусом ${created.status}. Доставку выполняет worker.`,
      )
      await refresh(true)
    } catch (error) {
      setActionError(formatError(error))
    } finally {
      setBusy(null)
    }
  }

  async function publishBundle() {
    if (!bundleRevision || busy) return
    const expected = deployment?.observed?.release_id ?? null
    if (
      !window.confirm(
        `Создать dark Slice 05 release из page.home@2 revision #${bundleRevision.number} и ${promotionRevisions.length} акций?\nПубличный renderer не переключается.`,
      )
    ) return
    setBusy('publish')
    setActionError('')
    try {
      const created = await apiFetch<ReleaseRow>(
        '/api/v1/sites/worldcashbox/releases',
        {
          method: 'POST',
          body: JSON.stringify({
            home_revision_id: bundleRevision.id,
            promotion_revision_ids: promotionRevisions,
            expected_observed_release_id: expected,
          }),
        },
      )
      setMessage(
        `Dark bundle #${created.number} создан: ${created.items?.length ?? 0} entries.`,
      )
      await refresh(true)
    } catch (error) {
      setActionError(formatError(error))
    } finally {
      setBusy(null)
    }
  }

  async function retry(release: ReleaseRow) {
    if (busy) return
    if (release.status !== 'failed' && release.status !== 'unknown') return
    if (
      !window.confirm(
        `Повторить доставку release #${release.number} (${release.status})?\nБудет создана новая outbox generation.`,
      )
    ) {
      return
    }
    setBusy('retry')
    setActionError('')
    try {
      const updated = await apiFetch<ReleaseRow>(
        `/api/v1/sites/worldcashbox/releases/${release.id}/retry`,
        { method: 'POST' },
      )
      setMessage(
        `Release #${updated.number} поставлен в очередь повторно (${updated.status}).`,
      )
      await refresh(true)
    } catch (error) {
      setActionError(formatError(error))
    } finally {
      setBusy(null)
    }
  }

  async function rollback(release: ReleaseRow) {
    if (busy) return
    if (release.status !== 'succeeded') return
    const expected = deployment?.observed?.release_id ?? null
    const confirmText = expected
      ? `Откатить observed к release #${release.number}?\nБудет создан новый release (rollback_of=${release.id}).\nОжидаемый observed: ${expected}`
      : `Откатить к release #${release.number}?\nБудет создан новый release (rollback_of=${release.id}).\nObserved на receiver пока пуст.`
    if (!window.confirm(confirmText)) return
    setBusy('rollback')
    setActionError('')
    try {
      const created = await apiFetch<ReleaseRow>(
        `/api/v1/sites/worldcashbox/releases/${release.id}/rollback`,
        {
          method: 'POST',
          body: JSON.stringify({
            expected_observed_release_id: expected,
          }),
        },
      )
      setMessage(
        `Rollback release #${created.number} создан со статусом ${created.status}.`,
      )
      await refresh(true)
    } catch (error) {
      setActionError(formatError(error))
    } finally {
      setBusy(null)
    }
  }

  return (
    <section style={{ marginTop: 40 }} aria-labelledby="release-panel-heading">
      <h2 id="release-panel-heading" style={{ fontSize: 20, marginBottom: 8 }}>
        Production release · page.home
      </h2>
      <p style={{ color: '#445466', marginTop: 0 }}>
        Публикация создаёт immutable release и outbox-событие. Публичный сайт пока
        не читает CMS-снимки (dark receiver). Черновик hero редактируется отдельно.
      </p>

      {loadState === 'loading' && (
        <StatusBanner tone="info">Загрузка релизов и deployment…</StatusBanner>
      )}
      {loadState === 'error' && (
        <StatusBanner tone="error">
          {message}
          <div style={{ marginTop: 8 }}>
            <button type="button" onClick={() => void refresh()}>
              Повторить загрузку
            </button>
          </div>
        </StatusBanner>
      )}
      {message && loadState === 'ready' && (
        <StatusBanner tone="info">{message}</StatusBanner>
      )}
      {actionError && (
        <StatusBanner tone="error">{actionError}</StatusBanner>
      )}

      {deployment && loadState === 'ready' && (
        <StatusBanner tone={syncTone(deployment.sync_state)}>
          <strong>Deployment ({deployment.environment})</strong>
          <div style={{ marginTop: 6 }}>
            sync_state: <code>{syncLabel(deployment.sync_state)}</code>
          </div>
          <div style={{ marginTop: 6, fontSize: 13 }}>
            desired:{' '}
            {deployment.desired ? (
              <>
                #{deployment.desired.number} · {statusLabel(deployment.desired.status)}{' '}
                · <code>{deployment.desired.id}</code>
                <br />
                checksum <code>{deployment.desired.manifest_checksum}</code>
              </>
            ) : (
              <em>нет</em>
            )}
          </div>
          <div style={{ marginTop: 6, fontSize: 13 }}>
            observed:{' '}
            {deployment.observed ? (
              <>
                <code>{deployment.observed.release_id}</code>
                <br />
                checksum <code>{deployment.observed.manifest_checksum}</code>
                <br />
                at{' '}
                <time dateTime={deployment.observed.observed_at}>
                  {new Date(deployment.observed.observed_at).toLocaleString('ru-RU')}
                </time>
              </>
            ) : (
              <em>нет (receiver ещё не подтвердил release)</em>
            )}
          </div>
        </StatusBanner>
      )}

      {loadState === 'ready' && (
        <div style={{ marginBottom: 16 }}>
          <button
            type="button"
            style={buttonStyle}
            disabled={!revision || busy !== null}
            onClick={() => void publish()}
          >
            {busy === 'publish'
              ? 'Публикация…'
              : revision
                ? `Опубликовать revision #${revision.number}`
                : 'Нет текущей revision'}
          </button>
          <button
            type="button"
            style={{ ...buttonStyle, marginLeft: 8, background: '#2f6b4f' }}
            disabled={!bundleRevision || busy !== null}
            onClick={() => void publishBundle()}
          >
            {busy === 'publish'
              ? 'Публикация…'
              : bundleRevision
                ? `Dark bundle v2 + ${promotionRevisions.length} акций`
                : 'Сначала сохраните page.home@2'}
          </button>
          <button
            type="button"
            style={{ ...buttonStyle, marginLeft: 8, background: '#445466' }}
            disabled={busy !== null}
            onClick={() => void refresh()}
          >
            Обновить
          </button>
          {needsPoll && (
            <span style={{ marginLeft: 12, color: '#445466', fontSize: 13 }}>
              Автообновление, пока есть queued/delivering…
            </span>
          )}
        </div>
      )}

      {loadState === 'ready' && releases.length === 0 && (
        <StatusBanner tone="info">Релизов ещё нет.</StatusBanner>
      )}

      {loadState === 'ready' && releases.length > 0 && (
        <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
          {releases.map((release) => (
            <li key={release.id} style={rowStyle}>
              <div>
                <strong>#{release.number}</strong>{' '}
                <code style={{ fontSize: 12 }}>{statusLabel(release.status)}</code>
                {release.rollback_of_id && (
                  <span style={{ marginLeft: 8, color: '#445466', fontSize: 13 }}>
                    rollback_of <code>{release.rollback_of_id}</code>
                  </span>
                )}
              </div>
              <div style={{ fontSize: 13, color: '#445466', marginTop: 4 }}>
                <code>{release.id}</code>
                <br />
                revision <code>{release.revision_id}</code>
                {release.items && release.items.length > 1 && (
                  <>
                    <br />
                    bundle: {release.items.length} entries
                  </>
                )}
                <br />
                {release.manifest_checksum}
                <br />
                {new Date(release.created_at).toLocaleString('ru-RU')} ·{' '}
                {release.created_by}
              </div>
              <div style={{ marginTop: 8 }}>
                {(release.status === 'failed' || release.status === 'unknown') && (
                  <button
                    type="button"
                    style={secondaryButtonStyle}
                    disabled={busy !== null}
                    onClick={() => void retry(release)}
                  >
                    {busy === 'retry' ? 'Retry…' : 'Retry'}
                  </button>
                )}
                {release.status === 'succeeded' && (
                  <button
                    type="button"
                    style={secondaryButtonStyle}
                    disabled={busy !== null}
                    onClick={() => void rollback(release)}
                  >
                    {busy === 'rollback' ? 'Rollback…' : 'Rollback'}
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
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

const secondaryButtonStyle = {
  ...buttonStyle,
  background: '#5b6b7c',
  padding: '8px 12px',
  fontSize: 13,
} as const

const rowStyle = {
  marginBottom: 12,
  padding: 12,
  border: '1px solid #c5d0da',
  borderRadius: 8,
  background: '#fff',
} as const
