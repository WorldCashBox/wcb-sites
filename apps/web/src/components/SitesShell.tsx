'use client'

import type { ReactNode } from 'react'
import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'
import {
  AppShell,
  BrandLockup,
  type AppShellLinkProps,
  type AppShellNavItem,
} from '@/components/wcb-shell'
import {
  IconArticles,
  IconCatalog,
  IconChat,
  IconCategories,
  IconHome,
  IconIntegrations,
  IconMedia,
  IconOffice,
  IconOverview,
  IconPromo,
  IconPublish,
  IconSettings,
} from '@/components/SitesIcons'
import { Select } from '@/components/Select'
import { TopbarAccount } from '@/components/TopbarAccount'
import type { Site } from '@/lib/api'
import {
  chatbotUrl,
  requestsUrl,
  pathWithinSite,
  remapPathToSite,
  siteAppPath,
  writeLastSiteKey,
} from '@/lib/site'

function SoftLink({ href, className, children, onClick, ...rest }: AppShellLinkProps) {
  return (
    <Link href={href} className={className} onClick={onClick} {...rest}>
      {children}
    </Link>
  )
}

const OFFICE_URL = (
  process.env.NEXT_PUBLIC_OFFICE_URL || 'https://office.worldcashbox.ru'
).replace(/\/$/, '')

type NavDef = {
  id: string
  suffix: string
  label: string
  icon: typeof IconSettings
  match: (within: string) => boolean
}

const NAV: NavDef[] = [
  {
    id: 'overview',
    suffix: '',
    label: 'Обзор',
    icon: IconOverview,
    match: (path) => path === '/',
  },
  {
    id: 'home',
    suffix: '/home',
    label: 'Главная',
    icon: IconHome,
    match: (path) => path === '/home' || path.startsWith('/home/'),
  },
  {
    id: 'promotions',
    suffix: '/promotions',
    label: 'Акции',
    icon: IconPromo,
    match: (path) => path.startsWith('/promotions'),
  },
  {
    id: 'conversations',
    suffix: '/conversations',
    label: 'Чат-бот',
    icon: IconChat,
    match: (path) => path === '/conversations',
  },
  {
    id: 'leads',
    suffix: '/leads',
    label: 'Заявки',
    icon: IconArticles,
    match: (path) => path === '/leads',
  },
  {
    id: 'products',
    suffix: '/products',
    label: 'Товары',
    icon: IconCatalog,
    match: (path) => path === '/products',
  },
  {
    id: 'showcase',
    suffix: '/products/showcase',
    label: 'Витрина',
    icon: IconPromo,
    match: (path) => path === '/products/showcase',
  },
  {
    id: 'categories',
    suffix: '/products/categories',
    label: 'Категории',
    icon: IconCategories,
    match: (path) => path === '/products/categories',
  },
  {
    id: 'articles',
    suffix: '/blog/articles',
    label: 'Статьи',
    icon: IconArticles,
    match: (path) => path.startsWith('/blog/articles'),
  },
  {
    id: 'media',
    suffix: '/media',
    label: 'Медиа',
    icon: IconMedia,
    match: (path) => path.startsWith('/media'),
  },
  {
    id: 'settings',
    suffix: '/settings',
    label: 'Настройки',
    icon: IconSettings,
    match: (path) => path.startsWith('/settings'),
  },
  {
    id: 'integrations',
    suffix: '/integrations',
    label: 'Интеграции',
    icon: IconIntegrations,
    match: (path) => path.startsWith('/integrations'),
  },
  {
    id: 'publish',
    suffix: '/publish',
    label: 'Публикация',
    icon: IconPublish,
    match: (path) => path.startsWith('/publish'),
  },
]

