'use client'

import type { ReactNode } from 'react'
import { BrandLockup } from '@/components/BrandLockup'
import { ThemeToggle } from '@/components/ThemeToggle'
import {
  IconCatalog,
  IconHome,
  IconOffice,
  IconPromo,
  IconRelease,
  IconSettings,
} from '@/components/SitesIcons'

export type SitesSection =
  | 'settings'
  | 'home'
  | 'promotions'
  | 'catalog'
  | 'releases'

const OFFICE_URL = (
  process.env.NEXT_PUBLIC_OFFICE_URL || 'https://office.worldcashbox.ru'
).replace(/\/$/, '')

const NAV: Array<{
  id: SitesSection
  label: string
  icon: typeof IconSettings
}> = [
  { id: 'settings', label: 'Настройки', icon: IconSettings },
  { id: 'home', label: 'Главная', icon: IconHome },
  { id: 'promotions', label: 'Акции', icon: IconPromo },
  { id: 'catalog', label: 'Каталог', icon: IconCatalog },
  { id: 'releases', label: 'Релизы', icon: IconRelease },
]

const TITLES: Record<SitesSection, { title: string; lead: string }> = {
  settings: {
    title: 'Настройки сайта',
    lead: 'Контакты и реквизиты worldcashbox · site_settings',
  },
  home: {
    title: 'Главная',
    lead: 'Hero page.home@2 — текст и медиа первой полосы',
  },
  promotions: {
    title: 'Акции',
    lead: 'Карточки акций для бандла релиза',
  },
  catalog: {
    title: 'Каталог',
    lead: 'Таксономия и товары · dark stream catalog',
  },
  releases: {
    title: 'Релизы',
    lead: 'Публикация content и catalog в dark receiver',
  },
}

type Props = {
  section: SitesSection
  onSectionChange: (section: SitesSection) => void
  children: ReactNode
}

export function SitesShell({ section, onSectionChange, children }: Props) {
  const meta = TITLES[section]

  return (
    <div className="layout layout--shell">
      <a href="#main-content" className="skip-link">
        Перейти к содержимому
      </a>
      <aside className="shell-sidebar" aria-label="Навигация">
        <div className="shell-sidebar__top">
          <div className="shell-sidebar__brand">
            <BrandLockup />
          </div>

          <p className="shell-sidebar__section">Рабочее пространство</p>
          <nav className="shell-sidebar__nav">
            {NAV.map(({ id, label, icon: Icon }) => {
              const active = section === id
              return (
                <button
                  key={id}
                  type="button"
                  className={`shell-nav${active ? ' is-active' : ''}`}
                  aria-current={active ? 'page' : undefined}
                  onClick={() => onSectionChange(id)}
                >
                  <span className="shell-nav__icon">
                    <Icon size={17} />
                  </span>
                  <span className="shell-nav__label">{label}</span>
                </button>
              )
            })}
          </nav>

          <p className="shell-sidebar__section">Сервисы</p>
          <nav className="shell-sidebar__nav" aria-label="Сервисы WorldCash">
            <a
              className="shell-nav"
              href={OFFICE_URL}
              target="_blank"
              rel="noreferrer"
            >
              <span className="shell-nav__icon">
                <IconOffice size={17} />
              </span>
              <span className="shell-nav__label">Офис</span>
            </a>
          </nav>
        </div>

        <div className="shell-sidebar__bottom">
          <ThemeToggle />
        </div>
      </aside>

      <main id="main-content" className="shell-main" tabIndex={-1}>
        <div className="shell-page">
          <header className="shell-page__header">
            <h1 className="page-title">{meta.title}</h1>
            <p className="page-lead">{meta.lead}</p>
          </header>
          {children}
        </div>
      </main>
    </div>
  )
}
