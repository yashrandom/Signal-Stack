// Keep navigation reachable without moving the main dashboard.
(() => {
  const menu = document.querySelector('.sidebar-menu');
  const nav = document.querySelector('#sidebar-navigation');
  const controls = document.querySelector('.sidebar-scroll-controls');
  const up = document.querySelector('#sidebar-scroll-up');
  const down = document.querySelector('#sidebar-scroll-down');
  if (!menu || !nav || !controls || !up || !down) return;

  const desktop = window.matchMedia('(min-width: 721px)');
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  let frame;

  function update() {
    // Measure the full menu area so the controls never create their own overflow.
    const overflowing = desktop.matches && nav.scrollHeight > menu.clientHeight + 1;
    controls.hidden = !overflowing;
    up.disabled = !overflowing || nav.scrollTop <= 1;
    down.disabled = !overflowing || nav.scrollTop + nav.clientHeight >= nav.scrollHeight - 1;
  }

  function scheduleUpdate() {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(update);
  }

  function scrollMenu(direction) {
    nav.scrollBy({
      top: direction * Math.max(80, nav.clientHeight * 0.75),
      behavior: reducedMotion.matches ? 'auto' : 'smooth'
    });
  }

  up.addEventListener('click', () => scrollMenu(-1));
  down.addEventListener('click', () => scrollMenu(1));
  nav.addEventListener('scroll', scheduleUpdate, { passive: true });
  window.addEventListener('resize', scheduleUpdate, { passive: true });

  // Keyboard users can focus the scroll area or tab directly to any menu item.
  nav.addEventListener('keydown', event => {
    if (event.target !== nav || !desktop.matches) return;
    const direction = { ArrowUp: -1, PageUp: -1, ArrowDown: 1, PageDown: 1 }[event.key];
    if (direction) {
      event.preventDefault();
      scrollMenu(direction);
    } else if (event.key === 'Home' || event.key === 'End') {
      event.preventDefault();
      nav.scrollTo({ top: event.key === 'Home' ? 0 : nav.scrollHeight,
                     behavior: reducedMotion.matches ? 'auto' : 'smooth' });
    }
  });

  if ('ResizeObserver' in window) {
    const observer = new ResizeObserver(scheduleUpdate);
    observer.observe(menu);
    observer.observe(nav);
  }
  document.fonts?.ready.then(scheduleUpdate);
  update();
})();
