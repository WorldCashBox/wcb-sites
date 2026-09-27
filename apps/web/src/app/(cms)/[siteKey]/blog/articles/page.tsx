'use client'

import { Suspense } from 'react'
import { ArticlesEditor } from '@/components/articles-editor'
import { StatusBanner } from '@/components/ui'

export default function ArticlesPage() {
  return (
    <Suspense fallback={<StatusBanner tone="info">Загрузка…</StatusBanner>}>
      <ArticlesEditor />
    </Suspense>
  )
}
