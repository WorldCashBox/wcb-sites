'use client'

import { FormEvent, useEffect, useState } from 'react'
import { ActionRow, Field, Panel, StatusBanner } from '@/components/ui'
import { ApiError, apiFetch } from '@/lib/api'
import { useActiveSite } from '@/components/ActiveSite'
import { siteApiPath } from '@/lib/site'
import { MediaPicker, type MediaRef } from '@/components/media-picker'
import { useEditorChrome } from '@/components/EditorChrome'
import {
  changedHeroFields,
  heroFieldValue,
  mergeHeroDraft,
  type BenefitKey,
  type HeroPayload,
  type MergeChoices,
} from '@/lib/hero-merge'
import { createHomePreview } from '@/lib/preview'

type Revision = { id: string; number: number; payload: HeroPayload }
type Entry = { current_revision: Revision | null }
type State = 'loading' | 'ready' | 'saving' | 'saved' | 'error' | 'conflict'

export function HeroEditor() {
  const { siteKey } = useActiveSite()
  const { register, unregister } = useEditorChrome()
  const [entry, setEntry] = useState<Entry | null>(null)
  const [form, setForm] = useState<HeroPayload | null>(null)
  const [baseline, setBaseline] = useState<HeroPayload | null>(null)
  const [state, setState] = useState<State>('loading')
  const [message, setMessage] = useState('')
  const [tone, setTone] = useState<'info' | 'success' | 'warning' | 'error'>(
    'info',
  )
  const [previewBusy, setPreviewBusy] = useState(false)
  const [serverRevision, setServerRevision] = useState<Revision | null>(null)
  const [mergeChoices, setMergeChoices] = useState<MergeChoices>({})

  const dirty =
    form !== null &&
    baseline !== null &&
    JSON.stringify(form) !== JSON.stringify(baseline)

  async function load() {
    setState('loading')
    setMessage('')
    try {
      const loaded = await apiFetch<Entry>(siteApiPath(siteKey, '/entries/home-v2'))
      setEntry(loaded)
      if (loaded.current_revision) {
        const payload = structuredClone(loaded.current_revision.payload)
        setForm(payload)
        setBaseline(structuredClone(payload))
      } else {
        const legacy = await apiFetch<Entry>(siteApiPath(siteKey, '/entries/home'))
        if (!legacy.current_revision) throw new Error('У page.home@1 нет текущей revision.')
        const payload = {
          ...structuredClone(legacy.current_revision.payload),
          hero: {
            ...structuredClone(legacy.current_revision.payload.hero),
            media: { left: null, right: null },
          },
        }
        setForm(payload)
        setBaseline(structuredClone(payload))
        setMessage('Текст перенесён из предыдущей версии. Выберите два изображения и сохраните.')
      }
      setState('ready')
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      setState('error')
      setMessage(err.body?.error?.message || err.message || 'Ошибка загрузки hero')
    }
  }

  useEffect(() => {
    void load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [siteKey])

  async function fetchLatestForComparison() {
    // A failed refresh must not leave a stale comparison or re-enable saving
    // against the revision that just conflicted.
    setServerRevision(null)
    setMergeChoices({})
    setState('conflict')
    setMessage('Получаем текущую серверную revision; локальный черновик сохранён.')
    try {
      const latest = await apiFetch<Entry>(siteApiPath(siteKey, '/entries/home-v2'))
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
    const payload = structuredClone(serverRevision.payload)
    setForm(payload)
    setBaseline(structuredClone(payload))
    setServerRevision(null)
    setState('ready')
    setMessage('Форма заменена серверной revision. Локальный черновик отброшен по явному действию.')
  }

  function resolveConflict() {
    if (!serverRevision || !form) return
    const merged = mergeHeroDraft(serverRevision.payload, form, mergeChoices)
    setForm(merged)
    setBaseline(structuredClone(serverRevision.payload))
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

  async function saveDraft(): Promise<boolean> {
    if (state === 'conflict' || state === 'saving' || !entry || !form) {
      return false
    }
    setState('saving')
    setMessage('')
    try {
      const revision = await apiFetch<Revision>(siteApiPath(siteKey, '/entries/home-v2/revisions'), {
        method: 'POST',
        body: JSON.stringify({ base_revision_id: entry.current_revision?.id || null, payload: form }),
      })
      setEntry({ current_revision: revision })
      setForm(revision.payload)
      setBaseline(structuredClone(revision.payload))
      setState('saved')
      setTone('success')
      setMessage(
        `Черновик сохранён (#${revision.number}). Опубликуйте через «Публикация».`,
      )
      return true
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      if (err.status === 409) {
        setState('conflict')
        setTone('warning')
        setMessage('Черновик уже изменил другой редактор. Локальный текст оставлен в форме.')
        void fetchLatestForComparison()
        return false
      }
      setState('error')
      setTone('error')
      setMessage(err.body?.error?.message || err.message || 'Ошибка сохранения hero')
      return false
    }
  }

  async function openPreview() {
    if (previewBusy || state === 'conflict' || state === 'saving') return
    if (!form?.hero.media?.left || !form.hero.media.right) {
      setTone('error')
      setMessage('Для предпросмотра выберите оба изображения героя и сохраните черновик.')
      return
    }
    setPreviewBusy(true)
    setMessage('')
    try {
      let revisionId = entry?.current_revision?.id || null
      if (dirty || !revisionId) {
        const ok = await saveDraft()
        if (!ok) return
        revisionId = null
      }
      // After saveDraft, entry state may not have flushed into this closure.
      const latest = await apiFetch<Entry>(siteApiPath(siteKey, '/entries/home-v2'))
      revisionId = latest.current_revision?.id || revisionId
      if (!revisionId) {
        throw new Error('Сначала сохраните черновик главной.')
      }
      const preview = await createHomePreview(siteKey, revisionId)
      if (preview.delivery_status !== 'delivered' || !preview.preview_url) {
        throw new Error(
          preview.error_code === 'preview_delivery_unknown'
            ? 'Сайт не подтвердил доставку предпросмотра. Повторите через минуту.'
            : 'Не удалось доставить предпросмотр на сайт.',
        )
      }
      window.open(preview.preview_url, '_blank', 'noopener,noreferrer')
      setTone('success')
      setMessage(
        `Предпросмотр открыт (до ${new Date(preview.expires_at).toLocaleTimeString('ru-RU')}).`,
      )
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      setTone('error')
      setMessage(err.body?.error?.message || err.message || 'Ошибка предпросмотра')
    } finally {
      setPreviewBusy(false)
    }
  }

  useEffect(() => {
    register({
      stream: 'content',
      dirty,
      saved: state === 'saved' && !dirty,
      busy: state === 'saving' || previewBusy,
      onSave: () => saveDraft(),
      onPreview: () => openPreview(),
    })
    return () => unregister()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dirty, state, form, entry, siteKey, previewBusy])

  async function save(event: FormEvent) {
    event.preventDefault()
    await saveDraft()
  }

  return (
    <Panel
      title="Первая полоса"
      lead="Текст и два изображения. Сохранение — черновик; на сайт — через Публикацию."
      headingId="hero-editor-heading"
    >
      {state === 'loading' && <StatusBanner tone="info">Загрузка…</StatusBanner>}
      {state === 'saving' && <StatusBanner tone="info">Сохранение…</StatusBanner>}
      {previewBusy && <StatusBanner tone="info">Открываем предпросмотр…</StatusBanner>}
      {state === 'saved' && message && (
        <StatusBanner tone={tone}>{message}</StatusBanner>
      )}
      {state === 'ready' && message && (
        <StatusBanner tone={tone}>{message}</StatusBanner>
      )}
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
              Получить актуальную версию
            </button>
            {serverRevision && (
              <button
                type="button"
                className="btn"
                onClick={replaceDraftWithServer}
              >
                Заменить форму серверной версией
              </button>
            )}
          </ActionRow>
        </StatusBanner>
      )}
      {serverRevision && form && (
        <details open>
          <summary>
            Новая версия на сервере #{serverRevision.number} — сравнение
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
                  сервер: {heroFieldValue(serverRevision.payload, path)}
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
                  ваш черновик: {heroFieldValue(form, path)}
                </label>
              </div>
            </div>
          ))}
          <button type="button" className="btn btn-primary" onClick={resolveConflict}>
            Применить выбор
          </button>
        </details>
      )}
      {form && (
        <form onSubmit={save}>
          <Field
            label="Надзаголовок"
            value={form.hero.eyebrow}
            onChange={(v) => setText('eyebrow', v)}
          />
          <Field
            label="Заголовок — строка 1"
            value={form.hero.title_line_1}
            onChange={(v) => setText('title_line_1', v)}
          />
          <Field
            label="Заголовок — строка 2"
            value={form.hero.title_line_2}
            onChange={(v) => setText('title_line_2', v)}
          />
          <Field
            label="Лид"
            value={form.hero.lead}
            onChange={(v) => setText('lead', v)}
            multiline
          />
          <Field
            label="Дополнительный текст"
            value={form.hero.supporting_line}
            onChange={(v) => setText('supporting_line', v)}
            multiline
          />
          <Field
            label="Кнопка (основная)"
            value={form.hero.primary_cta_label}
            onChange={(v) => setText('primary_cta_label', v)}
          />
          <Field
            label="Кнопка (вторичная)"
            value={form.hero.secondary_cta_label}
            onChange={(v) => setText('secondary_cta_label', v)}
          />
          {form.hero.benefits.map((benefit) => (
            <Field
              key={benefit.key}
              label={`Преимущество: ${benefit.key}`}
              value={benefit.text}
              onChange={(v) => setText(`benefits.${benefit.key}`, v)}
            />
          ))}
          <MediaPicker
            label="Изображение слева"
            value={form.hero.media?.left || null}
            onChange={(value) => setMedia('left', value)}
          />
          <MediaPicker
            label="Изображение справа"
            value={form.hero.media?.right || null}
            onChange={(value) => setMedia('right', value)}
          />
          <ActionRow>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={state === 'saving' || state === 'conflict' || previewBusy}
            >
              {state === 'conflict'
                ? 'Сначала разрешите конфликт'
                : 'Сохранить черновик'}
            </button>
            <button
              type="button"
              className="btn"
              disabled={
                state === 'saving' ||
                state === 'conflict' ||
                previewBusy ||
                !form.hero.media?.left ||
                !form.hero.media.right
              }
              onClick={() => void openPreview()}
            >
              {previewBusy ? 'Предпросмотр…' : 'Предпросмотр'}
            </button>
          </ActionRow>
        </form>
      )}
      <p className="sites-meta">
        Предпросмотр открывает сохранённый черновик на worldcashbox.ru на
        10 минут. Публикация на сайт — отдельно.
      </p>
    </Panel>
  )
}
