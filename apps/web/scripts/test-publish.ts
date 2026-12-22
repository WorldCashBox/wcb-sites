import assert from 'node:assert/strict'
// @ts-expect-error Node's strip-types runner needs the explicit .ts extension.
import { publishFailureMessage, publishSuccessMessage } from '../src/lib/releases.ts'

assert.equal(
  publishSuccessMessage({ number: 12, status: 'succeeded' }),
  'Публикация #12 доставлена.',
)

assert.equal(
  publishFailureMessage({ number: 13, status: 'failed' }),
  'Публикация #13 завершилась с ошибкой доставки. Откройте «Подробнее», чтобы повторить.',
)
