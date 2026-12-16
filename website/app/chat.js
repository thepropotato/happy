// window.happy OVER THE LINE TO ONE COMPUTER. THE PANEL'S OWN SCRIPT, ui/app.js, RUNS ON TOP OF IT AS IT DOES ON THE
// COMPUTER, SO THE CONVERSATION IS DRAWN BY THE SAME CODE FROM THE SAME WORDS.

const room = new URLSearchParams(location.search).get('c') || ''
if (!Kept.computer(room)) location.replace('./')

// THE SETTINGS STAY ON THE COMPUTER.
const Settings = { start() {}, toggle() {}, hide() {}, hear() {} }

MOODS.gone.word = 'asleep'
MOODS.loading.word = 'connecting'

const Chat = (() => {
  const $ = (id) => document.getElementById(id)
  const LATE_MS = 4000
  const NOTE_SECONDS = 120
  const where = `happy.waiting.${room}`

  let hear = () => {}
  let line = null
  let shown = null // WHAT THE LAST OPENING DREW, SO A DROPPED CONNECTION DOES NOT DRAW IT ALL AGAIN.
  let state = 'loading'
  let talking = null

  const computer = () => (Kept.computer(room) || {}).computer || 'your computer'

  // ── WHAT HAS NOT BEEN TAKEN YET ──

  let waiting = JSON.parse(localStorage.getItem(where) || '[]')
  const sounds = new Map() // A VOICE NOTE IS TOO BIG TO KEEP, SO IT CAN BE SENT AGAIN ONLY WHILE THIS PAGE IS OPEN.

  function keep() {
    localStorage.setItem(where, JSON.stringify(waiting))
    draw()
  }

  function order(each) {
    return each.voice ? { do: 'voice', data: sounds.get(each.id) } : { do: 'say', text: each.text }
  }

  function pass(each) {
    if (each.voice && !sounds.has(each.id)) return
    line.say(order(each), { id: each.id, hold: true, at: each.at })
    line.expect()
  }

  function post(each) {
    waiting.push({ id: Bytes.random(12), at: Date.now(), ...each })
    const made = waiting[waiting.length - 1]
    if (each.voice) sounds.set(made.id, each.voice)
    made.voice = Boolean(each.voice)
    keep()
    if (line.up()) pass(made)
    setTimeout(draw, LATE_MS + 100)
    setTimeout(draw, HELD_MS + 1000)
  }

  function drop(ids) {
    for (const id of ids) sounds.delete(id)
    waiting = waiting.filter((each) => !ids.includes(each.id))
    keep()
  }

  function missed(each) {
    return each.late || Date.now() - each.at > HELD_MS
  }

  function draw() {
    const box = $('waiting')
    box.innerHTML = ''
    for (const each of waiting) {
      const gone = missed(each)
      const row = element('div', gone ? 'unsent missed' : 'unsent')
      const bubble = element('div', 'line you')
      const said = element('div', 'where', gone ? `Not sent. ${computer()} was asleep.`
        : each.taken ? 'Next in line' : line.awake === false || Date.now() - each.at > LATE_MS ? `Waiting for ${computer()}` : 'Sending')
      const button = (words, onclick) => {
        const made = element('button', '', words)
        made.type = 'button'
        made.onclick = onclick
        said.append(made)
      }

      bubble.append(element('div', 'words', each.voice ? 'Voice note' : each.text))
      if (gone && (!each.voice || sounds.has(each.id))) {
        button('Send again', () => {
          const sound = sounds.get(each.id)
          drop([each.id])
          post(each.voice ? { voice: sound } : { text: each.text })
        })
      }
      if (!each.taken) {
        button(gone ? 'Dismiss' : 'Cancel', () => {
          line.unsay(each.id)
          drop([each.id])
        })
      }
      row.append(bubble, said)
      box.append(row)
    }
  }

  // ── WHAT THE COMPUTER SAYS ──

  function words(list) {
    for (const word of list) {
      if (word.is === 'state') {
        state = word.state
        mouthing()
      }
      // ITS TURN HAS COME: IT IS IN THE CONVERSATION NOW.
      if (word.is === 'message' && word.who === 'you' || word.is === 'trouble') {
        const first = waiting.find((each) => each.taken)
        if (first) drop([first.id])
      }
      hear(word)
    }
  }

  // HOW LOUD HE IS STAYS ON THE COMPUTER, SO HERE HIS MOUTH MOVES TO A BEAT OF ITS OWN.
  function mouthing() {
    clearInterval(talking)
    if (state === 'speaking') talking = setInterval(() => Smile.level(0.05 + Math.random() * 0.3), 90)
  }

  function heard(said) {
    if (said.is === 'words') {
      shown = null
      words(said.words)
    } else if (said.is === 'took') {
      waiting = waiting.map((each) => (said.ids.includes(each.id) ? { ...each, taken: true } : each))
      keep()
    } else if (said.is === 'late') {
      waiting = waiting.map((each) => (each.id === said.id ? { ...each, late: true } : each))
      keep()
    } else if (said.is === 'opened') {
      opened(said)
    } else if (said.is === 'here') {
      if (said.state !== state) words([{ is: 'state', state: said.state }])
    } else if (said.is === 'file') {
      Files.came(said)
    } else if (said.is === 'voice') {
      voice(said)
    } else if (said.is === 'forgotten') {
      Kept.forget(room)
      location.replace('./')
    } else if (said.is === 'unknown') {
      hear({ is: 'gone', reason: `This phone was removed from ${computer()}. Add it again from its settings.` })
    }
  }

  function opened(said) {
    MOODS.loading.word = 'starting up'
    $('on').textContent = said.computer
    const same = JSON.stringify(said.words.filter((word) => word.is !== 'state'))
    words(same === shown ? said.words.filter((word) => word.is === 'state') : said.words)
    shown = same
    hear({ is: 'hint', text: `Ask me anything. I'll do it on ${said.computer}.` })
    drop(said.took)
    for (const each of waiting) if (!each.taken && !missed(each)) pass(each)
    ring()
  }

  function there(awake) {
    document.body.classList.toggle('asleep', awake !== true)
    if (awake === false) hear({ is: 'gone', reason: `${computer()} is asleep or offline. What you send waits ten minutes for it.` })
    else if (awake === null) {
      MOODS.loading.word = 'connecting'
      hear({ is: 'state', state: 'loading' })
    } else hear({ is: 'state', state })
    draw()
  }

  // ── NOTIFICATIONS, WHEN THEY WERE NOT ALLOWED YET ──

  function ring() {
    if (Ring.possible() && Notification.permission === 'default') {
      hear({ is: 'amiss', amiss: 'Allow notifications to hear from Happy when this app is closed.', fix: 'allow' })
    }
  }

  async function hello(asking) {
    const push = await Ring.address(asking).catch(() => undefined)
    line.say({ do: 'hello', push, pending: waiting.map((each) => each.id) })
    line.expect()
  }

  // ── WHAT HAPPY SENT: WORDS AS WORDS, PICTURES AS PICTURES, ANY OTHER FILE AS A CARD ──

  const Files = (() => {
    const PICTURE = /\.(png|jpe?g|gif|webp|heic|bmp)$/i
    const MOST_KEPT = 40
    const PAPER = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" /><path d="M14 3v5h5" /></svg>'
    const asked = new Map()
    const named = (path) => path.split(/[\\/]/).pop()
    const place = (path) => `file?${new URLSearchParams({ room, path })}`
    const shelf = () => caches.open('happy-files')

    // KEPT ON THE PHONE ONCE FETCHED, SO IT OPENS AT ONCE NEXT TIME, AND WHILE THE COMPUTER SLEEPS.
    async function kept(path) {
      const held = await (await shelf()).match(place(path)).catch(() => null)
      return held ? new File([await held.blob()], named(path), { type: held.headers.get('Content-Type') }) : null
    }

    async function keepFile(path, file) {
      const on = await shelf()
      await on.put(place(path), new Response(file, { headers: { 'Content-Type': file.type || 'application/octet-stream' } }))
      const all = await on.keys()
      for (const old of all.slice(0, Math.max(0, all.length - MOST_KEPT))) await on.delete(old)
    }

    function fetched(path) {
      if (asked.has(path)) return asked.get(path).wait
      const held = {}
      held.wait = new Promise((resolve, reject) => Object.assign(held, { resolve, reject }))
      asked.set(path, held)
      line.say({ do: 'file', path })
      held.slow = setTimeout(() => came({ path, error: `${computer()} didn't answer` }), 60_000)
      return held.wait
    }

    function came(said) {
      const held = asked.get(said.path)
      if (!held) return
      asked.delete(said.path)
      clearTimeout(held.slow)
      if (said.error) return held.reject(new Error(said.error))
      const file = new File([Uint8Array.from(atob(said.data), (c) => c.charCodeAt(0))], said.name, { type: said.type })
      keepFile(said.path, file).catch(() => {})
      held.resolve(file)
    }

    async function share(file) {
      if (navigator.canShare && navigator.canShare({ files: [file] })) return navigator.share({ files: [file] }).catch(() => {})
      const link = document.createElement('a')
      link.href = URL.createObjectURL(file)
      link.download = file.name
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 60_000)
    }

    // A TAP FETCHES IT, AND A PHONE WANTS A TAP OF ITS OWN BEHIND SHARING, SO ONCE IT IS HERE THE CARD SAYS TO TAP AGAIN.
    function card(path, fresh) {
      const made = element('button', 'paper')
      const words = element('span', 'paper-words')
      const kind = (named(path).match(/\.(\w{1,5})$/) || [, 'file'])[1].toUpperCase()
      const under = element('span', 'paper-kind', kind)
      let file = null

      made.type = 'button'
      made.innerHTML = PAPER
      words.append(element('span', 'paper-name', named(path)), under)
      made.append(words)
      const here = (found) => {
        file = found
        under.textContent = `${kind} · Tap to open`
      }
      if (!fresh) kept(path).then((found) => found && here(found)).catch(() => {})
      made.onclick = async () => {
        if (file) return share(file)
        under.textContent = `${kind} · Getting it…`
        try {
          here(await fetched(path))
        } catch (error) {
          under.textContent = `${kind} · ${error.message}`
        }
      }
      return made
    }

    function picture(path, fresh) {
      const made = element('button', 'picture')

      made.type = 'button'
      made.setAttribute('aria-label', `Open ${named(path)}`)
      const show = (file) => {
        const image = document.createElement('img')
        image.alt = named(path)
        image.onload = () => {
          const low = $('stream').scrollHeight - $('stream').scrollTop - $('stream').clientHeight < 120
          made.replaceChildren(image)
          if (low) Talk.latest()
        }
        // ONE THIS PHONE CANNOT DRAW IS STILL A FILE.
        image.onerror = () => made.replaceWith(card(path))
        image.src = URL.createObjectURL(file)
        made.onclick = () => share(file)
      }
      const get = async () => {
        try {
          show((!fresh && (await kept(path))) || (await fetched(path)))
        } catch (error) {
          made.replaceWith(card(path))
        }
      }
      // ONLY ONES SCROLLED TO ARE FETCHED.
      new IntersectionObserver((seen, watch) => {
        if (!seen.some((each) => each.isIntersecting)) return
        watch.disconnect()
        get()
      }, { rootMargin: '200px' }).observe(made)
      return made
    }

    return {
      came,
      // fresh IS ONE SENT JUST NOW, WHICH MAY DIFFER FROM A COPY KEPT UNDER THE SAME NAME.
      shown({ message, file }, fresh) {
        const parts = []
        if (message && message.trim()) {
          const bubble = element('div', 'line happy')
          const words = element('div', 'words')
          Prose.write(words, message)
          bubble.append(words)
          parts.push(bubble)
        }
        if (file) parts.push(PICTURE.test(file) ? picture(file, fresh) : card(file, fresh))
        return parts
      },
    }
  })()

  // ── VOICE NOTES ──

  const PLAY = '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5.5v13l10.5-6.5z" /></svg>'
  const REST = '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M7 6h3.5v12H7zM13.5 6H17v12h-3.5z" /></svg>'
  const timed = (seconds) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`

  function voice(said) {
    const bytes = Uint8Array.from(atob(said.data), (c) => c.charCodeAt(0))
    const sound = new Audio(URL.createObjectURL(new Blob([bytes], { type: 'audio/mpeg' })))
    const made = element('button', 'voice')
    const icon = element('span', 'voice-icon')
    const track = element('span', 'voice-track')
    const gone = element('span', 'voice-gone')
    const clock = element('span', 'voice-clock', timed(said.seconds))
    const draw = () => {
      icon.innerHTML = sound.paused ? PLAY : REST
      gone.style.width = `${Math.min(100, (100 * sound.currentTime) / (sound.duration || said.seconds || 1))}%`
      clock.textContent = timed(sound.currentTime && !sound.ended ? sound.currentTime : said.seconds)
    }

    made.type = 'button'
    made.setAttribute('aria-label', 'Play the answer')
    track.append(gone)
    made.append(icon, track, clock)
    made.onclick = () => (sound.paused ? sound.play() : sound.pause())
    for (const each of ['play', 'pause', 'timeupdate', 'ended']) sound.addEventListener(each, draw)
    draw()
    const turns = document.querySelectorAll('#stream .turn')
    if (turns.length) turns[turns.length - 1].append(made)
    Talk.latest()
  }

  // 16kHz MONO, WHICH IS ALL THE COMPUTER LISTENS TO, AS A WAV IT CAN READ WHATEVER THIS PHONE RECORDS IN.
  async function wav(blob) {
    const context = new AudioContext()
    const sound = await context.decodeAudioData(await blob.arrayBuffer())
    context.close()
    const render = new OfflineAudioContext(1, Math.ceil(sound.duration * 16000), 16000)
    const source = render.createBufferSource()
    source.buffer = sound
    source.connect(render.destination)
    source.start()
    const samples = (await render.startRendering()).getChannelData(0)
    const view = new DataView(new ArrayBuffer(44 + samples.length * 2))
    const text = (at, words) => [...words].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)))
    text(0, 'RIFF')
    view.setUint32(4, 36 + samples.length * 2, true)
    text(8, 'WAVEfmt ')
    view.setUint32(16, 16, true)
    view.setUint16(20, 1, true)
    view.setUint16(22, 1, true)
    view.setUint32(24, 16000, true)
    view.setUint32(28, 32000, true)
    view.setUint16(32, 2, true)
    view.setUint16(34, 16, true)
    text(36, 'data')
    view.setUint32(40, samples.length * 2, true)
    samples.forEach((each, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, each)) * 0x7fff, true))
    const bytes = new Uint8Array(view.buffer)
    let out = ''
    for (let i = 0; i < bytes.length; i += 0x8000) out += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
    return btoa(out)
  }

  async function record() {
    let heard
    try {
      heard = await navigator.mediaDevices.getUserMedia({ audio: true })
    } catch (error) {
      hear({ is: 'trouble', text: 'Allow the microphone for this app in your phone\'s settings to send voice notes.' })
      return
    }
    const recorder = new MediaRecorder(heard)
    const pieces = []
    const began = Date.now()
    let wanted = false
    const tick = setInterval(() => {
      const seconds = Math.floor((Date.now() - began) / 1000)
      $('clock').textContent = timed(seconds)
      if (seconds >= NOTE_SECONDS) finish(true)
    }, 250)
    const finish = (send) => {
      wanted = send
      clearInterval(tick)
      if (recorder.state !== 'inactive') recorder.stop()
    }

    recorder.ondataavailable = (event) => pieces.push(event.data)
    recorder.onstop = async () => {
      for (const track of heard.getTracks()) track.stop()
      $('recording').hidden = true
      $('composer').hidden = false
      if (!wanted) return
      try {
        post({ voice: await wav(new Blob(pieces, { type: recorder.mimeType })) })
      } catch (error) {
        hear({ is: 'trouble', text: 'That voice note could not be read. Try again.' })
      }
    }
    $('clock').textContent = '0:00'
    $('composer').hidden = true
    $('recording').hidden = false
    $('unrecord').onclick = () => finish(false)
    $('sendnote').onclick = () => finish(true)
    recorder.start()
  }

  window.happy = {
    hears(heardBy) {
      hear = heardBy
    },
    ask(order) {
      if (order.do === 'hello') begin()
      else if (order.do === 'say') post({ text: order.text })
      else if (order.do === 'stop') line.say({ do: 'stop' })
    },
    open: (url) => window.open(url, '_blank', 'noopener'),
    sent: Files.shown,
    async allow() {
      hear({ is: 'amiss', amiss: '' })
      await hello(true)
    },
    restart() {},
    hide() {},
  }

  function begin() {
    const known = Kept.computer(room)
    $('on').textContent = known.computer
    if (known.called) $('name').textContent = known.called
    hear({ is: 'tint', colour: known.colour || '#658761' })
    line = new Line(room, { heard, there, opened: () => hello(false) })
    draw()
    const seen = () => !document.hidden && Badge.clear(room).catch(() => {})
    seen()
    document.addEventListener('visibilitychange', seen)
    const stream = $('stream')
    stream.addEventListener('scroll', () => {
      $('down').hidden = stream.scrollHeight - stream.scrollTop - stream.clientHeight < 300
    }, { passive: true })
    $('down').onclick = () => stream.scrollTo({ top: stream.scrollHeight, behavior: 'smooth' })
    $('mic').onclick = record
    $('mic').hidden = !navigator.mediaDevices || !window.MediaRecorder
  }
})()
