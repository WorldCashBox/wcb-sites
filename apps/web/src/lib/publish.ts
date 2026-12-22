import { apiFetch } from '@/lib/api'
import { siteApiPath } from '@/lib/site'
import {
  ACTIVE_RELEASE_STATUSES,
  RELEASE_POLL_MS,
  type ReleaseRow,
} from '@/lib/releases'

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

type DeploymentState = {
  observed: { release_id: string } | null
}

export type PublishStream = 'content' | 'catalog' | 'blog'

export async function publishContentStream(siteKey: string): Promise<ReleaseRow> {
  const [homeV2, promotions, deploy] = await Promise.all([
    apiFetch<HomeEntry>(siteApiPath(siteKey, '/entries/home-v2')),
    apiFetch<PromotionEntry[]>(siteApiPath(siteKey, '/promotions')),
    apiFetch<DeploymentState>(siteApiPath(siteKey, '/deployment')),
  ])
  if (!homeV2.current_revision) {
    throw new Error('Сначала сохраните черновик главной.')
  }
  const promotionRevisionIds = promotions
    .filter((entry) => entry.current_revision !== null)
    .sort(
      (left, right) =>
        (left.current_revision?.payload.order ?? 0) -
        (right.current_revision?.payload.order ?? 0),
    )
    .map((entry) => entry.current_revision!.id)

  return apiFetch<ReleaseRow>(siteApiPath(siteKey, '/releases'), {
    method: 'POST',
    body: JSON.stringify({
      home_revision_id: homeV2.current_revision.id,
      promotion_revision_ids: promotionRevisionIds,
      expected_observed_release_id: deploy.observed?.release_id ?? null,
    }),
  })
}

export async function publishCatalogStream(siteKey: string): Promise<ReleaseRow> {
  const deploy = await apiFetch<DeploymentState>(
    siteApiPath(siteKey, '/catalog/deployment'),
  )
  return apiFetch<ReleaseRow>(siteApiPath(siteKey, '/catalog/releases'), {
    method: 'POST',
    body: JSON.stringify({
      expected_observed_release_id: deploy.observed?.release_id ?? null,
    }),
  })
}

export async function publishBlogStream(siteKey: string): Promise<ReleaseRow> {
  const deploy = await apiFetch<DeploymentState>(
    siteApiPath(siteKey, '/blog/deployment'),
  )
  return apiFetch<ReleaseRow>(siteApiPath(siteKey, '/blog/releases'), {
    method: 'POST',
    body: JSON.stringify({
      expected_observed_release_id: deploy.observed?.release_id ?? null,
    }),
  })
}

export async function publishStream(
  siteKey: string,
  stream: PublishStream,
): Promise<ReleaseRow> {
  if (stream === 'catalog') return publishCatalogStream(siteKey)
  if (stream === 'blog') return publishBlogStream(siteKey)
  return publishContentStream(siteKey)
}

function releaseListPath(stream: PublishStream): string {
  if (stream === 'catalog') return '/catalog/releases'
  if (stream === 'blog') return '/blog/releases'
  return '/releases'
}

export async function waitForRelease(
  siteKey: string,
  stream: PublishStream,
  releaseId: string,
  timeoutMs = 60_000,
): Promise<ReleaseRow> {
  const started = Date.now()
  while (Date.now() - started < timeoutMs) {
    const releases = await apiFetch<ReleaseRow[]>(
      siteApiPath(siteKey, releaseListPath(stream)),
    )
    const current = releases.find((release) => release.id === releaseId)
    if (current && !ACTIVE_RELEASE_STATUSES.has(current.status)) {
      return current
    }
    await new Promise((resolve) => setTimeout(resolve, RELEASE_POLL_MS))
  }
  throw new Error(
    'Публикация создана, но доставка ещё не завершилась. Откройте «Подробнее» и проверьте статус.',
  )
}

export async function publishAndWait(
  siteKey: string,
  stream: PublishStream,
): Promise<ReleaseRow> {
  const created = await publishStream(siteKey, stream)
  if (!ACTIVE_RELEASE_STATUSES.has(created.status)) return created
  return waitForRelease(siteKey, stream, created.id)
}

export function publishConfirmMessage(stream: PublishStream): string {
  if (stream === 'catalog') {
    return 'Опубликовать весь каталог? На сайте обновятся товары, категории и витрина.'
  }
  if (stream === 'blog') {
    return 'Доставить blog release на сайт? Публичные статьи сменятся только после обновления pin (CMS_BLOG_PUBLIC_RELEASE_ID).'
  }
  return 'Опубликовать главную и акции?'
}
