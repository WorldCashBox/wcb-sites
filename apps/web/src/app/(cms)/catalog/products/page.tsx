'use client'

import { Suspense } from 'react'
import { ProductsEditor } from '@/components/products-editor'
import { StatusBanner } from '@/components/ui'

export default function ProductsPage() {
  return (
    <Suspense fallback={<StatusBanner tone="info">Загрузка…</StatusBanner>}>
      <ProductsEditor />
    </Suspense>
  )
}
