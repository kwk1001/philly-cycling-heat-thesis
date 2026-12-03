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
const DATA_V = 8;   // bump when data/*.json change, so browsers do not reuse cached files
const load = n => fetch(`data/${n}.json?v=${DATA_V}`).then(r => r.json());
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
const controlsToggle = $('#btn-controls');
const controlsPanel = $('#bar-panel');
function setControlsExpanded(expanded) {
  const label = expanded ? 'Hide presentation controls' : 'Show presentation controls';
  controlsToggle.setAttribute('aria-expanded', String(expanded));
  controlsToggle.setAttribute('aria-label', label);
  controlsToggle.title = label;
  controlsPanel.hidden = !expanded;
}
controlsToggle.onclick = () => setControlsExpanded(controlsPanel.hidden);
let t0 = 0, timer;
$('#btn-present').onclick = e => {
  const on = e.currentTarget.getAttribute('aria-pressed') !== 'true';
  e.currentTarget.setAttribute('aria-pressed', String(on));
  document.documentElement.classList.toggle('snap', on);
  $('#timer').hidden = !on; clearInterval(timer);
  if (on) { t0 = Date.now(); timer = setInterval(() => { const s = Math.floor((Date.now() - t0) / 1000); $('#timer').textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; $('#timer').style.color = s > 600 ? C.heat : ''; }, 500); }
};
addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    const toc = $('#toc');
    if (toc.classList.contains('open')) {
      toc.classList.remove('open');
      $('#btn-toc').focus();
    } else if (!controlsPanel.hidden) {
      setControlsExpanded(false);
      controlsToggle.focus();
    }
    return;
  }
  if (/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
  if (e.key === ' ' && document.activeElement.closest('button, a, summary')) return;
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
  const resetWhenOffscreen = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting && k !== 0) { k = 0; draw(); }
  });
  resetWhenOffscreen.observe($('#s-hmm'));
})();

/* ================================================================ data-driven sections */
const hh = h => `${h}:30`;
function stepper(range, out, n, onStep, play, ms = 900) {
  const r = $(range); if (!r) return;
  const show = () => { const k = +r.value; onStep(k); };
  r.oninput = show;
  let tm = null; const btn = play && $(play);
  if (btn) btn.onclick = () => {
    if (tm) { clearInterval(tm); tm = null; btn.textContent = '▶ Play'; return; }
    btn.textContent = '❚❚ Pause';
    if (+r.value >= +r.max) r.value = r.min;
    tm = setInterval(() => { if (+r.value >= +r.max) { clearInterval(tm); tm = null; btn.textContent = '▶ Play'; return; } r.value = +r.value + 1; show(); }, ms);
  };
  show();
}

load('site').then(S => {
  const dates = S.weekly.date.map(d => new Date(d));
  lineChart($('#ch-weekly'), {
    title: 'Indego trips per day, weekly average', note: 'All bike types; e-bike trips shown from mid-2018.', h: 250,
    x: dates, xfmt: d => 'Week of ' + d.toISOString().slice(0, 10), xticks: [2016, 2018, 2020, 2022, 2024, 2026].map(y => [new Date(`${y}-01-01`), String(y)]),
    series: [{ name: 'All trips', color: C.indego, values: S.weekly.total }, { name: 'E-bike trips', color: C.alt, values: S.weekly.electric.map((v, i) => dates[i] < new Date('2018-06-01') ? null : v) }],
  });
  const fn = $('#funnel'), top = S.funnel[0][1];
  fn.innerHTML = S.funnel.map(([l, v]) => `<div class="f"><div class="barf"><i data-w="${(v / top * 100).toFixed(1)}"></i><span>${l}</span></div><b>${fmt(v)}</b></div>`).join('');
  whenVisible(fn, () => $$('i', fn).forEach((b, k) => setTimeout(() => b.style.width = b.dataset.w + '%', k * 180)));
  const fk = S.fac_km;
  hbars($('#ch-fac'), { title: 'Network km with a bike facility', note: `${fmt(fk.reduce((s, r) => s + r[1], 0))} km in total (city layer, OpenStreetMap, or both).`, rows: fk.map(r => FAC[r[0]] ? FAC[r[0]][0] : r[0]), series: [{ name: 'km', color: C.rwgps, values: fk.map(r => r[1]) }], labelW: 150 });
  const mm = S.mm;
  set('#wrongfac', Math.round(mm.fac_wrong_trips_pct) + '%');
  set('#mm-kpis', kp(fmt(mm.inputs.trips), 'summer 2026 rides matched') + kp(mm.qa[2] + '%', 'of GPS points matched to a segment') + kp(mm.qa[3] + ' m', 'mean GPS offset') + kp(`${mm.params.sigma} / ${mm.params.beta} m`, 'estimated σ / β'));
  const sp = S.sp;
  set('#sp-kpis', kp(fmt(sp.n), 'station-to-station routes, summer 2026') + kp(fmt(sp.users), 'riders') + kp(sp.det_med.toFixed(2), 'median length relative to the shortest legal route'));
  const all = S.rfac[S.rfac.length - 1];
  set('#rx-n', fmt(all[1]));
  set('#rx-det', `${all[9] >= 1 ? '+' : ''}${pct(all[9] - 1, 1)}`);
  set('#rx-fac-obs', pct(all[3], 1));
  set('#rx-fac-sp', pct(all[4], 1));
});

