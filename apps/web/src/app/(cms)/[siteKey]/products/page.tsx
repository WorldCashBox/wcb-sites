'use client'

import { Suspense } from 'react'
import { useSearchParams } from 'next/navigation'
import { useActiveSite } from '@/components/ActiveSite'
import { Placements } from '@/components/catalog/placements'
import { ProductsEditor } from '@/components/catalog/products-editor'
import { StatusBanner } from '@/components/ui'

function ProductsView() {
  const { site } = useActiveSite()
  return useSearchParams().get('view') === 'placements'
    ? <Placements key={site.id} />
    : <ProductsEditor />
}

export default function ProductsPage() {
  return (
    <Suspense fallback={<StatusBanner tone="info">Загрузка…</StatusBanner>}>
      <ProductsView />
    </Suspense>
  )
}
