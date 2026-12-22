export const forms = {
  consultation: 'Консультация', request: 'Заявка', callback: 'Обратный звонок',
  product: 'Заявка на товар', equipment: 'Подбор оборудования',
}

export const states = [
  { value: 'new', label: 'Новая' }, { value: 'working', label: 'В работе' },
  { value: 'done', label: 'Обработана' }, { value: 'spam', label: 'Спам' },
]

export type Lead = {
  revision?: number
  id: string
  status: string
  created_at: string
  payload: {
    name: string; city: string; phone: string; email?: string; comment?: string
    formType: keyof typeof forms
    productName?: string; productSlug?: string; serviceTopic?: string; sourcePage?: string
    pageSeconds?: number; emailOk?: boolean; crmOk?: boolean; conversationId?: string
  }
}

export type InboxPage = { items: Lead[]; more: boolean }
export type Profile = { name: string; welcome: string; history_enabled: boolean; version: number }

export function leadTitle(p: Lead['payload']) {
  return [forms[p.formType] || 'Заявка', p.productName || p.productSlug, p.serviceTopic]
    .filter(Boolean).join(' · ')
}

export function shortDate(value: string) {
  return new Date(value).toLocaleString('ru-RU', {
    day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
  })
}

export function botInitial(siteKey: string, name: string) {
  return siteKey === 'evobox' ? 'Э' : Array.from(name.trim())[0]?.toUpperCase() || '?'
}
