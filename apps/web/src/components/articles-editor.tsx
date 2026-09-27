'use client'

import { FormEvent, useEffect, useMemo, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { ApiError, apiFetch } from '@/lib/api'
import { useActiveSite } from '@/components/ActiveSite'
import { siteApiPath, siteAppPath } from '@/lib/site'
import {
  ActionRow,
  Field,
  Panel,
  SelectField,
  StatusBanner,
} from '@/components/ui'
import { useEditorChrome } from '@/components/EditorChrome'
import { createArticlePreview } from '@/lib/preview'

type ArticleSection =
  | { type: 'p'; content: string }
  | { type: 'h2'; content: string }
  | { type: 'h3'; content: string }
  | { type: 'ul'; content: string[] }
  | { type: 'image'; src: string; alt: string; caption?: string }

type FaqItem = { question: string; answer: string }

type ArticlePayload = {
  slug: string
  title: string
  description: string
  publishedAt: string
  updatedAt: string
  keywords: string[]
  coverImage?: string
  coverImageFocusX?: number
  coverImageFocusY?: number
  sections: ArticleSection[]
  faq?: FaqItem[]
}

type Revision = { id: string; number: number; payload: ArticlePayload }
type Entry = {
  id: string
  entry_key: string
  current_revision: Revision | null
}

type UpsertOut = {
  status: string
  slug: string
  revision_id: string
  revision_number: number
}

type MediaAsset = {
  id: string
  title: string
  versions: Array<{
    id: string
    variants: Array<{ name: string; width: number; height: number; url: string }>
  }>
}

const SECTION_TYPES: Array<{ value: ArticleSection['type']; label: string }> = [
  { value: 'p', label: 'Абзац' },
  { value: 'h2', label: 'Заголовок H2' },
  { value: 'h3', label: 'Заголовок H3' },
  { value: 'ul', label: 'Список' },
  { value: 'image', label: 'Изображение' },
]

const HUB_URL = (
  process.env.NEXT_PUBLIC_HUB_URL || 'https://hub.worldcashbox.ru'
).replace(/\/$/, '')

function hubPostUrl(slug: string): string {
  return `${HUB_URL}/posts?slug=${encodeURIComponent(slug)}`
}

function todayIso(): string {
  return new Date().toISOString().slice(0, 10)
}

function emptyArticle(): ArticlePayload {
  const day = todayIso()
  return {
    slug: '',
    title: '',
    description: '',
    publishedAt: day,
    updatedAt: day,
    keywords: [],
    sections: [{ type: 'p', content: '' }],
    faq: [],
  }
}

function normalizeLoaded(payload: ArticlePayload): ArticlePayload {
  return {
    ...structuredClone(payload),
    keywords: payload.keywords || [],
    sections: payload.sections?.length
      ? structuredClone(payload.sections)
      : [{ type: 'p', content: '' }],
    faq: payload.faq ? structuredClone(payload.faq) : [],
  }
}

function emptySection(type: ArticleSection['type']): ArticleSection {
  if (type === 'ul') return { type: 'ul', content: [''] }
  if (type === 'image') return { type: 'image', src: '', alt: '' }
  return { type, content: '' }
}

function toSavePayload(form: ArticlePayload): ArticlePayload {
  const article: ArticlePayload = {
    slug: form.slug.trim(),
    title: form.title.trim(),
    description: form.description.trim(),
    publishedAt: form.publishedAt.trim(),
    updatedAt: form.updatedAt.trim() || todayIso(),
    keywords: form.keywords.map((item) => item.trim()).filter(Boolean),
    sections: form.sections.map((section) => {
      if (section.type === 'ul') {
        return {
          type: 'ul' as const,
          content: section.content.map((line) => line.trim()).filter(Boolean),
        }
      }
      if (section.type === 'image') {
        const image: ArticleSection = {
          type: 'image',
          src: section.src.trim(),
          alt: section.alt.trim(),
        }
        if (section.caption?.trim()) {
          return { ...image, caption: section.caption.trim() }
        }
        return image
      }
      return {
        type: section.type,
        content: section.content.trim(),
      }
    }),
  }
  if (form.coverImage?.trim()) {
    article.coverImage = form.coverImage.trim()
  }
  if (
    typeof form.coverImageFocusX === 'number' &&
    !Number.isNaN(form.coverImageFocusX)
  ) {
    article.coverImageFocusX = form.coverImageFocusX
  }
  if (
    typeof form.coverImageFocusY === 'number' &&
    !Number.isNaN(form.coverImageFocusY)
  ) {
    article.coverImageFocusY = form.coverImageFocusY
  }
  const faq = (form.faq || [])
    .map((item) => ({
      question: item.question.trim(),
      answer: item.answer.trim(),
    }))
    .filter((item) => item.question && item.answer)
  if (faq.length > 0) article.faq = faq
  return article
}

function formatFieldErrors(
  fields: Array<{ path?: string; message?: string }> | undefined,
): string {
  if (!fields?.length) return ''
  return fields
    .map((item) => item.message || item.path || 'ошибка поля')
    .join('; ')
}

function MediaUrlField({
  label,
  value,
  onChange,
}: {
  label: string
  value: string
  onChange: (url: string) => void
}) {
  const { siteKey } = useActiveSite()
  const [assets, setAssets] = useState<MediaAsset[]>([])

  useEffect(() => {
    void apiFetch<MediaAsset[]>(siteApiPath(siteKey, '/media'))
      .then(setAssets)
      .catch(() => setAssets([]))
  }, [siteKey])

  const options = useMemo(() => {
    const rows: Array<{ value: string; label: string }> = []
    for (const asset of assets) {
      for (const version of asset.versions) {
        for (const variant of version.variants) {
          rows.push({
            value: variant.url,
            label: `${asset.title} · ${variant.name} · ${variant.width}×${variant.height}`,
          })
        }
      }
    }
    return rows
  }, [assets])

  const selected = options.some((item) => item.value === value) ? value : ''

  return (
    <div className="sites-stack" style={{ gap: 8 }}>
      <SelectField
        label={`${label} из медиатеки`}
        value={selected}
        onChange={onChange}
        options={options}
        placeholder="Не выбрано"
      />
      <Field
        label={`${label} (URL https:// или /…)`}
        value={value}
        onChange={onChange}
      />
    </div>
  )
}

export function ArticlesEditor() {
  const { siteKey } = useActiveSite()
  const router = useRouter()
  const searchParams = useSearchParams()
  const selectedParam = searchParams.get('slug')
  const { register, unregister } = useEditorChrome()

  const [entries, setEntries] = useState<Entry[]>([])
  const [entry, setEntry] = useState<Entry | null>(null)
  const [form, setForm] = useState<ArticlePayload>(emptyArticle())
  const [baseline, setBaseline] = useState<ArticlePayload>(emptyArticle())
  const [filter, setFilter] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [tone, setTone] = useState<'info' | 'success' | 'warning' | 'error'>(
    'info',
  )
  const [savedFlash, setSavedFlash] = useState(false)
  const [previewBusy, setPreviewBusy] = useState(false)
  const [fieldErrors, setFieldErrors] = useState<
    Array<{ path: string; message: string }>
  >([])

  const dirty = JSON.stringify(form) !== JSON.stringify(baseline)
  const slugLocked = entry !== null

  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase()
    return entries.filter((item) => {
      const payload = item.current_revision?.payload
      if (!payload) return false
      if (!q) return true
      return (
        payload.slug?.toLowerCase().includes(q) ||
        payload.title?.toLowerCase().includes(q) ||
        item.entry_key.toLowerCase().includes(q)
      )
    })
  }, [entries, filter])

  function selectInUrl(slug: string | null) {
    const params = new URLSearchParams(searchParams.toString())
    if (slug) params.set('slug', slug)
    else params.delete('slug')
    const qs = params.toString()
    const base = siteAppPath(siteKey, '/blog/articles')
    router.replace(qs ? `${base}?${qs}` : base)
  }

  async function load(selectSlug?: string) {
    const loaded = await apiFetch<Entry[]>(siteApiPath(siteKey, '/articles'))
    setEntries(loaded)
    const want = selectSlug || selectedParam || undefined
    if (want) {
      const selected = loaded.find(
        (item) => item.current_revision?.payload.slug === want,
      )
      if (selected?.current_revision) {
        const payload = normalizeLoaded(selected.current_revision.payload)
        setEntry(selected)
        setForm(payload)
        setBaseline(structuredClone(payload))
        return
      }
    }
    if (!want && loaded[0]?.current_revision) {
      const payload = normalizeLoaded(loaded[0].current_revision.payload)
      setEntry(loaded[0])
      setForm(payload)
      setBaseline(structuredClone(payload))
    }
  }

  useEffect(() => {
    void load().catch((error: Error & { body?: ApiError }) => {
      setTone('error')
      setMessage(error.body?.error?.message || error.message)
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [siteKey])

  useEffect(() => {
    if (!selectedParam || entries.length === 0) return
    const selected = entries.find(
      (item) => item.current_revision?.payload.slug === selectedParam,
    )
    if (selected?.current_revision && selected.id !== entry?.id) {
      const payload = normalizeLoaded(selected.current_revision.payload)
      setEntry(selected)
      setForm(payload)
      setBaseline(structuredClone(payload))
      setMessage('')
      setSavedFlash(false)
      setFieldErrors([])
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedParam, entries])

  async function saveDraft() {
    if (busy) return false
    if (!form.slug.trim()) {
      setTone('error')
      setMessage('Укажите slug перед первым сохранением.')
      return false
    }
    setBusy(true)
    setMessage('')
    setFieldErrors([])
    try {
      const article = toSavePayload({
        ...form,
        updatedAt: todayIso(),
      })
      const result = await apiFetch<UpsertOut>(
        siteApiPath(siteKey, '/articles/upsert'),
        {
          method: 'POST',
          body: JSON.stringify({ article }),
        },
      )
      await load(result.slug)
      selectInUrl(result.slug)
      setTone('success')
      setSavedFlash(true)
      setMessage(
        `Статья сохранена (${result.status}, черновик #${result.revision_number}). Опубликуйте блог — публичный сайт сменится после pin.`,
      )
      return true
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      const fields = err.body?.error?.details?.fields
      if (fields?.length) {
        setFieldErrors(fields)
        setTone('error')
        setMessage(err.body?.error?.message || formatFieldErrors(fields))
      } else {
        setTone('error')
        setMessage(err.body?.error?.message || err.message)
      }
      return false
    } finally {
      setBusy(false)
    }
  }

  async function openPreview() {
    if (previewBusy || busy) return
    if (!form.slug.trim()) {
      setTone('error')
      setMessage('Сначала укажите slug и сохраните черновик.')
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
      const latest = await apiFetch<Entry>(
        siteApiPath(siteKey, `/articles/${encodeURIComponent(form.slug)}`),
      )
      revisionId = latest.current_revision?.id || revisionId
      if (!revisionId) {
        throw new Error('Сначала сохраните черновик статьи.')
      }
      const preview = await createArticlePreview(
        siteKey,
        form.slug,
        revisionId,
      )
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
      setMessage(
        err.body?.error?.message || err.message || 'Ошибка предпросмотра',
      )
    } finally {
      setPreviewBusy(false)
    }
  }

  useEffect(() => {
    register({
      stream: 'blog',
      dirty,
      saved: savedFlash && !dirty,
      busy: busy || previewBusy,
      onSave: () => saveDraft(),
      onPreview: () => openPreview(),
    })
    return () => unregister()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dirty, savedFlash, busy, previewBusy, form, entry, siteKey])

  function select(item: Entry) {
    if (!item.current_revision) return
    const payload = normalizeLoaded(item.current_revision.payload)
    setEntry(item)
    setForm(payload)
    setBaseline(structuredClone(payload))
    selectInUrl(payload.slug)
    setMessage('')
    setSavedFlash(false)
    setFieldErrors([])
  }

  function createDraft() {
    setEntry(null)
    const empty = emptyArticle()
    setForm(empty)
    setBaseline(structuredClone(empty))
    selectInUrl(null)
    setMessage('Новая статья. Slug фиксируется после первого сохранения.')
    setTone('info')
    setSavedFlash(false)
    setFieldErrors([])
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    await saveDraft()
  }

  async function archive() {
    if (!entry?.current_revision || busy) return
    if (!window.confirm(`Архивировать статью «${form.title || form.slug}»?`)) {
      return
    }
    setBusy(true)
    try {
      await apiFetch(
        siteApiPath(siteKey, `/articles/${form.slug}/archive`),
        {
          method: 'POST',
          body: JSON.stringify({
            expected_revision_id: entry.current_revision.id,
          }),
        },
      )
      setEntry(null)
      const empty = emptyArticle()
      setForm(empty)
      setBaseline(structuredClone(empty))
      selectInUrl(null)
      await load()
      setTone('success')
      setMessage('Статья архивирована.')
      setSavedFlash(false)
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      setTone('error')
      setMessage(err.body?.error?.message || err.message)
    } finally {
      setBusy(false)
    }
  }

  function updateSection(index: number, next: ArticleSection) {
    setForm((current) => ({
      ...current,
      sections: current.sections.map((section, i) =>
        i === index ? next : section,
      ),
    }))
  }

  function moveSection(index: number, delta: number) {
    setForm((current) => {
      const target = index + delta
      if (target < 0 || target >= current.sections.length) return current
      const sections = [...current.sections]
      const [item] = sections.splice(index, 1)
      sections.splice(target, 0, item)
      return { ...current, sections }
    })
  }

  return (
    <Panel
      title="Статьи"
      lead={`Всего: ${entries.length}. Сохранение — черновик; на сайт — через «Опубликовать» (blog pin).`}
      headingId="articles-heading"
    >
      <StatusBanner tone="info">
        Редакторский канон — Content Hub. Здесь правки для доставки на сайт;
        изменить оригинал удобнее в Hub.
      </StatusBanner>
      {previewBusy ? (
        <StatusBanner tone="info">Открываем предпросмотр…</StatusBanner>
      ) : null}
      {message ? <StatusBanner tone={tone}>{message}</StatusBanner> : null}
      {fieldErrors.length > 0 ? (
        <StatusBanner tone="error">
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {fieldErrors.map((item) => (
              <li key={`${item.path}-${item.message}`}>
                {item.path ? `${item.path}: ` : ''}
                {item.message}
              </li>
            ))}
          </ul>
        </StatusBanner>
      ) : null}
      <div className="sites-toolbar">
        <input
          className="input"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
          placeholder="Поиск по названию или slug"
        />
        <button type="button" className="btn" onClick={createDraft}>
          Новая статья
        </button>
      </div>
      <div className="sites-split">
        <div className="sites-picker">
          {filtered.map((item) => {
            const payload = item.current_revision?.payload
            return (
              <button
                key={item.id}
                type="button"
                className={`sites-picker__item${entry?.id === item.id ? ' is-active' : ''}`}
                onClick={() => select(item)}
              >
                <strong>{payload?.title || 'Без названия'}</strong>
                <div className="sites-picker__meta">
                  {payload?.slug || item.entry_key}
                </div>
              </button>
            )
          })}
        </div>
        <form onSubmit={save}>
          <Field
            label="Заголовок"
            value={form.title}
            onChange={(value) =>
              setForm((current) => ({ ...current, title: value }))
            }
          />
          <Field
            label="Описание"
            value={form.description}
            onChange={(value) =>
              setForm((current) => ({ ...current, description: value }))
            }
            multiline
          />
          {slugLocked ? (
            <details className="sites-support">
              <summary>Для поддержки</summary>
              <Field label="Slug" value={form.slug} onChange={() => {}} disabled />
            </details>
          ) : (
            <Field
              label="Slug (латиница-kebab)"
              value={form.slug}
              onChange={(value) =>
                setForm((current) => ({
                  ...current,
                  slug: value
                    .toLowerCase()
                    .replace(/[^a-z0-9-]+/g, '-')
                    .replace(/-+/g, '-')
                    .replace(/^-|-$/g, ''),
                }))
              }
            />
          )}
          <div className="sites-toolbar">
            <Field
              label="Дата публикации"
              value={form.publishedAt}
              onChange={(value) =>
                setForm((current) => ({ ...current, publishedAt: value }))
              }
            />
            <Field
              label="Дата обновления"
              value={form.updatedAt}
              onChange={(value) =>
                setForm((current) => ({ ...current, updatedAt: value }))
              }
            />
          </div>
          <Field
            label="Ключевые слова (по строке)"
            value={(form.keywords || []).join('\n')}
            onChange={(value) =>
              setForm((current) => ({
                ...current,
                keywords: value
                  .split('\n')
                  .map((line) => line.trim())
                  .filter(Boolean),
              }))
            }
            multiline
          />
          <MediaUrlField
            label="Обложка"
            value={form.coverImage || ''}
            onChange={(url) =>
              setForm((current) => ({
                ...current,
                coverImage: url || undefined,
              }))
            }
          />
          <div className="sites-toolbar">
            <Field
              label="Focus X (0–100)"
              value={
                typeof form.coverImageFocusX === 'number'
                  ? String(form.coverImageFocusX)
                  : ''
              }
              onChange={(value) =>
                setForm((current) => ({
                  ...current,
                  coverImageFocusX:
                    value.trim() === '' ? undefined : Number(value),
                }))
              }
            />
            <Field
              label="Focus Y (0–100)"
              value={
                typeof form.coverImageFocusY === 'number'
                  ? String(form.coverImageFocusY)
                  : ''
              }
              onChange={(value) =>
                setForm((current) => ({
                  ...current,
                  coverImageFocusY:
                    value.trim() === '' ? undefined : Number(value),
                }))
              }
            />
          </div>

          <fieldset className="sites-fieldset">
            <legend>Секции</legend>
            {form.sections.map((section, index) => (
              <div
                key={`section-${index}`}
                className="sites-stack"
                style={{
                  gap: 8,
                  marginBottom: 16,
                  paddingBottom: 12,
                  borderBottom: '1px solid var(--border, #ddd)',
                }}
              >
                <div className="sites-toolbar">
                  <SelectField
                    label={`Блок ${index + 1}`}
                    value={section.type}
                    onChange={(value) =>
                      updateSection(
                        index,
                        emptySection(value as ArticleSection['type']),
                      )
                    }
                    options={SECTION_TYPES}
                  />
                  <ActionRow>
                    <button
                      type="button"
                      className="btn"
                      disabled={index === 0}
                      onClick={() => moveSection(index, -1)}
                    >
                      ↑
                    </button>
                    <button
                      type="button"
                      className="btn"
                      disabled={index === form.sections.length - 1}
                      onClick={() => moveSection(index, 1)}
                    >
                      ↓
                    </button>
                    <button
                      type="button"
                      className="btn"
                      disabled={form.sections.length <= 1}
                      onClick={() =>
                        setForm((current) => ({
                          ...current,
                          sections: current.sections.filter(
                            (_, i) => i !== index,
                          ),
                        }))
                      }
                    >
                      Удалить
                    </button>
                  </ActionRow>
                </div>
                {section.type === 'ul' ? (
                  <Field
                    label="Пункты списка (по строке)"
                    value={section.content.join('\n')}
                    onChange={(value) =>
                      updateSection(index, {
                        type: 'ul',
                        content: value.split('\n'),
                      })
                    }
                    multiline
                  />
                ) : null}
                {section.type === 'image' ? (
                  <>
                    <MediaUrlField
                      label="Картинка"
                      value={section.src}
                      onChange={(src) =>
                        updateSection(index, { ...section, src })
                      }
                    />
                    <Field
                      label="Alt"
                      value={section.alt}
                      onChange={(alt) =>
                        updateSection(index, { ...section, alt })
                      }
                    />
                    <Field
                      label="Подпись"
                      value={section.caption || ''}
                      onChange={(caption) =>
                        updateSection(index, {
                          ...section,
                          caption: caption || undefined,
                        })
                      }
                    />
                  </>
                ) : null}
                {section.type === 'p' ||
                section.type === 'h2' ||
                section.type === 'h3' ? (
                  <Field
                    label="Текст"
                    value={section.content}
                    onChange={(content) =>
                      updateSection(index, { ...section, content })
                    }
                    multiline={section.type === 'p'}
                  />
                ) : null}
              </div>
            ))}
            <ActionRow>
              <button
                type="button"
                className="btn"
                onClick={() =>
                  setForm((current) => ({
                    ...current,
                    sections: [...current.sections, emptySection('p')],
                  }))
                }
              >
                Добавить секцию
              </button>
            </ActionRow>
          </fieldset>

          <fieldset className="sites-fieldset">
            <legend>FAQ</legend>
            {(form.faq || []).map((item, index) => (
              <div
                key={`faq-${index}`}
                className="sites-stack"
                style={{ gap: 8, marginBottom: 12 }}
              >
                <Field
                  label={`Вопрос ${index + 1}`}
                  value={item.question}
                  onChange={(question) =>
                    setForm((current) => ({
                      ...current,
                      faq: (current.faq || []).map((row, i) =>
                        i === index ? { ...row, question } : row,
                      ),
                    }))
                  }
                />
                <Field
                  label="Ответ"
                  value={item.answer}
                  onChange={(answer) =>
                    setForm((current) => ({
                      ...current,
                      faq: (current.faq || []).map((row, i) =>
                        i === index ? { ...row, answer } : row,
                      ),
                    }))
                  }
                  multiline
                />
                <button
                  type="button"
                  className="btn"
                  onClick={() =>
                    setForm((current) => ({
                      ...current,
                      faq: (current.faq || []).filter((_, i) => i !== index),
                    }))
                  }
                >
                  Удалить FAQ
                </button>
              </div>
            ))}
            <ActionRow>
              <button
                type="button"
                className="btn"
                onClick={() =>
                  setForm((current) => ({
                    ...current,
                    faq: [
                      ...(current.faq || []),
                      { question: '', answer: '' },
                    ],
                  }))
                }
              >
                Добавить FAQ
              </button>
            </ActionRow>
          </fieldset>

          <ActionRow>
            <button type="submit" className="btn btn-primary" disabled={busy || previewBusy}>
              Сохранить черновик
            </button>
            <button
              type="button"
              className="btn"
              disabled={busy || previewBusy || !form.slug.trim()}
              onClick={() => void openPreview()}
            >
              {previewBusy ? 'Предпросмотр…' : 'Предпросмотр'}
            </button>
            {entry && form.slug ? (
              <a
                className="btn"
                href={hubPostUrl(form.slug)}
                target="_blank"
                rel="noreferrer"
              >
                Открыть в Hub
              </a>
            ) : null}
            {entry ? (
              <button
                type="button"
                className="btn btn-danger"
                disabled={busy || previewBusy}
                onClick={() => void archive()}
              >
                В архив
              </button>
            ) : null}
          </ActionRow>
        </form>
      </div>
    </Panel>
  )
}
