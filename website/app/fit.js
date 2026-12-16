// KEEPS THE APP EXACTLY AS TALL AS THE SCREEN, OR AS WHAT THE KEYBOARD LEAVES OF IT.
//
// AN iPHONE CAN LAY A HOME SCREEN APP UNDER THE STATUS BAR AND STILL LEAVE THE BAR OUT OF THE HEIGHT IT REPORTS, WHICH
// WOULD END THE PAGE THAT MUCH SHORT OF THE BOTTOM; THEN THE BAR IS ADDED BACK.

const Fit = (() => {
  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true

  function now() {
    const seen = window.visualViewport ? visualViewport.height : innerHeight
    const typing = /^(TEXTAREA|INPUT)$/.test((document.activeElement || {}).tagName || '') && seen < screen.height * 0.8
    const bar = parseFloat(getComputedStyle(document.getElementById('glass')).paddingTop) || 0
    const short = standalone && !typing && bar > 0 && Math.abs(screen.height - seen - bar) < 2

    document.documentElement.style.setProperty('--tall', `${short ? screen.height : seen}px`)
    document.body.classList.toggle('typing', typing)
    scrollTo(0, 0)
  }

  if (window.visualViewport) visualViewport.addEventListener('resize', now)
  addEventListener('resize', now)
  addEventListener('focusin', now)
  addEventListener('focusout', now)
  now()
})()
