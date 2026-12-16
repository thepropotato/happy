// WHAT WAS SAID, IN THE ORDER IT HAPPENED. THE EXCHANGE IS THE BLOCK, NOT THE
// LINE: WHAT WAS ASKED, WHAT WAS REACHED FOR, AND WHAT CAME BACK, TOGETHER.

const ONE_LINE = 56

const TICK_MS = 100

// LONG ENOUGH TO COVER THE FACE FOLDING AWAY, WHICH IS 260ms OF PANE TRANSITION.
const SETTLING_MS = 400

// A FRAME, SO THE END STAYS IN VIEW WHILE THE FACE IS STILL FOLDING.
const FOLD_MS = 16

// WHICH STATES EARN A LINE AT THE FOOT OF THE EXCHANGE. NOT speaking: THOSE
// WORDS ARE ALREADY ARRIVING.
const BUSY = { hearing: true, thinking: true, listening: true }

const BELL =
  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">' +
  '<path d="M6 9a6 6 0 0 1 12 0c0 6 2.5 7.5 2.5 7.5h-17S6 15 6 9" /><path d="M10.2 20.5a2 2 0 0 0 3.6 0" /></svg>'

const Talk = (() => {
  let stream = null
  let turn = null // THE EXCHANGE EVERYTHING IS LANDING IN.
  let prose = null // THE ANSWER BLOCK STILL BEING FILLED IN.
  let status = null // THE ONE LINE SAYING WHAT IS HAPPENING RIGHT NOW.
  let mood = null // THE LAST THING WE WERE TOLD HE WAS DOING.
  let speed = 1
  let speeds = [0.75, 1, 1.25, 1.5, 1.75]
  let speedPill = null
  let speaking = false

  function pace() {
    if (speedPill) speedPill.remove()
    speedPill = null
    if (!speaking || !stream) return

    const reply = [...stream.querySelectorAll('.line.happy')].pop()
    if (!reply) return

    speedPill = element('button', 'speech-speed', `${speed}x`)
    speedPill.type = 'button'
    speedPill.setAttribute('aria-label', `Speaking at ${speed}x. Change speaking speed`)
    speedPill.onclick = () => {
      speed = speeds[(speeds.indexOf(speed) + 1) % speeds.length]
      ask({ do: 'set', key: 'speech_speed', value: speed })
      pace()
    }
    reply.append(speedPill)
  }

  const running = new Map() // id → A CALL THAT HAS STARTED AND NOT FINISHED.
  let ticking = null
  let holding = null // KEEPING THE END IN VIEW WHILE A SEND SETTLES.

  function clock(seconds) {
    if (seconds === null || seconds === undefined) return null

    return seconds < 1 ? `${Math.round(seconds * 1000)}ms` : `${seconds.toFixed(2)}s`
  }

  // A TOKEN COUNT SHORT ENOUGH TO SIT BESIDE A CLOCK. 12664 IS 12.7k.
  function count(tokens) {
    if (!tokens) return null

    return tokens < 1000 ? String(tokens) : `${(tokens / 1000).toFixed(1)}k`
  }

  function pinned() {
    return stream.scrollHeight - stream.scrollTop - stream.clientHeight < 60
  }

  function settle(was) {
    if (was) stream.scrollTop = stream.scrollHeight
  }

  // A SEND GOES TO THE BOTTOM FROM WHEREVER YOU HAD SCROLLED, WHERE AN ANSWER ARRIVING
  // ONLY FOLLOWS IF YOU WERE ALREADY DOWN THERE.
  function bottom() {
    stream.scrollTop = stream.scrollHeight

    // THE FACE FOLDS AWAY OVER A QUARTER SECOND WHEN THE FIRST THING IS SENT, AND THE
    // STREAM IS GROWING TALLER FOR ALL OF IT, SO ONE SCROLL NOW LANDS SHORT OF THE END.
    if (holding) return

    holding = setInterval(() => {
      stream.scrollTop = stream.scrollHeight
    }, FOLD_MS)

    // AN ANSWER CAN START ARRIVING INSIDE THAT WINDOW, AND FOLLOWING IT IS pinned()'S
    // DECISION RATHER THAN THIS ONE, SO THE HOLD IS LET GO OF THE MOMENT IT IS OVER.
    setTimeout(() => {
      clearInterval(holding)
      holding = null
    }, SETTLING_MS)
  }

  function cut(text, most) {
    const said = String(text).replace(/\s+/g, ' ').trim()

    return said.length > most ? `${said.slice(0, most - 1)}…` : said
  }

  // ── THE EXCHANGE ──

  // NOTHING IS BUILT WITH IT: EVERY PART OF A TURN IS OPTIONAL.
  function begun() {
    const box = element('div', 'turn')

    stream.append(box)

    turn = box
    prose = null

    return box
  }

  function within() {
    return turn || begun()
  }

  // EVERYTHING ARRIVES THROUGH HERE, SO THE ORDER ON SCREEN IS WHAT HAPPENED.
  function land(node, keep) {
    const was = pinned()

    within().append(node)

    // ANYTHING THAT IS NOT MORE OF THE ANSWER CLOSES THE ANSWER.
    if (!keep) prose = null

    bump()
    settle(was)

    return node
  }

  // THE LIVE LINE IS A FOOTER, NOT AN EVENT: IT GOES BACK TO THE BOTTOM.
  function bump() {
    if (status && status.parentElement) status.parentElement.append(status)
  }

  // A RUNNING CALL ALREADY HAS ITS OWN PULSING DOT AND CLOCK, SO THE LIVE LINE
  // STANDS DOWN WHILE ONE RUNS AND COMES BACK WHEN THE LAST ONE FINISHES.
  function revise() {
    if (!turn || !mood || !BUSY[mood.state] || running.size) {
      if (status) status.remove()

      status = null

      return
    }

    if (!status) {
      status = element('div', 'doing')
      status.append(element('span', 'beat'), element('span', 'word', ''))
    }

    status.querySelector('.word').textContent = mood.word || mood.state

    const was = pinned()

    turn.append(status)
    settle(was)
  }

  // ── WHAT WAS SAID ──

  // WHAT HE SAYS IS MARKDOWN AND IS DRAWN AS IT. WHAT A PERSON SAID IS LEFT
  // ALONE: IT CAME OFF A MICROPHONE, WHERE A STAR IS A STAR.
  function make(who, text) {
    const line = element('div', `line ${who}`)
    const words = element('div', 'words')

    if (who === 'happy') Prose.write(words, text)
    else Prose.plain(words, text)

    line.append(words)

    return { line, words }
  }

  function add(who, text) {
    const built = make(who, text)

    land(built.line, who === 'happy')

    if (who === 'happy') prose = built
    pace()

    return built
  }

  // ── WHAT WAS NEVER HEARD ──

  // AN INVISIBLE CHARACTER SURVIVES MARKDOWN, SO IT MARKS WHERE THE CUT LANDS IN THE DRAWN ANSWER.
  const MARK = '\u2063'

  // A LIST OR HEADING MARKER STAYS AT THE START OF ITS LINE, OR THE LINE STOPS BEING ONE.
  const OPENER = /^(?:\s*(?:[-*+]|\d+[.)]|#{1,6}|>)\s+)+/

  function faded(text) {
    if (!text.data.trim()) return

    const span = element('span', 'unsaid')

    text.replaceWith(span)
    span.append(text)
  }

  // EVERY WORD AFTER THE MARK FADES; WITHOUT ONE, THE WHOLE BLOCK DOES.
  function fade(words, marked) {
    const walker = document.createTreeWalker(words, NodeFilter.SHOW_TEXT)
    const texts = []
    let on = !marked

    while (walker.nextNode()) texts.push(walker.currentNode)

    for (const text of texts) {
      if (on) {
        faded(text)
        continue
      }

      const at = text.data.indexOf(MARK)

      if (at < 0) continue

      const after = text.splitText(at)

      after.data = after.data.slice(MARK.length)
      faded(after)
      on = true
    }
  }

  // HE WAS CUT OFF IN THIS SENTENCE: FROM ITS START TO THE END OF THE ANSWER WAS NEVER HEARD.
  function dim(box, sentence) {
    if (!box || !sentence) return

    const lines = [...box.querySelectorAll('.line.happy .words')]
    const from = lines.findIndex((words) => (words.raw || '').includes(sentence))

    if (from < 0) return

    const words = lines[from]
    const raw = words.raw
    const at = raw.indexOf(sentence) + (sentence.match(OPENER) || [''])[0].length

    Prose.write(words, raw.slice(0, at) + MARK + raw.slice(at))
    words.raw = raw

    fade(words, true)

    for (const later of lines.slice(from + 1)) fade(later, false)
  }

  // ── ONE CALL ──

  // A TOOL NAME ALONE IS "search" FOUR TIMES IN A ROW.
  function gist(args) {
    if (args === undefined || args === null) return ''
    if (typeof args !== 'object') return cut(args, ONE_LINE)

    // ONLY PLAIN VALUES SPEAK FOR THE CALL; A NESTED OBJECT IS NOT A PHRASE.
    const plain = Object.values(args).filter(
      (each) => each !== null && each !== '' && typeof each !== 'object',
    )

    if (plain.length) return cut(plain.join(' · '), ONE_LINE)

    const held = Object.keys(args).length

    return held ? `${held} ${held === 1 ? 'field' : 'fields'}` : ''
  }

  // AN "ASKED {}" TELLS A READER LESS THAN NOTHING, SO IT DOES NOT EARN THE ROOM.
  function worth(args) {
    if (args === undefined || args === null) return false
    if (typeof args === 'object') return Object.keys(args).length > 0

    return String(args).trim() !== ''
  }

  function body(value) {
    if (typeof value === 'string') return value

    const whole = JSON.stringify(value, null, 2) || String(value)

    return whole.length <= ONE_LINE ? JSON.stringify(value) : whole
  }

  // A TOOL THAT RETURNED NOTHING, OR NOTHING BUT WHITESPACE, HAS NO OUTPUT TO OPEN.
  function returned(each) {
    if (each.result === undefined || each.result === null) return null

    const said = typeof each.result === 'string' ? each.result : body(each.result)

    return String(said).trim() ? String(said) : null
  }

  // A HOME FOLDER IS THE SAME ON EVERY ROW, SO IT IS SAID ONCE AS ~.
  function homed(text) {
    return String(text).replace(/(?:\/Users|\/home)\/[^/\s]+/g, '~')
  }

  function line(box, key, value, kind) {
    box.append(element('div', 'key', key), element('div', kind ? `value ${kind}` : 'value', value))
  }

  // WHAT IS UNDER THE FOLD, AS ONE LEDGER: THE TOOL, WHAT IT WAS HANDED, A RULE,
  // AND WHAT CAME BACK. null MEANS THE ROW HAS NOTHING TO OPEN.
  function detail(each, read) {
    const said = returned(each)
    const args = worth(each.args) ? each.args : null

    if (!args && !said) return null

    const box = element('div', 'inside')
    const tool = element('div', 'value')

    tool.append(element('span', 'called', each.name || ''))

    for (const part of [read, clock(each.seconds)]) if (part) tool.append(element('span', 'meta', ` · ${part}`))

    box.append(element('div', 'key', 'tool'), tool)

    // AN EMPTY ARGUMENT TELLS A READER NOTHING; ANYTHING NESTED STAYS JSON.
    if (args && typeof args === 'object' && !Array.isArray(args)) {
      for (const [key, value] of Object.entries(args)) {
        if (value === null || String(value).trim() === '') continue

        line(box, key, typeof value === 'object' ? body(value) : homed(value), 'code')
      }
    } else if (args) {
      line(box, 'asked', body(args), 'code')
    }

    if (said) {
      box.append(element('div', 'rule'))
      line(box, each.failed ? 'error' : 'result', homed(said), 'back')
    }

    return box
  }

  // ONE CALL AS ONE LINE, LIVE OR READ BACK NEXT WEEK. WHY COMES BEFORE THE
  // ARGUMENTS: IT IS THE SAME THING IN A SENTENCE A PERSON READS.
  function call(each, live) {
    const row = element('div', live ? 'call running' : 'call')
    const face = element('button', 'face')

    if (each.id) row.dataset.id = each.id
    if (each.failed) row.classList.add('failed')

    // WHY LEADS: IT IS THE HALF A PERSON READS. THE TOOL'S OWN NAME IS FOR WHOEVER IS DEBUGGING.
    const summary = each.why || gist(each.args)

    face.append(element('span', 'dot'), element('span', 'why', summary || each.name || 'a tool'))

    if (summary) face.append(element('span', 'what', each.name || ''))

    // WHAT THE ROUND THAT ASKED FOR THIS COST. IT ARRIVES WITH THE FINISHED CALL,
    // THE SAME AS THE REASON DOES, SO A RUNNING ROW SHOWS ONLY ITS CLOCK.
    const read = live ? null : count((each.spent || {}).read)

    if (read) face.append(element('span', 'tokens', read))

    face.append(element('span', 'took', live ? '' : clock(each.seconds) || ''))

    const inside = detail(each, read)

    if (!inside) {
      face.classList.add('shut')
      row.append(face)

      return row
    }

    face.append(element('span', 'go', '›'))

    face.onclick = () => row.classList.toggle('open')
    row.append(face, inside)

    // WHAT HE SENT TO THEIR PHONE IS SHOWN THERE AS WHAT IT IS, UNDER THE ROW THAT SENT IT.
    if (!live && !each.failed && window.happy.sent && /(^|__)send_to_phone$/.test(each.name || '')) {
      const given = element('div', 'given')

      given.append(row, ...window.happy.sent(each.args || {}, Boolean(each.id)))

      return given
    }

    return row
  }

  // WHAT HAPPY STARTED BY HIMSELF, LIKE NEWS OF A JOB. NOBODY SAID IT, SO IT IS A ROW LIKE
  // A CALL'S AND NOT A BUBBLE. IT ALWAYS OPENS: THAT IS ALSO HOW A LONG LINE IS READ WHOLE.
  function notice(text, about) {
    const row = element('div', 'call notice')
    const face = element('button', 'face')

    const bell = element('span', 'bell')

    bell.innerHTML = BELL
    face.append(bell, element('span', 'why', text), element('span', 'go', '›'))
    face.onclick = () => row.classList.toggle('open')
    row.append(face)

    const held = Object.entries(about || {})

    if (held.length) {
      const inside = element('div', 'inside')

      for (const [key, value] of held) line(inside, key, homed(value), 'back')
      row.append(inside)
    }

    return row
  }

  // ── CALLS THAT ARE STILL GOING ──

  function tick() {
    for (const [, held] of running) {
      const took = held.row.querySelector('.took')

      if (took) took.textContent = clock((performance.now() - held.started) / 1000)
    }
  }

  function watching() {
    if (ticking === null) ticking = setInterval(tick, TICK_MS)
  }

  function idle() {
    if (running.size || ticking === null) return

    clearInterval(ticking)
    ticking = null
  }

  // A CLOCK TICKING ON A ROW NO LONGER ON SCREEN IS A TIMER THAT NEVER STOPS.
  function forget() {
    running.clear()
    idle()
  }

  // ── READING A TURN BACK ──

  // MARKDOWN IS A BLOCK LANGUAGE READ A LINE AT A TIME, SO A CUT LANDING MID LINE
  // WOULD LEAVE HALF A LIST ITEM IN ONE BLOCK AND HALF IN THE NEXT. THE CUT GOES
  // BACK TO THE START OF THAT LINE, WHICH IS AT MOST ONE LINE EARLY AND WHOLE.
  function edge(reply, at) {
    if (at <= 0 || at >= reply.length) return at

    const before = reply.lastIndexOf('\n', at - 1)

    return before + 1 // -1 BECOMES 0: THE CUT WAS INSIDE THE VERY FIRST LINE.
  }

  // THE CALLS CARRY HOW MUCH OF THE ANSWER HAD BEEN SAID WHEN EACH WAS REACHED
  // FOR, SO THE ANSWER IS CUT AT THOSE POINTS AND THE CALLS GO IN THE GAPS.
  function replay(each) {
    const box = begun()

    if (each.message) box.append(each.unasked ? notice(each.message, each.about) : make('you', each.message).line)

    const reply = each.reply || ''
    let at = 0

    for (const one of each.tools || []) {
      const upto = Number.isFinite(one.after)
        ? Math.min(Math.max(edge(reply, one.after), at), reply.length)
        : at

      if (upto > at) box.append(make('happy', reply.slice(at, upto)).line)

      at = upto
      box.append(call(one))
    }

    if (at < reply.length) box.append(make('happy', reply.slice(at)).line)

    dim(box, each.unsaid)

    // A TURN FROM BEFORE THIS RUN SHOWS ITS TOTAL, LIKE A LIVE ONE.
    if (each.seconds != null) box.append(element('div', 'spent', clock(each.seconds)))
  }

  function bare() {
    const empty = stream.querySelector('.empty')

    if (empty) empty.remove()
  }

  function wipe() {
    stream.innerHTML = ''

    turn = null
    prose = null
    status = null

    forget()
  }

  return {
    start(node) {
      stream = node
    },

    // OPENING THE PANEL IS COMING BACK TO THE CONVERSATION, WHICH IS AT ITS END.
    // THE PANEL WAS HIDDEN, SO ITS HEIGHT IS ONLY KNOWN A FRAME OR TWO AFTER IT SHOWS.
    latest() {
      for (const wait of [0, 60, 200]) setTimeout(() => (stream.scrollTop = stream.scrollHeight), wait)
    },

    quiet(words) {
      wipe()
      stream.append(element('div', 'empty', words))
    },

    // ANY PART CAN BE MISSING: A CUT OFF TURN HAS NO ANSWER.
    history(rows) {
      const blocks = (rows || []).filter(
        (each) => each.message || each.reply || (each.tools || []).length,
      )

      if (!blocks.length) return

      wipe()

      for (const each of blocks) replay(each)

      turn = null // NOTHING FURTHER BELONGS TO AN EXCHANGE THAT IS ALREADY OVER.
      this.latest()
    },

    message(word) {
      bare()

      if (word.who !== 'happy' || word.unprompted) begun()

      if (word.who === 'notice') land(notice(word.text, word.about))
      else add(word.who, word.text)

      if (word.who === 'you') bottom()
    },

    piece(text) {
      bare()

      if (!prose) {
        // THE PIECE AFTER A TOOL CALL LEADS WITH THE SPACE THAT CLOSED THE LAST.
        const opening = text.replace(/^\s+/, '')

        if (opening) add('happy', opening)

        return
      }

      const was = pinned()

      Prose.grow(prose.words, text)
      settle(was)
    },

    unsaid(sentence) {
      dim(turn || [...stream.querySelectorAll('.turn')].pop(), sentence)
    },

    began(word) {
      bare()

      const row = call(word, true)

      land(row)

      if (!word.id) return

      running.set(word.id, { row, started: performance.now() })
      watching()
      revise()
    },

    step(word) {
      bare()

      const held = word.id ? running.get(word.id) : null

      if (!held) {
        land(call(word))

        return
      }

      running.delete(word.id)
      idle()

      // REBUILT, NOT PATCHED: FINISHING BRINGS THE REASON, THE OUTPUT AND THE FOLD.
      const was = pinned()
      const fresh = call(word)

      if (held.row.classList.contains('open')) fresh.classList.add('open')

      held.row.replaceWith(fresh)

      settle(was)
      revise()
    },

    doing(state, word) {
      mood = { state, word }
      speaking = state === 'speaking'
      pace()
      revise()
    },

    speed(value, steps) {
      if (value !== undefined) speed = value
      if (steps) speeds = steps
      pace()
    },

    // THE PIECES ALREADY CARRIED EVERY WORD; ONLY THE LIVE LINE COMES DOWN.
    done() {
      mood = null

      revise()

      prose = null

      for (const [, held] of running) held.row.classList.remove('running')

      forget()
    },

    spent(word) {
      land(element('div', 'spent', clock(word.total) || ''))
    },

    // ASKED ONCE, UNDER AN ANSWER. A TAP SAYS THANKS IN ITS PLACE; THE CROSS TAKES IT AWAY FOR GOOD.
    rate(ask) {
      const card = element('div', 'rate')
      const choice = (text, label, onclick) => {
        const made = element('button', 'rate-choice', text)

        made.type = 'button'
        made.title = label
        made.setAttribute('aria-label', label)
        made.onclick = onclick

        return made
      }
      const tell = (rating) => {
        ask({ do: 'feedback', rating })
        card.replaceChildren(element('span', '', 'Thanks, that helps.'))
      }

      card.append(
        element('span', '', 'How’s Happy going for you?'),
        choice('👍', 'Good', () => tell('up')),
        choice('👎', 'Not good', () => tell('down')),
        choice('✕', 'Don’t ask', () => {
          ask({ do: 'feedback_no' })
          card.remove()
        }),
      )
      land(card)
    },

    aside(text, sort) {
      bare()
      land(element('div', sort === 'trouble' ? 'aside trouble' : 'aside', text))
    },
  }
})()
