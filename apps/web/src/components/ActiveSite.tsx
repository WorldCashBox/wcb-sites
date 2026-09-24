'use client'

import {
  createContext,
  useContext,
  type ReactNode,
} from 'react'
import type { Site } from '@/lib/api'

type ActiveSiteValue = {
  site: Site
  sites: Site[]
  siteKey: string
}

const ActiveSiteContext = createContext<ActiveSiteValue | null>(null)

export function ActiveSiteProvider({
  site,
  sites,
  children,
}: {
  site: Site
  sites: Site[]
  children: ReactNode
}) {
  return (
    <ActiveSiteContext.Provider
      value={{ site, sites, siteKey: site.site_key }}
    >
      {children}
    </ActiveSiteContext.Provider>
  )
}

export function useActiveSite(): ActiveSiteValue {
  const value = useContext(ActiveSiteContext)
  if (!value) {
    throw new Error('useActiveSite must be used within ActiveSiteProvider')
  }
  return value
}

export function useOptionalActiveSite(): ActiveSiteValue | null {
  return useContext(ActiveSiteContext)
}
