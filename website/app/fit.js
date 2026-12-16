// KEEPS THE APP EXACTLY AS TALL AS THE SCREEN, OR AS WHAT THE KEYBOARD LEAVES OF IT.
//
// AN iPHONE CAN LAY A HOME SCREEN APP UNDER THE STATUS BAR AND STILL LEAVE THE BAR OUT OF THE HEIGHT IT REPORTS, WHICH
// WOULD END THE PAGE THAT MUCH SHORT OF THE BOTTOM; THEN THE BAR IS ADDED BACK.
//
// WITH THE KEYBOARD UP IT ALSO SLIDES THE PAGE, TO BRING THE BOX INTO VIEW. THE APP STAYS WITH THE PART THAT IS SEEN, WHICH
// --off IS THE TOP OF.

const Fit = (() => {
  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true

  function now() {
    const seen = window.visualViewport ? visualViewport.height : innerHeight
    const typing = /^(TEXTAREA|INPUT)$/.test((document.activeElement || {}).tagName || '') && seen < screen.height * 0.8
    const bar = parseFloat(getComputedStyle(document.getElementById('glass')).paddingTop) || 0
    const short = standalone && !typing && bar > 0 && Math.abs(screen.height - seen - bar) < 2

    document.documentElement.style.setProperty('--tall', `${short ? screen.height : seen}px`)
    document.body.classList.toggle('typing', typing)
    if (scrollY) scrollTo(0, 0)
    // ONLY WHILE TYPING: AN iPHONE CAN GO ON REPORTING A SLIDE AFTER THE KEYBOARD HAS GONE.
    document.documentElement.style.setProperty('--off', `${typing && window.visualViewport ? visualViewport.offsetTop : 0}px`)
  }

  if (window.visualViewport) for (const each of ['resize', 'scroll']) visualViewport.addEventListener(each, now)
  addEventListener('scroll', now)
  addEventListener('resize', now)
  addEventListener('focusin', now)
  addEventListener('focusout', now)
  now()
})()
