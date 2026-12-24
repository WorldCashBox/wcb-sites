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
  office_requests?: boolean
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

type OfficeAuthContext = {
  sub: string
  orgId: string
}

type OfficeRefreshResult =
  | { state: 'authenticated'; context: OfficeAuthContext }
  | { state: 'unauthenticated' }
  | { state: 'unavailable' }

const OFFICE_URL = (
  process.env.NEXT_PUBLIC_OFFICE_URL || 'https://office.worldcashbox.ru'
).replace(/\/$/, '')

let officeAuthContext: OfficeAuthContext | null = null
let officeRefreshInFlight: Promise<OfficeRefreshResult> | null = null
let officeContextMismatch = false

const contextChangedError = () =>
  apiError(
    409,
    'session_context_changed',
    'Сессия пользователя или организации изменилась. Обновите страницу перед продолжением.',
  )

function authContextFrom(value: unknown): OfficeAuthContext | null {
  if (!value || typeof value !== 'object') return null
  const user = value as { id?: unknown; sub?: unknown; org_id?: unknown }
  const sub = typeof user.sub === 'string' ? user.sub : user.id
  if (typeof sub !== 'string' || typeof user.org_id !== 'string') return null
  const normalizedSub = sub.trim()
  const orgId = user.org_id.trim()
  if (!normalizedSub || !orgId) return null
  return { sub: normalizedSub, orgId }
}

function sameAuthContext(
  left: OfficeAuthContext | null,
  right: OfficeAuthContext,
): boolean {
  return Boolean(left && left.sub === right.sub && left.orgId === right.orgId)
}

function apiError(
  status: number,
  code: string,
  message: string,
  requestId = '',
): Error & {
  status: number
  body: ApiError
} {
  const body: ApiError = {
    error: { code, message, request_id: requestId },
  }
  const error = new Error(message) as Error & { status: number; body: ApiError }
  error.status = status
  error.body = body
  return error
}

async function confirmOfficeContext(): Promise<OfficeRefreshResult> {
  // A concurrent tab may win refresh-token rotation. Give its new cookie a
  // moment to arrive before deciding that the user needs to sign in again.
  for (let attempt = 0; attempt < 6; attempt += 1) {
    let response: Response
    try {
      response = await fetch(`${OFFICE_URL}/api/v1/auth/me`, {
        credentials: 'include',
        cache: 'no-store',
      })
    } catch {
      return { state: 'unavailable' }
    }

    if (response.ok) {
      try {
        const context = authContextFrom(await response.json())
        return context
          ? { state: 'authenticated', context }
          : { state: 'unavailable' }
      } catch {
        return { state: 'unavailable' }
      }
    }
    if (response.status !== 401) return { state: 'unavailable' }
    if (attempt < 5) {
      await new Promise((resolve) => setTimeout(resolve, 120))
    }
  }
  return { state: 'unauthenticated' }
}

async function refreshOfficeSession(): Promise<OfficeRefreshResult> {
  if (officeRefreshInFlight) return officeRefreshInFlight
  officeRefreshInFlight = (async () => {
    let response: Response
    try {
      response = await fetch(`${OFFICE_URL}/api/v1/auth/refresh`, {
        method: 'POST',
        credentials: 'include',
        cache: 'no-store',
      })
    } catch {
      return { state: 'unavailable' }
    }

    if (response.ok || response.status === 401) {
      return confirmOfficeContext()
    }
    // 403 commonly means Office rejected the configured Origin. Keep the CMS
    // open so a refresh/CORS problem cannot discard the editor state.
    return { state: 'unavailable' }
  })()
  try {
    return await officeRefreshInFlight
  } finally {
    officeRefreshInFlight = null
  }
}

function redirectToOfficeLogin(): void {
  if (typeof window === 'undefined') return
  window.setTimeout(() => {
    window.location.href = officeLoginUrl(window.location.href)
  }, 0)
}

function isSafeToReplay(method: string): boolean {
  return method === 'GET' || method === 'HEAD'
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
  hasRetried = false,
): Promise<T> {
  if (officeContextMismatch && path !== '/api/v1/auth/logout') {
    throw contextChangedError()
  }
  const headers = new Headers(init.headers || {})
  if (!headers.has('Content-Type') && init.body) {
    headers.set('Content-Type', 'application/json')
  }
  const officeProducts = path.startsWith('/office-products/')
  const officeBots = /^\/office-chatbots\/[a-z0-9-]+\/(policy|preview)$/.test(path)
  const devToken = officeBots || officeProducts ? null : getDevToken()
  if (devToken) {
    headers.set('Authorization', `Bearer ${devToken}`)
  }
  const url = officeBots
    ? OFFICE_URL + '/api/v1/chatbots/' + path.slice('/office-chatbots/'.length)
    : officeProducts
    ? OFFICE_URL + '/api/v1/products' + (path === '/office-products/' ? '' : path.slice('/office-products'.length))
    : '/backend' + path
  const response = await fetch(url, {
    ...init,
    headers,
    credentials: 'include',
  })
  if ((officeProducts || officeBots) && response.status === 401) {
    throw apiError(401, 'office_session', 'Обновите сессию Office и повторите запрос.', '')
  }

  if (response.status === 401 && !hasRetried && !isDevTokenUiEnabled()) {
    const previousContext = officeAuthContext
    const refreshed = await refreshOfficeSession()
    if (refreshed.state === 'unavailable') {
      throw apiError(
        503,
        'office_auth_unavailable',
        'Не удалось обновить сессию Office. Страница осталась открыта. Проверьте связь и повторите сохранение.',
        response.headers.get('x-request-id') || '',
      )
    }

    if (refreshed.state === 'unauthenticated') {
      redirectToOfficeLogin()
      throw apiError(
        401,
        'unauthorized',
        'Unauthorized',
        response.headers.get('x-request-id') || '',
      )
    }

    const method = (init.method || 'GET').toUpperCase()
    if (previousContext && !sameAuthContext(previousContext, refreshed.context)) {
      officeContextMismatch = true
      throw contextChangedError()
    }
    officeAuthContext = refreshed.context
    if (previousContext === null && !isSafeToReplay(method)) {
      throw contextChangedError()
    }

    return apiFetch<T>(path, init, true)
  }

  if (response.status === 401) {
    if (!isDevTokenUiEnabled()) redirectToOfficeLogin()
    throw apiError(
      401,
      'unauthorized',
      'Unauthorized',
      response.headers.get('x-request-id') || '',
    )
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
    const detail = data?.detail
    const message = error.error?.message || (typeof detail === 'string' ? detail : detail?.[0]?.msg)
      || 'Не удалось выполнить запрос к каталогу.'
    if (officeProducts) throw apiError(response.status, 'office_products', message, '')
    const err = new Error(message) as Error & {
      status: number
      body: ApiError
    }
    err.status = response.status
    err.body = error
    throw err
  }
  if (path === '/api/v1/auth/me') {
    const nextContext = authContextFrom(data)
    if (officeAuthContext && nextContext && !sameAuthContext(officeAuthContext, nextContext)) {
      officeContextMismatch = true
    } else {
      officeAuthContext = nextContext
    }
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
