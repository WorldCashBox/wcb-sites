'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { ActionRow, Panel, StatusBanner } from '@/components/ui'
import { ApiError, apiFetch } from '@/lib/api'
import {
  DeploymentState,
  humanSync,
  syncTone,
} from '@/lib/releases'
import { useActiveSite } from '@/components/ActiveSite'
import { HubIntegrationPanel } from '@/components/HubIntegrationPanel'
import { EvoboxOverview } from './EvoboxOverview'
import { siteApiPath, siteAppPath } from '@/lib/site'

type OverviewState = {
  products: number
  promotions: number
  articles: number
  contentSync: string | null
  catalogSync: string | null
  blogSync: string | null
}

async function optionalDeployment(siteKey: string, path: string) {
  try {
    return await apiFetch<DeploymentState>(siteApiPath(siteKey, path))
  } catch (error) {
    const err = error as Error & { status?: number }
    if (err.status === 404) return null
    throw error
  }
}

export default function OverviewPage() {
  const { siteKey } = useActiveSite()
  return siteKey === 'evobox' ? <EvoboxOverview /> : <ContentOverview key={siteKey} />
}

function ContentOverview() {
  const { siteKey, site } = useActiveSite()
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [message, setMessage] = useState('')
  const [data, setData] = useState<OverviewState | null>(null)

  useEffect(() => {
    async function load() {
      setState('loading')
      try {
        const [
          products,
          promotions,
          articles,
          contentDeploy,
          catalogDeploy,
          blogDeploy,
        ] = await Promise.all([
          apiFetch<unknown[]>(siteApiPath(siteKey, '/products')),
          apiFetch<unknown[]>(siteApiPath(siteKey, '/promotions')),
          apiFetch<unknown[]>(siteApiPath(siteKey, '/articles')),
          optionalDeployment(siteKey, '/deployment'),
          optionalDeployment(siteKey, '/catalog/deployment'),
          optionalDeployment(siteKey, '/blog/deployment'),
        ])
        setData({
          products: products.length,
          promotions: promotions.length,
          articles: articles.length,
          contentSync: contentDeploy?.sync_state ?? null,
          catalogSync: catalogDeploy?.sync_state ?? null,
          blogSync: blogDeploy?.sync_state ?? null,
        })
        setState('ready')
      } catch (error) {
        const err = error as Error & { body?: ApiError; status?: number }
        if (err.status === 401) return
        setState('error')
        setMessage(err.body?.error?.message || err.message || 'Ошибка загрузки')
      }
    }
    void load()
  }, [siteKey])

  return (
    <div className="sites-stack">
      {state === 'loading' && (
        <StatusBanner tone="info">Загрузка…</StatusBanner>
      )}
      {state === 'error' && (
        <StatusBanner tone="error">{message}</StatusBanner>
      )}

      {state === 'ready' && data && (
        <>
          <div className="sites-overview-grid">
            <Panel title="Каталог" headingId="overview-catalog">
              <p className="sites-overview-stat">{data.products}</p>
              <p className="muted">товаров в черновиках</p>
              <ActionRow>
                <Link
                  className="btn btn-primary"
                  href={siteAppPath(siteKey, '/products')}
                >
                  Открыть товары
                </Link>
                <Link
                  className="btn"
                  href={siteAppPath(siteKey, '/products/categories')}
                >
                  Категории
                </Link>
              </ActionRow>
            </Panel>

            <Panel title="Акции" headingId="overview-promos">
              <p className="sites-overview-stat">{data.promotions}</p>
              <p className="muted">активных карточек</p>
              <ActionRow>
                <Link
                  className="btn"
                  href={siteAppPath(siteKey, '/promotions')}
                >
                  Редактировать
                </Link>
              </ActionRow>
            </Panel>

            <Panel title="Блог" headingId="overview-blog">
              <p className="sites-overview-stat">{data.articles}</p>
              <p className="muted">статей в черновиках</p>
              <ActionRow>
                <Link
                  className="btn"
                  href={siteAppPath(siteKey, '/blog/articles')}
                >
                  Открыть статьи
                </Link>
              </ActionRow>
            </Panel>

            <Panel title="Публикация" headingId="overview-publish">
              {data.contentSync ? (
                <StatusBanner tone={syncTone(data.contentSync)}>
                  Сайт: {humanSync(data.contentSync)}
                </StatusBanner>
              ) : null}
              {data.catalogSync ? (
                <StatusBanner tone={syncTone(data.catalogSync)}>
                  Каталог: {humanSync(data.catalogSync)}
                </StatusBanner>
              ) : null}
              {data.blogSync ? (
                <StatusBanner tone={syncTone(data.blogSync)}>
                  Блог: {humanSync(data.blogSync)}
                </StatusBanner>
              ) : null}
              <ActionRow>
                <Link
                  className="btn btn-primary"
                  href={siteAppPath(siteKey, '/publish')}
                >
                  Опубликовать
                </Link>
              </ActionRow>
            </Panel>

            <HubIntegrationPanel headingId="overview-hub" compact />
          </div>

          <Panel title="Быстрые действия" headingId="overview-actions">
            <ActionRow>
              <Link className="btn" href={siteAppPath(siteKey, '/home')}>
                Главная
              </Link>
              <Link className="btn" href={siteAppPath(siteKey, '/media')}>
                Медиа
              </Link>
              <Link className="btn" href={siteAppPath(siteKey, '/settings')}>
                Настройки
              </Link>
              <Link
                className="btn"
                href={siteAppPath(siteKey, '/integrations')}
              >
                Интеграции
              </Link>
            </ActionRow>
            <p className="sites-meta" style={{ marginTop: 12 }}>
              {site.name}: сначала сохраните черновик, затем отправьте через
              «Публикация».
            </p>
          </Panel>
        </>
      )}
    </div>
  )
}
