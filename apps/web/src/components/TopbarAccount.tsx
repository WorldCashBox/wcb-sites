'use client'

import { useEffect, useState } from 'react'
import { TopbarAccount as SharedTopbarAccount } from '@/components/wcb-shell'
import {
  apiFetch,
  officeLoginUrl,
  setDevToken,
} from '@/lib/api'

const OFFICE_URL = (
  process.env.NEXT_PUBLIC_OFFICE_URL || 'https://office.worldcashbox.ru'
).replace(/\/$/, '')

type AuthMe = {
  name: string
  email: string
}

function topbarGivenName(me: AuthMe | null): string {
  if (!me) return ''
  const parts = (me.name || '').trim().split(/\s+/).filter(Boolean)
  if (parts.length >= 2) return parts[1]
  if (parts.length === 1) return parts[0]
  return (me.email || '').trim()
}

/** Loads session and renders shared `@wcb/ui` TopbarAccount. */
export function TopbarAccount() {
  const [me, setMe] = useState<AuthMe | null>(null)
  const [logoutError, setLogoutError] = useState('')

  useEffect(() => {
    let cancelled = false
    void apiFetch<AuthMe>('/api/v1/auth/me')
      .then((user) => {
        if (!cancelled) setMe(user)
      })
      .catch(() => {
        if (!cancelled) setMe(null)
      })
    return () => {
      cancelled = true
    }
  }, [])

  async function logout() {
    try {
      await apiFetch<{ ok: boolean }>('/api/v1/auth/logout', { method: 'POST' })
    } catch {
      setLogoutError('Не удалось завершить выход. Проверьте связь и повторите попытку.')
      return
    }
    setDevToken(null)
    window.location.href = officeLoginUrl(
      typeof window !== 'undefined' ? window.location.origin : OFFICE_URL,
    )
  }

  return (
    <SharedTopbarAccount
      displayName={topbarGivenName(me)}
      profileHref={`${OFFICE_URL}/profile`}
      onLogout={() => void logout()}
      extra={logoutError ? <span role="alert">{logoutError}</span> : undefined}
    />
  )
}
