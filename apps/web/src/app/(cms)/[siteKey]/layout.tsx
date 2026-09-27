'use client'

import { useEffect, useState, type ReactNode } from 'react'
import { useParams, useRouter } from 'next/navigation'
import { SitesShell } from '@/components/SitesShell'
import { ActiveSiteProvider } from '@/components/ActiveSite'
import {
  EditorChromeBar,
  EditorChromeProvider,
} from '@/components/EditorChrome'
import { StatusBanner } from '@/components/ui'
import { ApiError, Site, apiFetch } from '@/lib/api'
import { writeLastSiteKey } from '@/lib/site'

export default function SiteLayout({ children }: { children: ReactNode }) {
  const params = useParams()
  const router = useRouter()
  const siteKey = String(params.siteKey || '')
  const [sites, setSites] = useState<Site[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const loaded = await apiFetch<Site[]>('/api/v1/sites')
        if (cancelled) return
        const active = loaded.find((s) => s.site_key === siteKey)
        if (!active) {
          router.replace('/')
          return
        }
        writeLastSiteKey(siteKey)
        setSites(loaded)
      } catch (err) {
        const error = err as Error & { body?: ApiError; status?: number }
        if (error.status === 401) return
        if (!cancelled) {
          setError(error.body?.error?.message || error.message || 'Ошибка')
        }
      }
    })()
    return () => {
      cancelled = true
    }
  }, [siteKey, router])

  if (error) {
    return (
      <SitesShell siteKey={siteKey} sites={[]} site={null}>
        <StatusBanner tone="error">{error}</StatusBanner>
      </SitesShell>
    )
  }

  if (!sites) {
    return (
      <SitesShell siteKey={siteKey} sites={[]} site={null}>
        <StatusBanner tone="info">Загрузка…</StatusBanner>
      </SitesShell>
    )
  }

  const site = sites.find((s) => s.site_key === siteKey)
  if (!site) {
    return (
      <SitesShell siteKey={siteKey} sites={sites} site={null}>
        <StatusBanner tone="info">Перенаправление…</StatusBanner>
      </SitesShell>
    )
  }

  return (
    <ActiveSiteProvider site={site} sites={sites}>
      <EditorChromeProvider>
        <SitesShell
          siteKey={siteKey}
          sites={sites}
          site={site}
          pageActions={<EditorChromeBar />}
        >
          {children}
        </SitesShell>
      </EditorChromeProvider>
    </ActiveSiteProvider>
  )
}
