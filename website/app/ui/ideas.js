// A FEW THINGS TO ASK, FOR SOMEBODY WHO HAS JUST MET HIM. EACH ONE WORKS WITH NOTHING CONNECTED.

const IDEAS = [
  {
    words: 'Get a coding agent to build me a to-do app',
    icon: '<path d="m8 8-4 4 4 4M16 8l4 4-4 4M13.5 5l-3 14" />',
  },
  {
    words: 'Find flights to Goa for this Friday',
    icon: '<circle cx="11" cy="11" r="6.5" /><path d="m20 20-4.5-4.5" />',
  },
  {
    words: 'Remind me at 6 to send the invoice',
    icon: '<circle cx="12" cy="13" r="7" /><path d="M12 9.5V13l2.5 1.5M5 4 3 6M19 4l2 2" />',
  },
  {
    words: "What's on my screen?",
    icon: '<rect x="3" y="4.5" width="18" height="12" rx="2" /><path d="M8.5 20h7M12 16.5V20" />',
  },
]

const Ideas = (() => {
  function chip(idea, asking) {
    const button = element('button', 'idea')

    button.type = 'button'
    button.innerHTML =
      `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ` +
      `stroke-linecap="round" stroke-linejoin="round">${idea.icon}</svg>`
    button.append(element('span', '', idea.words))
    button.onclick = () => asking(idea.words)

    return button
  }

  return {
    start(holder, asking) {
      for (const idea of IDEAS) holder.append(chip(idea, asking))
    },
  }
})()
