'use client'

import { useActiveSite } from '@/components/ActiveSite'
import { Suspense } from 'react'
import { ProductsEditor } from '@/components/catalog/products-editor'
import { StatusBanner } from '@/components/ui'

export default function ProductsPage() {
  const { siteKey, site } = useActiveSite()
  const visibilityOnly = siteKey === 'worldcashbox' && site.org_id === 'wcb'
  return (
    <Suspense fallback={<StatusBanner tone="info">Загрузка…</StatusBanner>}>
      <ProductsEditor key={site.id} visibilityOnly={visibilityOnly} />
    </Suspense>
  )
}
