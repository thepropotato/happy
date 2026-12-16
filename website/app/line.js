// The phone's end of the line to each computer. Everything that passes is sealed with a key only this phone and that
// computer hold, so the relay in between cannot read it. happy/integrations/phone.py is the other end.

const PART = 700_000
const HELD_MS = 10 * 60 * 1000
const HERE_MS = 25_000
const ANSWER_MS = 8_000

const Bytes = {
  to(bytes) {
    let text = ''
    for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
    return btoa(text).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
  },
  from(text) {
    const plain = atob(text.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (text.length % 4)) % 4))
    return Uint8Array.from(plain, (c) => c.charCodeAt(0))
  },
  random(count) {
    return Bytes.to(crypto.getRandomValues(new Uint8Array(count)))
  },
}

// ── WHAT THIS PHONE KEEPS: WHO IT IS, AND ITS COMPUTERS ──

const Kept = {
  all() {
    const held = JSON.parse(localStorage.getItem('happy.app') || '{}')
    return { id: held.id || Bytes.random(16), computers: held.computers || {}, used: held.used || [], signer: held.signer }
  },
  change(how) {
    const held = Kept.all()
    how(held)
    localStorage.setItem('happy.app', JSON.stringify(held))
    return held
  },
  id() {
    return Kept.change(() => {}).id
  },
  computer(room) {
    return Kept.all().computers[room]
  },
  update(room, more) {
    Kept.change((held) => {
      if (held.computers[room]) Object.assign(held.computers[room], more)
    })
  },
  forget(room) {
    Kept.change((held) => delete held.computers[room])
    localStorage.removeItem(`happy.waiting.${room}`)
    Badge.clear(room).catch(() => {})
    for (const name of ['happy-files', 'happy-past', 'happy-voices']) {
      caches.open(name).then(async (shelf) => {
        for (const each of await shelf.keys()) if (new URL(each.url).searchParams.get('room') === room) await shelf.delete(each)
      }).catch(() => {})
    }
  },
}

// ── THE APP ITSELF, KEPT ON THE PHONE BY sw.js ──

if ('serviceWorker' in navigator) {
  const workers = navigator.serviceWorker
  let renewed = false
  workers.register('sw.js').catch((error) => console.warn(error))
  // THE VERY FIRST OPENING CAME STRAIGHT FROM THE SITE, SO ITS FILES ARE PUT BY FOR THE NEXT.
  if (!workers.controller) {
    addEventListener('load', () => {
      const own = [location.href, ...performance.getEntriesByType('resource').map((each) => each.name)]
        .map((each) => new URL(each)).filter((each) => each.origin === location.origin).map((each) => each.origin + each.pathname)
      caches.open('happy-app').then((shelf) => shelf.addAll([...new Set(own)])).catch(() => {})
    })
  }
  workers.addEventListener('message', (event) => {
    if (event.data === 'renewed') renewed = true
  })
  // A NEWER APP TAKES OVER AS THIS ONE IS COME BACK TO, NEVER WHILE IT IS BEING USED.
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) return
    const writing = document.getElementById('typed')
    if (renewed && !(writing && writing.value)) location.reload()
    else if (workers.controller) workers.controller.postMessage('renew')
  })
}

// ── SEALING ──

const Seal = {
  async close(key, word, about) {
    const plain = new TextEncoder().encode(JSON.stringify(word))
    const data = new Uint8Array(plain.length + 1) // A LEADING 0 SAYS IT IS NOT PACKED.
    data.set(plain, 1)
    const iv = crypto.getRandomValues(new Uint8Array(12))
    const shut = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: new TextEncoder().encode(about) }, key, data))
    const box = new Uint8Array(12 + shut.length)
    box.set(iv)
    box.set(shut, 12)
    return Bytes.to(box)
  },
  async open(key, box, about) {
    const raw = Bytes.from(box)
    const data = new Uint8Array(await crypto.subtle.decrypt(
      { name: 'AES-GCM', iv: raw.subarray(0, 12), additionalData: new TextEncoder().encode(about) }, key, raw.subarray(12)))
    const body = new Blob([data.subarray(1)])
    const text = data[0] === 1 ? await new Response(body.stream().pipeThrough(new DecompressionStream('gzip'))).text() : await body.text()
    return JSON.parse(text)
  },
  key(raw) {
    return crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt', 'decrypt'])
  },
  // THE SAME KEY THE COMPUTER WORKS OUT: FROM ITS PUBLIC KEY, A NEW ONE OF OURS, AND THE CODE'S ONE-TIME SECRET.
  async agree(theirs, secret) {
    const curve = { name: 'ECDH', namedCurve: 'P-256' }
    const mine = await crypto.subtle.generateKey(curve, false, ['deriveBits'])
    const other = await crypto.subtle.importKey('raw', theirs, curve, false, [])
    const bits = await crypto.subtle.deriveBits({ name: 'ECDH', public: other }, mine.privateKey, 256)
    const base = await crypto.subtle.importKey('raw', bits, 'HKDF', false, ['deriveBits'])
    const raw = new Uint8Array(await crypto.subtle.deriveBits(
      { name: 'HKDF', hash: 'SHA-256', salt: secret, info: new TextEncoder().encode('happy phone') }, base, 256))
    return { raw, pub: Bytes.to(new Uint8Array(await crypto.subtle.exportKey('raw', mine.publicKey))) }
  },
}

