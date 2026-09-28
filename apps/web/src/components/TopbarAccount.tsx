'use client'

import { useEffect, useState } from 'react'
import { ThemeToggle } from '@/components/wcb-shell'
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

/** Office-parity topbar account: theme, profile link, logout. */
export function TopbarAccount() {
  const [me, setMe] = useState<AuthMe | null>(null)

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
      /* still leave the app */
    }
    setDevToken(null)
    window.location.href = officeLoginUrl(
      typeof window !== 'undefined' ? window.location.origin : OFFICE_URL,
    )
  }

  const displayName = (me?.name || me?.email || '').trim()

  return (
    <>
      <ThemeToggle storageKey="wcb_sites_theme" />
      {displayName ? (
        <a
          href={`${OFFICE_URL}/profile`}
          className="topbar-user__name"
          title="Профиль"
        >
          {displayName}
        </a>
      ) : null}
      <button type="button" className="btn" onClick={() => void logout()}>
        Выйти
      </button>
    </>
  )
}
