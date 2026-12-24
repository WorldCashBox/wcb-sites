'use client'

import { useSearchParams } from 'next/navigation'
import { useActiveSite } from '@/components/ActiveSite'
import BotWorkspace from '@/components/chatbots/BotWorkspace'
import { apiFetch } from '@/lib/api'
import { siteApiPath, siteAppPath } from '@/lib/site'
import { storefrontUrl } from '@/lib/storefront'

export default function Conversations() {
  const { siteKey, site } = useActiveSite()
  const params = useSearchParams()
  const view = params.get('view')
  const conversation = params.get('conversation') || undefined
  return <BotWorkspace key={JSON.stringify([siteKey,view,conversation])} conversation={conversation} showHistory={view==='history'}
    siteKey={siteKey} site={site} request={apiFetch}
    siteUrl={storefrontUrl(site.origins.production, '/')?.href}
    profilePath={siteApiPath(siteKey, '/chatbot')}
    historyPath={siteApiPath(siteKey, '/conversations')}
    policyBase={'/office-chatbots/'+encodeURIComponent(siteKey)}
    leadsPath={siteAppPath(siteKey, '/leads')}
  />
}