/* ---------------------------------------------------------------- Indego stations and bike facilities */
const FAC = { protected: ['Protected', '#0b6b4f'], buffered: ['Buffered', '#25a073'], conventional: ['Painted lane', '#79c39b'], shared: ['Shared lane', '#d39c2f'], trail: ['Off-street trail', '#2563b8'], bike_path: ['Bike-permitted path', '#8db3e2'] };
load('extras').then(X => {
  const yearOf = m => +X.months[m].slice(0, 4);
  set('#st-now', fmt(X.active[X.active.length - 1])); set('#st-first', fmt(X.active[0]));
  const YC = y => y <= 2018 ? '#173d65' : y <= 2022 ? '#3f7fc4' : '#93bde6';
  whenVisible($('#st-map'), () => {
    const map = L.map('st-map', { scrollWheelZoom: false, preferCanvas: true }).setView([39.957, -75.168], 12); tiles().addTo(map);
    const mk = X.stations.map(([la, lo, m0, m1]) => ({ y0: yearOf(m0), y1: yearOf(m1), c: L.circleMarker([la, lo], { radius: 4.5, weight: 1, color: '#fff', fillColor: YC(yearOf(m0)), fillOpacity: .95 }) }));
    const lay = L.layerGroup().addTo(map);
    stepper('#st-year', null, 0, () => {
      const y = +$('#st-year').value; $('#st-out').textContent = y; lay.clearLayers();
      let n = 0; mk.forEach(s => { if (s.y0 <= y && s.y1 >= y) { s.c.setStyle({ fillColor: s.y0 === y && y > 2016 ? C.heat : YC(s.y0) }); s.c.addTo(lay); n++; } });
      set('#st-key', `<span><b>${n}</b>&nbsp;stations active in ${y}</span><span><i style="background:${C.heat};height:9px;width:9px;border-radius:50%"></i>opened that year</span>` + [[2016, '2016–18'], [2019, '2019–22'], [2023, '2023–26']].map(([v, l]) => `<span><i style="background:${YC(v)};height:9px;width:9px;border-radius:50%"></i>opened ${l}</span>`).join(''));
    }, '#st-play', 800);
  });
  whenVisible($('#fac-map'), () => {
    const map = L.map('fac-map', { scrollWheelZoom: false, preferCanvas: true }).setView([39.955, -75.17], 13); tiles().addTo(map);
    const r = L.canvas({ padding: .3 });
    Object.entries(X.fac).forEach(([k, list]) => list.forEach(c => L.polyline(pairs(c), { renderer: r, color: (FAC[k] || ['', '#888'])[1], weight: k === 'protected' || k === 'trail' ? 3 : 2.2, opacity: .95 }).addTo(map)));
    set('#fac-key', Object.entries(FAC).map(([k, [n, c]]) => `<span><i style="background:${c}"></i>${n}</span>`).join(''));
  });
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
  pick.value = M.trips.length > 1 ? '1' : '0';
  pick.onchange = () => draw(+pick.value);
  draw(+pick.value);
}));

