'use client'

import { useEffect, useMemo, useRef, useState, type ChangeEvent, type DragEvent } from 'react'
import { ApiError, apiFetch } from '@/lib/api'
import { useActiveSite } from '@/components/ActiveSite'
import { siteApiPath } from '@/lib/site'
import { Field, StatusBanner } from '@/components/ui'
import { Select } from '@/components/Select'
import styles from './MediaPicker.module.css'

export type MediaRef = {
  asset_id: string
  version_id: string
  variant: string
  alt: string
}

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

export type MediaAsset = {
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

const ACCEPTED_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp', 'image/gif'])
const INITIAL_ASSET_OPTIONS = 12
const MAX_VARIANT_OPTIONS = 80

function optionValue(assetId: string, versionId: string, variant: string) {
  return `${assetId}:${versionId}:${variant}`
}

async function sha256(file: File): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
  return Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, '0'))
    .join('')
}

export function MediaPicker({
  label,
  value,
  onChange,
  assets: providedAssets,
  assetsLoading,
  assetsError,
  onRetryAssets,
}: {
  label: string
  value: MediaRef | null
  onChange: (value: MediaRef | null) => void
  assets?: MediaAsset[]
  assetsLoading?: boolean
  assetsError?: string
  onRetryAssets?: () => Promise<void>
}) {
  const { siteKey } = useActiveSite()
  const [localAssets, setLocalAssets] = useState<MediaAsset[]>([])
  const [localLoading, setLocalLoading] = useState(true)
  const [localError, setLocalError] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [messageTone, setMessageTone] = useState<'info' | 'success' | 'error'>('info')
  const [search, setSearch] = useState('')
  const [dragging, setDragging] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const hasProvidedAssets = providedAssets !== undefined
  const assets = providedAssets ?? localAssets
  const loadingAssets = hasProvidedAssets ? Boolean(assetsLoading) : localLoading
  const loadError = hasProvidedAssets ? assetsError || '' : localError

  async function loadAssets() {
    setLocalLoading(true)
    setLocalError('')
    try {
      setLocalAssets(await apiFetch<MediaAsset[]>(siteApiPath(siteKey, '/media')))
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      const errorMessage = err.body?.error?.message || err.message || 'Не удалось загрузить медиатеку.'
      setLocalError(errorMessage)
      throw error
    } finally {
      setLocalLoading(false)
    }
  }

  useEffect(() => {
    if (hasProvidedAssets) return
    void loadAssets().catch(() => {})
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [siteKey, hasProvidedAssets])

  const selected = value
    ? optionValue(value.asset_id, value.version_id, value.variant)
    : ''

  const options = useMemo(() => {
    const query = search.trim().toLocaleLowerCase('ru')
    const matchingAssets = query
      ? assets.filter((asset) => asset.title.toLocaleLowerCase('ru').includes(query))
      : assets.slice(0, INITIAL_ASSET_OPTIONS)
    const variants = matchingAssets.flatMap((asset) =>
      asset.versions.flatMap((version) =>
        version.variants.map((variant) => ({
          value: optionValue(asset.id, version.id, variant.name),
          label: `${asset.title}, ${variant.name}, ${variant.width} × ${variant.height}`,
        })),
      ),
    )
    const currentAsset = value ? assets.find((asset) => asset.id === value.asset_id) : null
    const currentVersion = currentAsset?.versions.find(
      (version) => version.id === value?.version_id,
    )
    const currentVariant = currentVersion?.variants.find(
      (variant) => variant.name === value?.variant,
    )
    if (currentAsset && currentVersion && currentVariant && value) {
      const currentOption = {
        value: selected,
        label: `${currentAsset.title}, ${currentVariant.name}, ${currentVariant.width} × ${currentVariant.height}`,
      }
      if (!variants.some((variant) => variant.value === selected)) {
        variants.unshift(currentOption)
      }
    }
    return [
      { value: '', label: 'Не выбрано' },
      ...variants.slice(0, MAX_VARIANT_OPTIONS),
    ]
  }, [assets, search, selected, value])

  const selectedAsset = value ? assets.find((asset) => asset.id === value.asset_id) : null
  const selectedVersion = selectedAsset?.versions.find(
    (version) => version.id === value?.version_id,
  )
  const selectedVariant = selectedVersion?.variants.find(
    (variant) => variant.name === value?.variant,
  )

  async function uploadFile(file: File | undefined) {
    if (!file || busy) return
    if (!ACCEPTED_TYPES.has(file.type)) {
      setMessage('Выберите изображение в формате JPG, PNG, WebP или GIF.')
      setMessageTone('error')
      return
    }

    setBusy(true)
    setMessage('Загружаем изображение…')
    setMessageTone('info')
    let uploadStage: 'intent' | 'storage' | 'complete' | 'refresh' = 'intent'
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
      uploadStage = 'storage'
      const uploaded = await fetch(intent.upload_url, {
        method: 'PUT',
        headers: intent.upload_headers,
        body: file,
      })
      if (!uploaded.ok) throw new Error(`Хранилище вернуло HTTP ${uploaded.status}`)
      uploadStage = 'complete'
      const version = await apiFetch<Version>(
        siteApiPath(siteKey, `/media/uploads/${intent.session_id}/complete`),
        { method: 'POST' },
      )
      uploadStage = 'refresh'
      if (hasProvidedAssets) await onRetryAssets?.()
      else await loadAssets()
      const variant =
        version.variants.find((item) => item.name === 'lg') || version.variants[0]
      if (variant) {
        onChange({
          asset_id: intent.asset_id,
          version_id: version.id,
          variant: variant.name,
          alt: value?.alt || file.name.replace(/\.[^.]+$/, ''),
        })
      }
      setMessage('Изображение загружено и выбрано.')
      setMessageTone('success')
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      const message = err.body?.error?.message || err.message
      if (message === 'Failed to fetch') {
        setMessage(
          uploadStage === 'storage'
            ? 'Не удалось передать файл в медиахранилище. Проверьте соединение и повторите загрузку.'
            : uploadStage === 'complete'
              ? 'Файл мог загрузиться, но сайт не подтвердил обработку. Обновите медиатеку перед повтором.'
              : uploadStage === 'refresh'
                ? 'Фото загружено, но список не обновился. Повторите загрузку медиатеки.'
                : 'Не удалось связаться с сайтом. Проверьте соединение и повторите загрузку.',
        )
      } else {
        setMessage(message || 'Не удалось загрузить изображение.')
      }
      setMessageTone('error')
    } finally {
      setBusy(false)
    }
  }

  function upload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    void uploadFile(file)
  }

  function onDragOver(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault()
    if (!busy) setDragging(true)
  }

  function onDragLeave(event: DragEvent<HTMLLabelElement>) {
    if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
      setDragging(false)
    }
  }

  function onDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault()
    setDragging(false)
    if (busy) return
    const file = event.dataTransfer.files[0]
    if (fileInputRef.current) fileInputRef.current.value = ''
    void uploadFile(file)
  }

  const canSearchMore = assets.length > INITIAL_ASSET_OPTIONS && !search.trim()
  const noSearchMatches = Boolean(search.trim()) && options.length === 1
  const hasMoreVariants = options.length === MAX_VARIANT_OPTIONS + 1

  return (
    <fieldset className="sites-fieldset">
      <legend>{label}</legend>
      {selectedVariant?.url ? (
        <figure className={styles.preview}>
          {/* Media URLs are returned by the Sites API and may be signed. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={selectedVariant.url} alt={value?.alt || selectedAsset?.title || ''} />
          <figcaption>{selectedAsset?.title || value?.alt || 'Главное фото товара'}</figcaption>
        </figure>
      ) : null}
      {value ? (
        <button
          type="button"
          className={`btn btn-ghost ${styles.removeImage}`}
          disabled={busy}
          onClick={() => {
            onChange(null)
            setMessage('')
          }}
        >
          Убрать фото из карточки
        </button>
      ) : null}

      {assets.length > 0 ? (
        <label className="field">
          Поиск в медиатеке
          <input
            className="input"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Введите название файла"
            aria-label="Поиск в медиатеке"
            disabled={loadingAssets || busy}
          />
        </label>
      ) : null}

      <div className="field">
        <span>Готовый вариант</span>
        <Select
          value={selected}
          onChange={(selection) => {
            const [assetId, versionId, variant] = selection.split(':')
            const asset = assets.find((item) => item.id === assetId)
            onChange(
              selection
                ? {
                    asset_id: assetId,
                    version_id: versionId,
                    variant,
                    alt: value?.alt || asset?.title || '',
                  }
                : null,
            )
          }}
          options={options}
          placeholder={
            loadingAssets ? 'Загружаем варианты…' : assets.length ? 'Выберите вариант' : 'Нет готовых вариантов'
          }
          aria-label="Готовый вариант"
          disabled={loadingAssets || busy || Boolean(loadError) || assets.length === 0}
        />
      </div>

      {loadingAssets ? (
        <p className={styles.helper} role="status">Загружаем изображения…</p>
      ) : loadError ? (
        <div className={styles.loadError}>
          <StatusBanner tone="error">{loadError}</StatusBanner>
          <button
            type="button"
            className="btn btn-ghost"
            disabled={busy}
            onClick={() => {
              if (hasProvidedAssets) void onRetryAssets?.()
              else void loadAssets().catch(() => {})
            }}
          >
            Повторить загрузку
          </button>
        </div>
      ) : assets.length === 0 ? (
        <p className={styles.helper}>В медиатеке пока нет изображений.</p>
      ) : noSearchMatches ? (
        <p className={styles.helper}>По этому названию файлов нет.</p>
      ) : canSearchMore ? (
        <p className={styles.helper}>Введите часть названия, чтобы найти другие файлы.</p>
      ) : hasMoreVariants ? (
        <p className={styles.helper}>Уточните название файла, чтобы увидеть больше вариантов.</p>
      ) : null}

      <label
        className={`${styles.dropzone}${dragging ? ` ${styles.dragging}` : ''}${busy ? ` ${styles.disabled}` : ''}`}
        onDragOver={onDragOver}
        onDragLeave={onDragLeave}
        onDrop={onDrop}
      >
        <input
          ref={fileInputRef}
          className={styles.fileInput}
          type="file"
          accept="image/jpeg,image/png,image/webp,image/gif"
          disabled={busy}
          onChange={upload}
        />
        <strong>{dragging ? 'Отпустите файл, чтобы загрузить' : 'Перетащите изображение сюда'}</strong>
        <span>или нажмите, чтобы выбрать файл</span>
      </label>

      <Field
        label="Подпись к изображению (alt)"
        value={value?.alt || ''}
        onChange={(alt) => value && onChange({ ...value, alt })}
        disabled={!value || busy}
      />
      {message ? <StatusBanner tone={messageTone}>{message}</StatusBanner> : null}
    </fieldset>
  )
}
