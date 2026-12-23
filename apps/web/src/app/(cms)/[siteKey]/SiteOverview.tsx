import { useState } from 'react'
import Link from 'next/link'
import { useActiveSite } from '@/components/ActiveSite'
import { IconCatalog, IconArticles, IconPublish, IconChat } from '@/components/SitesIcons'
import { useSiteResource } from '@/components/useSiteResource'
import { botInitial, leadTitle, shortDate, states, type InboxPage, type Profile } from '@/lib/inbox'
import { type DeploymentState, humanSync } from '@/lib/releases'
import { type TaxonomyPayload } from '@/lib/slug'
import { chatbotUrl, requestsUrl, siteAppPath } from '@/lib/site'
import { storefrontUrl } from '@/lib/storefront'
import s from './overview.module.css'

type Product = { website_visible: boolean; current_revision: { payload: { category: string } } | null }
type Taxonomy = { current_revision: { payload: TaxonomyPayload } | null }

function Pending({ error, reload }: { error?: string; reload: () => void }) {
  return <div className="sites-meta" role="status">{error || 'Загрузка…'}
    {error && <button className="btn btn-ghost" onClick={reload}>Повторить</button>}
  </div>
}

function RecentLeads() {
  const { siteKey, site } = useActiveSite()
  const leads = useSiteResource<InboxPage>('/leads?offset=0')
  const url = (id?: string) => site.office_requests ? requestsUrl(siteKey, id)
    : siteAppPath(siteKey, '/leads') + (id ? '?id=' + encodeURIComponent(id) : '')
  return (
    <section className={s.panel}>
      <div className={s.row}>
        <h2><IconArticles /> Последние заявки</h2>
        <a href={url()}>Все заявки →</a>
      </div>
      {!leads.data ? <Pending {...leads} /> : !leads.data.items.length ?
        <p className="sites-meta">Здесь появятся обращения из форм на сайте.</p> :
        leads.data.items.slice(0, 3).map(lead => (
          <a className={s.lead} href={url(lead.id)} key={lead.id}>
            <div className={s.row}>
              <span className={lead.status === 'new' ? s.fresh : 'sites-meta'}>
                {states.find(state => state.value === lead.status)?.label}
              </span>
              <time className="sites-meta" dateTime={lead.created_at}>{shortDate(lead.created_at)}</time>
            </div>
            <strong>{leadTitle(lead.payload)}</strong>
            <span className={s.excerpt}>{lead.payload.comment || 'Без комментария'}</span>
            <span className="sites-meta">{[lead.payload.name, lead.payload.city].filter(Boolean).join(', ')}</span>
          </a>
        ))}
    </section>
  )
}

function Bot() {
  const { siteKey } = useActiveSite()
  const bot = useSiteResource<Profile>('/chatbot')
  const profile = bot.data
  return (
    <section className={s.panel}>
      <div className={s.row}>
        <h2><IconChat /> Чат-бот</h2>
        <a href={chatbotUrl(siteKey)}>Настройки →</a>
      </div>
      {!profile ? <Pending {...bot} /> : (
        <>
          <div className={s.speech}>
            <span aria-hidden="true">{botInitial(siteKey, profile.name)}</span>
            <div><strong>{profile.name || 'Имя не задано'}</strong>
              <p className={s.excerpt}>{profile.welcome || 'Добавьте приветствие в настройках.'}</p>
            </div>
          </div>
          <div className={s.row}>
            <span className="sites-meta">{profile.history_enabled ? 'История сохраняется' : 'Запись диалогов выключена'}</span>
            <a href={chatbotUrl(siteKey, true)}>Диалоги →</a>
          </div>
        </>
      )}
    </section>
  )
}

function Catalog() {
  const { siteKey } = useActiveSite()
  const products = useSiteResource<Product[]>('/products')
  const taxonomy = useSiteResource<Taxonomy>('/catalog/taxonomy')
  const release = useSiteResource<DeploymentState>('/catalog/deployment')
  const groups = taxonomy.data?.current_revision?.payload.categories || []
  const rows = products.data || []
  const counts = new Map<string, number>()
  for (const product of rows) {
    const id = product.current_revision?.payload.category
    if (id) counts.set(id, (counts.get(id) || 0) + 1)
  }
  const distribution = groups.map(group => ({ name: group.name, count: counts.get(group.id) || 0 }))
    .sort((a, b) => b.count - a.count)
  const other = rows.length - distribution.reduce((sum, item) => sum + item.count, 0)
  if (other > 0) distribution.push({ name: 'Без категории', count: other })
  const deployed = release.data
  return (
    <section className={s.panel}>
      <div className={s.row}>
        <h2><IconCatalog /> Каталог</h2>
        <Link href={siteAppPath(siteKey, '/products')}>Товары →</Link>
      </div>
      {!products.data ? <Pending {...products} /> : (
        <>
          <div className={s.counts}>
            <div><b>{rows.length}</b>Всего товаров</div>
            <div><b>{rows.filter(p => p.website_visible).length}</b>К публикации</div>
          </div>
          <div className={s.row}>
            <Link href={siteAppPath(siteKey, '/products/categories')}>Категории →</Link>
            <Link href={siteAppPath(siteKey, '/media')}>Медиа →</Link>
          </div>
          {!taxonomy.data ? <Pending {...taxonomy} /> :
            <ul className={s.chart}>
              {distribution.map(({ name, count }) => (
                <li key={name}>{name}
                  <span><i style={{ width: (100 * count / Math.max(1, distribution[0].count)) + '%' }} /></span>
                  <b>{count}</b>
                </li>
              ))}
            </ul>}
        </>
      )}
      <div className={s.publish}>
        <div className={s.row}>
          <h2><IconPublish /> Публикация каталога</h2>
          <Link href={siteAppPath(siteKey, '/publish')}>Открыть →</Link>
        </div>
        {!deployed ? <Pending {...release} /> : !deployed.desired ? <p className="sites-meta">Выпусков пока нет.</p> :
          <div>
            <strong className={deployed.sync_state === 'in_sync' ? s.synced : undefined}>
              Выпуск №{deployed.desired.number} · {deployed.sync_state === 'in_sync' ? 'доставлен' : humanSync(deployed.sync_state)}
            </strong>
            <p className="sites-meta">Создан {shortDate(deployed.desired.created_at)}</p>
          </div>}
      </div>
    </section>
  )
}

export function SiteOverview({ children }: { children?: React.ReactNode }) {
  const { site, siteKey } = useActiveSite()
  const url = storefrontUrl(site.origins.production, '/')
  const [version, refresh] = useState(0)
  return (
    <div className={s.dashboard}>
      <div className={s.row}>
        <div className={s.site}>
          <h1>{site.name}</h1>
          {url && <a href={url.href} target="_blank" rel="noreferrer">{url.hostname} ↗</a>}
        </div>
        <button className="btn" onClick={() => refresh(v => v + 1)}>Обновить</button>
      </div>
      <div className={s.columns} key={siteKey + ':' + version}>
        <div className={s.stack}><RecentLeads /><Bot />{children}</div>
        <Catalog />
      </div>
    </div>
  )
}
