import type { Site } from '@/lib/api'

const LAST_SITE_KEY = 'wcb_sites_last_site_key'

/** API path under /api/v1/sites/{siteKey}/… */
export function siteApiPath(siteKey: string, suffix: string): string {
  const path = suffix.startsWith('/') ? suffix : `/${suffix}`
  return `/api/v1/sites/${encodeURIComponent(siteKey)}${path}`
}

/** App route under /{siteKey}/… */
export function siteAppPath(siteKey: string, suffix = ''): string {
  const path = !suffix
    ? ''
    : suffix.startsWith('/')
      ? suffix
      : `/${suffix}`
  return `/${encodeURIComponent(siteKey)}${path}`
}

/**
 * Strip /{siteKey} prefix from pathname for section matching.
 * `/worldcashbox/catalog/products` → `/catalog/products`
 */
export function pathWithinSite(pathname: string, siteKey: string): string {
  const prefix = `/${siteKey}`
  if (pathname === prefix) return '/'
  if (pathname.startsWith(`${prefix}/`)) {
    return pathname.slice(prefix.length) || '/'
  }
  return pathname
}

/** Keep the same section when switching sites. */
export function remapPathToSite(
  pathname: string,
  fromKey: string,
  toKey: string,
): string {
  const within = pathWithinSite(pathname, fromKey)
  return siteAppPath(toKey, within === '/' ? '' : within)
}

export function readLastSiteKey(): string | null {
  if (typeof window === 'undefined') return null
  try {
    return localStorage.getItem(LAST_SITE_KEY)
  } catch {
    return null
  }
}

export function writeLastSiteKey(siteKey: string) {
  if (typeof window === 'undefined') return
  try {
    localStorage.setItem(LAST_SITE_KEY, siteKey)
  } catch {
    /* ignore */
  }
}

export function resolveEntrySite(sites: Site[]): Site | null {
  if (sites.length === 0) return null
  if (sites.length === 1) return sites[0]
  const last = readLastSiteKey()
  if (last) {
    const found = sites.find((s) => s.site_key === last)
    if (found) return found
  }
  return null
}

export function chatbotUrl(siteKey: string, history = false, conversation?: string): string {
  const office = process.env.NEXT_PUBLIC_OFFICE_URL || 'https://office.worldcashbox.ru'
  const url = new URL('/chatbots', office)
  url.searchParams.set('site', siteKey)
  if (history) url.searchParams.set('view', 'history')
  if (conversation) url.searchParams.set('conversation', conversation)
  return url.href
}

export function requestsUrl(siteKey: string, inquiry?: string | null): string {
  const office = process.env.NEXT_PUBLIC_OFFICE_URL || 'https://office.worldcashbox.ru'
  const url = new URL('/requests', office)
  url.searchParams.set('site', siteKey)
  if (inquiry) url.searchParams.set('inquiry', inquiry)
  return url.href
}
