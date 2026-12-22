import type { MediaRef } from '@/components/media-picker'

export type PromotionPayload = {
  id: number
  title: string
  description: string
  date: string
  validUntil: string
  badge: string
  image: string
  productName: string
  order: number
  media: MediaRef | null
}

const FIELD_LABEL: Record<string, string> = {
  title: 'заголовок',
  description: 'описание',
  date: 'дату начала',
  validUntil: 'дату окончания',
  badge: 'бейдж',
  image: 'изображение',
  productName: 'связанный товар',
  order: 'порядок',
  media: 'изображение',
  'media.alt': 'подпись к изображению',
  id: 'номер',
}

function isoOrEmpty(value: string): string {
  const date = new Date(value)
  if (!value || Number.isNaN(date.getTime())) return ''
  return date.toISOString()
}

/** Готовит payload акции к сохранению: пустые служебные поля и даты. */
export function preparePromotionPayload(
  form: PromotionPayload,
): { payload: PromotionPayload & { media: MediaRef } } | { error: string } {
  const title = form.title.trim()
  const description = form.description.trim()
  const badge = form.badge.trim()
  const productName = form.productName.trim()
  const date = isoOrEmpty(form.date)
  const validUntil = isoOrEmpty(form.validUntil)
  if (!title) return { error: 'Заполните заголовок.' }
  if (title.length > 300) return { error: 'Заголовок длиннее 300 символов.' }
  if (!description) return { error: 'Заполните описание.' }
  if (description.length > 10000) return { error: 'Описание длиннее 10000 символов.' }
  if (!badge) return { error: 'Заполните бейдж.' }
  if (badge.length > 160) return { error: 'Бейдж длиннее 160 символов.' }
  if (productName.length > 300) return { error: 'Связанный товар длиннее 300 символов.' }
  if (!date) return { error: 'Проверьте дату начала.' }
  if (!validUntil) return { error: 'Проверьте дату окончания.' }
  if (!form.media) return { error: 'Чтобы сохранить, выберите изображение.' }
  const alt = (form.media.alt || title).trim().slice(0, 240)
  if (!alt) return { error: 'Заполните подпись к изображению.' }
  const assetId = form.media.asset_id.trim()
  const versionId = form.media.version_id.trim()
  const variant = form.media.variant.trim()
  if (!assetId || !versionId || !variant) return { error: 'Чтобы сохранить, выберите изображение.' }
  const image = form.image.trim() || `/cms-media/${assetId}/${variant}`
  if (image.length > 1024) return { error: 'Путь изображения длиннее 1024 символов.' }
  if (!Number.isSafeInteger(form.id) || form.id < 1) return { error: 'Проверьте номер акции.' }
  if (!Number.isSafeInteger(form.order) || form.order < 0) return { error: 'Проверьте порядок акции.' }
  return {
    payload: {
      id: form.id,
      title,
      description,
      date,
      validUntil,
      badge,
      image,
      productName,
      order: form.order,
      media: {
        asset_id: assetId,
        version_id: versionId,
        variant,
        alt,
      },
    },
  }
}

export function promotionSaveError(message: string, fields?: Array<{ path: string; message: string }>): string {
  const field = fields?.[0]
  if (!field) {
    return message === 'Payload failed schema validation'
      ? 'Не удалось сохранить: проверьте заголовок, описание, бейдж, даты и изображение.'
      : message
  }
  const label = FIELD_LABEL[field.path] || field.path
  if (field.path === 'badge' || field.message.includes('non-empty')) {
    return `Не удалось сохранить: заполните ${label}.`
  }
  return `Не удалось сохранить: проверьте ${label}.`
}
