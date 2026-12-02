// Shared design system browser helpers (AI-030). Optional: pages work without it.
// Load with <script src="/design/ui.js" defer></script> (or inline it with the page's CSP nonce).
//   - Tooltips on any element with data-tip (charts put it on every mark).
//   - Theme toggle: any button with data-theme-toggle cycles System, Light, Dark and remembers the choice.
//   - Segmented controls: buttons inside .ds-segmented toggle aria-pressed and fire a "ds-change" event.
(() => {
  const root = document.documentElement;
  const KEY = 'ds-theme';
  const get = () => { try { return localStorage.getItem(KEY) || 'system'; } catch { return 'system'; } };
  const set = (v) => { try { v === 'system' ? localStorage.removeItem(KEY) : localStorage.setItem(KEY, v); } catch { /* private mode */ } };
  const apply = (v) => { if (v === 'system') root.removeAttribute('data-theme'); else root.setAttribute('data-theme', v); };
  const label = { system: 'Theme: system', light: 'Theme: light', dark: 'Theme: dark' };
  apply(get());

  function wire() {
    for (const b of document.querySelectorAll('[data-theme-toggle]')) {
      b.textContent = label[get()];
      b.addEventListener('click', () => {
        const next = { system: 'light', light: 'dark', dark: 'system' }[get()];
        set(next); apply(next);
        for (const x of document.querySelectorAll('[data-theme-toggle]')) x.textContent = label[next];
      });
    }
    for (const g of document.querySelectorAll('.ds-segmented')) {
      g.addEventListener('click', (e) => {
        const b = e.target.closest('button');
        if (!b || !g.contains(b)) return;
        for (const x of g.querySelectorAll('button')) x.setAttribute('aria-pressed', String(x === b));
        g.dispatchEvent(new CustomEvent('ds-change', { bubbles: true, detail: { value: b.value || b.textContent.trim() } }));
      });
    }
    const tip = document.createElement('div');
    tip.className = 'ds-tooltip'; tip.setAttribute('role', 'tooltip');
    document.body.appendChild(tip);
    let cur = null;
    const place = (x, y) => {
      const r = tip.getBoundingClientRect();
      let left = x + 12, top = y - r.height - 12;
      if (left + r.width > innerWidth - 8) left = x - r.width - 12;
      if (top < 8) top = y + 16;
      tip.style.left = `${Math.max(8, left)}px`; tip.style.top = `${top}px`;
    };
    const show = (el, x, y) => {
      cur = el; tip.textContent = el.getAttribute('data-tip');
      tip.setAttribute('data-show', ''); place(x, y);
    };
    const hide = () => { cur = null; tip.removeAttribute('data-show'); };
    document.addEventListener('pointermove', (e) => {
      const el = e.target.closest && e.target.closest('[data-tip]');
      if (!el) { if (cur) hide(); return; }
      if (el !== cur) show(el, e.clientX, e.clientY); else place(e.clientX, e.clientY);
    });
    document.addEventListener('focusin', (e) => {
      const el = e.target.closest && e.target.closest('[data-tip]');
      if (!el) return hide();
      const r = el.getBoundingClientRect(); show(el, r.left + r.width / 2, r.top);
    });
    document.addEventListener('focusout', hide);
    addEventListener('scroll', hide, { passive: true });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wire); else wire();
})();
