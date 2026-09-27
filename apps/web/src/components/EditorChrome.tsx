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
import { siteAppPath } from '@/lib/site'
import {
  publishConfirmMessage,
  publishStream,
  type PublishStream,
} from '@/lib/publish'

export type EditorChromeState = {
  stream: PublishStream
  dirty: boolean
  saved: boolean
  busy: boolean
  onSave: () => Promise<boolean>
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
  const [error, setError] = useState('')

  const state = chrome?.state
  if (!state) return null

  async function onPublish() {
    if (!state || publishing) return
    if (!window.confirm(publishConfirmMessage(state.stream))) return
    setPublishing(true)
    setError('')
    try {
      if (state.dirty) {
        const ok = await state.onSave()
        if (!ok) {
          setError('Сначала сохраните черновик.')
          return
        }
      }
      await publishStream(siteKey, state.stream)
    } catch (err) {
      const message =
        err instanceof Error ? err.message : 'Не удалось опубликовать'
      setError(message)
    } finally {
      setPublishing(false)
    }
  }

  const status =
    state.dirty
      ? 'Есть несохранённые изменения'
      : state.saved
        ? 'Черновик сохранён'
        : null

  return (
    <div className="sites-chrome-bar">
      {status ? <span className="sites-chrome-bar__status">{status}</span> : null}
      {error ? (
        <span className="sites-chrome-bar__error" role="alert">
          {error}
        </span>
      ) : null}
      <div className="sites-chrome-bar__actions">
        <button
          type="button"
          className="btn btn-primary"
          disabled={state.busy || publishing || !state.dirty}
          onClick={() => void state.onSave()}
        >
          {state.busy ? 'Сохранение…' : 'Сохранить черновик'}
        </button>
        <button
          type="button"
          className="btn"
          disabled={state.busy || publishing}
          onClick={() => void onPublish()}
        >
          {publishing ? 'Публикация…' : 'Опубликовать'}
        </button>
        <Link className="sites-chrome-bar__link" href={siteAppPath(siteKey, '/publish')}>
          Подробнее
        </Link>
      </div>
    </div>
  )
}
