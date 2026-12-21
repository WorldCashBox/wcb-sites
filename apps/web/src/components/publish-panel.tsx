'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { ActionRow, Panel, StatusBanner } from '@/components/ui'
import { ApiError, apiFetch } from '@/lib/api'
import { CatalogProgress } from '@/components/CatalogProgress'
import { useActiveSite } from '@/components/ActiveSite'
import { siteApiPath, siteAppPath } from '@/lib/site'
import {
  ACTIVE_RELEASE_STATUSES,
  DeploymentState,
  RELEASE_POLL_MS,
  ReleaseRow,
  humanStatus,
  humanSync,
  syncTone,
} from '@/lib/releases'
import {
  publishBlogStream,
  publishCatalogStream,
  publishConfirmMessage,
  publishContentStream,
} from '@/lib/publish'

type HomeEntry = {
  current_revision: { id: string; number: number } | null
}

type PromotionEntry = {
  current_revision: {
    id: string
    number: number
    payload: { id: number; order: number }
  } | null
}

type ActionBusy = 'content' | 'catalog' | 'blog' | 'retry' | 'rollback' | null
type LoadState = 'loading' | 'ready' | 'error'
type StreamKind = 'content' | 'catalog' | 'blog'

function formatError(error: unknown): string {
  const err = error as Error & { body?: ApiError; status?: number }
  if (err.status === 403) {
    return (
      err.body?.error?.message ||
      'Недостаточно прав для публикации (нужна роль publish/admin).'
    )
  }
  return err.body?.error?.message || err.message || 'Ошибка запроса'
}

