// ===== PROTOTYP: wiecej aplikacji. Wariant dotyczy tylko grupy "Aplikacje". =====
const VARIANTS = [['teraz', 'Teraz'], ['dok', 'Dok'], ['strony', 'Strony'], ['szuflada', 'Szuflada']];
let V = localStorage.getItem('proto-v') || 'dok';
const protoSw = document.createElement('div'); protoSw.className = 'proto-sw'; protoSw.setAttribute('role', 'group');
protoSw.setAttribute('aria-label', 'Wariant prototypu');
VARIANTS.forEach(([id, name]) => {
  const b = document.createElement('button'); b.type = 'button'; b.textContent = name; b.dataset.v = id;
  b.addEventListener('click', () => { V = id; localStorage.setItem('proto-v', id); markV(); layout(); });
  protoSw.appendChild(b);
});
function markV() { protoSw.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b.dataset.v === V)); }
hdrTools.insertBefore(protoSw, hdrTools.firstChild); markV();

const DOCK = 0.72;          // dok: klawisz ma 72% normalnej wysokosci
const svg = d => `<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true">${d}</svg>`;

// Szuflada: pelny ekran ze wszystkimi apkami
const drawer = document.createElement('div'); drawer.id = 'drawer'; drawer.setAttribute('role', 'dialog'); drawer.setAttribute('aria-label', 'Wszystkie aplikacje');
document.body.appendChild(drawer);
function openDrawer(items) {
  const land = innerWidth > innerHeight;
  drawer.innerHTML = '<header><h2>Wszystkie aplikacje</h2><span class="count"></span><button class="x" type="button">Zamknij</button></header>';
  drawer.querySelector('.count').textContent = items.length;
  drawer.querySelector('.x').addEventListener('click', closeDrawer);
  const p = document.createElement('section'); p.className = 'panel';
  const keys = document.createElement('div'); keys.className = 'keys';
  keys.style.setProperty('--cols', land ? 7 : 3);
  keys.style.setProperty('--kh', (land ? 78 : 92) + 'px');
  items.forEach(i => { const el = makeKey(cfg.buttons[i], i); el.addEventListener('click', () => setTimeout(closeDrawer, 220)); keys.appendChild(el); });
  p.appendChild(keys); drawer.appendChild(p);
  requestAnimationFrame(() => drawer.classList.add('open'));
}
function closeDrawer() { drawer.classList.remove('open'); }

function layout() {
  if (!cfg) return;
  closeDrawer();
  const landscape = innerWidth > innerHeight;
  const cols = landscape ? cfg.columns_landscape : cfg.columns_portrait;
  const groups = [];
  cfg.buttons.forEach((b, i) => {
    const last = groups[groups.length - 1];
    if (last && last.name === (b.group || '')) last.items.push(i); else groups.push({ name: b.group || '', items: [i] });
  });
  const lines = [];
  groups.forEach(g => {
    const last = lines[lines.length - 1];
    const sum = last ? last.reduce((n, x) => n + x.items.length, 0) : 0;
    const fits = landscape && last && g.items.length <= cols && last.every(x => x.items.length <= cols) && sum + g.items.length <= cols + 2;
    if (fits) last.push(g); else lines.push([g]);
  });

  deck.innerHTML = '';
  lines.forEach((line, li) => {
    const ln = document.createElement('div'); ln.className = 'line';
    const multi = line.length > 1;
    let lineRows = 1;
    line.forEach((g, gi) => {
      const mode = g.name === 'apki' ? V : 'teraz';
      const n = g.items.length;
      const p = document.createElement('section'); p.className = 'panel';
      p.style.flex = multi ? `${n} 1 0` : '1 1 0';
      p.innerHTML = `<header><h2></h2><span class="count"></span></header>`;
      p.querySelector('h2').textContent = TITLES[g.name] || g.name;
      p.querySelector('.count').textContent = n;
      if (li === 0 && gi === 0) p.querySelector('header').appendChild(hdrTools);
      const keys = document.createElement('div'); keys.className = 'keys';
      let rows;
      if (mode === 'dok') {
        // same ikony: ok. 56 px szerokosci na apke
        const per = Math.max(5, Math.floor((innerWidth - 40) / 64));
        const r = Math.ceil(n / per);
        keys.classList.add('dock'); keys.style.setProperty('--cols', Math.ceil(n / r));
        g.items.forEach(i => { const el = makeKey(cfg.buttons[i], i); el.title = cfg.buttons[i].label; keys.appendChild(el); });
        rows = r * DOCK;
      } else if (mode === 'strony') {
        const per = landscape ? cols : cols * 2;
        const pages = Math.ceil(n / per);
        keys.classList.add('pages');
        for (let s = 0; s < pages; s++) {
          const pg = document.createElement('div'); pg.className = 'page'; pg.style.setProperty('--cols', landscape ? cols : cols);
          g.items.slice(s * per, s * per + per).forEach(i => pg.appendChild(makeKey(cfg.buttons[i], i)));
          keys.appendChild(pg);
        }
        rows = landscape ? 1 : 2;
        // kropki zamiast licznika; stukniecie w kropke przewija
        const dots = document.createElement('div'); dots.className = 'dots';
        for (let s = 0; s < pages; s++) {
          const d = document.createElement('button'); d.type = 'button'; d.setAttribute('aria-label', 'Strona ' + (s + 1));
          d.addEventListener('click', () => keys.scrollTo({ left: s * keys.clientWidth, behavior: 'smooth' }));
          dots.appendChild(d);
        }
        const mark = () => { const k = Math.round(keys.scrollLeft / Math.max(1, keys.clientWidth));
          [...dots.children].forEach((d, j) => d.setAttribute('aria-current', j === k)); };
        keys.addEventListener('scroll', mark, { passive: true }); mark();
        p.querySelector('header').appendChild(dots);
      } else if (mode === 'szuflada') {
        const show = Math.min(n, cols - 1);
        keys.style.setProperty('--cols', cols);
        g.items.slice(0, show).forEach(i => keys.appendChild(makeKey(cfg.buttons[i], i)));
        if (n > show) {
          const all = document.createElement('button'); all.type = 'button'; all.className = 'key all';
          all.innerHTML = `<span class="ico">${svg(SQUARES)}</span><span class="lbl"></span>`;
          all.querySelector('.lbl').textContent = `Wszystkie (${n})`;
          all.addEventListener('click', () => openDrawer(g.items));
          keys.appendChild(all);
        }
        rows = 1;
      } else {
        const pc = multi ? n : Math.min(cols, n);
        keys.style.setProperty('--cols', pc);
        g.items.forEach(i => keys.appendChild(makeKey(cfg.buttons[i], i)));
        rows = Math.ceil(n / pc);
      }
      lineRows = Math.max(lineRows, rows);
      p.appendChild(keys); ln.appendChild(p);
    });
    ln.dataset.rows = lineRows;
    deck.appendChild(ln);
  });
  sizeKeys();
}
