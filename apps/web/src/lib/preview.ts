import { apiFetch } from '@/lib/api'
import { siteApiPath } from '@/lib/site'

export type PreviewOut = {
  id: string
  revision_id: string
  expires_at: string
  delivery_status: string
  preview_url: string | null
  error_code?: string | null
}

async function deliverPreviewIfNeeded(siteKey: string, created: PreviewOut) {
  if (created.delivery_status === 'unknown') {
    return apiFetch<PreviewOut>(
      siteApiPath(siteKey, `/previews/${created.id}/deliver`),
      { method: 'POST' },
    )
  }
  return created
}

export async function createHomePreview(
  siteKey: string,
  revisionId: string,
): Promise<PreviewOut> {
  const created = await apiFetch<PreviewOut>(
    siteApiPath(siteKey, '/previews'),
    {
      method: 'POST',
      body: JSON.stringify({ revision_id: revisionId }),
    },
  )
  return deliverPreviewIfNeeded(siteKey, created)
}

export async function createArticlePreview(
  siteKey: string,
  slug: string,
  revisionId: string,
): Promise<PreviewOut> {
  const created = await apiFetch<PreviewOut>(
    siteApiPath(siteKey, `/articles/${encodeURIComponent(slug)}/previews`),
    {
      method: 'POST',
      body: JSON.stringify({ revision_id: revisionId }),
    },
  )
  return deliverPreviewIfNeeded(siteKey, created)
}