export function PublishPanel({ catalogOnly = false }: { catalogOnly?: boolean }) {
  const { siteKey } = useActiveSite()
  // EVOBOX currently exposes the catalog stream only; do not query unsupported
  // homepage/blog endpoints and turn expected 404s into a false global error.
  const catalogOnlySite = catalogOnly || siteKey === 'evobox'
  const [loadState, setLoadState] = useState<LoadState>('loading')
  const [message, setMessage] = useState('')
  const [actionError, setActionError] = useState('')
  const [contentReleases, setContentReleases] = useState<ReleaseRow[]>([])
  const [catalogReleases, setCatalogReleases] = useState<ReleaseRow[]>([])
  const [blogReleases, setBlogReleases] = useState<ReleaseRow[]>([])
  const [contentDeploy, setContentDeploy] = useState<DeploymentState | null>(
    null,
  )
  const [catalogDeploy, setCatalogDeploy] = useState<DeploymentState | null>(
    null,
  )
  const [blogDeploy, setBlogDeploy] = useState<DeploymentState | null>(null)
  const [homeV2, setHomeV2] = useState<{ id: string; number: number } | null>(
    null,
  )
  const [legacyHome, setLegacyHome] = useState<{
    id: string
    number: number
  } | null>(null)
  const [promotionRevisions, setPromotionRevisions] = useState<string[]>([])
  const [busy, setBusy] = useState<ActionBusy>(null)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)

  const refresh = useCallback(async (silent = false) => {
    if (!silent) {
      setLoadState('loading')
      setMessage('')
    }
    try {
      if (catalogOnlySite) {
        const [releases, deployment] = await Promise.all([
          apiFetch<ReleaseRow[]>(siteApiPath(siteKey, '/catalog/releases')),
          apiFetch<DeploymentState>(siteApiPath(siteKey, '/catalog/deployment')),
        ])
        setCatalogReleases(releases)
        setCatalogDeploy(deployment)
        setLoadState('ready')
        return
      }
      const [
        home,
        homeV2Entry,
        promotions,
        contentList,
        contentDep,
        catalogList,
        catalogDep,
        blogList,
        blogDep,
      ] = await Promise.all([
        apiFetch<HomeEntry>(siteApiPath(siteKey, '/entries/home')),
        apiFetch<HomeEntry>(siteApiPath(siteKey, '/entries/home-v2')),
        apiFetch<PromotionEntry[]>(siteApiPath(siteKey, '/promotions')),
        apiFetch<ReleaseRow[]>(siteApiPath(siteKey, '/releases')),
        apiFetch<DeploymentState>(siteApiPath(siteKey, '/deployment')),
        apiFetch<ReleaseRow[]>(siteApiPath(siteKey, '/catalog/releases')),
        apiFetch<DeploymentState>(
          siteApiPath(siteKey, '/catalog/deployment'),
        ),
        apiFetch<ReleaseRow[]>(siteApiPath(siteKey, '/blog/releases')),
        apiFetch<DeploymentState>(siteApiPath(siteKey, '/blog/deployment')),
      ])
      setLegacyHome(home.current_revision)
      setHomeV2(homeV2Entry.current_revision)
      setPromotionRevisions(
        promotions
          .filter((entry) => entry.current_revision !== null)
          .sort(
            (left, right) =>
              (left.current_revision?.payload.order ?? 0) -
              (right.current_revision?.payload.order ?? 0),
          )
          .map((entry) => entry.current_revision!.id),
      )
      setContentReleases(contentList)
      setContentDeploy(contentDep)
      setCatalogReleases(catalogList)
      setCatalogDeploy(catalogDep)
      setBlogReleases(blogList)
      setBlogDeploy(blogDep)
      setLoadState('ready')
    } catch (error) {
      setLoadState('error')
      setMessage(formatError(error))
    }
  }, [catalogOnlySite, siteKey])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const needsPoll =
    contentReleases.some((row) => ACTIVE_RELEASE_STATUSES.has(row.status)) ||
    catalogReleases.some((row) => ACTIVE_RELEASE_STATUSES.has(row.status)) ||
    blogReleases.some((row) => ACTIVE_RELEASE_STATUSES.has(row.status))

  useEffect(() => {
    if (pollRef.current) {
      clearInterval(pollRef.current)
      pollRef.current = null
    }
    if (!needsPoll) return
    pollRef.current = setInterval(() => {
      void refresh(true)
    }, RELEASE_POLL_MS)
    return () => {
      if (pollRef.current) {
        clearInterval(pollRef.current)
        pollRef.current = null
      }
    }
  }, [needsPoll, refresh])

  async function publishContent() {
    if (!homeV2 || busy) return
    if (!window.confirm(publishConfirmMessage('content'))) {
      return
    }
    setBusy('content')
    setActionError('')
    try {
      const created = await publishContentStream(siteKey)
      setMessage(
        `Публикация #${created.number} создана (${humanStatus(created.status)}).`,
      )
      await refresh(true)
    } catch (error) {
      setActionError(formatError(error))
    } finally {
      setBusy(null)
    }
  }

  async function publishLegacyHome() {
    if (!legacyHome || busy) return
    const expected = contentDeploy?.observed?.release_id ?? null
    if (
      !window.confirm(
        'Опубликовать только старую версию главной (без медиа v2)? Обычно нужен основной путь «Главная + акции».',
      )
    ) {
      return
    }
    setBusy('content')
    setActionError('')
    try {
      const created = await apiFetch<ReleaseRow>(
        siteApiPath(siteKey, '/releases'),
        {
          method: 'POST',
          body: JSON.stringify({
            revision_id: legacyHome.id,
            expected_observed_release_id: expected,
          }),
        },
      )
      setMessage(`Публикация #${created.number}: ${humanStatus(created.status)}.`)
      await refresh(true)
    } catch (error) {
      setActionError(formatError(error))
    } finally {
      setBusy(null)
    }
  }

  const catalogPublishing = busy === 'catalog' || catalogReleases.some(row => ACTIVE_RELEASE_STATUSES.has(row.status))

  async function publishCatalog() {
    if (busy) return
    if (!window.confirm(publishConfirmMessage('catalog'))) {
      return
    }
    setBusy('catalog')
    setActionError('')
    try {
      await publishCatalogStream(siteKey)
      setMessage('')
      await refresh(true)
    } catch (error) {
      setActionError(formatError(error))
    } finally {
      setBusy(null)
    }
  }

  async function publishBlog() {
    if (busy) return
    if (!window.confirm(publishConfirmMessage('blog'))) {
      return
    }
    setBusy('blog')
    setActionError('')
    try {
      await publishBlogStream(siteKey)
      setMessage(
        'Blog release поставлен в очередь. Публичные статьи сменятся после обновления pin (CMS_BLOG_PUBLIC_RELEASE_ID).',
      )
      await refresh(true)
    } catch (error) {
      setActionError(formatError(error))
    } finally {
      setBusy(null)
    }
  }

  function streamPaths(kind: StreamKind, releaseId: string) {
    if (kind === 'content') {
      return {
        retry: siteApiPath(siteKey, `/releases/${releaseId}/retry`),
        rollback: siteApiPath(siteKey, `/releases/${releaseId}/rollback`),
        deploy: contentDeploy,
      }
    }
    if (kind === 'catalog') {
      return {
        retry: siteApiPath(siteKey, `/catalog/releases/${releaseId}/retry`),
        rollback: siteApiPath(
          siteKey,
          `/catalog/releases/${releaseId}/rollback`,
        ),
        deploy: catalogDeploy,
      }
    }
    return {
      retry: siteApiPath(siteKey, `/blog/releases/${releaseId}/retry`),
      rollback: siteApiPath(siteKey, `/blog/releases/${releaseId}/rollback`),
      deploy: blogDeploy,
    }
  }

  async function retry(kind: StreamKind, release: ReleaseRow) {
    if (busy) return
    if (release.status !== 'failed' && release.status !== 'unknown') return
    if (!window.confirm(`Повторить доставку публикации #${release.number}?`)) {
      return
    }
    setBusy('retry')
    setActionError('')
    const paths = streamPaths(kind, release.id)
    try {
      await apiFetch(paths.retry, {
        method: 'POST',
        body: kind === 'content' ? undefined : '{}',
      })
      setMessage(`Публикация #${release.number} снова в очереди.`)
      await refresh(true)
    } catch (error) {
      setActionError(formatError(error))
    } finally {
      setBusy(null)
    }
  }

  async function rollback(kind: StreamKind, release: ReleaseRow) {
    if (busy || release.status !== 'succeeded') return
    const paths = streamPaths(kind, release.id)
    const expected = paths.deploy?.observed?.release_id ?? null
    if (
      !window.confirm(
        `Откатить сайт к публикации #${release.number}? Будет создана новая запись отката.`,
      )
    ) {
      return
    }
    setBusy('rollback')
    setActionError('')
    try {
      await apiFetch(paths.rollback, {
        method: 'POST',
        body: JSON.stringify({ expected_observed_release_id: expected }),
      })
      setMessage(`Откат к #${release.number} запущен.`)
      await refresh(true)
    } catch (error) {
      setActionError(formatError(error))
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="sites-stack">
      {loadState === 'loading' && (
        <StatusBanner tone="info">Загрузка статуса…</StatusBanner>
      )}
      {loadState === 'error' && (
        <StatusBanner tone="error">
          {message}
          <ActionRow>
            <button type="button" className="btn" onClick={() => void refresh()}>
              Повторить
            </button>
          </ActionRow>
        </StatusBanner>
      )}
      {message && loadState === 'ready' && (
        <StatusBanner tone="info">{message}</StatusBanner>
      )}
      {actionError && <StatusBanner tone="error">{actionError}</StatusBanner>}

      {loadState === 'ready' && (
        <>
          {!catalogOnlySite ? <Panel
            title="Изменения сайта"
            lead="Главная и акции. Сначала сохраните черновики в разделах, затем опубликуйте здесь."
            headingId="publish-content"
          >
            {contentDeploy && (
              <StatusBanner tone={syncTone(contentDeploy.sync_state)}>
                Статус: {humanSync(contentDeploy.sync_state)}
              </StatusBanner>
            )}
            <p className="sites-meta">
              Черновик главной:{' '}
              {homeV2 ? `#${homeV2.number}` : 'нет — сохраните на странице '}
              {!homeV2 && (
                <Link href={siteAppPath(siteKey, '/home')}>Главная</Link>
              )}
              {homeV2 && (
                <>
                  {' '}
                  · акций в бандле: {promotionRevisions.length}
                </>
              )}
            </p>
            <ActionRow>
              <button
                type="button"
                className="btn btn-primary"
                disabled={!homeV2 || busy !== null}
                onClick={() => void publishContent()}
              >
                {busy === 'content'
                  ? 'Публикация…'
                  : homeV2
                    ? 'Опубликовать главную и акции'
                    : 'Сначала сохраните главную'}
              </button>
              <button
                type="button"
                className="btn"
                disabled={busy !== null}
                onClick={() => void refresh()}
              >
                Обновить статус
              </button>
              {needsPoll && (
                <span className="sites-meta">Идёт доставка…</span>
              )}
            </ActionRow>
            <ReleaseList
              releases={contentReleases}
              busy={busy}
              onRetry={(r) => void retry('content', r)}
              onRollback={(r) => void rollback('content', r)}
            />
            <details className="sites-support">
              <summary>Для поддержки</summary>
              <p className="sites-meta">
                Основной путь публикует текущий черновик главной (с медиа) и
                акции. Старый путь — только legacy-главная без v2-медиа.
              </p>
              <ActionRow>
                <button
                  type="button"
                  className="btn"
                  disabled={!legacyHome || busy !== null}
                  onClick={() => void publishLegacyHome()}
                >
                  {legacyHome
                    ? `Legacy: только главная #${legacyHome.number}`
                    : 'Нет legacy-черновика'}
                </button>
              </ActionRow>
              {contentDeploy?.desired && (
                <p className="sites-meta">
                  desired <code>{contentDeploy.desired.id}</code>
                  <br />
                  checksum{' '}
                  <code>{contentDeploy.desired.manifest_checksum}</code>
                </p>
              )}
            </details>
          </Panel> : null}

          <Panel
            title="Каталог"
            lead="Публикация обновит на сайте все сохранённые изменения каталога."
            headingId="publish-catalog"
          >
            {catalogDeploy && (
              <StatusBanner tone={syncTone(catalogDeploy.sync_state)}>
                Статус: {humanSync(catalogDeploy.sync_state)}
              </StatusBanner>
            )}
            <ActionRow>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy !== null || catalogPublishing}
                aria-busy={catalogPublishing}
                onClick={() => void publishCatalog()}
              >
                {catalogPublishing
                  ? <CatalogProgress />
                  : 'Опубликовать каталог'}
              </button>
              <Link
                className="btn"
                href={siteAppPath(siteKey, '/products')}
              >
                К товарам
              </Link>
            </ActionRow>
            <ReleaseList
              releases={catalogReleases}
              busy={busy}
              onRetry={(r) => void retry('catalog', r)}
              onRollback={(r) => void rollback('catalog', r)}
            />
          </Panel>

          {!catalogOnlySite ? <Panel
            title="Блог"
            lead="Статьи. Релиз доставляет snapshot; публичный сайт читает pin (CMS_BLOG_PUBLIC_RELEASE_ID) — новый release не становится публичным сам. Content Hub machine sync может создать release автоматически."
            headingId="publish-blog"
          >
            {blogDeploy && (
              <StatusBanner tone={syncTone(blogDeploy.sync_state)}>
                Статус: {humanSync(blogDeploy.sync_state)}
              </StatusBanner>
            )}
            <ActionRow>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy !== null}
                onClick={() => void publishBlog()}
              >
                {busy === 'blog' ? 'Публикация…' : 'Опубликовать блог'}
              </button>
            </ActionRow>
            <ReleaseList
              releases={blogReleases}
              busy={busy}
              onRetry={(r) => void retry('blog', r)}
              onRollback={(r) => void rollback('blog', r)}
            />
          </Panel> : null}
        </>
      )}
    </div>
  )
}

