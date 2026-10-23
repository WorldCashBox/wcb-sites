'use client'

import { ChangeEvent, useEffect, useState } from 'react'
import { ApiError, apiFetch } from '@/lib/api'
import { useActiveSite } from '@/components/ActiveSite'
import { siteApiPath } from '@/lib/site'
import { Field, StatusBanner } from '@/components/ui'
import { Select } from '@/components/Select'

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
}: {
  label: string
  value: MediaRef | null
  onChange: (value: MediaRef | null) => void
}) {
  const { siteKey } = useActiveSite()
  const [assets, setAssets] = useState<Asset[]>([])
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')

  async function load() {
    const loaded = await apiFetch<Asset[]>(siteApiPath(siteKey, '/media'))
    setAssets(loaded)
  }

  useEffect(() => {
    void load().catch(() => setMessage('Не удалось загрузить медиатеку.'))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [siteKey])

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file || busy) return
    setBusy(true)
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
      if (!uploaded.ok) throw new Error(`Хранилище вернуло HTTP ${uploaded.status}`)
      const version = await apiFetch<Version>(
        siteApiPath(siteKey, `/media/uploads/${intent.session_id}/complete`),
        { method: 'POST' },
      )
      await load()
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
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      setMessage(err.body?.error?.message || err.message || 'Ошибка загрузки')
    } finally {
      setBusy(false)
    }
  }

  const selected = value
    ? optionValue(value.asset_id, value.version_id, value.variant)
    : ''

  return (
    <fieldset className="sites-fieldset">
      <legend>{label}</legend>
      <div className="field">
        <span>Готовый вариант</span>
        <Select
          value={selected}
          onChange={(selection) => {
            const [assetId, versionId, variant] = selection.split(':')
            onChange(
              selection
                ? {
                    asset_id: assetId,
                    version_id: versionId,
                    variant,
                    alt: value?.alt || '',
                  }
                : null,
            )
          }}
          options={[
            { value: '', label: 'Не выбрано' },
            ...assets.flatMap((asset) =>
              asset.versions.flatMap((version) =>
                version.variants.map((variant) => ({
                  value: optionValue(asset.id, version.id, variant.name),
                  label: `${asset.title}, ${variant.name}, ${variant.width} × ${variant.height}`,
                })),
              ),
            ),
          ]}
          placeholder="Не выбрано"
          aria-label="Готовый вариант"
        />
      </div>
      <label className="field">
        Загрузить новое изображение
        <input
          type="file"
          accept="image/jpeg,image/png,image/webp,image/gif"
          disabled={busy}
          onChange={(event) => void upload(event)}
        />
      </label>
      <Field
        label="Подпись к изображению (alt)"
        value={value?.alt || ''}
        onChange={(alt) => value && onChange({ ...value, alt })}
      />
      {message && (
        <StatusBanner tone={message.includes('ошиб') ? 'error' : 'info'}>
          {message}
        </StatusBanner>
      )}
    </fieldset>
  )
}
