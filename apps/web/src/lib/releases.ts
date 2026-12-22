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

export function publishSuccessMessage(release: Pick<ReleaseRow, 'number' | 'status'>): string {
  if (release.status === 'succeeded') {
    return `Публикация #${release.number} доставлена.`
  }
  return `Публикация #${release.number}: ${humanStatus(release.status)}.`
}

export function publishFailureMessage(release: Pick<ReleaseRow, 'number' | 'status'>): string {
  if (release.status === 'failed') {
    return `Публикация #${release.number} завершилась с ошибкой доставки. Откройте «Подробнее», чтобы повторить.`
  }
  if (release.status === 'unknown') {
    return `Публикация #${release.number} требует проверки. Откройте «Подробнее».`
  }
  return `Публикация #${release.number} не завершилась.`
}

/** Human-facing status for editors */
export function humanStatus(status: string): string {
  switch (status) {
    case 'queued':
      return 'В очереди'
    case 'delivering':
      return 'Отправляется'
    case 'succeeded':
      return 'На сайте'
    case 'failed':
      return 'Ошибка'
    case 'unknown':
      return 'Нужна проверка'
    default:
      return status
  }
}

export function humanSync(syncState: string): string {
  switch (syncState) {
    case 'in_sync':
      return 'актуально'
    case 'pending':
      return 'отправка…'
    case 'drift':
      return 'есть расхождение'
    default:
      return syncState
  }
}

/** @deprecated prefer humanStatus */
export function statusLabel(status: string): string {
  return humanStatus(status)
}

/** @deprecated prefer humanSync */
export function syncLabel(syncState: string): string {
  return humanSync(syncState)
}

export function syncTone(
  syncState: string,
): 'info' | 'success' | 'warning' | 'error' {
  if (syncState === 'in_sync') return 'success'
  if (syncState === 'drift') return 'error'
  return 'warning'
}
