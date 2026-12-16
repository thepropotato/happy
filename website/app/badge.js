// HOW MANY ANSWERS FROM EACH COMPUTER HAVE NOT BEEN LOOKED AT, SHOWN ON THE APP'S ICON. KEPT WHERE BOTH THE PAGES AND THE
// SERVICE WORKER CAN REACH IT, SINCE THE COUNT GOES UP WHILE NO PAGE IS OPEN.

const Badge = (() => {
  const WHERE = 'unread'
  let last = Promise.resolve()

  async function read() {
    const held = await (await caches.open('happy-badge')).match(WHERE)
    return held ? held.json() : {}
  }

  // ONE CHANGE AT A TIME, OR TWO ANSWERS AT ONCE WOULD COUNT AS ONE.
  function change(how) {
    last = last.catch(() => {}).then(async () => {
      const counts = await read()
      how(counts)
      await (await caches.open('happy-badge')).put(WHERE, new Response(JSON.stringify(counts)))
      const all = Object.values(counts).reduce((sum, each) => sum + each, 0)
      if (all) await navigator.setAppBadge?.(all)
      else await navigator.clearAppBadge?.()
    })
    return last
  }

  return {
    read,
    add: (room) => change((counts) => (counts[room] = (counts[room] || 0) + 1)),
    async clear(room) {
      await change((counts) => delete counts[room])
      const worker = await navigator.serviceWorker?.getRegistration()
      for (const note of (await worker?.getNotifications()) || []) if (note.data?.room === room) note.close()
    },
  }
})()
