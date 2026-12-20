// Only link to the registered storefront, even when a form supplies a full URL.
export function storefrontUrl(origin: string | undefined, path?: string) {
  if (!origin || !path) return undefined
  try {
    const base = new URL(origin)
    const url = new URL(path, base.origin)
    if (base.protocol === 'https:' && url.origin === base.origin && !url.username && !url.password) {
      return url
    }
  } catch {
    return undefined
  }
}

// EVOBOX releases reference files on the storefront, including gallery images.
export function isEvoboxImage(path?: string): path is string {
  return !!path && /^\/images\/[a-zA-Z0-9_./-]+$/.test(path) && !path.includes('..')
}

export type PhotoProduct = { id: string; name: string; image?: string; images?: string[] }

export function catalogPhotos(entries: { current_revision: { payload: PhotoProduct } | null }[]) {
  return entries.flatMap(({ current_revision }) => {
    const product = current_revision?.payload
    if (!product) return []
    const paths = new Set([product.image, ...(product.images || [])].filter(isEvoboxImage))
    return Array.from(paths, (path, index) => ({
      path,
      productId: product.id,
      title: index ? product.name + ' · ' + (index + 1) : product.name,
    }))
  })
}
