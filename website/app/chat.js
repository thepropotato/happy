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

  // ── FILES HAPPY SENT ──

  const Files = (() => {
    const asked = new Map()

    return {
      button(path) {
        const made = element('button', 'main file', `Open ${path.split(/[\\/]/).pop()}`)
        made.type = 'button'
        made.onclick = () => {
          made.disabled = true
          const words = made.textContent
          made.textContent = 'Getting it…'
          asked.set(path, { made, words })
          line.say({ do: 'file', path })
          setTimeout(() => {
            if (asked.has(path)) Files.came({ path, error: `${computer()} didn't answer. Try again.` })
          }, 60_000)
        }
        return made
      },
      // A TAP HAS TO BE BEHIND SHARING ON A PHONE, AND THE FIRST ONE WAS SPENT FETCHING, SO THE BUTTON ASKS FOR ANOTHER.
      came(said) {
        const held = asked.get(said.path)
        if (!held) return
        asked.delete(said.path)
        held.made.disabled = false
        if (said.error) {
          held.made.textContent = said.error
          setTimeout(() => (held.made.textContent = held.words), 4000)
          return
        }
        const bytes = Uint8Array.from(atob(said.data), (c) => c.charCodeAt(0))
        const file = new File([bytes], said.name, { type: said.type })
        held.made.textContent = `Save ${said.name}`
        held.made.onclick = async () => {
          if (navigator.canShare && navigator.canShare({ files: [file] })) {
            await navigator.share({ files: [file] }).catch(() => {})
            return
          }
          const link = document.createElement('a')
          link.href = URL.createObjectURL(file)
          link.download = said.name
          link.click()
          setTimeout(() => URL.revokeObjectURL(link.href), 60_000)
        }
      },
    }
  })()

  // ── VOICE NOTES ──

  function voice(said) {
    const bytes = Uint8Array.from(atob(said.data), (c) => c.charCodeAt(0))
    const player = document.createElement('audio')
    player.className = 'voice'
    player.controls = true
    player.src = URL.createObjectURL(new Blob([bytes], { type: 'audio/mpeg' }))
    const turns = document.querySelectorAll('#stream .turn')
    if (turns.length) turns[turns.length - 1].append(player)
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
      $('clock').textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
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

  // ── THE SCREEN THE KEYBOARD LEAVES ──

  function fit() {
    const tall = window.visualViewport ? visualViewport.height : innerHeight
    document.documentElement.style.setProperty('--tall', `${tall}px`)
    document.body.classList.toggle('typing', document.activeElement === $('typed'))
    scrollTo(0, 0)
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
    file: Files.button,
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
    $('mic').onclick = record
    $('mic').hidden = !navigator.mediaDevices || !window.MediaRecorder
    fit()
    if (window.visualViewport) visualViewport.addEventListener('resize', fit)
    $('typed').addEventListener('focus', fit)
    $('typed').addEventListener('blur', fit)
  }
})()
