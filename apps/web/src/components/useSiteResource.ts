import { useEffect, useState } from 'react'
import { useActiveSite } from '@/components/ActiveSite'
import { apiFetch } from '@/lib/api'
import { siteApiPath } from '@/lib/site'

type Result<T> = { data?: T; error?: string }

export function useSiteResource<T>(suffix: string) {
  const { siteKey } = useActiveSite()
  const path = siteApiPath(siteKey, suffix)
  const [revision, setRevision] = useState(0)
  const [result, setResult] = useState<Result<T> & { path: string; revision: number }>()
  useEffect(() => {
    let active = true
    apiFetch<T>(path, { cache: 'no-store' }).then(data => {
      if (active) setResult({ path, revision, data })
    }).catch(error => {
      if (!active) return
      const message = error?.status === 403 ? 'Нужны права администратора.'
        : error?.status === 404 ? 'Раздел недоступен для этого сайта.' : 'Не удалось загрузить данные.'
      setResult({ path, revision, error: message })
    })
    return () => { active = false }
  }, [path, revision])
  const current = result?.path === path && revision === result.revision ? result : undefined
  return { data: current?.data, error: current?.error, reload: () => setRevision(v => v + 1) }
}
