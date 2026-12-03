/** @type {import('next').NextConfig} */
const allowDevToken = process.env.NEXT_PUBLIC_SITES_ALLOW_DEV_TOKEN === '1'
const isProd =
  process.env.NODE_ENV === 'production' ||
  process.env.NEXT_PUBLIC_APP_ENV === 'production' ||
  process.env.APP_ENV === 'production'

if (isProd && allowDevToken) {
  throw new Error(
    'NEXT_PUBLIC_SITES_ALLOW_DEV_TOKEN=1 is forbidden in production builds',
  )
}

const nextConfig = {
  output: 'standalone',
  async redirects() {
    return [
      { source: '/:siteKey/catalog/products', destination: '/:siteKey/products', permanent: false },
      { source: '/:siteKey/catalog/categories', destination: '/:siteKey/products/categories', permanent: false },
    ]
  },
  // Cookie/auth proxy is implemented by app/backend/[...path]/route.ts
  // so httpOnly wcb_access is forwarded explicitly to the API.
}

module.exports = nextConfig