load('routes').then(R => {
  const ex = R.ods.find(o => o.o === '3475' && o.d === '3051');
  if (ex) {
    const c = ex.cl[0], s = ex.sp;
    set('#ex-trips', fmt(ex.indego));
    set('#ex-sp-h', `Shortest legal route · ${fmt(s.len)} m`); set('#ex-sp', `${pct(s.fac)} bike facility · ${pct(s.ts)} tree shade`);
    set('#ex-cl-h', `Most common recorded route · ${fmt(c.len)} m · ${pct(c.share)} of riders`); set('#ex-cl', `${pct(c.fac)} bike facility · ${pct(c.ts)} tree shade`);
  }
  whenVisible($('#rx-map'), () => {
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
      const rows = [['Bike facility', c.fac, s.fac], ['Arterial, no facility', c.art, s.art], ['Tree shade, July day', c.ts, s.ts]];
      set('#rx-bars', `<div class="small">Route ${sel + 1} <span style="color:${C.rwgps}">■</span> vs shortest <span style="color:${C.alt}">■</span></div>` + rows.map(([n, a, b]) => `<div class="row"><span>${n}</span><div class="t"><i style="width:${(a || 0) * 100}%;background:${C.rwgps}"></i></div><span class="v">${pct(a)}</span></div><div class="row"><span></span><div class="t"><i style="width:${(b || 0) * 100}%;background:${C.alt}"></i></div><span class="v">${pct(b)}</span></div>`).join(''));
    };
    pick.onchange = () => { sel = 0; draw(+pick.value); };
    draw(def.i);
  });
});

/* ---------------------------------------------------------------- tree shade, route choice, planting */
const TS = [[5, '#f1ede2'], [15, '#cfe0b8'], [30, '#93c27c'], [50, '#4f9447'], [101, '#1d5c27']];
const tsColor = v => TS.find(([t]) => v < t)[1];

