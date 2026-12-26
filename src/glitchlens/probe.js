// Runs inside a page and only reads it. Returns [kind, verdict, sentence, element] lists.
async () => {
  const out = [], W = document.documentElement.clientWidth;
  const add = (kind, verdict, what, el) => out.push([kind, verdict, what, el ? path(el) : '']);
  const quote = s => '"' + s.replace(/\s+/g, ' ').trim().slice(0, 50) + '"';
  function path(el) {
    const parts = [];
    for (let e = el; e && e.nodeType === 1 && parts.length < 4; e = e.parentElement) {
      if (e.id) { parts.unshift('#' + e.id); break; }
      const same = e.parentElement ? [...e.parentElement.children].filter(x => x.tagName === e.tagName) : [e];
      parts.unshift(e.tagName.toLowerCase() + (same.length > 1 ? `:nth-of-type(${same.indexOf(e) + 1})` : ''));
    }
    return parts.join(' > ');
  }
  const shown = el => el.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && !el.closest('[aria-hidden=true]');
  function visibleBox(r, el) { // the part that no parent cuts off
    let b = { l: r.left, t: r.top, r: r.right, b: r.bottom };
    for (let e = el; e && e !== document.body; e = e.parentElement) {
      const s = getComputedStyle(e);
      if (s.overflowX === 'visible' && s.overflowY === 'visible') continue;
      const q = e.getBoundingClientRect();
      b = { l: Math.max(b.l, q.left), t: Math.max(b.t, q.top), r: Math.min(b.r, q.right), b: Math.min(b.b, q.bottom) };
    }
    return b.r - b.l > 3 && b.b - b.t > 3 ? b : null;
  }
  const floating = el => { for (let e = el; e; e = e.parentElement) if (/fixed|sticky/.test(getComputedStyle(e).position)) return e; return null; };
  const ways = 'a[href],button,input,select,textarea,summary,iframe,[role=button],[tabindex],[onclick]'; // something to press

  if (!document.title.trim()) add('no title', 'mistake', 'the page has no title');
  if (!document.documentElement.lang) add('no language', 'mistake', 'the html element has no lang, so screen readers guess the language');

  const role = '[role=button],[role=link],[role=checkbox],[role=switch],[role=tab],[role=menuitem]';
  const names = el => {
    const by = (el.getAttribute('aria-labelledby') || '').split(/\s+/).map(i => i && document.getElementById(i)?.textContent || '').join('');
    const pic = [...el.querySelectorAll('img[alt],svg title,[aria-label]')].map(x => x.getAttribute('alt') || x.getAttribute('aria-label') || x.textContent).join('');
    const label = el.labels ? [...el.labels].map(l => l.textContent).join('') : '';
    const own = el.matches('input[type=submit],input[type=reset],input[type=button]') ? el.value || (el.type === 'button' ? '' : el.type) : '';
    return [by, el.getAttribute('aria-label'), label, el.matches('select,textarea') ? '' : el.textContent, pic, own, el.alt, el.title, el.placeholder].map(x => (x || '').trim()).find(Boolean) || '';
  };
  for (const i of document.images) {
    if (i.complete && !i.naturalWidth && (i.currentSrc || i.getAttribute('src'))) add('broken picture', 'mistake', `the picture ${quote((i.currentSrc || i.src).split('/').pop() || '')} did not load`, i);
    if (shown(i) && !i.hasAttribute('alt') && !i.closest('[aria-hidden=true]') && !/^(none|presentation)$/.test(i.getAttribute('role') || '')) {
      const link = i.closest('a[href],button');
      if (!link || names(link)) add('no picture text', 'mistake', 'the picture has no alt text', i); // else the link has no name, for the same reason
    }
  }
  for (const e of document.querySelectorAll('[role=img]')) if (shown(e) && !names(e)) add('no picture text', 'mistake', 'the picture (role=img) has no name', e);
  for (const m of document.querySelectorAll('video,audio')) {
    if (m.error || (m.networkState === 3 && (m.src || m.querySelector('source')))) add('broken media', 'mistake', `the ${m.tagName.toLowerCase()} cannot be played`, m);
  }

  if (W > screen.width * 1.5) add('no phone layout', 'mistake', `the page is laid out ${W} px wide and shrunk to a ${screen.width} px screen; its viewport setting is missing or fixes a width`);
  const wide = document.scrollingElement.scrollWidth - W;
  if (wide > 1 && !/hidden|clip/.test(getComputedStyle(document.body).overflowX + getComputedStyle(document.documentElement).overflowX)) {
    let worst = null, far = W + 1;
    for (const e of document.body.querySelectorAll('*')) {
      const r = e.getBoundingClientRect();
      if (r.width && r.right + scrollX > far && shown(e) && visibleBox(r, e.parentElement)) { far = r.right + scrollX; worst = e; }
    }
    add('sideways scroll', 'mistake', `the page is ${wide} px wider than the ${W} px screen`, worst);
  }

  const controls = [...document.querySelectorAll(`a[href],button,input:not([type=hidden]),select,textarea,${role}`)].filter(shown);
  const solid = e => { const s = getComputedStyle(e), c = s.backgroundColor.match(/[\d.]+/g) || []; return (c.length === 3 || +c[3] === 1) || s.backgroundImage !== 'none' || /^(IMG|VIDEO|CANVAS)$/.test(e.tagName); };
  const middle = c => { // of its first line: the middle of a link over two lines can lie between its words
    const r = [...c.getClientRects()].find(q => q.width > 4 && q.height > 4);
    return r && { x: r.left + r.width / 2, y: r.top + r.height / 2 };
  };
  const jump = (x, y) => scrollTo({ left: x, top: y, behavior: 'instant' });
  function covered(c) { // the element that lies on it, also after scrolling it to the middle of the screen
    const r = middle(c), x = scrollX, y = scrollY;
    if (!r) return null;
    let top = above(c);
    if ((top && floating(top)) || r.y <= 0 || r.y >= innerHeight) {
      jump(x, r.y + y - innerHeight / 2);
      top = above(c);
      jump(x, y);
    }
    const f = top && floating(top);
    return f && (f.matches(ways) || f.querySelector(ways)) ? null : top; // a menu, or a notice that can be closed
  }
  function above(c) {
    const m = middle(c);
    if (!m || m.x <= 0 || m.y <= 0 || m.x >= innerWidth || m.y >= innerHeight || !visibleBox(c.getBoundingClientRect(), c) || getComputedStyle(c).pointerEvents === 'none') return null;
    const top = document.elementFromPoint(m.x, m.y);
    if (!top || c.contains(top) || top.contains(c) || [...(c.labels || [])].some(l => l.contains(top))) return null;
    let a = c, b = top; // the two branches below their common parent
    while (a.parentElement && !a.parentElement.contains(top)) a = a.parentElement;
    while (b.parentElement && b.parentElement !== a.parentElement) b = b.parentElement;
    const slides = a !== c && a.tagName === b.tagName && (a.tagName === 'LI' || [...a.classList].some(x => b.classList.contains(x)));
    if (slides && solid(b)) return null; // one slide of a stack lies on the other
    const box = top.getBoundingClientRect();
    if (m.x < box.left || m.x > box.right || m.y < box.top || m.y > box.bottom) return null; // a banner that floats inside a web component
    return top.closest('dialog,[role=dialog],[role=alertdialog],[aria-modal=true]') ? null : top;
  }
  let hidden = [], far = 0;
  for (const c of controls) {
    if (!names(c)) add('no name', 'mistake', `the ${c.getAttribute('role') || c.tagName.toLowerCase()} has no name, so a screen reader cannot announce it`, c);
    const m = middle(c), away = m && (m.y <= 0 || m.y >= innerHeight);
    if (away && (c.matches('a') || ++far > 150)) continue; // scrolling to each costs time
    if (covered(c)) hidden.push(c);
  }
  for (const wait of [900, 4500]) { // a slide may just be moving past, and a short message goes away by itself
    if (!hidden.length || (wait > 900 && !hidden.some(c => floating(covered(c))))) break;
    await new Promise(done => setTimeout(done, wait));
    hidden = hidden.filter(covered);
  }
  for (const c of hidden) add('covered control', 'unsure', `${quote(names(c))} is covered by another element at its centre`, c);

  const fades = el => { // the text runs out softly: shortened on purpose
    if (getComputedStyle(el).maskImage !== 'none') return true;
    return ['::before', '::after'].some(p => { const s = getComputedStyle(el, p); return s.content !== 'none' && s.position === 'absolute' && (s.maskImage + s.backgroundImage).includes('gradient'); });
  };
  const swallowed = new Set(), openable = new Map();
  function swallows(r, el, size) { // the outer box that shows the start of a text and cuts off the rest, without a way to open it
    let e = el;
    for (; e && e !== document.body; e = e.parentElement) {
      const s = getComputedStyle(e);
      if (s.position === 'absolute' || s.position === 'fixed' || s.transform !== 'none') return null;
      if (s.overflowY !== 'visible') break;
    }
    if (!e || e === el || e === document.body || !/hidden|clip/.test(getComputedStyle(e).overflowY)) return null;
    if (swallowed.has(e) || openable.get(e)) return null;
    const q = e.getBoundingClientRect(), near = e.parentElement;
    if (q.height < 1.5 * size || r.top <= q.top || r.bottom <= q.bottom + 0.5 * size || r.left < q.left - 3 || r.left > q.right) return null;
    openable.set(e, getComputedStyle(e).webkitLineClamp !== 'none' || fades(e) || e.closest(ways) || near.matches('[aria-expanded]') || near.querySelector('[aria-expanded]') ||
      [...near.querySelectorAll(ways)].some(x => !e.contains(x)) || e.getAnimations({ subtree: true }).length > 0);
    return openable.get(e) ? null : e;
  }
  const texts = [];
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = walk.nextNode()) && texts.length < 900;) {
    const el = n.parentElement;
    if (!n.data.trim() || /^(SCRIPT|STYLE|NOSCRIPT|OPTION|TEXTAREA|TITLE)$/.test(el.tagName) || !shown(el)) continue;
    const g = document.createRange(); g.selectNodeContents(n);
    const r = g.getBoundingClientRect(), box = visibleBox(r, el), outer = swallows(r, el, parseFloat(getComputedStyle(el).fontSize));
    if (outer) {
      swallowed.add(outer);
      add('cut-off text', 'unsure', `${quote(n.data)} does not fit in its box`, outer);
    }
    if (!box || box.b + scrollY <= 0 || box.r + scrollX <= 0) continue; // a skip link waits above the page
    const s = getComputedStyle(el);
    const q = el.getBoundingClientRect(), size = parseFloat(s.fontSize), cut = v => /hidden|clip/.test(v);
    // measured on the text itself: decoration may stick out, and a tall font reaches a little over a tight line
    if (s.textOverflow !== 'ellipsis' && s.webkitLineClamp === 'none' && !fades(el) && el.clientWidth > 4 && el.clientHeight > 4 &&
        ((cut(s.overflowX) && r.right > q.right + 3) || (cut(s.overflowY) && r.bottom > q.bottom + 0.5 * size)))
      add('cut-off text', 'unsure', `${quote(n.data)} does not fit in its box`, el);
    const tops = [...new Set([...g.getClientRects()].filter(q => q.width > size).map(q => Math.round(q.top)))].sort((a, b) => a - b);
    if (tops.some((t, i) => i && t - tops[i - 1] > 2 && t - tops[i - 1] < 0.65 * size)) add('overlapping text', 'unsure', `the lines of ${quote(n.data)} lie on top of each other`, el);
    if (!floating(el)) for (const q of [...g.getClientRects()].slice(0, 8)) { // by line, and only as high as the letters
      const spare = Math.max(0, q.height - 0.8 * size) / 2, line = visibleBox({ left: q.left, right: q.right, top: q.top + spare, bottom: q.bottom - spare }, el);
      const out = q.bottom > el.getBoundingClientRect().bottom + 0.5 * size; // it runs out of its own box, so the full line counts
      if (line) texts.push({ el, box: line, full: visibleBox(q, el) || line, out, s: n.data });
    }
  }
  let looks = 0;
  function bothSeen(a, b, x, y) { // a slide with its own background hides the slide below it
    if (++looks > 60) return true;
    const from = scrollY;
    scrollTo({ top: y + from - innerHeight / 2, behavior: 'instant' });
    const stack = document.elementsFromPoint(x, y + from - scrollY);
    scrollTo({ top: from, behavior: 'instant' });
    const i = stack.indexOf(a), j = stack.indexOf(b);
    if (i < 0 || j < 0) return true;
    const low = stack[Math.max(i, j)];
    return !stack.slice(0, Math.max(i, j)).some(e => !e.contains(low) && solid(e));
  }
  for (let i = 0; i < texts.length; i++) for (let j = i + 1; j < texts.length; j++) {
    const a = texts[i], b = texts[j], out = a.out || b.out, p = out ? a.full : a.box, q = out ? b.full : b.box;
    if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
    const w = Math.min(p.r, q.r) - Math.max(p.l, q.l), h = Math.min(p.b, q.b) - Math.max(p.t, q.t);
    if (w > 4 && h > 6 && w * h > 0.3 * Math.min((p.r - p.l) * (p.b - p.t), (q.r - q.l) * (q.b - q.t)) && bothSeen(a.el, b.el, Math.max(p.l, q.l) + w / 2, Math.max(p.t, q.t) + h / 2)) add('overlapping text', 'unsure', `${quote(a.s)} and ${quote(b.s)} overlap`, a.el);
  }
  const links = [...document.querySelectorAll('a[href]')].map(a => a.href);
  return { out: out.slice(0, 2000), links: links.slice(0, 2000) };
}
