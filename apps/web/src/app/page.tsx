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
import { Field, PageShell, StatusBanner } from '@/components/ui'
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
  const [tokenInput, setTokenInput] = useState('')
  const [sites, setSites] = useState<Site[]>([])
  const [entry, setEntry] = useState<EntryResponse | null>(null)
  const [form, setForm] = useState<SiteSettingsPayload>(emptyPayload())
  const [state, setState] = useState<UiState>('loading')
  const [message, setMessage] = useState<string>('')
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
    <PageShell title="site_settings · worldcashbox">
      {allowDevToken && (
        <form onSubmit={onDevTokenSubmit} style={{ marginBottom: 20 }}>
          <StatusBanner tone="warning">
            Development-only: in-memory Bearer override. Primary auth is Office
            cookie <code>wcb_access</code>. Current memory token:{' '}
            {getDevToken() ? 'set' : 'empty'}.
          </StatusBanner>
          <Field
            label="Dev access token (memory only)"
            value={tokenInput}
            onChange={setTokenInput}
            multiline
          />
          <button type="submit" style={buttonStyle}>
            Apply memory token and reload
          </button>
        </form>
      )}

      {state === 'loading' && <StatusBanner tone="info">Загрузка…</StatusBanner>}
      {state === 'empty' && <StatusBanner tone="info">{message}</StatusBanner>}
      {state === 'error' && <StatusBanner tone="error">{message}</StatusBanner>}
      {state === 'saved' && <StatusBanner tone="success">{message}</StatusBanner>}
      {state === 'unauthorized' && (
        <StatusBanner tone="warning">
          {message}
          <div style={{ marginTop: 10 }}>
            <a href={loginHref} style={{ color: '#1f4b6e' }}>
              Войти через Office
            </a>
          </div>
        </StatusBanner>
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
      {state === 'saving' && <StatusBanner tone="info">Сохранение…</StatusBanner>}

      {sites.length > 0 && (
        <section style={{ marginBottom: 20 }}>
          <h2 style={{ fontSize: 16, marginBottom: 8 }}>Доступные сайты</h2>
          <ul>
            {sites.map((site) => (
              <li key={site.id}>
                {site.name} <code>({site.site_key})</code>
              </li>
            ))}
          </ul>
        </section>
      )}

      {entry?.current_revision && (
        <section style={{ marginBottom: 16 }}>
          <p style={{ margin: 0, color: '#445466' }}>
            Текущая revision #{entry.current_revision.number} ·{' '}
            <code>{entry.current_revision.id}</code>
          </p>
        </section>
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
        <form onSubmit={onSave}>
          <Field
            label="brand_name"
            value={form.brand_name}
            onChange={(value) => updateField('brand_name', value)}
          />
          <Field
            label="phone.e164"
            value={form.phone.e164}
            onChange={(value) => updateField('phone.e164', value)}
          />
          <Field
            label="phone.display"
            value={form.phone.display}
            onChange={(value) => updateField('phone.display', value)}
          />
          <Field
            label="email"
            value={form.email}
            onChange={(value) => updateField('email', value)}
          />
          <Field
            label="address.region"
            value={form.address.region}
            onChange={(value) => updateField('address.region', value)}
          />
          <Field
            label="address.locality"
            value={form.address.locality}
            onChange={(value) => updateField('address.locality', value)}
          />
          <Field
            label="address.street"
            value={form.address.street}
            onChange={(value) => updateField('address.street', value)}
          />
          <Field
            label="address.office"
            value={form.address.office}
            onChange={(value) => updateField('address.office', value)}
          />
          <Field
            label="footer.contact_copy"
            value={form.footer.contact_copy}
            onChange={(value) => updateField('footer.contact_copy', value)}
            multiline
          />
          <button type="submit" style={buttonStyle} disabled={state === 'saving'}>
            Сохранить новую revision
          </button>
        </form>
      )}
      <HeroEditor />
      <PromotionsEditor />
      <TaxonomyEditor />
      <ProductsEditor />
      <ReleasePanel />
      <CatalogReleasePanel />
    </PageShell>
  )
}

const buttonStyle = {
  border: 'none',
  borderRadius: 8,
  padding: '10px 14px',
  background: '#1f4b6e',
  color: '#fff',
  fontSize: 14,
  cursor: 'pointer',
} as const
