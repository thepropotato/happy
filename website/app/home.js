// THE FIRST SCREEN: THIS PHONE'S COMPUTERS, AND ADDING ONE.

const node = (id) => document.getElementById(id)
const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)
const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true

const STATES = { idle: 'Ready', listening: 'Listening', hearing: 'Busy', thinking: 'Busy', speaking: 'Speaking', loading: 'Starting' }

let lines = []
let install = null

addEventListener('beforeinstallprompt', (event) => {
  event.preventDefault()
  install = event
})

function only(id) {
  for (const each of ['home', 'ask', 'scan']) node(each).hidden = each !== id
  if (id !== 'home') {
    for (const line of lines) line.close()
    lines = []
  }
}

function ask({ title, say, steps, go, other, mood = 'idle' }) {
  only('ask')
  Smile.mood(mood)
  node('title').textContent = title
  node('say').textContent = say
  node('steps').hidden = !steps
  // ONLY EVER THIS PAGE'S OWN WORDS.
  node('steps').innerHTML = (steps || []).map((each) => `<li><span>${each}</span></li>`).join('')
  for (const [id, what] of [['go', go], ['other', other]]) {
    const button = node(id)
    button.hidden = !what
    button.disabled = false
    if (what) [button.textContent, button.onclick] = what
  }
}

// ONE LINE OF AN ANSWER, WITHOUT THE MARKS THAT SHAPE IT IN THE CONVERSATION.
const plain = (text) => (text || '').replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/[*`#]+|(^|\s)[-•](?=\s)/g, ' ').replace(/\s+([.,!?])/g, '$1').replace(/\s+/g, ' ').trim()

// ── THE COMPUTERS ──

function home() {
  only('home')
  for (const line of lines) line.close()
  node('computers').innerHTML = ''

  lines = Object.entries(Kept.all().computers).map(([room, known]) => {
    const card = element('a', 'computer')
    const name = element('b', '', known.computer)
    const how = element('span', 'how')
    const word = element('span', '', 'Connecting')
    const last = element('span', 'last', plain(known.last))

    card.href = `chat.html?c=${room}`
    card.style.setProperty('--colour', known.colour || '#658761')
    how.append(element('span', 'dot'), word)
    const unread = element('span', 'unread')
    unread.hidden = true
    Badge.read().then((counts) => {
      unread.hidden = !counts[room]
      unread.textContent = counts[room] || ''
    }).catch(() => {})
    card.append(name, how, last, unread)
    node('computers').append(card)

    const line = new Line(room, {
      opened: () => {
        line.say({ do: 'look' })
        line.expect()
      },
      there: (awake) => {
        card.classList.toggle('there', awake === true)
        if (awake !== true) word.textContent = awake === false ? 'Asleep' : 'Connecting'
      },
      heard: (said) => {
        if (said.is === 'forgotten') {
          Kept.forget(room)
          start()
        } else if (said.is === 'unknown') {
          word.textContent = 'Not connected'
        } else if (said.state) {
          word.textContent = STATES[said.state] || 'Ready'
        }
        if (said.is !== 'look') return
        name.textContent = said.computer
        last.textContent = plain(said.last)
        Kept.update(room, { last: said.last })
      },
    })
    return line
  })
}

// ── ADDING ONE ──

function connect(code) {
  const already = Kept.computer(code.room)
  ask({
    title: `Connect to ${code.computer}`,
    say: Ring.possible() ? 'Your phone will ask about notifications, so you hear from Happy when this app is closed.'
      : 'You can talk to Happy there from this phone.',
    go: [already ? 'Connect again' : 'Connect', () => connecting(code)],
    other: Object.keys(Kept.all().computers).length ? ['Not now', home] : null,
  })
}

async function connecting(code) {
  node('go').disabled = true
  node('go').textContent = 'Connecting…'
  Smile.mood('thinking')
  let push
  try {
    push = await Ring.address(true)
  } catch (error) {
    console.warn(error) // IT STILL CONNECTS; THE CONVERSATION OFFERS NOTIFICATIONS AGAIN.
  }
  try {
    const room = await pairWith(code, push)
    location.replace(`chat.html?c=${room}`)
  } catch (error) {
    const why = {
      spent: ['That code has run out', 'Each code works once, for ten minutes. Get a new one in Happy\'s settings, under Phone.'],
      quiet: [`${code.computer} didn't answer`, 'Check that Happy is open there and online, then try again.'],
    }[error.message] || ['Couldn\'t connect', 'Check that this phone is online, then try again.']
    ask({ title: why[0], say: why[1], go: error.message === 'spent' ? ['Scan a new code', scan] : ['Try again', () => connecting(code)], other: ['Back', start] })
  }
}

