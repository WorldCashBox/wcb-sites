'use client'

import {
  type ComponentType,
  type MouseEventHandler,
  type ReactNode,
  useEffect,
  useLayoutEffect,
  useState,
} from 'react'

import { ThemeToggle } from './ThemeToggle'

/** Router-agnostic link (Next Link, RR Link, or native <a>). */
export type AppShellLinkProps = {
  href: string
  className?: string
  children?: ReactNode
  onClick?: MouseEventHandler<HTMLAnchorElement>
  'aria-current'?: 'page' | undefined
  'aria-label'?: string
}

export type SidebarMode = 'pinned' | 'hover' | 'manual'

const MODE_ORDER: SidebarMode[] = ['pinned', 'hover', 'manual']

const MODE_META: Record<SidebarMode, { label: string }> = {
  pinned: { label: 'Закреплено' },
  hover: { label: 'По наведению' },
  manual: { label: 'По кнопке «Меню»' },
}

export type AppShellNavItem = {
  id: string
  label: string
  icon?: ReactNode
  /** Optional count/status chip after the label (e.g. inbox attention). */
  badge?: ReactNode
  action?: ReactNode
  active?: boolean
  external?: boolean
  href?: string
  onSelect?: () => void
}

export type AppShellProps = {
  brand: ReactNode
  /** Full-width controls below the brand, such as a site picker. */
  brandExtra?: ReactNode
  navGroups?: { id: string; label: string; items: AppShellNavItem[]; defaultOpen?: boolean }[]
  footerItem?: AppShellNavItem
  nav: AppShellNavItem[]
  title?: string
  topbarExtra?: ReactNode
  topbarEnd?: ReactNode
  /** Theme preference belongs to the module, next to its brand. */
  themeStorageKey?: string
  /** Primary page actions (Save / Publish) under the topbar, above children */
  pageActions?: ReactNode
  /** Wider main column for list+detail workspaces */
  mainWide?: boolean
  children: ReactNode
  /** localStorage key for sidebar mode */
  sidebarStorageKey?: string
  /** aria-label for the desktop sidebar */
  sidebarLabel?: string
  className?: string
  /**
   * Soft-nav for internal items (e.g. next/link). External items stay on <a>.
   * Omit to use native anchors (full document load).
   */
  linkComponent?: ComponentType<AppShellLinkProps>
}

function readSidebarMode(key: string): SidebarMode {
  try {
    const raw = localStorage.getItem(key)
    if (raw === 'pinned' || raw === 'hover' || raw === 'manual') return raw
    if (key === 'wcb_office_sidebar_mode') {
      if (localStorage.getItem('wcb_office_sidebar_pinned') === '0') return 'hover'
    }
  } catch {
    /* ignore */
  }
  return 'pinned'
}

function writeSidebarMode(key: string, mode: SidebarMode) {
  try {
    localStorage.setItem(key, mode)
    if (key === 'wcb_office_sidebar_mode') {
      localStorage.setItem(
        'wcb_office_sidebar_pinned',
        mode === 'pinned' ? '1' : '0',
      )
    }
    document.documentElement.setAttribute('data-sidebar', mode)
  } catch {
    /* ignore */
  }
}