const TITLES: Array<{
  match: (within: string) => boolean
  title: string
  lead?: string
  wide?: boolean
}> = [
  {
    match: (path) => path === '/',
    title: 'Обзор',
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
    match: (path) => path === '/leads',
    title: 'Заявки',
  },
  {
    match: (path) => path === '/conversations',
    title: 'Чат-бот',
  },
  {
    match: (path) => path === '/products',
    title: 'Товары',
    wide: true,
  },
  {
    match: (path) => path === '/products/categories',
    title: 'Категории',
    lead: '',
    wide: true,
  },
  {
    match: (path) => path === '/products/showcase',
    title: 'Витрина',
    wide: true,
  },
  {
    match: (path) => path === '/products/releases',
    title: 'Релизы',
    wide: true,
  },
  {
    match: (path) => path.startsWith('/blog/articles'),
    title: 'Статьи',
    lead: 'Черновики блога. Публичный сайт читает pin (CMS_BLOG_PUBLIC_RELEASE_ID).',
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
    match: (path) => path.startsWith('/integrations'),
    title: 'Интеграции',
    lead: 'Связи с Content Hub и другими сервисами',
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
  siteKey: string
  sites: Site[]
  site: Site | null
}

export function SitesShell({
  children,
  pageActions,
  siteKey,
  sites,
  site,
}: Props) {
  const pathname = usePathname() || '/'
  const router = useRouter()
  const within = pathWithinSite(pathname, siteKey)
  const meta = TITLES.find((item) => item.match(within)) ?? TITLES[0]
  const siteName = site?.name || siteKey
  const siteCapabilities: Record<string, Set<string>> = {
    evobox: new Set([
      'overview',
      'conversations',
      'leads',
      'products',
      'categories',
      'media',
      'settings',
      'integrations',
      'publish',
    ]),
  }
  const capabilities = siteCapabilities[siteKey]
  const sections = NAV.filter(
    ({ id }) => id !== 'settings' && (id !== 'showcase' || siteKey === 'worldcashbox') && (!capabilities || capabilities.has(id)),
  )

  const nav: AppShellNavItem[] = [
    ...sections.map(({ id, suffix, label, icon: Icon, match }) => ({
      id,
      label,
      href: id === 'conversations' ? chatbotUrl(siteKey)
        : id === 'leads' && site?.office_requests ? requestsUrl(siteKey)
        : siteAppPath(siteKey, suffix),
      active: match(within),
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

  function onSiteChange(nextKey: string) {
    if (!nextKey || nextKey === siteKey) return
    writeLastSiteKey(nextKey)
    router.push(remapPathToSite(pathname, siteKey, nextKey))
  }

  const siteOptions = [
    ...sites.map((item) => ({
      value: item.site_key,
      label: item.name,
    })),
    ...(!sites.some((s) => s.site_key === siteKey)
      ? [{ value: siteKey, label: siteKey }]
      : []),
  ]

  const siteSwitcher =
    sites.length > 0 ? (
      <div className="sites-site-switch">
        <div className="sites-site-switch__head">
          <span className="sites-site-switch__label">Сайт</span>
          {sites.length > 1 ? (
            <Link className="sites-site-switch__all" href="/?pick=1">
              Все
            </Link>
          ) : null}
        </div>
        <Select
          className="sites-site-switch__select"
          value={siteKey}
          options={siteOptions}
          aria-label="Выбор сайта"
          onChange={onSiteChange}
        />
      </div>
    ) : null

  return (
    <AppShell
      className="sites-shell"
      brand={
        <BrandLockup
          href={siteAppPath(siteKey)}
          subtitle={siteName}
          ariaLabel={`Sites, ${siteName}`}
          linkComponent={SoftLink}
        />
      }
      brandExtra={siteSwitcher}
      nav={nav}
      footerItem={{
        id: 'settings',
        label: 'Настройки',
        href: siteAppPath(siteKey, '/settings'),
        active: within.startsWith('/settings'),
        icon: <IconSettings size={18} />,
      }}
      title={meta.title}
      mainWide={meta.wide}
      pageActions={pageActions}
      themeStorageKey="wcb_sites_theme"
      sidebarStorageKey="wcb_sites_sidebar_mode"
      sidebarLabel="Навигация Sites"
      topbarEnd={<TopbarAccount />}
      linkComponent={SoftLink}
    >
      {meta.lead ? <p className="page-lead">{meta.lead}</p> : null}
      {children}
    </AppShell>
  )
}
