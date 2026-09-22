'use client'

import { FormEvent, useEffect, useState } from 'react'
import {
  ApiError,
  EntryResponse,
  Site,
  SiteSettingsPayload,
  apiFetch,
  emptyPayload,
  getDevToken,
  isDevTokenUiEnabled,
  officeLoginUrl,
  setDevToken,
} from '@/lib/api'
import { ActionRow, Field, Panel, StatusBanner } from '@/components/ui'
import { SitesShell, type SitesSection } from '@/components/SitesShell'
import { HeroEditor } from '@/components/hero-editor'
import { PromotionsEditor } from '@/components/promotions-editor'
import { ReleasePanel } from '@/components/release-panel'
import { TaxonomyEditor } from '@/components/taxonomy-editor'
import { ProductsEditor } from '@/components/products-editor'
import { CatalogReleasePanel } from '@/components/catalog-release-panel'

type UiState =
  | 'loading'
  | 'ready'
  | 'empty'
  | 'error'
  | 'saving'
  | 'saved'
  | 'conflict'
  | 'unauthorized'

export default function HomePage() {
  const [section, setSection] = useState<SitesSection>('settings')
  const [tokenInput, setTokenInput] = useState('')
  const [sites, setSites] = useState<Site[]>([])
  const [entry, setEntry] = useState<EntryResponse | null>(null)
  const [form, setForm] = useState<SiteSettingsPayload>(emptyPayload())
  const [state, setState] = useState<UiState>('loading')
  const [message, setMessage] = useState('')
  const [fieldErrors, setFieldErrors] = useState<
    Array<{ path: string; message: string }>
  >([])
  const [conflict, setConflict] = useState<{
    expected?: string
    actual?: string
  } | null>(null)
  const [loginHref, setLoginHref] = useState('')
  const allowDevToken = isDevTokenUiEnabled()

  async function loadAll() {
    setState('loading')
    setMessage('')
    setFieldErrors([])
    setConflict(null)
    try {
      const loadedSites = await apiFetch<Site[]>('/api/v1/sites')
      setSites(loadedSites)
      if (loadedSites.length === 0) {
        setEntry(null)
        setState('empty')
        setMessage('Нет доступных сайтов для этой организации.')
        return
      }
      const loadedEntry = await apiFetch<EntryResponse>(
        '/api/v1/sites/worldcashbox/entries/site-settings',
      )
      setEntry(loadedEntry)
      if (!loadedEntry.current_revision) {
        setForm(emptyPayload())
        setState('empty')
        setMessage('У site_settings нет текущей revision.')
        return
      }
      setForm(loadedEntry.current_revision.payload)
      setState('ready')
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      if (err.status === 401) {
        const next =
          typeof window !== 'undefined'
            ? window.location.href
            : process.env.NEXT_PUBLIC_SITES_WEB_ORIGIN || 'http://localhost:3010'
        setLoginHref(officeLoginUrl(next))
        setState('unauthorized')
        setMessage('Нужен вход через Office (httpOnly cookie wcb_access).')
        return
      }
      setState('error')
      setMessage(err.body?.error?.message || err.message || 'Ошибка загрузки')
    }
  }

  useEffect(() => {
    void loadAll()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function updateField(path: string, value: string) {
    setForm((current) => {
      const next = structuredClone(current)
      if (path === 'brand_name') next.brand_name = value
      if (path === 'email') next.email = value
      if (path === 'phone.e164') next.phone.e164 = value
      if (path === 'phone.display') next.phone.display = value
      if (path === 'address.region') next.address.region = value
      if (path === 'address.locality') next.address.locality = value
      if (path === 'address.street') next.address.street = value
      if (path === 'address.office') next.address.office = value
      if (path === 'footer.contact_copy') next.footer.contact_copy = value
      return next
    })
  }

  async function onSave(event: FormEvent) {
    event.preventDefault()
    if (!entry?.current_revision) return
    setState('saving')
    setMessage('')
    setFieldErrors([])
    setConflict(null)
    try {
      const revision = await apiFetch<EntryResponse['current_revision']>(
        '/api/v1/sites/worldcashbox/entries/site-settings/revisions',
        {
          method: 'POST',
          body: JSON.stringify({
            base_revision_id: entry.current_revision.id,
            payload: form,
          }),
        },
      )
      if (!revision) {
        throw new Error('Пустой ответ revision')
      }
      setEntry({
        ...entry,
        current_revision: revision,
      })
      setForm(revision.payload)
      setState('saved')
      setMessage(`Сохранена revision #${revision.number}`)
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      if (err.status === 401) {
        const next =
          typeof window !== 'undefined'
            ? window.location.href
            : process.env.NEXT_PUBLIC_SITES_WEB_ORIGIN || 'http://localhost:3010'
        setLoginHref(officeLoginUrl(next))
        setState('unauthorized')
        setMessage('Сессия истекла. Войдите через Office.')
        return
      }
      if (err.status === 409 && err.body?.error) {
        setState('conflict')
        setConflict(err.body.error.details || null)
        setMessage(
          'Конфликт revision: на сервере уже есть более новая версия. Ваши значения сохранены в форме — перенесите нужное и сохраните снова.',
        )
        try {
          const fresh = await apiFetch<EntryResponse>(
            '/api/v1/sites/worldcashbox/entries/site-settings',
          )
          setEntry(fresh)
        } catch {
          // keep local form values even if refresh fails
        }
        return
      }
      if (err.status === 422 && err.body?.error?.details?.fields) {
        setState('error')
        setFieldErrors(err.body.error.details.fields)
        setMessage(err.body.error.message)
        return
      }
      setState('error')
      setMessage(err.body?.error?.message || err.message || 'Ошибка сохранения')
    }
  }

  function onDevTokenSubmit(event: FormEvent) {
    event.preventDefault()
    if (!allowDevToken) return
    setDevToken(tokenInput)
    void loadAll()
  }

  const showForm =
    state === 'ready' ||
    state === 'saved' ||
    state === 'conflict' ||
    state === 'error' ||
    state === 'saving'

  return (
    <SitesShell section={section} onSectionChange={setSection}>
      {allowDevToken && (
        <Panel
          title="Dev token"
          lead="Только для локальной разработки. Основной вход — cookie Office."
          headingId="dev-token-heading"
        >
          <form onSubmit={onDevTokenSubmit}>
            <StatusBanner tone="warning">
              Development-only: in-memory Bearer override. Current memory token:{' '}
              {getDevToken() ? 'set' : 'empty'}.
            </StatusBanner>
            <Field
              label="Dev access token (memory only)"
              value={tokenInput}
              onChange={setTokenInput}
              multiline
            />
            <ActionRow>
              <button type="submit" className="btn btn-primary">
                Apply memory token and reload
              </button>
            </ActionRow>
          </form>
        </Panel>
      )}

      {state === 'unauthorized' && (
        <StatusBanner tone="warning">
          {message}
          <div className="sites-actions" style={{ marginTop: 8 }}>
            <a className="btn btn-primary" href={loginHref}>
              Войти через Office
            </a>
          </div>
        </StatusBanner>
      )}

      {section === 'settings' && (
        <div className="sites-stack">
          {state === 'loading' && (
            <StatusBanner tone="info">Загрузка…</StatusBanner>
          )}
          {state === 'empty' && <StatusBanner tone="info">{message}</StatusBanner>}
          {state === 'error' && <StatusBanner tone="error">{message}</StatusBanner>}
          {state === 'saved' && (
            <StatusBanner tone="success">{message}</StatusBanner>
          )}
          {state === 'conflict' && (
            <StatusBanner tone="warning">
              {message}
              {conflict?.expected && conflict?.actual && (
                <div style={{ marginTop: 8 }}>
                  expected: <code>{conflict.expected}</code>
                  <br />
                  actual: <code>{conflict.actual}</code>
                </div>
              )}
            </StatusBanner>
          )}
          {state === 'saving' && (
            <StatusBanner tone="info">Сохранение…</StatusBanner>
          )}

          {sites.length > 0 && (
            <Panel title="Доступные сайты" headingId="sites-list-heading">
              <ul className="sites-list">
                {sites.map((site) => (
                  <li key={site.id} className="sites-list__item">
                    {site.name}{' '}
                    <code className="muted">({site.site_key})</code>
                  </li>
                ))}
              </ul>
            </Panel>
          )}

          {entry?.current_revision && (
            <p className="sites-meta">
              Текущая revision #{entry.current_revision.number} ·{' '}
              <code>{entry.current_revision.id}</code>
            </p>
          )}

          {fieldErrors.length > 0 && (
            <StatusBanner tone="error">
              <ul style={{ margin: 0, paddingLeft: 18 }}>
                {fieldErrors.map((item) => (
                  <li key={`${item.path}-${item.message}`}>
                    <code>{item.path}</code>: {item.message}
                  </li>
                ))}
              </ul>
            </StatusBanner>
          )}

          {showForm && (
            <Panel
              title="site_settings"
              lead="Контакты и адрес на публичном сайте"
              headingId="settings-form-heading"
            >
              <form onSubmit={onSave}>
                <Field
                  label="Название бренда"
                  value={form.brand_name}
                  onChange={(value) => updateField('brand_name', value)}
                />
                <Field
                  label="Телефон (E.164)"
                  value={form.phone.e164}
                  onChange={(value) => updateField('phone.e164', value)}
                />
                <Field
                  label="Телефон (отображение)"
                  value={form.phone.display}
                  onChange={(value) => updateField('phone.display', value)}
                />
                <Field
                  label="Email"
                  value={form.email}
                  onChange={(value) => updateField('email', value)}
                />
                <Field
                  label="Регион"
                  value={form.address.region}
                  onChange={(value) => updateField('address.region', value)}
                />
                <Field
                  label="Город"
                  value={form.address.locality}
                  onChange={(value) => updateField('address.locality', value)}
                />
                <Field
                  label="Улица"
                  value={form.address.street}
                  onChange={(value) => updateField('address.street', value)}
                />
                <Field
                  label="Офис"
                  value={form.address.office}
                  onChange={(value) => updateField('address.office', value)}
                />
                <Field
                  label="Текст в подвале"
                  value={form.footer.contact_copy}
                  onChange={(value) => updateField('footer.contact_copy', value)}
                  multiline
                />
                <ActionRow>
                  <button
                    type="submit"
                    className="btn btn-primary"
                    disabled={state === 'saving'}
                  >
                    Сохранить новую revision
                  </button>
                </ActionRow>
              </form>
            </Panel>
          )}
        </div>
      )}

      {section === 'home' && <HeroEditor />}
      {section === 'promotions' && <PromotionsEditor />}
      {section === 'catalog' && (
        <div className="sites-stack">
          <TaxonomyEditor />
          <ProductsEditor />
        </div>
      )}
      {section === 'releases' && (
        <div className="sites-stack">
          <ReleasePanel />
          <CatalogReleasePanel />
        </div>
      )}
    </SitesShell>
  )
}
