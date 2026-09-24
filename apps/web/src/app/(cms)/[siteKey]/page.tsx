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
import { siteApiPath, siteAppPath } from '@/lib/site'

type OverviewState = {
  products: number
  promotions: number
  contentSync: string | null
  catalogSync: string | null
}

export default function OverviewPage() {
  const { siteKey, site } = useActiveSite()
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [message, setMessage] = useState('')
  const [data, setData] = useState<OverviewState | null>(null)

  useEffect(() => {
    async function load() {
      setState('loading')
      try {
        const [products, promotions, contentDeploy, catalogDeploy] =
          await Promise.all([
            apiFetch<unknown[]>(siteApiPath(siteKey, '/products')),
            apiFetch<unknown[]>(siteApiPath(siteKey, '/promotions')),
            apiFetch<DeploymentState>(siteApiPath(siteKey, '/deployment')),
            apiFetch<DeploymentState>(
              siteApiPath(siteKey, '/catalog/deployment'),
            ),
          ])
        setData({
          products: products.length,
          promotions: promotions.length,
          contentSync: contentDeploy.sync_state,
          catalogSync: catalogDeploy.sync_state,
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
                  href={siteAppPath(siteKey, '/catalog/products')}
                >
                  Открыть товары
                </Link>
                <Link
                  className="btn"
                  href={siteAppPath(siteKey, '/catalog/categories')}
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
              <ActionRow>
                <Link
                  className="btn btn-primary"
                  href={siteAppPath(siteKey, '/publish')}
                >
                  Опубликовать
                </Link>
              </ActionRow>
            </Panel>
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
