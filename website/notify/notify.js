// Subscribes this phone to the notifications of Happy on the person's computer, then has them send the subscription
// to themselves on WhatsApp, where Happy reads it. The page comes with Happy's public key (k), the person's own
// number (to) and Happy's name (n) from the QR code in Happy's settings.

const MARK = 'Happy notifications:'
const $ = (id) => document.getElementById(id)

function safe(text) {
  return text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)
}

function b64url(text) {
  return btoa(text).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

function bytes(key) {
  const plain = atob(key.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (key.length % 4)) % 4))
  return Uint8Array.from(plain, (c) => c.charCodeAt(0))
}

function same(buffer, wanted) {
  if (!buffer) return false
  const have = new Uint8Array(buffer)
  return have.length === wanted.length && have.every((b, i) => b === wanted[i])
}

function show(title, say, steps) {
  $('title').innerHTML = title
  $('say').textContent = say
  $('steps').hidden = !steps
  if (steps) $('steps').innerHTML = steps.map((step) => `<li><span>${step}</span></li>`).join('')
}

function feel(mood) {
  if (typeof Smile === 'undefined') return
  Smile.mood(mood === 'pleased' ? 'idle' : mood)
  if (mood === 'pleased') Smile.react('pleased')
}

const SHARE = '<svg class="glyph" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12M8 7l4-4 4 4M6 11H5v10h14V11h-1"/></svg>'
const WHATSAPP = '<svg class="wa" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2zm5.3 14.1c-.2.6-1.3 1.2-1.8 1.2-.5.1-1 .2-3.3-.7-2.8-1.1-4.5-3.9-4.7-4.1-.1-.2-1.1-1.5-1.1-2.8s.7-2 1-2.3c.2-.3.5-.3.7-.3h.5c.2 0 .4 0 .6.5l.8 2c.1.2.1.4 0 .5l-.4.6-.4.4c-.1.2-.3.3-.1.6.2.3.8 1.3 1.7 2.1 1.2 1 2.1 1.3 2.4 1.5.3.1.5.1.6-.1l.9-1.1c.2-.3.4-.2.6-.1l2 .9c.3.1.5.2.5.3.1.2.1.7-.1 1.3z"/></svg>'

// THE QUERY IS ALSO KEPT HERE: A PAGE ADDED TO THE HOME SCREEN MAY OPEN WITHOUT IT.
const query = new URLSearchParams(location.search)
const kept = JSON.parse(localStorage.getItem('happy') || '{}')
const key = query.get('k') || kept.k
const to = (query.get('to') || kept.to || '').replace(/\D/g, '')
const name = (query.get('n') || kept.n || 'Happy').slice(0, 40)
if (query.get('k')) localStorage.setItem('happy', JSON.stringify({ k: key, to, n: name }))

const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)
const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true

async function subscribe() {
  $('go').disabled = true
  feel('thinking')
  try {
    const allowed = await Notification.requestPermission()
    if (allowed !== 'granted') {
      feel('idle')
      show('Notifications are off', 'Turn on notifications for this page in the phone\'s settings, then open it again.')
      return
    }
    const worker = await navigator.serviceWorker.register('sw.js')
    await navigator.serviceWorker.ready
    const wanted = bytes(key)
    let sub = await worker.pushManager.getSubscription()
    // A SUBSCRIPTION FOR ANOTHER COMPUTER'S KEY IS REPLACED BY ONE FOR THIS ONE.
    if (sub && !same(sub.options.applicationServerKey, wanted)) {
      await sub.unsubscribe()
      sub = null
    }
    sub = sub || await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: wanted })
    const made = sub.toJSON()
    const given = b64url(JSON.stringify({ e: made.endpoint, p: made.keys.p256dh, a: made.keys.auth }))
    // PLAIN WORDS FIRST, SO THE CODE AFTER THEM DOES NOT LOOK ALARMING; HAPPY DELETES THE MESSAGE ONCE HE HAS READ IT.
    $('send').href = `https://wa.me/${to}?text=${encodeURIComponent(`Connecting my phone to ${name}. You can ignore this, it deletes itself.\n\n${MARK} ${given}`)}`
    $('go').hidden = true
    $('send').hidden = false
    feel('pleased')
    show('One more <em>tap</em>', `WhatsApp opens with a message to yourself. Send it, and ${name} knows this phone.`)
  } catch (error) {
    feel('idle')
    show('That didn\'t work', `This phone would not subscribe (${error.message || error}). Try again in a moment.`)
  } finally {
    $('go').disabled = false
  }
}

// BACK FROM WHATSAPP: THE PHONE SHOULD HEAR FROM HAPPY WITHIN SECONDS.
function sent() {
  $('send').hidden = true
  $('go').hidden = true
  // THE PREVIEW TURNS INTO THE TEST NOTIFICATION THAT IS ON ITS WAY.
  document.querySelector('.preview-body').textContent = 'This phone will now hear from me when I answer you on WhatsApp.'
  $('preview').classList.remove('landed')
  void $('preview').offsetWidth
  $('preview').classList.add('landed')
  feel('pleased')
  show('You\'re <em>set</em>', `${name} sends this phone a test notification in a few seconds. From now on, you'll hear from it whenever it answers you on WhatsApp.`)
}

$('preview-name').textContent = name
$('send').insertAdjacentHTML('afterbegin', WHATSAPP)
$('send').addEventListener('click', () => setTimeout(sent, 600))

if (typeof Smile !== 'undefined') {
  Smile.start(document.querySelector('canvas.face'))
  feel('idle')
}

if (!key || !to) {
  show('Open this from <em>Happy</em>', 'On your computer, open Happy\'s settings, then WhatsApp, then Notify my phone, and scan the code with this phone.')
  $('preview').hidden = true
} else if (ios && !standalone) {
  show('Add Happy to your <em>Home Screen</em>', 'iPhones only let apps on the Home Screen send notifications. It takes a few seconds.', [
    `Tap <b>Share</b> ${SHARE} below.`,
    'Tap <b>Add to Home Screen</b>, then <b>Add</b>.',
    'Open <b>Happy</b> from your Home Screen.',
  ])
  $('preview').hidden = true
} else if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
  show('This browser can\'t <em>notify</em>', ios ? 'Update the iPhone to iOS 16.4 or later.' : 'Open this page in Chrome.')
  $('preview').hidden = true
} else {
  show(`Hear from <em>${safe(name)}</em>`, 'When it answers you on WhatsApp, this phone shows it, like this:')
  $('go').hidden = false
  $('go').onclick = subscribe
  settled()
}

// A PHONE ALREADY SET UP FOR THIS COMPUTER IS TOLD SO, RATHER THAN ASKED AGAIN; IT CAN STILL BE SET UP AFRESH.
async function settled() {
  try {
    if (Notification.permission !== 'granted') return
    const worker = await navigator.serviceWorker.getRegistration()
    const sub = worker && await worker.pushManager.getSubscription()
    if (!sub || !same(sub.options.applicationServerKey, bytes(key))) return
  } catch (error) {
    return
  }
  feel('pleased')
  show('You\'re <em>set</em>', `This phone hears from ${name} whenever it answers you on WhatsApp. Not getting them? Set it up again.`)
  $('go').textContent = 'Set it up again'
  $('go').classList.replace('btn-main', 'btn-quiet')
}
