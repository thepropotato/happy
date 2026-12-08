// THE MENU ON A RIGHT-CLICK OF THE SMILE. PYTHON SENDS WHAT IT SHOULD SAY EACH TIME IT
// OPENS; THE PAGE SAYS HOW BIG IT CAME OUT, SO THE WINDOW FITS IT, AND WHAT WAS PICKED.

;(() => {
  const node = (id) => document.getElementById(id)
  const sheet = node('sheet')
  const list = node('items')
  let rows = []
  let active = -1

  function entries(word) {
    return [
      { id: 'open', label: `Open ${word.name}` },
      { id: 'settings', label: 'Settings…' },
      null,
      { id: 'wake', label: `Listen for “${word.name}”`, on: word.wake },
      ...(word.can_hide ? [{ id: 'hide', label: 'Hide the Smile' }] : []),
      null,
      { id: 'updates', label: 'Check for Updates…' },
      { id: 'restart', label: `Restart ${word.name}` },
      { id: 'quit', label: `Quit ${word.name}` },
    ]
  }

  function draw(word) {
    node('name').textContent = word.name
    node('version').textContent = `v${word.version}`
    node('status').textContent = word.status
    node('hint').textContent = word.hint || ''
    node('dot').classList.toggle('starting', !word.ready)

    list.innerHTML = ''
    rows = []
    for (const entry of entries(word)) {
      if (!entry) {
        list.append(Object.assign(document.createElement('div'), { className: 'line' }))
        continue
      }
      const row = document.createElement('div')
      const label = document.createElement('span')

      row.className = 'item'
      row.setAttribute('role', entry.on === undefined ? 'menuitem' : 'menuitemcheckbox')
      label.textContent = entry.label
      row.append(label)
      if (entry.on !== undefined) {
        const toggle = document.createElement('span')

        toggle.className = entry.on ? 'switch on' : 'switch'
        row.setAttribute('aria-checked', String(entry.on))
        row.append(toggle)
      }
      const at = rows.length

      row.onmouseenter = () => mark(at)
      row.onmouseleave = () => mark(-1)
      row.onclick = () => pick(at)
      rows.push({ row, entry })
      list.append(row)
    }
    mark(-1)
  }

  function mark(at) {
    active = at
    rows.forEach(({ row }, index) => row.classList.toggle('active', index === at))
  }

  function pick(at) {
    const chosen = rows[at]

    if (!chosen) return
    if (chosen.entry.on !== undefined) {
      // THE SWITCH MOVES AT ONCE; PYTHON SENDS THE MENU AGAIN WITH WHAT WAS SAVED.
      chosen.row.querySelector('.switch').classList.toggle('on')
    }
    window.happy.menu(chosen.entry.id)
  }

  function opened(word) {
    sheet.classList.remove('shown')
    sheet.style.setProperty('--from', word.from || 'top left')
    draw(word)
    // ITS LAID-OUT SIZE, NOT ITS BOX ON SCREEN, WHICH IS SMALLER WHILE IT SCALES IN.
    window.happy.fit({ width: sheet.offsetWidth, height: sheet.offsetHeight })
    requestAnimationFrame(() => requestAnimationFrame(() => sheet.classList.add('shown')))
  }

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') window.happy.menu('close')
    else if (event.key === 'ArrowDown') mark((active + 1) % rows.length)
    else if (event.key === 'ArrowUp') mark((active - 1 + rows.length) % rows.length)
    else if (event.key === 'Enter' || event.key === ' ') pick(active)
    else return
    event.preventDefault()
  })

  window.happy.hears((word) => {
    if (word.is === 'menu') opened(word)
    else if (word.is === 'menu_update') draw(word)
    else if (word.is === 'tint') Tint.apply(word.colour)
  })
})()
