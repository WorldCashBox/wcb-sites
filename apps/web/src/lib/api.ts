export type SiteSettingsPayload = {
  brand_name: string
  phone: {
    e164: string
    display: string
  }
  email: string
  address: {
    region: string
    locality: string
    street: string
    office: string
  }
  footer: {
    contact_copy: string
  }
}

export type Revision = {
  id: string
  number: number
  payload: SiteSettingsPayload
  payload_checksum: string
  base_revision_id: string | null
  created_by: string
  created_at: string
}

export type EntryResponse = {
  id: string
  site_key: string
  content_type: string
  schema_version: number
  entry_key: string
  current_revision: Revision | null
}

export type Site = {
  id: string
  org_id: string
  site_key: string
  name: string
  origins: Record<string, string>
  active: boolean
}

export type ApiError = {
  error: {
    code: string
    message: string
    request_id: string
    details?: {
      expected?: string
      actual?: string
      fields?: Array<{ path: string; message: string }>
      count?: number
      products?: Array<{
        product_id: string
        product_name?: string | null
        category?: string | null
        subcategory?: string | null
      }>
    }
  }
}

/** In-memory only; never localStorage. Cleared on full page reload. */
let memoryDevToken: string | null = null

export function isDevTokenUiEnabled(): boolean {
  return process.env.NEXT_PUBLIC_SITES_ALLOW_DEV_TOKEN === '1'
}

export function getDevToken(): string | null {
  if (!isDevTokenUiEnabled()) return null
  return memoryDevToken
}

export function setDevToken(token: string | null) {
  if (!isDevTokenUiEnabled()) {
    memoryDevToken = null
    return
  }
  memoryDevToken = token ? token.trim() : null
}

export function officeLoginUrl(returnUrl: string): string {
  const office =
    process.env.NEXT_PUBLIC_OFFICE_URL || 'https://office.worldcashbox.ru'
  const next = encodeURIComponent(returnUrl)
  return `${office.replace(/\/$/, '')}/login?next=${next}`
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {})
  if (!headers.has('Content-Type') && init.body) {
    headers.set('Content-Type', 'application/json')
  }
  const devToken = getDevToken()
  if (devToken) {
    headers.set('Authorization', `Bearer ${devToken}`)
  }
  const response = await fetch(`/backend${path}`, {
    ...init,
    headers,
    credentials: 'include',
  })

  if (response.status === 401) {
    if (typeof window !== 'undefined' && !isDevTokenUiEnabled()) {
      window.location.href = officeLoginUrl(window.location.href)
    }
    const error = {
      error: {
        code: 'unauthorized',
        message: 'Unauthorized',
        request_id: response.headers.get('x-request-id') || '',
      },
    } as ApiError
    const err = new Error(error.error.message) as Error & {
      status: number
      body: ApiError
    }
    err.status = 401
    err.body = error
    throw err
  }

  const text = await response.text()
  const data = text ? JSON.parse(text) : null
  if (!response.ok) {
    const error = (data || {
      error: {
        code: 'http_error',
        message: response.statusText,
        request_id: response.headers.get('x-request-id') || '',
      },
    }) as ApiError
    const err = new Error(error.error.message) as Error & {
      status: number
      body: ApiError
    }
    err.status = response.status
    err.body = error
    throw err
  }
  return data as T
}

export function emptyPayload(): SiteSettingsPayload {
  return {
    brand_name: '',
    phone: { e164: '', display: '' },
    email: '',
    address: { region: '', locality: '', street: '', office: '' },
    footer: { contact_copy: '' },
  }
}
