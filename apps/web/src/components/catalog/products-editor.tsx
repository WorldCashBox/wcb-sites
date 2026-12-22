'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import Link from 'next/link'
import { SourcePicker } from './source-picker'
import { CatalogTable } from './CatalogTable'
import { OfficeCatalog, fetchBindings, type Bindings } from './OfficeCatalog'
import { ApiError, apiFetch } from '@/lib/api'
import { CatalogProgress } from '@/components/CatalogProgress'
import { useActiveSite } from '@/components/ActiveSite'
import { siteApiPath, siteAppPath } from '@/lib/site'
import { catalogPhotos, isEvoboxImage, storefrontUrl } from '@/lib/storefront'
import { Field, Panel, SelectField, StatusBanner } from '@/components/ui'
import { OfficeCheckbox } from '@/components/OfficeCheckbox'
import { Select } from '@/components/Select'
import { MediaPicker, type MediaAsset, type MediaRef } from '@/components/media-picker'
import {
  categoryNameMap,
  type TaxonomyCategory,
  type TaxonomyPayload,
} from '@/lib/slug'
import { useEditorChrome } from '@/components/EditorChrome'
import { publishConfirmMessage, publishStream } from '@/lib/publish'
import {
  ACTIVE_RELEASE_STATUSES,
  RELEASE_POLL_MS,
  type ReleaseRow,
} from '@/lib/releases'
import styles from './ProductsEditor.module.css'

type EvoDetails = {
  slug: string
  shortDescription: string
  status: string
  priceNote?: string
  statusNote?: string
  sourceUrl: string
}

type ProductPayload = {
  specifications?: Record<string, string>
  storefront?: { evobox: EvoDetails; specOrder: string[]; hasGallery: boolean }
  id: string
  name: string
  category: string
  subcategory?: string
  description: string
  features: string[]
  gallery: MediaRef[]
  price?: number
  image?: string
  images?: string[]
  sales?: { backorder?: boolean; leadTime?: string; showQuantity?: boolean }
  stock?: number
  inStock?: boolean
  sbisId?: string | number
}

type Control = {
  version: string
  revision: string
  name: string
  key: string
  archived?: string
  source?: string
  source_card?: { site_key: string; name: string; product_id: string }
  linked_sites?: string[]
  mode?: 'stock' | 'off' | 'review'
  pending?: Record<string, string | number | boolean>
  base?: Record<string, string | number | boolean>
}
type Policies = { items: Record<string, Control>; mode: string; admin: boolean; can_link: boolean }
const modes = [{ value: 'off', label: 'Без обновлений' }, { value: 'stock', label: 'Только остатки' },
  { value: 'review', label: 'Согласовывать изменения' }]
const fieldNames: Record<string, string> = { price: 'Цена', name: 'Название', stock: 'Остаток', inStock: 'В наличии' }
function displayValue(value: unknown) {
  return typeof value === 'boolean' ? (value ? 'Да' : 'Нет') : String(value ?? '—')
}

type Revision = { id: string; number: number; payload: ProductPayload }
type Entry = {
  id: string
  entry_key: string
  website_visible: boolean
  current_revision: Revision | null
}
type SortOrder = 'website' | 'name' | 'price-asc' | 'price-desc'
type ViewMode = 'table' | 'cards'
type SbisImportStatus = {
  status: 'idle' | 'running' | 'done' | 'error'
  phase: string
  percent: number
  message: string
  startedAt?: string
  finishedAt?: string
  stats?: Record<string, unknown>
  error?: string
}
type SbisImportResponse = { status?: SbisImportStatus; started?: boolean }

// Give managers enough time to pause while typing without creating a revision
// for every character. Explicit actions (close, switch product, publish) still
// flush the current draft immediately.
const AUTOSAVE_DELAY = 2000
const PAGE_SIZE = 50
const PRODUCT_NUMBER_FORMATTER = new Intl.NumberFormat('ru-RU')
const PRODUCT_VISIBILITY_OPTIONS = [
  { value: 'visible', label: 'На сайте' },
  { value: 'hidden', label: 'Скрыт' },
]

function formatProductCount(count: number) {
  const mod10 = count % 10
  const mod100 = count % 100
  const noun =
    mod10 === 1 && mod100 !== 11
      ? 'товар'
      : mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)
        ? 'товара'
        : 'товаров'
  return PRODUCT_NUMBER_FORMATTER.format(count) + ' ' + noun
}

function formatProductCountAfterPreposition(count: number) {
  const mod10 = count % 10
  const mod100 = count % 100
  const noun =
    mod10 >= 1 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)
      ? 'товара'
      : 'товаров'
  return PRODUCT_NUMBER_FORMATTER.format(count) + ' ' + noun
}

function formatSbisImportSummary(status: SbisImportStatus) {
  const created = status.stats?.created
  const updated = status.stats?.updated
  if (typeof created !== 'number' || typeof updated !== 'number') {
    return 'Импорт завершён'
  }
  return (
    'Создано ' +
    PRODUCT_NUMBER_FORMATTER.format(created) +
    ', обновлено ' +
    PRODUCT_NUMBER_FORMATTER.format(updated) +
    (Array.isArray(status.stats?.cmsSkipped) && status.stats.cmsSkipped.length
      ? ', пропущено в CMS ' + status.stats.cmsSkipped.length : '')
  )
}

function catalogMatchesRelease(
  entries: Entry[],
  taxonomyRevisionId: string | null,
  release: ReleaseRow | null,
) {
  if (!taxonomyRevisionId || !release?.items?.length) return false

  const releaseTaxonomy = release.items.find(
    (item) => item.content_type === 'catalog.taxonomy',
  )
  if (releaseTaxonomy?.revision_id !== taxonomyRevisionId) return false

  const currentProducts = entries
    .filter((item) => item.website_visible && item.current_revision)
    .map((item) => `${item.entry_key}:${item.current_revision!.id}`)
  const releasedProducts = release.items
    .filter((item) => item.content_type === 'product')
    .map((item) => `${item.entry_key}:${item.revision_id}`)

  return (
    currentProducts.length === releasedProducts.length &&
    currentProducts.every((item, index) => item === releasedProducts[index])
  )
}

function emptyProduct(): ProductPayload {
  return {
    id: '',
    name: '',
    category: '',
    description: '',
    features: [],
    gallery: [],
  }
}

function normalizeProduct(payload: ProductPayload): ProductPayload {
  return {
    ...emptyProduct(),
    ...structuredClone(payload),
    features: payload.features || [],
    gallery: payload.gallery || [],
  }
}

function productValidationMessage(payload: ProductPayload): string {
  if (!payload.id.trim()) return 'Введите код товара, чтобы сохранить карточку.'
  if (payload.storefront) {
    if (!isEvoboxImage(payload.image)) return 'Выберите фото товара или укажите путь на сайте от /images/.'
    if (!/^[a-z0-9]+(-[a-z0-9]+)*$/.test(payload.id)) return 'Используйте латинские буквы нижнего регистра, цифры и дефис.'
    if (!payload.storefront.evobox.shortDescription.trim()) return 'Заполните краткое описание.'
  }
  if (!payload.name.trim()) return 'Укажите название товара.'
  if (!payload.category) return 'Выберите категорию.'
  if (!payload.description.trim()) return 'Добавьте описание товара.'
  if (payload.features.some((feature) => !feature.trim())) {
    return 'Заполните или удалите пустую особенность.'
  }
  return ''
}

function productPrice(price?: number) {
  if (price === undefined || !Number.isFinite(price)) return 'Цена не указана'
  return new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 }).format(price) + ' ₽'
}

function ArrowIcon({ direction }: { direction: 'left' | 'right' }) {
  return (
    <svg
      width="18"
      height="18"
      viewBox="0 0 18 18"
      fill="none"
      aria-hidden="true"
    >
      {direction === 'left' ? (
        <path
          d="M10.75 3.75 5.5 9l5.25 5.25M6 9h7"
          stroke="currentColor"
          strokeWidth="1.7"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      ) : (
        <path
          d="m7.25 3.75 5.25 5.25-5.25 5.25M12 9H5"
          stroke="currentColor"
          strokeWidth="1.7"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      )}
    </svg>
  )
}

function CloseIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden="true">
      <path
        d="m4.5 4.5 9 9m0-9-9 9"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
      />
    </svg>
  )
}

function ProductImage({
  src,
  name,
  small = false,
}: {
  src?: string
  name: string
  small?: boolean
}) {
  const [failed, setFailed] = useState<string>()
  return (
    <span
      className={small ? styles.productImageSmall : styles.productImage}
      aria-hidden={!src}
    >
      {src && failed !== src ? (
        // Media URLs are returned by the Sites API and may be signed.
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt={name} loading="lazy" onError={() => setFailed(src)} />
      ) : (
        <span>Нет фото</span>
      )}
    </span>
  )
}