let camera = null
let reader = null

// WHAT READS A CODE IS LARGE, AND WANTED ONLY HERE.
function reading() {
  reader = reader || new Promise((resolve, reject) => {
    const script = document.createElement('script')
    script.src = 'vendor/jsQR.js'
    script.onload = resolve
    script.onerror = () => {
      reader = null
      script.remove()
      reject(new Error('offline'))
    }
    document.head.append(script)
  })
  return reader
}

async function scan() {
  only('scan')
  const video = node('video')
  const canvas = document.createElement('canvas')
  const sight = canvas.getContext('2d', { willReadFrequently: true })

  try {
    await reading()
  } catch (error) {
    ask({ title: 'Couldn\'t open the scanner', say: 'Check that this phone is online, then try again.', go: ['Try again', scan], other: ['Back', start] })
    return
  }
  if (node('scan').hidden) return
  try {
    camera = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } })
  } catch (error) {
    ask({ title: 'Happy can\'t see', say: 'Allow the camera for this app in your phone\'s settings, then try again.', go: ['Try again', scan], other: ['Back', start] })
    return
  }
  video.srcObject = camera
  await video.play()

  const look = () => {
    if (!camera) return
    if (video.videoWidth) {
      const scale = Math.min(1, 720 / Math.max(video.videoWidth, video.videoHeight))
      canvas.width = video.videoWidth * scale
      canvas.height = video.videoHeight * scale
      sight.drawImage(video, 0, 0, canvas.width, canvas.height)
      const found = jsQR(sight.getImageData(0, 0, canvas.width, canvas.height).data, canvas.width, canvas.height)
      const code = found && readCode(found.data)
      if (code) {
        unscan()
        connect(code)
        return
      }
    }
    setTimeout(look, 120)
  }
  look()
}

function unscan() {
  if (camera) for (const track of camera.getTracks()) track.stop()
  camera = null
}

// ── WHERE TO BEGIN ──

function start() {
  const held = Kept.all()
  const rooms = Object.keys(held.computers)
  const code = readCode(location.hash)

  // A HOME SCREEN ICON KEEPS THE ADDRESS IT WAS MADE FROM, CODE AND ALL, SO ONE ALREADY USED IS PASSED OVER.
  if (code && !held.used.includes(code.secret)) {
    if (ios && !standalone) {
      ask({
        title: 'Add Happy to your Home Screen',
        say: 'That is where an iPhone keeps apps like this one, and lets them notify you.',
        steps: ['Tap <b>Share</b> in the browser.', 'Tap <b>Add to Home Screen</b>, then <b>Add</b>.', 'Open <b>Happy</b> from your Home Screen.'],
      })
      return
    }
    connect(code)
    return
  }
  if (rooms.length) {
    if (!straight()) home()
    return
  }
  ask({
    title: 'Happy, on your phone',
    say: 'On your computer, open Happy\'s settings, then Phone, and scan the code it shows.',
    go: ['Scan the code', scan],
    other: install ? ['Add to Home Screen', () => install.prompt()] : null,
  })
}

node('add').onclick = scan
node('unscan').onclick = () => {
  unscan()
  start()
}

Aurora.start(node('aurora'))
Smile.start(node('face'))
addEventListener('hashchange', start)
// BACK TO THE LIST FROM ELSEWHERE, WHAT IS UNREAD MAY HAVE CHANGED.
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && !node('home').hidden) home()
})
if (!leaving) start()
