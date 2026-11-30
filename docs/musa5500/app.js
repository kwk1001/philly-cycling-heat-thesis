/* MUSA 5500 project page: scenes, charts, maps. No build step; Leaflet is the only library (vendor/).
   Data come from data/*.json, written by scripts/musa_site_data.py and scripts/musa_hero_assets.py. */
(() => {
'use strict';

const C = { indego: '#2563b8', rwgps: '#139160', heat: '#c8620a', alt: '#7f52b8', grey: '#8796a5', ink: '#152a3d', muted: '#55697c' };
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const NS = 'http://www.w3.org/2000/svg';
const fmt = (v, d = 0) => v == null || Number.isNaN(v) ? '–' : Number(v).toLocaleString('en-US', { maximumFractionDigits: d, minimumFractionDigits: d });
const pct = (v, d = 0) => v == null || Number.isNaN(v) ? '–' : (v * 100).toFixed(d) + '%';
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
const load = n => fetch(`data/${n}.json`).then(r => r.json());

function el(tag, attrs = {}, parent) { const n = document.createElementNS(NS, tag); for (const k in attrs) n.setAttribute(k, attrs[k]); if (parent) parent.appendChild(n); return n; }
function text(parent, x, y, s, attrs = {}) { const t = el('text', { x, y, ...attrs }, parent); t.textContent = s; return t; }
const set = (sel, html) => { const n = $(sel); if (n) n.innerHTML = html; };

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
function frame(host, { title, note, legend, w, h = 320, m = { t: 12, r: 18, b: 38, l: 58 } }) {
  [...host.children].forEach(c => { if (!c.classList.contains('ctl')) c.remove(); });
  w = w || Math.max(360, Math.round(host.clientWidth - 32)) || 600;
  if (title) { const d = document.createElement('p'); d.className = 'title'; d.textContent = title; host.appendChild(d); }
  if (note) { const d = document.createElement('p'); d.className = 'note'; d.textContent = note; host.appendChild(d); }
  const ctl = host.querySelector(':scope > .ctl'); if (ctl) host.appendChild(ctl);
  if (legend) {
    const lg = document.createElement('div'); lg.className = 'lg';
    lg.innerHTML = legend.map(([n, c, dot]) => `<span><i class="${dot ? 'dot' : ''}" style="background:${c}"></i>${n}</span>`).join('');
    host.appendChild(lg);
  }
  const svg = el('svg', { viewBox: `0 0 ${w} ${h}`, role: 'img', 'aria-label': title || '' }, host);
  return { svg, w, h, m, iw: w - m.l - m.r, ih: h - m.t - m.b, g: el('g', { transform: `translate(${m.l},${m.t})` }, svg) };
}
const lin = (d0, d1, r0, r1) => v => r0 + (v - d0) / (d1 - d0 || 1) * (r1 - r0);
function niceMax(v) { const p = 10 ** Math.floor(Math.log10(v)); const n = v / p; return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p; }
function yAxis(f, ys, max, tf = v => fmt(v), ticks = 4, min = 0) {
  const g = el('g', { class: 'grid' }, f.g);
  for (let i = 0; i <= ticks; i++) { const v = min + (max - min) * i / ticks, y = ys(v); el('line', { x1: 0, x2: f.iw, y1: y, y2: y }, g); text(f.g, -8, y + 4, tf(v), { 'text-anchor': 'end' }); }
}
function svgPoint(f, ev) { const pt = f.svg.createSVGPoint(); pt.x = ev.clientX; pt.y = ev.clientY; return pt.matrixTransform(f.g.getScreenCTM().inverse()); }
function roundTop(x, y, w, h, r) { r = Math.min(r, h, w / 2); if (h <= 0) return ''; return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`; }
function roundRight(x, y, w, h, r) { r = Math.min(r, w, h / 2); if (w <= 0) return ''; return `M${x},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h - r}Q${x + w},${y + h} ${x + w - r},${y + h}H${x}Z`; }

function lineChart(host, { title, note, x, series, yfmt = v => fmt(v), xfmt, h = 320, ymax, ymin = 0, xticks }) {
  const f = frame(host, { title, note, h, legend: series.length > 1 ? series.map(s => [s.name, s.color]) : null });
  const xs0 = x.map(v => v instanceof Date ? +v : v), xmin = Math.min(...xs0), xmax = Math.max(...xs0);
  const X = lin(xmin, xmax, 0, f.iw);
  const top = ymax ?? niceMax(Math.max(...series.flatMap(s => s.values.filter(v => v != null))));
  const Y = lin(ymin, top, f.ih, 0);
  yAxis(f, Y, top, yfmt, 4, ymin);
  (xticks || []).forEach(([v, lab]) => { const xx = X(+v); el('line', { x1: xx, x2: xx, y1: f.ih, y2: f.ih + 4, stroke: '#b9c7d3' }, f.g); text(f.g, xx, f.ih + 20, lab, { 'text-anchor': 'middle' }); });
  el('line', { x1: 0, x2: f.iw, y1: f.ih, y2: f.ih, stroke: '#b9c7d3' }, f.g);
  series.forEach(s => {
    let d = '', pen = false;
    s.values.forEach((v, i) => { if (v == null) { pen = false; return; } d += (pen ? 'L' : 'M') + X(xs0[i]).toFixed(1) + ',' + Y(v).toFixed(1); pen = true; });
    el('path', { d, fill: 'none', stroke: s.color, 'stroke-width': s.width || 2, 'stroke-linejoin': 'round', 'stroke-dasharray': s.dash || '' }, f.g);
    if (s.marks) s.values.forEach((v, i) => v != null && el('circle', { cx: X(xs0[i]), cy: Y(v), r: 4.5, fill: s.color, stroke: '#fff', 'stroke-width': 2 }, f.g));
  });
  const cross = el('line', { y1: 0, y2: f.ih, stroke: '#9aabba', 'stroke-dasharray': '3 3', opacity: 0 }, f.g);
  const dots = series.map(s => el('circle', { r: 5, fill: s.color, stroke: '#fff', 'stroke-width': 2, opacity: 0 }, f.g));
  const hit = el('rect', { width: f.iw, height: f.ih, fill: 'transparent' }, f.g);
  hit.addEventListener('mousemove', ev => {
    const p = svgPoint(f, ev), target = xmin + p.x / f.iw * (xmax - xmin);
    let i = 0, best = Infinity; xs0.forEach((v, k) => { const d = Math.abs(v - target); if (d < best) { best = d; i = k; } });
    cross.setAttribute('x1', X(xs0[i])); cross.setAttribute('x2', X(xs0[i])); cross.setAttribute('opacity', 1);
    series.forEach((s, k) => { const v = s.values[i]; dots[k].setAttribute('opacity', v == null ? 0 : 1); if (v != null) { dots[k].setAttribute('cx', X(xs0[i])); dots[k].setAttribute('cy', Y(v)); } });
    showTip(`<b>${xfmt ? xfmt(x[i]) : x[i]}</b><br>` + series.map(s => `<span style="color:${s.color}">●</span> ${s.name}: <b>${s.values[i] == null ? '–' : yfmt(s.values[i])}</b>`).join('<br>'), ev);
  });
  hit.addEventListener('mouseleave', () => { cross.setAttribute('opacity', 0); dots.forEach(d => d.setAttribute('opacity', 0)); hideTip(); });
}

function barChart(host, { title, note, labels, values, color, yfmt = v => fmt(v), tipf, h = 280 }) {
  const f = frame(host, { title, note, h });
  const top = niceMax(Math.max(...values)), Y = lin(0, top, f.ih, 0), bw = f.iw / labels.length;
  yAxis(f, Y, top, yfmt);
  labels.forEach((lab, i) => {
    const x = i * bw + bw * .18, w = bw * .64, y = Y(values[i]);
    const r = el('path', { d: roundTop(x, y, w, f.ih - y, 4), fill: color }, f.g);
    text(f.g, x + w / 2, f.ih + 18, lab, { 'text-anchor': 'middle' });
    const hit = el('rect', { x: i * bw, y: 0, width: bw, height: f.ih, fill: 'transparent' }, f.g);
    hit.addEventListener('mousemove', ev => { r.setAttribute('stroke', C.ink); showTip(tipf ? tipf(i) : `<b>${lab}</b><br>${yfmt(values[i])}`, ev); });
    hit.addEventListener('mouseleave', () => { r.removeAttribute('stroke'); hideTip(); });
  });
  el('line', { x1: 0, x2: f.iw, y1: f.ih, y2: f.ih, stroke: '#b9c7d3' }, f.g);
}

function hbars(host, { title, note, rows, series, xfmt = v => fmt(v), max, labelW = 130 }) {
  const bh = 14, gap = 3, rowH = series.length * (bh + gap) + 14;
  const f = frame(host, { title, note, h: rows.length * rowH + 36, legend: series.length > 1 ? series.map(s => [s.name, s.color]) : null, m: { t: 6, r: 60, b: 26, l: labelW } });
  const top = max ?? niceMax(Math.max(...series.flatMap(s => s.values))), X = lin(0, top, 0, f.iw);
  const g = el('g', { class: 'grid' }, f.g);
  for (let i = 0; i <= 4; i++) { const v = top * i / 4; el('line', { x1: X(v), x2: X(v), y1: 0, y2: f.ih }, g); text(f.g, X(v), f.ih + 17, xfmt(v), { 'text-anchor': 'middle' }); }
  rows.forEach((r, i) => {
    const y0 = i * rowH;
    text(f.g, -10, y0 + (series.length * (bh + gap)) / 2 + 4, r, { 'text-anchor': 'end', class: 'lab' });
    series.forEach((s, k) => {
      const y = y0 + k * (bh + gap), v = s.values[i];
      const b = el('path', { d: roundRight(0, y, X(v), bh, 4), fill: s.color }, f.g);
      text(f.g, X(v) + 6, y + bh - 2, xfmt(v), { style: 'font-size:12px' });
      const hit = el('rect', { x: -labelW, y, width: f.iw + labelW, height: bh + gap, fill: 'transparent' }, f.g);
      hit.addEventListener('mousemove', ev => { b.setAttribute('opacity', .8); showTip(`<b>${r}</b><br><span style="color:${s.color}">●</span> ${s.name}: <b>${xfmt(v)}</b>`, ev); });
      hit.addEventListener('mouseleave', () => { b.removeAttribute('opacity'); hideTip(); });
    });
  });
}

function dumbbell(host, { title, note, rows, a, b, xfmt = v => pct(v), max = 1, labelW = 190 }) {
  const rowH = 38;
  const f = frame(host, { title, note, h: rows.length * rowH + 42, legend: [[a.name, a.color, 1], [b.name, b.color, 1]], m: { t: 8, r: 26, b: 28, l: labelW } });
  const X = lin(0, max, 0, f.iw), g = el('g', { class: 'grid' }, f.g);
  for (let i = 0; i <= 4; i++) { const v = max * i / 4; el('line', { x1: X(v), x2: X(v), y1: 0, y2: f.ih }, g); text(f.g, X(v), f.ih + 18, xfmt(v), { 'text-anchor': 'middle' }); }
  rows.forEach((r, i) => {
    const y = i * rowH + rowH / 2, va = a.values[i], vb = b.values[i];
    text(f.g, -10, y + 4, r, { 'text-anchor': 'end', class: 'lab' });
    el('line', { x1: X(Math.min(va, vb)), x2: X(Math.max(va, vb)), y1: y, y2: y, stroke: '#c5d1dc', 'stroke-width': 3 }, f.g);
    el('circle', { cx: X(vb), cy: y, r: 7, fill: b.color, stroke: '#fff', 'stroke-width': 2 }, f.g);
    el('circle', { cx: X(va), cy: y, r: 7, fill: a.color, stroke: '#fff', 'stroke-width': 2 }, f.g);
    const hit = el('rect', { x: -labelW, y: y - rowH / 2, width: f.iw + labelW, height: rowH, fill: 'transparent' }, f.g);
    hit.addEventListener('mousemove', ev => showTip(`<b>${r}</b><br><span style="color:${a.color}">●</span> ${a.name}: <b>${xfmt(va)}</b><br><span style="color:${b.color}">●</span> ${b.name}: <b>${xfmt(vb)}</b>`, ev));
    hit.addEventListener('mouseleave', hideTip);
  });
}

function heatmap(host, M, { title, note, color }) {
  const f = frame(host, { title, note, h: 270, m: { t: 6, r: 8, b: 30, l: 42 } });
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

function bandChart(host, { title, note, series, xlab, xfmt = v => v + ' °C', ymin = .8, ymax = 1.2, h = 380, ref = 1, refLabel }) {
  const f = frame(host, { title, note, h, legend: series.length > 1 ? series.map(s => [s.name, s.color]) : null });
  const xs = series.flatMap(s => s.x), x0 = Math.min(...xs), x1 = Math.max(...xs);
  const X = lin(x0, x1, 0, f.iw), Y = lin(ymin, ymax, f.ih, 0);
  yAxis(f, Y, ymax, v => v.toFixed(2), 4, ymin);
  for (let t = Math.ceil(x0 / 2) * 2; t <= x1; t += 2) text(f.g, X(t), f.ih + 18, t, { 'text-anchor': 'middle' });
  text(f.g, f.iw, f.ih + 34, xlab, { 'text-anchor': 'end' });
  el('line', { x1: 0, x2: f.iw, y1: Y(ref), y2: Y(ref), stroke: C.muted, 'stroke-dasharray': '4 4' }, f.g);
  if (refLabel) text(f.g, 6, Y(ref) - 6, refLabel, { style: 'font-size:12px' });
  const cl = v => Math.max(ymin, Math.min(ymax, v));
  series.forEach(s => {
    const up = s.x.map((t, i) => `${X(t)},${Y(cl(s.up[i]))}`), lo = s.x.map((t, i) => `${X(t)},${Y(cl(s.lo[i]))}`).reverse();
    el('polygon', { points: up.concat(lo).join(' '), fill: s.color, 'fill-opacity': .13 }, f.g);
    el('path', { d: s.x.map((t, i) => (i ? 'L' : 'M') + X(t) + ',' + Y(cl(s.y[i]))).join(''), fill: 'none', stroke: s.color, 'stroke-width': 2.6, 'stroke-dasharray': s.dash || '' }, f.g);
  });
  const cross = el('line', { y1: 0, y2: f.ih, stroke: '#9aabba', 'stroke-dasharray': '3 3', opacity: 0 }, f.g);
  const hit = el('rect', { width: f.iw, height: f.ih, fill: 'transparent' }, f.g);
  hit.addEventListener('mousemove', ev => {
    const p = svgPoint(f, ev), t = x0 + p.x / f.iw * (x1 - x0);
    cross.setAttribute('x1', p.x); cross.setAttribute('x2', p.x); cross.setAttribute('opacity', 1);
    showTip(`<b>${xfmt(t.toFixed(1))}</b><br>` + series.map(s => {
      let i = 0, bd = 1e9; s.x.forEach((v, k) => { if (Math.abs(v - t) < bd) { bd = Math.abs(v - t); i = k; } });
      return bd > 1 ? '' : `<span style="color:${s.color}">●</span> ${s.name}: <b>${s.y[i].toFixed(3)}</b> (${s.lo[i].toFixed(2)}–${s.up[i].toFixed(2)})`;
    }).filter(Boolean).join('<br>'), ev);
  });
  hit.addEventListener('mouseleave', () => { cross.setAttribute('opacity', 0); hideTip(); });
}

function forest(host, { title, note, rows, groups, xfmt = v => fmt(v), unit = '', xlim, labelW = 200 }) {
  const rowH = 19 * groups.length + 14;
  const f = frame(host, { title, note, h: rows.length * rowH + 48, legend: groups.map(g => [g.name, g.color, 1]), m: { t: 8, r: 24, b: 34, l: labelW } });
  const vals = rows.flatMap((r, i) => groups.flatMap(g => { const v = g.values[i]; return v ? [v[0] - 1.96 * v[1], v[0] + 1.96 * v[1]] : []; }));
  const lo = xlim ? xlim[0] : Math.min(0, ...vals), hi = xlim ? xlim[1] : Math.max(0, ...vals), pad = (hi - lo) * .05;
  const cx = v => Math.max(lo - pad, Math.min(hi + pad, v)), X = lin(lo - pad, hi + pad, 0, f.iw);
  const g0 = el('g', { class: 'grid' }, f.g), step = niceMax((hi - lo) / 5);
  for (let v = Math.ceil((lo - pad) / step) * step; v <= hi + pad; v += step) { el('line', { x1: X(v), x2: X(v), y1: 0, y2: f.ih }, g0); text(f.g, X(v), f.ih + 18, xfmt(v), { 'text-anchor': 'middle' }); }
  el('line', { x1: X(0), x2: X(0), y1: 0, y2: f.ih, stroke: C.muted }, f.g);
  text(f.g, f.iw, f.ih + 32, unit, { 'text-anchor': 'end' });
  rows.forEach((r, i) => {
    const y0 = i * rowH + 8;
    text(f.g, -12, y0 + (groups.length * 19) / 2 + 4, r, { 'text-anchor': 'end', class: 'lab' });
    groups.forEach((g, k) => {
      const v = g.values[i]; if (!v) return;
      const y = y0 + k * 19 + 8;
      el('line', { x1: X(cx(v[0] - 1.96 * v[1])), x2: X(cx(v[0] + 1.96 * v[1])), y1: y, y2: y, stroke: g.color, 'stroke-width': 2.2 }, f.g);
      if (cx(v[0]) !== v[0]) el('path', { d: `M${X(cx(v[0]))},${y} l${v[0] < 0 ? 10 : -10},-6 v12z`, fill: g.color }, f.g);
      else el('circle', { cx: X(v[0]), cy: y, r: 6, fill: g.color, stroke: '#fff', 'stroke-width': 2 }, f.g);
      const hit = el('rect', { x: -labelW, y: y - 9.5, width: f.iw + labelW, height: 19, fill: 'transparent' }, f.g);
      hit.addEventListener('mousemove', ev => showTip(`<b>${r}</b><br>${g.name}: <b>${xfmt(v[0])} ${unit}</b><br>95% CI ${xfmt(v[0] - 1.96 * v[1])} to ${xfmt(v[0] + 1.96 * v[1])}`, ev));
      hit.addEventListener('mouseleave', hideTip);
    });
  });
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
const KW = new Set('def return if else elif for in while import from as not and or is None True False lambda with try except break continue class pass'.split(' '));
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
    else if (fn) out += KW.has(fn) ? `<span class="tok-k">${fn}</span>` : `<span class="tok-f">${fn}</span>`;
    else if (word && KW.has(word)) out += `<span class="tok-k">${word}</span>`;
    else out += esc(t);
  }
  return out + esc(src.slice(last));
}
$$('code[data-src]').forEach(c => { const s = document.getElementById(c.dataset.src); if (s) c.innerHTML = highlight(s.textContent.replace(/^\n/, '').replace(/\s+$/, '')); });

/* ---------------------------------------------------------------- scenes, navigation, presenting */
const scenes = $$('.scene');
const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } }), { threshold: .12 });
$$('.rv').forEach(n => io.observe(n));
function current() { let k = 0; scenes.forEach((s, i) => { if (s.getBoundingClientRect().top < innerHeight * .45) k = i; }); return k; }
function onScroll() {
  document.body.classList.toggle('at-hero', scrollY < innerHeight * .6);
  $('#progress').style.width = (scrollY / (document.documentElement.scrollHeight - innerHeight) * 100).toFixed(1) + '%';
  const k = current(), s = scenes[k];
  $('#where').innerHTML = `<b>${s.dataset.part || ''}</b> ${s.dataset.title || ''}`;
  $('#count').textContent = `${k} / ${scenes.length - 1}`;
  $$('#toc a').forEach(a => a.classList.toggle('cur', a.dataset.k == k));
}
addEventListener('scroll', onScroll, { passive: true });
const go = k => { k = Math.max(0, Math.min(scenes.length - 1, k)); scenes[k].scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' }); };
// table of contents
(() => {
  const parts = {};
  scenes.forEach((s, i) => { if (!i) return; const p = s.dataset.part || ''; (parts[p] = parts[p] || []).push([i, s.dataset.title]); });
  $('#toc .tpanel').innerHTML = Object.entries(parts).map(([p, l]) => `<div><h4>${p}</h4>${l.map(([i, t]) => `<a href="#" data-k="${i}">${t}</a>`).join('')}</div>`).join('');
  $$('#toc a').forEach(a => a.onclick = e => { e.preventDefault(); $('#toc').classList.remove('open'); go(+a.dataset.k); });
  $('#toc').onclick = e => { if (e.target.id === 'toc') $('#toc').classList.remove('open'); };
  $('#btn-toc').onclick = () => $('#toc').classList.toggle('open');
})();
$('#btn-prev').onclick = () => go(current() - 1);
$('#btn-next').onclick = () => go(current() + 1);
let t0 = 0, timer;
$('#btn-present').onclick = e => {
  const on = e.currentTarget.getAttribute('aria-pressed') !== 'true';
  e.currentTarget.setAttribute('aria-pressed', String(on));
  document.documentElement.classList.toggle('snap', on);
  $('#timer').hidden = !on; clearInterval(timer);
  if (on) { t0 = Date.now(); timer = setInterval(() => { const s = Math.floor((Date.now() - t0) / 1000); $('#timer').textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; $('#timer').style.color = s > 600 ? C.heat : ''; }, 500); }
};
addEventListener('keydown', e => {
  if (/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
  if (e.key === 'Escape') $('#toc').classList.remove('open');
  const fwd = ['ArrowRight', 'PageDown'].includes(e.key) || (e.key === ' ' && !e.shiftKey);
  const back = ['ArrowLeft', 'PageUp'].includes(e.key) || (e.key === ' ' && e.shiftKey);
  if (!fwd && !back) return;
  e.preventDefault();
  const k = current(), top = scenes[k].getBoundingClientRect().top;
  go(fwd ? k + 1 : (top < -40 ? k : k - 1));
});
onScroll();

/* counters */
function countUp(n) {
  const target = +n.dataset.count, suf = n.dataset.suffix || '', t1 = performance.now(), dur = reduced ? 0 : 1600;
  const step = now => { const p = Math.min(1, (now - t1) / (dur || 1)), v = target * (1 - (1 - p) ** 3); n.textContent = Math.round(v).toLocaleString('en-US') + suf; if (p < 1) requestAnimationFrame(step); };
  requestAnimationFrame(step);
}
$$('[data-count]').forEach(countUp);

/* image steppers (network growth, shadow sweep) */
function stepper({ img, range, out, play, frames, label, onShow, interval = 1000 }) {
  let tm;
  const show = i => { range.value = i; out.textContent = label(i); img.src = frames[i]; onShow && onShow(i); };
  range.max = frames.length - 1; range.oninput = () => show(+range.value);
  play.onclick = () => {
    if (tm) { clearInterval(tm); tm = null; play.textContent = '▶ Play'; return; }
    let i = +range.value >= frames.length - 1 ? 0 : +range.value; show(i); play.textContent = '❚❚ Pause';
    tm = setInterval(() => { i++; if (i >= frames.length) { clearInterval(tm); tm = null; play.textContent = '▶ Play'; return; } show(i); }, interval);
  };
  frames.forEach(f => { const p = new Image(); p.src = f; });
  return show;
}
const netYears = [2016, 2019, 2022, 2025];
stepper({ img: $('#net-img'), range: $('#net-range'), out: $('#net-year'), play: $('#net-play'), frames: netYears.map(y => `../thesis-proposal/assets/network-${y}.webp`), label: i => netYears[i] })(3);

/* ---------------------------------------------------------------- Leaflet helpers */
const tiles = () => L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap contributors', maxZoom: 19, className: 'muted-tiles' });
const pairs = a => { const o = []; for (let i = 0; i < a.length; i += 2) o.push([a[i], a[i + 1]]); return o; };
function whenVisible(node, fn) {
  if (!node) return;
  let done = false; const run = () => { if (!done) { done = true; fn(); } };
  new IntersectionObserver((es, o) => { if (es.some(e => e.isIntersecting)) { o.disconnect(); run(); } }, { rootMargin: '400px' }).observe(node);
  setTimeout(run, 4000);
}
const kp = (b, s) => `<div><b>${b}</b><span>${s}</span></div>`;

/* ================================================================ data-driven sections */
load('site').then(S => {
  const dates = S.weekly.date.map(d => new Date(d));
  lineChart($('#ch-weekly'), {
    title: 'Indego trips per day, weekly average', note: 'All bike types; e-bikes shown from mid-2018.', h: 340,
    x: dates, xfmt: d => 'Week of ' + d.toISOString().slice(0, 10), xticks: [2016, 2018, 2020, 2022, 2024, 2026].map(y => [new Date(`${y}-01-01`), String(y)]),
    series: [{ name: 'All trips', color: C.indego, values: S.weekly.total }, { name: 'E-bike trips', color: C.alt, values: S.weekly.electric.map((v, i) => dates[i] < new Date('2018-06-01') ? null : v) }],
  });
  const sc = S.scale;
  barChart($('#ch-scale'), {
    title: 'Trips per directed station pair, per year', note: '2026 covers January–September only.', h: 300,
    labels: sc.year.map(y => "'" + String(y).slice(2)), values: sc.trips_per_od, color: C.indego,
    tipf: i => `<b>${sc.year[i]}</b><br>${fmt(sc.trips[i])} trips<br>${fmt(sc.physical_sites[i])} station sites<br>${fmt(sc.directed_od_physical[i])} directed pairs used<br><b>${fmt(sc.trips_per_od[i], 1)}</b> trips per pair`,
  });

  const fn = $('#funnel'), top = S.funnel[0][1];
  fn.innerHTML = S.funnel.map(([l, v]) => `<div class="f"><div class="barf"><i data-w="${(v / top * 100).toFixed(1)}"></i><span>${l}</span></div><b>${fmt(v)}</b></div>`).join('');
  whenVisible(fn, () => $$('i', fn).forEach((b, k) => setTimeout(() => b.style.width = b.dataset.w + '%', k * 180)));

  const api = S.sample_api, view = $('#api-view');
  const tableHTML = (cols, rows) => `<table class="tbl"><thead><tr>${cols.map(c => `<th>${c}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(v => `<td>${v ?? ''}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  const showApi = k => { view.innerHTML = k === 'meta' ? `<pre style="margin:0;font:13.5px/1.55 var(--mono);white-space:pre-wrap">${JSON.stringify(api.meta, null, 2).replace(/</g, '&lt;')}</pre>` : tableHTML(api[k].cols, api[k].rows); };
  $$('#api-tabs button').forEach(b => b.onclick = () => { $$('#api-tabs button').forEach(x => x.setAttribute('aria-pressed', String(x === b))); showApi(b.dataset.k); });
  showApi('meta');

  const hwI = $('#ch-hw-indego'), hwR = $('#ch-hw-rwgps');
  heatmap(hwI, S.hw_indego, { title: 'Indego departures, summer 2026', note: 'Share of departures by weekday and hour.', color: C.indego });
  heatmap(hwR, S.hw_rwgps, { title: 'Ride with GPS departures, summer 2026', note: 'Same scale of shares.', color: C.rwgps });
  const inc = S.income;
  hbars($('#ch-income'), {
    title: 'Where riding happens, by tract income quartile', rows: ['Q1 (lowest)', 'Q2', 'Q3', 'Q4 (highest)'], labelW: 110, max: .8, xfmt: v => pct(v),
    series: [{ name: 'Population', color: C.grey, values: inc.population }, { name: 'Indego starts + ends', color: C.indego, values: inc.indego_starts_plus_ends }, { name: 'RWGPS riding time', color: C.rwgps, values: inc.rwgps_ride_s }],
  });

  const fk = S.fac_km, facName = { protected: 'Protected', buffered: 'Buffered', conventional: 'Painted lane', shared: 'Shared / sharrow', trail: 'Off-street trail', bike_path: 'Bike-permitted path' };
  hbars($('#ch-fac'), { title: 'Standard facility layer, km of network edges', note: `${fmt(fk.reduce((s, r) => s + r[1], 0))} km with a facility (city layer, OSM, or both).`, rows: fk.map(r => facName[r[0]] || r[0]), series: [{ name: 'km', color: C.rwgps, values: fk.map(r => r[1]) }], labelW: 150 });

  const mm = S.mm;
  set('#mm-sigma', mm.params.sigma); set('#mm-beta', mm.params.beta); set('#wrongfac', mm.fac_wrong_trips_pct + '%');
  set('#mm-kpis', kp(fmt(mm.inputs.trips), 'summer-2026 rides matched') + kp(mm.qa[2] + '%', 'points matched to an edge') + kp(mm.qa[3] + ' m', 'mean GPS offset') + kp(fmt(mm.vcount), 'virtual links left (network gaps)'));
  const sp = S.sp;
  set('#sp-kpis', kp(fmt(sp.n), 'station-to-station sub-paths, summer 2026') + kp(fmt(sp.users), 'riders contributing') + kp(sp.det_med.toFixed(3), 'median length vs legal shortest path'));

  const c26 = S.coverage_2026.filter(r => r[0] !== 'all' && r[0] !== '10+ km'), cp = S.coverage_pooled, norm = s => s.replace('–', '-').replace(' km', '').trim();
  const pooledBy = Object.fromEntries(cp.band.map((b, i) => [norm(b), cp.trips_users_ge3[i]]));
  hbars($('#ch-cov'), {
    title: 'Indego trips on an OD with ≥ 3 RWGPS riders', note: 'By straight-line distance; trips under 0.5 km have no sub-paths by design.', rows: c26.map(r => r[0]), labelW: 80, max: 1, xfmt: v => pct(v),
    series: [{ name: 'Summer 2026 tracks only', color: C.grey, values: c26.map(r => r[4] / 100) }, { name: 'All years pooled, 2016–2026', color: C.rwgps, values: c26.map(r => pooledBy[norm(r[0])] ?? 0) }],
  });
  const cy = S.coverage_year;
  lineChart($('#ch-covyear'), {
    title: 'Coverage of each Indego year (≥ 3 riders on the OD)', h: 320, x: cy.year, xfmt: v => String(v), ymax: 1, yfmt: v => pct(v), xticks: [2016, 2018, 2020, 2022, 2024, 2026].map(y => [y, String(y)]),
    series: [{ name: 'RWGPS from any year', color: C.rwgps, values: cy.trips_users_ge3, marks: true }, { name: 'RWGPS from the same year only', color: C.alt, values: cy.trips_same_year_ge3, marks: true }],
  });

  const rf = S.rfac, rfHost = $('#ch-rfac');
  const drawRf = k => { const r = rf[k]; dumbbell(rfHost, { title: `Route attributes on covered ODs · ${r[0] === '全部' ? 'all distances' : r[0]}`, note: `${fmt(r[1])} ODs, weighted by ${fmt(r[2])} Indego trips. Median length ratio ${r[9]}.`, rows: ['Bike facility share', 'Low-stress share', 'Arterial without facility'], a: { name: 'Observed routes', color: C.rwgps, values: [r[3], r[5], r[7]] }, b: { name: 'Shortest legal path', color: C.alt, values: [r[4], r[6], r[8]] } }); };
  seg(rfHost, rf.map(r => r[0] === '全部' ? 'All' : r[0]), drawRf, rf.length - 1); drawRf(rf.length - 1);
  const T1 = S.transfer.T1 || [], splitName = { S_purpose: 'Loop vs point-to-point', S_speed: 'Slow (≤ 18 km/h) vs fast', S_activity: 'Commute vs road/gravel', S_group: 'Group vs solo ride', S_indego_like: 'Indego-like vs other' };
  dumbbell($('#ch-transfer'), { title: 'Do different RWGPS riders choose different routes?', note: 'Edge-use similarity between two rider groups on the same OD, vs a random split of the same riders.', rows: T1.map(t => splitName[t.split] || t.split), labelW: 210, max: 1, xfmt: v => v.toFixed(2), a: { name: 'Between groups', color: C.rwgps, values: T1.map(t => t.sim_median) }, b: { name: 'Random split', color: C.grey, values: T1.map(t => t.sim_perm_median) } });
});

/* map matching examples */
whenVisible($('#mm-map'), () => load('matching').then(M => {
  const map = L.map('mm-map', { scrollWheelZoom: false }).setView([39.95, -75.17], 13); tiles().addTo(map);
  const layer = L.layerGroup().addTo(map), pick = $('#mm-pick');
  const nice = { random: 'random sample', 'largest edge/GPS length ratio': 'longest vs GPS', 'most unresolved jumps': 'most gaps' };
  pick.innerHTML = M.trips.map((t, i) => `<option value="${i}">Track ${i + 1} · ${nice[t.label] || t.label}</option>`).join('');
  const draw = i => {
    layer.clearLayers(); const t = M.trips[i], g = pairs(t.gps);
    g.forEach(p => L.circleMarker(p, { radius: 2.4, color: '#8796a5', weight: 0, fillOpacity: .85 }).addTo(layer));
    t.e.forEach((e, k) => { const c = M.edges[e]; if (c) L.polyline(pairs(c), { color: t.w[k] ? '#c2187a' : t.f[k] ? C.heat : C.ink, weight: 4, opacity: .85 }).addTo(layer); });
    map.fitBounds(L.latLngBounds(g), { padding: [20, 20] });
    set('#mm-stat', `Matched / GPS length ${t.ratio} · mean offset ${t.off} m · unresolved jumps ${t.jumps} · ${t.e.length} edge traversals.`);
  };
  pick.onchange = () => draw(+pick.value); draw(0);
}));

/* observed route explorer */
whenVisible($('#rx-map'), () => load('routes').then(R => {
  const map = L.map('rx-map', { scrollWheelZoom: false }).setView([39.955, -75.17], 14); tiles().addTo(map);
  const layer = L.layerGroup().addTo(map), pick = $('#rx-pick');
  const ods = R.ods.map((o, i) => ({ ...o, i })).sort((a, b) => b.indego - a.indego);
  const def = ods.find(o => o.o === '3475' && o.d === '3051') || ods[0];
  pick.innerHTML = ods.map(o => `<option value="${o.i}" ${o === def ? 'selected' : ''}>${o.on} → ${o.dn} (${fmt(o.indego)} trips)</option>`).join('');
  const geom = ids => ids.filter(e => R.edges[e]).map(e => pairs(R.edges[e]));
  let sel = 0;
  const draw = idx => {
    const o = R.ods[idx]; layer.clearLayers(); const all = [];
    all.push(L.polyline(geom(o.sp.e), { color: C.alt, weight: 4, dashArray: '7 7', opacity: .95 }).addTo(layer));
    const cls = o.cl.slice(0, 6);
    cls.forEach((c, k) => { const pl = L.polyline(geom(c.e), { color: C.rwgps, weight: 3 + 9 * c.share, opacity: k === sel ? .95 : .35 }).addTo(layer); pl.on('click', () => { sel = k; draw(idx); }); pl.bindTooltip(`Corridor ${k + 1}: ${pct(c.share)} of riders`, { sticky: true }); all.push(pl); });
    [o.o, o.d].forEach((s, k) => { const p = R.stations[s]; if (p) L.circleMarker([p[0], p[1]], { radius: 7, color: '#fff', weight: 2, fillColor: C.indego, fillOpacity: 1 }).bindTooltip((k ? 'D · ' : 'O · ') + p[2]).addTo(layer); });
    map.fitBounds(L.featureGroup(all).getBounds(), { padding: [30, 30] });
    set('#rx-head', `<b>${o.on} → ${o.dn}</b>${fmt(o.indego)} Indego trips (summer 2026) · ${fmt(o.users)} RWGPS riders · ${fmt(o.sl)} m straight line`);
    set('#rx-routes', cls.map((c, k) => `<button type="button" data-k="${k}" aria-pressed="${k === sel}"><i style="background:${C.rwgps}"></i>Corridor ${k + 1} · ${fmt(c.len)} m<span class="s">${pct(c.share)} riders</span></button>`).join('') + `<button type="button" disabled aria-pressed="true"><i style="background:${C.alt}"></i>Shortest legal path · ${fmt(o.sp.len)} m<span class="s">reference</span></button>`);
    $$('#rx-routes button[data-k]').forEach(b => b.onclick = () => { sel = +b.dataset.k; draw(idx); });
    const c = cls[sel] || cls[0], s = o.sp;
    const rows = [['Bike facility', c.fac, s.fac], ['Low-stress', c.low, s.low], ['Arterial, no facility', c.art, s.art], ['Tree canopy', c.can, s.can]];
    set('#rx-bars', `<div class="small">Corridor ${sel + 1} <span style="color:${C.rwgps}">■</span> vs shortest <span style="color:${C.alt}">■</span></div>` + rows.map(([n, a, b]) => `<div class="row"><span>${n}</span><div class="t"><i style="width:${a * 100}%;background:${C.rwgps}"></i></div><span class="v">${pct(a)}</span></div><div class="row"><span></span><div class="t"><i style="width:${b * 100}%;background:${C.alt}"></i></div><span class="v">${pct(b)}</span></div>`).join(''));
  };
  pick.onchange = () => { sel = 0; draw(+pick.value); };
  draw(def.i);
}));

/* ================================================================ thermal + analyses */
const CAN = [[5, '#e3efd9'], [15, '#b4d69c'], [30, '#79b764'], [50, '#3f8e3c'], [101, '#1d5c27']];
const canColor = v => CAN.find(([t]) => v < t)[1];
const SHB = [[10, '#f4dcc0'], [25, '#e6b98a'], [45, '#9db7cf'], [70, '#5b84ad'], [101, '#25486e']];
const shColor = v => SHB.find(([t]) => v < t)[1];

/* shadow sweep (images rendered by thermal_shadow.py) */
const shHours = [7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19];
load('pilots').then(P => {
  const sun = Object.fromEntries((P.sun || []).filter(r => r.month === 7).map(r => [r.hour, r]));
  stepper({
    img: $('#sh-img'), range: $('#sh-range'), out: $('#sh-time'), play: $('#sh-play'), interval: 900,
    frames: shHours.map(h => `assets/shadow/jul15_${String(h).padStart(2, '0')}.webp`), label: i => `${shHours[i]}:30`,
    onShow: i => { const s = sun[shHours[i]]; set('#sh-sun', s ? `July 15, ${shHours[i]}:30 · sun ${Math.round(s.elevation)}° high, from ${Math.round(s.azimuth)}°` : ''); },
  })(8);

  /* ---- canopy + shade KPIs and charts */
  const r3 = P.rq3;
  set('#can-kpis', kp(pct(P.can_network), 'canopy within 10 m, whole network (length-weighted)') + kp(pct(P.can_trip), 'canopy along Indego trips (trip-km-weighted)'));
  const cc = P.can_class;
  hbars($('#ch-canclass'), { title: 'Canopy within 10 m, by street type', rows: cc.g, series: [{ name: 'canopy', color: '#3f8e3c', values: cc.canopy }], xfmt: v => pct(v), max: .6, labelW: 160 });
  const hp = r3.hour_profile;
  barChart($('#ch-shadehour'), {
    title: 'Share of Indego trip-km in shade, by departure hour', note: 'Summer 2026 trips on their assigned routes; building shadow or tree canopy.', h: 300,
    labels: hp.hour.map(h => h + 'h'), values: hp.shaded, color: '#5b84ad', yfmt: v => pct(v),
    tipf: i => `<b>${hp.hour[i]}:00–${hp.hour[i]}:59</b><br>${pct(hp.shaded[i], 1)} of trip-km in shade<br>${fmt(hp.trip_km[i])} trip-km`,
  });

  /* ---- RQ1 */
  const r1 = P.rq1, s1 = r1.summary, S2 = s1.specs.S2;
  set('#rq1-kpis', kp(S2.peak_t.toFixed(1) + ' °C', `demand peak (+${pct(S2.peak_irr - 1)} vs 24 °C)`) + kp('−' + pct(1 - S2.irr_35_vs_peak[0]), `at 35 °C vs the peak (95% CI ${pct(1 - S2.irr_35_vs_peak[2])}–${pct(1 - S2.irr_35_vs_peak[1])})`) + kp('−' + pct(1 - s1.rain_now.light), 'in an hour with light rain'));
  set('#rq1-n', fmt(s1.hours));
  const specName = { S1: 'S1 · month + year, daily rain', S2: 'S2 · hourly weather, week × year', S3: 'S3 · day fixed effects' }, specCol = { S1: C.grey, S2: C.heat, S3: C.indego };
  const host1 = $('#ch-rq1'), per = r1.period, pc = { morning: C.indego, midday: C.heat, evening: C.alt };
  const draw1 = k => {
    if (k === 0) bandChart(host1, { title: 'Hourly demand vs temperature, three specifications', note: 'Incidence-rate ratio vs 24 °C; 95% CI shaded. Same hour of day and day type in every curve.', xlab: 'hourly air temperature at KPHL', ymin: .75, ymax: 1.25, refLabel: '24 °C reference', series: ['S1', 'S2', 'S3'].map(s => ({ name: specName[s], color: specCol[s], x: r1.curves[s].t, y: r1.curves[s].irr, lo: r1.curves[s].lo, up: r1.curves[s].up, dash: s === 'S1' ? '6 5' : '' })) });
    if (k === 1) bandChart(host1, { title: 'S2 by time of day', note: 'Separate spline per period, drawn over the temperatures each period actually sees.', xlab: 'hourly air temperature at KPHL', ymin: .75, ymax: 1.25, series: ['morning', 'midday', 'evening'].map(p => ({ name: { morning: 'Morning 6–9', midday: 'Midday 10–15', evening: 'Evening 16–19' }[p], color: pc[p], x: per[p].t, y: per[p].irr, lo: per[p].lo, up: per[p].up })) });
    if (k === 2) bandChart(host1, { title: 'S2 with heat index instead of air temperature', note: 'Heat index combines temperature and humidity (NWS formula).', xlab: 'hourly heat index', ymin: .75, ymax: 1.25, series: [{ name: 'Heat index', color: C.heat, x: r1.hi.hi, y: r1.hi.irr, lo: r1.hi.lo, up: r1.hi.up }] });
  };
  seg(host1, ['Specifications', 'By time of day', 'Heat index'], draw1); draw1(0);

  /* ---- RQ2 */
  const r2 = P.rq2, s2 = r2.summary, D = s2.designs;
  set('#rq2-sample', kp(fmt(s2.sample.ods), 'station pairs (every OD with ≥ 3 solo riders)') + kp(fmt(D.main.obs), 'rider choices in the main set') + kp(fmt(s2.sample.riders), 'riders') + kp(D.main.alts_mean.toFixed(1), 'alternatives per choice'));
  set('#rq2-hotshare', pct(s2.sample.hot_share));
  const gc = s2.generator_coverage || {};
  set('#rq2-cover', pct(gc.any_generated)); set('#rq2-cover-sp', pct(gc.shortest));
  const dn = { main: ['Main: observed + generated', C.rwgps], standard: ['Standard: own route + generated', C.alt], observed: ['Observed corridors only', C.grey] };
  const coef = (d, m, t) => r2.coef.find(c => c.design === d && c.model === m && c.term === t);
  const terms = [['M1', 'len_km', 'Length (per km)', 1], ['M1', 'fac_share', 'Bike facility', .1], ['M1', 'art_nofac_share', 'Arterial, no facility', .1],
    ['M5', 'canopy', 'Tree canopy', .1], ['M5', 'bshadow_t', 'Building shadow at departure', .1], ['M5', 'canopy_hot', 'Canopy × hot hour', .1], ['M5', 'bshadow_t_hot', 'Building shadow × hot hour', .1]];
  forest($('#ch-rq2'), {
    title: 'Change in route utility for +10 percentage points (length: per km)', note: 'Coefficient × 0.1 (length × 1), 95% CI with rider-clustered SEs. Facility, arterial and length from M1; shade terms from M5 (daytime choices). Positive = more attractive.',
    rows: terms.map(t => t[2]), unit: 'utility', xfmt: v => v.toFixed(1), labelW: 220,
    groups: Object.entries(dn).map(([k, [n, c]]) => ({ name: n, color: c, values: terms.map(([m, t, , sc]) => { const x = coef(k, m, t); return x ? [x.coef * sc, x.se * sc] : null; }) })),
  });
  const fz = c => c ? `${c.coef.toFixed(2)} (SE ${c.se.toFixed(2)})` : '–';
  const cvo = s2.chosen_vs_other;
  set('#rq2-cvo', [['Length (km)', 'len_km', v => v.toFixed(2)], ['Bike facility', 'fac_share', pct], ['Arterial, no facility', 'art_nofac_share', pct], ['Tree canopy', 'canopy', pct], ['Building shadow at departure', 'bshadow_t', pct], ['Total shade at departure', 'shade_t', pct]].map(([n, k, f]) => `<tr><td>${n}</td><td class="n">${f(cvo[k][0])}</td><td class="n">${f(cvo[k][1])}</td></tr>`).join(''));
  const wm = D.main.fits.M1.wtp_m_per_10pp.fac_share, wo = D.observed.fits.M1.wtp_m_per_10pp.fac_share;
  set('#rq2-wtp', `${Math.round(wo[0])}–${Math.round(wm[0])} m`);

  /* ---- RQ3 */
  const A = r3.A, B = r3.B;
  set('#rq3-kpis', kp(pct(r3.shaded_hot), 'of trip-km in shade on hot daytime hours today')
    + kp(`+${((A.shaded_hot_after - r3.shaded_hot) * 100).toFixed(1)} pp`, `if street trees shade the top ${A.km} km (to ${pct(A.target)} canopy)`)
    + kp(pct(A.share_trips_touching), 'of trips pass at least one of those edges')
    + kp(pct(B.share_daytrips_shadier), `of daytime trips have a shadier path ≤ 15% longer (+${Math.round(B.shade_gain_median * 100)} pp shade at 15:30)`));
  set('#rq3-obs', pct(r3.share_observed_routes));
  set('#rq3-streets-a', A.top_streets.slice(0, 6).map(s => s.street).join(' · '));
  set('#rq3-streets-b', B.top_streets.slice(0, 6).map(s => s.street).join(' · '));
  set('#rq3-fac', `${pct(B.fac_cool_mean)} vs ${pct(B.fac_main_mean)}`);

  return load('layers').then(Ly => layers(P, Ly));
});

function layers(P, Ly) {
  const cols = Object.fromEntries(Ly.cols.map((c, i) => [c, i]));
  const rows = Ly.rows.map(r => ({ id: r[cols.edge_id], can: r[cols.canopy], km: r[cols.trip_km], hot: r[cols.sun_hot], sh: r[cols.shade1530], shade: r[cols.picked], link: r[cols.link] }));
  const geo = id => pairs(Ly.edges[id]);
  const renderer = () => L.canvas({ padding: .3 });

  whenVisible($('#can-map'), () => {
    const map = L.map('can-map', { scrollWheelZoom: false, preferCanvas: true }).setView([39.953, -75.172], 14); tiles().addTo(map);
    const r = renderer(), layer = L.layerGroup().addTo(map);
    const draw = k => {
      layer.clearLayers();
      rows.forEach(e => { const v = k ? e.sh : e.can; if (v == null) return; L.polyline(geo(e.id), { renderer: r, color: k ? shColor(v) : canColor(v), weight: v >= 30 ? 3.2 : 2.2, opacity: .95 }).addTo(layer); });
      const bins = k ? SHB : CAN;
      set('#can-key', bins.map(([t, c], i) => `<span><i style="background:${c};height:7px"></i>${i ? bins[i - 1][0] : 0}–${t > 100 ? 100 : t}%</span>`).join('') + `<span class="small">${k ? 'shade (building shadow or canopy), July 15 at 15:30' : 'tree canopy within 10 m'}</span>`);
    };
    $$('#can-tabs button').forEach((b, k) => b.onclick = () => { $$('#can-tabs button').forEach(x => x.setAttribute('aria-pressed', String(x === b))); draw(k); });
    draw(0);
  });

  whenVisible($('#rq3-map'), () => {
    const map = L.map('rq3-map', { scrollWheelZoom: false, preferCanvas: true }).setView([39.95, -75.168], 14); tiles().addTo(map);
    const r = renderer(), layer = L.layerGroup().addTo(map);
    const loaded = rows.filter(e => e.hot > 0).map(e => e.hot).sort((a, b) => a - b);
    const q = p => loaded[Math.floor(p * (loaded.length - 1))], qs = [q(.5), q(.8), q(.95)];
    const ramp = ['#f4dcc0', '#e6a96a', '#c8620a', '#7a3505'], lc = v => ramp[qs.filter(t => v > t).length];
    const draw = k => {
      layer.clearLayers();
      rows.forEach(e => {
        if (k === 'load') { if (e.hot > 0) L.polyline(geo(e.id), { renderer: r, color: lc(e.hot), weight: 1.5 + qs.filter(t => e.hot > t).length, opacity: .9 }).addTo(layer); }
        else if (k === 'shade') { if (e.km > 0 || e.shade) L.polyline(geo(e.id), { renderer: r, color: e.shade ? '#1d5c27' : '#cdd5dc', weight: e.shade ? 5.5 : 1.5, opacity: e.shade ? 1 : .7 }).addTo(layer); }
        else if (e.km > 0 || e.link) L.polyline(geo(e.id), { renderer: r, color: e.link ? C.alt : '#cdd5dc', weight: e.link ? 4.5 : 1.5, opacity: e.link ? 1 : .7 }).addTo(layer);
      });
      set('#rq3-key', k === 'load' ? ramp.map((c, i) => `<span><i style="background:${c};height:7px"></i>${['≤ median', 'to p80', 'to p95', 'top 5%'][i]}</span>`).join('') + '<span class="small">sun-exposed trip-km on hot daytime hours, summer 2026</span>'
        : k === 'shade' ? `<span><i style="background:#1d5c27;height:7px"></i>top ${P.rq3.A.km} km to shade</span><span class="small">${P.rq3.A.top_streets.slice(0, 5).map(s => s.street).join(', ')}</span>`
          : `<span><i style="background:${C.alt};height:7px"></i>streets on shadier alternatives without a facility</span><span class="small">${P.rq3.B.top_streets.slice(0, 5).map(s => s.street).join(', ')}</span>`);
    };
    $$('#rq3-tabs button').forEach(b => b.onclick = () => { $$('#rq3-tabs button').forEach(x => x.setAttribute('aria-pressed', String(x === b))); draw(b.dataset.k); });
    draw('load');
  });

  /* choice-set generation walkthrough (Lemon Hill) */
  whenVisible($('#gen-map'), () => {
    const G = Ly.gen; if (!G) return;
    const map = L.map('gen-map', { scrollWheelZoom: false }).setView([39.968, -75.18], 16); tiles().addTo(map);
    const layer = L.layerGroup().addTo(map);
    const steps = [{ label: 'Observed', f: a => a.kind === 'observed' }, ...G.alts.filter(a => a.kind !== 'observed').map(a => ({ label: a.kind === 'shortest' ? '1 · Shortest' : `${a.it + 1} · Penalty ${a.it}`, f: x => x === a }))];
    let k = steps.length - 1;
    const kindTxt = a => (a.kind === 'observed' ? `Observed corridor (${a.n >= 3 ? a.n : '< 3'} riders)` : a.kind === 'shortest' ? 'Generated · shortest' : `Generated · link penalty ${a.it}`) + (a.dup ? ' <span class="note">= an observed corridor, dropped</span>' : '');
    const draw = () => {
      layer.clearLayers(); const all = [];
      G.alts.forEach((a, i) => {
        if (!a.e) return;
        const vis = steps.slice(0, k + 1).some(s => s.f(a)), cur = steps[k].f(a);
        if (!vis) return;
        const pl = L.polyline(a.e.filter(e => Ly.edges[e]).map(geo), a.kind === 'observed' ? { color: C.rwgps, weight: 4 + Math.min(8, a.n / 5), opacity: cur ? .95 : .45 } : { color: C.alt, weight: cur ? 6 : 3.5, dashArray: '8 6', opacity: cur ? 1 : .55 }).addTo(layer);
        all.push(pl);
      });
      [G.o, G.d].forEach(s => { const p = Ly.stations[s]; if (p) L.circleMarker([p[0], p[1]], { radius: 8, color: '#fff', weight: 2, fillColor: C.indego, fillOpacity: 1 }).bindTooltip(p[2]).addTo(layer); });
      if (all.length) map.fitBounds(L.featureGroup(all).getBounds(), { padding: [30, 30] });
      $$('#gen-steps button').forEach((b, i) => b.setAttribute('aria-pressed', String(i === k)));
      set('#gen-table', '<thead><tr><th>Alternative</th><th class="n">m</th><th class="n">Facility</th><th class="n">Canopy</th><th class="n">Shade 15:30</th></tr></thead><tbody>' + G.alts.map(a => `<tr class="${steps[k].f(a) ? 'hl' : ''}"><td><span style="color:${a.kind === 'observed' ? C.rwgps : C.alt}">■</span> ${kindTxt(a)}</td><td class="n">${fmt(a.len)}</td><td class="n">${pct(a.fac)}</td><td class="n">${pct(a.can)}</td><td class="n">${pct(a.sh1530)}</td></tr>`).join('') + '</tbody>');
    };
    set('#gen-steps', steps.map(s => `<button type="button">${s.label}</button>`).join(''));
    $$('#gen-steps button').forEach((b, i) => b.onclick = () => { k = i; draw(); });
    draw();
  });

  /* choice-set explorer */
  whenVisible($('#cs-map'), () => {
    const map = L.map('cs-map', { scrollWheelZoom: false }).setView([39.955, -75.17], 14); tiles().addTo(map);
    const layer = L.layerGroup().addTo(map), pick = $('#cs-pick');
    pick.innerHTML = Ly.sets.map((z, i) => `<option value="${i}">${z.on} → ${z.dn}</option>`).join('');
    const kindName = { observed: 'Observed', shortest: 'Shortest', penalty1: 'Penalty 1', penalty2: 'Penalty 2', penalty3: 'Penalty 3', penalty4: 'Penalty 4' };
    const draw = i => {
      layer.clearLayers(); const z = Ly.sets[i], lines = [];
      z.alts.forEach(a => { if (!a.e) { lines.push(null); return; } lines.push(L.polyline(a.e.filter(e => Ly.edges[e]).map(geo), a.kind === 'observed' ? { color: C.rwgps, weight: 3 + Math.min(8, a.n / 6), opacity: .8 } : { color: C.alt, weight: 3.5, dashArray: '7 6', opacity: .9 }).addTo(layer)); });
      [z.o, z.d].forEach(s => { const p = Ly.stations[s]; if (p) L.circleMarker([p[0], p[1]], { radius: 7, color: '#fff', weight: 2, fillColor: C.indego, fillOpacity: 1 }).bindTooltip(p[2]).addTo(layer); });
      const drawn = lines.filter(Boolean); if (drawn.length) map.fitBounds(L.featureGroup(drawn).getBounds(), { padding: [24, 24] });
      set('#cs-table', '<thead><tr><th>Route</th><th class="n">Riders</th><th class="n">m</th><th class="n">Facility</th><th class="n">Canopy</th><th class="n">Shade 15:30</th></tr></thead><tbody>' + z.alts.map((a, k) => `<tr data-k="${k}"><td><span style="color:${a.kind === 'observed' ? C.rwgps : C.alt}">■</span> ${kindName[a.kind] || a.kind}${a.e ? '' : ' (hidden)'}</td><td class="n">${a.kind === 'observed' ? (a.n >= 3 ? a.n : '< 3') : '–'}</td><td class="n">${fmt(a.len)}</td><td class="n">${pct(a.fac)}</td><td class="n">${pct(a.can)}</td><td class="n">${pct(a.sh1530)}</td></tr>`).join('') + '</tbody>');
      $$('#cs-table tbody tr').forEach(tr => { const pl = lines[+tr.dataset.k]; if (!pl) return; const base = { ...pl.options }; tr.onmouseenter = () => { tr.classList.add('hl'); pl.setStyle({ weight: 9, opacity: 1 }); pl.bringToFront(); }; tr.onmouseleave = () => { tr.classList.remove('hl'); pl.setStyle({ weight: base.weight, opacity: base.opacity }); }; });
    };
    pick.onchange = () => draw(+pick.value); draw(0);
  });

  /* shade by hour on the Lemon Hill alternatives */
  const G = Ly.gen;
  if (G) {
    const obs = G.alts.filter(a => a.kind === 'observed' && a.e && a.shade).slice(0, 2), gen = G.alts.filter(a => a.kind !== 'observed' && a.shade);
    const series = [...obs.map((a, i) => ({ name: `Observed · ${fmt(a.len)} m · ${a.n} riders`, color: [C.rwgps, '#0b5e3d'][i], values: a.shade, width: 3 })),
      ...gen.map((a, i) => ({ name: `${a.kind === 'shortest' ? 'Shortest' : 'Penalty ' + a.it} · ${fmt(a.len)} m`, color: ['#b9a2d8', C.alt, '#9b7fc4', '#5d3d91', '#cbb8e6'][i % 5], values: a.shade, dash: '6 4', width: 1.6 }))];
    lineChart($('#ch-lemonshade'), { title: 'Shade along each Lemon Hill alternative through a July day', note: 'Length-weighted share in building shadow or under canopy, July 15.', x: shHours, xfmt: h => `${h}:30`, ymax: 1, yfmt: v => pct(v), xticks: shHours.filter(h => h % 2).map(h => [h, h + 'h']), series, h: 340 });
  }
}

/* ================================================================ hero: network + timed routes */
load('hero').then(H => {
  const cv = $('#hero-canvas'), ctx = cv.getContext('2d');
  const [la0, lo0, la1, lo1] = H.bounds, K = H.k;
  const bg = new Image(); bg.src = 'assets/network.webp';
  const routes = H.routes.map(r => { const o = []; let x = 0, y = 0; for (let i = 0; i < r.p.length; i += 2) { x += r.p[i]; y += r.p[i + 1]; o.push([y / 1e5, x / 1e5]); } return { pts: o, w: r.w }; });
  const maxW = Math.max(...routes.map(r => r.w));
  let W, Hh, s, ox, oy;
  const proj = ([lat, lon]) => [ox + (lon - lo0) * K * s, oy + (la1 - lat) * s];
  const size = () => {
    const dpr = Math.min(devicePixelRatio || 1, 2); W = cv.clientWidth; Hh = cv.clientHeight; cv.width = W * dpr; cv.height = Hh * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const spanX = (lo1 - lo0) * K, spanY = la1 - la0;
    s = Math.min(W * .78 / spanX, Hh * 1.25 / spanY);
    // centre Center City (39.952, -75.165) at 68% width, 46% height
    ox = W * .68 - (-75.165 - lo0) * K * s; oy = Hh * .46 - (la1 - 39.952) * s;
    routes.forEach(r => { r.xy = r.pts.map(proj); r.cum = [0]; for (let i = 1; i < r.xy.length; i++) r.cum.push(r.cum[i - 1] + Math.hypot(r.xy[i][0] - r.xy[i - 1][0], r.xy[i][1] - r.xy[i - 1][1])); r.len = r.cum[r.cum.length - 1]; });
  };
  size(); addEventListener('resize', size);
  const along = (r, d) => { let i = 1; while (i < r.cum.length && r.cum[i] < d) i++; if (i >= r.cum.length) return r.xy[r.xy.length - 1]; const t = (d - r.cum[i - 1]) / (r.cum[i] - r.cum[i - 1] || 1); return [r.xy[i - 1][0] + t * (r.xy[i][0] - r.xy[i - 1][0]), r.xy[i - 1][1] + t * (r.xy[i][1] - r.xy[i - 1][1])]; };
  const stroke = (xy, cum, upto, from = 0) => {
    ctx.beginPath(); let started = false;
    for (let i = 1; i < xy.length; i++) {
      if (cum[i] < from) continue;
      if (cum[i - 1] > upto) break;
      const a = cum[i - 1] < from ? (from - cum[i - 1]) / (cum[i] - cum[i - 1]) : 0, b = cum[i] > upto ? (upto - cum[i - 1]) / (cum[i] - cum[i - 1]) : 1;
      const p0 = [xy[i - 1][0] + a * (xy[i][0] - xy[i - 1][0]), xy[i - 1][1] + a * (xy[i][1] - xy[i - 1][1])], p1 = [xy[i - 1][0] + b * (xy[i][0] - xy[i - 1][0]), xy[i - 1][1] + b * (xy[i][1] - xy[i - 1][1])];
      if (!started) { ctx.moveTo(p0[0], p0[1]); started = true; }
      ctx.lineTo(p1[0], p1[1]);
    }
    ctx.stroke();
  };
  // weighted random pick: busier pairs appear more often
  const cumW = []; routes.reduce((a, r, i) => (cumW[i] = a + Math.sqrt(r.w)), 0);
  const pick = () => { const u = Math.random() * cumW[cumW.length - 1]; let lo = 0, hi = cumW.length - 1; while (lo < hi) { const m = (lo + hi) >> 1; if (cumW[m] < u) lo = m + 1; else hi = m; } return routes[lo]; };
  const live = [];
  const spawn = now => { const r = pick(); live.push({ r, t0: now, draw: 900 + r.len * 4, hold: 1400 + Math.random() * 1600, fade: 1600 }); };
  let visible = true, lastSpawn = 0;
  new IntersectionObserver(es => { visible = es[0].isIntersecting; if (visible) requestAnimationFrame(frameFn); }).observe(cv);
  for (let i = 0; i < 70; i++) spawn(performance.now() - Math.random() * 3000);
  function frameFn(now) {
    if (!visible) return;
    ctx.clearRect(0, 0, W, Hh);
    if (bg.complete && bg.naturalWidth) {
      const [x0, y0] = proj([la1, lo0]), [x1, y1] = proj([la0, lo1]);
      ctx.globalAlpha = .9; ctx.drawImage(bg, x0, y0, x1 - x0, y1 - y0); ctx.globalAlpha = 1;
    }
    if (!reduced && now - lastSpawn > 45 && live.length < 120) { spawn(now); lastSpawn = now; }
    ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    for (let i = live.length - 1; i >= 0; i--) {
      const L_ = live[i], r = L_.r, t = reduced ? L_.draw + 10 : now - L_.t0, end = L_.draw + L_.hold + L_.fade;
      if (t > end) { live.splice(i, 1); continue; }
      const p = Math.min(1, t / L_.draw), a = t < L_.draw + L_.hold ? 1 : 1 - (t - L_.draw - L_.hold) / L_.fade;
      ctx.strokeStyle = `rgba(80,230,170,${(.5 + .5 * Math.sqrt(r.w / maxW)) * a})`;
      ctx.lineWidth = 1.6 + 2.8 * Math.sqrt(r.w / maxW);
      stroke(r.xy, r.cum, p * r.len);
      const q = along(r, p * r.len);
      ctx.fillStyle = `rgba(233,255,246,${a})`; ctx.beginPath(); ctx.arc(q[0], q[1], 2.2, 0, 7); ctx.fill();
    }
    if (!reduced) requestAnimationFrame(frameFn);
  }
  requestAnimationFrame(frameFn);
});
})();
