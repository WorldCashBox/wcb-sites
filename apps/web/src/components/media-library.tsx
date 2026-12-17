'use client'

import { ChangeEvent, useEffect, useState } from 'react'
import { ApiError, apiFetch } from '@/lib/api'
import { useActiveSite } from '@/components/ActiveSite'
import { siteApiPath } from '@/lib/site'
import { ActionRow, Panel, StatusBanner } from '@/components/ui'

type Variant = {
  name: string
  width: number
  height: number
  url: string
}

type Version = {
  id: string
  variants: Variant[]
}

type Asset = {
  id: string
  title: string
  versions: Version[]
}

type UploadIntent = {
  session_id: string
  asset_id: string
  upload_url: string
  upload_headers: Record<string, string>
}

async function sha256(file: File): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
  return Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, '0'))
    .join('')
}

export function MediaLibrary() {
  const { siteKey } = useActiveSite()
  const [assets, setAssets] = useState<Asset[]>([])
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [tone, setTone] = useState<'info' | 'success' | 'error'>('info')
  const [filter, setFilter] = useState('')

  async function load() {
    const loaded = await apiFetch<Asset[]>(siteApiPath(siteKey, '/media'))
    setAssets(loaded)
  }

  useEffect(() => {
    void load().catch((error: Error & { body?: ApiError }) => {
      setTone('error')
      setMessage(error.body?.error?.message || error.message || 'Ошибка загрузки')
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [siteKey])

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file || busy) return
    setBusy(true)
    setTone('info')
    setMessage('Загрузка и подготовка вариантов…')
    try {
      const intent = await apiFetch<UploadIntent>(
        siteApiPath(siteKey, '/media/uploads'),
        {
          method: 'POST',
          body: JSON.stringify({
            filename: file.name,
            media_type: file.type,
            byte_size: file.size,
            sha256: await sha256(file),
            title: file.name,
          }),
        },
      )
      const uploaded = await fetch(intent.upload_url, {
        method: 'PUT',
        headers: intent.upload_headers,
        body: file,
      })
      if (!uploaded.ok) {
        throw new Error(`Хранилище вернуло HTTP ${uploaded.status}`)
      }
      await apiFetch(
        siteApiPath(siteKey, `/media/uploads/${intent.session_id}/complete`),
        { method: 'POST' },
      )
      await load()
      setTone('success')
      setMessage('Изображение загружено. Выберите его в редакторе товара или акции.')
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      setTone('error')
      setMessage(err.body?.error?.message || err.message || 'Ошибка загрузки')
    } finally {
      setBusy(false)
    }
  }

  const filtered = assets.filter((asset) => {
    const q = filter.trim().toLowerCase()
    if (!q) return true
    return asset.title.toLowerCase().includes(q) || asset.id.includes(q)
  })

  return (
    <Panel
      title="Библиотека изображений"
      lead="Загруженные файлы доступны в формах товаров, акций и главной."
      headingId="media-library-heading"
    >
      {message ? <StatusBanner tone={tone}>{message}</StatusBanner> : null}
      <div className="sites-toolbar">
        <input
          className="input"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
          placeholder="Поиск по названию"
        />
        <label className="btn">
          {busy ? 'Загрузка…' : 'Загрузить'}
          <input
            type="file"
            accept="image/jpeg,image/png,image/webp,image/gif"
            disabled={busy}
            onChange={(event) => void upload(event)}
            style={{ display: 'none' }}
          />
        </label>
      </div>

      {filtered.length === 0 ? (
        <StatusBanner tone="info">Пока нет изображений.</StatusBanner>
      ) : (
        <ul className="sites-media-grid">
          {filtered.map((asset) => {
            const version = asset.versions[asset.versions.length - 1]
            const preview =
              version?.variants.find((v) => v.name === 'sm') ||
              version?.variants[0]
            return (
              <li key={asset.id} className="sites-media-card">
                {preview ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={preview.url}
                    alt={asset.title}
                    className="sites-media-card__img"
                  />
                ) : (
                  <div className="sites-media-card__placeholder">Нет превью</div>
                )}
                <div className="sites-media-card__body">
                  <strong>{asset.title}</strong>
                  <div className="sites-meta">
                    {version?.variants.length || 0} вариантов
                  </div>
                  {preview && (
                    <ActionRow>
                      <button
                        type="button"
                        className="btn"
                        onClick={() => {
                          void navigator.clipboard.writeText(preview.url)
                          setTone('success')
                          setMessage('URL скопирован')
                        }}
                      >
                        Копировать URL
                      </button>
                    </ActionRow>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </Panel>
  )
}
