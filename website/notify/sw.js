// Shows what Happy on the person's computer pushes, and opens the Happy group in WhatsApp when it is tapped.

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()))

self.addEventListener('push', (event) => {
  let note = {}
  try {
    note = event.data ? event.data.json() : {}
  } catch (error) {
    note = { body: event.data ? event.data.text() : '' }
  }
  // EVERY PUSH MUST SHOW SOMETHING, OR IOS AND CHROME TAKE THE SUBSCRIPTION AWAY.
  event.waitUntil(self.registration.showNotification(note.title || 'Happy', {
    body: note.body || 'Happy answered you on WhatsApp.',
    icon: 'icon-192.png',
    data: { url: note.url || 'https://wa.me/' },
  }))
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  event.waitUntil(self.clients.openWindow(event.notification.data.url))
})
