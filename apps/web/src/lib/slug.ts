/** Cyrillic → latin slug for stable taxonomy / product keys. */
const CYR: Record<string, string> = {
  а: 'a',
  б: 'b',
  в: 'v',
  г: 'g',
  д: 'd',
  е: 'e',
  ё: 'e',
  ж: 'zh',
  з: 'z',
  и: 'i',
  й: 'y',
  к: 'k',
  л: 'l',
  м: 'm',
  н: 'n',
  о: 'o',
  п: 'p',
  р: 'r',
  с: 's',
  т: 't',
  у: 'u',
  ф: 'f',
  х: 'h',
  ц: 'ts',
  ч: 'ch',
  ш: 'sh',
  щ: 'sch',
  ъ: '',
  ы: 'y',
  ь: '',
  э: 'e',
  ю: 'yu',
  я: 'ya',
}

export function slugify(input: string): string {
  const lower = input.trim().toLowerCase()
  let out = ''
  for (const ch of lower) {
    if (CYR[ch] !== undefined) out += CYR[ch]
    else if (/[a-z0-9]/.test(ch)) out += ch
    else if (/\s|-|_/.test(ch)) out += '-'
  }
  return out.replace(/-+/g, '-').replace(/^-|-$/g, '') || 'item'
}

export type TaxonomyCategory = {
  id: string
  name: string
  icon: string
  order: number
  subcategories: Array<{ id: string; name: string; order: number }>
}

export type Showcase = { home: string[]; categories: Record<string, string[]> }
export type TaxonomyPayload = { categories: TaxonomyCategory[]; showcase?: Showcase }

export function categoryNameMap(
  categories: TaxonomyCategory[],
): Map<string, string> {
  const map = new Map<string, string>()
  for (const cat of categories) {
    map.set(cat.id, cat.name)
    for (const sub of cat.subcategories) {
      map.set(sub.id, sub.name)
    }
  }
  return map
}
