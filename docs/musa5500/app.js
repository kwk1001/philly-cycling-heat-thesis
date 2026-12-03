/* MUSA 5500 project page: screens, charts, maps. No build step; Leaflet is the only library (vendor/).
   Data come from data/*.json, written by scripts/musa_site_data.py and scripts/musa_hero_assets.py. */
(() => {
'use strict';

const C = { indego: '#2563b8', rwgps: '#139160', heat: '#c8620a', alt: '#7f52b8', grey: '#8796a5', ink: '#152a3d', muted: '#55697c', canopy: '#3f8e3c' };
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
const kp = (b, s) => `<div><b>${b}</b><span>${s}</span></div>`;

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
    el('path', { d, fill: 'none', stroke: s.color, 'stroke-width': s.width || 2, 'stroke-linejoin': 'round' }, f.g);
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

function hbars(host, { title, note, rows, series, xfmt = v => fmt(v), max, labelW = 130 }) {
  const bh = 16, gap = 3, rowH = series.length * (bh + gap) + 12;
  const f = frame(host, { title, note, h: rows.length * rowH + 34, legend: series.length > 1 ? series.map(s => [s.name, s.color]) : null, m: { t: 6, r: 60, b: 26, l: labelW } });
  const top = max ?? niceMax(Math.max(...series.flatMap(s => s.values))), X = lin(0, top, 0, f.iw);
  const g = el('g', { class: 'grid' }, f.g);
  for (let i = 0; i <= 4; i++) { const v = top * i / 4; el('line', { x1: X(v), x2: X(v), y1: 0, y2: f.ih }, g); text(f.g, X(v), f.ih + 17, xfmt(v), { 'text-anchor': 'middle' }); }
  rows.forEach((r, i) => {
    const y0 = i * rowH;
    text(f.g, -10, y0 + (series.length * (bh + gap)) / 2 + 4, r, { 'text-anchor': 'end', class: 'lab' });
    series.forEach((s, k) => {
      const y = y0 + k * (bh + gap), v = s.values[i];
      const b = el('path', { d: roundRight(0, y, X(v), bh, 4), fill: s.color }, f.g);
      text(f.g, X(v) + 6, y + bh - 3, xfmt(v), { style: 'font-size:12.5px' });
      const hit = el('rect', { x: -labelW, y, width: f.iw + labelW, height: bh + gap, fill: 'transparent' }, f.g);
      hit.addEventListener('mousemove', ev => { b.setAttribute('opacity', .8); showTip(`<b>${r}</b><br>${s.name}: <b>${xfmt(v)}</b>`, ev); });
      hit.addEventListener('mouseleave', () => { b.removeAttribute('opacity'); hideTip(); });
    });
  });
}

function bandChart(host, { title, note, series, xlab, xfmt = v => v + ' °C', ymin = .75, ymax = 1.25, h = 380, ref = 1, refLabel }) {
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
  const rowH = 20 * groups.length + 16;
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
    text(f.g, -12, y0 + (groups.length * 20) / 2 + 3, r, { 'text-anchor': 'end', class: 'lab' });
    groups.forEach((g, k) => {
      const v = g.values[i]; if (!v) return;
      const y = y0 + k * 20 + 8;
      el('line', { x1: X(cx(v[0] - 1.96 * v[1])), x2: X(cx(v[0] + 1.96 * v[1])), y1: y, y2: y, stroke: g.color, 'stroke-width': 2.2 }, f.g);
      if (cx(v[0]) !== v[0]) el('path', { d: `M${X(cx(v[0]))},${y} l${v[0] < 0 ? 10 : -10},-6 v12z`, fill: g.color }, f.g);
      else el('circle', { cx: X(v[0]), cy: y, r: 6, fill: g.color, stroke: '#fff', 'stroke-width': 2 }, f.g);
      const hit = el('rect', { x: -labelW, y: y - 10, width: f.iw + labelW, height: 20, fill: 'transparent' }, f.g);
      hit.addEventListener('mousemove', ev => showTip(`<b>${r}</b><br>${g.name}: <b>${xfmt(v[0])}</b><br>95% CI ${xfmt(v[0] - 1.96 * v[1])} to ${xfmt(v[0] + 1.96 * v[1])}`, ev));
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

/* ---------------------------------------------------------------- screens, navigation, presenting */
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
(() => {
  const parts = {};
  scenes.forEach((s, i) => { if (!i) return; const p = s.dataset.part || ''; (parts[p] = parts[p] || []).push([i, s.dataset.title]); });
  $('#toc .tpanel').innerHTML = Object.entries(parts).map(([p, l]) => `<div><h4>${p}</h4>${l.map(([i, t]) => `<a href="#" data-k="${i}">${i}. ${t}</a>`).join('')}</div>`).join('');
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
function countUp(n) {
  const target = +n.dataset.count, suf = n.dataset.suffix || '', t1 = performance.now(), dur = reduced ? 0 : 1600;
  const step = now => { const p = Math.min(1, (now - t1) / (dur || 1)), v = target * (1 - (1 - p) ** 3); n.textContent = Math.round(v).toLocaleString('en-US') + suf; if (p < 1) requestAnimationFrame(step); };
  requestAnimationFrame(step);
}
$$('[data-count]').forEach(countUp);

/* ---------------------------------------------------------------- Leaflet helpers */
const tiles = () => L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap contributors', maxZoom: 19, className: 'muted-tiles' });
const pairs = a => { const o = []; for (let i = 0; i < a.length; i += 2) o.push([a[i], a[i + 1]]); return o; };
function whenVisible(node, fn) {
  if (!node) return;
  let done = false; const run = () => { if (!done) { done = true; fn(); } };
  new IntersectionObserver((es, o) => { if (es.some(e => e.isIntersecting)) { o.disconnect(); run(); } }, { rootMargin: '400px' }).observe(node);
  setTimeout(run, 4000);
}

/* ================================================================ map-matching walkthrough (illustration) */
(() => {
  const svg = $('#hmm-svg'); if (!svg) return;
  // scale: 1 px = 0.15 m. Street at y=130, trail at y=250 (18 m apart); they connect only at x=60 and x=840.
  const M = .15, sig = 3.81, beta = 2.63, YA = 130, YB = 250, XL = 60, XR = 840;
  const P = [[170, 142], [320, 118], [470, 202], [620, 140], [770, 124]];
  const dA = P.map(([, y]) => Math.abs(y - YA) * M), dB = P.map(([, y]) => Math.abs(y - YB) * M);
  const em = d => .5 * (d / sig) ** 2;
  const straight = (i) => Math.hypot(P[i + 1][0] - P[i][0], P[i + 1][1] - P[i][1]) * M;
  const netAB = (i) => (P[i][0] - XL + (YB - YA) + P[i + 1][0] - XL) * M;           // street i -> trail i+1 via west link
  const netBA = (i) => (XR - P[i][0] + (YB - YA) + XR - P[i + 1][0]) * M;           // trail i -> street i+1 via east link
  const netAA = (i) => (P[i + 1][0] - P[i][0]) * M;
  const tr = (net, i) => Math.abs(net - straight(i)) / beta;
  const costA = em(dA[2]) + tr(netAA(1), 1) + tr(netAA(2), 2);
  const costB = em(dB[2]) + tr(netAB(1), 1) + tr(netBA(2), 2);
  const f1 = v => v.toFixed(1);
  const steps = [
    { b: 'GPS points', h: 'The recorded points', p: `A rider follows the street. Five consecutive GPS points are recorded, each a few metres from the true position. A riverside trail runs 18 m to the south and joins the street only at the two ends.` },
    { b: 'Nearest segment', h: 'Snapping each point separately', p: `Point 3 is ${f1(dB[2])} m from the trail but ${f1(dA[2])} m from the street, so nearest-segment snapping puts it on the trail. The resulting route would leave the street and return within a few seconds, which is not possible on this network.` },
    { b: 'Candidates', h: 'Candidate segments for every point', p: `Instead of committing to one segment, every segment within a search radius becomes a candidate for each point. Here each point has two candidates: one on the street and one on the trail.` },
    { b: 'Two costs', h: 'Scoring candidates and steps', p: `<b>Offset cost</b> = ½ (d / σ)², with d the distance from the GPS point to the candidate and σ = ${sig} m. Point 3: ${f1(em(dA[2]))} on the street, ${f1(em(dB[2]))} on the trail.<br><b>Step cost</b> = |network distance − straight distance| / β, with β = ${beta} m. Moving from the street at point 2 to the trail at point 3 requires ${fmt(netAB(1))} m along the network for a ${f1(straight(1))} m step: cost ${f1(tr(netAB(1), 1))}. Staying on the street costs ${f1(tr(netAA(1), 1))}.<br>σ and β are estimated from the data by repeated matching of 1,000 rides.` },
    { b: 'Best sequence', h: 'Choosing the cheapest sequence', p: `The matched route is the sequence of candidates with the lowest total cost. Through point 3: street ${f1(costA)}, trail ${f1(costB)}, so all points stay on the street. The Viterbi algorithm finds this sequence efficiently: for each point it keeps only the cheapest way to reach each candidate. In statistical terms this is a hidden Markov model, with segments as hidden states and GPS points as observations (Newson &amp; Krumm, 2009).` },
  ];
  let k = 0;
  const draw = () => {
    svg.innerHTML = '';
    el('rect', { x: 0, y: 0, width: 900, height: 400, fill: '#f7f9fb', rx: 10 }, svg);
    el('line', { x1: XL, y1: YA, x2: XR, y2: YA, stroke: '#c3ccd6', 'stroke-width': 14, 'stroke-linecap': 'round' }, svg);
    el('line', { x1: XL, y1: YB, x2: XR, y2: YB, stroke: '#cfe3c6', 'stroke-width': 10, 'stroke-linecap': 'round' }, svg);
    [XL, XR].forEach(x => el('line', { x1: x, y1: YA, x2: x, y2: YB, stroke: '#c3ccd6', 'stroke-width': 8 }, svg));
    text(svg, 70, YA - 18, 'Street', { style: 'font:600 15px var(--sans);fill:#55697c' });
    text(svg, 70, YB + 30, 'Riverside trail', { style: 'font:600 15px var(--sans);fill:#4a7a3d' });
    text(svg, 600, 380, '0         15 m', { style: 'font:12px var(--sans);fill:#55697c' });
    el('line', { x1: 600, y1: 366, x2: 700, y2: 366, stroke: '#55697c', 'stroke-width': 2 }, svg);
    if (k >= 2) P.forEach(([x, y]) => {
      [[YA, '#55697c'], [YB, '#4a7a3d']].forEach(([yy, c]) => {
        el('line', { x1: x, y1: y, x2: x, y2: yy, stroke: c, 'stroke-dasharray': '3 4', 'stroke-width': 1.2, opacity: .8 }, svg);
        el('circle', { cx: x, cy: yy, r: 6, fill: '#fff', stroke: c, 'stroke-width': 2 }, svg);
      });
    });
    if (k === 1) {
      const snap = P.map(([x, y]) => [x, Math.abs(y - YA) < Math.abs(y - YB) ? YA : YB]);
      P.forEach(([x, y], i) => el('line', { x1: x, y1: y, x2: snap[i][0], y2: snap[i][1], stroke: C.heat, 'stroke-dasharray': '3 3', 'stroke-width': 1.5 }, svg));
      el('polyline', { points: snap.map(p => p.join(',')).join(' '), fill: 'none', stroke: C.heat, 'stroke-width': 4, 'stroke-linejoin': 'round' }, svg);
      text(svg, 488, 222, 'nearest: trail', { style: `font:600 13px var(--sans);fill:${C.heat}` });
    }
    if (k === 3) {
      el('polyline', { points: `${P[1][0]},${YA} ${XL},${YA} ${XL},${YB} ${P[2][0]},${YB}`, fill: 'none', stroke: C.heat, 'stroke-width': 4, 'stroke-dasharray': '8 6' }, svg);
      el('line', { x1: P[1][0], y1: YA, x2: P[2][0], y2: YA, stroke: C.rwgps, 'stroke-width': 4 }, svg);
      text(svg, 150, 200, `street → trail: ${fmt(netAB(1))} m on the network`, { style: `font:600 13px var(--sans);fill:${C.heat}` });
      text(svg, 330, YA - 16, `street → street: ${fmt(netAA(1))} m`, { style: `font:600 13px var(--sans);fill:${C.rwgps}` });
    }
    if (k === 4) el('line', { x1: P[0][0], y1: YA, x2: P[4][0], y2: YA, stroke: C.rwgps, 'stroke-width': 6, 'stroke-linecap': 'round' }, svg);
    P.forEach(([x, y], i) => { el('circle', { cx: x, cy: y, r: 7, fill: C.indego, stroke: '#fff', 'stroke-width': 2 }, svg); text(svg, x + 10, y - 8, String(i + 1), { style: 'font:700 14px var(--sans);fill:#152a3d' }); });
    set('#hmm-text', `<p class="eyebrow" style="font-size:13px;font-weight:750;letter-spacing:.1em;text-transform:uppercase;color:var(--blue-mid);margin:0 0 6px">Step ${k + 1} of ${steps.length}</p><h3 style="font-size:24px;margin-bottom:10px">${steps[k].h}</h3><p style="font-size:17.5px">${steps[k].p}</p>`);
    $$('#hmm-steps button').forEach((b, i) => b.setAttribute('aria-pressed', String(i === k)));
  };
  set('#hmm-steps', steps.map((s, i) => `<button type="button">${i + 1} · ${s.b}</button>`).join(''));
  $$('#hmm-steps button').forEach((b, i) => b.onclick = () => { k = i; draw(); });
  draw();
})();

/* ================================================================ canopy sampling diagram */
(() => {
  const svg = $('#canopy-svg'); if (!svg) return;
  const pxm = 9.6, cy = 150, x0 = 40, x1 = 520;
  el('rect', { x: 0, y: 0, width: 560, height: 290, fill: '#f7f9fb', rx: 10 }, svg);
  const trees = [[120, 70, 34], [300, 238, 30], [430, 62, 40], [470, 236, 26], [205, 232, 20]];
  trees.forEach(([x, y, r]) => el('circle', { cx: x, cy: y, r, fill: '#b9d9a6', opacity: .9 }, svg));
  el('rect', { x: x0, y: cy - 34, width: x1 - x0, height: 68, fill: '#e1e6eb' }, svg);
  el('line', { x1: x0, y1: cy, x2: x1, y2: cy, stroke: '#8796a5', 'stroke-width': 2, 'stroke-dasharray': '10 6' }, svg);
  let n = 0, c = 0;
  [-10, -7.5, -5, -2.5, 0, 2.5, 5, 7.5, 10].forEach(o => {
    const y = cy + o * pxm;
    for (let x = x0 + 4; x < x1; x += 2 * pxm) {
      const on = trees.some(([tx, ty, r]) => (x - tx) ** 2 + (y - ty) ** 2 <= r * r);
      n++; c += on;
      el('circle', { cx: x, cy: y, r: 3.2, fill: on ? C.canopy : '#fff', stroke: on ? C.canopy : '#8796a5', 'stroke-width': 1.2 }, svg);
    }
  });
  el('line', { x1: 530, y1: cy - 10 * pxm, x2: 530, y2: cy + 10 * pxm, stroke: '#55697c', 'stroke-width': 1.5 }, svg);
  text(svg, 536, cy - 10 * pxm + 6, '+10 m', { style: 'font:12px var(--sans);fill:#55697c' });
  text(svg, 536, cy + 10 * pxm, '−10 m', { style: 'font:12px var(--sans);fill:#55697c' });
  text(svg, x0, 284, `Street segment · points every 2 m · ${c} of ${n} on canopy → canopy share ${Math.round(c / n * 100)}%`, { style: 'font:13px var(--sans);fill:#24384a' });
})();

/* ================================================================ data-driven sections */
load('site').then(S => {
  const dates = S.weekly.date.map(d => new Date(d));
  lineChart($('#ch-weekly'), {
    title: 'Indego trips per day, weekly average', note: 'All bike types; e-bike trips shown from mid-2018.', h: 360,
    x: dates, xfmt: d => 'Week of ' + d.toISOString().slice(0, 10), xticks: [2016, 2018, 2020, 2022, 2024, 2026].map(y => [new Date(`${y}-01-01`), String(y)]),
    series: [{ name: 'All trips', color: C.indego, values: S.weekly.total }, { name: 'E-bike trips', color: C.alt, values: S.weekly.electric.map((v, i) => dates[i] < new Date('2018-06-01') ? null : v) }],
  });
  const fn = $('#funnel'), top = S.funnel[0][1];
  fn.innerHTML = S.funnel.map(([l, v]) => `<div class="f"><div class="barf"><i data-w="${(v / top * 100).toFixed(1)}"></i><span>${l}</span></div><b>${fmt(v)}</b></div>`).join('');
  whenVisible(fn, () => $$('i', fn).forEach((b, k) => setTimeout(() => b.style.width = b.dataset.w + '%', k * 180)));
  const fk = S.fac_km, facName = { protected: 'Protected', buffered: 'Buffered', conventional: 'Painted lane', shared: 'Shared / sharrow', trail: 'Off-street trail', bike_path: 'Bike-permitted path' };
  hbars($('#ch-fac'), { title: 'Bike facilities on the network, km of segments', note: `${fmt(fk.reduce((s, r) => s + r[1], 0))} km with a facility (city layer, OSM, or both).`, rows: fk.map(r => facName[r[0]] || r[0]), series: [{ name: 'km', color: C.rwgps, values: fk.map(r => r[1]) }], labelW: 150 });
  const mm = S.mm;
  set('#wrongfac', mm.fac_wrong_trips_pct + '%');
  set('#mm-kpis', kp(fmt(mm.inputs.trips), 'summer-2026 rides matched') + kp(mm.qa[2] + '%', 'of GPS points matched to a segment') + kp(mm.qa[3] + ' m', 'mean GPS offset') + kp(`${mm.params.sigma} / ${mm.params.beta} m`, 'estimated σ / β'));
  const sp = S.sp;
  set('#sp-kpis', kp(fmt(sp.n), 'station-to-station routes, summer 2026') + kp(fmt(sp.users), 'riders') + kp(sp.det_med.toFixed(2), 'median length relative to the shortest legal route'));
});

whenVisible($('#mm-map'), () => load('matching').then(M => {
  const map = L.map('mm-map', { scrollWheelZoom: false }).setView([39.95, -75.17], 13); tiles().addTo(map);
  const layer = L.layerGroup().addTo(map), pick = $('#mm-pick');
  const nice = { random: 'random sample', 'largest edge/GPS length ratio': 'long relative to GPS', 'most unresolved jumps': 'most gaps' };
  pick.innerHTML = M.trips.map((t, i) => `<option value="${i}">Ride ${i + 1} · ${nice[t.label] || t.label}</option>`).join('');
  const draw = i => {
    layer.clearLayers(); const t = M.trips[i], g = pairs(t.gps);
    g.forEach(p => L.circleMarker(p, { radius: 2.4, color: '#8796a5', weight: 0, fillOpacity: .85 }).addTo(layer));
    t.e.forEach((e, k) => { const c = M.edges[e]; if (c) L.polyline(pairs(c), { color: t.w[k] ? '#c2187a' : t.f[k] ? C.heat : C.ink, weight: 4, opacity: .85 }).addTo(layer); });
    map.fitBounds(L.latLngBounds(g), { padding: [20, 20] });
    set('#mm-stat', `This ride: matched length / GPS length ${t.ratio}, mean offset ${t.off} m, ${t.e.length} segment traversals.`);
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
    const o = R.ods[idx]; layer.clearLayers(); const all = [];
    all.push(L.polyline(geom(o.sp.e), { color: C.alt, weight: 4, dashArray: '7 7', opacity: .95 }).addTo(layer));
    const cls = o.cl.slice(0, 4);
    cls.forEach((c, k) => { const pl = L.polyline(geom(c.e), { color: C.rwgps, weight: 3 + 9 * c.share, opacity: k === sel ? .95 : .35 }).addTo(layer); pl.on('click', () => { sel = k; draw(idx); }); all.push(pl); });
    [o.o, o.d].forEach((s, k) => { const p = R.stations[s]; if (p) L.circleMarker([p[0], p[1]], { radius: 7, color: '#fff', weight: 2, fillColor: C.indego, fillOpacity: 1 }).bindTooltip((k ? 'D · ' : 'O · ') + p[2]).addTo(layer); });
    map.fitBounds(L.featureGroup(all).getBounds(), { padding: [30, 30] });
    set('#rx-head', `<b>${o.on} → ${o.dn}</b>${fmt(o.indego)} Indego trips · ${fmt(o.users)} RWGPS riders`);
    set('#rx-routes', cls.map((c, k) => `<button type="button" data-k="${k}" aria-pressed="${k === sel}"><i style="background:${C.rwgps}"></i>Route ${k + 1} · ${fmt(c.len)} m<span class="s">${pct(c.share)} of riders</span></button>`).join('') + `<button type="button" disabled aria-pressed="true"><i style="background:${C.alt}"></i>Shortest legal route · ${fmt(o.sp.len)} m<span class="s">reference</span></button>`);
    $$('#rx-routes button[data-k]').forEach(b => b.onclick = () => { sel = +b.dataset.k; draw(idx); });
    const c = cls[sel] || cls[0], s = o.sp;
    const rows = [['Bike facility', c.fac, s.fac], ['Arterial, no facility', c.art, s.art], ['Tree canopy', c.can, s.can]];
    set('#rx-bars', `<div class="small">Route ${sel + 1} <span style="color:${C.rwgps}">■</span> vs shortest <span style="color:${C.alt}">■</span></div>` + rows.map(([n, a, b]) => `<div class="row"><span>${n}</span><div class="t"><i style="width:${a * 100}%;background:${C.rwgps}"></i></div><span class="v">${pct(a)}</span></div><div class="row"><span></span><div class="t"><i style="width:${b * 100}%;background:${C.alt}"></i></div><span class="v">${pct(b)}</span></div>`).join(''));
  };
  pick.onchange = () => { sel = 0; draw(+pick.value); };
  draw(def.i);
}));

/* ---------------------------------------------------------------- canopy, route choice, planning */
const CAN = [[5, '#e3efd9'], [15, '#b4d69c'], [30, '#79b764'], [50, '#3f8e3c'], [101, '#1d5c27']];
const canColor = v => CAN.find(([t]) => v < t)[1];

Promise.all([load('pilots'), load('layers')]).then(([P, Ly]) => {
  /* ---- RQ1 */
  const r1 = P.rq1, s1 = r1.summary, S2 = s1.specs.S2;
  set('#rq1-n', fmt(s1.hours));
  set('#rq1-kpis', kp(S2.peak_t.toFixed(0) + ' °C', `peak, ${pct(S2.peak_irr - 1)} above 24 °C`) + kp('−' + pct(1 - S2.irr_35_vs_peak[0]), `at 35 °C vs the peak (95% CI ${pct(1 - S2.irr_35_vs_peak[2])}–${pct(1 - S2.irr_35_vs_peak[1])})`) + kp('−' + pct(1 - s1.rain_now.light), 'in an hour with light rain'));
  const host1 = $('#ch-rq1'), per = r1.period;
  const draw1 = k => {
    if (k === 0) bandChart(host1, { title: 'Hourly departures relative to 24 °C', note: 'Incidence-rate ratio with 95% confidence interval.', xlab: 'hourly air temperature, °C', refLabel: '24 °C', series: [{ name: 'Preferred model', color: C.heat, x: r1.curves.S2.t, y: r1.curves.S2.irr, lo: r1.curves.S2.lo, up: r1.curves.S2.up }] });
    if (k === 1) bandChart(host1, { title: 'Robustness to the controls', note: 'Daily rain only (grey) vs hourly weather (orange) vs comparing hours within the same day (blue).', xlab: 'hourly air temperature, °C', refLabel: '24 °C', series: [['S1', 'Daily rain, month + year', C.grey], ['S2', 'Hourly weather, week × year', C.heat], ['S3', 'Day fixed effects', C.indego]].map(([s, n, c]) => ({ name: n, color: c, x: r1.curves[s].t, y: r1.curves[s].irr, lo: r1.curves[s].lo, up: r1.curves[s].up })) });
    if (k === 2) bandChart(host1, { title: 'By time of day', note: 'Each curve covers the temperatures observed in that period; mornings rarely exceed 30 °C.', xlab: 'hourly air temperature, °C', series: [['morning', 'Morning 6–9', C.indego], ['midday', 'Midday 10–15', C.heat], ['evening', 'Evening 16–19', C.alt]].map(([p, n, c]) => ({ name: n, color: c, x: per[p].t, y: per[p].irr, lo: per[p].lo, up: per[p].up })) });
  };
  seg(host1, ['Preferred model', 'Robustness', 'Time of day'], draw1); draw1(0);

  /* ---- canopy */
  const r3 = P.rq3;
  set('#can-kpis', kp(pct(P.can_network), 'canopy within 10 m, whole network') + kp(pct(r3.canopy_trip_km), 'canopy along Indego trips, weighted by trip-km'));
  const cc = P.can_class;
  hbars($('#ch-canclass'), { title: 'Canopy within 10 m, by street type', rows: cc.g, series: [{ name: 'canopy', color: C.canopy, values: cc.canopy }], xfmt: v => pct(v), max: .6, labelW: 160 });

  /* ---- RQ2 */
  const r2 = P.rq2, s2 = r2.summary, D = s2.designs;
  set('#rq2-n', fmt(D.main.obs)); set('#rq2-r', fmt(D.main.fits.M1.riders)); set('#rq2-ods', fmt(s2.sample.ods));
  set('#rq2-hotshare', pct(s2.sample.hot_share)); set('#rq2-cover', pct(s2.generator_coverage.any_generated));
  const w = d => D[d].fits.M1.wtp_m_per_10pp.fac_share[0];
  set('#rq2-wtp', `${fmt(Math.round(w('observed') / 10) * 10)}–${fmt(Math.round(w('main') / 10) * 10)} m`);
  const dn = { main: ['Main: observed + generated', C.rwgps], standard: ['Standard: own route + generated', C.alt], observed: ['Observed routes only', C.grey] };
  const coef = (d, m, t) => r2.coef.find(c => c.design === d && c.model === m && c.term === t);
  const terms = [['M1', 'len_km', 'Length (per km)', 1], ['M1', 'fac_share', 'Bike facility', .1], ['M1', 'art_nofac_share', 'Arterial, no facility', .1],
    ['M3', 'canopy', 'Tree canopy', .1], ['M3', 'canopy_hot', 'Canopy × hot hour', .1]];
  forest($('#ch-rq2'), {
    title: 'Effect on route utility (per +10 percentage points; length per km)', note: 'Coefficients with 95% CI, standard errors clustered by rider. Positive = more likely to be chosen.',
    rows: terms.map(t => t[2]), xfmt: v => v.toFixed(1), labelW: 170,
    groups: Object.entries(dn).map(([k, [n, c]]) => ({ name: n, color: c, values: terms.map(([m, t, , sc]) => { const x = coef(k, m, t); return x ? [x.coef * sc, x.se * sc] : null; }) })),
  });
  const hz = ['main', 'standard', 'observed'].map(d => coef(d, 'M3', 'canopy_hot'));
  if (!hz.every(c => c && c.coef > 0)) set('#rq2-hot-take', 'Canopy × hot hour: ' + hz.map((c, i) => `${['main', 'standard', 'observed'][i]} ${c.coef.toFixed(2)} (SE ${c.se.toFixed(2)})`).join(', ') + '.');

  /* ---- RQ3 */
  const A = r3.A, B = r3.B;
  set('#rq3-obs', pct(r3.share_observed_routes));
  set('#rq3-a', `Hot-hour trip-km under canopy rises from <b>${pct(r3.canopy_hot_trip_km, 1)}</b> to <b>${pct(A.canopy_hot_after, 1)}</b>; <b>${pct(A.share_trips_touching)}</b> of trips use at least one of these segments. Main streets: ${A.top_streets.slice(0, 5).map(s => s.street).join(', ')}.`);
  set('#rq3-b', `Such a route exists for <b>${pct(B.share_hot_trips_shadier)}</b> of hot-hour trips (median +${Math.round(B.canopy_gain_median * 100)} points of canopy, ${Math.round((B.len_ratio_median - 1) * 100)}% longer). These routes have ${pct(B.fac_cool_mean)} bike facility, against ${pct(B.fac_main_mean)} on current routes. Streets without a facility on them: ${B.top_streets.slice(0, 5).map(s => s.street).join(', ')}.`);
  set('#concl-plant', `Raising canopy on 20 km of busy streets reaches ${pct(A.share_trips_touching)} of trips.`);

  layers(P, Ly);
});

function layers(P, Ly) {
  const cols = Object.fromEntries(Ly.cols.map((c, i) => [c, i]));
  const rows = Ly.rows.map(r => ({ id: r[cols.edge_id], can: r[cols.canopy], sun: r[cols.unshaded_hot], plant: r[cols.picked], link: r[cols.link] }));
  const geo = id => pairs(Ly.edges[id]);
  const renderer = () => L.canvas({ padding: .3 });

  whenVisible($('#can-map'), () => {
    const map = L.map('can-map', { scrollWheelZoom: false, preferCanvas: true }).setView([39.953, -75.172], 14); tiles().addTo(map);
    const r = renderer();
    rows.forEach(e => L.polyline(geo(e.id), { renderer: r, color: canColor(e.can), weight: e.can >= 30 ? 3.2 : 2.2, opacity: .95 }).addTo(map));
    set('#can-key', CAN.map(([t, c], i) => `<span><i style="background:${c};height:7px"></i>${i ? CAN[i - 1][0] : 0}–${t > 100 ? 100 : t}%</span>`).join('') + '<span class="small">tree canopy within 10 m of the segment</span>');
  });

  const loaded = rows.filter(e => e.sun > 0).map(e => e.sun).sort((a, b) => a - b);
  const q = p => loaded[Math.floor(p * (loaded.length - 1))], qs = [q(.5), q(.8), q(.95)];
  const ramp = ['#f4dcc0', '#e6a96a', '#c8620a', '#7a3505'], lc = v => ramp[qs.filter(t => v > t).length];
  whenVisible($('#sun-map'), () => {
    const map = L.map('sun-map', { scrollWheelZoom: false, preferCanvas: true }).setView([39.952, -75.168], 14); tiles().addTo(map);
    const r = renderer();
    rows.forEach(e => { if (e.sun > 0) L.polyline(geo(e.id), { renderer: r, color: lc(e.sun), weight: 1.5 + qs.filter(t => e.sun > t).length, opacity: .9 }).addTo(map); });
    set('#sun-key', ramp.map((c, i) => `<span><i style="background:${c};height:7px"></i>${['up to median', 'to 80th pct', 'to 95th pct', 'top 5%'][i]}</span>`).join('') + '<span class="small">trip-km without canopy on hot hours (≥ 30 °C), summer 2026</span>');
  });

  whenVisible($('#rq3-map'), () => {
    const map = L.map('rq3-map', { scrollWheelZoom: false, preferCanvas: true }).setView([39.95, -75.168], 14); tiles().addTo(map);
    const r = renderer(), layer = L.layerGroup().addTo(map);
    const draw = k => {
      layer.clearLayers();
      rows.forEach(e => {
        if (k === 'plant') { if (e.sun > 0 || e.plant) L.polyline(geo(e.id), { renderer: r, color: e.plant ? '#1d5c27' : '#cdd5dc', weight: e.plant ? 5.5 : 1.5, opacity: e.plant ? 1 : .7 }).addTo(layer); }
        else if (e.sun > 0 || e.link) L.polyline(geo(e.id), { renderer: r, color: e.link ? C.alt : '#cdd5dc', weight: e.link ? 4.5 : 1.5, opacity: e.link ? 1 : .7 }).addTo(layer);
      });
      set('#rq3-key', k === 'plant' ? `<span><i style="background:#1d5c27;height:7px"></i>top ${P.rq3.A.km} km for planting</span><span class="small">grey: other segments used by Indego trips</span>`
        : `<span><i style="background:${C.alt};height:7px"></i>streets on more shaded alternatives without a bike facility</span>`);
    };
    $$('#rq3-tabs button').forEach(b => b.onclick = () => { $$('#rq3-tabs button').forEach(x => x.setAttribute('aria-pressed', String(x === b))); draw(b.dataset.k); });
    draw('plant');
  });

  whenVisible($('#gen-map'), () => {
    const G = Ly.gen; if (!G) return;
    const map = L.map('gen-map', { scrollWheelZoom: false }).setView([39.968, -75.18], 16); tiles().addTo(map);
    const layer = L.layerGroup().addTo(map);
    const steps = [{ label: 'Observed routes', f: a => a.kind === 'observed' }, ...G.alts.filter(a => a.kind !== 'observed').map(a => ({ label: a.kind === 'shortest' ? 'Shortest' : `Penalty ${a.it}`, f: x => x === a }))];
    let k = 0;
    const name = a => (a.kind === 'observed' ? `Observed (${a.n >= 3 ? a.n : '< 3'} riders)` : a.kind === 'shortest' ? 'Generated · shortest' : `Generated · penalty ${a.it}`) + (a.dup ? ' <span class="note">same as an observed route, not added</span>' : '');
    const draw = () => {
      layer.clearLayers(); const all = [];
      G.alts.forEach(a => {
        if (!a.e || !steps.slice(0, k + 1).some(s => s.f(a))) return;
        const cur = steps[k].f(a);
        all.push(L.polyline(a.e.filter(e => Ly.edges[e]).map(geo), a.kind === 'observed' ? { color: C.rwgps, weight: 4 + Math.min(8, a.n / 5), opacity: cur ? .95 : .45 } : { color: C.alt, weight: cur ? 6 : 3.5, dashArray: '8 6', opacity: cur ? 1 : .55 }).addTo(layer));
      });
      [G.o, G.d].forEach(s => { const p = Ly.stations[s]; if (p) L.circleMarker([p[0], p[1]], { radius: 8, color: '#fff', weight: 2, fillColor: C.indego, fillOpacity: 1 }).bindTooltip(p[2]).addTo(layer); });
      if (all.length) map.fitBounds(L.featureGroup(all).getBounds(), { padding: [30, 30] });
      $$('#gen-steps button').forEach((b, i) => b.setAttribute('aria-pressed', String(i === k)));
      set('#gen-table', '<thead><tr><th>Route</th><th class="n">m</th><th class="n">Facility</th><th class="n">Canopy</th></tr></thead><tbody>' + G.alts.filter((a, i) => a.kind !== 'observed' || i < 2).map(a => `<tr class="${steps[k].f(a) ? 'hl' : ''}"><td><span style="color:${a.kind === 'observed' ? C.rwgps : C.alt}">■</span> ${name(a)}</td><td class="n">${fmt(a.len)}</td><td class="n">${pct(a.fac)}</td><td class="n">${pct(a.can)}</td></tr>`).join('') + '</tbody>');
    };
    set('#gen-steps', steps.map(s => `<button type="button">${s.label}</button>`).join(''));
    $$('#gen-steps button').forEach((b, i) => b.onclick = () => { k = i; draw(); });
    draw();
  });
}

/* ================================================================ title: network and observed corridors */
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
    s = Math.min(W * .78 / ((lo1 - lo0) * K), Hh * 1.25 / (la1 - la0));
    ox = W * .68 - (-75.165 - lo0) * K * s; oy = Hh * .46 - (la1 - 39.952) * s;
    routes.forEach(r => { r.xy = r.pts.map(proj); r.cum = [0]; for (let i = 1; i < r.xy.length; i++) r.cum.push(r.cum[i - 1] + Math.hypot(r.xy[i][0] - r.xy[i - 1][0], r.xy[i][1] - r.xy[i - 1][1])); r.len = r.cum[r.cum.length - 1]; });
  };
  size(); addEventListener('resize', size);
  const along = (r, d) => { let i = 1; while (i < r.cum.length && r.cum[i] < d) i++; if (i >= r.cum.length) return r.xy[r.xy.length - 1]; const t = (d - r.cum[i - 1]) / (r.cum[i] - r.cum[i - 1] || 1); return [r.xy[i - 1][0] + t * (r.xy[i][0] - r.xy[i - 1][0]), r.xy[i - 1][1] + t * (r.xy[i][1] - r.xy[i - 1][1])]; };
  const stroke = (xy, cum, upto) => { ctx.beginPath(); ctx.moveTo(xy[0][0], xy[0][1]); for (let i = 1; i < xy.length; i++) { if (cum[i] > upto) { const p = along({ xy, cum }, upto); ctx.lineTo(p[0], p[1]); break; } ctx.lineTo(xy[i][0], xy[i][1]); } ctx.stroke(); };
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
    if (bg.complete && bg.naturalWidth) { const [x0, y0] = proj([la1, lo0]), [x1, y1] = proj([la0, lo1]); ctx.globalAlpha = .9; ctx.drawImage(bg, x0, y0, x1 - x0, y1 - y0); ctx.globalAlpha = 1; }
    if (!reduced && now - lastSpawn > 45 && live.length < 120) { spawn(now); lastSpawn = now; }
    ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    for (let i = live.length - 1; i >= 0; i--) {
      const l = live[i], r = l.r, t = reduced ? l.draw + 10 : now - l.t0, end = l.draw + l.hold + l.fade;
      if (t > end) { live.splice(i, 1); continue; }
      const p = Math.min(1, t / l.draw), a = t < l.draw + l.hold ? 1 : 1 - (t - l.draw - l.hold) / l.fade;
      ctx.strokeStyle = `rgba(80,230,170,${(.5 + .5 * Math.sqrt(r.w / maxW)) * a})`;
      ctx.lineWidth = 1.6 + 2.8 * Math.sqrt(r.w / maxW);
      stroke(r.xy, r.cum, p * r.len);
      const q2 = along(r, p * r.len);
      ctx.fillStyle = `rgba(233,255,246,${a})`; ctx.beginPath(); ctx.arc(q2[0], q2[1], 2.2, 0, 7); ctx.fill();
    }
    if (!reduced) requestAnimationFrame(frameFn);
  }
  requestAnimationFrame(frameFn);
});
})();
