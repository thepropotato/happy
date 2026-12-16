// Keeps the app's own files on the phone, so it opens at once and without a connection; shows what a computer pushes while
// the app is closed, and opens that computer's conversation when it is tapped.

importScripts('badge.js')

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()))

// ── THE APP'S OWN FILES ──

const SHELF = 'happy-app'
// A PAGE IS THE SAME FILE WHATEVER COMPUTER IT IS OPENED FOR.
const named = (url) => new URL(url).origin + new URL(url).pathname
const version = (reply) => (reply.headers.get('ETag') || reply.headers.get('Last-Modified') || '').replace(/^W\//, '')

self.addEventListener('fetch', (event) => {
  const { request } = event
  if (request.method !== 'GET' || new URL(request.url).origin !== location.origin) return
  event.respondWith((async () => {
    const shelf = await caches.open(SHELF)
    const held = await shelf.match(named(request.url))
    if (held) return held
    const reply = await fetch(request)
    if (reply.ok && !reply.redirected) event.waitUntil(shelf.put(named(request.url), reply.clone()))
    return reply
  })())
  if (request.mode === 'navigate') event.waitUntil(renew().catch(() => {}))
})

self.addEventListener('message', (event) => {
  if (event.data === 'renew') event.waitUntil(renew().catch(() => {}))
})

// LOOKS FOR A NEWER APP. THE FILES CHANGE TOGETHER OR NOT AT ALL, SINCE ONE VERSION'S PAGE CANNOT RUN ON ANOTHER'S SCRIPTS.
let renewing = null
function renew() {
  renewing = renewing || (async () => {
    const shelf = await caches.open(SHELF)
    const changed = []
    await Promise.all((await shelf.keys()).map(async ({ url }) => {
      const reply = await fetch(url, { cache: 'no-cache' })
      if (!reply.ok && reply.status !== 404) throw new Error(`${reply.status} for ${url}`)
      const held = await shelf.match(url)
      if (!reply.ok || !held || version(held) !== version(reply)) changed.push([url, reply])
    }))
    if (!changed.length) return
    for (const [url, reply] of changed) await (reply.ok ? shelf.put(url, reply) : shelf.delete(url))
    for (const page of await self.clients.matchAll({ type: 'window' })) page.postMessage('renewed')
  })().finally(() => (renewing = null))
  return renewing
}

// ── NOTIFICATIONS ──

// AN ANSWER ALREADY ON THE SCREEN IS NOT AN UNREAD ONE.
async function unseen(room) {
  const open = await self.clients.matchAll({ type: 'window' })
  if (!open.some((each) => each.visibilityState === 'visible' && new URL(each.url).searchParams.get('c') === room)) await Badge.add(room)
}

self.addEventListener('push', (event) => {
  let note = {}
  try {
    note = event.data.json()
  } catch (error) {
    // SHOWN ALL THE SAME: A PUSH THAT SHOWS NOTHING COSTS THE SUBSCRIPTION.
  }
  event.waitUntil(Promise.all([unseen(note.room || '').catch(() => {}), self.registration.showNotification(note.title || 'Happy', {
    body: note.body || 'Happy has something for you.',
    icon: 'icon-192.png',
    data: { room: note.room || '' },
  })]))
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const { room } = event.notification.data
  const where = new URL(room ? `chat.html?c=${encodeURIComponent(room)}` : './', self.registration.scope).href

  event.waitUntil((async () => {
    const [open] = await self.clients.matchAll({ type: 'window' })
    if (!open) return self.clients.openWindow(where)
    await open.focus()
    if (open.url !== where) await open.navigate(where)
  })())
})
