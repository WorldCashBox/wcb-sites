import { NextResponse } from 'next/server'
import type { NextRequest } from 'next/server'

const OFFICE_URL = (
  process.env.NEXT_PUBLIC_OFFICE_URL || 'https://office.worldcashbox.ru'
).replace(/\/$/, '')

const ACCESS_COOKIE = process.env.SITES_ACCESS_COOKIE || 'wcb_access'

/**
 * Match Office: unauthenticated users go straight to Office login,
 * not into the CMS shell with a «Войти» banner.
 */
export function middleware(request: NextRequest) {
  // Local/dev override: in-memory Bearer UI without cookie.
  if (process.env.NEXT_PUBLIC_SITES_ALLOW_DEV_TOKEN === '1') {
    return NextResponse.next()
  }

  if (request.cookies.get(ACCESS_COOKIE)?.value) {
    return NextResponse.next()
  }

  const login = new URL(`${OFFICE_URL}/login`)
  login.searchParams.set('next', request.nextUrl.href)
  return NextResponse.redirect(login)
}

export const config = {
  matcher: [
    /*
     * Skip API proxy, Next internals, and static assets.
     */
    '/((?!backend|_next/static|_next/image|favicon.ico|brand/|.*\\..*).*)',
  ],
}
