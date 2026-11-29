/* MUSA 5500 project page: charts, maps and navigation. No build step, no external libraries
   besides Leaflet (vendor/). Data come from data/*.json, written by scripts/musa_site_data.py. */
(() => {
'use strict';

const C = { indego: '#2563b8', rwgps: '#139160', heat: '#c8620a', alt: '#7f52b8', grey: '#8796a5', ink: '#182e43', muted: '#4d6277' };
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const NS = 'http://www.w3.org/2000/svg';
const fmt = (v, d = 0) => v == null ? '–' : Number(v).toLocaleString('en-US', { maximumFractionDigits: d, minimumFractionDigits: d });
const pct = (v, d = 0) => v == null ? '–' : (v * 100).toFixed(d) + '%';
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

function el(tag, attrs = {}, parent) {
  const n = document.createElementNS(NS, tag);
  for (const k in attrs) n.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(n);
  return n;
}
function text(parent, x, y, s, attrs = {}) { const t = el('text', { x, y, ...attrs }, parent); t.textContent = s; return t; }

/* ---------------------------------------------------------------- tooltip */
const tip = $('#tip');
function showTip(html, ev) {
  tip.innerHTML = html; tip.classList.add('on');
  const w = tip.offsetWidth, h = tip.offsetHeight;
  let x = ev.clientX + 14, y = ev.clientY + 14;
  if (x + w > innerWidth - 8) x = ev.clientX - w - 14;
  if (y + h > innerHeight - 8) y = ev.clientY - h - 14;
  tip.style.left = x + 'px'; tip.style.top = y + 'px';
}
const hideTip = () => tip.classList.remove('on');

/* ---------------------------------------------------------------- chart scaffolding */
function frame(host, { title, note, legend, w, h = 300, m = { t: 12, r: 16, b: 34, l: 54 } }) {
  [...host.children].forEach(c => { if (!c.classList.contains('ctl')) c.remove(); });
  w = w || Math.max(340, Math.round(host.clientWidth - 28)) || 560;
  if (title) { const d = document.createElement('p'); d.className = 'title'; d.textContent = title; host.appendChild(d); }
  if (note) { const d = document.createElement('p'); d.className = 'note'; d.textContent = note; host.appendChild(d); }
  if (legend) {
    const lg = document.createElement('div'); lg.className = 'lg';
    lg.innerHTML = legend.map(([n, c, dot]) => `<span><i class="${dot ? 'dot' : ''}" style="background:${c}"></i>${n}</span>`).join('');
    host.appendChild(lg);
  }
  const ctl = host.querySelector(':scope > .ctl'); if (ctl) host.appendChild(ctl);
  const svg = el('svg', { viewBox: `0 0 ${w} ${h}`, role: 'img', 'aria-label': title || '' }, host);
  return { svg, w, h, m, iw: w - m.l - m.r, ih: h - m.t - m.b, g: el('g', { transform: `translate(${m.l},${m.t})` }, svg) };
}
const lin = (d0, d1, r0, r1) => v => r0 + (v - d0) / (d1 - d0 || 1) * (r1 - r0);
function niceMax(v) { const p = 10 ** Math.floor(Math.log10(v)); const n = v / p; return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p; }
function yAxis(f, ys, max, tf = v => fmt(v), ticks = 4, min = 0) {
  const g = el('g', { class: 'grid' }, f.g);
  for (let i = 0; i <= ticks; i++) {
    const v = min + (max - min) * i / ticks, y = ys(v);
    el('line', { x1: 0, x2: f.iw, y1: y, y2: y }, g);
    text(f.g, -8, y + 4, tf(v), { 'text-anchor': 'end' });
  }
}

/* line chart over dates with crosshair */
function lineChart(host, { title, note, x, series, yfmt = v => fmt(v), xfmt, h = 300, ymax, ymin = 0, xticks }) {
  const f = frame(host, { title, note, h, legend: series.length > 1 ? series.map(s => [s.name, s.color]) : null });
  const xs0 = x.map(v => v instanceof Date ? +v : v);
  const xmin = Math.min(...xs0), xmax = Math.max(...xs0);
  const X = lin(xmin, xmax, 0, f.iw);
  const top = ymax ?? niceMax(Math.max(...series.flatMap(s => s.values.filter(v => v != null))));
  const Y = lin(ymin, top, f.ih, 0);
  yAxis(f, Y, top, yfmt, 4, ymin);
  (xticks || []).forEach(([v, lab]) => { const xx = X(+v); el('line', { x1: xx, x2: xx, y1: f.ih, y2: f.ih + 4, stroke: '#b9c7d3' }, f.g); text(f.g, xx, f.ih + 20, lab, { 'text-anchor': 'middle' }); });
  el('line', { x1: 0, x2: f.iw, y1: f.ih, y2: f.ih, stroke: '#b9c7d3' }, f.g);
  series.forEach(s => {
    let d = '', pen = false;
    s.values.forEach((v, i) => { if (v == null) { pen = false; return; } d += (pen ? 'L' : 'M') + X(xs0[i]).toFixed(1) + ',' + Y(v).toFixed(1); pen = true; });
    el('path', { d, fill: 'none', stroke: s.color, 'stroke-width': s.width || 2, 'stroke-linejoin': 'round', opacity: s.opacity || 1, 'stroke-dasharray': s.dash || '' }, f.g);
    if (s.marks) s.values.forEach((v, i) => v != null && el('circle', { cx: X(xs0[i]), cy: Y(v), r: 4, fill: s.color, stroke: '#fff', 'stroke-width': 2 }, f.g));
  });
  const cross = el('line', { y1: 0, y2: f.ih, stroke: '#9aabba', 'stroke-dasharray': '3 3', opacity: 0 }, f.g);
  const dots = series.map(s => el('circle', { r: 4.5, fill: s.color, stroke: '#fff', 'stroke-width': 2, opacity: 0 }, f.g));
  const hit = el('rect', { width: f.iw, height: f.ih, fill: 'transparent' }, f.g);
  hit.addEventListener('mousemove', ev => {
    const pt = f.svg.createSVGPoint(); pt.x = ev.clientX; pt.y = ev.clientY;
    const p = pt.matrixTransform(f.g.getScreenCTM().inverse());
    const target = xmin + p.x / f.iw * (xmax - xmin);
    let i = 0, best = Infinity; xs0.forEach((v, k) => { const d = Math.abs(v - target); if (d < best) { best = d; i = k; } });
    cross.setAttribute('x1', X(xs0[i])); cross.setAttribute('x2', X(xs0[i])); cross.setAttribute('opacity', 1);
    series.forEach((s, k) => { const v = s.values[i]; dots[k].setAttribute('opacity', v == null ? 0 : 1); if (v != null) { dots[k].setAttribute('cx', X(xs0[i])); dots[k].setAttribute('cy', Y(v)); } });
    showTip(`<b>${xfmt ? xfmt(x[i]) : x[i]}</b><br>` + series.map(s => `<span style="color:${s.color}">●</span> ${s.name}: <b>${s.values[i] == null ? '–' : yfmt(s.values[i])}</b>`).join('<br>'), ev);
  });
  hit.addEventListener('mouseleave', () => { cross.setAttribute('opacity', 0); dots.forEach(d => d.setAttribute('opacity', 0)); hideTip(); });
  return f;
}

/* vertical bars */
function barChart(host, { title, note, labels, values, color, yfmt = v => fmt(v), tipf, h = 260, highlight }) {
  const f = frame(host, { title, note, h });
  const top = niceMax(Math.max(...values));
  const Y = lin(0, top, f.ih, 0), bw = f.iw / labels.length;
  yAxis(f, Y, top, yfmt);
  labels.forEach((lab, i) => {
    const x = i * bw + bw * .18, w = bw * .64, y = Y(values[i]);
    const r = el('path', { d: roundTop(x, y, w, f.ih - y, 4), fill: highlight && highlight(i) ? color : color, opacity: highlight && !highlight(i) ? .45 : 1 }, f.g);
    text(f.g, x + w / 2, f.ih + 18, lab, { 'text-anchor': 'middle' });
    const hit = el('rect', { x: i * bw, y: 0, width: bw, height: f.ih, fill: 'transparent' }, f.g);
    hit.addEventListener('mousemove', ev => { r.setAttribute('stroke', C.ink); showTip(tipf ? tipf(i) : `<b>${lab}</b><br>${yfmt(values[i])}`, ev); });
    hit.addEventListener('mouseleave', () => { r.removeAttribute('stroke'); hideTip(); });
  });
  el('line', { x1: 0, x2: f.iw, y1: f.ih, y2: f.ih, stroke: '#b9c7d3' }, f.g);
  return f;
}
function roundTop(x, y, w, h, r) { r = Math.min(r, h, w / 2); if (h <= 0) return ''; return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`; }
function roundRight(x, y, w, h, r) { r = Math.min(r, w, h / 2); if (w <= 0) return ''; return `M${x},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h - r}Q${x + w},${y + h} ${x + w - r},${y + h}H${x}Z`; }

/* horizontal grouped bars: rows × series */
function hbars(host, { title, note, rows, series, xfmt = v => fmt(v), max, h, labelW = 120 }) {
  const bh = 12, gap = 3, rowH = series.length * (bh + gap) + 14;
  const f = frame(host, { title, note, h: h || rows.length * rowH + 36, legend: series.length > 1 ? series.map(s => [s.name, s.color]) : null, m: { t: 6, r: 56, b: 24, l: labelW } });
  const top = max ?? niceMax(Math.max(...series.flatMap(s => s.values)));
  const X = lin(0, top, 0, f.iw);
  const g = el('g', { class: 'grid' }, f.g);
  for (let i = 0; i <= 4; i++) { const v = top * i / 4; el('line', { x1: X(v), x2: X(v), y1: 0, y2: f.ih }, g); text(f.g, X(v), f.ih + 16, xfmt(v), { 'text-anchor': 'middle' }); }
  rows.forEach((r, i) => {
    const y0 = i * rowH;
    text(f.g, -10, y0 + (series.length * (bh + gap)) / 2 + 4, r, { 'text-anchor': 'end', class: 'lab' });
    series.forEach((s, k) => {
      const y = y0 + k * (bh + gap), v = s.values[i];
      const b = el('path', { d: roundRight(0, y, X(v), bh, 4), fill: s.color }, f.g);
      text(f.g, X(v) + 5, y + bh - 2, xfmt(v), { style: 'font-size:11.5px' });
      const hit = el('rect', { x: -labelW, y, width: f.iw + labelW, height: bh + gap, fill: 'transparent' }, f.g);
      hit.addEventListener('mousemove', ev => { b.setAttribute('opacity', .8); showTip(`<b>${r}</b><br><span style="color:${s.color}">●</span> ${s.name}: <b>${xfmt(v)}</b>`, ev); });
      hit.addEventListener('mouseleave', () => { b.removeAttribute('opacity'); hideTip(); });
    });
  });
  return f;
}

/* dumbbell: two values per row */
function dumbbell(host, { title, note, rows, a, b, xfmt = v => pct(v), max = 1, labelW = 170 }) {
  const rowH = 34;
  const f = frame(host, { title, note, h: rows.length * rowH + 40, legend: [[a.name, a.color, 1], [b.name, b.color, 1]], m: { t: 8, r: 24, b: 26, l: labelW } });
  const X = lin(0, max, 0, f.iw);
  const g = el('g', { class: 'grid' }, f.g);
  for (let i = 0; i <= 4; i++) { const v = max * i / 4; el('line', { x1: X(v), x2: X(v), y1: 0, y2: f.ih }, g); text(f.g, X(v), f.ih + 18, xfmt(v), { 'text-anchor': 'middle' }); }
  rows.forEach((r, i) => {
    const y = i * rowH + rowH / 2, va = a.values[i], vb = b.values[i];
    text(f.g, -10, y + 4, r, { 'text-anchor': 'end', class: 'lab' });
    el('line', { x1: X(Math.min(va, vb)), x2: X(Math.max(va, vb)), y1: y, y2: y, stroke: '#c5d1dc', 'stroke-width': 3 }, f.g);
    el('circle', { cx: X(vb), cy: y, r: 6.5, fill: b.color, stroke: '#fff', 'stroke-width': 2 }, f.g);
    el('circle', { cx: X(va), cy: y, r: 6.5, fill: a.color, stroke: '#fff', 'stroke-width': 2 }, f.g);
    const hit = el('rect', { x: -labelW, y: y - rowH / 2, width: f.iw + labelW, height: rowH, fill: 'transparent' }, f.g);
    hit.addEventListener('mousemove', ev => showTip(`<b>${r}</b><br><span style="color:${a.color}">●</span> ${a.name}: <b>${xfmt(va)}</b><br><span style="color:${b.color}">●</span> ${b.name}: <b>${xfmt(vb)}</b>`, ev));
    hit.addEventListener('mouseleave', hideTip);
  });
}

/* weekday × hour heatmap */
function heatmap(host, M, { title, note, color }) {
  const f = frame(host, { title, note, h: 250, m: { t: 6, r: 8, b: 30, l: 40 } });
  const tot = M.flat().reduce((s, v) => s + v, 0), mx = Math.max(...M.flat()) / tot;
  const cw = f.iw / 24, ch = f.ih / 7, days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  M.forEach((row, d) => {
    text(f.g, -6, d * ch + ch / 2 + 4, days[d], { 'text-anchor': 'end' });
    row.forEach((v, hr) => {
      const share = v / tot;
      const r = el('rect', { x: hr * cw + 1, y: d * ch + 1, width: cw - 2, height: ch - 2, rx: 2, fill: color, 'fill-opacity': (0.05 + 0.95 * share / mx).toFixed(3) }, f.g);
      r.addEventListener('mousemove', ev => { r.setAttribute('stroke', C.ink); showTip(`<b>${days[d]} ${String(hr).padStart(2, '0')}:00</b><br>${(share * 100).toFixed(2)}% of departures`, ev); });
      r.addEventListener('mouseleave', () => { r.removeAttribute('stroke'); hideTip(); });
    });
  });
  [0, 6, 12, 18, 23].forEach(hr => text(f.g, hr * cw + cw / 2, f.ih + 18, hr + 'h', { 'text-anchor': 'middle' }));
}

function seg(host, labels, onPick, start = 0) {
  const wrap = document.createElement('div'); wrap.className = 'ctl';
  const s = document.createElement('div'); s.className = 'seg'; s.setAttribute('role', 'group');
  labels.forEach((l, i) => {
    const b = document.createElement('button'); b.type = 'button'; b.textContent = l; b.setAttribute('aria-pressed', String(i === start));
    b.onclick = () => { $$('button', s).forEach((x, k) => x.setAttribute('aria-pressed', String(k === i))); onPick(i); };
    s.appendChild(b);
  });
  wrap.appendChild(s); host.prepend(wrap); return wrap;
}

/* ---------------------------------------------------------------- code highlighting */
const KW = /\b(def|return|if|else|elif|for|in|while|import|from|as|not|and|or|is|None|True|False|lambda|with|try|except|break|continue|class|pass)\b/;
function highlight(src) {
  const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const re = /(#[^\n]*)|("""[\s\S]*?"""|f?"(?:\\.|[^"\\])*"|f?'(?:\\.|[^'\\])*')|\b(\d+(?:\.\d+)?(?:e-?\d+)?)\b|\b([A-Za-z_]\w*)(?=\()|\b([A-Za-z_]\w*)\b/g;
  let out = '', last = 0, m;
  while ((m = re.exec(src))) {
    out += esc(src.slice(last, m.index)); last = re.lastIndex;
    const [t, com, str, num, fn, word] = m;
    if (com) out += `<span class="tok-c">${esc(com)}</span>`;
    else if (str) out += `<span class="tok-s">${esc(str)}</span>`;
    else if (num) out += `<span class="tok-n">${num}</span>`;
    else if (fn) out += KW.test(fn) && fn.match(KW)[0] === fn ? `<span class="tok-k">${fn}</span>` : `<span class="tok-f">${fn}</span>`;
    else if (word && KW.test(word) && word.match(KW)[0] === word) out += `<span class="tok-k">${word}</span>`;
    else out += esc(t);
  }
  return out + esc(src.slice(last));
}
$$('code[data-src]').forEach(c => { const s = document.getElementById(c.dataset.src); if (s) c.innerHTML = highlight(s.textContent.replace(/^\n/, '').replace(/\s+$/, '')); });

/* ---------------------------------------------------------------- reveal + nav */
const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } }), { threshold: .12 });
$$('.rv').forEach(n => io.observe(n));

const tocLinks = $$('#toc a');
const chapters = tocLinks.map(a => $(a.getAttribute('href')));
const hero = $('#top');
function onScroll() {
  document.body.classList.toggle('past-hero', scrollY > hero.offsetHeight * .7);
  const doc = document.documentElement;
  $('#meter').style.width = (scrollY / (doc.scrollHeight - innerHeight) * 100).toFixed(1) + '%';
  let k = -1; chapters.forEach((c, i) => { if (c.getBoundingClientRect().top < innerHeight * .4) k = i; });
  tocLinks.forEach((a, i) => a.classList.toggle('active', i === k));
}
addEventListener('scroll', onScroll, { passive: true }); onScroll();

/* presenting mode: arrows step through .stop blocks; a timer runs against the 10-minute slot */
const stops = $$('.stop');
let t0 = null, timerId;
$('#present').onclick = e => {
  const on = e.currentTarget.getAttribute('aria-pressed') !== 'true';
  e.currentTarget.setAttribute('aria-pressed', String(on));
  document.body.classList.toggle('presenting', on);
  $('#timer').hidden = !on;
  clearInterval(timerId);
  if (on) {
    t0 = Date.now();
    timerId = setInterval(() => { const s = Math.floor((Date.now() - t0) / 1000); $('#timer').textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')} / 10:00`; $('#timer').style.color = s > 600 ? C.heat : ''; }, 500);
  }
};
addEventListener('keydown', e => {
  if (/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
  const fwd = ['ArrowRight', 'PageDown', 'ArrowDown'].includes(e.key) && (e.key !== 'ArrowDown' || document.body.classList.contains('presenting'));
  const back = ['ArrowLeft', 'PageUp', 'ArrowUp'].includes(e.key) && (e.key !== 'ArrowUp' || document.body.classList.contains('presenting'));
  if (!fwd && !back) return;
  const tops = stops.map(s => s.getBoundingClientRect().top);
  let i = fwd ? tops.findIndex(t => t > 30) : tops.map((t, k) => [t, k]).filter(([t]) => t < -10).pop()?.[1];
  if (i == null || i < 0) return;
  e.preventDefault();
  stops[i].scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' });
});

/* counters */
function countUp(n) {
  const target = +n.dataset.count, suf = n.dataset.suffix || '', t1 = performance.now(), dur = reduced ? 0 : 1600;
  const step = now => { const p = Math.min(1, (now - t1) / (dur || 1)), v = target * (1 - (1 - p) ** 3); n.textContent = Math.round(v).toLocaleString('en-US') + suf; if (p < 1) requestAnimationFrame(step); };
  requestAnimationFrame(step);
}
$$('[data-count]').forEach(countUp);

/* network stepper (images shared with the proposal deck) */
(() => {
  const years = [2016, 2019, 2022, 2025], img = $('#net-img'), range = $('#net-range'), out = $('#net-year'), play = $('#net-play');
  let timer;
  const show = i => { range.value = i; out.textContent = years[i]; img.src = `../thesis-proposal/assets/network-${years[i]}.webp`; };
  range.oninput = () => show(+range.value);
  play.onclick = () => {
    if (timer) { clearInterval(timer); timer = null; play.textContent = '▶ Play'; return; }
    let i = 0; show(0); play.textContent = '❚❚ Pause';
    timer = setInterval(() => { i++; if (i >= years.length) { clearInterval(timer); timer = null; play.textContent = '▶ Play'; return; } show(i); }, 1100);
  };
  years.forEach(y => { const p = new Image(); p.src = `../thesis-proposal/assets/network-${y}.webp`; });
})();

/* ---------------------------------------------------------------- data-driven sections */
const load = n => fetch(`data/${n}.json`).then(r => r.json());

load('site').then(S => {
  /* ---- Indego weekly */
  const dates = S.weekly.date.map(d => new Date(d));
  const yearTicks = [2016, 2018, 2020, 2022, 2024, 2026].map(y => [new Date(`${y}-01-01`), String(y)]);
  lineChart($('#ch-weekly'), {
    title: 'Indego trips per day, weekly average', note: 'All bike types; e-bikes shown separately from 2018.',
    x: dates, xfmt: d => 'Week of ' + d.toISOString().slice(0, 10), xticks: yearTicks,
    series: [{ name: 'All trips', color: C.indego, values: S.weekly.total }, { name: 'E-bike trips', color: C.alt, values: S.weekly.electric.map((v, i) => dates[i] < new Date('2018-06-01') ? null : v) }],
  });
  const sc = S.scale;
  barChart($('#ch-scale'), {
    title: 'Trips per directed station pair, per year', note: '2026 covers January–September only.', h: 230,
    labels: sc.year.map(String), values: sc.trips_per_od, color: C.indego, yfmt: v => fmt(v),
    tipf: i => `<b>${sc.year[i]}</b><br>${fmt(sc.trips[i])} trips<br>${fmt(sc.physical_sites[i])} station sites<br>${fmt(sc.directed_od_physical[i])} directed pairs used<br><b>${fmt(sc.trips_per_od[i], 1)}</b> trips per pair`,
  });

  /* ---- weather scatter with binned mean */
  (() => {
    const W = S.weather, host = $('#ch-weather');
    const f = frame(host, { title: 'Summer days: demand index vs daily maximum temperature', note: 'Index 1.0 = median dry day of the same year and day type. Hollow dots: rain ≥ 1 mm.', h: 360, legend: [['Day', C.indego, 1], ['Mean of dry days, 2 °C bins', C.heat]] });
    const X = lin(14, 40, 0, f.iw), Y = lin(0, 1.6, f.ih, 0);
    yAxis(f, Y, 1.6, v => v.toFixed(1), 4);
    [15, 20, 25, 30, 35, 40].forEach(t => text(f.g, X(t), f.ih + 18, t + '°C', { 'text-anchor': 'middle' }));
    el('line', { x1: X(32.2), x2: X(32.2), y1: 0, y2: f.ih, stroke: C.heat, 'stroke-dasharray': '4 4', opacity: .6 }, f.g);
    text(f.g, X(32.2) + 4, 12, '90 °F', { style: `fill:${C.heat};font-size:11px` });
    const pts = [];
    W.tmax.forEach((t, i) => {
      if (t == null || W.idx[i] == null) return;
      const dry = W.prcp[i] < 1, y = Math.min(W.idx[i], 1.6);
      const c = el('circle', { cx: X(t), cy: Y(y), r: 3.2, fill: dry ? C.indego : '#fff', stroke: C.indego, 'stroke-width': dry ? 0 : 1, 'fill-opacity': dry ? .32 : 1 }, f.g);
      pts.push([X(t), Y(y), i, c]);
    });
    const bins = {};
    W.tmax.forEach((t, i) => { if (t == null || W.idx[i] == null || W.prcp[i] >= 1) return; const b = Math.floor(t / 2) * 2 + 1; (bins[b] = bins[b] || []).push(W.idx[i]); });
    const bl = Object.entries(bins).filter(([, v]) => v.length >= 8).map(([b, v]) => [+b, v.reduce((s, x) => s + x, 0) / v.length, v.length]).sort((a, b) => a[0] - b[0]);
    el('path', { d: bl.map(([b, m], k) => (k ? 'L' : 'M') + X(b) + ',' + Y(m)).join(''), fill: 'none', stroke: C.heat, 'stroke-width': 2.5 }, f.g);
    bl.forEach(([b, m]) => el('circle', { cx: X(b), cy: Y(m), r: 4.5, fill: C.heat, stroke: '#fff', 'stroke-width': 2 }, f.g));
    const ring = el('circle', { r: 7, fill: 'none', stroke: C.ink, 'stroke-width': 1.5, opacity: 0 }, f.g);
    const hit = el('rect', { width: f.iw, height: f.ih, fill: 'transparent' }, f.g);
    hit.addEventListener('mousemove', ev => {
      const pt = f.svg.createSVGPoint(); pt.x = ev.clientX; pt.y = ev.clientY; const p = pt.matrixTransform(f.g.getScreenCTM().inverse());
      let best = null, bd = 400; pts.forEach(q => { const d = (q[0] - p.x) ** 2 + (q[1] - p.y) ** 2; if (d < bd) { bd = d; best = q; } });
      if (!best) { ring.setAttribute('opacity', 0); hideTip(); return; }
      const i = best[2]; ring.setAttribute('cx', best[0]); ring.setAttribute('cy', best[1]); ring.setAttribute('opacity', 1);
      showTip(`<b>${W.date[i]}</b> (${W.weekend[i] ? 'weekend' : 'weekday'})<br>Max ${W.tmax[i]} °C · rain ${W.prcp[i]} mm<br>${fmt(W.trips[i])} trips · index <b>${W.idx[i].toFixed(2)}</b>`, ev);
    });
    hit.addEventListener('mouseleave', () => { ring.setAttribute('opacity', 0); hideTip(); });
  })();
  const hd = S.heat_days;
  barChart($('#ch-heatdays'), {
    title: 'Summer days reaching 90 °F (32.2 °C) at KPHL', h: 200, labels: hd.year.map(y => "'" + String(y).slice(2)), values: hd.H90_days, color: C.heat,
    tipf: i => `<b>${hd.year[i]}</b><br>${hd.H90_days[i]} days ≥ 90 °F<br>${hd.H95_days[i]} days ≥ 95 °F<br>${hd.HI100_days[i]} days heat index ≥ 100 °F`,
  });

  /* ---- RWGPS funnel */
  const fn = $('#funnel'), top = S.funnel[0][1];
  fn.innerHTML = S.funnel.map(([l, v]) => `<div class="f"><div class="bar"><i data-w="${(v / top * 100).toFixed(1)}"></i><span>${l}</span></div><b>${fmt(v)}</b></div>`).join('');
  whenVisible(fn, () => $$('i', fn).forEach((b, k) => setTimeout(() => b.style.width = b.dataset.w + '%', k * 160)));

  /* ---- API sample tables */
  const api = S.sample_api, view = $('#api-view');
  const tableHTML = (cols, rows) => `<table class="tbl"><thead><tr>${cols.map(c => `<th>${c}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(v => `<td>${v ?? ''}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  const showApi = k => {
    if (k === 'meta') view.innerHTML = `<pre style="margin:0;font:13px/1.5 var(--mono);white-space:pre-wrap">${JSON.stringify(api.meta, null, 2).replace(/</g, '&lt;')}</pre>`;
    else view.innerHTML = tableHTML(api[k].cols, api[k].rows);
  };
  $$('#api-tabs button').forEach(b => b.onclick = () => { $$('#api-tabs button').forEach(x => x.setAttribute('aria-pressed', String(x === b))); showApi(b.dataset.k); });
  showApi('meta');

  /* ---- weekday × hour */
  const hwHost = $('#ch-hw');
  const drawHW = k => heatmap(hwHost, k ? S.hw_rwgps : S.hw_indego, { title: k ? 'RWGPS departures, summer 2026' : 'Indego departures, summer 2026', note: 'Share of all departures by weekday and hour.', color: k ? C.rwgps : C.indego });
  seg(hwHost, ['Indego', 'RWGPS'], drawHW); drawHW(0);

  const inc = S.income;
  hbars($('#ch-income'), {
    title: 'Where riding happens, by tract income quartile', note: 'Share of population, Indego station use, and RWGPS riding time.',
    rows: ['Q1 (lowest)', 'Q2', 'Q3', 'Q4 (highest)'],
    series: [{ name: 'Population', color: C.grey, values: inc.population }, { name: 'Indego starts + ends', color: C.indego, values: inc.indego_starts_plus_ends }, { name: 'RWGPS riding time', color: C.rwgps, values: inc.rwgps_ride_s }],
    xfmt: v => pct(v), max: .8, labelW: 100,
  });

  /* ---- facilities */
  const fk = S.fac_km;
  const facName = { protected: 'Protected', buffered: 'Buffered', conventional: 'Painted lane', shared: 'Shared / sharrow', trail: 'Off-street trail', bike_path: 'Bike-permitted path' };
  hbars($('#ch-fac'), { title: 'Standard facility layer, km of network edges', note: `${fmt(fk.reduce((s, r) => s + r[1], 0))} km with a facility; from the city layer, OSM, or both.`, rows: fk.map(r => facName[r[0]] || r[0]), series: [{ name: 'km', color: C.rwgps, values: fk.map(r => r[1]) }], xfmt: v => fmt(v), labelW: 140 });

  /* ---- map-matching KPIs */
  const mm = S.mm;
  $('#mm-sigma').textContent = mm.params.sigma; $('#mm-beta').textContent = mm.params.beta;
  $('#wrongfac').textContent = mm.fac_wrong_trips_pct + '%';
  $('#mm-kpis').innerHTML = [
    [fmt(mm.inputs.trips), 'summer-2026 rides matched'], [fmt(mm.inputs.points / 1e6, 1) + 'M', 'points after 8 m thinning'],
    [mm.qa[2] + '%', 'points matched to an edge'], [mm.qa[3] + ' m', 'mean GPS offset'], [fmt(mm.vcount), 'virtual links left (network gaps)'],
  ].map(([b, s]) => `<div><b>${b}</b><span>${s}</span></div>`).join('');

  /* ---- sub-path KPIs */
  const sp = S.sp;
  $('#sp-kpis').innerHTML = [[fmt(sp.n), 'station-to-station sub-paths, summer 2026'], [fmt(sp.users), 'riders contributing'], [sp.det_med.toFixed(3), 'median length vs legal shortest path']].map(([b, s]) => `<div><b>${b}</b><span>${s}</span></div>`).join('');

  /* ---- coverage by distance */
  const c26 = S.coverage_2026.filter(r => r[0] !== 'all' && r[0] !== '10+ km');
  const cp = S.coverage_pooled, norm = s => s.replace('–', '-').replace(' km', '').trim();
  const pooledBy = Object.fromEntries(cp.band.map((b, i) => [norm(b), cp.trips_users_ge3[i]]));
  hbars($('#ch-cov'), {
    title: 'Indego trips on an OD with ≥ 3 RWGPS riders', note: 'By straight-line distance between stations. Trips under 0.5 km are excluded by design.',
    rows: c26.map(r => r[0]), labelW: 80, max: 1, xfmt: v => pct(v),
    series: [{ name: 'Summer 2026 tracks only', color: C.grey, values: c26.map(r => r[4] / 100) }, { name: 'All years pooled, 2016–2026', color: C.rwgps, values: c26.map(r => pooledBy[norm(r[0])] ?? 0) }],
  });
  const cy = S.coverage_year;
  lineChart($('#ch-covyear'), {
    title: 'Coverage of each Indego year (≥ 3 riders on the OD)', h: 300, x: cy.year, xfmt: v => String(v), ymax: 1, yfmt: v => pct(v),
    xticks: [2016, 2018, 2020, 2022, 2024, 2026].map(y => [y, String(y)]),
    series: [{ name: 'RWGPS from any year', color: C.rwgps, values: cy.trips_users_ge3, marks: true }, { name: 'RWGPS from the same year only', color: C.alt, values: cy.trips_same_year_ge3, marks: true }],
  });

  /* ---- observed vs shortest */
  const rf = S.rfac, rfHost = $('#ch-rfac');
  const drawRf = k => {
    const r = rf[k];
    dumbbell(rfHost, {
      title: `Route attributes on covered ODs · ${r[0] === '全部' ? 'all distances' : r[0]}`, note: `${fmt(r[1])} ODs, weighted by ${fmt(r[2])} Indego trips. Median length ratio ${r[9]}.`,
      rows: ['Bike facility share', 'Low-stress share', 'Arterial without facility'],
      a: { name: 'Observed routes', color: C.rwgps, values: [r[3], r[5], r[7]] }, b: { name: 'Shortest legal path', color: C.alt, values: [r[4], r[6], r[8]] },
    });
  };
  const allIdx = rf.length - 1;
  seg(rfHost, rf.map(r => r[0] === '全部' ? 'All' : r[0]), i => drawRf(i), allIdx); drawRf(allIdx);

  const T1 = S.transfer.T1 || [];
  const splitName = { S_purpose: 'Loop vs point-to-point', S_speed: 'Slow (≤ 18 km/h) vs fast', S_activity: 'Commute/generic vs road/gravel', S_group: 'Group vs solo ride', S_indego_like: 'Indego-like vs other' };
  dumbbell($('#ch-transfer'), {
    title: 'Do different RWGPS riders choose different routes?', note: 'Median edge-use similarity between two rider groups on the same OD, vs a random split of the same riders.',
    rows: T1.map(t => splitName[t.split] || t.split), labelW: 210, max: 1, xfmt: v => v.toFixed(2),
    a: { name: 'Between groups', color: C.rwgps, values: T1.map(t => t.sim_median) }, b: { name: 'Random split baseline', color: C.grey, values: T1.map(t => t.sim_perm_median) },
  });
});

/* ---------------------------------------------------------------- Leaflet maps (lazy) */
const tiles = () => L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap contributors', maxZoom: 19, className: 'muted-tiles' });
const pairs = a => { const o = []; for (let i = 0; i < a.length; i += 2) o.push([a[i], a[i + 1]]); return o; };
function whenVisible(node, fn) {
  let done = false; const go = () => { if (!done) { done = true; fn(); } };
  new IntersectionObserver((es, o) => { if (es.some(e => e.isIntersecting)) { o.disconnect(); go(); } }, { rootMargin: '300px' }).observe(node);
  setTimeout(go, 3000);   // fallback: initialise anyway once the page has settled
}

whenVisible($('#mm-map'), () => load('matching').then(M => {
  const map = L.map('mm-map', { scrollWheelZoom: false }).setView([39.95, -75.17], 13); tiles().addTo(map);
  const layer = L.layerGroup().addTo(map), pick = $('#mm-pick');
  const nice = { random: 'random sample', 'largest edge/GPS length ratio': 'longest vs GPS', 'most unresolved jumps': 'most gaps' };
  pick.innerHTML = M.trips.map((t, i) => `<option value="${i}">Track ${i + 1} · ${nice[t.label] || t.label}</option>`).join('');
  const draw = i => {
    layer.clearLayers(); const t = M.trips[i];
    const g = pairs(t.gps);
    g.forEach(p => L.circleMarker(p, { radius: 2.2, color: '#9aa7b4', weight: 0, fillOpacity: .8 }).addTo(layer));
    t.e.forEach((e, k) => { const c = M.edges[e]; if (c) L.polyline(pairs(c), { color: t.w[k] ? '#c2187a' : t.f[k] ? C.heat : C.ink, weight: 4, opacity: .85 }).addTo(layer); });
    map.fitBounds(L.latLngBounds(g), { padding: [20, 20] });
    $('#mm-stat').textContent = `Matched length / GPS length ${t.ratio} · mean offset ${t.off} m · unresolved jumps ${t.jumps} · ${t.e.length} edge traversals. Tracks are random samples, trimmed at both ends.`;
  };
  pick.onchange = () => draw(+pick.value); draw(0);
}));

whenVisible($('#rx-map'), () => load('routes').then(R => {
  const map = L.map('rx-map', { scrollWheelZoom: false }).setView([39.955, -75.17], 14); tiles().addTo(map);
  const layer = L.layerGroup().addTo(map), pick = $('#rx-pick');
  const ods = R.ods.map((o, i) => ({ ...o, i })).sort((a, b) => b.indego - a.indego);
  const def = ods.find(o => o.o === '3475' && o.d === '3051') || ods[0];
  pick.innerHTML = ods.map(o => `<option value="${o.i}" ${o === def ? 'selected' : ''}>${o.on} → ${o.dn} (${fmt(o.indego)} trips)</option>`).join('');
  const geom = ids => ids.filter(e => R.edges[e]).map(e => pairs(R.edges[e]));
  let sel = 0;
  const draw = idx => {
    const o = R.ods[idx]; layer.clearLayers();
    const all = [];
    const sp = L.polyline(geom(o.sp.e), { color: C.alt, weight: 4, dashArray: '7 7', opacity: .95 }).addTo(layer); all.push(sp);
    const cls = o.cl.slice(0, 6);
    cls.forEach((c, k) => {
      const pl = L.polyline(geom(c.e), { color: C.rwgps, weight: 3 + 9 * c.share, opacity: k === sel ? .95 : .35 }).addTo(layer);
      pl.on('click', () => { sel = k; draw(idx); });
      pl.bindTooltip(`Corridor ${k + 1}: ${pct(c.share)} of riders`, { sticky: true });
      all.push(pl);
    });
    [o.o, o.d].forEach((s, k) => { const p = R.stations[s]; if (p) L.circleMarker([p[0], p[1]], { radius: 7, color: '#fff', weight: 2, fillColor: C.indego, fillOpacity: 1 }).bindTooltip((k ? 'D · ' : 'O · ') + p[2]).addTo(layer); });
    map.fitBounds(L.featureGroup(all).getBounds(), { padding: [30, 30] });
    $('#rx-head').innerHTML = `<b>${o.on} → ${o.dn}</b>${fmt(o.indego)} Indego trips (summer 2026) · ${fmt(o.users)} RWGPS riders · ${fmt(o.sl)} m straight line · ${o.n_cl} corridors${o.cl.length < o.n_cl ? ` (${cls.length} shown)` : ''}`;
    $('#rx-routes').innerHTML = cls.map((c, k) => `<button type="button" data-k="${k}" aria-pressed="${k === sel}"><i style="background:${C.rwgps};opacity:${k === sel ? 1 : .45}"></i>Corridor ${k + 1} · ${fmt(c.len)} m<span class="s">${pct(c.share)} riders</span></button>`).join('')
      + `<button type="button" disabled aria-pressed="true"><i style="background:${C.alt}"></i>Shortest legal path · ${fmt(o.sp.len)} m<span class="s">reference</span></button>`;
    $$('#rx-routes button[data-k]').forEach(b => b.onclick = () => { sel = +b.dataset.k; draw(idx); });
    const c = cls[sel] || cls[0], s = o.sp;
    const rows = [['Bike facility', c.fac, s.fac], ['Low-stress', c.low, s.low], ['Arterial, no facility', c.art, s.art], ['Tree canopy', c.can, s.can]];
    $('#rx-bars').innerHTML = `<div style="font-size:12.5px;color:var(--muted)">Corridor ${sel + 1} <span style="color:${C.rwgps}">■</span> vs shortest <span style="color:${C.alt}">■</span></div>` + rows.map(([n, a, b]) => `
      <div class="row"><span>${n}</span><div class="t"><i style="width:${a * 100}%;background:${C.rwgps}"></i></div><span class="v">${pct(a)}</span></div>
      <div class="row"><span></span><div class="t"><i style="width:${b * 100}%;background:${C.alt}"></i></div><span class="v">${pct(b)}</span></div>`).join('')
      + `<div class="row"><span>Longest gap</span><span style="grid-column:2/4;color:var(--muted)">${fmt(c.gap)} m vs ${fmt(s.gap)} m without a facility</span></div>`;
  };
  pick.onchange = () => { sel = 0; draw(+pick.value); };
  draw(def.i);
}));

/* ---------------------------------------------------------------- pilots: RQ1-RQ3 */
/* curve with a 95% CI band, one or more series, crosshair tooltip */
function bandChart(host, { title, note, series, xlab, xfmt = v => v + ' °C', ymin = .8, ymax = 1.2, h = 340, ref = 1 }) {
  const f = frame(host, { title, note, h, legend: series.length > 1 ? series.map(s => [s.name, s.color]) : null });
  const xs = series.flatMap(s => s.x), x0 = Math.min(...xs), x1 = Math.max(...xs);
  const X = lin(x0, x1, 0, f.iw), Y = lin(ymin, ymax, f.ih, 0);
  yAxis(f, Y, ymax, v => v.toFixed(2), 4, ymin);
  for (let t = Math.ceil(x0 / 2) * 2; t <= x1; t += 2) text(f.g, X(t), f.ih + 18, t, { 'text-anchor': 'middle' });
  text(f.g, f.iw, f.ih + 32, xlab, { 'text-anchor': 'end' });
  el('line', { x1: 0, x2: f.iw, y1: Y(ref), y2: Y(ref), stroke: C.muted, 'stroke-dasharray': '4 4' }, f.g);
  const cl = v => Math.max(ymin, Math.min(ymax, v));
  series.forEach(s => {
    const up = s.x.map((t, i) => `${X(t)},${Y(cl(s.up[i]))}`), lo = s.x.map((t, i) => `${X(t)},${Y(cl(s.lo[i]))}`).reverse();
    el('polygon', { points: up.concat(lo).join(' '), fill: s.color, 'fill-opacity': .13 }, f.g);
    el('path', { d: s.x.map((t, i) => (i ? 'L' : 'M') + X(t) + ',' + Y(cl(s.y[i]))).join(''), fill: 'none', stroke: s.color, 'stroke-width': 2.4 }, f.g);
  });
  const cross = el('line', { y1: 0, y2: f.ih, stroke: '#9aabba', 'stroke-dasharray': '3 3', opacity: 0 }, f.g);
  const hit = el('rect', { width: f.iw, height: f.ih, fill: 'transparent' }, f.g);
  hit.addEventListener('mousemove', ev => {
    const pt = f.svg.createSVGPoint(); pt.x = ev.clientX; pt.y = ev.clientY; const p = pt.matrixTransform(f.g.getScreenCTM().inverse());
    const t = x0 + p.x / f.iw * (x1 - x0);
    cross.setAttribute('x1', p.x); cross.setAttribute('x2', p.x); cross.setAttribute('opacity', 1);
    showTip(`<b>${xfmt(t.toFixed(1))}</b><br>` + series.map(s => {
      let i = 0, bd = 1e9; s.x.forEach((v, k) => { if (Math.abs(v - t) < bd) { bd = Math.abs(v - t); i = k; } });
      return bd > 1 ? '' : `<span style="color:${s.color}">●</span> ${s.name}: <b>${s.y[i].toFixed(3)}</b> (${s.lo[i].toFixed(2)}–${s.up[i].toFixed(2)})`;
    }).filter(Boolean).join('<br>'), ev);
  });
  hit.addEventListener('mouseleave', () => { cross.setAttribute('opacity', 0); hideTip(); });
}

/* forest plot: rows x groups, point + CI */
function forest(host, { title, note, rows, groups, xfmt = v => fmt(v), unit = '', xlim }) {
  const rowH = 22 * groups.length + 16;
  const f = frame(host, { title, note, h: rows.length * rowH + 44, legend: groups.map(g => [g.name, g.color, 1]), m: { t: 8, r: 20, b: 30, l: 170 } });
  const vals = rows.flatMap((r, i) => groups.flatMap(g => { const v = g.values[i]; return v ? [v[0] - 1.96 * v[1], v[0] + 1.96 * v[1]] : []; }));
  const lo = xlim ? xlim[0] : Math.min(0, ...vals), hi = xlim ? xlim[1] : Math.max(0, ...vals), pad = (hi - lo) * .06;
  const cx = v => Math.max(lo - pad, Math.min(hi + pad, v));
  const X = lin(lo - pad, hi + pad, 0, f.iw);
  const g0 = el('g', { class: 'grid' }, f.g);
  const step = niceMax((hi - lo) / 5);
  for (let v = Math.ceil((lo - pad) / step) * step; v <= hi + pad; v += step) { el('line', { x1: X(v), x2: X(v), y1: 0, y2: f.ih }, g0); text(f.g, X(v), f.ih + 18, xfmt(v), { 'text-anchor': 'middle' }); }
  el('line', { x1: X(0), x2: X(0), y1: 0, y2: f.ih, stroke: C.muted }, f.g);
  text(f.g, f.iw, f.ih + 32, unit, { 'text-anchor': 'end' });
  rows.forEach((r, i) => {
    const y0 = i * rowH + 8;
    text(f.g, -10, y0 + (groups.length * 22) / 2 + 2, r, { 'text-anchor': 'end', class: 'lab' });
    groups.forEach((g, k) => {
      const v = g.values[i]; if (!v) return;
      const y = y0 + k * 22 + 8;
      el('line', { x1: X(cx(v[0] - 1.96 * v[1])), x2: X(cx(v[0] + 1.96 * v[1])), y1: y, y2: y, stroke: g.color, 'stroke-width': 2 }, f.g);
      const off = cx(v[0]) !== v[0];
      if (off) el('path', { d: `M${X(cx(v[0]))},${y} l${v[0] < 0 ? 9 : -9},-6 v12z`, fill: g.color }, f.g);
      else el('circle', { cx: X(v[0]), cy: y, r: 5.5, fill: g.color, stroke: '#fff', 'stroke-width': 2 }, f.g);
      const hit = el('rect', { x: -170, y: y - 11, width: f.iw + 170, height: 22, fill: 'transparent' }, f.g);
      hit.addEventListener('mousemove', ev => showTip(`<b>${r}</b><br>${g.name}: <b>${xfmt(v[0])} ${unit}</b><br>95% CI ${xfmt(v[0] - 1.96 * v[1])} to ${xfmt(v[0] + 1.96 * v[1])}`, ev));
      hit.addEventListener('mouseleave', hideTip);
    });
  });
}

const CAN = [[5, '#e3efd9'], [15, '#b4d69c'], [30, '#79b764'], [50, '#3f8e3c'], [101, '#1d5c27']];
const canColor = v => CAN.find(([t]) => v < t)[1];

Promise.all([load('pilots'), load('layers')]).then(([P, Ly]) => {
  /* ---- RQ1 */
  const r1 = P.rq1, s1 = r1.summary;
  $('#rq1-n').textContent = fmt(s1.hours);
  const kp = (b, s) => `<div><b>${b}</b><span>${s}</span></div>`;
  $('#rq1-kpis').innerHTML = kp(s1.peak_t.toFixed(1) + ' °C', `demand peak, ${pct(s1.peak_irr - 1)} above 24 °C`)
    + kp('−' + pct(1 - s1.irr_35_vs_peak[0]), `at 35 °C vs the peak (95% CI ${pct(1 - s1.irr_35_vs_peak[2])}–${pct(1 - s1.irr_35_vs_peak[1])})`)
    + kp('−' + pct(1 - s1.rain_wet), 'on days with ≥ 5 mm rain');
  const rq1Host = $('#ch-rq1');
  const per = r1.period, pc = { morning: C.indego, midday: C.heat, evening: C.alt };
  const drawRq1 = k => {
    if (k === 0) bandChart(rq1Host, { title: 'Hourly demand vs temperature (incidence-rate ratio vs 24 °C)', note: 'Same hour of day, day type, month, year and rain; 95% CI shaded.', xlab: 'hourly air temperature, KPHL', series: [{ name: 'All hours', color: C.heat, x: r1.curve.t, y: r1.curve.irr, lo: r1.curve.lo, up: r1.curve.up }] });
    if (k === 1) bandChart(rq1Host, { title: 'Temperature response by time of day', note: 'Separate spline per period; each curve shown over the temperatures that period actually sees.', xlab: 'hourly air temperature, KPHL', ymax: 1.3, series: ['morning', 'midday', 'evening'].map(p => ({ name: p[0].toUpperCase() + p.slice(1), color: pc[p], x: per[p].t, y: per[p].irr, lo: per[p].lo, up: per[p].up })) });
    if (k === 2) bandChart(rq1Host, { title: 'Sensitivity: heat index instead of air temperature', note: 'Heat index combines temperature and humidity (NWS formula).', xlab: 'hourly heat index', series: [{ name: 'Heat index', color: C.heat, x: r1.hi.hi, y: r1.hi.irr, lo: r1.hi.lo, up: r1.hi.up }] });
  };
  seg(rq1Host, ['All hours', 'By time of day', 'Heat index'], drawRq1); drawRq1(0);

  /* ---- RQ2 */
  const r2 = P.rq2, V = r2.summary.variants;
  $('#rq2-n').textContent = fmt(V.main.obs); $('#rq2-r').textContent = fmt(V.main.riders);
  const vn = { main: ['Main set', C.rwgps], observed_only: ['Observed corridors only', C.grey], targeted: ['+ facility/canopy-seeking paths', C.alt] };
  const attrs = [['fac_share', 'Bike facility'], ['art_nofac_share', 'Arterial, no facility'], ['canopy', 'Tree canopy']];
  const rq2Host = $('#ch-rq2');
  forest(rq2Host, {
    title: 'Detour riders accept for +10 percentage points of…', note: 'Willingness to detour from model M2 in three choice-set designs; 95% CI (delta method, rider-clustered).',
    rows: attrs.map(a => a[1]), unit: 'metres', xfmt: v => Math.round(v), xlim: [-800, 800],
    groups: Object.entries(vn).map(([k, [n, c]]) => ({ name: n, color: c, values: attrs.map(([a]) => V[k].fits.M2.wtp_m_per_10pp[a] || null) })),
  });
  const hot = r2.coef.find(c => c.variant === 'main' && c.model === 'M3' && c.term === 'canopy_hot');
  const np_ = document.createElement('p'); np_.className = 'note';
  np_.innerHTML = `Arrow = estimate beyond the axis (canopy, observed-only set: ${Math.round(V.observed_only.fits.M2.wtp_m_per_10pp.canopy[0])} m, SE ${Math.round(V.observed_only.fits.M2.wtp_m_per_10pp.canopy[1])}). Canopy × hot hour (M3, ${pct(V.main.hot_share)} of choices at ≥ 30 °C): β = ${hot.coef.toFixed(2)}, SE ${hot.se.toFixed(2)}, not significant.`;
  rq2Host.appendChild(np_);

  /* ---- canopy KPIs + class chart */
  const r3 = P.rq3;
  $('#can-exp').textContent = pct(r3.exposure_canopy_base);
  $('#can-kpis').innerHTML = kp(pct(P.can_network), 'canopy within 10 m, whole network (length-weighted)') + kp(pct(r3.exposure_canopy_base), 'canopy along Indego trips (trip-km-weighted)');
  const cc = P.can_class;
  hbars($('#ch-canclass'), { title: 'Canopy within 10 m by street type', rows: cc.g, series: [{ name: 'canopy', color: '#3f8e3c', values: cc.canopy }], xfmt: v => pct(v), max: .6, labelW: 150 });

  /* ---- RQ3 KPIs */
  const A = r3.A, B = r3.B;
  $('#rq3-obs').textContent = pct(r3.trips_observed_routes / r3.trips_total);
  $('#rq3-kpis').innerHTML = kp(`${pct(r3.exposure_canopy_base)} → ${pct(A.exposure_after)}`, 'trip-km-weighted canopy if the top 20 km are shaded')
    + kp(pct(A.share_trips_touching), 'of trips pass at least one shaded edge') + kp(pct(B.share_trips_shadier), `of trips have a shadier path ≤ 15% longer (+${Math.round(B.can_gain_median * 100)} pp canopy)`);

  /* ---- shared edge data */
  const cols = Object.fromEntries(Ly.cols.map((c, i) => [c, i]));
  const rows = Ly.rows.map(r => ({ id: r[cols.edge_id], can: r[cols.canopy], km: r[cols.trip_km], shade: r[cols.shade], link: r[cols.link] }));
  const geo = id => pairs(Ly.edges[id]);
  const renderer = () => L.canvas({ padding: .3 });

  whenVisible($('#can-map'), () => {
    const map = L.map('can-map', { scrollWheelZoom: false, preferCanvas: true }).setView([39.953, -75.175], 14); tiles().addTo(map);
    const r = renderer();
    rows.forEach(e => L.polyline(geo(e.id), { renderer: r, color: canColor(e.can), weight: e.can >= 30 ? 3.2 : 2.2, opacity: .95 }).addTo(map));
    $('#can-key').innerHTML = CAN.map(([t, c], i) => `<span><i style="background:${c};height:6px"></i>${i ? CAN[i - 1][0] : 0}–${t > 100 ? 100 : t}%</span>`).join('') + '<span style="color:var(--muted)">canopy within 10 m</span>';
  });

  whenVisible($('#rq3-map'), () => {
    const map = L.map('rq3-map', { scrollWheelZoom: false, preferCanvas: true }).setView([39.95, -75.17], 14); tiles().addTo(map);
    const r = renderer(), layer = L.layerGroup().addTo(map);
    const loaded = rows.filter(e => e.km > 0).map(e => e.km).sort((a, b) => a - b);
    const q = p => loaded[Math.floor(p * (loaded.length - 1))];
    const qs = [q(.5), q(.8), q(.95)], blues = ['#c9d9ef', '#7fa3d6', '#3a6fbf', '#173d75'];
    const lc = v => blues[qs.filter(t => v > t).length];
    const draw = k => {
      layer.clearLayers();
      rows.forEach(e => {
        if (k === 'load') { if (e.km > 0) L.polyline(geo(e.id), { renderer: r, color: lc(e.km), weight: 1.5 + qs.filter(t => e.km > t).length, opacity: .9 }).addTo(layer); }
        else if (k === 'shade') { if (e.km > 0) L.polyline(geo(e.id), { renderer: r, color: e.shade ? C.heat : '#c5cfd8', weight: e.shade ? 5 : 1.5, opacity: e.shade ? 1 : .7 }).addTo(layer); }
        else if (e.km > 0 || e.link) L.polyline(geo(e.id), { renderer: r, color: e.link ? C.alt : '#c5cfd8', weight: e.link ? 4 : 1.5, opacity: e.link ? 1 : .7 }).addTo(layer);
      });
      const top = (k === 'shade' ? A : B).top_streets.slice(0, 5).map(s => s.street).join(', ');
      $('#rq3-key').innerHTML = k === 'load'
        ? blues.map((c, i) => `<span><i style="background:${c};height:6px"></i>${['≤ median', 'to p80', 'to p95', 'top 5%'][i]}</span>`).join('') + '<span style="color:var(--muted)">summer-2026 Indego trip-km per edge</span>'
        : k === 'shade' ? `<span><i style="background:${C.heat};height:6px"></i>top 20 km to shade (mean canopy ${pct(A.mean_canopy_picked_before)} now)</span><span style="color:var(--muted)">Top streets: ${top}</span>`
          : `<span><i style="background:${C.alt};height:6px"></i>streets on shadier alternatives that lack a facility</span><span style="color:var(--muted)">Top streets: ${top}</span>`;
    };
    $$('#rq3-tabs button').forEach(b => b.onclick = () => { $$('#rq3-tabs button').forEach(x => x.setAttribute('aria-pressed', String(x === b))); draw(b.dataset.k); });
    draw('load');
  });

  whenVisible($('#cs-map'), () => {
    const map = L.map('cs-map', { scrollWheelZoom: false }).setView([39.955, -75.17], 14); tiles().addTo(map);
    const layer = L.layerGroup().addTo(map), pick = $('#cs-pick');
    const lemon = Ly.sets.findIndex(z => z.o === '3475' && z.d === '3051');
    pick.innerHTML = Ly.sets.map((z, i) => `<option value="${i}" ${i === Math.max(lemon, 0) ? 'selected' : ''}>${z.on} → ${z.dn}</option>`).join('');
    const kindName = { observed: 'Observed', shortest: 'Shortest', penalty1: 'Link-penalty 1', penalty2: 'Link-penalty 2' };
    const draw = i => {
      layer.clearLayers(); const z = Ly.sets[i], lines = [];
      z.alts.forEach((a, k) => {
        if (!a.e) { lines.push(null); return; }
        const pl = L.polyline(a.e.filter(e => Ly.edges[e]).map(geo), a.kind === 'observed' ? { color: C.rwgps, weight: 3 + Math.min(8, a.n / 6), opacity: .8 } : { color: C.alt, weight: 3.5, dashArray: '7 6', opacity: .9 }).addTo(layer);
        lines.push(pl);
      });
      [z.o, z.d].forEach(s => { const p = Ly.stations[s]; if (p) L.circleMarker([p[0], p[1]], { radius: 7, color: '#fff', weight: 2, fillColor: C.indego, fillOpacity: 1 }).bindTooltip(p[2]).addTo(layer); });
      const drawn = lines.filter(Boolean); if (drawn.length) map.fitBounds(L.featureGroup(drawn).getBounds(), { padding: [24, 24] });
      $('#cs-table').innerHTML = '<thead><tr><th>Route</th><th class="n">Riders</th><th class="n">m</th><th class="n">Facility</th><th class="n">Canopy</th></tr></thead><tbody>'
        + z.alts.map((a, k) => `<tr data-k="${k}"><td><span style="color:${a.kind === 'observed' ? C.rwgps : C.alt}">■</span> ${kindName[a.kind] || a.kind}${a.e ? '' : ' (hidden)'}</td><td class="n">${a.kind === 'observed' ? (a.n >= 3 ? a.n : '< 3') : '–'}</td><td class="n">${fmt(a.len)}</td><td class="n">${pct(a.fac)}</td><td class="n">${pct(a.can)}</td></tr>`).join('') + '</tbody>';
      $$('#cs-table tbody tr').forEach(tr => {
        const pl = lines[+tr.dataset.k]; if (!pl) return;
        tr.onmouseenter = () => { tr.classList.add('hl'); pl.setStyle({ weight: 9, opacity: 1 }); pl.bringToFront(); };
        tr.onmouseleave = () => { tr.classList.remove('hl'); const a = z.alts[+tr.dataset.k]; pl.setStyle(a.kind === 'observed' ? { weight: 3 + Math.min(8, a.n / 6), opacity: .8 } : { weight: 3.5, opacity: .9 }); };
      });
    };
    pick.onchange = () => draw(+pick.value); draw(+pick.value);
  });
});

/* ---------------------------------------------------------------- hero: real routes drawing in */
load('routes').then(R => {
  const cv = $('#hero-canvas'), ctx = cv.getContext('2d');
  const lines = [];
  R.ods.forEach(o => {
    const top = o.cl[0]; if (!top) return;
    const pts = top.e.flatMap(e => R.edges[e] ? pairs(R.edges[e]) : []);
    const sp = o.sp.e.flatMap(e => R.edges[e] ? pairs(R.edges[e]) : []);
    if (pts.length > 1) lines.push({ pts, sp, w: o.indego });
  });
  let la0 = 90, la1 = -90, lo0 = 180, lo1 = -180;
  lines.forEach(l => l.pts.forEach(([a, b]) => { la0 = Math.min(la0, a); la1 = Math.max(la1, a); lo0 = Math.min(lo0, b); lo1 = Math.max(lo1, b); }));
  const k = Math.cos(39.95 * Math.PI / 180);
  let W, H, proj;
  const size = () => {
    const dpr = Math.min(devicePixelRatio || 1, 2); W = cv.clientWidth; H = cv.clientHeight; cv.width = W * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const spanX = (lo1 - lo0) * k, spanY = la1 - la0, s = Math.min(W * .62 / spanX, H * .86 / spanY);
    const ox = W * .66 - (lo0 + lo1) / 2 * k * s, oy = H * .48 + (la0 + la1) / 2 * s;
    proj = ([a, b]) => [ox + b * k * s, oy - a * s];
    lines.forEach(l => { l.xy = l.pts.map(proj); l.spxy = l.sp.map(proj); l.len = 0; l.cum = [0]; for (let i = 1; i < l.xy.length; i++) { l.len += Math.hypot(l.xy[i][0] - l.xy[i - 1][0], l.xy[i][1] - l.xy[i - 1][1]); l.cum.push(l.len); } });
  };
  size(); addEventListener('resize', size);
  const maxW = Math.max(...lines.map(l => l.w));
  lines.forEach((l, i) => { l.delay = i * 22; l.phase = Math.random(); l.speed = 0.08 + Math.random() * 0.08; });
  const along = (l, d) => { let i = 1; while (i < l.cum.length && l.cum[i] < d) i++; if (i >= l.cum.length) return l.xy[l.xy.length - 1]; const t = (d - l.cum[i - 1]) / (l.cum[i] - l.cum[i - 1] || 1); return [l.xy[i - 1][0] + t * (l.xy[i][0] - l.xy[i - 1][0]), l.xy[i - 1][1] + t * (l.xy[i][1] - l.xy[i - 1][1])]; };
  const start = performance.now();
  let visible = true;
  new IntersectionObserver(es => { visible = es[0].isIntersecting; if (visible) requestAnimationFrame(frameFn); }).observe(cv);
  function stroke(xy, upto) { ctx.beginPath(); let d = 0; ctx.moveTo(xy[0][0], xy[0][1]); for (let i = 1; i < xy.length; i++) { const seg = Math.hypot(xy[i][0] - xy[i - 1][0], xy[i][1] - xy[i - 1][1]); if (d + seg > upto) { const t = (upto - d) / seg; ctx.lineTo(xy[i - 1][0] + t * (xy[i][0] - xy[i - 1][0]), xy[i - 1][1] + t * (xy[i][1] - xy[i - 1][1])); break; } d += seg; ctx.lineTo(xy[i][0], xy[i][1]); } ctx.stroke(); }
  function frameFn(now) {
    if (!visible) return;
    const t = reduced ? 1e9 : now - start;
    ctx.clearRect(0, 0, W, H); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    lines.forEach(l => {
      const p = Math.max(0, Math.min(1, (t - l.delay) / 1400));
      if (p <= 0) return;
      ctx.strokeStyle = 'rgba(199,163,255,.42)'; ctx.lineWidth = 1.2; ctx.setLineDash([3, 4]);
      if (l.spxy.length > 1) stroke(l.spxy, p * 4000);
      ctx.setLineDash([]); ctx.strokeStyle = 'rgba(63,211,154,.75)'; ctx.lineWidth = 1 + 2.6 * l.w / maxW;
      stroke(l.xy, p * l.len);
      if (p >= 1 && !reduced) {
        const q = along(l, ((t / 1000 * l.speed + l.phase) % 1) * l.len);
        ctx.fillStyle = '#e9fff6'; ctx.beginPath(); ctx.arc(q[0], q[1], 2.1, 0, 7); ctx.fill();
      }
    });
    if (!reduced) requestAnimationFrame(frameFn);
  }
  requestAnimationFrame(frameFn);
});
})();
