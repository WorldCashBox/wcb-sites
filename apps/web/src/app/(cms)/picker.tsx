'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import {
  AppShell,
  BrandLockup,
  type AppShellLinkProps,
} from '@/components/wcb-shell'
import { IconOffice } from '@/components/SitesIcons'
import { TopbarAccount } from '@/components/TopbarAccount'
import { ActionRow, StatusBanner } from '@/components/ui'
import { ApiError, Site, apiFetch } from '@/lib/api'
import {
  resolveEntrySite,
  siteAppPath,
  writeLastSiteKey,
} from '@/lib/site'

function SoftLink({ href, className, children, onClick, ...rest }: AppShellLinkProps) {
  return (
    <Link href={href} className={className} onClick={onClick} {...rest}>
      {children}
    </Link>
  )
}

const OFFICE_URL = (
  process.env.NEXT_PUBLIC_OFFICE_URL || 'https://office.worldcashbox.ru'
).replace(/\/$/, '')

export default function SitePickerPage() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const forcePick = searchParams.get('pick') === '1'
  const [sites, setSites] = useState<Site[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const loaded = await apiFetch<Site[]>('/api/v1/sites')
        if (cancelled) return
        if (!forcePick) {
          const entry = resolveEntrySite(loaded)
          if (entry) {
            writeLastSiteKey(entry.site_key)
            router.replace(siteAppPath(entry.site_key))
            return
          }
        }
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
  }, [router, forcePick])

  function openSite(site: Site) {
    writeLastSiteKey(site.site_key)
    router.push(siteAppPath(site.site_key))
  }

  return (
    <AppShell
      brand={
        <BrandLockup
          href="/"
          subtitle="Sites"
          ariaLabel="WorldCashbox Sites"
          linkComponent={SoftLink}
        />
      }
      nav={[
        {
          id: 'office',
          label: 'Офис',
          href: OFFICE_URL,
          external: true,
          icon: <IconOffice size={18} />,
        },
      ]}
      title="Сайты"
      themeStorageKey="wcb_sites_theme"
      sidebarStorageKey="wcb_sites_sidebar_mode"
      sidebarLabel="Навигация Sites"
      topbarEnd={<TopbarAccount />}
      linkComponent={SoftLink}
    >
      <p className="page-lead">Выберите сайт для работы в CMS</p>
      <div className="sites-stack">
        {error && <StatusBanner tone="error">{error}</StatusBanner>}
        {!sites && !error && (
          <StatusBanner tone="info">Загрузка…</StatusBanner>
        )}
        {sites && sites.length === 0 && (
          <StatusBanner tone="info">
            Нет доступных сайтов для этой организации. Добавьте сайт в реестре
            Office и выполните reconcile.
          </StatusBanner>
        )}
        {sites && sites.length > 0 && (
          <ul className="sites-list">
            {sites.map((site) => (
              <li key={site.id} className="sites-list__item">
                <div className="sites-picker-row">
                  <div>
                    <strong>{site.name}</strong>
                    <div className="sites-meta">
                      <code>{site.site_key}</code>
                      {!site.active && ' · неактивен'}
                    </div>
                  </div>
                  <ActionRow>
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => openSite(site)}
                    >
                      Открыть
                    </button>
                    <Link className="btn" href={siteAppPath(site.site_key)}>
                      Обзор
                    </Link>
                  </ActionRow>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </AppShell>
  )
}
