'use client'

import { FormEvent, useEffect, useState } from 'react'
import { ActionRow, Field, Panel, StatusBanner } from '@/components/ui'
import { ApiError, apiFetch } from '@/lib/api'
import { MediaPicker, type MediaRef } from '@/components/media-picker'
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

export function HeroEditor() {
  const [entry, setEntry] = useState<Entry | null>(null)
  const [form, setForm] = useState<HeroPayload | null>(null)
  const [state, setState] = useState<State>('loading')
  const [message, setMessage] = useState('')
  const [serverRevision, setServerRevision] = useState<Revision | null>(null)
  const [mergeChoices, setMergeChoices] = useState<MergeChoices>({})

  async function load() {
    setState('loading')
    setMessage('')
    try {
      const loaded = await apiFetch<Entry>('/api/v1/sites/worldcashbox/entries/home-v2')
      setEntry(loaded)
      if (loaded.current_revision) {
        setForm(loaded.current_revision.payload)
      } else {
        const legacy = await apiFetch<Entry>('/api/v1/sites/worldcashbox/entries/home')
        if (!legacy.current_revision) throw new Error('У page.home@1 нет текущей revision.')
        setForm({
          ...structuredClone(legacy.current_revision.payload),
          hero: {
            ...structuredClone(legacy.current_revision.payload.hero),
            media: { left: null, right: null },
          },
        })
        setMessage('Текст перенесён из page.home@1. Выберите два изображения для первой revision v2.')
      }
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
      const latest = await apiFetch<Entry>('/api/v1/sites/worldcashbox/entries/home-v2')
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

  function setMedia(side: 'left' | 'right', value: MediaRef | null) {
    setForm((current) => {
      if (!current) return current
      const next = structuredClone(current)
      next.hero.media ||= { left: null, right: null }
      next.hero.media[side] = value
      return next
    })
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (state === 'conflict' || state === 'saving' || !entry || !form) return
    setState('saving')
    setMessage('')
    try {
      const revision = await apiFetch<Revision>('/api/v1/sites/worldcashbox/entries/home-v2/revisions', {
        method: 'POST',
        body: JSON.stringify({ base_revision_id: entry.current_revision?.id || null, payload: form }),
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

  return (
    <Panel
      title="Hero · page.home@2"
      lead="Текст сохраняется вместе с двумя неизменяемыми ссылками на готовые варианты медиа."
      headingId="hero-editor-heading"
    >
      {state === 'loading' && <StatusBanner tone="info">Загрузка hero…</StatusBanner>}
      {state === 'saving' && <StatusBanner tone="info">Сохранение hero…</StatusBanner>}
      {state === 'saved' && <StatusBanner tone="success">{message}</StatusBanner>}
      {state === 'error' && <StatusBanner tone="error">{message}</StatusBanner>}
      {state === 'conflict' && (
        <StatusBanner tone="warning">
          {message}
          <ActionRow>
            <button
              type="button"
              className="btn"
              onClick={() => void fetchLatestForComparison()}
            >
              Получить текущую server revision
            </button>
            {serverRevision && (
              <button
                type="button"
                className="btn"
                onClick={replaceDraftWithServer}
              >
                Заменить форму server revision
              </button>
            )}
          </ActionRow>
        </StatusBanner>
      )}
      {serverRevision && form && (
        <details open>
          <summary>
            Новая server revision #{serverRevision.number} — сравнение (read-only)
          </summary>
          <p className="muted">
            Для каждого различающегося поля выберите значение. Поля без выбора
            останутся серверными.
          </p>
          {changedHeroFields(form, serverRevision.payload).map((path) => (
            <div key={path} className="sites-compare">
              <strong>{path}</strong>
              <div>
                <label>
                  <input
                    type="radio"
                    name={`merge-${path}`}
                    checked={
                      mergeChoices[path] === 'server' || !mergeChoices[path]
                    }
                    onChange={() =>
                      setMergeChoices((current) => ({
                        ...current,
                        [path]: 'server',
                      }))
                    }
                  />{' '}
                  server: {heroFieldValue(serverRevision.payload, path)}
                </label>
              </div>
              <div>
                <label>
                  <input
                    type="radio"
                    name={`merge-${path}`}
                    checked={mergeChoices[path] === 'local'}
                    onChange={() =>
                      setMergeChoices((current) => ({
                        ...current,
                        [path]: 'local',
                      }))
                    }
                  />{' '}
                  local: {heroFieldValue(form, path)}
                </label>
              </div>
            </div>
          ))}
          <button type="button" className="btn btn-primary" onClick={resolveConflict}>
            Применить выбор к новой базе
          </button>
        </details>
      )}
      {form && (
        <form onSubmit={save}>
          <Field
            label="hero.eyebrow"
            value={form.hero.eyebrow}
            onChange={(v) => setText('eyebrow', v)}
          />
          <Field
            label="hero.title_line_1"
            value={form.hero.title_line_1}
            onChange={(v) => setText('title_line_1', v)}
          />
          <Field
            label="hero.title_line_2"
            value={form.hero.title_line_2}
            onChange={(v) => setText('title_line_2', v)}
          />
          <Field
            label="hero.lead"
            value={form.hero.lead}
            onChange={(v) => setText('lead', v)}
            multiline
          />
          <Field
            label="hero.supporting_line"
            value={form.hero.supporting_line}
            onChange={(v) => setText('supporting_line', v)}
            multiline
          />
          <Field
            label="hero.primary_cta_label"
            value={form.hero.primary_cta_label}
            onChange={(v) => setText('primary_cta_label', v)}
          />
          <Field
            label="hero.secondary_cta_label"
            value={form.hero.secondary_cta_label}
            onChange={(v) => setText('secondary_cta_label', v)}
          />
          {form.hero.benefits.map((benefit) => (
            <Field
              key={benefit.key}
              label={`hero.benefits.${benefit.key}.text (ключ и позиция закреплены)`}
              value={benefit.text}
              onChange={(v) => setText(`benefits.${benefit.key}`, v)}
            />
          ))}
          <MediaPicker
            label="hero.media.left"
            value={form.hero.media?.left || null}
            onChange={(value) => setMedia('left', value)}
          />
          <MediaPicker
            label="hero.media.right"
            value={form.hero.media?.right || null}
            onChange={(value) => setMedia('right', value)}
          />
          <ActionRow>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={state === 'saving' || state === 'conflict'}
            >
              {state === 'conflict'
                ? 'Сначала разрешите конфликт'
                : 'Сохранить новую revision hero'}
            </button>
          </ActionRow>
        </form>
      )}
      <p className="sites-meta">
        Предпросмотр и production release остаются на page.home@1 до отдельного
        cutover.
      </p>
    </Panel>
  )
}
