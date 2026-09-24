'use client'

import type { ReactNode } from 'react'
import { SitesShell } from '@/components/SitesShell'

export default function ShellLayout({ children }: { children: ReactNode }) {
  return <SitesShell>{children}</SitesShell>
}
