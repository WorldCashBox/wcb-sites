'use client'

import { ChangeEvent, useEffect, useState } from 'react'
import Link from 'next/link'
import { ApiError, apiFetch } from '@/lib/api'
import { useActiveSite } from '@/components/ActiveSite'
import { siteApiPath, siteAppPath } from '@/lib/site'
import { catalogPhotos, storefrontUrl, type PhotoProduct } from '@/lib/storefront'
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

function ProductPhotos({ filter }: { filter: string }) {
  const { siteKey, site } = useActiveSite()
  const [photos, setPhotos] = useState<ReturnType<typeof catalogPhotos>>()
  const [error, setError] = useState(false)
  useEffect(() => {
    let active = true
    apiFetch<{ current_revision: { payload: PhotoProduct } | null }[]>(siteApiPath(siteKey, '/products'))
      .then(rows => { if (active) setPhotos(catalogPhotos(rows)) })
      .catch(() => { if (active) setError(true) })
    return () => { active = false }
  }, [siteKey])

  if (error || !site.origins.production) {
    return <StatusBanner tone="error">Не удалось загрузить фотографии каталога.</StatusBanner>
  }
  if (!photos) return <p className="sites-meta">Загрузка фотографий…</p>
  const query = filter.trim().toLowerCase()
  const visible = photos.filter(photo => (photo.title + ' ' + photo.path).toLowerCase().includes(query))
  return (
    <>
      <h3>Фото товаров · {visible.length}</h3>
      {visible.length === 0 && <p className="sites-meta">Нет подходящих фотографий.</p>}
      <ul className="sites-media-grid">
        {visible.map(photo => {
          const url = storefrontUrl(site.origins.production, photo.path)?.href
          return (
            <li key={photo.productId + photo.path} className="sites-media-card">
              <a href={url} target="_blank" rel="noreferrer">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img className="sites-media-card__img" style={{ objectFit: 'contain', background: 'white' }}
                  src={url} alt={photo.title} loading="lazy" />
              </a>
              <div className="sites-media-card__body">
                <strong>{photo.title}</strong>
                <Link href={siteAppPath(siteKey, '/products?id=' + encodeURIComponent(photo.productId))}>
                  Открыть товар
                </Link>
              </div>
            </li>
          )
        })}
      </ul>
    </>
  )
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
      lead={siteKey === 'evobox'
        ? 'Фото товаров хранятся на сайте. Выбрать главное фото можно в карточке товара.'
        : 'Загруженные файлы доступны в формах товаров, акций и главной.'}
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

      {siteKey === 'evobox' && (
        <>
          <ProductPhotos filter={filter} />
          <h3>Загруженные файлы · {filtered.length}</h3>
        </>
      )}
      {filtered.length === 0 ? (
        <StatusBanner tone="info">{filter ? 'Нет подходящих файлов.' : 'Пока нет загруженных файлов.'}</StatusBanner>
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
