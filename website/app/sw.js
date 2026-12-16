// Shows what a computer pushes while the app is closed, and opens that computer's conversation when it is tapped.

importScripts('badge.js')

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()))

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
