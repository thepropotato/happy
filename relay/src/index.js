// PASSES SEALED MESSAGES BETWEEN A COMPUTER AND ITS PHONES. IT HOLDS NO KEY, SO IT CANNOT READ WHAT IT PASSES.
//
// A ROOM IS NAMED BY THE HASH OF A SECRET ONLY ITS COMPUTER HOLDS: ANYONE GIVEN THE NAME CAN KNOCK AS A PHONE, BUT ONLY
// THE COMPUTER CAN SIT IN IT AS THE COMPUTER.

import { DurableObject } from 'cloudflare:workers'

const ROOM = /^[A-Za-z0-9_-]{43}$/
const ID = /^[A-Za-z0-9_-]{8,64}$/
const HELD_MS = 10 * 60 * 1000
const MOST_HELD = 60
const MOST_HELD_SIZE = 12 * 1024 * 1024
const BIGGEST = 1024 * 1024
const MOST_PHONES = 12

async function named(secret) {
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(secret)))
  return btoa(String.fromCharCode(...hash)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url)
    const [, room, who] = url.pathname.split('/')

    if (!ROOM.test(room || '') || (who !== 'computer' && who !== 'phone')) return new Response('Happy relay', { status: room ? 404 : 200 })
    if (request.headers.get('Upgrade') !== 'websocket') return new Response('WebSocket only', { status: 426 })
    if (who === 'computer') {
      const secret = (request.headers.get('Authorization') || '').replace(/^Bearer /, '')
      if (!secret || (await named(secret)) !== room) return new Response('Not this computer', { status: 403 })
    } else if (!ID.test(url.searchParams.get('id') || '')) return new Response('No phone named', { status: 400 })

    return env.ROOMS.get(env.ROOMS.idFromName(room)).fetch(request)
  },
}

export class Room extends DurableObject {
  constructor(state, env) {
    super(state, env)
    state.storage.sql.exec(`CREATE TABLE IF NOT EXISTS held (
      phone TEXT NOT NULL, id TEXT NOT NULL, part INTEGER NOT NULL, line TEXT NOT NULL, until INTEGER NOT NULL,
      PRIMARY KEY (phone, id, part))`)
  }

  computer() {
    return this.ctx.getWebSockets('computer').find((socket) => socket.readyState === WebSocket.OPEN)
  }

  phones(id) {
    return this.ctx.getWebSockets(id ? `phone:${id}` : 'phone')
  }

  fetch(request) {
    const url = new URL(request.url)
    const [near, far] = Object.values(new WebSocketPair())

    if (url.pathname.endsWith('/computer')) {
      // THE NEWEST CONNECTION IS THE LIVE ONE: A COMPUTER THAT SLEPT LEAVES ITS LAST ONE HANGING.
      for (const old of this.ctx.getWebSockets('computer')) old.close(4000, 'replaced')
      this.ctx.acceptWebSocket(far, ['computer'])
      far.serializeAttachment({ is: 'computer' })
      for (const row of this.held()) this.send(far, row.line)
      this.tell({ computer: true })
    } else {
      if (this.phones().length >= MOST_PHONES) return new Response('Too many phones', { status: 429 })
      const id = url.searchParams.get('id')
      this.ctx.acceptWebSocket(far, ['phone', `phone:${id}`])
      far.serializeAttachment({ is: 'phone', id })
      this.send(far, JSON.stringify({ computer: Boolean(this.computer()) }))
    }

    return new Response(null, { status: 101, webSocket: near })
  }

  webSocketMessage(socket, line) {
    if (typeof line !== 'string' || line.length > BIGGEST) return socket.close(1009, 'too big')

    let word
    try {
      word = JSON.parse(line)
    } catch {
      return socket.close(1007, 'not JSON')
    }
    const from = socket.deserializeAttachment()

    if (from.is === 'computer') {
      // got: THE COMPUTER HAS IT, SO IT NEED NOT BE HELD ANY LONGER.
      if (word.got) this.ctx.storage.sql.exec('DELETE FROM held WHERE phone = ? AND id = ?', String(word.to), String(word.got))
      else if (ID.test(word.to || '')) for (const phone of this.phones(word.to)) this.send(phone, line)
      return
    }

    if (word.cancel) {
      this.ctx.storage.sql.exec('DELETE FROM held WHERE phone = ? AND id = ?', from.id, String(word.cancel))
      return
    }
    if (!ID.test(word.id || '')) return

    const { hold, ...rest } = word
    const passed = JSON.stringify({ ...rest, from: from.id })

    // HELD EVEN WHILE THE COMPUTER LOOKS CONNECTED: ONE THAT FELL ASLEEP STILL DOES, AND ONLY got SAYS IT ARRIVED.
    if (hold && this.room(passed.length)) {
      this.ctx.storage.sql.exec('INSERT OR REPLACE INTO held (phone, id, part, line, until) VALUES (?, ?, ?, ?, ?)',
        from.id, word.id, Number(word.part) || 0, passed, Date.now() + HELD_MS)
      this.ctx.waitUntil(this.wake())
    }
    const computer = this.computer()
    if (computer) this.send(computer, passed)
  }

  webSocketClose(socket, code) {
    this.left(socket)
    // 1005 AND 1006 SAY NO CODE CAME; THEY MAY NOT BE SENT BACK.
    if (code !== 1005 && code !== 1006) socket.close(code)
  }

  webSocketError(socket) {
    this.left(socket)
  }

  left(socket) {
    const from = socket.deserializeAttachment()
    const others = (found) => found.some((each) => each !== socket && each.readyState === WebSocket.OPEN)

    if (from.is === 'computer') {
      if (!others(this.ctx.getWebSockets('computer'))) this.tell({ computer: false })
    } else if (!others(this.phones(from.id))) {
      const computer = this.computer()
      if (computer) this.send(computer, JSON.stringify({ left: from.id }))
    }
  }

  held() {
    return this.ctx.storage.sql.exec('SELECT line FROM held WHERE until > ? ORDER BY until, part', Date.now()).toArray()
  }

  room(more) {
    const { count, size } = this.ctx.storage.sql.exec('SELECT COUNT(*) AS count, COALESCE(SUM(LENGTH(line)), 0) AS size FROM held').one()
    return count < MOST_HELD && size + more < MOST_HELD_SIZE
  }

  async wake() {
    const { next } = this.ctx.storage.sql.exec('SELECT MIN(until) AS next FROM held').one()
    if (next) await this.ctx.storage.setAlarm(next)
  }

  async alarm() {
    this.ctx.storage.sql.exec('DELETE FROM held WHERE until <= ?', Date.now())
    await this.wake()
  }

  tell(word) {
    for (const phone of this.phones()) this.send(phone, JSON.stringify(word))
  }

  send(socket, line) {
    try {
      socket.send(line)
    } catch {
      // IT WENT AWAY BETWEEN BEING FOUND AND BEING WRITTEN TO.
    }
  }
}