function ModeSwitcher({
  mode,
  onChange,
}: {
  mode: SidebarMode
  onChange: (mode: SidebarMode) => void
}) {
  return (
    <div className="sidebar-modes" role="radiogroup" aria-label="Режим навигации">
      {MODE_ORDER.map((item) => {
        const active = mode === item
        const label = MODE_META[item].label
        return (
          <button
            key={item}
            type="button"
            className={`sidebar-mode${active ? ' is-active' : ''}`}
            role="radio"
            aria-checked={active}
            aria-label={label}
            title={label}
            onClick={() => onChange(item)}
          >
            <span className="sidebar-mode__icon" aria-hidden>
              {item === 'pinned' ? (
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none">
                  <path
                    d="M15 4.75v4.2l2.7 2.7V14H6.3v-2.35L9 8.95V4.75"
                    stroke="currentColor"
                    strokeWidth="1.6"
                    strokeLinejoin="round"
                  />
                  <path
                    d="M12 14v5.25"
                    stroke="currentColor"
                    strokeWidth="1.6"
                    strokeLinecap="round"
                  />
                </svg>
              ) : item === 'hover' ? (
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none">
                  <path
                    d="M4 5.5h8.5A2.5 2.5 0 0 1 15 8v8a2.5 2.5 0 0 1-2.5 2.5H4"
                    stroke="currentColor"
                    strokeWidth="1.6"
                    strokeLinejoin="round"
                  />
                  <path
                    d="M18.5 8.5c1.4 1.2 2.2 2.7 2.2 4.3s-.8 3.1-2.2 4.3"
                    stroke="currentColor"
                    strokeWidth="1.6"
                    strokeLinecap="round"
                  />
                  <path
                    d="M16.4 10.2c.85.75 1.35 1.7 1.35 2.8s-.5 2.05-1.35 2.8"
                    stroke="currentColor"
                    strokeWidth="1.6"
                    strokeLinecap="round"
                  />
                </svg>
              ) : (
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none">
                  <path
                    d="M4.5 7h15M4.5 12h15M4.5 17h15"
                    stroke="currentColor"
                    strokeWidth="1.6"
                    strokeLinecap="round"
                  />
                </svg>
              )}
            </span>
          </button>
        )
      })}
    </div>
  )
}

function NavList({
  items,
  onNavigate,
  linkComponent: LinkComponent,
}: {
  items: AppShellNavItem[]
  onNavigate?: () => void
  linkComponent?: ComponentType<AppShellLinkProps>
}) {
  return (
      <ul className="side-nav__list">
        {items.map((item) => {
          const className = `side-nav__link${item.active ? ' is-active' : ''}${
            item.external ? ' is-external' : ''
          }`
          const body = (
            <>
              {item.icon ? (
                <span className="side-nav__icon">{item.icon}</span>
              ) : null}
              <span className="side-nav__label">{item.label}</span>
              {item.badge != null ? (
                <span className="side-nav__badge">{item.badge}</span>
              ) : null}
              {item.external ? (
                <span
                  className="side-nav__external"
                  title="Откроется в новой вкладке"
                >
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none">
                    <path
                      d="M14 5h5v5M19 5l-9 9M10 5H6.5A1.5 1.5 0 0 0 5 6.5v11A1.5 1.5 0 0 0 6.5 19h11a1.5 1.5 0 0 0 1.5-1.5V14"
                      stroke="currentColor"
                      strokeWidth="1.6"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </span>
              ) : null}
            </>
          )

          if (item.href) {
            const onClick = () => {
              item.onSelect?.()
              onNavigate?.()
            }
            const useSoftNav = Boolean(LinkComponent) && !item.external
            if (useSoftNav && LinkComponent) {
              return (
                <li key={item.id} className={item.action ? "side-nav__row" : undefined}>
                  <LinkComponent
                    className={className}
                    href={item.href}
                    aria-current={item.active ? 'page' : undefined}
                    onClick={onClick}
                  >
                    {body}
                  </LinkComponent>
                  {item.action}
                </li>
              )
            }
            return (
              <li key={item.id} className={item.action ? "side-nav__row" : undefined}>
                <a
                  className={className}
                  href={item.href}
                  target={item.external ? '_blank' : undefined}
                  rel={item.external ? 'noreferrer' : undefined}
                  aria-current={item.active ? 'page' : undefined}
                  aria-label={
                    item.external
                      ? `${item.label}, откроется в новой вкладке`
                      : undefined
                  }
                  onClick={onClick}
                >
                  {body}
                </a>
                {item.action}
              </li>
            )
          }

          return (
            <li key={item.id} className={item.action ? "side-nav__row" : undefined}>
              <button
                type="button"
                className={className}
                aria-current={item.active ? 'page' : undefined}
                onClick={() => {
                  item.onSelect?.()
                  onNavigate?.()
                }}
              >
                {body}
              </button>
              {item.action}
            </li>
          )
        })}
      </ul>
  )
}

/**
 * Shared WorldCashBox app chrome (Office canon): sidebar modes, topbar, main column.
 * Do not fork per module — fix here and sync via vendor/wcb-ui.
 */
