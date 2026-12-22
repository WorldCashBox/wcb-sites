import assert from 'node:assert/strict'
// @ts-expect-error Node's strip-types runner needs the explicit .ts extension.
import { preparePromotionPayload, promotionSaveError, type PromotionPayload } from '../src/lib/promotion-payload.ts'

const media = {
  asset_id: '11111111-1111-1111-1111-111111111111',
  version_id: '22222222-2222-2222-2222-222222222222',
  variant: 'lg',
  alt: '',
}

const form: PromotionPayload = {
  id: 7,
  title: 'Платёжный терминал Эвопоинт за 100 ₽',
  description: 'Компания WorldCashbox',
  date: '2026-12-01T09:00',
  validUntil: '2026-12-31T09:00',
  badge: 'НОВИНКА',
  image: '',
  productName: '',
  order: 6,
  media,
}

const prepared = preparePromotionPayload(form)
assert.equal('payload' in prepared, true)
if ('payload' in prepared) {
  assert.match(prepared.payload.date, /Z$/)
  assert.equal(prepared.payload.image, '/cms-media/11111111-1111-1111-1111-111111111111/lg')
  assert.equal(prepared.payload.media.alt, form.title)
  assert.equal(prepared.payload.productName, '')
}

const emptyBadge = preparePromotionPayload({ ...form, badge: '  ' })
assert.deepEqual(emptyBadge, { error: 'Заполните бейдж.' })

assert.equal(
  promotionSaveError('Payload failed schema validation', [
    { path: 'badge', message: "'' should be non-empty" },
  ]),
  'Не удалось сохранить: заполните бейдж.',
)

assert.equal(
  promotionSaveError('Payload failed schema validation'),
  'Не удалось сохранить: проверьте заголовок, описание, бейдж, даты и изображение.',
)
