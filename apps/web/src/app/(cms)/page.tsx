'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { ActionRow, Panel, StatusBanner } from '@/components/ui'
import { ApiError, apiFetch, officeLoginUrl } from '@/lib/api'
import {
  DeploymentState,
  humanSync,
  syncTone,
} from '@/lib/releases'

type OverviewState = {
  products: number
  promotions: number
  contentSync: string | null
  catalogSync: string | null
}

export default function OverviewPage() {
  const [state, setState] = useState<'loading' | 'ready' | 'error' | 'unauthorized'>(
    'loading',
  )
  const [message, setMessage] = useState('')
  const [loginHref, setLoginHref] = useState('')
  const [data, setData] = useState<OverviewState | null>(null)

  useEffect(() => {
    async function load() {
      setState('loading')
      try {
        const [products, promotions, contentDeploy, catalogDeploy] =
          await Promise.all([
            apiFetch<unknown[]>('/api/v1/sites/worldcashbox/products'),
            apiFetch<unknown[]>('/api/v1/sites/worldcashbox/promotions'),
            apiFetch<DeploymentState>('/api/v1/sites/worldcashbox/deployment'),
            apiFetch<DeploymentState>(
              '/api/v1/sites/worldcashbox/catalog/deployment',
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
        if (err.status === 401) {
          const next =
            typeof window !== 'undefined'
              ? window.location.href
              : process.env.NEXT_PUBLIC_SITES_WEB_ORIGIN ||
                'http://localhost:3010'
          setLoginHref(officeLoginUrl(next))
          setState('unauthorized')
          setMessage('Нужен вход через Office.')
          return
        }
        setState('error')
        setMessage(err.body?.error?.message || err.message || 'Ошибка загрузки')
      }
    }
    void load()
  }, [])

  return (
    <div className="sites-stack">
      {state === 'loading' && (
        <StatusBanner tone="info">Загрузка…</StatusBanner>
      )}
      {state === 'unauthorized' && (
        <StatusBanner tone="warning">
          {message}
          <ActionRow>
            <a className="btn btn-primary" href={loginHref}>
              Войти через Office
            </a>
          </ActionRow>
        </StatusBanner>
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
                <Link className="btn btn-primary" href="/catalog/products">
                  Открыть товары
                </Link>
                <Link className="btn" href="/catalog/categories">
                  Категории
                </Link>
              </ActionRow>
            </Panel>

            <Panel title="Акции" headingId="overview-promos">
              <p className="sites-overview-stat">{data.promotions}</p>
              <p className="muted">активных карточек</p>
              <ActionRow>
                <Link className="btn" href="/promotions">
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
                <Link className="btn btn-primary" href="/publish">
                  Опубликовать
                </Link>
              </ActionRow>
            </Panel>
          </div>

          <Panel title="Быстрые действия" headingId="overview-actions">
            <ActionRow>
              <Link className="btn" href="/home">
                Главная
              </Link>
              <Link className="btn" href="/media">
                Медиа
              </Link>
              <Link className="btn" href="/settings">
                Настройки
              </Link>
            </ActionRow>
            <p className="sites-meta" style={{ marginTop: 12 }}>
              Сначала сохраните черновик в разделе, затем отправьте его на сайт
              через «Публикация».
            </p>
          </Panel>
        </>
      )}
    </div>
  )
}

