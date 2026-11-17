'use client'

import type { ReactNode } from 'react'

const DEFAULT_PROFILE_HREF = 'https://office.worldcashbox.ru/profile'

export type TopbarAccountProps = {
  /** Given name for the profile link (not full FIO). */
  displayName?: string
  /** Office apps use `/profile`; Hub/Sites use the Office URL. */
  profileHref?: string
  profileActive?: boolean
  onLogout: () => void
  logoutLabel?: string
  /** Before account actions (e.g. demo badge). */
  leading?: ReactNode
  /** Before profile (e.g. notification bell). */
  extra?: ReactNode
}

/**
 * Shared topbar account strip: optional extras, profile name, logout.
 * Data fetching and logout side-effects stay in the app.
 */
export function TopbarAccount({
  displayName,
  profileHref = DEFAULT_PROFILE_HREF,
  profileActive = false,
  onLogout,
  logoutLabel = 'Выйти',
  leading,
  extra,
}: TopbarAccountProps) {
  const name = (displayName ?? '').trim()

  return (
    <>
      {leading}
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
