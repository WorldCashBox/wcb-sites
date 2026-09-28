'use client'

import type { ReactNode } from 'react'
import { ThemeToggle } from './ThemeToggle'

const DEFAULT_PROFILE_HREF = 'https://office.worldcashbox.ru/profile'

export type TopbarAccountProps = {
  /** Prefer Office JWT `name`; callers fall back to email. */
  displayName?: string
  /** Office apps use `/profile`; Hub/Sites use the Office URL. */
  profileHref?: string
  profileActive?: boolean
  themeStorageKey?: string
  onLogout: () => void
  logoutLabel?: string
  /** Before theme toggle (e.g. demo badge). */
  leading?: ReactNode
  /** After theme toggle, before profile (e.g. notification bell). */
  extra?: ReactNode
}

/**
 * Shared topbar account strip: theme, optional extras, profile name, logout.
 * Data fetching and logout side-effects stay in the app.
 */
export function TopbarAccount({
  displayName,
  profileHref = DEFAULT_PROFILE_HREF,
  profileActive = false,
  themeStorageKey,
  onLogout,
  logoutLabel = 'Выйти',
  leading,
  extra,
}: TopbarAccountProps) {
  const name = (displayName ?? '').trim()

  return (
    <>
      {leading}
      <ThemeToggle storageKey={themeStorageKey} />
      {extra}
      {name ? (
        <a
          href={profileHref}
          className={`topbar-user__name${profileActive ? ' is-active' : ''}`}
          title="Профиль"
        >
          {name}
        </a>
      ) : null}
      <button type="button" className="btn" onClick={onLogout}>
        {logoutLabel}
      </button>
    </>
  )
}
