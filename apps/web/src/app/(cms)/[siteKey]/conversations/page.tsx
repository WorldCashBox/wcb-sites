import { redirect } from 'next/navigation'
import { chatbotUrl } from '@/lib/site'

export default async function Conversations({ params, searchParams }: {
  params: Promise<{ siteKey: string }>
  searchParams: Promise<{ view?: string; conversation?: string }>
}) {
  const { siteKey } = await params
  const { view, conversation } = await searchParams
  redirect(chatbotUrl(siteKey, view === 'history', typeof conversation === 'string' ? conversation : undefined))
}