Promise.all([load('pilots'), load('layers')]).then(([P, Ly]) => {
  const T = P.tree, r3 = P.rq3, hours = T.hours;
  const sunAt = h => T.sun_jul.find(s => s.hour === h);

  /* ---- side-view diagram: the sun is on the right, the street lies on the shadow side of the tree */
  (() => {
    const svg = $('#ts-diag'); if (!svg) return;
    const s = 15, gy = 250, xt = 540, Ht = 14, Hb = 4.5, rc = 3.2, pts = [2, 4.5, 7, 9.5, 12];
    const X = m => xt - m * s, Y = m => gy - m * s, cl = v => Math.max(8, Math.min(612, v));
    const draw = h => {
      const el0 = sunAt(h).elevation, t = Math.tan(el0 * Math.PI / 180), ux = Math.cos(el0 * Math.PI / 180), uy = Math.sin(el0 * Math.PI / 180);
      const lo = Hb / t - rc, hi = Ht / t + rc;                      // cast shadow of the crown, metres from the trunk
      const shaded = d => d <= rc || (d >= lo && d <= hi);
      svg.innerHTML = '';
      el('rect', { x: 0, y: 0, width: 620, height: 300, fill: '#f7f9fb', rx: 10 }, svg);
      el('rect', { x: X(13.5), y: gy, width: X(.5) - X(13.5), height: 12, fill: '#dfe4e9' }, svg);
      el('line', { x1: 8, y1: gy, x2: 612, y2: gy, stroke: '#8796a5', 'stroke-width': 1.5 }, svg);
      [[0, -rc], [Math.max(lo, rc), Math.min(hi, 40)]].forEach(([d0, d1]) => { if (d1 > d0) el('rect', { x: cl(X(d1)), y: gy - 5, width: cl(X(d0 === 0 ? -rc : d0)) - cl(X(d1)), height: 5, fill: '#1f4e4a', opacity: .5 }, svg); });
      // rays from the sun grazing the crown top (far end of the shadow) and the crown base (near end)
      [hi, lo].forEach(d => {
        const x0 = X(d); let xa = x0, ya = gy;
        if (xa < 8) { ya = gy - (8 - x0) * t; xa = 8; }
        let xb = 612, yb = gy - (612 - x0) * t;
        if (yb < 8) { yb = 8; xb = x0 + (gy - 8) / t; }
        if (ya > 8) el('line', { x1: xa, y1: ya, x2: xb, y2: yb, stroke: '#e0a33a', 'stroke-width': 1.4, 'stroke-dasharray': '5 4' }, svg);
      });
      el('rect', { x: X(.25), y: Y(Hb), width: .5 * s, height: Hb * s, fill: '#7a5a3c' }, svg);
      el('ellipse', { cx: X(0), cy: Y((Ht + Hb) / 2), rx: rc * s, ry: (Ht - Hb) / 2 * s, fill: '#68a058', opacity: .95 }, svg);
      let n = 0;
      pts.forEach(p => { const on = shaded(p); n += on; el('circle', { cx: X(p), cy: gy + 6, r: 6, fill: on ? '#1f4e4a' : '#fff', stroke: on ? '#1f4e4a' : C.heat, 'stroke-width': 2 }, svg); });
      el('circle', { cx: 596, cy: Math.max(24, Y(Ht) - (596 - X(0)) * t), r: 12, fill: '#f2b233' }, svg);
      text(svg, 586, Math.max(24, Y(Ht) - (596 - X(0)) * t) + 30, `sun ${el0.toFixed(0)}°`, { style: 'font:600 13px var(--sans);fill:#8a5a00', 'text-anchor': 'middle' });
      text(svg, X(rc) - 8, Y(Ht) + 18, `tree, ${Ht} m`, { style: 'font:600 13px var(--sans);fill:#3f6e34', 'text-anchor': 'end' });
      text(svg, 14, gy + 36, `5 sample points across the street · ${n} shaded → tree shade ${n} / 5 × 0.8 = ${Math.round(n / 5 * 80)}%`, { style: 'font:13px var(--sans);fill:#24384a' });
      text(svg, 14, 24, 'Side view across the street', { style: 'font:12.5px var(--sans);fill:#55697c' });
    };
    $$('#ts-diag-tabs button').forEach(b => b.onclick = () => { $$('#ts-diag-tabs button').forEach(x => x.setAttribute('aria-pressed', String(x === b))); draw(+b.dataset.h); });
    draw(13);
  })();

  /* ---- July day frames */
  stepper('#ts-range', null, 0, k => {
    const h = hours[k], s = sunAt(h);
    $('#ts-img').src = `assets/treeshade/jul15_${String(h).padStart(2, '0')}.webp`;
    $('#ts-time').textContent = hh(h);
    set('#ts-sun', `${hh(h)} · sun ${s.elevation.toFixed(0)}° high, from ${s.azimuth.toFixed(0)}°`);
  }, '#ts-play', 900);
  hours.forEach(h => { const i = new Image(); i.src = `assets/treeshade/jul15_${String(h).padStart(2, '0')}.webp`; });
  lineChart($('#ch-tshour'), { title: 'Tree shade on the street network, 15 July', note: 'Share of sunlight blocked by trees, all segments weighted by length.', h: 260, x: hours, xfmt: hh, xticks: [7, 10, 13, 16, 19].map(h => [h, hh(h)]), yfmt: v => pct(v), ymax: .4,
    series: [{ name: 'Street network', color: C.canopy, values: T.network_by_hour, width: 2.6 }] });
  const V = T.validation;
  set('#tv-n', fmt(V.cells)); set('#tv-meta', V.meta_median.toFixed(1)); set('#tv-lidar', V.lidar_median.toFixed(1)); set('#tv-mae', V.mae_lidar_ge2.toFixed(1));

  /* ---- 4.1 shade on trips */
  const hp = r3.hour_profile;
  set('#a1-obs', pct(r3.share_observed_routes));
  set('#ts-kpis', kp(pct(r3.tree_shade_day_trip_km), 'tree shade along daytime trips, weighted by trip-km') + kp(pct(r3.tree_shade_hot_trip_km), 'along trips in hot hours (≥ 30 °C)'));
  lineChart($('#ch-tstrip'), { title: 'Tree shade by departure hour', note: 'Indego trips (trip-km weighted, June–August) vs the whole network (15 July).', h: 260, x: hp.hour, xfmt: hh, xticks: [7, 10, 13, 16, 19].map(h => [h, hh(h)]), yfmt: v => pct(v), ymax: .4,
    series: [{ name: 'Indego trips', color: C.indego, values: hp.shaded, width: 2.6 }, { name: 'Street network', color: C.canopy, values: T.network_by_hour }] });
  const mid = hp.shaded[hp.hour.indexOf(13)], am = hp.shaded[0];
  set('#concl-shade', `Tree shade along bike-share trips falls from ${pct(am)} at 7:30 to ${pct(mid)} at 13:30, the hottest part of the day.`);

  /* ---- 4.3 route choice */
  const r2 = P.rq2, s2 = r2.summary, D = s2.designs;
  set('#rq2-n', fmt(D.main.fits.M3.n)); set('#rq2-r', fmt(D.main.fits.M3.riders));
  set('#rq2-n-obs', fmt(D.observed.fits.M3.n));
  set('#rq2-cover', pct(s2.generator_coverage.any_generated));
  const w = d => D[d].fits.M1.wtp_m_per_10pp.fac_share[0];
  const ws = ['main', 'observed'].map(w).sort((a, b) => a - b);
  set('#rq2-wtp', `${fmt(Math.round(ws[0] / 10) * 10)}–${fmt(Math.round(ws[1] / 10) * 10)} m`);
  const dn = { main: ['Main: observed + generated', C.rwgps], observed: ['Observed routes only', C.grey] };
  const coef = (d, m, t) => r2.coef.find(c => c.design === d && c.model === m && c.term === t);
  const terms = [['M1', 'len_km', 'Length (per km)', 1], ['M1', 'fac_share', 'Bike facility', .1], ['M1', 'art_nofac_share', 'Arterial, no facility', .1],
    ['M3', 'tree_t', 'Tree shade', .1], ['M3', 'tree_t_hot', 'Tree shade × hot hour', .1]];
  forest($('#ch-rq2'), {
    title: 'Effect on route utility (per +10 percentage points; length per km)', note: 'Coefficients with 95% CI, standard errors clustered by rider. Positive = more likely to be chosen.',
    rows: terms.map(t => t[2]), xfmt: v => v.toFixed(1), labelW: 170,
    groups: Object.entries(dn).map(([k, [n, c]]) => ({ name: n, color: c, values: terms.map(([m, t, , sc]) => { const x = coef(k, m, t); return x ? [x.coef * sc, x.se * sc] : null; }) })),
  });
  const ds = Object.keys(dn), hz = ds.map(d => coef(d, 'M3', 'tree_t_hot'));
  if (hz.every(Boolean)) {
    const positive = hz.every(c => c.coef > 0);
    const significant = hz.filter(c => c.z > 1.96).length;
    const significance = [
      'The shade × hot hour interaction is statistically uncertain in both.',
      'The shade × hot hour interaction is significant at the 5% level in one model.',
      'The shade × hot hour interaction is significant at the 5% level in both.',
    ];
    set('#rq2-hot-take', positive
      ? `Tree shade has a stronger association with route choice during hot hours in both models. ${significance[significant]}`
      : 'Tree shade × hot hour: ' + hz.map((c, i) => `${dn[ds[i]][0]} ${c.coef.toFixed(2)} (z ${c.z.toFixed(1)})`).join(', ') + '.');
  }

  /* ---- 4.4 planting */
  const A = r3.A, B = r3.B;
  set('#rq3-hot', pct(r3.hot_daytime_trip_share));
  set('#rq3-plant-km', fmt(A.km));
  set('#rq3-plant-cover', pct(A.cover_target));
  set('#rq3-plant-block', pct(1 - r3.tau));
  set('#rq3-plant-shade', pct(A.cover_target * (1 - r3.tau)));
  set('#rq3-a', `<strong>Result.</strong> With routes fixed, shade across hot-hour trip distance rises from <b>${pct(r3.tree_shade_hot_trip_km)}</b> to <b>${pct(A.tree_shade_hot_after)}</b>. An estimated <b>${pct(A.share_trips_touching)}</b> of all summer trips use at least one selected segment.`);
  set('#rq3-b', `<strong>Result.</strong> A qualifying route exists for <b>${pct(B.share_hot_trips_shadier)}</b> of the hot daytime trips evaluated. The median gain is <b>${Math.round(B.shade_gain_median * 100)} percentage points</b> of shade for <b>${pct(B.len_ratio_median - 1)} more distance</b>.`);
  set('#concl-plant', `Planting on ${A.km} km of streets raises estimated shade along hot-hour trip distance from ${pct(r3.tree_shade_hot_trip_km)} to ${pct(A.tree_shade_hot_after)}. About ${pct(A.share_trips_touching)} of all summer trips use at least one selected segment.`);

  layers(Ly);
});

