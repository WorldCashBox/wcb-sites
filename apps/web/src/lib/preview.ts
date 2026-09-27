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
  if (created.delivery_status === 'unknown') {
    return apiFetch<PreviewOut>(
      siteApiPath(siteKey, `/previews/${created.id}/deliver`),
      { method: 'POST' },
    )
  }
  return created
}
