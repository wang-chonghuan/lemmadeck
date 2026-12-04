import { createMiddleware, createStart } from '@tanstack/react-start'

// No Clerk: this app has no third-party auth layer at this stage. Kept for
// parity with the reference architecture and as the hook for request middleware.

// Canonical host (STEMROBIN-197). The product is stemrobin.com; Render still
// serves the retired lemmadeck.com domains, and every request that arrives on
// one of them is answered with a permanent redirect to the same path on the
// canonical host, so links published under the old name keep working.
const CANONICAL_HOST = 'stemrobin.com'
const RETIRED_HOSTS = new Set(['lemmadeck.com', 'www.lemmadeck.com'])

const canonicalHost = createMiddleware({ type: 'request' }).server(({ request, next }) => {
  const url = new URL(request.url)
  // Behind Render's proxy the original host is in the Host header; the parsed
  // URL can carry the internal origin instead.
  const forwarded = request.headers.get('x-forwarded-host') ?? request.headers.get('host')
  const host = (forwarded ?? url.hostname).split(':')[0].toLowerCase()
  if (!RETIRED_HOSTS.has(host)) return next()

  url.protocol = 'https:'
  url.hostname = CANONICAL_HOST
  url.port = ''
  return new Response(null, {
    status: 301,
    headers: { location: url.toString(), 'cache-control': 'no-store' },
  })
})

export const startInstance = createStart(() => ({
  requestMiddleware: [canonicalHost],
}))