function layers(Ly) {
  const cols = Object.fromEntries(Ly.cols.map((c, i) => [c, i]));
  const rows = Ly.rows.map(r => ({ id: r[cols.edge_id], ts: r[cols.tree_jul], sun: r[cols.unshaded_hot], plant: r[cols.picked], link: r[cols.link] }));
  const geo = id => pairs(Ly.edges[id]);
  const renderer = () => L.canvas({ padding: .3 });
  const hours = Ly.hours;

  const loaded = rows.filter(e => e.sun > 0).map(e => e.sun).sort((a, b) => a - b);
  const q = p => loaded[Math.floor(p * (loaded.length - 1))], qs = [q(.5), q(.8), q(.95)];
  const ramp = ['#f4dcc0', '#e6a96a', '#c8620a', '#7a3505'], lc = v => ramp[qs.filter(t => v > t).length];
  whenVisible($('#ts-map'), () => {
    const map = L.map('ts-map', { scrollWheelZoom: false, preferCanvas: true }).setView([39.952, -75.168], 14); tiles().addTo(map);
    const r = renderer(), lines = rows.map(e => ({ e, pl: L.polyline(geo(e.id), { renderer: r, weight: 2.2, opacity: .95 }) }));
    const lay = L.layerGroup().addTo(map);
    let mode = 'shade', k = +$('#ts-map-range').value;
    const draw = () => {
      lay.clearLayers();
      $('#ts-hour-ctl').style.visibility = mode === 'shade' ? 'visible' : 'hidden';
      if (mode === 'shade') {
        lines.forEach(({ e, pl }) => { const v = e.ts[k]; pl.setStyle({ color: tsColor(v), weight: v >= 30 ? 3.2 : 2.2 }); pl.addTo(lay); });
        set('#ts-key', TS.map(([t, c], i) => `<span><i style="background:${c};height:7px"></i>${i ? TS[i - 1][0] : 0}–${t > 100 ? 100 : t}%</span>`).join('') + `<span class="small">sunlight blocked by trees, 15 July ${hh(hours[k])}</span>`);
      } else {
        lines.forEach(({ e, pl }) => { if (e.sun > 0) { pl.setStyle({ color: lc(e.sun), weight: 1.5 + qs.filter(t => e.sun > t).length }); pl.addTo(lay); } });
        set('#ts-key', ramp.map((c, i) => `<span><i style="background:${c};height:7px"></i>${['up to median', 'to 80th pct', 'to 95th pct', 'top 5%'][i]}</span>`).join('') + '<span class="small">trip-km without tree shade in hot hours, summer 2026</span>');
      }
    };
    stepper('#ts-map-range', null, 0, v => { k = v; $('#ts-map-time').textContent = hh(hours[k]); draw(); });
    $$('#ts-map-tabs button').forEach(b => b.onclick = () => { $$('#ts-map-tabs button').forEach(x => x.setAttribute('aria-pressed', String(x === b))); mode = b.dataset.k; draw(); });
  });

  const scenarioButtons = $$('#rq3-tabs button');
  const scenarioPanels = $$('#s-plan [data-scenario]');
  let scenario = 'plant', drawScenarioMap;
  const selectScenario = k => {
    scenario = k;
    scenarioButtons.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.k === k)));
    scenarioPanels.forEach(panel => { panel.hidden = panel.dataset.scenario !== k; });
    $('#rq3-map').setAttribute('aria-label', k === 'plant' ? 'Street tree planting priorities' : 'Bike facility gaps on shadier routes');
    set('#rq3-key', k === 'plant'
      ? '<span><i style="background:#1d5c27"></i>Selected segments for tree planting</span><span class="small">Grey: other segments used by hot daytime trips</span>'
      : `<span><i style="background:${C.alt}"></i>Streets on qualifying routes without a bike facility in the riding direction</span>`);
    drawScenarioMap?.(k);
  };
  scenarioButtons.forEach(b => b.onclick = () => selectScenario(b.dataset.k));
  selectScenario(scenario);
  whenVisible($('#rq3-map'), () => {
    const map = L.map('rq3-map', { scrollWheelZoom: false, preferCanvas: true }).setView([39.95, -75.168], 14); tiles().addTo(map);
    const r = renderer(), layer = L.layerGroup().addTo(map);
    drawScenarioMap = k => {
      const planting = k === 'plant';
      const highlightColor = planting ? '#1d5c27' : C.alt;
      const highlightWidth = planting ? 5.5 : 4.5;
      layer.clearLayers();
      rows.forEach(e => {
        const highlighted = planting ? e.plant : e.link;
        if (e.sun <= 0 && !highlighted) return;
        L.polyline(geo(e.id), {
          renderer: r, color: highlighted ? highlightColor : '#cdd5dc',
          weight: highlighted ? highlightWidth : 1.5, opacity: highlighted ? 1 : .7,
        }).addTo(layer);
      });
    };
    drawScenarioMap(scenario);
  });

  whenVisible($('#gen-map'), () => {
    const G = Ly.gen; if (!G) return;
    const map = L.map('gen-map', { scrollWheelZoom: false }).setView([39.968, -75.18], 16); tiles().addTo(map);
    const layer = L.layerGroup().addTo(map);
    const steps = [
      { label: 'Observed routes', note: 'Recorded corridors for this station pair.', matches: a => a.kind === 'observed' },
      ...G.alts.filter(a => a.kind !== 'observed').map(a => ({
        label: a.kind === 'shortest' ? 'Shortest' : `Round ${a.it}`,
        note: a.kind === 'shortest'
          ? 'Search costs are the actual segment lengths.'
          : `Round ${a.it} uses the accumulated penalties and the same start and end nodes.`,
        matches: candidate => candidate === a,
      })),
    ];
    let k = 0;
    const name = a => (a.kind === 'observed' ? `Observed (${a.n >= 3 ? a.n : '< 3'} riders)` : a.kind === 'shortest' ? 'Generated · shortest' : `Generated · penalty ${a.it}`) + (a.dup ? ' <span class="note">same as an observed route, not added</span>' : '');
    const draw = () => {
      layer.clearLayers(); const all = [];
      G.alts.forEach(a => {
        if (!a.e || !steps.slice(0, k + 1).some(s => s.matches(a))) return;
        const cur = steps[k].matches(a);
        all.push(L.polyline(a.e.filter(e => Ly.edges[e]).map(geo), a.kind === 'observed' ? { color: C.rwgps, weight: 4 + Math.min(8, a.n / 5), opacity: cur ? .95 : .45 } : { color: C.alt, weight: cur ? 6 : 3.5, dashArray: '8 6', opacity: cur ? 1 : .55 }).addTo(layer));
      });
      [G.o, G.d].forEach(s => { const p = Ly.stations[s]; if (p) L.circleMarker([p[0], p[1]], { radius: 8, color: '#fff', weight: 2, fillColor: C.indego, fillOpacity: 1 }).bindTooltip(p[2]).addTo(layer); });
      if (all.length) map.fitBounds(L.featureGroup(all).getBounds(), { padding: [30, 30] });
      $$('#gen-steps button').forEach((b, i) => b.setAttribute('aria-pressed', String(i === k)));
      $('#gen-note').textContent = `${steps[k].note} Only rounds that produced a route passing the screen are shown.`;
      set('#gen-table', '<thead><tr><th>Route</th><th class="n">Actual m</th><th class="n">Facility</th><th class="n">Tree shade</th></tr></thead><tbody>' + G.alts.filter((a, i) => a.kind !== 'observed' || i < 2).map(a => `<tr class="${steps[k].matches(a) ? 'hl' : ''}"><td><span style="color:${a.kind === 'observed' ? C.rwgps : C.alt}">■</span> ${name(a)}</td><td class="n">${fmt(a.len)}</td><td class="n">${pct(a.fac)}</td><td class="n">${pct(a.ts)}</td></tr>`).join('') + '</tbody>');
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
