'use client'

import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import Link from 'next/link'
import { useActiveSite } from '@/components/ActiveSite'
import type { ApiError } from '@/lib/api'
import {
  publishFailureMessage,
  publishSuccessMessage,
} from '@/lib/releases'
import { siteAppPath } from '@/lib/site'
import {
  publishAndWait,
  publishConfirmMessage,
  type PublishStream,
} from '@/lib/publish'

export type EditorChromeState = {
  stream: PublishStream
  dirty: boolean
  saved: boolean
  busy: boolean
  autoSave?: boolean
  publishPlacement?: 'global' | 'inline'
  onSave: () => Promise<boolean>
  onPreview?: () => Promise<void>
}

type EditorChromeValue = {
  register: (state: EditorChromeState) => void
  unregister: () => void
  state: EditorChromeState | null
}

const EditorChromeContext = createContext<EditorChromeValue | null>(null)

export function EditorChromeProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<EditorChromeState | null>(null)

  const register = useCallback((next: EditorChromeState) => {
    setState(next)
  }, [])

  const unregister = useCallback(() => {
    setState(null)
  }, [])

  const value = useMemo(
    () => ({ register, unregister, state }),
    [register, unregister, state],
  )

  return (
    <EditorChromeContext.Provider value={value}>
      {children}
    </EditorChromeContext.Provider>
  )
}

export function useEditorChrome(): EditorChromeValue {
  const value = useContext(EditorChromeContext)
  if (!value) {
    throw new Error('useEditorChrome must be used within EditorChromeProvider')
  }
  return value
}

export function useOptionalEditorChrome(): EditorChromeValue | null {
  return useContext(EditorChromeContext)
}

export function EditorChromeBar() {
  const chrome = useOptionalEditorChrome()
  const { siteKey } = useActiveSite()
  const [publishing, setPublishing] = useState(false)
  const [previewing, setPreviewing] = useState(false)
  const [error, setError] = useState<ReactNode>('')
  const [notice, setNotice] = useState('')

  const state = chrome?.state
  if (!state || state.publishPlacement === 'inline') return null

  async function onPublish() {
    if (!state || publishing || previewing) return
    if (!window.confirm(publishConfirmMessage(state.stream))) return
    setPublishing(true)
    setError('')
    setNotice('')
    try {
      if (state.dirty) {
        const ok = await state.onSave()
        if (!ok) {
          setError(
            'Не удалось сохранить черновик. Исправьте ошибку в форме и опубликуйте снова.',
          )
          return
        }
      }
      const release = await publishAndWait(siteKey, state.stream)
      if (release.status === 'succeeded') {
        setNotice(publishSuccessMessage(release))
      } else {
        setError(publishFailureMessage(release))
      }
    } catch (err) {
      setError(formatPublishError(err, siteKey))
    } finally {
      setPublishing(false)
    }
  }

  async function onPreview() {
    if (!state?.onPreview || publishing || previewing) return
    setPreviewing(true)
    setError('')
    setNotice('')
    try {
      await state.onPreview()
    } catch (err) {
      const message =
        err instanceof Error ? err.message : 'Не удалось открыть предпросмотр'
      setError(message)
    } finally {
      setPreviewing(false)
    }
  }

  const status = publishing
    ? publishingLabel(state.stream)
    : notice && !state.dirty
      ? notice
      : state.autoSave
        ? state.busy
          ? 'Сохранение изменений…'
          : state.dirty
            ? 'Изменения сохраняются автоматически'
            : state.saved
              ? 'Изменения сохранены'
              : null
        : state.dirty
          ? 'Есть несохранённые изменения'
          : state.saved
            ? 'Черновик сохранён'
            : null
  const actionsBusy = state.busy || publishing || previewing

  return (
    <div className="sites-chrome-bar">
      {status ? (
        <span
          className={`sites-chrome-bar__status${notice && !publishing ? ' is-success' : ''}`}
          role="status"
        >
          {status}
        </span>
      ) : null}
      {error ? (
        <span className="sites-chrome-bar__error" role="alert">
          {error}
        </span>
      ) : null}
      <div className="sites-chrome-bar__actions">
        {!state.autoSave ? (
          <button
            type="button"
            className="btn btn-primary"
            disabled={actionsBusy || !state.dirty}
            onClick={() => void state.onSave()}
          >
            {state.busy ? 'Сохранение…' : 'Сохранить черновик'}
          </button>
        ) : null}
        {state.onPreview ? (
          <button
            type="button"
            className="btn"
            disabled={actionsBusy}
            onClick={() => void onPreview()}
          >
            {previewing ? 'Предпросмотр…' : 'Предпросмотр'}
          </button>
        ) : null}
        <button
          type="button"
          className="btn"
          disabled={actionsBusy}
          onClick={() => void onPublish()}
        >
          {publishing ? 'Публикация…' : 'Опубликовать'}
        </button>
        <Link className="sites-chrome-bar__link" href={siteAppPath(siteKey, state.stream === 'catalog' ? '/products/releases' : '/publish')}>
          Подробнее
        </Link>
      </div>
    </div>
  )
}

function publishingLabel(stream: PublishStream): string {
  if (stream === 'catalog') return 'Публикуем каталог…'
  if (stream === 'blog') return 'Публикуем блог…'
  return 'Публикуем главную и акции…'
}

function formatPublishError(error: unknown, siteKey: string) {
  const err = error as Error & { status?: number; body?: ApiError }
  const apiError = err.body?.error
  if (err.status === 403) {
    return 'Недостаточно прав для публикации.'
  }
  if (apiError?.code === 'revision_schema_mismatch') {
    return 'Черновик больше не проходит проверку. Откройте главную и акции, сохраните их заново и повторите публикацию.'
  }
  if (apiError?.code === 'media_reference_not_ready') {
    return 'Не удалось опубликовать: у главной или акции нет готового изображения.'
  }
  if (apiError?.code === 'deployment_conflict') {
    return 'Пока шла публикация, на сайте уже появилась другая версия. Обновите страницу и повторите.'
  }
  if (apiError?.code === 'schema_validation_failed') {
    return 'Не удалось опубликовать: черновик не проходит проверку.'
  }
  if (apiError?.code === 'catalog_taxonomy_mismatch') {
    const details = apiError.details
    const products = details?.products || []
    const count = details?.count
    const productsPath = siteAppPath(siteKey, '/products')
    return (
      <>
        Не удалось опубликовать каталог. Часть товаров привязана к категориям
        или подкатегориям, которых нет в текущем дереве.
        {typeof count === 'number' ? ` Затронуто товаров: ${count}.` : ''}{' '}
        Назначьте этим товарам существующие категории и, если нужно,
        подкатегории. Ненужные товары можно отправить в архив. Затем повторите
        публикацию. Черновик сохранён. На сайте изменений пока нет.{' '}
        {products.length > 0 ? (
          <>
            Открыть:{' '}
            {products.slice(0, 5).map((product, index) => (
              <span key={product.product_id}>
                {index > 0 ? ', ' : ''}
                <Link
                  href={`${productsPath}?id=${encodeURIComponent(product.product_id)}`}
                >
                  {product.product_name || product.product_id}
                </Link>
              </span>
            ))}
            {products.length > 5 ? (
              <>
                {' … '}
                <Link href={productsPath}>все товары</Link>
              </>
            ) : null}
          </>
        ) : (
          <Link href={productsPath}>Открыть список товаров</Link>
        )}
      </>
    )
  }
  return apiError?.message || err.message || 'Не удалось опубликовать'
}
