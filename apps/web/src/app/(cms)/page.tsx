'use client'

import { Suspense } from 'react'
import SitePickerPage from './picker'
import { StatusBanner } from '@/components/ui'

export default function RootSitesPage() {
  return (
    <Suspense
      fallback={
        <div className="sites-stack" style={{ padding: '1.25rem' }}>
          <StatusBanner tone="info">Загрузка…</StatusBanner>
        </div>
      }
    >
      <SitePickerPage />
    </Suspense>
  )
}
