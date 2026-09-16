import assert from 'node:assert/strict'
// @ts-expect-error Node's strip-types runner needs the explicit .ts extension.
import { changedHeroFields, heroFieldValue, mergeHeroDraft, type HeroPayload } from '../src/lib/hero-merge.ts'

const server: HeroPayload = { hero: {
  eyebrow: 'Server eyebrow', title_line_1: 'Server title', title_line_2: 'Server line 2',
  lead: 'Server lead', supporting_line: 'Server support', primary_cta_label: 'Server CTA',
  secondary_cta_label: 'Server catalog', benefits: [
    { key: 'equipment_selection', text: 'Server equipment' },
    { key: 'one_stop_solution', text: 'Server one stop' },
    { key: 'turnkey_integration', text: 'Server turnkey' },
  ],
} }
const local = structuredClone(server)
local.hero.title_line_1 = 'Local title'
local.hero.benefits[1].text = 'Local one stop'

assert.deepEqual(changedHeroFields(local, server), ['title_line_1', 'benefits.one_stop_solution'])
assert.equal(heroFieldValue(local, 'title_line_1'), 'Local title')
assert.deepEqual(mergeHeroDraft(server, local, {}), server)
const merged = mergeHeroDraft(server, local, { title_line_1: 'local', 'benefits.one_stop_solution': 'local' })
assert.equal(merged.hero.title_line_1, 'Local title')
assert.equal(merged.hero.benefits[1].text, 'Local one stop')
assert.equal(merged.hero.lead, 'Server lead')
const later = structuredClone(server)
later.hero.lead = 'Later server lead'
const laterMerged = mergeHeroDraft(later, merged, { title_line_1: 'local' })
assert.equal(laterMerged.hero.lead, 'Later server lead')
assert.equal(server.hero.title_line_1, 'Server title')
console.log('hero merge conflict flow: OK')
