export type ReleaseItem = {
  content_type: string
  schema_version: number
  entry_key: string
  revision_id: string
}

export type ReleaseRow = {
  id: string
  number: number
  status: string
  environment: string
  stream?: string
  manifest_checksum: string
  rollback_of_id: string | null
  revision_id: string
  items?: ReleaseItem[]
  created_by: string
  created_at: string
  observed_at: string | null
}

export type DesiredRelease = {
  id: string
  number: number
  status: string
  manifest_checksum: string
  created_at: string
}

export type ObservedDeployment = {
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

export const RELEASE_POLL_MS = 4000
export const ACTIVE_RELEASE_STATUSES = new Set(['queued', 'delivering'])

export function statusLabel(status: string): string {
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

export function syncLabel(syncState: string): string {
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

export function syncTone(syncState: string): 'info' | 'success' | 'warning' | 'error' {
  if (syncState === 'in_sync') return 'success'
  if (syncState === 'drift') return 'error'
  return 'warning'
}
