'use client'

import { useEffect } from 'react'
import { useActiveSite } from '@/components/ActiveSite'
import { TaxonomyEditor } from '@/components/catalog/taxonomy-editor'

export default function CategoriesPage() {
  const { siteKey, site } = useActiveSite()
  const usesOfficeCatalog = siteKey === 'worldcashbox' && site.org_id === 'wcb'
  useEffect(() => {
    if (!usesOfficeCatalog) return
    const office = process.env.NEXT_PUBLIC_OFFICE_URL || 'https://office.worldcashbox.ru'
    window.location.replace(new URL('/products/categories', office))
  }, [usesOfficeCatalog])
  return usesOfficeCatalog ? null : <TaxonomyEditor />
}
