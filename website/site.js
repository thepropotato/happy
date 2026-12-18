// Happy using the computer at the top of the page, then a day in one scene, with him beside it.
(() => {
  // ONE FOR EACH WINDOW, IN THE SAME ORDER; look IS WHAT IT DOES TO THE WHOLE DESKTOP.
  const JOBS = [
    { ask: 'set up a call with Priya and Arjun at four and send them the invite.', answer: 'Done. They both have the invite for 4 pm, with a Meet link.' },
    { ask: 'order a chicken biryani for lunch from the usual place.', answer: 'Ordered. It’ll be there in about thirty-five minutes.' },
    { ask: 'play the Kesariya video song on YouTube, full volume.', answer: 'Playing, full volume.', look: 'is-dim' },
    { ask: 'the checkout page crashes on coupon codes. Get a coding agent to fix it.', answer: 'Fixed. The coupon field sent an empty value. All 48 tests pass.' },
  ]
  const TYPE = 40 // MILLISECONDS PER CHARACTER, ABOUT AS FAST AS IT WOULD BE SAID.
  const READ = 2800 // HOW LONG A RESULT STAYS BEFORE THE NEXT REQUEST.

  const $ = (pick) => document.querySelector(pick)
  const $$ = (pick) => [...document.querySelectorAll(pick)]
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches
  const desk = $('[data-desk]')
  const asked = $('[data-asked]')
  const answered = $('[data-answered]')
  const windows = $$('[data-win]')
  const picks = $$('[data-pick]')
  const rename = $('[data-rename]')
  const name = () => rename.value.trim() || 'Happy'
  const wait = (ms) => new Promise((done) => setTimeout(done, ms))

  // A WINDOWS VISITOR IS OFFERED THE WINDOWS DOWNLOAD FIRST.
  if (/win/i.test(navigator.userAgentData?.platform || navigator.platform)) {
    $$('[data-downloads]').forEach((group) => {
      const [mac, win] = group.children
      mac.className = 'other'
      win.className = 'btn'
      group.prepend(win)
    })
  }

  const clock = $('[data-clock]')
  const tick = () => { clock.textContent = new Date().toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }) }
  tick()
  setInterval(tick, 10000)

  // A LOUDNESS CURVE, SO THE MOUTH MOVES THE WAY IT DOES ON A REAL VOICE.
  function speak(text) {
    const seconds = text.length * 0.045 + 0.4
    const values = []
    for (let i = 0; i < seconds * 25; i++) values.push(0.03 + 0.1 * Math.abs(Math.sin(i * 0.9) * Math.sin(i * 0.37 + 1)))
    Smile.mood('speaking')
    Smile.envelope(values, seconds)
    return seconds * 1000
  }

  // EVERY PERFORMANCE TAKES A NUMBER; A NEWER ONE ENDS THE OLDER AT ITS NEXT STEP.
  let run = 0

  function set(index) {
    windows.forEach((each, at) => {
      each.classList.toggle('on', at === index)
      each.classList.remove('done')
    })
    picks.forEach((each, at) => each.setAttribute('aria-pressed', String(at === index)))
    desk.classList.remove('is-night', 'is-dim')
  }

  function carryOut(index) {
    windows[index].classList.add('done')
    if (JOBS[index].look) desk.classList.add(JOBS[index].look)
    answered.textContent = JOBS[index].answer
    answered.classList.remove('waiting')
  }

  async function perform(index) {
    const mine = ++run
    const line = `“Hey ${name()}, ${JOBS[index].ask}”`
    set(index)
    if (still) {
      asked.textContent = line
      carryOut(index)
      return false
    }

    answered.classList.add('waiting')
    asked.textContent = ''
    Smile.mood('listening')
    await wait(450)
    for (let n = 1; n <= line.length; n++) {
      if (mine !== run) return false
      asked.textContent = line.slice(0, n)
      Smile.level(0.05 + 0.1 * Math.abs(Math.sin(n * 0.8)))
      await wait(TYPE)
    }
    if (mine !== run) return false
    Smile.mood('thinking')
    await wait(650)
    if (mine !== run) return false

    carryOut(index)
    await wait(speak(JOBS[index].answer))
    if (mine !== run) return false
    Smile.mood('idle')
    Smile.react('pleased')
    await wait(READ)
    return mine === run
  }

  // ONE ROUND ON ARRIVAL, ENDING BACK IN DAYLIGHT. SCROLLING AWAY OR PICKING ONE ENDS IT.
  async function round() {
    for (let index = 0; index < JOBS.length; index++) if (!(await perform(index))) return
    set(0)
    asked.textContent = `“Hey ${name()}, ${JOBS[0].ask}”`
    carryOut(0)
  }

  // SAYS A LINE THAT IS ALREADY WRITTEN ON THE PAGE, THEN SETTLES.
  async function say(text, mine) {
    if (still) return
    await wait(speak(text))
    if (mine !== run) return
    Smile.mood('idle')
    Smile.react('pleased')
  }

  document.documentElement.classList.add('lively')
  Smile.start(...$$('.face'))
  Smile.mood('idle')
  picks.forEach((each, index) => each.addEventListener('click', () => perform(index)))

  // LEAVING THE DESKTOP LEAVES IT TIDY, WITH ITS FIRST REQUEST DONE. ELSEWHERE HE SAYS HIS LINE ONCE.
  let stop = desk
  function arrive(section) {
    if (section === stop) return
    const mine = ++run
    if (stop === desk) {
      set(0)
      asked.textContent = `“Hey ${name()}, ${JOBS[0].ask}”`
      carryOut(0)
    }
    stop = section
    Smile.mood('idle')
    const line = section.querySelector('[data-line]')
    if (line && !section.dataset.met) say(line.textContent, mine)
    section.dataset.met = '1'
  }
  const middle = new IntersectionObserver((entries) => entries.forEach((entry) => { if (entry.isIntersecting) arrive(entry.target) }), { rootMargin: '-50% 0px -50% 0px' })
  $$('[data-stop]').forEach((each) => middle.observe(each))
  round()

  // HE LEANS TOWARDS THE POINTER.
  if (!still && matchMedia('(hover: hover)').matches) {
    addEventListener('pointermove', (event) => $$('.face').forEach((each) => {
      const box = each.getBoundingClientRect()
      if (box.bottom < 0 || box.top > innerHeight) return
      const x = Math.max(-1, Math.min(1, (event.clientX - box.left - box.width / 2) / 500))
      const y = Math.max(-1, Math.min(1, (event.clientY - box.top - box.height / 2) / 400))
      each.style.translate = `${x * box.width * 0.035}px ${y * box.width * 0.025}px`
      each.style.rotate = `${x * 4}deg`
    }), { passive: true })
  }

  // THE DAY: FOUR MOMENTS IN ONE SCENE. shape IS THE OUTLINE OF WHAT HANDS ARE BUSY WITH, IN THE DRAWING'S 400.
  // via IS WHAT EACH COLOUR PASSES THROUGH ON THE WAY TO THE NEXT MOMENT, SO NO CHANGE GOES GREY IN THE MIDDLE.
  const DAY = [
    { clock: 7 * 60 + 40, top: '#FCEBD2', low: '#E3EEE2', words: '#14211A', stars: 0, fill: '#FFF8EA',
      via: { top: '#DDEBEA', low: '#EAF2E0', fill: '#F8D9A0' },
      shape: 'M88 128H312V272a74 74 0 0 1-74 74H162a74 74 0 0 1-74-74Z' },
    { clock: 12 * 60 + 45, top: '#AFD6E6', low: '#EAF1DC', words: '#14211A', stars: 0, fill: '#E9A552',
      via: { top: '#DCE9D2', low: '#F6E6BC', fill: '#DE8A58' },
      shape: 'M60 206C60 108 124 56 200 56S340 108 340 206V298a48 48 0 0 1-48 48H108a48 48 0 0 1-48-48Z' },
    { clock: 17 * 60 + 30, top: '#FBE3A6', low: '#F5C893', words: '#14211A', stars: 0, fill: '#B5533A',
      via: { top: '#8E5F94', low: '#C9718A', fill: '#E8967E' },
      shape: 'M92 190H308L284 330Q281 346 264 346H136Q119 346 116 330Z' },
    { clock: 21 * 60 + 10, top: '#1E2C50', low: '#0B1622', words: '#F1F6F0', stars: 1, fill: '#FFF6E8',
      shape: 'M92 152H308L282 346H118Z' },
  ]
  const day = $('[data-day]')
  const stage = $('[data-stage]')
  const thing = $('[data-thing]')
  const body = $('[data-body]')
  const backs = $$('[data-back]')
  const details = $$('[data-detail]')
  const time = $('[data-time]')
  const moments = $$('[data-moments] li')

  // EACH OUTLINE IS READ AS ITS REACH FROM ONE MIDDLE AT EVERY ANGLE, SO ANY TWO CAN BE BLENDED WITHOUT TWISTING.
  const MIDDLE = [200, 222]
  const TURNS = 360
  function reach(shape) {
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path')
    path.setAttribute('d', shape)
    const total = path.getTotalLength()
    const points = []
    for (let i = 0; i < 1800; i++) {
      const { x, y } = path.getPointAtLength((total * i) / 1800)
      points.push([Math.atan2(y - MIDDLE[1], x - MIDDLE[0]), Math.hypot(x - MIDDLE[0], y - MIDDLE[1])])
    }
    points.sort((one, two) => one[0] - two[0])
    const reached = []
    let k = 0
    for (let i = 0; i < TURNS; i++) {
      const angle = (i / TURNS) * 2 * Math.PI - Math.PI
      while (k < points.length - 1 && points[k][0] < angle) k++
      reached.push(points[k][1])
    }
    return reached
  }
  DAY.forEach((each) => { each.reach = reach(each.shape) })

  const blend = (a, b, t) => a + (b - a) * t
  const parts = (hex) => [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16))
  const colour = (a, b, t) => `rgb(${parts(a).map((each, at) => Math.round(blend(each, parts(b)[at], t))).join(' ')})`
  const through = (a, mid, b, t) => (t < 0.5 ? colour(a, mid, t * 2) : colour(mid, b, t * 2 - 1))
  const ease = (t) => (t < 0.5 ? 4 * t ** 3 : 1 - (2 - 2 * t) ** 3 / 2)

  let showing = 0
  let greeted = false

  function moment(index) {
    if (index !== showing) {
      showing = index
      moments.forEach((each, at) => {
        each.classList.toggle('on', at === index)
        each.classList.toggle('past', at < index)
      })
    }
    if (still) return
    const mine = ++run
    Smile.mood('listening')
    Smile.level(0.09)
    setTimeout(() => { if (mine === run) say(moments[index].querySelector('.he').textContent, mine) }, 1250)
  }

  // at IS WHERE THE DAY HAS GOT TO: 0 IS THE FIRST MOMENT, 1 THE SECOND, AND BETWEEN THEM ONE IS TURNING INTO THE OTHER.
  function draw(at) {
    const from = Math.min(DAY.length - 1, Math.floor(at))
    const to = Math.min(DAY.length - 1, from + 1)
    const t = at - from
    const a = DAY[from]
    const b = DAY[to]
    const via = a.via || a

    stage.style.setProperty('--top', through(a.top, via.top, b.top, t))
    stage.style.setProperty('--low', through(a.low, via.low, b.low, t))
    // THE SKY IS DARK ENOUGH FOR WHITE WORDS WELL BEFORE HALFWAY.
    stage.style.setProperty('--words', t < 0.2 ? a.words : b.words)
    $('.stars').style.opacity = blend(a.stars, b.stars, t)

    const minutes = Math.round(blend(a.clock, b.clock, t) / 5) * 5
    time.textContent = `${Math.floor(minutes / 60) % 12 || 12}:${String(minutes % 60).padStart(2, '0')} ${minutes < 720 ? 'am' : 'pm'}`

    let line = ''
    for (let i = 0; i < TURNS; i++) {
      const angle = (i / TURNS) * 2 * Math.PI - Math.PI
      const far = blend(a.reach[i], b.reach[i], t)
      line += `${i ? 'L' : 'M'}${(MIDDLE[0] + Math.cos(angle) * far).toFixed(1)} ${(MIDDLE[1] + Math.sin(angle) * far).toFixed(1)}`
    }
    body.setAttribute('d', `${line}Z`)
    body.setAttribute('fill', through(a.fill, via.fill, b.fill, t))

    // WHAT BELONGS TO ONE THING SHRINKS INTO THE BODY BEFORE THE NEXT THING'S GROWS OUT OF IT.
    const worn = (at) => (at === from ? (from === to ? 1 : Math.max(0, 1 - t / 0.45)) : at === to ? Math.max(0, (t - 0.55) / 0.45) : 0)
    ;[details, backs].forEach((layer) => layer.forEach((each, at) => {
      each.setAttribute('opacity', Math.min(1, worn(at) * 1.6))
      each.style.transform = `scale(${0.6 + 0.4 * worn(at)})`
    }))

    // A SQUASH AND A TWIST ON THE WAY THROUGH, SO IT TURNS RATHER THAN FADES.
    const pull = Math.sin(t * Math.PI)
    thing.style.transform = `rotate(${pull * (from % 2 ? 7 : -7)}deg) scale(${1 + pull * 0.07}, ${1 - pull * 0.1})`

  }

  // SCROLLING ONLY CHOOSES THE MOMENT. THE CHANGE THEN PLAYS ITSELF TO THE END, SO IT NEVER STOPS HALFWAY.
  const CHANGE = 1000
  let at = 0
  let trip = 0

  function travel(to) {
    const mine = ++trip
    const from = at
    const lasts = CHANGE * Math.sqrt(Math.abs(to - from))
    if (still || !lasts) {
      at = to
      return draw(at)
    }
    const began = performance.now()
    const step = (now) => {
      if (mine !== trip) return
      const done = Math.max(0, Math.min(1, (now - began) / lasts))
      at = from + (to - from) * ease(done)
      draw(at)
      if (done < 1) requestAnimationFrame(step)
    }
    requestAnimationFrame(step)
  }

  function look() {
    const box = day.getBoundingClientRect()
    if (box.bottom < 0 || box.top > innerHeight) {
      greeted = false
      return
    }
    const along = Math.max(0, Math.min(0.999, -box.top / (box.height - innerHeight)))
    const index = Math.floor(along * DAY.length)
    const pinned = box.top <= innerHeight * 0.35 && box.bottom >= innerHeight * 0.65
    if (index !== showing) travel(index)
    if (index === showing && (greeted || !pinned)) return
    if (stop === desk) arrive(day)
    stop = day
    greeted = true
    moment(index)
  }

  let due = false
  const glance = () => {
    if (due) return
    due = true
    requestAnimationFrame(() => {
      due = false
      look()
    })
  }
  addEventListener('scroll', glance, { passive: true })
  addEventListener('resize', glance)
  draw(0)
  look()

  // POKE HIM AND HE HAS SOMETHING TO SAY ABOUT IT.
  const POKED = ['That tickles.', 'You know you can just talk to me.', 'Hands? How old-fashioned.', 'I’m telling Mom.', 'All right, one more.', 'That was it. That was the one more.']
  let pokes = 0
  $('[data-poke]').addEventListener('click', () => {
    const aside = $('.meet [data-line]')
    aside.textContent = POKED[pokes++ % POKED.length]
    if (!still) $('[data-poke]').animate({ scale: ['1 1', '1.12 0.78', '0.94 1.1', '1 1'] }, { duration: 480, easing: 'ease-out' })
    say(aside.textContent, ++run)
  })

  // THE SAME ANSWER IN FOUR MANNERS, THE WAY THE APP KEEPS ONE IT IS GIVEN.
  const MANNERS = [
    'Done. All 48 tests pass. Want me to push it?',
    'Aye, the foe is vanquished. All eight and forty tests stand victorious. Shall I send it forth?',
    'It is, and all 48 tests pass. Shall I push it, or would you care to look first?',
    'Done, all 48 pass. Now push it and go to bed, it’s two in the morning.',
  ]
  let turn = 0
  const voices = $$('[data-voice]')
  const sample = $('[data-sample]')
  voices.forEach((each, index) => each.addEventListener('click', async () => {
    const mine = ++run
    const latest = ++turn
    voices.forEach((other) => other.setAttribute('aria-pressed', String(other === each)))
    sample.classList.add('waiting')
    Smile.mood('thinking')
    await wait(still ? 0 : 260)
    if (latest !== turn) return
    sample.textContent = MANNERS[index]
    sample.classList.remove('waiting')
    if (mine === run) say(MANNERS[index], mine)
  }))

  // AN ANSWER UNROLLS AND ROLLS BACK UP, AND CAN BE TURNED ROUND HALFWAY.
  $$('.faq details').forEach((item) => {
    const summary = item.querySelector('summary')
    const answer = item.querySelector('p')
    let moving = null

    summary.addEventListener('click', (event) => {
      event.preventDefault()
      const opening = !item.classList.contains('opened')
      const from = item.offsetHeight
      const seen = item.open ? getComputedStyle(answer).opacity : 0
      item.classList.toggle('opened', opening)
      moving?.forEach((each) => each.cancel())
      moving = null
      if (opening) item.open = true
      if (still) {
        item.open = opening
        return
      }

      const shut = summary.offsetHeight + 1
      const to = opening ? shut + answer.offsetHeight : shut
      const pace = { duration: opening ? 420 : 320, easing: 'cubic-bezier(0.3, 0, 0.1, 1)', fill: 'both' }
      const height = item.animate({ height: [`${from}px`, `${to}px`] }, pace)
      const fade = answer.animate({ opacity: [seen, opening ? 1 : 0], translate: opening ? ['0 -8px', '0 0'] : ['0 0', '0 -8px'] }, pace)
      moving = [height, fade]
      // STARTED NOW, FROM A HEIGHT ALREADY SET, OR THE WHOLE ANSWER SHOWS FOR A FRAME BEFORE THE FIRST ONE.
      item.style.height = `${from}px`
      moving.forEach((each) => { each.startTime = document.timeline.currentTime })
      height.onfinish = () => {
        item.open = opening
        item.style.height = ''
        height.cancel()
        fade.cancel()
        moving = null
      }
    })
    // THE BROWSER CAN OPEN ONE ITSELF, WHEN A SEARCH ON THE PAGE FINDS WORDS INSIDE IT.
    item.addEventListener('toggle', () => { if (!moving) item.classList.toggle('opened', item.open) })
  })

  // A NEW NAME IS USED EVERYWHERE HE IS SPOKEN TO.
  rename.addEventListener('input', () => $$('[data-name]').forEach((each) => { each.textContent = name() }))
})()
