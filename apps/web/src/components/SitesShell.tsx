'use client'

import type { ReactNode } from 'react'
import {
  AppShell,
  BrandLockup,
  ThemeToggle,
  type AppShellNavItem,
} from '@/components/wcb-shell'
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

  const nav: AppShellNavItem[] = [
    ...NAV.map(({ id, label, icon: Icon }) => ({
      id,
      label,
      active: section === id,
      icon: <Icon size={18} />,
      onSelect: () => onSectionChange(id),
    })),
    {
      id: 'office',
      label: 'Офис',
      href: OFFICE_URL,
      external: true,
      icon: <IconOffice size={18} />,
    },
  ]

  return (
    <AppShell
      brand={
        <BrandLockup
          subtitle="Sites"
          ariaLabel="WorldCashbox Sites"
        />
      }
      nav={nav}
      title={meta.title}
      sidebarStorageKey="wcb_sites_sidebar_mode"
      sidebarLabel="Навигация Sites"
      topbarEnd={<ThemeToggle storageKey="wcb_sites_theme" />}
    >
      <p className="page-lead">{meta.lead}</p>
      {children}
    </AppShell>
  )
}
