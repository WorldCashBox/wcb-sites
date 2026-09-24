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

type UiState =
  | 'loading'
  | 'ready'
  | 'empty'
  | 'error'
  | 'saving'
  | 'saved'
  | 'conflict'
  | 'unauthorized'

export default function SettingsPage() {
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
        setMessage('Контакты ещё не заданы — заполните форму и сохраните.')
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
        setMessage('Нужен вход через Office.')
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
    if (!entry?.current_revision && state !== 'empty') return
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
            base_revision_id: entry?.current_revision?.id ?? null,
            payload: form,
          }),
        },
      )
      if (!revision) {
        throw new Error('Пустой ответ при сохранении')
      }
      setEntry({
        ...(entry || {
          id: '',
          site_key: 'worldcashbox',
          content_type: 'site_settings',
          schema_version: 1,
          entry_key: 'site-settings',
          current_revision: null,
        }),
        current_revision: revision,
      })
      setForm(revision.payload)
      setState('saved')
      setMessage('Черновик сохранён. Чтобы изменения попали на сайт — опубликуйте.')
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
          'Кто-то уже сохранил более новую версию. Ваши значения в форме — перенесите нужное и сохраните снова.',
        )
        try {
          const fresh = await apiFetch<EntryResponse>(
            '/api/v1/sites/worldcashbox/entries/site-settings',
          )
          setEntry(fresh)
        } catch {
          // keep local form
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
    state === 'saving' ||
    state === 'empty'

  return (
    <div className="sites-stack">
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

      {state === 'loading' && (
        <StatusBanner tone="info">Загрузка…</StatusBanner>
      )}
      {state === 'empty' && message && (
        <StatusBanner tone="info">{message}</StatusBanner>
      )}
      {state === 'error' && <StatusBanner tone="error">{message}</StatusBanner>}
      {state === 'saved' && (
        <StatusBanner tone="success">{message}</StatusBanner>
      )}
      {state === 'conflict' && (
        <StatusBanner tone="warning">
          {message}
          {conflict?.expected && conflict?.actual && (
            <details className="sites-support" style={{ marginTop: 8 }}>
              <summary>Для поддержки</summary>
              <div>
                expected: <code>{conflict.expected}</code>
                <br />
                actual: <code>{conflict.actual}</code>
              </div>
            </details>
          )}
        </StatusBanner>
      )}
      {state === 'saving' && (
        <StatusBanner tone="info">Сохранение…</StatusBanner>
      )}

      {sites.length > 0 && (
        <p className="sites-meta">
          Сайт:{' '}
          {sites.map((site) => (
            <span key={site.id}>
              {site.name} <code className="muted">({site.site_key})</code>
            </span>
          ))}
        </p>
      )}

      {fieldErrors.length > 0 && (
        <StatusBanner tone="error">
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {fieldErrors.map((item) => (
              <li key={`${item.path}-${item.message}`}>
                {item.message}
              </li>
            ))}
          </ul>
        </StatusBanner>
      )}

      {showForm && (
        <Panel
          title="Контакты и адрес"
          lead="Эти данные показываются на публичном сайте"
          headingId="settings-form-heading"
        >
          <form onSubmit={onSave}>
            <Field
              label="Название бренда"
              value={form.brand_name}
              onChange={(value) => updateField('brand_name', value)}
            />
            <Field
              label="Телефон (международный формат)"
              value={form.phone.e164}
              onChange={(value) => updateField('phone.e164', value)}
            />
            <Field
              label="Телефон (как показывать)"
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
                Сохранить черновик
              </button>
            </ActionRow>
          </form>
        </Panel>
      )}
    </div>
  )
}
