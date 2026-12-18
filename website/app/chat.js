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
  const WORKING_MOODS = ['hearing', 'thinking', 'speaking']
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
      let spoken = false
      if (word.is === 'state') {
        state = word.state
        mouthing()
        Screen.mood(state)
      }
      // ITS TURN HAS COME: IT IS IN THE CONVERSATION NOW.
      if (word.is === 'message' && word.who === 'you' || word.is === 'trouble') {
        const first = waiting.find((each) => each.taken)
        if (first) drop([first.id])
        spoken = Boolean(first && first.voice && word.is === 'message')
      }
      hear(word)
      if (spoken) Voices.expect()
      Past.add(word)
    }
  }

  // ── THE CONVERSATION AS LAST SEEN, SHOWN WHILE THE COMPUTER IS STILL BEING REACHED ──

  const Past = (() => {
    const KINDS = ['tint', 'history', 'message', 'piece', 'unsaid', 'began', 'step', 'stats', 'done']
    const place = `past?${new URLSearchParams({ room })}`
    const shelf = () => caches.open('happy-past')
    let said = []

    // UP TO THE LAST FINISHED TURN: HALF OF ONE WOULD LOOK STILL AT WORK.
    function keep() {
      const whole = said.slice(0, said.findLastIndex((word) => word.is === 'history' || word.is === 'done') + 1)
      if (whole.length) shelf().then((on) => on.put(place, new Response(JSON.stringify(whole)))).catch(() => {})
    }

    return {
      begin: () => (said = []),
      add(word) {
        if (!KINDS.includes(word.is)) return
        const last = said[said.length - 1]
        if (word.is === 'piece' && last && last.is === 'piece') last.text += word.text
        else said.push({ ...word })
        if (word.is === 'done' || word.is === 'history') keep()
      },
      async show() {
        const held = await (await shelf()).match(place)
        const kept = held ? await held.json() : []
        // THE COMPUTER ANSWERED FIRST.
        if (shown !== null || !kept.length) return
        for (const word of kept) hear(word)
        settled()
      },
    }
  })()

  // WHAT WAS ALREADY SAID STANDS THERE; ONLY WHAT IS NEW MOVES IN.
  function settled() {
    for (const turn of $('stream').children) turn.classList.add('still')
    Voices.back().then(() => Talk.latest()).catch(() => {})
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
    } else if (said.is === 'screen') {
      Screen.came(said)
    } else if (said.is === 'file') {
      Files.came(said)
    } else if (said.is === 'voice') {
      Voices.came(said).catch((error) => console.warn(error))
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
    if (same === shown) words(said.words.filter((word) => word.is === 'state'))
    else {
      Past.begin()
      Talk.quiet('')
      words(said.words)
      settled()
    }
    shown = same
    document.body.classList.remove('opening')
    hear({ is: 'hint', text: `Ask me anything. I'll do it on ${said.computer}.` })
    drop(said.took)
    Files.again()
    Screen.again()
    for (const each of waiting) if (!each.taken && !missed(each)) pass(each)
    ring()
  }

  function there(awake) {
    if (awake === false) Files.asleep()
    if (awake === false && shown === null) $('greeting').textContent = 'Asleep'
    document.body.classList.toggle('asleep', awake !== true)
    if (awake === false) hear({ is: 'gone', reason: `${computer()} is asleep or offline. What you send waits ten minutes for it.` })
    else if (awake === null) {
      MOODS.loading.word = 'connecting'
      hear({ is: 'state', state: 'loading' })
    } else hear({ is: 'state', state })
    Screen.asleep()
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
    const KINDS = { pdf: 'pdf', doc: 'doc', docx: 'doc', pages: 'doc', txt: 'doc', md: 'doc', rtf: 'doc', xls: 'sheet', xlsx: 'sheet', csv: 'sheet', numbers: 'sheet', ppt: 'slides', pptx: 'slides', key: 'slides' }
    const ARROW = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 5v13m-5-5 5 5 5-5" /></svg>'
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
      if (line.awake === false) return Promise.reject(new Error(`${computer()} is asleep`))
      const held = {}
      held.wait = new Promise((resolve, reject) => Object.assign(held, { resolve, reject }))
      asked.set(path, held)
      // NOT REACHED YET, IT IS ASKED ONCE IT IS.
      if (line.awake) ask(path)
      return held.wait
    }

    function ask(path) {
      line.say({ do: 'file', path })
      clearTimeout(asked.get(path).slow)
      asked.get(path).slow = setTimeout(() => came({ path, error: `${computer()} didn't answer` }), 60_000)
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

    const sized = (bytes) => (bytes < 1000 ? `${bytes} bytes` : bytes < 999_500 ? `${Math.round(bytes / 1000)} KB` : `${(bytes / 1e6).toFixed(1)} MB`)

    // ONE SENT JUST NOW IS FETCHED BY ITSELF; AN OLDER ONE ON A TAP. A PHONE WANTS A TAP OF ITS OWN BEHIND SHARING, SO ONCE IT IS HERE
    // THE ARROW GOES, AND THE NEXT TAP OPENS IT.
    function card(path, fresh) {
      const made = element('button', 'paper')
      const words = element('span', 'paper-words')
      const type = (named(path).match(/\.(\w{1,5})$/) || [, 'file'])[1]
      const under = element('span', 'paper-kind', type.toUpperCase())
      const arrow = element('span', 'paper-get')
      let file = null

      made.type = 'button'
      arrow.innerHTML = ARROW
      words.append(element('span', 'paper-name', named(path)), under)
      made.append(element('span', `paper-icon ${KINDS[type.toLowerCase()] || ''}`, type.slice(0, 4).toUpperCase()), words, arrow)
      const here = (found) => {
        file = found
        made.classList.remove('getting')
        made.classList.add('got')
        under.textContent = `${sized(file.size)} · ${type.toUpperCase()}`
      }
      const get = async () => {
        made.classList.add('getting')
        try {
          here(await fetched(path))
        } catch (error) {
          made.classList.remove('getting')
          under.textContent = error.message
        }
      }
      if (fresh) get()
      else kept(path).then((found) => found && here(found)).catch(() => {})
      made.onclick = () => (file ? share(file) : made.classList.contains('getting') || get())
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
      again: () => [...asked.keys()].forEach(ask),
      asleep: () => [...asked.keys()].forEach((path) => came({ path, error: `${computer()} is asleep` })),
      // ONE BUBBLE: THE FILE, AND ITS WORDS UNDER IT. fresh IS ONE SENT JUST NOW, WHICH MAY DIFFER FROM A COPY KEPT UNDER THE SAME NAME.
      shown({ message, file }, fresh) {
        const bubble = element('div', 'sent')
        if (file) bubble.append(PICTURE.test(file) ? picture(file, fresh) : card(file, fresh))
        if (message && message.trim()) {
          const line = element('div', 'line happy')
          const words = element('div', 'words')
          Prose.write(words, message)
          line.append(words)
          bubble.append(line)
        }
        return bubble.children.length ? [bubble] : []
      },
    }
  })()

  // ── VOICE NOTES ──

  const PLAY = '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5.5v13l10.5-6.5z" /></svg>'
  const REST = '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M7 6h3.5v12H7zM13.5 6H17v12h-3.5z" /></svg>'
  const timed = (seconds) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`

  // AN ANSWER THAT IS ALSO HEARD HAS ITS VOICE IN A BAR RIGHT ABOVE ITS WORDS. KEPT BY THE QUESTION IT ANSWERS, SO IT IS BACK IN ITS PLACE
  // WHENEVER THE CONVERSATION IS DRAWN AGAIN.
  const Voices = (() => {
    const MOST_KEPT = 20
    const shelf = () => caches.open('happy-voices')
    const place = (question) => `voice?${new URLSearchParams({ room, question })}`
    const asked = (turn) => (turn.querySelector('.line.you .words') || {}).textContent || ''
    let expected = null // THE TURN OF THE LATEST VOICE NOTE, WHILE ITS ANSWER MAY STILL COME.

    function player(blob, seconds) {
      const sound = new Audio(URL.createObjectURL(blob))
      const made = element('button', 'voice')
      const icon = element('span', 'voice-icon')
      const track = element('span', 'voice-track')
      const gone = element('span', 'voice-gone')
      const clock = element('span', 'voice-clock', timed(seconds))
      const draw = () => {
        icon.innerHTML = sound.paused ? PLAY : REST
        gone.style.width = `${Math.min(100, (100 * sound.currentTime) / (sound.duration || seconds || 1))}%`
        clock.textContent = timed(sound.currentTime && !sound.ended ? sound.currentTime : seconds)
        made.setAttribute('aria-label', sound.paused ? 'Play the answer' : 'Pause')
      }

      made.type = 'button'
      track.append(gone)
      made.append(icon, track, clock)
      made.onclick = () => (sound.paused ? sound.play() : sound.pause())
      for (const each of ['play', 'pause', 'timeupdate', 'ended']) sound.addEventListener(each, draw)
      draw()
      return made
    }

    function put(turn, blob, seconds) {
      const answer = [...turn.children].filter((each) => each.matches('.line.happy')).pop()
      if (answer && !turn.querySelector('.voice')) answer.before(player(blob, seconds))
    }

    return {
      expect() {
        expected = [...$('stream').querySelectorAll('.turn')].pop()
      },
      async came(said) {
        const turn = expected && expected.isConnected ? expected : [...$('stream').querySelectorAll('.turn')].pop()
        expected = null
        if (!turn) return
        const low = $('stream').scrollHeight - $('stream').scrollTop - $('stream').clientHeight < 120
        const blob = new Blob([Uint8Array.from(atob(said.data), (c) => c.charCodeAt(0))], { type: 'audio/mpeg' })
        put(turn, blob, said.seconds)
        if (low) Talk.latest()
        const on = await shelf()
        await on.put(place(asked(turn)), new Response(blob, { headers: { 'Content-Type': 'audio/mpeg', 'X-Seconds': String(said.seconds) } }))
        const all = await on.keys()
        for (const old of all.slice(0, Math.max(0, all.length - MOST_KEPT))) await on.delete(old)
      },
      async back() {
        const on = await shelf()
        const turns = [...$('stream').querySelectorAll('.turn')].reverse()
        for (const { url } of await on.keys()) {
          const about = new URL(url).searchParams
          const turn = about.get('room') === room && turns.find((each) => asked(each) === about.get('question'))
          const held = turn && (await on.match(url))
          if (held) put(turn, await held.blob(), Number(held.headers.get('X-Seconds')))
        }
      },
    }
  })()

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

  // ── THE COMPUTER'S SCREEN, LIVE ──

  // WHILE IT IS OPEN, THE COMPUTER SENDS A PICTURE WHENEVER THE SCREEN CHANGES, AND THE SAME ONE AGAIN EVERY TEN SECONDS.
  const Screen = (() => {
    const AGAIN_MS = 10_000
    const STALE_MS = 15_000
    let open = false
    let beat = null
    let ticker = null
    let shown = null
    let at = 0

    function words(text, live) {
      $('screenwords').textContent = text
      $('screenstatus').classList.toggle('live', Boolean(live))
    }

    function ask() {
      if (open && !document.hidden && line && line.up()) line.say({ do: 'watch' })
    }

    function tick() {
      if (!open) return
      if (line.awake === false) return words(`${computer()} is asleep`)
      if (!at) return words(line.awake ? 'Waiting for the screen' : 'Connecting')
      const ago = Math.round((Date.now() - at) / 1000)
      words(Date.now() - at < STALE_MS ? `Live · ${computer()}` : `Not updating · ${ago}s ago`, Date.now() - at < STALE_MS)
    }

    function looked() {
      if (!open) return
      if (document.hidden) line.say({ do: 'unwatch' })
      else ask()
    }

    function show() {
      open = true
      at = 0
      $('screen').hidden = false
      $('screenimg').hidden = true
      $('screenview').classList.remove('zoomed')
      mood(state)
      ask()
      tick()
      beat = setInterval(ask, AGAIN_MS)
      ticker = setInterval(tick, 1000)
    }

    function hide() {
      open = false
      clearInterval(beat)
      clearInterval(ticker)
      $('screen').hidden = true
      if (line && line.up()) line.say({ do: 'unwatch' })
      if (shown) URL.revokeObjectURL(shown)
      shown = null
      $('screenimg').removeAttribute('src')
    }

    function came(said) {
      if (!open) return
      if (said.error) {
        at = 0
        clearInterval(ticker)
        return words(said.error)
      }
      const blob = new Blob([Uint8Array.from(atob(said.data), (c) => c.charCodeAt(0))], { type: 'image/jpeg' })
      const old = shown
      shown = URL.createObjectURL(blob)
      $('screenimg').src = shown
      $('screenimg').hidden = false
      if (old) URL.revokeObjectURL(old)
      at = Date.now()
      tick()
    }

    // STOP IS THERE WHILE HAPPY IS AT WORK.
    function mood(now) {
      $('screenstop').hidden = !open || !WORKING_MOODS.includes(now)
    }

    return {
      start() {
        $('watch').onclick = show
        $('unwatch').onclick = hide
        // ZOOMED IN ON THE SPOT TAPPED, NOT ITS TOP LEFT CORNER.
        $('screenview').onclick = (event) => {
          const view = $('screenview')
          const box = $('screenimg').getBoundingClientRect()
          const x = (event.clientX - box.left) / (box.width || 1)
          const y = (event.clientY - box.top) / (box.height || 1)
          if (!view.classList.toggle('zoomed')) return
          const zoomed = $('screenimg').getBoundingClientRect()
          view.scrollLeft = x * zoomed.width - view.clientWidth / 2
          view.scrollTop = y * zoomed.height - view.clientHeight / 2
        }
        $('screenstop').onclick = () => {
          line.say({ do: 'stop' })
          $('screenstop').hidden = true
        }
        document.addEventListener('visibilitychange', looked)
      },
      came,
      mood,
      // THE LINE CAME BACK: A VIEWER STILL OPEN ASKS AGAIN.
      again: ask,
      asleep: tick,
    }
  })()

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
    Past.show().catch(() => {})
    const seen = () => !document.hidden && Badge.clear(room).catch(() => {})
    seen()
    document.addEventListener('visibilitychange', seen)
    const stream = $('stream')
    stream.addEventListener('scroll', () => {
      $('down').hidden = stream.scrollHeight - stream.scrollTop - stream.clientHeight < 300
    }, { passive: true })
    $('down').onclick = () => stream.scrollTo({ top: stream.scrollHeight, behavior: 'smooth' })
    $('mic').onclick = record
    Screen.start()
    $('mic').hidden = !navigator.mediaDevices || !window.MediaRecorder
  }
})()
