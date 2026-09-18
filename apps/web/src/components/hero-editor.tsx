'use client'

import { FormEvent, useEffect, useState } from 'react'
import { Field, StatusBanner } from '@/components/ui'
import { ApiError, apiFetch } from '@/lib/api'
import {
  changedHeroFields,
  heroFieldValue,
  mergeHeroDraft,
  type BenefitKey,
  type HeroPayload,
  type MergeChoices,
} from '@/lib/hero-merge'

type Revision = { id: string; number: number; payload: HeroPayload }
type Entry = { current_revision: Revision | null }
type State = 'loading' | 'ready' | 'saving' | 'saved' | 'error' | 'conflict'
type Preview = {
  id: string
  revision_id: string
  expires_at: string
  delivery_status: 'delivered' | 'failed' | 'unknown'
  preview_url: string | null
  error_code: string | null
}

export function HeroEditor() {
  const [entry, setEntry] = useState<Entry | null>(null)
  const [form, setForm] = useState<HeroPayload | null>(null)
  const [state, setState] = useState<State>('loading')
  const [message, setMessage] = useState('')
  const [serverRevision, setServerRevision] = useState<Revision | null>(null)
  const [mergeChoices, setMergeChoices] = useState<MergeChoices>({})
  const [preview, setPreview] = useState<Preview | null>(null)
  const [previewBusy, setPreviewBusy] = useState(false)
  const [previewMessage, setPreviewMessage] = useState('')

  async function load() {
    setState('loading')
    setMessage('')
    setPreview(null)
    try {
      const loaded = await apiFetch<Entry>('/api/v1/sites/worldcashbox/entries/home')
      if (!loaded.current_revision) throw new Error('У page.home нет текущей revision.')
      setEntry(loaded)
      setForm(loaded.current_revision.payload)
      setState('ready')
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      setState('error')
      setMessage(err.body?.error?.message || err.message || 'Ошибка загрузки hero')
    }
  }

  useEffect(() => { void load() }, [])

  async function fetchLatestForComparison() {
    // A failed refresh must not leave a stale comparison or re-enable saving
    // against the revision that just conflicted.
    setServerRevision(null)
    setMergeChoices({})
    setState('conflict')
    setMessage('Получаем текущую серверную revision; локальный черновик сохранён.')
    try {
      const latest = await apiFetch<Entry>('/api/v1/sites/worldcashbox/entries/home')
      if (!latest.current_revision) throw new Error('У page.home нет текущей revision.')
      setEntry(latest)
      setServerRevision(latest.current_revision)
      setMessage('Локальный черновик сохранён в форме. Ниже показана новая серверная revision для ручного сравнения; замена формы серверной версией требует отдельного действия.')
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      setMessage(`Не удалось получить новую серверную revision: ${err.body?.error?.message || err.message || 'ошибка загрузки'}. Локальный черновик сохранён, повторите загрузку; сохранение пока заблокировано.`)
    }
  }

  function replaceDraftWithServer() {
    if (!serverRevision) return
    if (!window.confirm('Локальный черновик будет удалён и заменён server revision. Это действие нельзя отменить. Продолжить?')) return
    setForm(structuredClone(serverRevision.payload))
    setServerRevision(null)
    setState('ready')
    setMessage('Форма заменена серверной revision. Локальный черновик отброшен по явному действию.')
  }

  function resolveConflict() {
    if (!serverRevision || !form) return
    setForm(mergeHeroDraft(serverRevision.payload, form, mergeChoices))
    setEntry({ current_revision: serverRevision })
    setServerRevision(null)
    setMergeChoices({})
    setState('ready')
    setMessage('Выбор применён к новой базовой revision. Проверьте форму и сохраните.')
  }

  function setText(path: string, value: string) {
    setPreview(null)
    setPreviewMessage('')
    setForm((current) => {
      if (!current) return current
      const next = structuredClone(current)
      const hero = next.hero
      if (path === 'eyebrow') hero.eyebrow = value
      if (path === 'title_line_1') hero.title_line_1 = value
      if (path === 'title_line_2') hero.title_line_2 = value
      if (path === 'lead') hero.lead = value
      if (path === 'supporting_line') hero.supporting_line = value
      if (path === 'primary_cta_label') hero.primary_cta_label = value
      if (path === 'secondary_cta_label') hero.secondary_cta_label = value
      if (path.startsWith('benefits.')) {
        const key = path.slice('benefits.'.length) as BenefitKey
        const benefit = hero.benefits.find((item) => item.key === key)
        if (benefit) benefit.text = value
      }
      return next
    })
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (state === 'conflict' || state === 'saving' || !entry?.current_revision || !form) return
    setState('saving')
    setMessage('')
    setPreview(null)
    try {
      const revision = await apiFetch<Revision>('/api/v1/sites/worldcashbox/entries/home/revisions', {
        method: 'POST',
        body: JSON.stringify({ base_revision_id: entry.current_revision.id, payload: form }),
      })
      setEntry({ current_revision: revision })
      setForm(revision.payload)
      setState('saved')
      setMessage(`Hero сохранён как revision #${revision.number}.`)
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      if (err.status === 409) {
        setState('conflict')
        setMessage('Черновик уже изменил другой редактор. Локальный текст оставлен в форме.')
        void fetchLatestForComparison()
        return
      }
      setState('error')
      setMessage(err.body?.error?.message || err.message || 'Ошибка сохранения hero')
    }
  }

  async function openPreview(retryId?: string) {
    if (!entry?.current_revision || !form || previewBusy) return
    if (JSON.stringify(form) !== JSON.stringify(entry.current_revision.payload)) return
    setPreviewBusy(true)
    setPreviewMessage('Готовим предпросмотр на сайте…')
    try {
      const path = retryId
        ? `/api/v1/sites/worldcashbox/previews/${retryId}/deliver`
        : '/api/v1/sites/worldcashbox/previews'
      const result = await apiFetch<Preview>(path, {
        method: 'POST',
        ...(!retryId ? { body: JSON.stringify({ revision_id: entry.current_revision.id }) } : {}),
      })
      setPreview(result)
      setPreviewMessage(result.delivery_status === 'delivered'
        ? 'Снимок доставлен. Откройте ссылку ниже; она действует 10 минут.'
        : 'Сайт не подтвердил предпросмотр. Публичная страница не изменилась; можно повторить доставку этого же снимка.')
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      setPreviewMessage(err.body?.error?.message || err.message || 'Не удалось подготовить предпросмотр.')
    } finally {
      setPreviewBusy(false)
    }
  }

  return (
    <section style={{ marginTop: 40 }} aria-labelledby="hero-editor-heading">
      <h2 id="hero-editor-heading" style={{ fontSize: 20, marginBottom: 8 }}>Главная · hero</h2>
      <p style={{ color: '#445466', marginTop: 0 }}>
        Редактируется только текст. Изображения, порядок блоков и действия кнопок зафиксированы.
      </p>
      {state === 'loading' && <StatusBanner tone="info">Загрузка hero…</StatusBanner>}
      {state === 'saving' && <StatusBanner tone="info">Сохранение hero…</StatusBanner>}
      {state === 'saved' && <StatusBanner tone="success">{message}</StatusBanner>}
      {state === 'error' && <StatusBanner tone="error">{message}</StatusBanner>}
      {state === 'conflict' && (
        <StatusBanner tone="warning">
          {message}
          <div style={{ marginTop: 8 }}>
            <button type="button" onClick={() => void fetchLatestForComparison()}>
              Получить текущую server revision
            </button>
            {serverRevision && (
              <button type="button" onClick={replaceDraftWithServer} style={{ marginLeft: 8 }}>
                Заменить форму server revision
              </button>
            )}
          </div>
        </StatusBanner>
      )}
      {serverRevision && form && (
        <details style={{ marginBottom: 16 }} open>
          <summary>Новая server revision #{serverRevision.number} — сравнение (read-only)</summary>
          <p style={{ color: '#445466' }}>Для каждого различающегося поля выберите значение. Поля без выбора останутся серверными.</p>
          {changedHeroFields(form, serverRevision.payload).map((path) => (
            <div key={path} style={compareRowStyle}>
              <strong>{path}</strong>
              <div><label><input type="radio" name={`merge-${path}`} checked={mergeChoices[path] === 'server' || !mergeChoices[path]} onChange={() => setMergeChoices((current) => ({ ...current, [path]: 'server' }))} /> server: {heroFieldValue(serverRevision.payload, path)}</label></div>
              <div><label><input type="radio" name={`merge-${path}`} checked={mergeChoices[path] === 'local'} onChange={() => setMergeChoices((current) => ({ ...current, [path]: 'local' }))} /> local: {heroFieldValue(form, path)}</label></div>
            </div>
          ))}
          <button type="button" onClick={resolveConflict}>Применить выбор к новой базе</button>
        </details>
      )}
      {form && (
        <form onSubmit={save}>
          <Field label="hero.eyebrow" value={form.hero.eyebrow} onChange={(v) => setText('eyebrow', v)} />
          <Field label="hero.title_line_1" value={form.hero.title_line_1} onChange={(v) => setText('title_line_1', v)} />
          <Field label="hero.title_line_2" value={form.hero.title_line_2} onChange={(v) => setText('title_line_2', v)} />
          <Field label="hero.lead" value={form.hero.lead} onChange={(v) => setText('lead', v)} multiline />
          <Field label="hero.supporting_line" value={form.hero.supporting_line} onChange={(v) => setText('supporting_line', v)} multiline />
          <Field label="hero.primary_cta_label" value={form.hero.primary_cta_label} onChange={(v) => setText('primary_cta_label', v)} />
          <Field label="hero.secondary_cta_label" value={form.hero.secondary_cta_label} onChange={(v) => setText('secondary_cta_label', v)} />
          {form.hero.benefits.map((benefit) => (
            <Field key={benefit.key} label={`hero.benefits.${benefit.key}.text (ключ и позиция закреплены)`} value={benefit.text} onChange={(v) => setText(`benefits.${benefit.key}`, v)} />
          ))}
          <button type="submit" style={buttonStyle} disabled={state === 'saving' || state === 'conflict'}>
            {state === 'conflict' ? 'Сначала разрешите конфликт' : 'Сохранить новую revision hero'}
          </button>
        </form>
      )}
      {entry?.current_revision && form && (
        <div style={{ marginTop: 16 }}>
          <button type="button" style={buttonStyle}
            disabled={previewBusy || state === 'saving' || state === 'conflict' ||
              JSON.stringify(form) !== JSON.stringify(entry.current_revision.payload)}
            onClick={() => void openPreview()}>
            {previewBusy ? 'Готовим предпросмотр…' : `Предпросмотр revision #${entry.current_revision.number}`}
          </button>
          {JSON.stringify(form) !== JSON.stringify(entry.current_revision.payload) && (
            <p style={{ color: '#445466' }}>Сначала сохраните изменения текста.</p>
          )}
          {previewMessage && (
            <StatusBanner tone={preview?.delivery_status === 'delivered' ? 'success' : 'warning'}>
              {previewMessage}
              {preview?.delivery_status === 'delivered' && preview.preview_url && (
                <p style={{ margin: '8px 0 0' }}>
                  <a href={preview.preview_url} target="_blank" rel="noopener noreferrer"
                    referrerPolicy="no-referrer">Открыть предпросмотр</a>
                  {' '}· revision #{entry.current_revision.number} · до{' '}
                  <time dateTime={preview.expires_at}>
                    {new Date(preview.expires_at).toLocaleTimeString('ru-RU', {
                      hour: '2-digit', minute: '2-digit',
                    })}
                  </time>
                </p>
              )}
              {preview && preview.delivery_status !== 'delivered' && (
                <button type="button" disabled={previewBusy}
                  onClick={() => void openPreview(preview.id)} style={{ marginTop: 8 }}>
                  Повторить доставку
                </button>
              )}
            </StatusBanner>
          )}
        </div>
      )}
    </section>
  )
}

const buttonStyle = {
  border: 'none', borderRadius: 8, padding: '10px 14px', background: '#1f4b6e',
  color: '#fff', fontSize: 14, cursor: 'pointer',
} as const

const compareRowStyle = {
  marginBottom: 12,
  padding: 10,
  border: '1px solid #c5d0da',
  borderRadius: 8,
  background: '#fff',
} as const
