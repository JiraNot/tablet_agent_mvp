(() => {
  if (window.parent === window) return;
  const { parentOrigin: configuredOrigin, previewPrefix } = document.currentScript.dataset;
  const parentOrigin = configuredOrigin || location.origin;
  const nav = window.navigation;
  let edited = false;
  let errors = 0;
  let picking = false;
  const send = message => window.parent.postMessage(message, parentOrigin);
  function position() {
    const path = location.pathname === previewPrefix ? '/' :
      location.pathname.startsWith(previewPrefix + '/') ? location.pathname.slice(previewPrefix.length) : location.pathname;
    return { path, y: Math.round(window.scrollY) };
  }
  function report() {
    send({ type: 'omnidev-preview-state', canGoBack: Boolean(nav?.canGoBack), ...position() });
  }

  window.addEventListener('input', () => { edited = true; }, true);
  window.addEventListener('error', () => { errors++; }, true);
  window.addEventListener('unhandledrejection', () => { errors++; });
  window.addEventListener('click', event => {
    if (!picking || !(event.target instanceof Element)) return;
    picking = false;
    event.preventDefault();
    event.stopImmediatePropagation();
    document.documentElement.style.removeProperty('cursor');
    const segments = [];
    for (let el = event.target; el && el !== document.body && segments.length < 4; el = el.parentElement) {
      const siblings = Array.from(el.parentElement?.children || []).filter(node => node.tagName === el.tagName);
      segments.unshift(`${el.tagName.toLowerCase()}:nth-of-type(${siblings.indexOf(el) + 1})`);
    }
    send({ type: 'omnidev-preview-issue', ...position(), element: segments.join(' > ') || 'body', errors });
  }, true);

  let scrollTimer;
  window.addEventListener('scroll', () => {
    clearTimeout(scrollTimer);
    scrollTimer = setTimeout(report, 150);
  }, { passive: true });

  window.addEventListener('message', event => {
    if (event.source !== window.parent || event.origin !== parentOrigin) return;
    if (event.data === 'omnidev-preview-reload') location.reload();
    if (event.data === 'omnidev-preview-auto-reload') {
      if (!edited) location.reload();
      else send({ type: 'omnidev-preview-reload-pending' });
    }
    if (event.data === 'omnidev-preview-back' && nav?.canGoBack) nav.back();
    if (event.data === 'omnidev-preview-status') report();
    if (event.data === 'omnidev-preview-pick' || event.data === 'omnidev-preview-cancel-pick') {
      picking = event.data === 'omnidev-preview-pick';
      if (picking) document.documentElement.style.cursor = 'crosshair';
      else document.documentElement.style.removeProperty('cursor');
    }
    if (event.data?.type === 'omnidev-preview-scroll' && Number.isSafeInteger(event.data.y)) {
      window.scrollTo(0, event.data.y);
    }
  });
  nav?.addEventListener('currententrychange', report);
  window.addEventListener('pageshow', report);
  report();
})();
