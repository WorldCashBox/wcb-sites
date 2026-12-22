'use client'

import { useSearchParams } from 'next/navigation'
import { useActiveSite } from '@/components/ActiveSite'
import BotWorkspace from '@/components/chatbots/BotWorkspace'
import { apiFetch } from '@/lib/api'
import { siteApiPath } from '@/lib/site'
import { storefrontUrl } from '@/lib/storefront'

export default function Conversations() {
  const { siteKey, site } = useActiveSite()
  const view = useSearchParams().get('view')
  return <BotWorkspace key={siteKey} showHistory={view==='history'}
    siteKey={siteKey} site={site} request={apiFetch}
    siteUrl={storefrontUrl(site.origins.production, '/')?.href}
    profilePath={siteApiPath(siteKey, '/chatbot')}
    historyPath={siteApiPath(siteKey, '/conversations')}
    policyBase={'/office-chatbots/'+encodeURIComponent(siteKey)}
    office={process.env.NEXT_PUBLIC_OFFICE_URL || 'https://office.worldcashbox.ru'}
  />
}