export function AppShell({
  brand,
  brandExtra,
  nav,
  navGroups,
  footerItem,
  title,
  topbarExtra,
  topbarEnd,
  themeStorageKey = 'wcb_theme',
  pageActions,
  mainWide = false,
  children,
  sidebarStorageKey = 'wcb_sidebar_mode',
  sidebarLabel = 'Навигация',
  className = '',
  linkComponent,
}: AppShellProps) {
  const [mobileOpen, setMobileOpen] = useState(false)
  const [sidebarMode, setSidebarMode] = useState<SidebarMode>('pinned')
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [openedByButton, setOpenedByButton] = useState(false)

  // Shared Office feedback for authenticated module shells. Public sites and
  // demo environments must never send feedback into the production tenant.
  useEffect(() => {
    const origins: Record<string, string> = {
      'office.worldcashbox.ru': 'office',
      'hub.worldcashbox.ru': 'content',
      'sites.worldcashbox.ru': 'sites',
      'chat.worldcashbox.ru': 'chat',
    }
    const feedbackModule = origins[location.hostname]
    if (!feedbackModule || document.querySelector('script[data-wcb-feedback]')) return
    const script = document.createElement('script')
    script.src = 'https://office.worldcashbox.ru/office-feedback.js'
    script.dataset.wcbFeedback = 'true'
    script.dataset.module = feedbackModule
    script.async = true
    document.body.append(script)
  }, [])

  const overlay = sidebarMode !== 'pinned'
  const navVisible = sidebarMode === 'pinned' || sidebarOpen
  const showRail = sidebarMode === 'hover' && !sidebarOpen
  const showBackdrop =
    overlay && sidebarOpen && (sidebarMode === 'manual' || openedByButton)
  const pageTitle = (title ?? '').trim()
  const menuExpanded = mobileOpen || (overlay && sidebarOpen)
  const sidebarId = 'wcb-app-sidebar'
  const drawerId = 'wcb-app-sidebar-drawer'

  useLayoutEffect(() => {
    const mode = readSidebarMode(sidebarStorageKey)
    setSidebarMode(mode)
    document.documentElement.setAttribute('data-sidebar', mode)
  }, [sidebarStorageKey])

  useEffect(() => {
    setMobileOpen(false)
    setSidebarOpen(false)
    setOpenedByButton(false)
  }, [title])

  useEffect(() => {
    if (!mobileOpen && !(overlay && sidebarOpen)) return
    function onKey(e: KeyboardEvent) {
      if (e.key !== 'Escape') return
      if (mobileOpen) setMobileOpen(false)
      if (overlay && sidebarOpen) closeOverlay()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [mobileOpen, overlay, sidebarOpen])

  function setMode(mode: SidebarMode) {
    setSidebarMode(mode)
    setSidebarOpen(false)
    setOpenedByButton(false)
    writeSidebarMode(sidebarStorageKey, mode)
  }

  function openOverlay(by: 'hover' | 'button') {
    setSidebarOpen(true)
    setOpenedByButton(by === 'button')
  }

  function closeOverlay() {
    setSidebarOpen(false)
    setOpenedByButton(false)
  }

  function onMenuClick() {
    if (
      typeof window !== 'undefined' &&
      window.matchMedia('(max-width: 800px)').matches
    ) {
      setMobileOpen((v) => !v)
      return
    }
    if (sidebarMode === 'pinned') {
      document
        .getElementById(sidebarId)
        ?.querySelector<HTMLElement>('a,button')
        ?.focus()
      return
    }
    if (sidebarOpen) closeOverlay()
    else openOverlay('button')
  }

  function onNavigate() {
    setMobileOpen(false)
    if (overlay) closeOverlay()
  }

  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({})
  const groups = navGroups?.filter(group => group.items.length)
  const currentGroup = groups?.find(group => group.items.some(item => item.active))
  const currentId = currentGroup?.id
  const currentItemId = currentGroup?.items.find(item => item.active)?.id
  useEffect(() => {
    if (currentId) setOpenGroups(previous => ({ ...previous, [currentId]: true }))
  }, [currentId, currentItemId])

  const themeToggle = <ThemeToggle storageKey={themeStorageKey} />
  const brandNode = (
    <div className="sidebar__brand">
      <div className="sidebar__brand-content">{brand}</div>
      {footerItem ? null : themeToggle}
      {brandExtra ? <div className="sidebar__brand-extra">{brandExtra}</div> : null}
    </div>
  )

  function links(items: AppShellNavItem[]) {
    return <NavList items={items} onNavigate={onNavigate} linkComponent={linkComponent} />
  }

  const navNode = (
    <nav className="side-nav" aria-label="Модули">
      {groups && groups.length > 1 ? groups.map(group => {
        const open = openGroups[group.id] ?? (group.defaultOpen || group.id === currentId)
        return (
          <section key={group.id} className="side-nav__group">
            <button type="button" className="side-nav__heading" aria-expanded={open}
              onClick={() => setOpenGroups(previous => ({ ...previous, [group.id]: !open }))}>
              {group.label}<span aria-hidden="true" className="side-nav__chevron" />
            </button>
            {open && links(group.items)}
          </section>
        )
      }) : links(groups ? groups.flatMap(group => group.items) : nav)}
    </nav>
  )

  const footer = footerItem && (
    <div className="sidebar__foot">{links([footerItem])}{themeToggle}</div>
  )

  return (
    <div
      className={[
        'shell',
        mobileOpen ? 'is-nav-open' : '',
        `is-sidebar-${sidebarMode}`,
        overlay && sidebarOpen ? 'is-sidebar-open' : '',
        className,
      ]
        .filter(Boolean)
        .join(' ')}
    >
      <a href="#main-content" className="skip-link">
        Перейти к содержимому
      </a>

      <div
        className="sidebar-host"
        onMouseEnter={() => {
          if (sidebarMode === 'hover') openOverlay('hover')
        }}
        onMouseLeave={(e) => {
          if (sidebarMode !== 'hover') return
          if (openedByButton) return
          const active = document.activeElement
          if (active && e.currentTarget.contains(active)) return
          closeOverlay()
        }}
      >
        {showRail ? (
          <button
            type="button"
            className="sidebar-rail"
            aria-label="Показать навигацию"
            aria-expanded={sidebarOpen}
            aria-controls={sidebarId}
            onFocus={() => openOverlay('hover')}
            onClick={() => openOverlay('button')}
          />
        ) : null}

        <aside
          id={sidebarId}
          className="sidebar"
          aria-label={sidebarLabel}
          aria-hidden={overlay && !navVisible ? true : undefined}
          onFocusCapture={() => {
            if (sidebarMode === 'hover') openOverlay('hover')
          }}
          onBlurCapture={(e) => {
            if (sidebarMode !== 'hover' || openedByButton) return
            const next = e.relatedTarget as Node | null
            if (next && e.currentTarget.contains(next)) return
            closeOverlay()
          }}
        >
          {brandNode}
          {navNode}
          {footer || <div className="sidebar__foot">
            <ModeSwitcher mode={sidebarMode} onChange={setMode} />
          </div>}
        </aside>
      </div>

      {showBackdrop || mobileOpen ? (
        <button
          type="button"
          className="nav-backdrop"
          aria-label="Закрыть навигацию"
          onClick={() => {
            setMobileOpen(false)
            closeOverlay()
          }}
        />
      ) : null}

      <div className="shell-body">
        <header className="topbar">
          <button
            type="button"
            className={`btn menu-toggle${overlay ? '' : ' menu-toggle--mobile'}`}
            aria-expanded={menuExpanded}
            aria-controls={
              overlay && !mobileOpen ? sidebarId : drawerId
            }
            onClick={onMenuClick}
          >
            Меню
          </button>
          {pageTitle ? (
            <h1 className="topbar-title">{pageTitle}</h1>
          ) : (
            <span className="topbar-title topbar-title--spacer" aria-hidden />
          )}
          {topbarExtra ? <div className="topbar-extra">{topbarExtra}</div> : null}
          {topbarEnd ? <div className="topbar-user">{topbarEnd}</div> : null}
        </header>
        <main
          id="main-content"
          className={mainWide ? 'main main--wide' : 'main'}
          tabIndex={-1}
        >
          {pageActions ? (
            <div className="page-actions">{pageActions}</div>
          ) : null}
          {children}
        </main>
      </div>

      {mobileOpen ? (
        <div
          id={drawerId}
          className="sidebar-drawer"
          role="dialog"
          aria-modal="true"
          aria-label="Меню"
        >
          {brandNode}
          {navNode}
          {footer}
        </div>
      ) : null}
    </div>
  )
}
