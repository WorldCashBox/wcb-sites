export type BenefitKey = 'equipment_selection' | 'one_stop_solution' | 'turnkey_integration'

export type HeroPayload = {
  hero: {
    eyebrow: string
    title_line_1: string
    title_line_2: string
    lead: string
    supporting_line: string
    primary_cta_label: string
    secondary_cta_label: string
    benefits: Array<{ key: BenefitKey; text: string }>
    media?: {
      left: {
        asset_id: string
        version_id: string
        variant: string
        alt: string
      } | null
      right: {
        asset_id: string
        version_id: string
        variant: string
        alt: string
      } | null
    }
  }
}

export type HeroFieldPath =
  | 'eyebrow' | 'title_line_1' | 'title_line_2' | 'lead' | 'supporting_line'
  | 'primary_cta_label' | 'secondary_cta_label'
  | `benefits.${BenefitKey}`
export type MergeChoice = 'local' | 'server'
export type MergeChoices = Partial<Record<HeroFieldPath, MergeChoice>>

export const HERO_FIELD_PATHS: HeroFieldPath[] = [
  'eyebrow', 'title_line_1', 'title_line_2', 'lead', 'supporting_line',
  'primary_cta_label', 'secondary_cta_label',
  'benefits.equipment_selection', 'benefits.one_stop_solution', 'benefits.turnkey_integration',
]

export function heroFieldValue(payload: HeroPayload, path: HeroFieldPath): string {
  if (path.startsWith('benefits.')) {
    const key = path.slice('benefits.'.length) as BenefitKey
    return payload.hero.benefits.find((item) => item.key === key)?.text ?? ''
  }
  const scalarPath = path as Exclude<HeroFieldPath, `benefits.${string}`>
  return payload.hero[scalarPath]
}

export function changedHeroFields(local: HeroPayload, server: HeroPayload): HeroFieldPath[] {
  return HERO_FIELD_PATHS.filter((path) => heroFieldValue(local, path) !== heroFieldValue(server, path))
}

export function mergeHeroDraft(server: HeroPayload, local: HeroPayload, choices: MergeChoices): HeroPayload {
  const merged = structuredClone(server)
  if (local.hero.media) merged.hero.media = structuredClone(local.hero.media)
  for (const path of HERO_FIELD_PATHS) {
    if (choices[path] !== 'local') continue
    const value = heroFieldValue(local, path)
    if (path.startsWith('benefits.')) {
      const key = path.slice('benefits.'.length) as BenefitKey
      const benefit = merged.hero.benefits.find((item) => item.key === key)
      if (benefit) benefit.text = value
    } else {
      const scalarPath = path as Exclude<HeroFieldPath, `benefits.${string}`>
      merged.hero[scalarPath] = value
    }
  }
  return merged
}