function ReleaseList({
  releases,
  busy,
  onRetry,
  onRollback,
}: {
  releases: ReleaseRow[]
  busy: ActionBusy
  onRetry: (release: ReleaseRow) => void
  onRollback: (release: ReleaseRow) => void
}) {
  if (releases.length === 0) {
    return (
      <StatusBanner tone="info">Публикаций ещё не было.</StatusBanner>
    )
  }
  return (
    <ul className="sites-list">
      {releases.map((release) => (
        <li key={release.id} className="sites-list__item">
          <div>
            <strong>#{release.number}</strong>{' '}
            {humanStatus(release.status)}
            {release.rollback_of_id && (
              <span className="muted"> · откат</span>
            )}
          </div>
          <div className="sites-meta" style={{ marginTop: 4 }}>
            {new Date(release.created_at).toLocaleString('ru-RU')}
            {release.items && release.items.length > 1 && (
              <> · {release.items.length} записей</>
            )}
          </div>
          <details className="sites-support">
            <summary>Для поддержки</summary>
            <code>{release.id}</code>
            <br />
            {release.manifest_checksum}
          </details>
          <ActionRow>
            {(release.status === 'failed' ||
              release.status === 'unknown') && (
              <button
                type="button"
                className="btn"
                disabled={busy !== null}
                onClick={() => onRetry(release)}
              >
                {busy === 'retry' ? 'Повтор…' : 'Повторить'}
              </button>
            )}
            {release.status === 'succeeded' && (
              <button
                type="button"
                className="btn"
                disabled={busy !== null}
                onClick={() => onRollback(release)}
              >
                {busy === 'rollback' ? 'Откат…' : 'Откатить'}
              </button>
            )}
          </ActionRow>
        </li>
      ))}
    </ul>
  )
}
