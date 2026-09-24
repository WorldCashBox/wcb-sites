'use client'

import type { ReactNode } from 'react'
import { usePathname } from 'next/navigation'
import {
  AppShell,
  BrandLockup,
  ThemeToggle,
  type AppShellNavItem,
} from '@/components/wcb-shell'
import {
  IconCatalog,
  IconCategories,
  IconHome,
  IconMedia,
  IconOffice,
  IconOverview,
  IconPromo,
  IconPublish,
  IconSettings,
} from '@/components/SitesIcons'

const OFFICE_URL = (
  process.env.NEXT_PUBLIC_OFFICE_URL || 'https://office.worldcashbox.ru'
).replace(/\/$/, '')

type NavDef = {
  id: string
  href: string
  label: string
  icon: typeof IconSettings
  match: (path: string) => boolean
  group?: string
}

const NAV: NavDef[] = [
  {
    id: 'overview',
    href: '/',
    label: 'Обзор',
    icon: IconOverview,
    match: (path) => path === '/',
  },
  {
    id: 'home',
    href: '/home',
    label: 'Главная',
    icon: IconHome,
    match: (path) => path === '/home' || path.startsWith('/home/'),
    group: 'content',
  },
  {
    id: 'promotions',
    href: '/promotions',
    label: 'Акции',
    icon: IconPromo,
    match: (path) => path.startsWith('/promotions'),
    group: 'content',
  },
  {
    id: 'products',
    href: '/catalog/products',
    label: 'Товары',
    icon: IconCatalog,
    match: (path) => path.startsWith('/catalog/products'),
    group: 'catalog',
  },
  {
    id: 'categories',
    href: '/catalog/categories',
    label: 'Категории',
    icon: IconCategories,
    match: (path) => path.startsWith('/catalog/categories'),
    group: 'catalog',
  },
  {
    id: 'media',
    href: '/media',
    label: 'Медиа',
    icon: IconMedia,
    match: (path) => path.startsWith('/media'),
    group: 'site',
  },
  {
    id: 'settings',
    href: '/settings',
    label: 'Настройки',
    icon: IconSettings,
    match: (path) => path.startsWith('/settings'),
    group: 'site',
  },
  {
    id: 'publish',
    href: '/publish',
    label: 'Публикация',
    icon: IconPublish,
    match: (path) => path.startsWith('/publish'),
    group: 'site',
  },
]

const TITLES: Array<{
  match: (path: string) => boolean
  title: string
  lead: string
  wide?: boolean
}> = [
  {
    match: (path) => path === '/',
    title: 'Обзор',
    lead: 'WorldCashbox — состояние сайта и быстрые действия',
  },
  {
    match: (path) => path.startsWith('/home'),
    title: 'Главная',
    lead: 'Текст и изображения первой полосы',
  },
  {
    match: (path) => path.startsWith('/promotions'),
    title: 'Акции',
    lead: 'Карточки акций на сайте',
    wide: true,
  },
  {
    match: (path) => path.startsWith('/catalog/products'),
    title: 'Товары',
    lead: 'Каталог: названия, описания, фото',
    wide: true,
  },
  {
    match: (path) => path.startsWith('/catalog/categories'),
    title: 'Категории',
    lead: 'Дерево категорий и подкатегорий',
    wide: true,
  },
  {
    match: (path) => path.startsWith('/media'),
    title: 'Медиа',
    lead: 'Загрузка и библиотека изображений',
  },
  {
    match: (path) => path.startsWith('/settings'),
    title: 'Настройки сайта',
    lead: 'Контакты, бренд и адрес на публичном сайте',
  },
  {
    match: (path) => path.startsWith('/publish'),
    title: 'Публикация',
    lead: 'Отправить сохранённые черновики на сайт',
  },
]

type Props = {
  children: ReactNode
  pageActions?: ReactNode
}

export function SitesShell({ children, pageActions }: Props) {
  const pathname = usePathname() || '/'
  const meta =
    TITLES.find((item) => item.match(pathname)) ?? TITLES[0]

  const nav: AppShellNavItem[] = [
    ...NAV.map(({ id, href, label, icon: Icon, match }) => ({
      id,
      label,
      href,
      active: match(pathname),
      icon: <Icon size={18} />,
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
        <BrandLockup subtitle="Sites" ariaLabel="WorldCashbox Sites" />
      }
      nav={nav}
      title={meta.title}
      mainWide={meta.wide}
      pageActions={pageActions}
      sidebarStorageKey="wcb_sites_sidebar_mode"
      sidebarLabel="Навигация Sites"
      topbarEnd={<ThemeToggle storageKey="wcb_sites_theme" />}
    >
      <p className="page-lead">{meta.lead}</p>
      {children}
    </AppShell>
  )
}
