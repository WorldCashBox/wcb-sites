import { NextRequest, NextResponse } from 'next/server'

export const runtime = 'nodejs'

const API_ORIGIN = process.env.SITES_API_ORIGIN || 'http://127.0.0.1:8001'

async function proxy(request: NextRequest, path: string[]) {
  const targetPath = path.join('/')
  const url = new URL(request.url)
  const target = `${API_ORIGIN.replace(/\/$/, '')}/${targetPath}${url.search}`

  const headers = new Headers()
  const cookie = request.headers.get('cookie')
  if (cookie) headers.set('cookie', cookie)
  const authorization = request.headers.get('authorization')
  if (authorization) headers.set('authorization', authorization)
  const contentType = request.headers.get('content-type')
  if (contentType) headers.set('content-type', contentType)
  const requestId = request.headers.get('x-request-id')
  if (requestId) headers.set('x-request-id', requestId)

  const init: RequestInit = {
    method: request.method,
    headers,
    redirect: 'manual',
  }
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    init.body = await request.arrayBuffer()
  }

  const upstream = await fetch(target, init)
  const body = await upstream.arrayBuffer()
  const responseHeaders = new Headers()
  if (upstream.headers.get('cache-control')?.includes('no-store')) {
    responseHeaders.set('cache-control', 'private, no-store')
  }
  const upstreamRequestId = upstream.headers.get('x-request-id')
  if (upstreamRequestId) responseHeaders.set('x-request-id', upstreamRequestId)
  const upstreamContentType = upstream.headers.get('content-type')
  if (upstreamContentType) responseHeaders.set('content-type', upstreamContentType)

  // Forward Set-Cookie so API logout can clear Office SSO cookies in the browser.
  const getSetCookie = (
    upstream.headers as Headers & { getSetCookie?: () => string[] }
  ).getSetCookie
  if (typeof getSetCookie === 'function') {
    for (const cookie of getSetCookie.call(upstream.headers)) {
      responseHeaders.append('set-cookie', cookie)
    }
  } else {
    const single = upstream.headers.get('set-cookie')
    if (single) responseHeaders.append('set-cookie', single)
  }

  return new NextResponse(body, {
    status: upstream.status,
    headers: responseHeaders,
  })
}

type RouteContext = { params: Promise<{ path: string[] }> }

export async function GET(request: NextRequest, context: RouteContext) {
  const { path } = await context.params
  return proxy(request, path)
}

export async function POST(request: NextRequest, context: RouteContext) {
  const { path } = await context.params
  return proxy(request, path)
}

export async function PATCH(request: NextRequest, context: RouteContext) {
  const { path } = await context.params
  if (!/^api\/v1\/sites\/[a-z0-9-]+\/leads\/[a-f0-9-]{36}$/i.test(path.join('/'))) {
    return new NextResponse(null, { status: 405 })
  }
  return proxy(request, path)
}

export async function OPTIONS(request: NextRequest, context: RouteContext) {
  const { path } = await context.params
  return proxy(request, path)
}