export function ProductsEditor({ visibilityOnly = false }: { visibilityOnly?: boolean }) {
  const { siteKey, site } = useActiveSite()
  const router = useRouter()
  const searchParams = useSearchParams()
  const selectedParam = searchParams.get('id')
  const { register, unregister } = useEditorChrome()

  const [defaultMode, setDefaultMode] = useState('stock')
  const [admin, setAdmin] = useState(false)
  const [reviewOnly, setReviewOnly] = useState(false)
  const [controls, setControls] = useState<Record<string, Control>>({})
  const [canLink, setCanLink] = useState(false)
  const [bindings, setBindings] = useState<Bindings | null>(null)
  const [officeDialog, setOfficeDialog] = useState<{productId?: string; revision?: string; directoryId?: string; create?: boolean} | null>(null)
  const [trashOpen, setTrashOpen] = useState(false)
  const pendingIds = useMemo(() => new Set(Object.entries(controls)
    .filter(([, state]) => !state.archived && (state.mode ?? defaultMode) === 'review' && Object.keys(state.pending ?? {}).length)
    .map(([id]) => id)), [controls, defaultMode])
  const trash = Object.entries(controls).filter(([, state]) => state.archived)
  const [entries, setEntries] = useState<Entry[]>([])
  const photoOptions = useMemo(() => {
    if (siteKey !== 'evobox') return []
    const titles = new Map(catalogPhotos(entries).map(photo => [photo.path, photo.title]))
    return Array.from(titles, ([value, label]) => ({ value, label }))
  }, [entries, siteKey])
  const [categories, setCategories] = useState<TaxonomyCategory[]>([])
  const [taxonomyRevisionId, setTaxonomyRevisionId] = useState<string | null>(null)
  const [mediaAssets, setMediaAssets] = useState<MediaAsset[]>([])
  const [mediaLoading, setMediaLoading] = useState(true)
  const [mediaError, setMediaError] = useState('')
  const [entry, setEntry] = useState<Entry | null>(null)
  const control = entry ? controls[entry.id] : undefined
  const binding = entry ? bindings?.items[entry.id] : undefined
  const shared = !!binding || !!entry?.entry_key.startsWith('product:office-') ||
    (!!entry && !bindings)
  const [form, setForm] = useState<ProductPayload>(emptyProduct())
  const [baseline, setBaseline] = useState<ProductPayload>(emptyProduct())
  const [filter, setFilter] = useState(visibilityOnly ? selectedParam ?? '' : '')
  const [categoryFilter, setCategoryFilter] = useState('')
  const [visibilityFilter, setVisibilityFilter] = useState<'all' | 'visible' | 'hidden'>('all')
  const [sortOrder, setSortOrder] = useState<SortOrder>('name')
  const [viewMode, setViewMode] = useState<ViewMode>('table')
  const [visibilityAction, setVisibilityAction] = useState<'show' | 'hide' | 'allow' | 'deny'>('hide')
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())
  const [currentPage, setCurrentPage] = useState(0)
  const [catalogLoadState, setCatalogLoadState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [latestRelease, setLatestRelease] = useState<ReleaseRow | null>(null)
  const [releaseCheckLoading, setReleaseCheckLoading] = useState(true)
  const [releaseCheckError, setReleaseCheckError] = useState('')
  const [publishing, setPublishing] = useState(false)
  const [publishError, setPublishError] = useState('')
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [inlineSavingId, setInlineSavingId] = useState<string | null>(null)
  const [editingPriceId, setEditingPriceId] = useState<string | null>(null)
  const [priceDraft, setPriceDraft] = useState('')
  const [message, setMessage] = useState('')
  const [tone, setTone] = useState<'info' | 'success' | 'warning' | 'error'>('info')
  const [sbisImportStatus, setSbisImportStatus] = useState<SbisImportStatus | null>(null)
  const [sbisImportStarting, setSbisImportStarting] = useState(false)
  const [sbisImportError, setSbisImportError] = useState('')
  const [savedFlash, setSavedFlash] = useState(false)
  const savingRef = useRef(false)
  const inlineSavingRef = useRef(false)
  const priceInputRef = useRef<HTMLInputElement>(null)
  const cancelPriceEditRef = useRef(false)
  const drawerRef = useRef<HTMLElement>(null)
  const closeButtonRef = useRef<HTMLButtonElement>(null)
  const lastTriggerRef = useRef<HTMLElement | null>(null)
  const closeDrawerRef = useRef<() => void>(() => {})
  const dismissedProductRef = useRef<string | null>(null)
  const mediaRequestRef = useRef(0)
  const productListRef = useRef<HTMLDivElement>(null)
  const shouldScrollToPageRef = useRef(false)
  const sbisImportStatusRef = useRef<SbisImportStatus | null>(null)
  const loadRef = useRef<(selectId?: string, initial?: boolean) => Promise<void>>(
    async () => {},
  )

  const names = useMemo(() => categoryNameMap(categories), [categories])
  const categoryOptions = useMemo(
    () =>
      [...categories]
        .sort((a, b) => a.order - b.order)
        .map((cat) => ({ value: cat.id, label: cat.name })),
    [categories],
  )
  const subcategoryOptions = useMemo(() => {
    const cat = categories.find((item) => item.id === form.category)
    if (!cat) return []
    return [...cat.subcategories]
      .sort((a, b) => a.order - b.order)
      .map((sub) => ({ value: sub.id, label: sub.name }))
  }, [categories, form.category])

  useEffect(() => {
    if (!editingPriceId) return
    priceInputRef.current?.focus()
    priceInputRef.current?.select()
  }, [editingPriceId])

  const directoryId = searchParams.get('fromOffice')
  const openedId = useRef('')
  useEffect(() => {
    if (!directoryId || !bindings?.can_edit || catalogLoadState !== 'ready' || selectedParam) return
    const key = siteKey + ':' + directoryId
    if (openedId.current === key) return
    openedId.current = key
    if (!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(directoryId)) return
    setOfficeDialog({directoryId})
    router.replace(siteAppPath(siteKey, '/products'), {scroll: false})
  }, [bindings, catalogLoadState, directoryId, router, selectedParam, siteKey])
  const dirty = JSON.stringify(form) !== JSON.stringify(baseline)
  const validationMessage = dirty ? productValidationMessage(form) : ''

  const filtered = useMemo(() => {
    const query = filter.trim().toLocaleLowerCase('ru')
    const result = entries.filter((item) => {
      const payload = item.current_revision?.payload
      if (!payload) return false
      if (categoryFilter && payload.category !== categoryFilter) return false
      if (reviewOnly && !pendingIds.has(item.id)) return false
      if (visibilityFilter === 'visible' && !item.website_visible) return false
      if (visibilityFilter === 'hidden' && item.website_visible) return false
      if (!query) return true
      const catName = names.get(payload.category) || payload.category || ''
      const subcategoryName =
        categories
          .find((category) => category.id === payload.category)
          ?.subcategories.find((subcategory) => subcategory.id === payload.subcategory)
          ?.name || ''
      const searchable = [
        payload.name,
        payload.id,
        item.entry_key,
        catName,
        subcategoryName,
        payload.description,
        ...(payload.features || []),
      ]
      return searchable.some((value) => value?.toLocaleLowerCase('ru').includes(query))
    })
    if (sortOrder === 'website') return result
    return result.sort((a, b) => {
      const left = a.current_revision?.payload
      const right = b.current_revision?.payload
      if (!left || !right) return 0
      if (sortOrder === 'price-asc') {
        return (left.price ?? Number.POSITIVE_INFINITY) - (right.price ?? Number.POSITIVE_INFINITY)
      }
      if (sortOrder === 'price-desc') {
        return (right.price ?? Number.NEGATIVE_INFINITY) - (left.price ?? Number.NEGATIVE_INFINITY)
      }
      return (left.name || left.id).localeCompare(right.name || right.id, 'ru')
    })
  }, [entries, filter, categoryFilter, visibilityFilter, sortOrder, names, categories, pendingIds, reviewOnly])

  const filteredProductIds = useMemo(
    () =>
      filtered.flatMap((item) => {
        const id = item.current_revision?.payload.id
        return id ? [id] : []
      }),
    [filtered],
  )
  const allFilteredSelected =
    filteredProductIds.length > 0 &&
    filteredProductIds.every((id) => selectedIds.has(id))
  const someFilteredSelected =
    filteredProductIds.some((id) => selectedIds.has(id)) && !allFilteredSelected

  const selectInUrl = useCallback(
    (productId: string | null) => {
      const params = new URLSearchParams(searchParams.toString())
      if (productId) params.set('id', productId)
      else params.delete('id')
      const queryString = params.toString()
      const base = siteAppPath(siteKey, '/products')
      router.replace(queryString ? base + '?' + queryString : base, { scroll: false })
    },
    [router, searchParams, siteKey],
  )

  async function load(selectId?: string, initial = false) {
    if (initial) setCatalogLoadState('loading')
    try {
      const [loaded, taxonomy, policy, directory] = await Promise.all([
        apiFetch<Entry[]>(siteApiPath(siteKey, '/products')),
        apiFetch<{
          current_revision: { id: string; payload: TaxonomyPayload } | null
        }>(siteApiPath(siteKey, '/catalog/taxonomy')),
        visibilityOnly ? null : apiFetch<Policies>(siteApiPath(siteKey, '/catalog/control')),
        visibilityOnly ? null : fetchBindings(siteKey, site.org_id),
      ])
      setBindings(directory?.org_id === site.org_id ? directory : null)
      setControls(policy?.items ?? {})
      setDefaultMode(policy?.mode ?? 'stock')
      setAdmin(Boolean(policy?.admin))
      setCanLink(Boolean(policy?.can_link))
      setEntries(loaded)
      setCategories(taxonomy.current_revision?.payload.categories || [])
      setTaxonomyRevisionId(taxonomy.current_revision?.id || null)
      if (initial) setCatalogLoadState('ready')
      if (visibilityOnly) return
      const want = selectId || selectedParam || undefined
      if (!want) return
      const selected = loaded.find((item) => item.current_revision?.payload.id === want)
      if (!selected?.current_revision) return
      const payload = normalizeProduct(selected.current_revision.payload)
      setEntry(selected)
      setForm(payload)
      setBaseline(structuredClone(payload))
      setDrawerOpen(true)
    } catch (error) {
      if (initial) setCatalogLoadState('error')
      throw error
    }
  }

  loadRef.current = load

  const refreshSbisImportStatus = useCallback(async () => {
    const response = await apiFetch<SbisImportResponse>(
      siteApiPath(siteKey, '/products/sbis-import'),
    )
    if (!response.status) throw new Error('Не удалось прочитать статус импорта из СБИС.')

    const previous = sbisImportStatusRef.current
    sbisImportStatusRef.current = response.status
    setSbisImportStatus(response.status)
    setSbisImportError('')
    if (previous?.status === 'running' && response.status.status === 'done') {
      await loadRef.current().catch((error: Error) => {
        setSbisImportError('Импорт завершён, но список товаров не обновился: ' + error.message)
      })
    }
    return response.status
  }, [siteKey])

  async function startSbisImport() {
    if (
      busy ||
      dirty ||
      inlineSavingRef.current ||
      editingPriceId ||
      publishing ||
      sbisImportStarting ||
      sbisImportStatus?.status === 'running'
    ) {
      return
    }
    setSbisImportStarting(true)
    setSbisImportError('')
    try {
      const response = await apiFetch<SbisImportResponse>(
        siteApiPath(siteKey, '/products/sbis-import'),
        { method: 'POST', body: JSON.stringify({}) },
      )
      if (!response.status) throw new Error('Импорт не вернул статус выполнения.')
      const previous = sbisImportStatusRef.current
      sbisImportStatusRef.current = response.status
      setSbisImportStatus(response.status)
      if (previous?.status === 'running' && response.status.status === 'done') {
        await loadRef.current()
      }
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      setSbisImportError(err.body?.error?.message || err.message)
    } finally {
      setSbisImportStarting(false)
    }
  }

  const refreshLatestRelease = useCallback(async () => {
    const releases = await apiFetch<ReleaseRow[]>(
      siteApiPath(siteKey, '/catalog/releases?limit=1'),
    )
    const latest = releases[0] || null
    setLatestRelease(latest)
    setReleaseCheckError('')
    return latest
  }, [siteKey])

  const loadMediaAssets = useCallback(async () => {
    const requestId = ++mediaRequestRef.current
    setMediaLoading(true)
    setMediaError('')
    try {
      const assets = await apiFetch<MediaAsset[]>(siteApiPath(siteKey, '/media'))
      if (requestId === mediaRequestRef.current) setMediaAssets(assets)
    } catch (error) {
      if (requestId === mediaRequestRef.current) {
        const err = error as Error & { body?: ApiError }
        setMediaError(err.body?.error?.message || err.message || 'Не удалось загрузить медиатеку.')
      }
    } finally {
      if (requestId === mediaRequestRef.current) setMediaLoading(false)
    }
  }, [siteKey])

  function toggleProductSelection(productId: string, checked: boolean) {
    setSelectedIds((current) => {
      const next = new Set(current)
      if (checked) next.add(productId)
      else next.delete(productId)
      return next
    })
  }

  function toggleFilteredSelection() {
    setSelectedIds((current) => {
      const next = new Set(current)
      if (allFilteredSelected) filteredProductIds.forEach((id) => next.delete(id))
      else filteredProductIds.forEach((id) => next.add(id))
      return next
    })
  }

  async function refreshInlineEntry(item: Entry) {
    const productId = item.current_revision?.payload.id
    if (!productId) throw new Error('Не удалось определить код товара.')
    const fresh = await apiFetch<Entry>(
      siteApiPath(siteKey, '/products/' + productId),
    )
    setEntries((current) =>
      current.map((currentItem) => (currentItem.id === fresh.id ? fresh : currentItem)),
    )
    setEntry((current) => (current?.id === fresh.id ? fresh : current))
  }

  async function updateInlineProduct(item: Entry, payload: ProductPayload) {
    const revision = item.current_revision
    if (!revision || busy || inlineSavingRef.current) return
    if (JSON.stringify(payload) === JSON.stringify(revision.payload)) {
      setEditingPriceId((current) => (current === item.id ? null : current))
      return
    }

    inlineSavingRef.current = true
    setInlineSavingId(item.id)
    setMessage('')
    try {
      const savedRevision = await apiFetch<Revision>(
        siteApiPath(siteKey, '/products/' + payload.id + '/revisions'),
        {
          method: 'POST',
          body: JSON.stringify({
            base_revision_id: revision.id,
            payload,
          }),
        },
      )
      setEntries((current) =>
        current.map((currentItem) =>
          currentItem.id === item.id
            ? { ...currentItem, current_revision: savedRevision }
            : currentItem,
        ),
      )
      setEntry((current) =>
        current?.id === item.id
          ? { ...current, current_revision: savedRevision }
          : current,
      )
      setTone('success')
      setMessage('Изменение сохранено.')
      setEditingPriceId((current) => (current === item.id ? null : current))
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      if (err.status === 409) {
        try {
          await refreshInlineEntry(item)
          setTone('warning')
          setMessage('Карточка изменилась. Загружена актуальная версия. Повторите изменение.')
        } catch (refreshError) {
          const refreshErr = refreshError as Error & { body?: ApiError }
          setTone('error')
          setMessage(refreshErr.body?.error?.message || refreshErr.message)
        }
      } else {
        setTone('error')
        setMessage(err.body?.error?.message || err.message)
      }
      setEditingPriceId((current) => (current === item.id ? null : current))
    } finally {
      inlineSavingRef.current = false
      setInlineSavingId(null)
    }
  }

  async function saveInlinePrice(item: Entry, value: string) {
    const revision = item.current_revision
    if (!revision) return
    const normalized = value.trim().replace(',', '.')
    const price = normalized ? Number(normalized) : undefined
    if (normalized && (price === undefined || !Number.isFinite(price) || price < 0)) {
      setTone('error')
      setMessage('Цена должна быть неотрицательным числом.')
      return
    }
    await updateInlineProduct(item, { ...revision.payload, price })
  }

  async function updateInlineVisibility(item: Entry, websiteVisible: boolean) {
    const revision = item.current_revision
    if (
      !revision ||
      item.website_visible === websiteVisible ||
      busy ||
      inlineSavingRef.current
    ) {
      return
    }

    inlineSavingRef.current = true
    setInlineSavingId(item.id)
    setMessage('')
    try {
      await apiFetch<{ updated: number; unchanged: number }>(
        siteApiPath(siteKey, '/products/visibility'),
        {
          method: 'POST',
          body: JSON.stringify({
            items: [
              {
                product_id: revision.payload.id,
                expected_revision_id: revision.id,
                expected_website_visible: item.website_visible,
                website_visible: websiteVisible,
              },
            ],
          }),
        },
      )
      setEntries((current) =>
        current.map((currentItem) =>
          currentItem.id === item.id
            ? { ...currentItem, website_visible: websiteVisible }
            : currentItem,
        ),
      )
      setEntry((current) =>
        current?.id === item.id
          ? { ...current, website_visible: websiteVisible }
          : current,
      )
      setSelectedIds((current) => {
        const next = new Set(current)
        next.delete(revision.payload.id)
        return next
      })
      setTone('success')
      setMessage('Изменение сохранено.')
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      if (err.status === 409) {
        try {
          await refreshInlineEntry(item)
          setTone('warning')
          setMessage('Карточка изменилась. Загружена актуальная версия. Повторите изменение.')
        } catch (refreshError) {
          const refreshErr = refreshError as Error & { body?: ApiError }
          setTone('error')
          setMessage(refreshErr.body?.error?.message || refreshErr.message)
        }
      } else {
        setTone('error')
        setMessage(err.body?.error?.message || err.message)
      }
    } finally {
      inlineSavingRef.current = false
      setInlineSavingId(null)
    }
  }

  async function updateWebsiteVisibility() {
    if (
      busy ||
      dirty ||
      inlineSavingRef.current ||
      editingPriceId ||
      selectedIds.size === 0
    ) return
    const selectedEntries = entries.filter((item) => {
      const id = item.current_revision?.payload.id
      return id ? selectedIds.has(id) : false
    })
    if (selectedEntries.length !== selectedIds.size) {
      setSelectedIds(new Set())
      setTone('warning')
      setMessage('Список изменился. Обновите страницу и выберите товары снова.')
      return
    }

    const sales = visibilityAction === 'allow' || visibilityAction === 'deny'
    const websiteVisible = visibilityAction === 'show'
    setBusy(true)
    setMessage('')
    try {
      const result = await apiFetch<{ updated: number; unchanged: number }>(
        siteApiPath(siteKey, sales ? '/catalog/control/sales' : '/products/visibility'),
        {
          method: 'POST',
          body: JSON.stringify({
            ...(sales ? { backorder: visibilityAction === 'allow' } : {}),
            items: selectedEntries.map((item) => ({
              product_id: item.current_revision!.payload.id,
              expected_revision_id: item.current_revision!.id,
              ...(!sales ? { expected_website_visible: item.website_visible, website_visible: websiteVisible } : {}),
            })),
          }),
        },
      )
      const selectedProductId = entry?.current_revision?.payload.id
      setSelectedIds(new Set())
      await load(selectedProductId)
      setTone('success')
      setMessage(
        result.updated === 0
          ? 'У выбранных товаров этот статус уже установлен.'
          : 'Статус обновлён для ' +
              formatProductCountAfterPreposition(result.updated) +
              '. Чтобы изменения появились на сайте, опубликуйте каталог.',
      )
    } catch (error) {
      const err = error as Error & { body?: ApiError; status?: number }
      if (err.status === 409) {
        setSelectedIds(new Set())
        await load(entry?.current_revision?.payload.id)
        setTone('warning')
        setMessage('Карточки изменились. Список обновлён. Выберите товары снова.')
      } else {
        setTone('error')
        setMessage(err.body?.error?.message || err.message)
      }
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    setSelectedIds(new Set())
    setEntries([])
    setCategories([])
    setTaxonomyRevisionId(null)
    setMessage('')
    void load(selectedParam || undefined, true).catch((error: Error & { body?: ApiError }) => {
      setTone('error')
      setMessage(error.body?.error?.message || error.message)
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [siteKey])

  useEffect(() => {
    sbisImportStatusRef.current = null
    setSbisImportStatus(null)
    setSbisImportError('')
    if (visibilityOnly || siteKey !== 'worldcashbox') return
    void refreshSbisImportStatus().catch((error: Error & { body?: ApiError }) => {
      setSbisImportError(error.body?.error?.message || error.message)
    })
  }, [siteKey, visibilityOnly, refreshSbisImportStatus])

  useEffect(() => {
    if (visibilityOnly || siteKey !== 'worldcashbox' || sbisImportStatus?.status !== 'running') return
    const timer = window.setInterval(() => {
      void refreshSbisImportStatus().catch((error: Error & { body?: ApiError }) => {
        setSbisImportError(error.body?.error?.message || error.message)
      })
    }, 3000)
    return () => window.clearInterval(timer)
  }, [siteKey, visibilityOnly, sbisImportStatus?.status, refreshSbisImportStatus])

  useEffect(() => {
    setLatestRelease(null)
    setReleaseCheckLoading(true)
    setReleaseCheckError('')
    void refreshLatestRelease()
      .catch((error: Error & { body?: ApiError }) => {
        setReleaseCheckError(
          error.body?.error?.message || error.message || 'Не удалось проверить публикацию.',
        )
      })
      .finally(() => setReleaseCheckLoading(false))
  }, [refreshLatestRelease])

  useEffect(() => {
    setMediaAssets([])
    if (siteKey === 'evobox') return
    void loadMediaAssets()
    return () => {
      mediaRequestRef.current += 1
    }
  }, [loadMediaAssets, siteKey])

  useEffect(() => {
    if (!latestRelease || !ACTIVE_RELEASE_STATUSES.has(latestRelease.status)) return
    const timer = window.setInterval(() => {
      void refreshLatestRelease().catch((error: Error & { body?: ApiError }) => {
        setReleaseCheckError(
          error.body?.error?.message || error.message || 'Не удалось проверить публикацию.',
        )
      })
    }, RELEASE_POLL_MS)
    return () => window.clearInterval(timer)
  }, [latestRelease, refreshLatestRelease])

  useEffect(() => {
    if (visibilityOnly) return
    if (!selectedParam) {
      dismissedProductRef.current = null
      return
    }
    if (selectedParam === dismissedProductRef.current) return
    if (!selectedParam || entries.length === 0) return
    const selected = entries.find(
      (item) => item.current_revision?.payload.id === selectedParam,
    )
    if (!selected?.current_revision || selected.id === entry?.id) return
    const payload = normalizeProduct(selected.current_revision.payload)
    setEntry(selected)
    setForm(payload)
    setBaseline(structuredClone(payload))
    setDrawerOpen(true)
    setMessage('')
    setSavedFlash(false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedParam, entries, visibilityOnly])

  const saveDraft = useCallback(
    async (
      snapshot: ProductPayload = form,
      options: { updateUrl?: boolean } = {},
    ) => {
      if (savingRef.current || busy) return false
      const validationMessage = productValidationMessage(snapshot)
      if (validationMessage) {
        setTone('info')
        setMessage(validationMessage)
        return false
      }
      if (
        snapshot.price !== undefined &&
        (!Number.isFinite(snapshot.price) || snapshot.price < 0)
      ) {
        setTone('error')
        setMessage('Цена должна быть неотрицательным числом.')
        return false
      }

      const payload = {
        ...structuredClone(snapshot),
        id: snapshot.id.trim(),
        features: snapshot.features.map((feature) => feature.trim()).filter(Boolean),
      }
      if (!entry && payload.storefront) payload.storefront.evobox.slug = payload.id
      savingRef.current = true
      setBusy(true)
      setMessage('')
      try {
        const path = entry
          ? siteApiPath(siteKey, '/products/' + payload.id + '/revisions')
          : siteApiPath(siteKey, '/products')
        const savedRevision = await apiFetch<Revision>(path, {
          method: 'POST',
          body: JSON.stringify({
            base_revision_id: entry?.current_revision?.id || null,
            payload,
          }),
        })
        const savedEntry = entry
          ? { ...entry, current_revision: savedRevision }
          : await apiFetch<Entry>(siteApiPath(siteKey, '/products/' + payload.id))
        setEntry(savedEntry)
        setEntries((current) => {
          const exists = current.some((item) => item.id === savedEntry.id)
          return exists
            ? current.map((item) => (item.id === savedEntry.id ? savedEntry : item))
            : [...current, savedEntry]
        })
        setBaseline(structuredClone(payload))
        setForm((current) =>
          JSON.stringify(current) === JSON.stringify(snapshot)
            ? structuredClone(payload)
            : current,
        )
        if (!entry && options.updateUrl !== false) selectInUrl(payload.id)
        setTone('success')
        setSavedFlash(true)
        return true
      } catch (error) {
        const err = error as Error & { body?: ApiError; status?: number }
        if (err.status === 409 && entry) {
          try {
            const fresh = await apiFetch<Entry>(
              siteApiPath(siteKey, '/products/' + payload.id),
            )
            if (fresh.current_revision) {
              setEntry(fresh)
              setEntries((current) =>
                current.map((item) => (item.id === fresh.id ? fresh : item)),
              )
              setForm(normalizeProduct(fresh.current_revision.payload))
              setBaseline(normalizeProduct(fresh.current_revision.payload))
            }
            setTone('warning')
            setMessage('Карточка изменилась в другом окне. Загружена актуальная версия.')
          } catch {
            setTone('error')
            setMessage(err.body?.error?.message || err.message)
          }
        } else {
          setTone('error')
          setMessage(err.body?.error?.message || err.message)
        }
        return false
      } finally {
        savingRef.current = false
        setBusy(false)
      }
    },
    [busy, entry, form, siteKey, selectInUrl],
  )

  useEffect(() => {
    if (
      !dirty ||
      busy ||
      Boolean(productValidationMessage(form))
    ) {
      return
    }
    const timer = window.setTimeout(() => {
      void saveDraft(form)
    }, AUTOSAVE_DELAY)
    return () => window.clearTimeout(timer)
  }, [dirty, busy, entry, form, saveDraft])

  useEffect(() => {
    if (!drawerOpen) return

    function flushDraft() {
      if (dirty && !busy) void saveDraft(form)
    }

    function onKeyDown(event: KeyboardEvent) {
      if (document.querySelector('dialog[open]')) return
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
        event.preventDefault()
        flushDraft()
      }
    }

    function onVisibilityChange() {
      if (document.visibilityState === 'hidden') flushDraft()
    }

    document.addEventListener('keydown', onKeyDown)
    document.addEventListener('visibilitychange', onVisibilityChange)
    window.addEventListener('pagehide', flushDraft)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.removeEventListener('visibilitychange', onVisibilityChange)
      window.removeEventListener('pagehide', flushDraft)
    }
  }, [busy, dirty, drawerOpen, form, saveDraft])

  useEffect(() => {
    register({
      stream: 'catalog',
      dirty,
      saved: savedFlash && !dirty,
      busy,
      autoSave: true,
      publishPlacement: 'inline',
      onSave: () => saveDraft(form),
    })
    return () => unregister()
  }, [dirty, savedFlash, busy, form, entry, siteKey, register, unregister, saveDraft])

  useEffect(() => {
    if (!drawerOpen) return
    closeButtonRef.current?.focus({ preventScroll: true })
    function onKeyDown(event: KeyboardEvent) {
      if (document.querySelector('dialog[open]')) return
      if (event.key === 'Escape') {
        event.preventDefault()
        closeDrawerRef.current()
        return
      }
      if (event.key !== 'Tab' || !drawerRef.current) return
      const focusable = drawerRef.current.querySelectorAll<HTMLElement>(
        'button:not(:disabled), input:not(:disabled), textarea:not(:disabled), [tabindex="0"]',
      )
      if (!focusable.length) return
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      lastTriggerRef.current?.focus({ preventScroll: true })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drawerOpen])

  function changeForm(update: (current: ProductPayload) => ProductPayload) {
    setForm(update)
    setSavedFlash(false)
    setMessage('')
  }

  async function select(item: Entry, trigger?: HTMLElement) {
    if (busy || inlineSavingRef.current || editingPriceId) return
    if (dirty && !(await saveDraft(form))) return
    if (entry?.id === item.id) return
    if (!item.current_revision) return
    dismissedProductRef.current = null
    if (trigger) lastTriggerRef.current = trigger
    const payload = normalizeProduct(item.current_revision.payload)
    setEntry(item)
    setForm(payload)
    setBaseline(structuredClone(payload))
    setDrawerOpen(true)
    selectInUrl(payload.id)
    setMessage('')
    setSavedFlash(false)
  }

  function createDraft(trigger?: HTMLElement) {
    if (busy || catalogLoadState !== 'ready') return
    if (trigger) lastTriggerRef.current = trigger
    setSelectedIds(new Set())
    setEntry(null)
    const empty = emptyProduct()
    if (siteKey === 'evobox') {
      empty.storefront = { evobox: { slug: '', shortDescription: '', status: 'current', sourceUrl: '' }, specOrder: [], hasGallery: false }
      empty.specifications = {}
      empty.price = 0
    }
    setForm(empty)
    setBaseline(structuredClone(empty))
    setDrawerOpen(true)
    selectInUrl(null)
    setMessage('')
    setTone('info')
    setSavedFlash(false)
  }

  function updateEvo(patch: Partial<EvoDetails>) {
    changeForm(current => {
      const sf = current.storefront
      if (!sf) return current
      return { ...current, storefront: { ...sf, evobox: { ...sf.evobox, ...patch } } }
    })
  }

  function resetDrawer() {
    dismissedProductRef.current = selectedParam || entry?.current_revision?.payload.id || null
    setDrawerOpen(false)
    setEntry(null)
    const empty = emptyProduct()
    setForm(empty)
    setBaseline(structuredClone(empty))
    selectInUrl(null)
    setMessage('')
    setTone('info')
    setSavedFlash(false)
    window.requestAnimationFrame(() => lastTriggerRef.current?.focus({ preventScroll: true }))
  }

  async function closeDrawer() {
    if (busy) return
    if (!dirty) {
      resetDrawer()
      return
    }
    if (!entry && productValidationMessage(form)) {
      if (window.confirm('Новая карточка не сохранена. Закрыть без сохранения?')) {
        resetDrawer()
      }
      return
    }
    if (!(await saveDraft(form, { updateUrl: false }))) {
      if (
        !entry &&
        window.confirm('Не удалось сохранить новую карточку. Закрыть без сохранения?')
      ) {
        resetDrawer()
      }
      return
    }
    resetDrawer()
  }

  function discardNewDraft() {
    if (busy || entry) return
    if (!dirty || window.confirm('Новая карточка не сохранена. Закрыть без сохранения?')) {
      resetDrawer()
    }
  }

  closeDrawerRef.current = () => {
    void closeDrawer()
  }

  async function moveSelection(offset: -1 | 1) {
    if (!entry || busy) return
    const currentIndex = filtered.findIndex((item) => item.id === entry.id)
    const next = filtered[currentIndex + offset]
    if (next) {
      const nextIndex = filtered.findIndex((item) => item.id === next.id)
      changePage(Math.floor(nextIndex / PAGE_SIZE))
      await select(next)
    }
  }

  async function changeDefault(mode: string) {
    if (busy || dirty || !window.confirm('Сменить режим для всего каталога? Индивидуальные настройки сохранятся.')) return
    setBusy(true)
    try {
      await apiFetch(siteApiPath(siteKey, '/catalog/control/defaults'), {
        method: 'POST', body: JSON.stringify({ mode, expected: defaultMode }),
      })
      setReviewOnly(false)
      await load()
    } catch (error) {
      setTone('error')
      setMessage((error as Error).message)
    } finally { setBusy(false) }
  }

  async function manage(id: string, action: string, extra: Record<string, string> = {}) {
    const state = controls[id]
    if (!state || busy || dirty) return
    if (action === 'purge' && !window.confirm('Безвозвратно удалить карточку «' + state.name + '» и историю её правок?')) return
    setBusy(true)
    try {
      await apiFetch(siteApiPath(siteKey, '/catalog/control/' + id), {
        method: 'POST',
        body: JSON.stringify({ action, version: state.version, ...extra,
          revision: entry?.id === id ? entry.current_revision?.id : state.revision }),
      })
      await load(drawerOpen ? form.id : undefined)
      setTone('success')
      setMessage(action === 'restore' ? 'Товар восстановлен без публикации.' : 'Изменение сохранено.')
    } catch (error) {
      setTone('error')
      setMessage((error as Error).message)
    } finally { setBusy(false) }
  }

  async function archive() {
    if (!entry?.current_revision || busy) return
    if (!window.confirm('Переместить «' + (form.name || form.id) + '» в корзину? ' +
      (control?.linked_sites?.length ? 'В корзину также попадут карточки сайтов ' +
        control.linked_sites.join(', ') + '. ' : '') +
      'Чтобы убрать товар с сайта, опубликуйте каталог.')) return
    if (dirty) {
      if (await saveDraft(form)) setMessage('Правки сохранены. Подтвердите удаление обновлённой карточки.')
      return
    }
    setBusy(true)
    try {
      await apiFetch(siteApiPath(siteKey, '/products/' + form.id + '/archive'), {
        method: 'POST',
        body: JSON.stringify({
          expected_revision_id: entry.current_revision.id,
        }),
      })
      setEntry(null)
      setSelectedIds(new Set())
      setDrawerOpen(false)
      const empty = emptyProduct()
      setForm(empty)
      setBaseline(structuredClone(empty))
      selectInUrl(null)
      await load()
      setTone('success')
      setMessage('Товар в корзине. Опубликуйте каталог для обновления сайта.')
      setSavedFlash(false)
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      setTone('error')
      setMessage(err.body?.error?.message || err.message)
    } finally {
      setBusy(false)
    }
  }

  function imageFor(payload?: ProductPayload) {
    if (!payload) return undefined
    if (siteKey === 'evobox') {
      const path = payload.image || payload.images?.[0]
      return isEvoboxImage(path) ? storefrontUrl(site.origins.production, path)?.href : undefined
    }
    const ref = payload.gallery?.[0]
    if (ref) {
      const asset = mediaAssets.find((item) => item.id === ref.asset_id)
      const version = asset?.versions.find((item) => item.id === ref.version_id)
      const variant = version?.variants.find((item) => item.name === ref.variant)
      if (variant?.url) return variant.url
    }
    return payload.image || payload.images?.[0]
  }

  function categoryLabel(payload?: ProductPayload) {
    if (!payload?.category) return 'Без категории'
    return names.get(payload.category) || payload.category
  }

  function subcategoryLabel(payload?: ProductPayload) {
    if (!payload?.subcategory) return ''
    return (
      categories
        .find((category) => category.id === payload.category)
        ?.subcategories.find((subcategory) => subcategory.id === payload.subcategory)
        ?.name || ''
    )
  }

  async function moveProduct(from: number, to: number) {
    if (busy || publishing || inlineSavingRef.current || from === to || !filtered[to]) return
    const visible = entries.filter(item => item.website_visible)
    // Keep products outside the current category/search in their original slots.
    const subset = new Set(filtered.map(item => item.id))
    const moved = [...filtered]
    moved.splice(to, 0, ...moved.splice(from, 1))
    let next = 0
    const ordered = visible.map(item => subset.has(item.id) ? moved[next++] : item)
    setBusy(true)
    setMessage('')
    try {
      await apiFetch(siteApiPath(siteKey, '/products/order'), {
        method: 'POST',
        body: JSON.stringify({
          expected_ids: visible.map(item => item.id),
          ordered_ids: ordered.map(item => item.id),
        }),
      })
      setEntries(current => {
        const byId = new Map(current.map(item => [item.id, item]))
        let index = 0
        return current.map(item => subset.has(item.id) ? byId.get(moved[index++].id)! : item)
      })
      setCurrentPage(Math.floor(to / PAGE_SIZE))
      setTone('success')
      setMessage('Порядок сохранён для следующей публикации.')
    } catch (error) {
      setTone('error')
      setMessage((error as { status?: number }).status === 409
        ? 'Состав или порядок товаров изменился. Обновите страницу и повторите перемещение.'
        : 'Не удалось сохранить порядок товаров. Повторите попытку.')
    } finally {
      setBusy(false)
    }
  }

  const currentIndex = entry ? filtered.findIndex((item) => item.id === entry.id) : -1
  const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE))
  const visiblePage = Math.min(currentPage, pageCount - 1)
  const visibleEntries = filtered.slice(
    visiblePage * PAGE_SIZE,
    (visiblePage + 1) * PAGE_SIZE,
  )
  const releaseIsActive = Boolean(
    latestRelease && ACTIVE_RELEASE_STATUSES.has(latestRelease.status),
  )
  const releaseMatchesCurrent = catalogMatchesRelease(
    entries,
    taxonomyRevisionId,
    latestRelease,
  )
  const needsPublish =
    dirty ||
    !latestRelease ||
    latestRelease.status !== 'succeeded' ||
    !releaseMatchesCurrent
  const publishStatus = releaseCheckLoading
    ? 'Проверяем публикацию…'
    : releaseCheckError
      ? 'Не удалось проверить публикацию'
      : releaseIsActive
        ? <CatalogProgress />
        : latestRelease?.status === 'failed'
          ? 'Последняя публикация завершилась с ошибкой'
          : latestRelease?.status === 'unknown'
            ? 'Нужно проверить публикацию'
            : !latestRelease
              ? 'Каталог ещё не публиковали'
              : needsPublish
                ? 'Есть изменения к публикации'
                : 'Нет новых изменений к публикации'

  useEffect(() => {
    setCurrentPage(0)
  }, [filter, categoryFilter, visibilityFilter, sortOrder, viewMode])

  useEffect(() => {
    setCurrentPage((page) => Math.min(page, pageCount - 1))
  }, [pageCount])

  function changePage(page: number) {
    const nextPage = Math.max(0, Math.min(pageCount - 1, page))
    if (nextPage === visiblePage) return
    shouldScrollToPageRef.current = true
    setCurrentPage(nextPage)
  }

  useEffect(() => {
    if (!shouldScrollToPageRef.current) return
    shouldScrollToPageRef.current = false
    productListRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }, [visiblePage])

  async function retryLatestReleaseCheck() {
    setReleaseCheckLoading(true)
    setReleaseCheckError('')
    try {
      await refreshLatestRelease()
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      setReleaseCheckError(
        err.body?.error?.message || err.message || 'Не удалось проверить публикацию.',
      )
    } finally {
      setReleaseCheckLoading(false)
    }
  }

  async function publishCatalog() {
    if (
      publishing ||
      busy ||
      inlineSavingRef.current ||
      editingPriceId ||
      releaseCheckLoading ||
      releaseCheckError ||
      !needsPublish
    ) {
      return
    }
    if (!window.confirm(publishConfirmMessage('catalog'))) return
    setPublishing(true)
    setPublishError('')
    try {
      if (dirty && !(await saveDraft(form))) return
      const release = await publishStream(siteKey, 'catalog')
      setLatestRelease(release)
    } catch (error) {
      const err = error as Error & { body?: ApiError }
      setPublishError(
        err.body?.error?.message || err.message || 'Не удалось отправить каталог на сайт.',
      )
    } finally {
      setPublishing(false)
    }
  }

  return (
    <Panel>
      {officeDialog && bindings && <OfficeCatalog siteKey={siteKey} bindings={bindings}
        {...officeDialog} categories={categoryOptions} photos={photoOptions}
        linkedCodes={Object.values(controls).flatMap(c => c.source_card?.site_key === 'worldcashbox' ? [c.source_card.product_id] : [])}
        onClose={() => {
          setOfficeDialog(null)
          void fetchBindings(siteKey, site.org_id).then(setBindings)
        }}
        onComplete={async code => {
          await load(code)
          selectInUrl(code)
          setOfficeDialog(null)
          setTone('success')
          setMessage('Черновик витрины обновлён. Для публикации нужен отдельный выпуск.')
        }} />}
      {!visibilityOnly && !bindings && catalogLoadState === 'ready' && <StatusBanner tone="warning">
        Связь с товарами организации недоступна. Видимость можно менять. Общие поля карточек временно защищены.
        <button type="button" className="btn btn-ghost"
          onClick={() => void fetchBindings(siteKey, site.org_id).then(setBindings)}>Повторить</button>
      </StatusBanner>}
      <div className={styles.toolbar}>
        <input
          className="input"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
          placeholder="Поиск по товарам"
          aria-label="Поиск по товарам"
        />
        <Select
          value={categoryFilter}
          onChange={setCategoryFilter}
          options={[{ value: '', label: 'Все категории' }, ...categoryOptions]}
          placeholder={catalogLoadState === 'loading' ? 'Загружаем категории…' : 'Все категории'}
          aria-label="Фильтр по категории"
          className={styles.categorySelect}
          disabled={catalogLoadState !== 'ready'}
        />
        <Select
          value={visibilityFilter}
          onChange={(value) => {
            if (sortOrder === 'website' && value !== 'visible') setSortOrder('name')
            setVisibilityFilter(value as 'all' | 'visible' | 'hidden')
          }}
          options={[
            { value: 'all', label: 'Все товары' },
            { value: 'visible', label: 'На сайте' },
            { value: 'hidden', label: 'Скрытые' },
          ]}
          aria-label="Фильтр по видимости"
          className={styles.visibilitySelect}
        />
        <Select
          value={sortOrder}
          onChange={(value) => {
            if (value === 'website') {
              setVisibilityFilter('visible')
              setViewMode('table')
            }
            setSortOrder(value as SortOrder)
          }}
          options={[
            { value: 'website', label: 'Порядок на сайте' },
            { value: 'name', label: 'По названию' },
            { value: 'price-asc', label: 'Сначала дешевле' },
            { value: 'price-desc', label: 'Сначала дороже' },
          ]}
          aria-label="Сортировка товаров"
          className={styles.sortSelect}
        />
        {!visibilityOnly && sortOrder !== 'website' ? <div className={styles.viewToggle} role="group" aria-label="Вид каталога">
          <button
            type="button"
            className={viewMode === 'table' ? styles.viewActive : ''}
            aria-pressed={viewMode === 'table'}
            onClick={() => setViewMode('table')}
          >
            Таблица
          </button>
          <button
            type="button"
            className={viewMode === 'cards' ? styles.viewActive : ''}
            aria-pressed={viewMode === 'cards'}
            onClick={() => setViewMode('cards')}
          >
            Карточки
          </button>
        </div> : null}
        {!visibilityOnly && <div className={styles.addActions}>
          {bindings?.can_edit && <button className="btn btn-primary" type="button"
            disabled={busy || dirty || publishing || !!inlineSavingId} onClick={() => setOfficeDialog({})}>
            Добавить из Office
          </button>}
          <button type="button" className="btn btn-ghost"
            onClick={event => bindings?.can_edit ? setOfficeDialog({create: true}) : createDraft(event.currentTarget)}
            disabled={busy || dirty || publishing || !!inlineSavingId || catalogLoadState !== 'ready'}>
            {bindings?.can_edit ? 'Новый товар в Office' : 'Новый товар'}
          </button>
        </div>}
      </div>

      {message && !drawerOpen ? <StatusBanner tone={tone}>{message}</StatusBanner> : null}

      {selectedIds.size > 0 ? (
        <div className={styles.bulkBar}>
          <span>Выбрано {formatProductCount(selectedIds.size)}</span>
          <button type="button" className="btn btn-ghost" onClick={toggleFilteredSelection}>
            {allFilteredSelected ? 'Снять выбор с результатов' : 'Выбрать все результаты'}
          </button>
          <label className={styles.bulkAction}>
            <span>Действие</span>
            <Select
              value={visibilityAction}
              onChange={(value) => setVisibilityAction(value as 'show' | 'hide' | 'allow' | 'deny')}
              options={[
                { value: 'hide', label: 'Скрыть с сайта' },
                { value: 'show', label: 'Показывать на сайте' },
                ...(!visibilityOnly ? [
                  { value: 'allow', label: 'Разрешить под заказ' },
                  { value: 'deny', label: 'Запретить под заказ' },
                ] : []),
              ]}
              aria-label="Действие для выбранных товаров"
            />
          </label>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || dirty}
            onClick={() => void updateWebsiteVisibility()}
          >
            Применить
          </button>
          <button
            type="button"
            className="btn btn-ghost"
            disabled={busy}
            onClick={() => setSelectedIds(new Set())}
          >
            Снять выбор
          </button>
        </div>
      ) : null}

      <div className={styles.resultsHead}>
        <span>
          {catalogLoadState === 'loading'
            ? 'Загружаем товары…'
            : catalogLoadState === 'error'
              ? 'Каталог недоступен'
              : formatProductCount(filtered.length)}
        </span>
        <div className={styles.publishControls}>
          {!visibilityOnly && <button className="btn btn-ghost" type="button"
            disabled={busy || dirty || publishing}
            onClick={() => router.push(siteAppPath(siteKey, '/products?view=placements'))}>
            Размещения
          </button>}
          {bindings?.can_edit && !visibilityOnly && <button type="button" className="btn btn-ghost"
            disabled={busy || dirty || publishing || !!inlineSavingId} onClick={event => createDraft(event.currentTarget)}>
            Создать только на сайте
          </button>}
          {!visibilityOnly && <button className="btn btn-ghost" type="button" aria-expanded={trashOpen}
            onClick={() => setTrashOpen(!trashOpen)}>Корзина ({trash.length})</button>}
          {!visibilityOnly && siteKey === 'worldcashbox' ? (
            <div className={styles.sbisImport}>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => void startSbisImport()}
                disabled={
                  busy || dirty || publishing || sbisImportStarting || sbisImportStatus?.status === 'running'
                }
              >
                {sbisImportStarting
                  ? 'Запускаем…'
                  : sbisImportStatus?.status === 'running'
                    ? 'Импорт…'
                    : 'Обновить из СБИС'}
              </button>
              {sbisImportStatus?.status === 'running' ? (
                <div className={styles.sbisImportProgress} role="status" aria-live="polite">
                  <span>
                    Импорт {Math.round(Math.max(0, Math.min(100, sbisImportStatus.percent)))}%
                  </span>
                  <progress
                    value={Math.max(0, Math.min(100, sbisImportStatus.percent))}
                    max={100}
                    aria-label="Импорт из СБИС"
                  />
                </div>
              ) : null}
              {sbisImportStatus?.status === 'done' ? (
                <span className={styles.sbisImportStatus} role="status" aria-live="polite">
                  {formatSbisImportSummary(sbisImportStatus)}
                </span>
              ) : null}
            </div>
          ) : null}
          <span
            className={styles.publishStatus}
            data-state={
              releaseCheckLoading
                ? 'checking'
                : releaseCheckError || latestRelease?.status === 'failed'
                  ? 'error'
                  : needsPublish
                    ? 'changed'
                    : 'current'
            }
            role="status"
            aria-live="polite"
          >
            {publishStatus}
          </span>
          {releaseCheckError ? (
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => void retryLatestReleaseCheck()}
              disabled={releaseCheckLoading}
            >
              Проверить снова
            </button>
          ) : null}
          {needsPublish && !releaseCheckLoading && !releaseCheckError && !releaseIsActive ? (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void publishCatalog()}
              disabled={busy || publishing}
            >
              {publishing
                ? <CatalogProgress />
                : latestRelease?.status === 'failed' || latestRelease?.status === 'unknown'
                  ? 'Опубликовать снова'
                  : latestRelease
                    ? 'Опубликовать изменения'
                    : 'Опубликовать каталог'}
            </button>
          ) : null}
        </div>
      </div>

      {sortOrder === 'website' && (
        <p>Меняйте позицию стрелками или введите номер и нажмите Enter. Позиции считаются в текущем списке. Изменения сохраняются автоматически.</p>
      )}
      {publishError ? <StatusBanner tone="error">{publishError}</StatusBanner> : null}
      {!visibilityOnly && siteKey === 'worldcashbox' && <div className={styles.controlRow}>
        {admin && <SelectField label="СБИС по умолчанию" value={defaultMode} options={modes}
          disabled={busy || dirty || sbisImportStatus?.status === 'running'} onChange={mode => void changeDefault(mode)} />}
        {(reviewOnly || pendingIds.size > 0) && <button className="btn btn-ghost" type="button"
          aria-pressed={reviewOnly} onClick={() => { setReviewOnly(!reviewOnly); setCurrentPage(0) }}>
          {reviewOnly ? 'Все товары' : 'На согласовании (' + pendingIds.size + ')'}</button>}
      </div>}
      {trashOpen && !visibilityOnly && <section className={styles.controlBox}>
        <strong>Корзина</strong>
        <span>После восстановления товар останется скрытым. Связь между витринами нужно настроить заново.</span>
        {!trash.length && <span>Корзина пуста</span>}
        {trash.map(([id, row]) => <div key={id} className={styles.controlRow}>
          <span>{row.name} · {row.key.slice(8)} · {new Date(row.archived!).toLocaleDateString('ru-RU')}</span>
          <button type="button" className="btn btn-ghost" disabled={busy || dirty}
            onClick={() => void manage(id, 'restore')}>Восстановить</button>
          {admin && <button type="button" className="btn btn-ghost" disabled={busy || dirty}
            onClick={() => void manage(id, 'purge')}>Удалить навсегда</button>}
        </div>)}
      </section>}
      {sbisImportStatus?.status === 'error' ? (
        <StatusBanner tone="error">
          {sbisImportStatus.phase === 'interrupted' ? sbisImportStatus.message :
            sbisImportStatus.error || sbisImportStatus.message || 'Импорт из СБИС завершился с ошибкой.'}
        </StatusBanner>
      ) : null}
      {sbisImportError ? <StatusBanner tone="error">{sbisImportError}</StatusBanner> : null}

      {catalogLoadState === 'loading' ? (
        <div className={styles.loadingState} role="status" aria-live="polite">
          <strong>Проверяем наличие товаров…</strong>
          <div className={styles.loadingRows} aria-hidden="true">
            {Array.from({ length: 5 }, (_, index) => (
              <div className={styles.loadingRow} key={index}>
                <span />
                <span />
                <span />
              </div>
            ))}
          </div>
        </div>
      ) : catalogLoadState === 'error' ? (
        <div className={styles.emptyState}>
          <strong>Не удалось загрузить каталог</strong>
          <span>Проверьте подключение и попробуйте ещё раз.</span>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              setMessage('')
              void load(selectedParam || undefined, true).catch((error: Error & { body?: ApiError }) => {
                setTone('error')
                setMessage(error.body?.error?.message || error.message)
              })
            }}
          >
            Повторить загрузку
          </button>
        </div>
      ) : filtered.length === 0 ? (
        <div className={styles.emptyState}>
          <strong>{entries.length === 0 ? 'В каталоге пока нет товаров' : 'Товары не найдены'}</strong>
          <span>
            {entries.length === 0
              ? 'Создайте первую карточку товара.'
              : 'Измените запрос или выберите другую категорию.'}
          </span>
          {entries.length === 0 ? (
            <button
              type="button"
              className="btn btn-primary"
              onClick={(event) => bindings?.can_edit ? setOfficeDialog({create: true}) : createDraft(event.currentTarget)}
            >
              {bindings?.can_edit ? "Новый товар в Office" : "Новый товар"}
            </button>
          ) : null}
        </div>
      ) : visibilityOnly || viewMode === 'table' ? (
        <div
          ref={productListRef}
          className={styles.tableScroll}
          role="region"
          aria-label="Товары в таблице"
          tabIndex={0}
        >
          <CatalogTable selection={
                  <OfficeCheckbox
                    checked={allFilteredSelected}
                    indeterminate={someFilteredSelected}
                    onChange={toggleFilteredSelection}
                    disabled={busy || filteredProductIds.length === 0}
                    aria-label="Выбрать все результаты"
                  />
          } openColumn={!visibilityOnly}>
              {visibleEntries.map((item, offset) => {
                const position = visiblePage * PAGE_SIZE + offset
                const payload = item.current_revision?.payload
                if (!payload) return null
                return (
                  <tr
                    key={item.id}
                    tabIndex={visibilityOnly ? undefined : 0}
                    aria-label={visibilityOnly ? undefined : 'Открыть товар ' + (payload.name || payload.id)}
                    onClick={visibilityOnly ? undefined : (event) => void select(item, event.currentTarget)}
                    onKeyDown={(event) => {
                      if (visibilityOnly || event.target !== event.currentTarget) return
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault()
                        void select(item, event.currentTarget)
                      }
                    }}
                    className={visibilityOnly ? styles.visibilityRow : entry?.id === item.id ? styles.activeRow : ''}
                  >
                    <td
                      className={styles.checkboxColumn}
                      onClick={(event) => event.stopPropagation()}
                    >
                      <OfficeCheckbox
                        checked={selectedIds.has(payload.id)}
                        onChange={(checked) => toggleProductSelection(payload.id, checked)}
                        disabled={busy}
                        aria-label={'Выбрать ' + (payload.name || payload.id)}
                      />
                    </td>
                    <td>
                      <div className={styles.productIdentity}>
                        <ProductImage src={imageFor(payload)} name={payload.name} small />
                        <span>
                          <strong>{payload.name || 'Без названия'}</strong>
                          <small>{payload.id}</small>
                          {sortOrder === 'website' && (
                            <span className={styles.orderControls} onClick={event => event.stopPropagation()}>
                              <button type="button" aria-label={'Поднять ' + payload.name}
                                disabled={busy || publishing || !!inlineSavingId || position === 0}
                                onClick={() => void moveProduct(position, position - 1)}>↑</button>
                              <input key={position} type="number" min={1} max={filtered.length}
                                aria-label={'Позиция в списке для ' + payload.name}
                                disabled={busy || publishing || !!inlineSavingId}
                                defaultValue={position + 1}
                                onKeyDown={event => {
                                  if (event.key === 'Escape') event.currentTarget.value = String(position + 1)
                                  if (event.key === 'Enter' || event.key === 'Escape') event.currentTarget.blur()
                                }}
                                onBlur={event => {
                                  const target = event.currentTarget.valueAsNumber - 1
                                  event.currentTarget.value = String(position + 1)
                                  if (Number.isInteger(target)) void moveProduct(position, target)
                                }} />
                              <button type="button" aria-label={'Опустить ' + payload.name}
                                disabled={busy || publishing || !!inlineSavingId || position === filtered.length - 1}
                                onClick={() => void moveProduct(position, position + 1)}>↓</button>
                            </span>
                          )}
                          {payload.description ? (
                            <small className={styles.descriptionPreview}>
                              {payload.description}
                            </small>
                          ) : null}
                        </span>
                      </div>
                    </td>
                    <td
                      className={styles.inlineCell}
                      onClick={(event) => event.stopPropagation()}
                      onKeyDown={(event) => event.stopPropagation()}
                    >
                      {visibilityOnly ? categoryLabel(payload) : <Select
                        value={payload.category}
                        onChange={(value) =>
                          void updateInlineProduct(item, {
                            ...payload,
                            category: value,
                            subcategory: undefined,
                          })
                        }
                        options={
                          categoryOptions.some((option) => option.value === payload.category)
                            ? categoryOptions
                            : [
                                {
                                  value: payload.category,
                                  label: categoryLabel(payload),
                                },
                                ...categoryOptions,
                              ]
                        }
                        aria-label={'Категория товара ' + (payload.name || payload.id)}
                        className={styles.inlineSelect}
                        disabled={busy || inlineSavingId !== null || catalogLoadState !== 'ready'}
                      />}
                      {subcategoryLabel(payload) ? (
                        <small className={styles.subcategory}>{subcategoryLabel(payload)}</small>
                      ) : null}
                    </td>
                    <td
                      className={`${styles.priceCell} ${styles.inlineCell}`}
                      onClick={(event) => event.stopPropagation()}
                      onKeyDown={(event) => event.stopPropagation()}
                    >
                      {visibilityOnly ? productPrice(payload.price) : bindings?.items[item.id] || item.entry_key.startsWith('product:office-') || !bindings ? (
                        <button className="btn btn-ghost" type="button" disabled={busy || !!inlineSavingId}
                          onClick={event => void select(item, event.currentTarget)}>
                          {productPrice(payload.price)}{bindings?.items[item.id]?.pending ? ' · Обновить' : ''}
                        </button>
                      ) : controls[item.id]?.source ? (
                        <span title="Цена из основной карточки">{productPrice(payload.price)}</span>
                      ) : editingPriceId === item.id ? (
                        <input
                          ref={priceInputRef}
                          className={styles.inlinePriceInput}
                          type="text"
                          inputMode="decimal"
                          value={priceDraft}
                          aria-label={'Цена товара ' + (payload.name || payload.id)}
                          disabled={inlineSavingId !== null}
                          onChange={(event) => setPriceDraft(event.target.value)}
                          onBlur={() => {
                            if (cancelPriceEditRef.current) {
                              cancelPriceEditRef.current = false
                              return
                            }
                            void saveInlinePrice(item, priceDraft)
                          }}
                          onKeyDown={(event) => {
                            if (event.key === 'Enter') {
                              event.preventDefault()
                              event.currentTarget.blur()
                            }
                            if (event.key === 'Escape') {
                              event.preventDefault()
                              cancelPriceEditRef.current = true
                              setEditingPriceId(null)
                            }
                          }}
                        />
                      ) : (
                        <button
                          type="button"
                          className={styles.inlineValue}
                          disabled={busy || inlineSavingId !== null}
                          onClick={() => {
                            setPriceDraft(payload.price === undefined ? '' : String(payload.price))
                            setEditingPriceId(item.id)
                          }}
                          aria-label={'Изменить цену товара ' + (payload.name || payload.id)}
                        >
                          {inlineSavingId === item.id ? 'Сохраняем…' : productPrice(payload.price)}
                        </button>
                      )}
                    </td>
                    <td
                      className={styles.inlineCell}
                      onClick={(event) => event.stopPropagation()}
                      onKeyDown={(event) => event.stopPropagation()}
                    >
                      <Select
                        value={item.website_visible ? 'visible' : 'hidden'}
                        onChange={(value) => void updateInlineVisibility(item, value === 'visible')}
                        options={PRODUCT_VISIBILITY_OPTIONS}
                        aria-label={'Видимость товара ' + (payload.name || payload.id)}
                        className={styles.inlineSelect}
                        disabled={busy || inlineSavingId !== null}
                      />
                    </td>
                    {!visibilityOnly ? <td className={styles.arrowColumn}>
                      <ArrowIcon direction="right" />
                    </td> : null}
                  </tr>
                )
              })}
          </CatalogTable>
        </div>
      ) : (
        <div ref={productListRef} className={styles.cardGrid}>
          {visibleEntries.map((item) => {
            const payload = item.current_revision?.payload
            if (!payload) return null
            return (
              <article key={item.id} className={styles.productCard}>
                <div
                  className={styles.cardCheckbox}
                  onClick={(event) => event.stopPropagation()}
                >
                  <OfficeCheckbox
                    checked={selectedIds.has(payload.id)}
                    onChange={(checked) => toggleProductSelection(payload.id, checked)}
                    disabled={busy}
                    aria-label={'Выбрать ' + (payload.name || payload.id)}
                  />
                </div>
                <button
                  type="button"
                  className={styles.cardOpen}
                  onClick={(event) => void select(item, event.currentTarget)}
                  disabled={busy}
                >
                  <ProductImage src={imageFor(payload)} name={payload.name} />
                  <span className={styles.cardBody}>
                    <span className={styles.cardTitle}>{payload.name || 'Без названия'}</span>
                    <span className={styles.cardMeta}>
                      {categoryLabel(payload)}
                      {subcategoryLabel(payload) ? ' / ' + subcategoryLabel(payload) : ''}
                    </span>
                    {payload.description ? (
                      <span className={styles.cardDescription}>{payload.description}</span>
                    ) : null}
                    {payload.features?.length ? (
                      <span className={styles.cardFeatures}>
                        {payload.features.slice(0, 2).join(', ')}
                      </span>
                    ) : null}
                    <span className={styles.cardPrice}>{productPrice(payload.price)}</span>
                    <span className={item.website_visible ? styles.visible : styles.hidden}>
                      {item.website_visible ? 'На сайте' : 'Скрыт'}
                    </span>
                  </span>
                </button>
              </article>
            )
          })}
        </div>
      )}

      {catalogLoadState === 'ready' && filtered.length > PAGE_SIZE ? (
        <nav className={styles.pagination} aria-label="Страницы каталога">
          <span>
            Страница {PRODUCT_NUMBER_FORMATTER.format(visiblePage + 1)} из{' '}
            {PRODUCT_NUMBER_FORMATTER.format(pageCount)}
          </span>
          <div>
            <button
              type="button"
              className={styles.pageButton}
              aria-label="Предыдущая страница"
              disabled={visiblePage === 0}
              onClick={() => changePage(visiblePage - 1)}
            >
              <ArrowIcon direction="left" />
            </button>
            <button
              type="button"
              className={styles.pageButton}
              aria-label="Следующая страница"
              disabled={visiblePage >= pageCount - 1}
              onClick={() => changePage(visiblePage + 1)}
            >
              <ArrowIcon direction="right" />
            </button>
          </div>
        </nav>
      ) : null}

      {!visibilityOnly && drawerOpen ? (
        <div className={styles.drawerLayer}>
          <button
            type="button"
            className={styles.backdrop}
            aria-label="Закрыть карточку товара"
            onClick={() => void closeDrawer()}
            disabled={busy}
          />
          <aside
            ref={drawerRef}
            className={styles.drawer}
            role="dialog"
            aria-modal="true"
            aria-labelledby="product-drawer-title"
          >
            <header className={styles.drawerHeader}>
              <div className={styles.drawerHeading}>
                <h2 id="product-drawer-title">
                  {entry ? form.name || form.id : 'Новый товар'}
                </h2>
              </div>
              <div className={styles.drawerActions}>
                <button
                  type="button"
                  className={styles.iconButton}
                  aria-label="Предыдущий товар"
                  disabled={busy || currentIndex <= 0}
                  onClick={() => void moveSelection(-1)}
                >
                  <ArrowIcon direction="left" />
                </button>
                <button
                  type="button"
                  className={styles.iconButton}
                  aria-label="Следующий товар"
                  disabled={busy || currentIndex < 0 || currentIndex >= filtered.length - 1}
                  onClick={() => void moveSelection(1)}
                >
                  <ArrowIcon direction="right" />
                </button>
                <button
                  ref={closeButtonRef}
                  type="button"
                  className={styles.iconButton}
                  aria-label="Закрыть карточку"
                  disabled={busy}
                  onClick={() => void closeDrawer()}
                >
                  <CloseIcon />
                </button>
              </div>
            </header>

            <form
              className={styles.drawerBody}
              onSubmit={(event) => event.preventDefault()}
            >
              {message && !validationMessage ? (
                <div className={styles.drawerNotice}>
                  <StatusBanner tone={tone}>{message}</StatusBanner>
                </div>
              ) : null}
              {entry && <section className={styles.controlBox}>
                <label className={styles.controlRow}>
                  <OfficeCheckbox checked={entry.website_visible} disabled={busy || dirty || !!inlineSavingId}
                    onChange={checked => void updateInlineVisibility(entry, checked)} />
                  Выбрать для следующего выпуска
                </label>
                {shared && (binding && bindings?.can_edit ? <>
                  {binding.pending && <span>У товара организации есть изменения для этой витрины.</span>}
                  <button type="button" className="btn btn-ghost" disabled={busy || dirty || !!inlineSavingId}
                    onClick={() => setOfficeDialog({productId: binding.product_id, revision: entry.current_revision?.id})}>
                    Изменить общие поля товара
                  </button>
                </> : <span>Общие поля недоступны. Проверьте подключение и права на модуль «Товары».</span>)}
              </section>}
              {!entry ? (
                <Field
                  label="Код товара"
                  value={form.id}
                  onChange={(value) =>
                    changeForm((current) => ({ ...current, id: value }))
                  }
                />
              ) : null}
              {validationMessage ? (
                <div className={styles.formValidation}>
                  <StatusBanner tone="warning">{validationMessage}</StatusBanner>
                </div>
              ) : null}
              <Field
                label="Название"
                value={form.name}
                disabled={shared || Boolean(control?.source)}
                onChange={(value) =>
                  changeForm((current) => ({ ...current, name: value }))
                }
              />
              <SelectField
                label="Категория"
                value={form.category}
                onChange={(value) =>
                  changeForm((current) => ({
                    ...current,
                    category: value,
                    subcategory: undefined,
                  }))
                }
                options={categoryOptions}
                placeholder={
                  catalogLoadState !== 'ready'
                    ? 'Загружаем категории…'
                    : categoryOptions.length
                      ? 'Выберите категорию'
                      : 'Нет доступных категорий'
                }
                disabled={busy || catalogLoadState !== 'ready' || categoryOptions.length === 0}
              />
              <SelectField
                label="Подкатегория"
                value={form.subcategory || ''}
                onChange={(value) =>
                  changeForm((current) => ({
                    ...current,
                    subcategory: value || undefined,
                  }))
                }
                options={subcategoryOptions}
                placeholder={
                  !form.category
                    ? 'Сначала выберите категорию'
                    : subcategoryOptions.length
                      ? 'Не указана'
                      : 'Нет подкатегорий'
                }
                disabled={!form.category || busy || subcategoryOptions.length === 0}
              />
              <Field
                label="Цена"
                type="number"
                disabled={shared || Boolean(control?.source)}
                min={0}
                step="any"
                value={form.price === undefined ? '' : String(form.price)}
                onChange={(value) => {
                  const normalized = value.trim()
                  changeForm((current) => ({
                    ...current,
                    price: normalized === '' ? undefined : Number(normalized),
                  }))
                }}
              />
              {entry && control && !shared && !control.source && siteKey === 'worldcashbox' && form.sbisId && (
                <section className={styles.controlBox}>
                  <SelectField label="Обмен со СБИС" value={control.mode ?? 'inherit'} disabled={busy || dirty}
                    options={[{ value: 'inherit', label: 'Как в каталоге · ' + modes.find(m => m.value === defaultMode)?.label }, ...modes]}
                    onChange={mode => {
                      if (!Object.keys(control.pending ?? {}).length || window.confirm('Сбросить предложения СБИС при смене режима?'))
                        void manage(entry.id, mode === 'inherit' ? 'inherit' : 'mode', mode === 'inherit' ? {} : { mode })
                    }} />
                  {(control.mode ?? defaultMode) === 'review' && Object.entries(control.pending ?? {}).map(([field, value]) => (
                    <div className={styles.controlRow} key={field}>
                      <span>{fieldNames[field]} · CMS {displayValue(form[field as keyof ProductPayload])}
                        {' · '}СБИС {displayValue(value)} · ранее {displayValue(control.base?.[field])}</span>
                      <button type="button" className="btn btn-ghost" disabled={busy || dirty}
                        onClick={() => void manage(entry.id, 'accept', { field })}>Принять</button>
                      <button type="button" className="btn btn-ghost" disabled={busy || dirty}
                        onClick={() => void manage(entry.id, 'reject', { field })}>Оставить в CMS</button>
                    </div>
                  ))}
                </section>
              )}
              {form.category !== 'services' && <section className={styles.controlBox}>
                <strong>Наличие и продажи</strong>
                {control?.source && <span>Настройки и остаток берутся из основной карточки.</span>}
                <Field label="Остаток" type="number" min={0} step="any"
                  disabled={shared || Boolean(control?.source || (form.sbisId && (control?.mode ?? defaultMode) === 'stock'))}
                  value={String(form.stock ?? '')}
                  onChange={v => changeForm(current => ({ ...current, stock: v ? Number(v) : undefined,
                    stockUpdatedAt: undefined, inStock: v ? Number(v) > 0 : undefined }))} />
                <label className={styles.controlRow}>
                  <OfficeCheckbox checked={form.sales?.backorder !== false} disabled={Boolean(control?.source)}
                    onChange={() => changeForm(c => ({ ...c, sales: { ...c.sales, backorder: c.sales?.backorder === false } }))} />
                  Разрешить продажу под заказ, если остаток нулевой или неизвестен
                </label>
                {form.sales?.backorder !== false && <Field label="Срок поставки под заказ (необязательно)"
                  value={form.sales?.leadTime ?? ''} disabled={Boolean(control?.source)}
                  onChange={v => changeForm(c => ({ ...c, sales: { ...c.sales, leadTime: v.slice(0, 80) } }))} />}
                <label className={styles.controlRow}>
                  <OfficeCheckbox checked={Boolean(form.sales?.showQuantity)} disabled={Boolean(control?.source)}
                    onChange={() => changeForm(c => ({ ...c, sales: { ...c.sales, showQuantity: !c.sales?.showQuantity } }))} />
                  Показывать количество на сайте
                </label>
              </section>}
              {entry && !shared && control && (canLink || control.source || Boolean(control.linked_sites?.length)) && <section className={styles.controlBox}>
                {control.source ? <>
                  {control.source_card ? <Link href={siteAppPath(control.source_card.site_key,
                    '/products?id=' + encodeURIComponent(control.source_card.product_id))}>
                    Основная карточка · {control.source_card.name} · {control.source_card.product_id}
                  </Link> : <span>Товар связан с основной карточкой.</span>}
                  {canLink && <button className="btn btn-ghost" type="button" disabled={busy || dirty}
                    onClick={() => {
                      if (window.confirm('Отвязать товар? Текущие значения сохранятся, синхронизация с основной карточкой прекратится.'))
                        void manage(entry.id, 'unlink')
                    }}>Отвязать товар</button>}
                </> : control.linked_sites?.length ? (
                  <span>Основная карточка для сайтов {control.linked_sites.join(', ')}</span>
                ) : canLink ? <SourcePicker key={entry.id} siteKey={siteKey} disabled={busy || dirty}
                  name={form.name} price={productPrice(form.price)}
                  onLink={row => void manage(entry.id, 'link', {source: row.id, source_revision: row.revision})} /> : null}
              </section>}
              {siteKey === 'evobox' && form.storefront && (
                <>
                  <Field label="Краткое описание" multiline value={form.storefront.evobox.shortDescription}
                    onChange={shortDescription => updateEvo({ shortDescription })} />
                  <Field label="Пояснение к цене" value={form.storefront.evobox.priceNote ?? ''}
                    onChange={priceNote => updateEvo({ priceNote })} />
                  <SelectField label="Статус модели" value={form.storefront.evobox.status}
                    options={[{ value: 'current', label: 'Актуальная' }, { value: 'archive', label: 'Архивная' },
                      { value: 'discontinued', label: 'Снята с производства' }]}
                    onChange={status => updateEvo({ status })} />
                  <Field label="Комментарий к статусу" value={form.storefront.evobox.statusNote ?? ''}
                    onChange={statusNote => updateEvo({ statusNote })} />
                </>
              )}
              <Field
                label="Описание"
                value={form.description}
                onChange={(value) =>
                  changeForm((current) => ({ ...current, description: value }))
                }
                multiline
              />

              <fieldset className={styles.features}>
                <legend>Особенности</legend>
                {form.features.map((feature, index) => (
                  <div className={styles.featureRow} key={'feature-' + index}>
                    <input
                      className="input"
                      value={feature}
                      aria-label={'Особенность ' + (index + 1)}
                      onChange={(event) =>
                        changeForm((current) => ({
                          ...current,
                          features: current.features.map((item, itemIndex) =>
                            itemIndex === index ? event.target.value : item,
                          ),
                        }))
                      }
                    />
                    <button
                      type="button"
                      className={styles.removeFeature}
                      aria-label={'Удалить особенность ' + (index + 1)}
                      onClick={() =>
                        changeForm((current) => ({
                          ...current,
                          features: current.features.filter(
                            (_, itemIndex) => itemIndex !== index,
                          ),
                        }))
                      }
                    >
                      <CloseIcon />
                    </button>
                  </div>
                ))}
                <button
                  type="button"
                  className={styles.addFeature}
                  onClick={() =>
                    changeForm((current) => ({
                      ...current,
                      features: [...current.features, ''],
                    }))
                  }
                  disabled={busy}
                >
                  Добавить особенность
                </button>
              </fieldset>

              {siteKey === 'evobox' ? (
                <fieldset className={styles.features}>
                  <legend>Главное фото</legend>
                  <div className={styles.photoPreview}>
                    <ProductImage src={imageFor(form)} name={form.name} />
                    <SelectField label="Фото из каталога" value={form.image || ''}
                      options={photoOptions}
                      onChange={image => changeForm(current => ({ ...current, image }))} />
                  </div>
                  <Field label="Путь к фотографии на сайте" value={form.image ?? ''}
                    onChange={image => changeForm(current => ({ ...current, image }))} />
                </fieldset>
              ) : <MediaPicker
                label="Главное фото"
                value={form.gallery?.[0] || null}
                assets={mediaAssets}
                assetsLoading={mediaLoading}
                assetsError={mediaError}
                onRetryAssets={loadMediaAssets}
                onChange={(media) =>
                  changeForm((current) => ({
                    ...current,
                    gallery: media
                      ? [
                          {
                            ...media,
                            alt:
                              media.alt ||
                              mediaAssets.find((asset) => asset.id === media.asset_id)?.title ||
                              '',
                          },
                        ]
                      : [],
                  }))
                }
              />}

              {entry ? (
                <details className="sites-support">
                  <summary>Для поддержки</summary>
                  <Field
                    label="Код товара"
                    value={form.id}
                    onChange={() => {}}
                    disabled
                  />
                </details>
              ) : null}
            </form>

            <footer className={styles.drawerFooter}>
              <span
                className={styles.saveState}
                data-state={validationMessage ? 'error' : 'default'}
                role="status"
                aria-live="polite"
              >
                {busy
                  ? 'Сохранение…'
                  : validationMessage
                    ? 'Не сохранено'
                    : dirty
                      ? 'Изменения сохраняются автоматически'
                      : savedFlash
                        ? 'Изменения сохранены'
                        : 'Автосохранение включено'}
              </span>
              <div className={styles.drawerFooterActions}>
                {!entry && dirty ? (
                  <button
                    type="button"
                    className="btn btn-ghost"
                    disabled={busy}
                    onClick={discardNewDraft}
                  >
                    Закрыть без сохранения
                  </button>
                ) : null}
                {entry ? (
                  <button
                    type="button"
                    className="btn btn-danger"
                    disabled={busy}
                    onClick={() => void archive()}
                  >
                    Удалить
                  </button>
                ) : null}
              </div>
            </footer>
          </aside>
        </div>
      ) : null}
    </Panel>
  )
}