// ── NOTIFICATIONS ──

// ONE BROWSER TAKES NOTIFICATIONS SIGNED BY ONE KEY, SO THE KEY IS THIS PHONE'S, AND EACH COMPUTER IS GIVEN IT.
const Ring = {
  possible: () => 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window,
  async signer() {
    const held = Kept.all().signer
    if (held) return held
    const pair = await crypto.subtle.generateKey({ name: 'ECDSA', namedCurve: 'P-256' }, true, ['sign', 'verify'])
    const pub = Bytes.to(new Uint8Array(await crypto.subtle.exportKey('raw', pair.publicKey)))
    const { d } = await crypto.subtle.exportKey('jwk', pair.privateKey)
    return Kept.change((all) => {
      all.signer = all.signer || { pub, d }
    }).signer
  },
  // WHERE COMPUTERS CAN REACH THIS PHONE; undefined WITHOUT PERMISSION. asking NEEDS A TAP BEHIND IT.
  async address(asking) {
    if (!Ring.possible()) return undefined
    if (Notification.permission !== 'granted' && (!asking || (await Notification.requestPermission()) !== 'granted')) return undefined
    const { pub, d } = await Ring.signer()
    const worker = await navigator.serviceWorker.ready
    const sub = (await worker.pushManager.getSubscription()) ||
      (await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: Bytes.from(pub) }))
    const { endpoint, keys } = sub.toJSON()
    return { endpoint, p256dh: keys.p256dh, auth: keys.auth, signer: d }
  },
}

// ── THE LINE ──

class Line {
  // heard(word) GETS WHAT THE COMPUTER SAYS; there(awake) WHETHER IT IS THERE: true, false, OR null WHILE FINDING OUT.
  constructor(room, { heard, there = () => {}, opened = () => {} }) {
    Object.assign(this, { room, heard, there, opened, awake: null, tries: 0, parts: new Map(), coming: Promise.resolve(), going: Promise.resolve() })
    this.id = Kept.id()
    this.looked = () => (document.hidden ? this.away() : this.back())
    document.addEventListener('visibilitychange', this.looked)
    addEventListener('online', this.looked)
    this.beat = setInterval(() => this.here(), HERE_MS)
    this.connect()
  }

  get computer() {
    return Kept.computer(this.room)
  }

  async key() {
    this.held = this.held || (await Seal.key(Bytes.from(this.computer.key)))
    return this.held
  }

  connect() {
    if (this.over || this.socket) return
    const socket = (this.socket = new WebSocket(`${this.computer.relay}/${this.room}/phone?id=${this.id}`))
    socket.onopen = () => {
      this.tries = 0
      this.opened()
    }
    socket.onmessage = (event) => {
      // ONE AT A TIME, SINCE OPENING A BOX TAKES A MOMENT AND THE WORDS MUST STAY IN ORDER.
      this.coming = this.coming.then(() => this.came(JSON.parse(event.data))).catch((error) => console.warn(error))
    }
    socket.onclose = () => {
      if (this.socket !== socket) return
      this.socket = null
      if (this.over) return
      this.found(null)
      clearTimeout(this.again)
      if (!document.hidden) this.again = setTimeout(() => this.connect(), Math.min(1000 * 2 ** this.tries++, 20_000))
    }
  }

  close() {
    this.over = true
    clearInterval(this.beat)
    clearTimeout(this.again)
    clearTimeout(this.doubt)
    document.removeEventListener('visibilitychange', this.looked)
    removeEventListener('online', this.looked)
    if (this.socket) this.socket.close()
  }

  up() {
    return Boolean(this.socket) && this.socket.readyState === WebSocket.OPEN
  }

  // A PHONE PUTS A PAGE TO SLEEP WITH ITS SOCKET; COMING BACK STARTS A FRESH ONE.
  back() {
    const old = this.socket
    this.socket = null
    if (old) old.close()
    clearTimeout(this.again)
    this.connect()
  }

  away() {
    if (this.up()) this.say({ do: 'away' })
  }

  here() {
    if (document.hidden || !this.up()) return
    this.say({ do: 'here' })
    this.expect()
  }

