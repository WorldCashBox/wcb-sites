import assert from 'node:assert/strict'
// @ts-expect-error Node's strip-types runner needs the explicit .ts extension.
import { catalogPhotos, isEvoboxImage, storefrontUrl } from '../src/lib/storefront.ts'

const origin = 'https://evoboxvl.ru'
const image = '/images/products/evotor-kso-kiosk.jpg'
const extra = '/images/products/evotor-kso-kiosk-2.jpg'
assert.equal(storefrontUrl(origin, image)?.href, origin + image)
assert.equal(storefrontUrl(origin, '/services/ts-piot')?.origin, origin)
assert.equal(storefrontUrl(undefined, image), undefined)
for (const path of ['//example.org/', 'javascript:alert(1)', 'https://evoboxvl.ru@example.org/']) {
  assert.equal(storefrontUrl(origin, path), undefined)
}
assert.equal(isEvoboxImage('/images/../admin'), false)
const product = { id: 'kiosk', name: 'Киоск', image, images: [image, extra] }
assert.deepEqual(catalogPhotos([
  { current_revision: null },
  { current_revision: { payload: product } },
]), [
  { productId: 'kiosk', title: 'Киоск', path: image },
  { productId: 'kiosk', title: 'Киоск · 2', path: extra },
])