  // A COMPUTER THAT FELL ASLEEP STILL LOOKS CONNECTED, SO IT IS THERE ONLY IF IT ANSWERS.
  expect() {
    clearTimeout(this.doubt)
    this.doubt = setTimeout(() => this.found(false), ANSWER_MS)
  }

  found(awake) {
    if (awake !== false) clearTimeout(this.doubt)
    if (awake === this.awake) return
    this.awake = awake
    this.there(awake)
  }

  async came(word) {
    if (word.computer === false) return this.found(false)
    if (word.computer === true) return this.awake === false && this.opened()
    if (word.unknown) return this.heard({ is: 'unknown' })
    if (!word.box) return

    const held = this.parts.get(word.id) || []
    held[word.part] = word.box
    this.parts.set(word.id, held)
    if (held.filter(Boolean).length < word.of) return
    this.parts.delete(word.id)

    const said = await Seal.open(await this.key(), held.join(''), `down:${this.room}:${this.id}`)
    this.found(true)
    if (said.now) Kept.update(this.room, { ahead: said.now - Date.now() })
    if (said.computer) Kept.update(this.room, { computer: said.computer, called: said.name, colour: said.colour })
    await this.heard(said)
  }

  // SAYS SOMETHING TO THE COMPUTER. WHAT IS held WAITS AT THE RELAY FOR ONE THAT IS ASLEEP. THE at IS THE COMPUTER'S TIME.
  say(order, { id = Bytes.random(12), hold = false, at = Date.now() } = {}) {
    this.going = this.going.then(async () => {
      const box = await Seal.close(await this.key(), { ...order, at: at + (this.computer.ahead || 0) }, `up:${this.room}:${this.id}:${id}`)
      const of = Math.max(1, Math.ceil(box.length / PART))
      for (let part = 0; part < of && this.up(); part++) {
        this.socket.send(JSON.stringify({ id, part, of, hold, box: box.slice(part * PART, (part + 1) * PART) }))
      }
    }).catch((error) => console.warn(error))
    return id
  }

  unsay(id) {
    if (this.up()) this.socket.send(JSON.stringify({ cancel: id }))
  }
}

// ── PAIRING ──

// WHAT A CODE SAYS, OR null WHEN IT IS NOT ONE OF HAPPY'S.
function readCode(text) {
  const at = String(text || '').indexOf('#')
  const said = new URLSearchParams(at < 0 ? '' : text.slice(at + 1))
  const [room, key, secret, relay] = ['r', 'k', 's', 'u'].map((name) => said.get(name) || '')
  if (!/^[\w-]{43}$/.test(room) || !/^[\w-]{80,100}$/.test(key) || secret.length < 16 || !/^wss?:\/\//.test(relay)) return null
  return { room, key, secret, relay, computer: (said.get('n') || 'your computer').slice(0, 60) }
}

function phoneName() {
  const said = navigator.userAgent
  if (/iPhone/.test(said)) return 'iPhone'
  if (/iPad/.test(said) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)) return 'iPad'
  return (said.match(/Android [\d.]+; ([^;)]+)/) || [])[1]?.replace(/ Build.*/, '').replace(/^K$/, 'Android phone') || (/Android/.test(said) ? 'Android phone' : 'Browser')
}

async function pairWith(code, push) {
  const { raw, pub } = await Seal.agree(Bytes.from(code.key), Bytes.from(code.secret))
  const key = await Seal.key(raw)
  const me = Kept.id()
  const id = Bytes.random(12)
  const box = await Seal.close(key, { name: phoneName(), push }, `pair:${code.room}:${me}:${id}`)

  return new Promise((resolve, reject) => {
    const socket = new WebSocket(`${code.relay}/${code.room}/phone?id=${me}`)
    const end = (how, what) => {
      clearTimeout(slow)
      socket.onclose = null
      socket.close()
      how(what)
    }
    const slow = setTimeout(() => end(reject, new Error('quiet')), 15_000)
    socket.onopen = () => socket.send(JSON.stringify({ id, pair: pub, box }))
    socket.onclose = () => end(reject, new Error('offline'))
    socket.onmessage = async (event) => {
      const word = JSON.parse(event.data)
      if (word.unknown) return end(reject, new Error('spent'))
      if (!word.box) return
      const said = await Seal.open(key, word.box, `down:${code.room}:${me}`).catch(() => null)
      if (!said || said.is !== 'paired') return
      Kept.change((held) => {
        held.computers[code.room] = { key: Bytes.to(raw), relay: code.relay, computer: said.computer, called: said.name, colour: said.colour, ahead: said.now - Date.now() }
        held.used = [...held.used, code.secret].slice(-20)
      })
      end(resolve, code.room)
    }
  })
}
