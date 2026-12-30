// Animated scenes for the maintenance screen: one of nine, picked at random, seven palettes.
// Ported from the "Server off" page of Chess AI. Loaded by server-status.js only when needed.
export function mountScene(root) {
let stopped = false;
const life = new AbortController();
const listen = (type, fn) => addEventListener(type, fn, { signal: life.signal });
const TAU = Math.PI * 2, cvs = root.querySelector('canvas'), ctx = cvs.getContext('2d', { alpha: false });
const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
const lerp = (a, b, k) => a + (b - a) * k, clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
function rng(seed) {
  return () => {
    seed = (seed + 0x6D2B79F5) | 0;
    let x = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    x = (x + Math.imul(x ^ (x >>> 7), 61 | x)) ^ x;
    return ((x ^ (x >>> 14)) >>> 0) / 4294967296;
  };
}
const canvas = (w, h) => { const c = document.createElement('canvas'); c.width = Math.max(1, Math.ceil(w)); c.height = Math.max(1, Math.ceil(h)); return c; };
const env = (t, start, len) => (t - start >= 0 && t - start < len ? Math.sin(Math.PI * (t - start) / len) ** 2 : 0);

// ---- palettes: every colour comes from P (theme chosen bottom-left) ----
const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const mix = (a, b, k) => a.map((v, i) => Math.round(v + (b[i] - v) * k));
const str = a => a.join(',');
const THEMES = [
  { id: 'orig', name: 'Gốc' },
  { id: 'angel', name: "Angel's Breath", bg: '#e7e4d6', ink: '#4f5670', acc: '#c9a85c', soft: '#f6f3ea', glow: '#efe1b4', vig: 'rgba(90,85,80,.22)',
    tones: ['#ab9b8e', '#8690a2', '#d2c296', '#bdd1d3', '#e0decd', '#c8b98a'] },
  { id: 'iris', name: 'Iridescent', bg: '#eceffb', ink: '#4d5c9e', acc: '#8f7cf0', soft: '#fbfaff', glow: '#dccfff', vig: 'rgba(80,90,150,.18)',
    tones: ['#abc0f6', '#c7d6f7', '#d5d9f2', '#e4e2f8', '#e1edf6', '#d8c4f0'] },
  { id: 'frost', name: 'Frost', bg: '#e8f3fe', ink: '#34587a', acc: '#5f8fbf', soft: '#f8fbff', glow: '#cfe3f7', vig: 'rgba(40,70,110,.2)',
    tones: ['#e8f3fe', '#cedeef', '#b3c8e0', '#91afcb', '#789cbb'] },
  { id: 'white', name: 'White', bg: '#f0f2f4', ink: '#5d6b84', acc: '#8fa6cf', soft: '#ffffff', glow: '#e3edf8', vig: 'rgba(70,80,100,.14)',
    tones: ['#c1cbda', '#dde9f4', '#eef4fa', '#b7c3d6', '#d3dcea'] },
  { id: 'snow', name: 'Snow Light', bg: '#d6dee6', ink: '#26404f', acc: '#3f9bb5', soft: '#f1f5f8', glow: '#ffffff', vig: 'rgba(30,50,65,.24)',
    tones: ['#53768c', '#4b90a5', '#95b0bb', '#a7adb2', '#ced7e0'] },
  { id: 'lantern', name: 'Lantern Night', bg: '#1c0f0d', ink: '#fbe9d7', acc: '#f78358', soft: '#331e1a', glow: '#ffeeb0', vig: 'rgba(0,0,0,.42)',
    tones: ['#f78358', '#f59c6a', '#ffeeb0', '#b24d37'] },
];
let P = null;
function palette(o, scene) {
  const p = { ...o, inkC: hex(o.ink), bgC: hex(o.bg), accC: hex(o.acc), softC: hex(o.soft) };
  p.INK = str(p.inkC); p.ACC = str(p.accC); p.GLOW = str(hex(o.glow)); p.SOFT = str(p.softC);
  p.TC = o.tones.map(hex); p.T = p.TC.map(str);
  p.parts = scene.parts(p);
  return p;
}

// ---- parallax input: mouse / device tilt, idle drift otherwise ----
let W = 0, H = 0, RW = 0, RH = 0, FS = 1, OX = 0, OY = 0, DPR = 1, Q = 1, px = 0, py = 0, tx = 0, ty = 0, lastMove = -1e9;
listen('pointermove', e => { tx = e.clientX / RW * 2 - 1; ty = e.clientY / RH * 2 - 1; lastMove = performance.now(); });
// Camera pan (tablet/phone): tilt or turn the device and the view pans like a handheld camera.
// The rest pose re-centres slowly, so any way of holding the device works.
let gyro = false, gx0 = null, gy0 = 0, gT = 0, gPrev = null, rate = false, rH = 0, rV = 0, rT = 0;
const screenAxes = (h, v) => {
  const a0 = (screen.orientation && screen.orientation.angle) ?? window.orientation ?? 0, ang = ((a0 % 360) + 360) % 360;
  return ang === 90 ? [v, -h] : ang === 270 ? [-v, h] : ang === 180 ? [-h, -v] : [h, v];
};
// Preferred: the gyroscope itself (rotation speed), integrated into a pan angle. It follows every
// turn of the device 1:1 (left/right AND up/down, however it is held) and leaks back to centre.
listen('devicemotion', e => {
  const r = e.rotationRate;
  if (!r || r.beta == null || r.gamma == null) return;
  const now = performance.now(), dt = rT ? Math.min(.1, (now - rT) / 1000) : 0; rT = now;
  const [h, v] = screenAxes(r.gamma, r.beta), leak = Math.exp(-dt * .35);  // ~3 s re-centre
  rH = clamp(rH * leak + h * dt, -24, 24); rV = clamp(rV * leak + v * dt, -24, 24);
  tx = clamp(rH / 14, -1, 1); ty = clamp(rV / 14, -1, 1);
  if (Math.abs(h) + Math.abs(v) > 4) lastMove = now;
  rate = gyro = true;
});
// Fallback for devices without a gyroscope: tilt angles.
listen('deviceorientation', e => {
  if (rate || e.gamma == null || e.beta == null) return;
  const [x, y] = screenAxes(e.gamma, e.beta);
  const now = performance.now();
  if (gx0 === null) { gx0 = x; gy0 = y; gT = now; }
  const k = 1 - Math.exp(-(now - gT) / 1000 * .22); gT = now;  // ~4.5 s re-centre
  gx0 += (x - gx0) * k; gy0 += (y - gy0) * k;
  tx = clamp((x - gx0) / 15, -1, 1); ty = clamp((y - gy0) / 15, -1, 1);
  if (gPrev && Math.abs(x - gPrev[0]) + Math.abs(y - gPrev[1]) > .12) lastMove = now;
  gPrev = [x, y]; gyro = true;
});
// iOS asks for permission (only on a tap); Android and others just work over HTTPS.
const DOE = window.DeviceOrientationEvent, motionBtn = root.querySelector('.vie-scene-motion');
if (DOE && typeof DOE.requestPermission === 'function' && !still) {
  const iOS = /iP(hone|ad|od)/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  if (iOS) motionBtn.classList.remove('hide');  // other browsers grant it silently on the first tap
  const ask = () => {
    const DME = window.DeviceMotionEvent;
    if (DME && typeof DME.requestPermission === 'function') DME.requestPermission().catch(() => { });
    DOE.requestPermission().then(r => { if (r === 'granted') motionBtn.classList.add('hide'); }).catch(() => { });
    removeEventListener('touchend', ask); removeEventListener('click', ask);
  };
  listen('touchend', ask); listen('click', ask);
  setTimeout(() => motionBtn.classList.add('hide'), 12000);
}

// ---- shared drawing helpers ----
const sprites = new Map();
function sprite(c) {
  let s = sprites.get(c);
  if (s) return s;
  s = canvas(64, 64);
  const g = s.getContext('2d'), gr = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  gr.addColorStop(0, `rgba(${c},1)`); gr.addColorStop(.3, `rgba(${c},.6)`); gr.addColorStop(1, `rgba(${c},0)`);
  g.fillStyle = gr; g.fillRect(0, 0, 64, 64); sprites.set(c, s); return s;
}
function glow(c, x, y, r, a) { if (a <= 0) return; ctx.globalAlpha = Math.min(1, a); ctx.drawImage(sprite(c), x - r, y - r, r * 2, r * 2); ctx.globalAlpha = 1; }
function circle(x, y, r) { ctx.beginPath(); ctx.arc(x, y, Math.max(0, r), 0, TAU); }
function rhombus(x, y, w, h) { ctx.beginPath(); ctx.moveTo(x, y - h / 2); ctx.lineTo(x + w / 2, y); ctx.lineTo(x, y + h / 2); ctx.lineTo(x - w / 2, y); ctx.closePath(); }
function star4(x, y, r, rot) {
  ctx.save(); ctx.translate(x, y); ctx.rotate(rot || 0); const k = r * .16;
  ctx.beginPath(); ctx.moveTo(0, -r);
  ctx.quadraticCurveTo(k, -k, r, 0); ctx.quadraticCurveTo(k, k, 0, r);
  ctx.quadraticCurveTo(-k, k, -r, 0); ctx.quadraticCurveTo(-k, -k, 0, -r);
  ctx.fill(); ctx.restore();
}
// Ornament stars in several designs (ink body, light inner fill, accent heart) so repeated charms differ:
// 0 classic 4-point, 1 eight-point, 2 star in a ring, 3 jewel, 4 sparkle with two satellites, 5 sunburst rose
function charm(x, y, r, kind, lite) {
  const L = lite || P.soft;
  ctx.save(); ctx.translate(x, y);
  if (kind === 1) {
    ctx.fillStyle = P.ink; star4(0, 0, r, 0); star4(0, 0, r * .64, Math.PI / 4);
    ctx.fillStyle = L; star4(0, 0, r * .68, 0); star4(0, 0, r * .4, Math.PI / 4);
    ctx.fillStyle = P.acc; circle(0, 0, r * .12); ctx.fill();
  } else if (kind === 2) {
    ctx.strokeStyle = P.ink; ctx.lineWidth = Math.max(1, r * .06); circle(0, 0, r * .6); ctx.stroke();
    ctx.fillStyle = P.ink; star4(0, 0, r, 0); ctx.fillStyle = L; star4(0, 0, r * .66, 0);
    ctx.fillStyle = P.acc; star4(0, 0, r * .26, Math.PI / 4);
  } else if (kind === 3) {
    ctx.fillStyle = P.ink; rhombus(0, 0, r * .95, r * 1.9); ctx.fill();
    ctx.fillStyle = L; rhombus(0, 0, r * .64, r * 1.42); ctx.fill();
    ctx.fillStyle = P.acc; rhombus(0, 0, r * .26, r * .62); ctx.fill();
    ctx.fillStyle = P.ink; for (const d of [-1, 1]) { circle(d * r * .82, 0, r * .1); ctx.fill(); circle(0, d * r * 1.25, r * .07); ctx.fill(); }
  } else if (kind === 4) {
    ctx.fillStyle = P.ink; star4(0, 0, r, Math.PI / 4 * .2); ctx.fillStyle = L; star4(0, 0, r * .8, Math.PI / 4 * .2);
    ctx.fillStyle = P.acc; circle(0, 0, r * .14); ctx.fill();
    ctx.fillStyle = P.ink; star4(r * .95, -r * .8, r * .24, 0); star4(-r * .78, r * .9, r * .17, 0);
  } else if (kind === 5) {
    ctx.fillStyle = P.ink; ctx.beginPath();
    for (let i = 0; i < 8; i++) {
      const a = i * Math.PI / 4, l = i & 1 ? r * .62 : r, w = r * (i & 1 ? .1 : .13), c = Math.cos(a), s = Math.sin(a);
      ctx.moveTo(-s * w, c * w); ctx.lineTo(c * l, s * l); ctx.lineTo(s * w, -c * w);
    }
    ctx.fill(); circle(0, 0, r * .3); ctx.fill();
    ctx.fillStyle = L; circle(0, 0, r * .21); ctx.fill(); ctx.fillStyle = P.acc; circle(0, 0, r * .1); ctx.fill();
  } else {
    ctx.fillStyle = P.ink; star4(0, 0, r, 0); ctx.fillStyle = L; star4(0, 0, r * .7, 0); ctx.fillStyle = P.acc; star4(0, 0, r * .26, 0);
  }
  ctx.restore();
}
function particles(n, seed) {
  const R = rng(seed);
  return Array.from({ length: n }, () => ({ x: R(), y: R(), z: .25 + R() * 1.55, c: (R() * 12) | 0, ph: R() * TAU, w: .5 + R() }));
}
// Depth particles: near ones (z > 1.35) are big, soft and faint like out-of-focus bokeh.
function drawParticles(ps, t, dt, o) {
  for (const p of ps) {
    p.y -= o.rise * dt * (.35 + .65 * p.z) / H; p.x += o.wind * dt * (.4 + .6 * p.z) / W;
    if (p.y < -.05) p.y += 1.1; if (p.y > 1.05) p.y -= 1.1; if (p.x < -.05) p.x += 1.1; if (p.x > 1.05) p.x -= 1.1;
    const sx = p.x * W + px * p.z * o.par + 10 * Math.sin(t * .4 * p.w + p.ph), sy = p.y * H + py * p.z * o.par * .7;
    const big = p.z > 1.35, r = o.size * p.z * p.z * (big ? 3.4 : 1);
    glow(P.parts[p.c % P.parts.length], sx, sy, r, o.alpha * (big ? .26 : 1) * (.55 + .45 * Math.sin(t * 1.7 * p.w + p.ph)));
  }
}
// Soft light blobs drifting behind every scene.
function aura(t) {
  const m = Math.max(W, H);
  for (let i = 0; i < 3; i++) {
    const x = W * (.5 + .36 * Math.sin(t * .05 * (i + 1) + i * 2.1)), y = H * (.5 + .3 * Math.cos(t * .043 * (i + 1) + i * 1.3));
    glow(i % 2 ? P.ACC : P.GLOW, x, y, m * .42, .14 + .05 * Math.sin(t * .3 + i));
  }
}

// =====================================================================
// Star doodles (sparkles, trails, asterisks, rings) floating around every scene
// =====================================================================
const Doodles = {
  init() {
    const R = rng(77);
    this.list = [[.19, .33], [.86, .2], [.08, .62], [.93, .55], [.83, .9], [.42, .09], [.63, .89], [.31, .8]].map(([x, y], i) => ({
      x: x + (R() - .5) * .04, y: y + (R() - .5) * .04, seed: 1000 + i * 7919, sc: .75 + R() * .45, z: .3 + R() * .9,
      ph: R() * TAU, rot: (R() - .5) * .7, gs: -99, next: 1 + R() * 7, kind: [0, 1, 2, 3, 1, 3, 0, 2][i],
    }));
  },
  star(g, x, y, s) {
    const k = s * .07; g.beginPath(); g.moveTo(x, y - 1.25 * s);
    g.quadraticCurveTo(x + k, y - k, x + .8 * s, y); g.quadraticCurveTo(x + k, y + k, x, y + 1.25 * s);
    g.quadraticCurveTo(x - k, y + k, x - .8 * s, y); g.quadraticCurveTo(x - k, y - k, x, y - 1.25 * s); g.fill();
  },
  // the doodle's main motif: slim star, eight-point star, crescent moon or star in a ring
  head(g, k, x, y, s) {
    if (k === 1) { this.star(g, x, y, s); g.save(); g.translate(x, y); g.rotate(Math.PI / 4); this.star(g, 0, 0, s * .5); g.restore(); }
    else if (k === 2) {
      g.save(); g.beginPath(); g.arc(x, y, s * .85, 0, TAU); g.clip();
      g.beginPath(); g.rect(x - s, y - s, 2 * s, 2 * s); g.arc(x + s * .4, y - s * .24, s * .74, 0, TAU); g.fill('evenodd'); g.restore();
    } else if (k === 3) { this.star(g, x, y, s * .85); g.save(); g.lineWidth = Math.max(1, s * .07); g.beginPath(); g.arc(x, y, s * .58, 0, TAU); g.stroke(); g.restore(); }
    else this.star(g, x, y, s);
  },
  cross(g, x, y, s) { g.lineWidth = .9; g.beginPath(); g.moveTo(x, y - s); g.lineTo(x, y + s); g.moveTo(x - .65 * s, y); g.lineTo(x + .65 * s, y); g.stroke(); this.star(g, x, y, s * .28); },
  aster(g, x, y, r) { g.lineWidth = .9; g.beginPath(); for (let i = 0; i < 3; i++) { const a = i * Math.PI / 3 + .3; g.moveTo(x - Math.cos(a) * r, y - Math.sin(a) * r); g.lineTo(x + Math.cos(a) * r, y + Math.sin(a) * r); } g.stroke(); },
  diamond(g, x, y, s) { g.lineWidth = 1; g.beginPath(); g.moveTo(x, y - s); g.lineTo(x + s * .6, y); g.lineTo(x, y + s); g.lineTo(x - s * .6, y); g.closePath(); g.stroke(); },
  build() { for (const d of this.list) this.one(d); },
  one(d) {
    const R = rng(d.seed), c = canvas(400, 400), g = c.getContext('2d');
    g.scale(2, 2); g.translate(100, 100); g.strokeStyle = g.fillStyle = P.ink; g.lineCap = 'round'; g.lineJoin = 'round';
    const ms = 15 + R() * 12, mx = -42 + R() * 24, my = -48 + R() * 24;
    this.head(g, d.kind, mx, my, ms);
    const ex = mx + 45 + R() * 40, ey = my + 55 + R() * 38, sx = mx + ms * .6, sy = my + ms * .35, qx = ex + 12, qy = my + ms * .2;
    if (d.kind === 2) {
      // the crescent trails a line of shrinking beads instead of a thread
      for (let i = 1; i <= 9; i++) { const u = i / 10, v = 1 - u; g.beginPath(); g.arc(v * v * sx + 2 * v * u * qx + u * u * ex, v * v * sy + 2 * v * u * qy + u * u * ey, 2.4 - i * .17, 0, TAU); g.fill(); }
    } else {
      g.lineWidth = 1.3; g.beginPath(); g.moveTo(sx, sy); g.quadraticCurveTo(qx, qy, ex, ey); g.stroke();
      if (R() < .45) { g.lineWidth = .8; g.beginPath(); g.moveTo(sx + 5, sy + 3); g.quadraticCurveTo(qx + 5, qy + 3, ex + 4, ey + 2); g.stroke(); }
    }
    const end = R();
    if (end < .35) this.cross(g, ex + 6, ey + 12, 12 + R() * 6);
    else if (end < .7) this.star(g, ex + 4, ey + 10, 6 + R() * 2);
    else this.diamond(g, ex + 4, ey + 10, 6);
    const n = 3 + ((R() * 3) | 0);
    for (let i = 0; i < n; i++) {
      const a = R() * TAU, dist = 24 + R() * 46, bx = (R() < .5 ? mx : ex), by = (R() < .5 ? my : ey);
      const x = clamp(bx + Math.cos(a) * dist, -92, 92), y = clamp(by + Math.sin(a) * dist, -92, 92), k = R();
      if (k < .22) this.aster(g, x, y, 4.5);
      else if (k < .42) { g.lineWidth = 1; g.beginPath(); g.arc(x, y, 2.5 + R() * 1.5, 0, TAU); g.stroke(); }
      else if (k < .6) { g.beginPath(); g.arc(x, y, 1.4 + R() * 1.3, 0, TAU); g.fill(); }
      else if (k < .76) { g.lineWidth = .9; g.beginPath(); g.moveTo(x - 4, y); g.lineTo(x + 4, y); g.moveTo(x, y - 4); g.lineTo(x, y + 4); g.stroke(); }
      else if (k < .9) this.star(g, x, y, 4 + R() * 2);
      else this.diamond(g, x, y, 4.5);
    }
    d.img = c; d.mx = mx; d.my = my; d.ms = ms;
  },
  draw(t) {
    const base = clamp(Math.min(W, H) / 900, .55, 1.1);
    for (const d of this.list) {
      if (t > d.next) { d.gs = t; d.next = t + 5 + Math.random() * 9; }
      const e = env(t, d.gs, 2.8);
      const x = d.x * W + px * d.z * 22, y = d.y * H + py * d.z * 16 + 6 * Math.sin(t * .5 + d.ph);
      ctx.save(); ctx.translate(x, y); ctx.rotate(d.rot + .06 * Math.sin(t * .27 + d.ph)); ctx.scale(d.sc * base, d.sc * base);
      glow(P.ACC, d.mx, d.my, d.ms * (2.2 + 2.4 * e), .16 + .6 * e);
      ctx.globalAlpha = .85; ctx.drawImage(d.img, -100, -100, 200, 200); ctx.globalAlpha = 1;
      if (e > .01) {
        ctx.fillStyle = ctx.strokeStyle = P.acc; ctx.globalAlpha = e; this.head(ctx, d.kind, d.mx, d.my, d.ms * (1 + .15 * e)); ctx.globalAlpha = 1;
        glow(P.GLOW, d.mx, d.my, d.ms * .9, e * .9);
      }
      ctx.restore();
    }
  },
};

// =====================================================================
// Scene 1 — golden clockwork (paper, ink, staggered bars, rings, pendants)
// =====================================================================
const S1 = {
  orig: { bg: '#ece5d7', ink: '#2a2c50', acc: '#efbd45', soft: '#f6f1e6', glow: '#ffecbe', vig: 'rgba(96,74,40,.24)',
    tones: ['#f2c14e', '#f6ce68', '#ecd696', '#ccbeda', '#e2c8a0', '#f4c65a'] },
  parts: p => [p.GLOW, p.T[0], p.T[3 % p.T.length], p.SOFT],
  init() {
    const R = rng(11);
    this.bars = Array.from({ length: 27 }, (_, i) => {
      const y = -605 + i * 45, w = 150 + R() * 190, c = 125 * Math.sin(i / 26 * TAU + .35);
      return { y, w, x: c - w / 2 + (R() - .5) * 70, c1: (R() * 6) | 0, c2: (R() * 6) | 0, ph: R() * TAU, amp: 8 + R() * 18, gs: -99, next: .5 + R() * 18 };
    });
    this.sparks = Array.from({ length: 46 }, () => ({ x: (R() - .5) * 1800, y: (R() - .5) * 1300, r: 4 + R() * R() * 24, ph: R() * TAU, w: .5 + R() * 1.4 }));
    this.ticks = Array.from({ length: 64 }, () => ({ x: (R() - .5) * 1600, y: (R() - .5) * 1400, l: 14 + R() * 44, v: 5 + R() * 16, a: .3 + R() * .6 }));
    this.glines = [[-300, -680, -60], [-235, -680, 300], [230, -680, 420], [300, -680, -210], [-345, -200, 560], [352, 120, 600], [-120, 330, 560], [520, -680, 80], [-560, -680, 240]]
      .map(([x, a, b], i) => ({ x, a, b, ph: i * .37 }));
    this.ps = particles(110, 3);
  },
  rebuild() {
    // bars pre-rendered with their soft shadow: no per-frame shadowBlur
    this.k = Math.min(H / 1300, W / 900);
    const rs = Math.max(.4, this.k * DPR), pad = 26;
    for (const b of this.bars) {
      const c = canvas((b.w + pad * 2) * rs, (31 + pad * 2) * rs), g = c.getContext('2d');
      g.scale(rs, rs); g.shadowColor = `rgba(${P.INK},.24)`; g.shadowBlur = 14 * rs; g.shadowOffsetY = 7 * rs;
      const gr = g.createLinearGradient(pad, 0, pad + b.w, 0);
      gr.addColorStop(0, `rgba(${P.T[b.c1 % P.T.length]},.95)`); gr.addColorStop(1, `rgba(${P.T[b.c2 % P.T.length]},.9)`);
      g.fillStyle = gr; g.fillRect(pad, pad, b.w, 31); b.img = c; b.pad = pad;
    }
  },
  clock(x, y, r, t, dir) {
    const ink = P.ink;
    ctx.save(); ctx.translate(x, y); ctx.strokeStyle = ink; ctx.fillStyle = ink;
    ctx.lineWidth = 2; circle(0, 0, r); ctx.stroke();
    ctx.lineWidth = 6; ctx.beginPath(); const a0 = t * .16 * dir; ctx.arc(0, 0, r, a0, a0 + 1.15); ctx.stroke();
    ctx.lineWidth = 2.4; ctx.beginPath();
    for (let i = 0; i < 12; i++) {
      const a = i / 12 * TAU - t * .05 * dir, l = i % 3 ? 7 : 16;
      ctx.moveTo(Math.cos(a) * (r - 4), Math.sin(a) * (r - 4)); ctx.lineTo(Math.cos(a) * (r + l), Math.sin(a) * (r + l));
    }
    ctx.stroke();
    for (let j = 0; j < 3; j++) { const a = t * .42 * dir + j * 2.1; circle(Math.cos(a) * r, Math.sin(a) * r, j ? 5 : 8); ctx.fill(); }
    ctx.save(); ctx.rotate(-.62 * dir); ctx.lineWidth = 1.4; ctx.beginPath(); ctx.ellipse(0, 0, r * .96, r * .36, 0, 0, TAU); ctx.stroke();
    for (let j = 0; j < 4; j++) { const a = t * .7 * dir + j * TAU / 4; circle(Math.cos(a) * r * .96, Math.sin(a) * r * .36, 4.5); ctx.fill(); }
    ctx.restore();
    ctx.save(); ctx.rotate(t * .11 * dir + .8); ctx.lineWidth = 3.2;
    ctx.beginPath(); ctx.moveTo(-r * 1.08, 0); ctx.lineTo(r * 1.08, 0); ctx.stroke();
    rhombus(r * 1.12, 0, 34, 10); ctx.fill(); rhombus(-r * 1.12, 0, 26, 9); ctx.fill();
    ctx.lineWidth = 2; for (const k of [-.5, .5]) { rhombus(r * k, 0, 18, 18); ctx.fillStyle = P.bg; ctx.fill(); ctx.stroke(); ctx.fillStyle = ink; }
    ctx.restore();
    star4(0, 0, 26, t * .2 * dir); ctx.fillStyle = P.acc; star4(0, 0, 9, -t * .3);
    ctx.restore();
  },
  ring(t, front) {
    const ink = P.ink, y0 = 70, a0 = front ? 0 : Math.PI, a1 = front ? Math.PI : TAU;
    ctx.strokeStyle = ink; ctx.lineCap = 'round';
    ctx.lineWidth = 18; ctx.beginPath(); ctx.ellipse(0, y0, 318, 60, 0, a0, a1); ctx.stroke();
    ctx.lineWidth = 11; ctx.beginPath(); ctx.ellipse(0, y0, 205, 35, 0, a0, a1); ctx.stroke();
    ctx.strokeStyle = P.acc; ctx.lineWidth = 2.2; ctx.setLineDash([10, 9]); ctx.lineDashOffset = -t * 30;
    ctx.beginPath(); ctx.ellipse(0, y0, 262, 47, 0, a0, a1); ctx.stroke(); ctx.setLineDash([]); ctx.lineCap = 'butt';
    for (let i = 0; i < 20; i++) {
      const a = i / 20 * TAU + t * .22, s = Math.sin(a);
      if ((s > 0) !== front) continue;
      const x = 318 * Math.cos(a), y = y0 + 60 * s, sc = .72 + .28 * s;
      ctx.fillStyle = ink; ctx.strokeStyle = ink;
      if (i % 5 === 0) { ctx.fillStyle = P.soft; circle(x, y - 16 * sc, 9 * sc); ctx.fill(); ctx.lineWidth = 3; ctx.stroke(); }
      else ctx.fillRect(x - 2.5 * sc, y - 38 * sc, 5 * sc, 26 * sc);
    }
    for (let i = 0; i < 14; i++) {
      const a = i / 14 * TAU - t * .35, s = Math.sin(a);
      if ((s > 0) !== front) continue;
      ctx.fillStyle = ink; ctx.fillRect(205 * Math.cos(a) - 2, y0 + 35 * s - 24, 4, 15);
    }
  },
  pendant(x, y, len, kind, swing, sc, t) {
    const ink = P.ink;
    ctx.save(); ctx.translate(x, y); ctx.rotate(swing); ctx.scale(sc, sc);
    ctx.strokeStyle = ink; ctx.fillStyle = ink; ctx.lineWidth = 2.5;
    ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(0, len); ctx.stroke(); ctx.translate(0, len);
    if (kind === 0) {
      ctx.lineWidth = 3; circle(-7, 4, 6); ctx.stroke(); circle(7, 4, 6); ctx.stroke();
      ctx.beginPath(); ctx.ellipse(0, 42, 15, 28, 0, 0, TAU); ctx.fillStyle = P.soft; ctx.fill(); ctx.stroke();
      ctx.fillStyle = ink; star4(0, 42, 10, 0); rhombus(0, 112, 10, 74); ctx.fill();
    } else if (kind === 1) {
      rhombus(0, 10, 14, 22); ctx.stroke(); circle(0, 34, 6); ctx.fill(); rhombus(0, 82, 8, 62); ctx.fill();
    } else {
      circle(0, 26, 24); ctx.fillStyle = P.soft; ctx.fill(); ctx.lineWidth = 3; ctx.stroke();
      ctx.fillStyle = ink; star4(0, 26, 13, t * .5); rhombus(0, 90, 10, 72); ctx.fill();
    }
    ctx.restore();
  },
  pendants(t, front) {
    const list = front ? [[2.75, 175, 0], [2.32, 120, 1], [.42, 120, 2], [.98, 92, 1]] : [[3.7, 90, 1], [5.75, 110, 2]];
    list.forEach(([a, len, kind], i) => {
      this.pendant(318 * Math.cos(a), 70 + 60 * Math.sin(a), len, kind, .07 * Math.sin(t * 1.1 + i * 1.7), front ? 1 : .7, t);
    });
  },
  axis(t) {
    const ink = P.ink; ctx.fillStyle = ink; ctx.fillRect(-3.5, -700, 7, 1400);
    for (const y of [-410, 450]) {
      ctx.strokeStyle = ink; ctx.lineWidth = 4; rhombus(0, y, 36, 96); ctx.fillStyle = P.bg; ctx.fill(); ctx.stroke();
      ctx.fillStyle = ink; rhombus(0, y, 14, 40); ctx.fill();
      ctx.globalAlpha = .55 + .45 * Math.sin(t * 1.3 + y); ctx.strokeStyle = P.acc;
      ctx.lineWidth = 2.6; ctx.beginPath(); ctx.ellipse(0, y - 6, 88, 12, 0, 0, TAU); ctx.stroke();
      ctx.lineWidth = 1.4; ctx.setLineDash([5, 6]); ctx.lineDashOffset = t * 25; ctx.beginPath(); ctx.ellipse(0, y - 6, 70, 8, 0, 0, TAU); ctx.stroke();
      ctx.setLineDash([]); ctx.globalAlpha = 1;
    }
    glow(P.ACC, 0, ((t * 170) % 1400) - 700, 44, .95);
    glow(P.ACC, 0, ((t * 170 + 700) % 1400) - 700, 30, .7);
  },
  oval(t) {
    const ink = P.ink;
    glow(P.ACC, 0, -10, 110, .5 + .25 * Math.sin(t * 1.5));
    ctx.strokeStyle = ink; ctx.lineWidth = 5; ctx.beginPath(); ctx.ellipse(0, -10, 25, 52, 0, 0, TAU); ctx.fillStyle = P.soft; ctx.fill(); ctx.stroke();
    ctx.fillStyle = P.acc; star4(0, -10, 20 + 3 * Math.sin(t * 2), 0);
    ctx.lineWidth = 3.5; circle(-10, -74, 8); ctx.stroke(); circle(10, -74, 8); ctx.stroke();
    ctx.fillStyle = ink; rhombus(0, -102, 12, 42); ctx.fill(); rhombus(0, 54, 10, 30); ctx.fill();
  },
  draw(t, dt) {
    const k = this.k, cx = W / 2, cy = H / 2, ink = P.ink, gold = P.acc;
    const L = (d, fn) => { ctx.save(); ctx.translate(cx + px * d * 38, cy + py * d * 26); ctx.scale(k, k); fn(); ctx.restore(); };
    glow(P.GLOW, cx - px * 20, cy - 60, Math.max(W, H) * .62, .55);
    L(.15, () => {
      ctx.strokeStyle = `rgba(${P.INK},.55)`; ctx.lineWidth = 1.6; ctx.setLineDash([2, 7]);
      ctx.lineDashOffset = -t * 12; circle(60, 250, 265); ctx.stroke();
      ctx.lineDashOffset = t * 10; circle(-60, -150, 210); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = ink;
      for (const m of this.ticks) { m.y += m.v * dt; if (m.y > 700) m.y -= 1400; ctx.globalAlpha = m.a; ctx.fillRect(m.x - 2.5, m.y, 5, m.l); }
      ctx.globalAlpha = 1; ctx.strokeStyle = gold; ctx.fillStyle = gold;
      ctx.lineWidth = 3; ctx.beginPath(); for (const g of this.glines) { ctx.moveTo(g.x, g.a); ctx.lineTo(g.x, g.b); } ctx.stroke();
      ctx.lineWidth = 1.2; ctx.setLineDash([2, 5]); ctx.beginPath(); for (const g of this.glines) { ctx.moveTo(g.x, g.b); ctx.lineTo(g.x, g.b + 130); } ctx.stroke(); ctx.setLineDash([]);
      for (const g of this.glines) { star4(g.x, g.b + 144, 10 + 3 * Math.sin(t * 2 + g.ph * 9), 0); glow(P.ACC, g.x, lerp(g.a, g.b, (t * .22 + g.ph) % 1), 26, .95); }
    });
    L(.4, () => { this.clock(-150, -330, 145, t, 1); this.clock(170, 420, 145, t, -1); });
    L(.7, () => {
      const sweep = ((t * 140) % 1700) - 850;
      for (const b of this.bars) { b.cx = b.x + b.amp * Math.sin(t * .4 + b.ph); ctx.drawImage(b.img, b.cx - b.pad, b.y - b.pad, b.w + b.pad * 2, 31 + b.pad * 2); }
      for (const b of this.bars) {
        const x = b.cx, near = Math.exp(-(((b.y - sweep) / 90) ** 2));
        if (t > b.next) { b.gs = t; b.next = t + 9 + Math.random() * 22; }
        const e = env(t, b.gs, 4.2);  // slow random glow of a step
        if (e > .01) {
          ctx.globalAlpha = .55 * e; ctx.drawImage(sprite(P.ACC), x - 34, b.y - 40, b.w + 68, 111); ctx.globalAlpha = 1;
          ctx.fillStyle = `rgba(${P.SOFT},${.5 * e})`; ctx.fillRect(x, b.y, b.w, 31);
        }
        if (near > .02) { ctx.fillStyle = `rgba(${P.SOFT},${.55 * near})`; ctx.fillRect(x, b.y, b.w, 31); }
        ctx.fillStyle = 'rgba(255,255,255,.14)'; ctx.fillRect(x + b.w * .08, b.y + 5, b.w * .5 * (.6 + .4 * Math.sin(t * .7 + b.ph)), 5);
      }
    });
    L(1, () => { this.pendants(t, false); this.ring(t, false); });
    L(.6, () => this.axis(t));
    L(1, () => { this.ring(t, true); this.pendants(t, true); this.oval(t); });
    ctx.fillStyle = gold;
    for (const s of this.sparks) {
      const d = .3 + s.r / 24;
      ctx.globalAlpha = .45 + .55 * Math.abs(Math.sin(t * s.w + s.ph));
      star4(cx + px * d * 38 + s.x * k, cy + py * d * 26 + s.y * k, s.r * k * (.8 + .2 * Math.sin(t * s.w * 1.3 + s.ph)), .15 * Math.sin(t * .5 + s.ph));
    }
    ctx.globalAlpha = 1;
    drawParticles(this.ps, t, dt, { rise: 16, wind: 4, par: 34, size: 3.2, alpha: .8 });
  },
};

// =====================================================================
// Scene 2 — orrery (rings, spokes, coloured planets with moons, sweep)
// =====================================================================
const S2 = {
  orig: { bg: '#e8ebf0', ink: '#1d2633', acc: '#c49a5a', soft: '#ffffff', glow: '#fff3df', vig: 'rgba(20,30,50,.2)',
    tones: ['#7f93b0', '#b9c6d6', '#d8c7b0', '#9fb2a6', '#5d6e88', '#e6dccd'] },
  parts: p => [p.INK, str(mix(p.inkC, p.bgC, .5)), p.T[0], p.ACC],
  init() {
    const R = rng(23);
    this.spokes = Array.from({ length: 18 }, () => {
      const n = 1 + ((R() * 4) | 0);
      return {
        a: R() * TAU, len: 170 + R() * 330, w: R() < .3 ? 3.2 : 1.4, spd: (R() - .5) * .07,
        pl: Array.from({ length: n }, () => ({ f: .25 + R() * .7, r: 5 + R() * R() * 40, ti: (R() * 6) | 0, al: .62 + R() * .33, ring: R() < .22, moon: R() < .3, ph: R() * TAU, gs: -99, next: 1 + R() * 16 })),
      };
    });
    this.arcs = [[300, 6, 1.1, .05], [286, 2.5, 2.2, -.03], [242, 4, 1.6, .07], [176, 2, 2.6, -.09], [98, 7, 1.2, .16], [58, 3, 3.4, -.26], [204, 1.5, 4, .11]]
      .map(([r, w, l, s]) => ({ r, w, l, s, o: R() * TAU }));
    this.ps = particles(90, 9);
  },
  rebuild() {
    this.s = Math.min(W, H) / 1000 * 1.02;
    const rs = this.s * DPR;
    // no dark balls: any dark palette tone is lifted toward the glow colour
    const lum = c3 => (c3[0] * .3 + c3[1] * .59 + c3[2] * .11) / 255, gc = hex(P.glow);
    const tones = P.TC.map(c3 => { let k = 0; while (k < 1 && lum(mix(c3, gc, k)) < .58) k += .05; return mix(c3, gc, k); });
    for (const sp of this.spokes) for (const p of sp.pl) {
      const R = p.r * 1.15, n = Math.max(4, Math.ceil(R * 2 * rs)), c = canvas(n, n), g = c.getContext('2d');
      g.scale(n / (2 * R), n / (2 * R)); g.translate(R, R);
      const tc = tones[p.ti % tones.length], gr = g.createRadialGradient(-p.r * .35, -p.r * .35, p.r * .08, 0, 0, p.r);
      gr.addColorStop(0, `rgba(${str(mix(tc, P.softC, .6))},${p.al})`); gr.addColorStop(.55, `rgba(${str(tc)},${p.al})`);
      gr.addColorStop(1, `rgba(${str(mix(tc, P.inkC, .35))},${p.al})`);
      g.fillStyle = gr; g.beginPath(); g.arc(0, 0, p.r, 0, TAU); g.fill();
      g.strokeStyle = `rgba(${P.SOFT},.55)`; g.lineWidth = Math.max(.6, p.r * .07); g.beginPath(); g.arc(0, 0, p.r * .9, Math.PI * 1.05, Math.PI * 1.6); g.stroke();
      p.img = c; p.R = R;
    }
  },
  draw(t, dt) {
    const s = this.s, cx = W / 2, cy = H / 2, ink = P.ink, I = P.INK;
    const L = (d, fn) => { ctx.save(); ctx.translate(cx + px * d * 42, cy + py * d * 30); ctx.scale(s, s); fn(); ctx.restore(); };
    glow(P.GLOW, cx, cy, Math.min(W, H) * .55, .6);
    L(.12, () => {
      ctx.strokeStyle = `rgba(${I},.07)`; ctx.lineWidth = 1.2; for (const r of [480, 600, 760]) { circle(0, 0, r); ctx.stroke(); }
      ctx.fillStyle = `rgba(${P.T[1 % P.T.length]},.32)`; ctx.beginPath(); ctx.arc(0, 0, 368, 0, TAU); ctx.arc(0, 0, 312, 0, TAU, true); ctx.fill();
      ctx.strokeStyle = `rgba(${I},.2)`; ctx.lineWidth = 1; circle(0, 0, 368); ctx.stroke(); circle(0, 0, 312); ctx.stroke();
    });
    L(.3, () => {
      ctx.lineCap = 'round'; ctx.lineWidth = 2.2; ctx.strokeStyle = `rgba(${I},.42)`;
      for (const [r, n, sp] of [[382, 220, .03], [252, 160, -.05]]) {
        ctx.setLineDash([.01, TAU * r / n]); ctx.lineDashOffset = -t * sp * r; circle(0, 0, r); ctx.stroke();
      }
      ctx.setLineDash([]); ctx.lineCap = 'butt';
    });
    L(.55, () => {
      ctx.strokeStyle = ink;
      for (const a of this.arcs) { ctx.lineWidth = a.w; ctx.beginPath(); const st = a.o + t * a.s; ctx.arc(0, 0, a.r, st, st + a.l); ctx.stroke(); }
      ctx.lineWidth = 1; ctx.strokeStyle = `rgba(${I},.5)`; circle(0, 0, 300); ctx.stroke(); circle(0, 0, 60); ctx.stroke(); circle(0, 0, 36); ctx.stroke();
      ctx.strokeStyle = `rgba(${P.ACC},.35)`; ctx.lineWidth = 12; ctx.beginPath(); ctx.arc(0, 0, 130, t * .1, t * .1 + 2.2); ctx.stroke();
      ctx.strokeStyle = `rgba(${P.T[0]},.45)`; ctx.beginPath(); ctx.arc(0, 0, 150, -t * .07, -t * .07 + 1.3); ctx.stroke();
      for (let k = 0; k < 2; k++) {
        const rp = ((t + k * 2.5) % 5) / 5; ctx.strokeStyle = `rgba(${P.ACC},${.4 * (1 - rp)})`; ctx.lineWidth = 1.5; circle(0, 0, 40 + rp * 620); ctx.stroke();
      }
      if (ctx.createConicGradient) {
        const g = ctx.createConicGradient(t * .35, 0, 0);
        g.addColorStop(0, `rgba(${P.ACC},0)`); g.addColorStop(.88, `rgba(${P.ACC},0)`); g.addColorStop(.995, `rgba(${P.ACC},.2)`); g.addColorStop(1, `rgba(${P.ACC},0)`);
        ctx.fillStyle = g; circle(0, 0, 470); ctx.fill();
      }
    });
    L(.85, () => {
      for (const sp of this.spokes) {
        const a = sp.a + t * sp.spd, c = Math.cos(a), si = Math.sin(a), ex = c * sp.len, ey = si * sp.len;
        ctx.strokeStyle = `rgba(${I},.85)`; ctx.lineWidth = sp.w; ctx.beginPath(); ctx.moveTo(c * 22, si * 22); ctx.lineTo(ex, ey); ctx.stroke();
        if (sp.w > 2) { glow(P.ACC, ex, ey, 22, .55); ctx.fillStyle = P.acc; circle(ex, ey, 8); ctx.fill(); }
        else { ctx.fillStyle = ink; circle(ex, ey, 4.5); ctx.fill(); }
        for (const p of sp.pl) {
          const d = p.r / 40 * .9, ox = px * d * 30, oy = py * d * 22, x = ex * p.f + ox, y = ey * p.f + oy, f = 1 + .07 * Math.sin(t * 1.3 + p.ph);
          if (p.r > 12) { if (t > p.next) { p.gs = t; p.next = t + 7 + Math.random() * 14; } glow(P.ACC, x, y, p.r * 2.6, .45 * env(t, p.gs, 3.4)); }
          ctx.fillStyle = `rgba(${I},.09)`; circle(x - ox * .6 + 4, y - oy * .6 + 7, p.r * f); ctx.fill();
          ctx.drawImage(p.img, x - p.R * f, y - p.R * f, p.R * 2 * f, p.R * 2 * f);
          if (p.ring) { ctx.strokeStyle = `rgba(${I},.45)`; ctx.lineWidth = 1; ctx.setLineDash([3, 4]); ctx.lineDashOffset = t * 10; circle(x, y, p.r * 1.7 + 6); ctx.stroke(); ctx.setLineDash([]); }
          if (p.moon) { const ma = t * 1.1 + p.ph; ctx.fillStyle = P.acc; circle(x + Math.cos(ma) * (p.r + 9), y + Math.sin(ma) * (p.r + 9), 3); ctx.fill(); }
        }
      }
    });
    L(.95, () => {
      glow(P.ACC, 0, 0, 70, .5 + .2 * Math.sin(t * 1.6)); glow(P.GLOW, 0, 0, 40, .9);
      ctx.fillStyle = ink; circle(0, 0, 6 + 1.5 * Math.sin(t * 2.4)); ctx.fill();
      ctx.strokeStyle = ink; ctx.lineWidth = 1.2; ctx.setLineDash([2, 4]); ctx.lineDashOffset = -t * 14; circle(0, 0, 20); ctx.stroke(); ctx.setLineDash([]);
    });
    drawParticles(this.ps, t, dt, { rise: 6, wind: -3, par: 40, size: 2.6, alpha: .6 });
  },
};

// =====================================================================
// Scene 3 — technical drawing (3D helix ribbons, orbit band, spirograph)
// =====================================================================
const S3 = {
  orig: { bg: '#f2f0eb', ink: '#262b36', acc: '#e0603f', soft: '#fbfaf7', glow: '#ffdccb', vig: 'rgba(30,30,40,.12)',
    tones: ['#8e9ab0', '#c3cad6', '#e3dccf', '#b08f7a'] },
  parts: p => [p.INK, p.T[0], p.ACC],
  init() {
    this.ps = particles(60, 13);
    this.sparks = [];
    this.spiro = Array.from({ length: 701 }, (_, i) => { const u = i / 700 * 6 * Math.PI; return [2 * Math.cos(u) + 4.2 * Math.cos(2 / 3 * u), 2 * Math.sin(u) - 4.2 * Math.sin(2 / 3 * u)]; });
    this.spiro2 = Array.from({ length: 361 }, (_, i) => { const u = i / 360 * 4 * Math.PI; return [5 * Math.cos(u) + 1.8 * Math.cos(2.5 * u), 5 * Math.sin(u) - 1.8 * Math.sin(2.5 * u)]; });
    this.nodeFx = [0, 1, 2, 3, 4].map(i => ({ gs: -99, next: 1 + i * 2.3 }));
  },
  rebuild() {
    const land = W >= H * 1.05;
    this.hx = land ? W * .3 : W * .5; this.hy = land ? H * .52 : H * .31; this.h = land ? Math.min(H * .72, W * .42) : Math.min(H * .42, W * .9);
    this.sx = land ? W * .74 : W * .5; this.sy = land ? H * .54 : H * .75; this.Rs = land ? Math.min(H * .27, W * .17) : Math.min(W * .36, H * .16);
    // static blueprint grid (base + highlighted copy for the passing light wave)
    const grid = (color) => {
      const c = canvas(W * DPR, H * DPR), g = c.getContext('2d'); g.scale(DPR, DPR); g.strokeStyle = color; g.lineWidth = 1; g.beginPath();
      for (let x = 36; x < W; x += 72) for (let y = 36; y < H; y += 72) { g.moveTo(x - 4, y); g.lineTo(x + 4, y); g.moveTo(x, y - 4); g.lineTo(x, y + 4); }
      g.stroke(); return c;
    };
    this.grid = grid(`rgba(${P.INK},.16)`); this.gridHi = grid(`rgba(${P.ACC},.75)`);
    // spirograph backdrop layer (rotated as a whole each frame)
    const Rs = this.Rs, half = Rs * 1.45, c = canvas(half * 2 * DPR, half * 2 * DPR), g = c.getContext('2d');
    g.scale(DPR, DPR); g.translate(half, half);
    const tone = str(mix(P.TC[0], P.inkC, .25));
    g.strokeStyle = `rgba(${tone},.6)`; g.lineCap = 'round';
    for (const k of [.3, .55, .8, 1.08]) { g.setLineDash([.01, 6]); g.lineWidth = 1.6; g.beginPath(); g.arc(0, 0, Rs * k, 0, TAU); g.stroke(); }
    g.setLineDash([]); g.lineWidth = 1; g.strokeStyle = `rgba(${P.INK},.1)`; g.beginPath();
    for (let i = 0; i < 30; i++) { const a = i / 30 * TAU; g.moveTo(Math.cos(a) * Rs * .18, Math.sin(a) * Rs * .18); g.lineTo(Math.cos(a) * Rs * 1.14, Math.sin(a) * Rs * 1.14); }
    g.stroke();
    g.strokeStyle = P.ink; g.lineWidth = 1.2; g.beginPath();
    for (let i = 0; i < 72; i++) { const a = i / 72 * TAU, l = i % 6 ? 4 : 9; g.moveTo(Math.cos(a) * Rs * 1.3, Math.sin(a) * Rs * 1.3); g.lineTo(Math.cos(a) * (Rs * 1.3 + l), Math.sin(a) * (Rs * 1.3 + l)); }
    g.stroke();
    const poly = (pts, sc) => { g.beginPath(); pts.forEach(([x, y], i) => (i ? g.lineTo(x * sc, y * sc) : g.moveTo(x * sc, y * sc))); };
    g.strokeStyle = `rgba(${P.T[0]},.85)`; g.lineWidth = 1.3; poly(this.spiro2, Rs * .55 / 6.8); g.stroke();
    g.strokeStyle = `rgba(${P.INK},.16)`; g.lineWidth = 1; poly(this.spiro, Rs / 6.2); g.stroke();
    this.layer = c; this.half = half;
  },
  arrowArc(cx, cy, rx, ry, a, len, t) {
    ctx.strokeStyle = P.acc; ctx.fillStyle = P.acc; ctx.lineWidth = 1.7; ctx.setLineDash([3, 4]); ctx.lineDashOffset = -t * 18;
    ctx.beginPath(); ctx.ellipse(cx, cy, rx, ry, 0, a, a + len); ctx.stroke(); ctx.setLineDash([]);
    const u = a + len, x = cx + rx * Math.cos(u), y = cy + ry * Math.sin(u), ang = Math.atan2(ry * Math.cos(u), -rx * Math.sin(u));
    ctx.save(); ctx.translate(x, y); ctx.rotate(ang); ctx.beginPath(); ctx.moveTo(8, 0); ctx.lineTo(-5, -5.5); ctx.lineTo(-5, 5.5); ctx.closePath(); ctx.fill(); ctx.restore();
  },
  draw(t, dt) {
    const ink = P.ink, I = P.INK, { h, sx, sy, Rs } = this, m = 24;
    // grid + diagonal light wave
    const gx = px * 6, gy = py * 5, wave = ((t * 110) % (W + H + 600)) - 300;
    ctx.drawImage(this.grid, gx, gy, W, H);
    ctx.save(); ctx.beginPath(); ctx.moveTo(wave - 140, 0); ctx.lineTo(wave + 140, 0); ctx.lineTo(wave + 140 - H, H); ctx.lineTo(wave - 140 - H, H); ctx.closePath(); ctx.clip();
    ctx.drawImage(this.gridHi, gx, gy, W, H); ctx.restore();
    // frame: corner brackets + rulers
    ctx.strokeStyle = ink; ctx.lineWidth = 2; ctx.beginPath();
    for (const [x, y, dx, dy] of [[m, m, 1, 1], [W - m, m, -1, 1], [m, H - m, 1, -1], [W - m, H - m, -1, -1]]) { ctx.moveTo(x, y + dy * 30); ctx.lineTo(x, y); ctx.lineTo(x + dx * 30, y); }
    ctx.stroke(); ctx.lineWidth = 2.4; ctx.beginPath();
    for (let y = 130; y < H - 70; y += 68) { ctx.moveTo(m + 14, y); ctx.lineTo(m + 24, y); }
    for (let x = 250; x < W - 70; x += 68) { ctx.moveTo(x, H - m - 14); ctx.lineTo(x, H - m - 24); }
    ctx.stroke(); ctx.fillStyle = P.acc; ctx.fillRect(m + 14, 110 + 40 * Math.sin(t * .3), 6, 34);

    // ---- 3D helix instrument ----
    const hX = this.hx + px * 14, hY = this.hy + py * 10;
    glow(P.GLOW, hX, hY, h * .6, .5);
    const yaw = t * .12 + px * .6, pitch = -.2 + py * .25, f = h * 2.2;
    const cyw = Math.cos(yaw), syw = Math.sin(yaw), cp = Math.cos(pitch), spt = Math.sin(pitch);
    const proj = (x, y, z) => { const X = x * cyw + z * syw; let Z = -x * syw + z * cyw; const Y = y * cp - Z * spt; Z = y * spt + Z * cp; const s = f / (f + Z); return [hX + X * s, hY + Y * s, Z]; };
    const items = [], bw = h * .03, N = 60, rib = mix(P.inkC, P.TC[0], .5);
    const quad = (a, b, c, d, k, base) => () => {
      ctx.fillStyle = `rgb(${str(mix(base, P.bgC, k))})`; ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.lineTo(c[0], c[1]); ctx.lineTo(d[0], d[1]); ctx.closePath(); ctx.fill();
      ctx.strokeStyle = ink; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.moveTo(d[0], d[1]); ctx.lineTo(c[0], c[1]); ctx.stroke();
    };
    for (let j = 0; j < 2; j++) {
      let pa = null, pb = null;
      for (let i = 0; i <= N; i++) {
        const s = i / N, y = (s - .5) * h * .86, rr = h * .2 * Math.pow(Math.sin(Math.PI * s), .75) * (j ? .82 : 1);
        const th = s * TAU * 1.25 + t * .55 + j * Math.PI, x = rr * Math.cos(th), z = rr * Math.sin(th);
        const a = proj(x, y - bw / 2, z), b = proj(x, y + bw / 2, z), k = .15 + .7 * (1 + Math.sin(th - yaw)) / 2;
        if (pa) items.push({ z: (a[2] + pa[2]) / 2, draw: quad(pa, a, b, pb, k, rib) });
        if (i % 6 === 3) items.push({ z: a[2] - 1, draw: () => { ctx.fillStyle = ink; circle(a[0], (a[1] + b[1]) / 2, 2); ctx.fill(); } });
        pa = a; pb = b;
      }
    }
    { // tilted orbit band with moving rivets
      const R0 = h * .43, rz = .3, cz = Math.cos(rz), sz = Math.sin(rz), M = 72, w = bw * 1.1, band = mix(P.TC[1 % P.TC.length], P.inkC, .25);
      let pa = null, pb = null; const shift = Math.floor(t * 6);
      for (let i = 0; i <= M; i++) {
        const ph = i / M * TAU, x0 = R0 * Math.cos(ph), z0 = R0 * Math.sin(ph), Pp = yy => proj(x0 * cz - yy * sz, x0 * sz + yy * cz, z0);
        const a = Pp(-w / 2), b = Pp(w / 2), k = .1 + .55 * (1 + Math.sin(ph - yaw)) / 2;
        if (pa) items.push({ z: (a[2] + pa[2]) / 2, draw: quad(pa, a, b, pb, k, band) });
        if ((i + shift) % 6 === 0) items.push({ z: a[2] - 1, draw: () => { ctx.fillStyle = ink; circle((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, 2.2); ctx.fill(); } });
        pa = a; pb = b;
      }
    }
    { // thin orbit line + travelling light
      const rz = -.24, cz = Math.cos(rz), sz = Math.sin(rz), R0 = h * .47, M = 72; let prev = null;
      for (let i = 0; i <= M; i++) {
        const ph = i / M * TAU, x0 = R0 * Math.cos(ph), z0 = R0 * Math.sin(ph) * .9, p = proj(x0 * cz, x0 * sz, z0);
        if (prev) { const q = prev; items.push({ z: (p[2] + q[2]) / 2, draw: () => { ctx.strokeStyle = ink; ctx.lineWidth = (p[2] + q[2]) / 2 < 0 ? 3.2 : 1.5; ctx.beginPath(); ctx.moveTo(q[0], q[1]); ctx.lineTo(p[0], p[1]); ctx.stroke(); } }); }
        prev = p;
      }
      const ph = t * .6, mv = proj(R0 * Math.cos(ph) * cz, R0 * Math.cos(ph) * sz, R0 * Math.sin(ph) * .9);
      items.push({ z: mv[2] - 2, draw: () => { glow(P.ACC, mv[0], mv[1], 20, .7); ctx.fillStyle = P.acc; circle(mv[0], mv[1], 4); ctx.fill(); } });
    }
    for (let i = 0; i < 20; i++) {
      const a = proj(0, (i / 20 - .5) * h * 1.12, 0), b = proj(0, ((i + 1) / 20 - .5) * h * 1.12, 0);
      items.push({ z: a[2], draw: () => { ctx.strokeStyle = ink; ctx.lineWidth = 3.2; ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke(); } });
    }
    [-.44, -.2, 0, .21, .44].forEach((fy, i) => {
      const p = proj(0, fy * h, 0), r = [10, 12, 22, 13, 11][i] * h / 600, fx = this.nodeFx[i];
      if (t > fx.next) { fx.gs = t; fx.next = t + 4 + Math.random() * 9; }
      const e = env(t, fx.gs, 2.6);
      items.push({ z: p[2] - .5, draw: () => {
        glow(P.ACC, p[0], p[1], r * (2.4 + 2 * e), .2 + .6 * e);
        ctx.fillStyle = ink; circle(p[0], p[1], r); ctx.fill(); ctx.strokeStyle = e > .05 ? P.acc : P.soft; ctx.lineWidth = 1.4; circle(p[0], p[1], r * .55); ctx.stroke();
      } });
    });
    items.sort((a, b) => b.z - a.z);
    ctx.strokeStyle = `rgba(${I},.28)`; ctx.lineWidth = .9; ctx.setLineDash([2, 4]);
    [[.62, .3, .25, .02], [.5, .22, -.4, -.03], [.7, .42, .9, .015]].forEach(([rx, ry, rot, sp]) => {
      ctx.lineDashOffset = t * 300 * sp; ctx.beginPath(); ctx.ellipse(hX, hY, h * rx, h * ry, rot + t * sp, 0, TAU); ctx.stroke();
    });
    ctx.setLineDash([]);
    for (let i = 0; i < 3; i++) this.arrowArc(hX, hY, h * .62, h * .44, i * TAU / 3 + t * .3, .85, t);
    for (const it of items) it.draw();

    // ---- spirograph (draws itself) ----
    const cxs = sx + px * 18, cys = sy + py * 14, rot = t * .03, sc = Rs / 6.2, SP = this.spiro;
    glow(P.GLOW, cxs, cys, Rs * 1.3, .45);
    ctx.save(); ctx.translate(cxs, cys); ctx.rotate(rot); ctx.drawImage(this.layer, -this.half, -this.half, this.half * 2, this.half * 2);
    const prog = (t * .07) % 1.3, n = Math.max(2, Math.floor(Math.min(prog, 1) * (SP.length - 1)) + 1), fade = prog > 1 ? 1 - (prog - 1) / .3 : 1;
    ctx.globalAlpha = fade; ctx.strokeStyle = ink; ctx.lineWidth = 2.4; ctx.lineJoin = 'round'; ctx.beginPath();
    for (let i = 0; i < n; i++) { const [x, y] = SP[i]; i ? ctx.lineTo(x * sc, y * sc) : ctx.moveTo(x * sc, y * sc); }
    ctx.stroke(); ctx.globalAlpha = 1; ctx.lineJoin = 'miter';
    if (prog <= 1) {
      const [x, y] = SP[n - 1], X = x * sc, Y = y * sc;
      glow(P.ACC, X, Y, 20, .8); ctx.fillStyle = P.acc; circle(X, Y, 3.5); ctx.fill();
      if (dt > 0 && this.sparks.length < 70) { const c = Math.cos(rot), s = Math.sin(rot); this.sparks.push({ x: cxs + X * c - Y * s, y: cys + X * s + Y * c, vx: (Math.random() - .5) * 60, vy: (Math.random() - .5) * 60 - 10, life: 1 }); }
    }
    ctx.restore();
    ctx.fillStyle = ink; circle(cxs, cys, Rs * .075); ctx.fill();
    ctx.strokeStyle = P.soft; ctx.lineWidth = 2; circle(cxs, cys, Rs * .05); ctx.stroke();
    ctx.strokeStyle = ink; ctx.lineWidth = 1.2; ctx.setLineDash([3, 3]); ctx.lineDashOffset = -t * 30; circle(cxs, cys, Rs * .12); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = P.acc; for (let i = 0; i < 3; i++) { const a = t * .9 + i * TAU / 3; circle(cxs + Math.cos(a) * Rs * .17, cys + Math.sin(a) * Rs * .17, 2.6); ctx.fill(); }
    for (let i = 0; i < 3; i++) this.arrowArc(cxs, cys, Rs * 1.22, Rs * 1.22, i * TAU / 3 - t * .25, .9, t);
    for (const p of this.sparks) {
      p.x += p.vx * dt; p.y += p.vy * dt; p.vy += 30 * dt; p.life -= dt * 1.1;
      if (p.life > 0) glow(p.life > .55 ? P.ACC : I, p.x, p.y, 3 + 3 * p.life, p.life * .8);
    }
    this.sparks = this.sparks.filter(p => p.life > 0);
    const bx = W - m - 200, by = H - m - 40;
    for (let i = 0; i < 8; i++) { ctx.fillStyle = i % 2 ? P.bg : ink; ctx.fillRect(bx + i * 20, by - ((i + Math.floor(t * 2)) % 3 === 0 ? 3 : 0), 20, 4); }
    ctx.strokeStyle = ink; ctx.lineWidth = 1; ctx.strokeRect(bx, by, 160, 4);
    drawParticles(this.ps, t, dt, { rise: 4, wind: 2, par: 26, size: 1.9, alpha: .55 });
  },
};

// =====================================================================
// Scene 4 — moon phases (a sun rises on a 3D orbit and lights each moon: real phases)
// =====================================================================
const S4 = {
  orig: { bg: '#f4e9e2', ink: '#5e403b', acc: '#e3876a', soft: '#fdf8f5', glow: '#ffe3d2', vig: 'rgba(110,70,60,.18)',
    tones: ['#f2c8b1', '#dd9f88', '#f8e1d2', '#b07563', '#fbeadf'] },
  parts: p => [p.GLOW, p.T[0], p.ACC, p.INK],
  init() {
    const R = rng(41);
    this.stars = Array.from({ length: 320 }, () => ({ x: (R() - .5) * 2300, y: (R() - .5) * 1400, z: .05 + R() * .5, r: .5 + R() * R() * 2.3, ph: R() * TAU, w: .4 + R() * 2 }));
    // 9 moons ride up the axis (bottom -> top) and go through every phase on the way:
    // crescent -> half -> gibbous -> full (centre) -> gibbous -> half -> crescent
    this.moons = Array.from({ length: 9 }, (_, i) => ({
      i, ph: R() * TAU, w: .3 + R() * .45, amp: 3 + R() * 4, ring: i % 2 === 1, kind: i === 2 ? 'solar' : i === 6 ? 'lunar' : '',
      cr: Array.from({ length: 6 }, () => ({ a: R() * TAU, d: R() * .72, s: .07 + R() * .15 })),
    }));
    this.span = 1120; this.speed = 13; this.off = 777;  // first lunar eclipse ~12 s in, solar eclipse ~50 s in
    try { this.at = +new URLSearchParams(location.search).get('at') || 0; } catch (e) { this.at = 0; }
    this.drops = Array.from({ length: 16 }, () => ({ x: (R() < .5 ? -1 : 1) * (90 + R() * 800), top: R() < .6, len: 110 + R() * 330, ph: R() * TAU, w: .12 + R() * .25, r: 2 + R() * 2.5 }));
    this.cloudList = Array.from({ length: 40 }, () => {
      const top = R() < .35;
      return { x: (R() - .5) * 2500, y: top ? -540 + R() * 80 : 440 + R() * 120, r: 80 + R() * 170, v: (4 + R() * 9) * (top ? -1 : 1), z: .5 + R() * .9, ph: R() * TAU };
    });
    this.nodes = [[Math.PI, 15], [0, 15], [.55, 9], [Math.PI - .55, 9], [-1.15, 7], [Math.PI + 1.15, 7], [2.2, 5], [-2.4, 5]]
      .map(([a, r]) => ({ a, r, sp: (R() - .5) * .07, ph: R() * TAU }));
    this.rays = Array.from({ length: 96 }, (_, i) => ({ a: i / 96 * TAU, l: 10 + R() * R() * 75, ph: R() * TAU }));
    this.spark = Array.from({ length: 34 }, () => ({ x: (R() - .5) * 1900, y: (R() - .5) * 1100, r: 3 + R() * R() * 12, ph: R() * TAU, w: .5 + R() * 1.5 }));
    this.shoot = []; this.nextShoot = 1.5;
    this.ps = particles(110, 17);
    // extra detail: constellations that draw themselves, crescent charms on threads
    const Q2 = rng(43);
    this.cons = [[-640, -250], [610, -285], [-635, 250], [600, 290]].map(([x0, y0]) => {
      const n = 5 + ((Q2() * 3) | 0), pts = [];
      let x = x0 - 95, y = y0 + (Q2() - .5) * 60;
      for (let i = 0; i < n; i++) { pts.push([x, y, 1.6 + Q2() * 2.4]); x += 28 + Q2() * 34; y += (Q2() - .5) * 95; }
      return { pts, ph: Q2() };
    });
    this.charms = [[-330, 250], [300, 330], [-610, 170], [600, 205]].map(([x, len]) => ({ x, len, ph: Q2() * TAU, w: .5 + Q2() * .4, r: 13 + Q2() * 6 }));
  },
  // tiny moon for the phase ring
  mini(x, y, r, k, a) {
    ctx.fillStyle = this.shadeOut; circle(x, y, r); ctx.fill();
    ctx.save(); ctx.translate(x, y); ctx.rotate(a);
    ctx.beginPath(); ctx.arc(0, 0, r, -Math.PI / 2, Math.PI / 2, false);
    const rx = Math.max(.01, r * Math.abs(k));
    if (k >= 0) ctx.ellipse(0, 0, rx, r, 0, Math.PI / 2, Math.PI * 1.5, false); else ctx.ellipse(0, 0, rx, r, 0, Math.PI / 2, -Math.PI / 2, true);
    ctx.closePath(); ctx.fillStyle = this.miniC; ctx.fill(); ctx.restore();
    ctx.strokeStyle = `rgba(${P.INK},.4)`; ctx.lineWidth = .8; circle(x, y, r); ctx.stroke();
  },
  rebuild() {
    this.s = Math.min(W, H) / 1000;
    const lum = (P.bgC[0] * .3 + P.bgC[1] * .59 + P.bgC[2] * .11) / 255; this.light = lum > .5;
    // night side: a soft tint of the palette (ink + accent) instead of grey/black, with a faint earthshine
    const night = mix(P.inkC, P.accC, .5);
    this.shadeIn = `rgb(${str(mix(P.bgC, night, this.light ? .12 : .22))})`; this.shadeOut = `rgb(${str(mix(P.bgC, night, this.light ? .3 : .34))})`;
    this.crater = str(mix(P.TC[3 % P.TC.length], P.inkC, .2));
    this.litC = `rgb(${str(mix(hex(P.glow), P.accC, this.light ? .4 : .12))})`; this.miniC = `rgb(${str(mix(hex(P.glow), P.accC, this.light ? .72 : .12))})`;
    this.cloud = str(mix(P.bgC, P.inkC, .2)); this.cloudHi = str(mix(P.bgC, P.inkC, .38));
  },
  // sun on a tilted 3D orbit: rises from the clouds at the bottom, passes in front, sets behind the top
  sun(t) { const th = t * TAU / 42 - .5; return [280 * Math.sin(th), 505 * Math.cos(th), 380 * Math.sin(th)]; },
  // k = lit fraction as cos (-1 new .. 1 full), a = direction the light comes from
  moon(m, x, y, r, k, a, t, dark) {
    const lit = (1 + k) / 2;
    if (!dark) glow(P.GLOW, x, y, r * (1.8 + 1.2 * lit), .06 + .3 * lit);
    const sg = ctx.createRadialGradient(x - Math.cos(a) * r * .3, y - Math.sin(a) * r * .3, r * .1, x, y, r);
    sg.addColorStop(0, this.shadeIn); sg.addColorStop(1, this.shadeOut);
    ctx.fillStyle = sg; circle(x, y, r); ctx.fill();
    ctx.save(); ctx.translate(x, y); ctx.rotate(a);
    ctx.beginPath(); ctx.arc(0, 0, r, -Math.PI / 2, Math.PI / 2, false);
    const rx = Math.max(.01, r * Math.abs(k));
    if (k >= 0) ctx.ellipse(0, 0, rx, r, 0, Math.PI / 2, Math.PI * 1.5, false); else ctx.ellipse(0, 0, rx, r, 0, Math.PI / 2, -Math.PI / 2, true);
    ctx.closePath();
    const g = ctx.createRadialGradient(r * .35, 0, r * .05, 0, 0, r * 1.05);
    if (this.light) { const gc = hex(P.glow); g.addColorStop(0, P.soft); g.addColorStop(.6, `rgb(${str(mix(gc, P.accC, .3))})`); g.addColorStop(1, `rgb(${str(mix(gc, P.accC, .6))})`); }
    else { const gc = hex(P.glow); g.addColorStop(0, P.glow); g.addColorStop(.6, `rgb(${str(mix(gc, P.TC[0], .4))})`); g.addColorStop(1, `rgb(${str(mix(gc, P.TC[0], .68))})`); }
    ctx.fillStyle = g; ctx.fill(); ctx.clip(); ctx.rotate(-a);
    ctx.fillStyle = `rgba(${this.crater},.28)`;
    for (const c of m.cr) { circle(Math.cos(c.a) * c.d * r, Math.sin(c.a) * c.d * r, c.s * r); ctx.fill(); }
    ctx.restore();
    ctx.strokeStyle = `rgba(${P.INK},.5)`; ctx.lineWidth = 1; circle(x, y, r + .5); ctx.stroke();
    if (m.ring) { ctx.setLineDash([2, 5]); ctx.lineDashOffset = t * 8; circle(x, y, r + 10); ctx.stroke(); ctx.setLineDash([]); }
  },
  // lunar eclipse: Earth's shadow (soft umbra) slides across the full moon, which turns blood-red
  umbra(x, y, r, e, slide) {
    const tot = Math.max(0, 1 - Math.abs(slide) * 1.6), blood = str(mix(P.accC, P.inkC, this.light ? .22 : .1));
    ctx.save(); circle(x, y, r); ctx.clip();
    const ux = x + slide * r * 2.4, g = ctx.createRadialGradient(ux, y, r * .2, ux, y, r * 1.45);
    g.addColorStop(0, `rgba(${blood},${.5 * e})`); g.addColorStop(.72, `rgba(${blood},${.42 * e})`); g.addColorStop(1, `rgba(${blood},0)`);
    ctx.fillStyle = g; ctx.fillRect(x - r, y - r, r * 2, r * 2);
    ctx.fillStyle = `rgba(${P.ACC},${.3 * tot * e})`; ctx.fillRect(x - r, y - r, r * 2, r * 2);
    ctx.restore();
    glow(P.ACC, x, y, r * 2.6, .45 * tot * e);
  },
  // solar eclipse: the sun sits behind the centre; corona + diamond ring as the dark moon crosses it
  eclipseSun(R0, e, y, t) {
    if (e <= 0) return;
    const tot = Math.max(0, 1 - Math.abs(y) / (R0 * .5));
    glow(P.GLOW, 0, 0, R0 * (4 + 2.5 * tot), .55 * e); glow(P.ACC, 0, 0, R0 * 2.4, .6 * e);
    ctx.save(); ctx.rotate(-t * .05); ctx.strokeStyle = P.acc; ctx.lineCap = 'round'; ctx.globalAlpha = e * (.4 + .6 * tot);
    for (let i = 0; i < 36; i++) { const a = i / 36 * TAU, l = R0 * (1.25 + (i % 3 ? .25 : .7) * (1 + .3 * Math.sin(t * 1.5 + i))); ctx.lineWidth = i % 3 ? 1 : 2; ctx.beginPath(); ctx.moveTo(Math.cos(a) * R0 * 1.08, Math.sin(a) * R0 * 1.08); ctx.lineTo(Math.cos(a) * l, Math.sin(a) * l); ctx.stroke(); }
    ctx.restore(); ctx.globalAlpha = e;
    const g = ctx.createRadialGradient(-R0 * .3, -R0 * .3, R0 * .1, 0, 0, R0); g.addColorStop(0, P.glow); g.addColorStop(1, P.acc); ctx.fillStyle = g; circle(0, 0, R0); ctx.fill();
    ctx.globalAlpha = 1; ctx.lineCap = 'butt';
  },
  drawSun(p, t) {
    const [x, y, z] = p, sc = 1400 / (1400 - z), r = 30 * sc, al = z < 0 ? .5 + .5 * (1 + z / 380) * .6 : 1;
    glow(P.GLOW, x, y, r * 7, .45 * al); glow(P.ACC, x, y, r * 3.2, .75 * al);
    ctx.save(); ctx.translate(x, y); ctx.rotate(t * .15); ctx.strokeStyle = P.acc; ctx.globalAlpha = al; ctx.lineCap = 'round';
    for (let i = 0; i < 16; i++) {
      const a = i / 16 * TAU, l = r * (i % 2 ? 1.55 : 2.1 + .25 * Math.sin(t * 2 + i));
      ctx.lineWidth = i % 2 ? 1.2 : 2; ctx.beginPath(); ctx.moveTo(Math.cos(a) * r * 1.25, Math.sin(a) * r * 1.25); ctx.lineTo(Math.cos(a) * l, Math.sin(a) * l); ctx.stroke();
    }
    ctx.restore(); ctx.globalAlpha = al;
    const g = ctx.createRadialGradient(x - r * .3, y - r * .3, r * .1, x, y, r);
    g.addColorStop(0, P.glow); g.addColorStop(1, P.acc); ctx.fillStyle = g; circle(x, y, r); ctx.fill();
    ctx.strokeStyle = P.ink; ctx.lineWidth = 1; ctx.setLineDash([2, 4]); ctx.lineDashOffset = -t * 12; circle(x, y, r * 1.6); ctx.stroke(); ctx.setLineDash([]);
    ctx.globalAlpha = 1; ctx.lineCap = 'butt';
  },
  clouds(t, dt, front) {
    for (const c of this.cloudList) {
      if ((c.z > 1) !== front) continue;
      c.x += c.v * dt; if (c.x > 1250) c.x -= 2500; if (c.x < -1250) c.x += 2500;
      const x = c.x + px * c.z * 40, y = c.y + py * c.z * 24 + 6 * Math.sin(t * .3 + c.ph);
      glow(this.cloud, x, y, c.r, front ? .95 : .8);
      glow(this.cloudHi, x - c.r * .1, y - c.r * .28, c.r * .55, .35);
    }
  },
  draw(t, dt) {
    const s = this.s, cx = W / 2, cy = H / 2, I = P.INK, sun = this.sun(t);
    const L = (d, fn) => { ctx.save(); ctx.translate(cx + px * d * 42, cy + py * d * 30); ctx.scale(s, s); fn(); ctx.restore(); };
    // far starfield: every star twinkles on its own rhythm
    L(.08, () => {
      ctx.fillStyle = P.ink;
      for (const st of this.stars) {
        ctx.globalAlpha = (.25 + .75 * Math.abs(Math.sin(t * st.w + st.ph))) * (.35 + st.z);
        const x = st.x + px * st.z * 60, y = st.y + py * st.z * 40;
        if (st.r > 1.8) { star4(x, y, st.r * 2.4, 0); } else ctx.fillRect(x - st.r / 2, y - st.r / 2, st.r, st.r);
      }
      ctx.globalAlpha = 1;
    });
    L(.2, () => this.clouds(t, dt, false));
    // constellations: lines draw in star by star, hold, then fade; stars twinkle
    L(.26, () => {
      ctx.lineCap = 'round';
      for (const c of this.cons) {
        const u = (t / 24 + c.ph) % 1, segs = clamp(u / .4, 0, 1) * (c.pts.length - 1), fade = 1 - clamp((u - .82) / .18, 0, 1);
        ctx.strokeStyle = `rgba(${I},${.38 * fade})`; ctx.lineWidth = 1; ctx.setLineDash([3, 4]); ctx.beginPath(); ctx.moveTo(c.pts[0][0], c.pts[0][1]);
        for (let i = 1; i <= Math.ceil(segs); i++) { const f = Math.min(1, segs - (i - 1)), [x0, y0] = c.pts[i - 1], [x1, y1] = c.pts[i]; ctx.lineTo(lerp(x0, x1, f), lerp(y0, y1, f)); }
        ctx.stroke(); ctx.setLineDash([]);
        c.pts.forEach(([x, y, r], i) => {
          const tw = .5 + .5 * Math.sin(t * 1.3 + i * 1.9 + c.ph * 9), on = i <= segs + .01 ? fade : 0;
          glow(P.ACC, x, y, r * 6, (.12 + .4 * on) * (.4 + .6 * tw));
          ctx.fillStyle = P.ink; ctx.globalAlpha = .4 + .5 * on;
          if (r > 3.2) star4(x, y, r * 2.6, 0); else { circle(x, y, r); ctx.fill(); }
          ctx.globalAlpha = 1;
        });
      }
      ctx.lineCap = 'butt';
    });
    const front = sun[2] > 0, sx = sun[0], sy = sun[1];
    L(.35, () => {
      if (front) glow(P.GLOW, sx, sy, 640, .22 * sun[2] / 380);
      // orbit diagram: big circle, rotating arcs, nodes riding the circle at their own speed
      ctx.strokeStyle = `rgba(${I},.5)`; ctx.lineWidth = 1.2; circle(0, 0, 340); ctx.stroke();
      // dial graduations on the big circle, turning slowly
      ctx.save(); ctx.rotate(-t * .01); ctx.strokeStyle = `rgba(${I},.32)`; ctx.lineWidth = 1; ctx.beginPath();
      for (let i = 0; i < 144; i++) { const a = i / 144 * TAU, l = i % 12 ? (i % 3 ? 4 : 8) : 15; ctx.moveTo(Math.cos(a) * 344, Math.sin(a) * 344); ctx.lineTo(Math.cos(a) * (344 + l), Math.sin(a) * (344 + l)); }
      ctx.stroke(); ctx.restore();
      ctx.strokeStyle = `rgba(${I},.22)`; ctx.lineWidth = 1; circle(0, 0, 225); ctx.stroke();
      ctx.lineWidth = 3; ctx.strokeStyle = `rgba(${I},.55)`; for (const [r0, l, sp] of [[380, 1.3, .05], [380, .6, .05], [300, .9, -.08]]) { ctx.beginPath(); const a0 = t * sp + r0 + l * 4; ctx.arc(0, 0, r0, a0, a0 + l); ctx.stroke(); }
      ctx.lineCap = 'round'; ctx.lineWidth = 2; ctx.strokeStyle = `rgba(${I},.4)`; ctx.setLineDash([.01, 11]); ctx.lineDashOffset = -t * 9; circle(0, 0, 410); ctx.stroke(); ctx.setLineDash([]); ctx.lineCap = 'butt';
      // the sun's path, brighter just behind the sun
      ctx.strokeStyle = `rgba(${I},.22)`; ctx.lineWidth = 1; ctx.setLineDash([3, 6]); ctx.lineDashOffset = t * 14; ctx.beginPath(); ctx.ellipse(0, 0, 280, 505, 0, 0, TAU); ctx.stroke(); ctx.setLineDash([]);
      const th = t * TAU / 42 - .5; ctx.strokeStyle = `rgba(${P.ACC},.6)`; ctx.lineWidth = 2; ctx.beginPath();
      for (let i = 0; i <= 24; i++) { const u = th - i * .03; const X = 280 * Math.sin(u), Y = 505 * Math.cos(u); i ? ctx.lineTo(X, Y) : ctx.moveTo(X, Y); } ctx.stroke();
      for (const n of this.nodes) {
        const a = n.a + t * n.sp, x = Math.cos(a) * 340, y = Math.sin(a) * 340;
        ctx.fillStyle = P.bg; ctx.strokeStyle = P.ink; ctx.lineWidth = 1.3; circle(x, y, n.r); ctx.fill(); ctx.stroke();
        glow(P.ACC, x, y, n.r * 2.4, .3 + .3 * Math.sin(t * 1.4 + n.ph));
        ctx.fillStyle = P.acc; circle(x, y, n.r * .38); ctx.fill();
        if (n.r > 12) { ctx.strokeStyle = `rgba(${I},.5)`; ctx.setLineDash([2, 3]); ctx.lineDashOffset = t * 6; circle(x, y, n.r * 1.7); ctx.stroke(); ctx.setLineDash([]); }
      }
    });
    // lunar calendar: 28 tiny phases around everything, a light runs through them day by day
    L(.42, () => {
      const N = 28, R0 = 462, rot = t * .012, hl = (t * .9) % N;
      ctx.strokeStyle = `rgba(${I},.16)`; ctx.lineWidth = 1; circle(0, 0, R0); ctx.stroke();
      for (let i = 0; i < N; i++) {
        const a = rot + i / N * TAU - Math.PI / 2, x = Math.cos(a) * R0, y = Math.sin(a) * R0;
        const d = ((i - hl) % N + N) % N, h = Math.exp(-(Math.min(d, N - d) ** 2) / 1.6);
        if (h > .02) glow(P.ACC, x, y, 26, .6 * h);
        this.mini(x, y, 9 + 3 * h, -Math.cos(i / N * TAU), i < N / 2 ? a + Math.PI / 2 : a - Math.PI / 2);
      }
    });
    L(.5, () => { if (!front && !(this.solarE > .05)) this.drawSun(sun, t); });
    L(.55, () => {
      // axis with ornaments
      ctx.strokeStyle = `rgba(${I},.55)`; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(0, -620); ctx.lineTo(0, 620); ctx.stroke();
      ctx.fillStyle = P.ink; for (const y of [-470, 470]) { rhombus(0, y, 9, 26); ctx.fill(); }
      for (const y of [-560, 560]) { glow(P.ACC, 0, y, 14, .6); ctx.fillStyle = P.acc; circle(0, y, 3); ctx.fill(); }
      // hanging threads with glowing beads, each breathing at its own pace
      ctx.lineWidth = 1;
      for (const d of this.drops) {
        const l = d.len * (.72 + .28 * Math.sin(t * d.w + d.ph)), y0 = d.top ? -640 : 640, y1 = d.top ? y0 + l : y0 - l;
        ctx.strokeStyle = `rgba(${I},.45)`; ctx.beginPath(); ctx.moveTo(d.x, y0); ctx.lineTo(d.x, y1); ctx.stroke();
        glow(P.ACC, d.x, y1, d.r * 6, .45 + .35 * Math.sin(t * 1.3 + d.ph)); glow(P.GLOW, d.x, y1, d.r * 2.2, .9); ctx.fillStyle = P.acc; circle(d.x, y1, d.r * .7); ctx.fill();
      }
      // crescent charms swinging on threads from the top
      for (const c of this.charms) {
        const sw = .06 * Math.sin(t * c.w + c.ph), ex = c.x + Math.sin(sw) * c.len, ey = -640 + Math.cos(sw) * c.len, my = ey + c.r;
        ctx.strokeStyle = `rgba(${I},.45)`; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(c.x, -640); ctx.lineTo(ex, ey); ctx.stroke();
        glow(P.ACC, ex, my, c.r * 3.2, .3 + .2 * Math.sin(t * 1.1 + c.ph)); glow(P.GLOW, ex, my, c.r * 1.8, .7);
        ctx.save(); ctx.translate(ex, my); ctx.rotate(sw * 4 - .6);
        circle(0, 0, c.r); ctx.clip();
        ctx.beginPath(); ctx.arc(0, 0, c.r, 0, TAU); ctx.arc(c.r * .45, -c.r * .15, c.r * .84, 0, TAU, true);
        ctx.fillStyle = this.litC; ctx.fill('evenodd'); ctx.strokeStyle = `rgba(${I},.6)`; ctx.lineWidth = 1.4; ctx.stroke();
        ctx.restore();
        ctx.fillStyle = P.ink; ctx.globalAlpha = .55 + .45 * Math.abs(Math.sin(t * .9 + c.ph)); star4(ex + c.r * 1.25, my + c.r * 1.15, 6, 0); ctx.globalAlpha = 1;
      }
    });
    L(.8, () => {
      // sun-burst around the full moon: brightens when the sun is in front
      const fx = Math.max(0, sun[2] / 380);
      ctx.save(); ctx.rotate(t * .02); ctx.strokeStyle = `rgba(${I},${.25 + .45 * fx})`; ctx.lineWidth = 1; ctx.beginPath();
      for (const r of this.rays) { const l = r.l * (.8 + .2 * Math.sin(t * .9 + r.ph)); ctx.moveTo(Math.cos(r.a) * 80, Math.sin(r.a) * 80); ctx.lineTo(Math.cos(r.a) * (80 + l), Math.sin(r.a) * (80 + l)); }
      ctx.stroke(); ctx.restore();
      ctx.strokeStyle = `rgba(${I},.35)`; circle(0, 0, 76); ctx.stroke();
      ctx.strokeStyle = `rgba(${I},.28)`; ctx.setLineDash([4, 6]); ctx.lineDashOffset = t * 10; ctx.beginPath(); ctx.ellipse(0, 0, 120, 470, 0, 0, TAU); ctx.stroke(); ctx.setLineDash([]);
      // moons rise along the axis, each floating out of step; phase follows the height
      const { span, speed } = this, tt = t + this.at, half = span / 2, list = [];
      let solarE = 0, solarY = 0, solarR = 56;
      for (const m of this.moons) {
        const pos = ((tt * speed + m.i * span / 9 + this.off) % span + span) % span, u = pos / span;
        const r = 22 + 34 * Math.pow(Math.sin(Math.PI * u), 1.2), yb = half - pos;
        const x = 3 * Math.sin(t * m.w * .7 + m.ph) + px * r / 56 * 14, y = yb + m.amp * Math.sin(t * m.w + m.ph) + py * r / 56 * 10;
        const fade = clamp(Math.min(pos, span - pos) / 80, 0, 1), e = clamp(1 - Math.abs(yb) / 300, 0, 1), es = e * e * (3 - 2 * e);
        let k = -Math.cos(clamp(Math.PI + (u - .5) * TAU * 1.15, .12, TAU - .12));  // thin crescents at both visible ends
        if (m.kind === 'solar') { k = lerp(k, -1, es); solarE = es; solarY = y; solarR = r; }
        list.push({ m, x, y, r, k, a: yb > 0 ? -Math.PI / 2 : Math.PI / 2, fade, es, yb });
      }
      this.solarE = solarE;
      this.eclipseSun(solarR, solarE, solarY, t);
      for (const o of list) {
        ctx.globalAlpha = o.fade;
        this.moon(o.m, o.x, o.y, o.r, o.k, o.a, t, o.m.kind === 'solar' && o.es > .3);
        if (o.m.kind === 'lunar' && o.es > 0) this.umbra(o.x, o.y, o.r, o.es, o.yb / 300);
        if (o.m.kind === 'solar' && o.es > 0) {
          ctx.strokeStyle = P.acc; ctx.globalAlpha = o.es * .8; ctx.lineWidth = 1.5; circle(o.x, o.y, o.r + 1.5); ctx.stroke();
          const d = Math.abs(o.y), ring = env(d, o.r * .06, o.r * .5);  // diamond ring at 2nd/3rd contact
          if (ring > .01) { const yy = o.y > 0 ? -o.r : o.r; glow(P.GLOW, 0, yy, o.r * 1.2, ring); glow(P.ACC, 0, yy, o.r * .5, ring); }
        }
        ctx.globalAlpha = 1;
      }
    });
    L(.95, () => { if (front && !(this.solarE > .05)) this.drawSun(sun, t); });
    L(1.25, () => this.clouds(t, dt, true));
    // twinkling sparkles + shooting stars in the nearest layer
    L(1.1, () => {
      ctx.fillStyle = P.acc;
      for (const sp of this.spark) { ctx.globalAlpha = .3 + .7 * Math.abs(Math.sin(t * sp.w + sp.ph)); star4(sp.x, sp.y, sp.r * (.8 + .2 * Math.sin(t * sp.w * 1.3 + sp.ph)), .2 * Math.sin(t * .4 + sp.ph)); }
      ctx.globalAlpha = 1;
      if (t > this.nextShoot && dt > 0) {
        const dir = Math.random() < .5 ? 1 : -1;
        this.shoot.push({ x: (Math.random() - .5) * 1600, y: -600 + Math.random() * 300, vx: dir * (500 + Math.random() * 300), vy: 300 + Math.random() * 200, life: 1 });
        this.nextShoot = t + 2.5 + Math.random() * 5;
      }
      for (const sh of this.shoot) {
        sh.x += sh.vx * dt; sh.y += sh.vy * dt; sh.life -= dt * .9;
        const tl = .22, g = ctx.createLinearGradient(sh.x, sh.y, sh.x - sh.vx * tl, sh.y - sh.vy * tl);
        g.addColorStop(0, `rgba(${P.GLOW},${Math.max(0, sh.life)})`); g.addColorStop(1, `rgba(${P.GLOW},0)`);
        ctx.strokeStyle = g; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(sh.x, sh.y); ctx.lineTo(sh.x - sh.vx * tl, sh.y - sh.vy * tl); ctx.stroke();
        glow(P.GLOW, sh.x, sh.y, 10, sh.life);
      }
      this.shoot = this.shoot.filter(sh => sh.life > 0);
    });
    drawParticles(this.ps, t, dt, { rise: -7, wind: 2, par: 38, size: 2.4, alpha: .7 });
  },
};

// =====================================================================
// Scene 5 — golden sun (foil disk, dashed + spike + beam rays, orbit rings, wire sphere)
// Light pours out in waves: soft breathing glow, rings of light spreading outward, a bloom over everything
// =====================================================================
const S5 = {
  orig: { bg: '#f5efe3', ink: '#4a3b2a', acc: '#c9932e', soft: '#fffaf0', glow: '#ffe6a8', vig: 'rgba(110,80,30,.18)',
    tones: ['#d9a93f', '#e8c27a', '#b8862b', '#f1d9a0', '#a8763a'] },
  parts: p => [p.GLOW, p.ACC, p.T[0]],
  SUN: 105,
  init() {
    const R = rng(57);
    this.stars = Array.from({ length: 170 }, () => ({ x: (R() - .5) * 2300, y: (R() - .5) * 1400, r: .5 + R() * 1.7, ph: R() * TAU, w: .4 + R() * 1.6 }));
    this.dash = Array.from({ length: 64 }, (_, i) => ({ a: i / 64 * TAU + (R() - .5) * .025, l: 45 + R() * 115, seg: 2 + ((R() * 3) | 0), w: 2 + R() * 2.4, ph: R() * TAU }));
    this.beams = Array.from({ length: 40 }, () => ({ a: R() * TAU, r0: 238 + R() * 22, l: 25 + R() * R() * 240, w: .8 + R() * R() * 5, ph: R() * TAU }));
    this.spikes = Array.from({ length: 84 }, (_, i) => ({ a: i / 84 * TAU, l: (i % 2 ? 50 : 100) + R() * 130, ph: R() * TAU, w: .25 + R() * .4 }));
    this.clusters = Array.from({ length: 7 }, (_, i) => ({ a: i / 7 * TAU + R() * .5, r: 305 + R() * 40, ph: R() * TAU, dir: R() < .5 ? 1 : -1 }));
    this.orbits = Array.from({ length: 7 }, () => ({
      r: 150 + R() * 130, oa: R() * TAU, od: 30 + R() * 75, sp: (R() - .5) * .12, w: R() < .3 ? 1.6 : .8,
      beads: Array.from({ length: 1 + ((R() * 3) | 0) }, () => ({ a: R() * TAU, sp: (.1 + R() * .35) * (R() < .5 ? 1 : -1), r: 2 + R() * R() * 7 })),
    }));
    this.arcs = Array.from({ length: 16 }, () => ({ tilt: R() * Math.PI, yaw0: R() * TAU, a0: R() * TAU, len: .6 + R() * 2.3, w: R() < .25 ? 2.2 : .8, dots: Array.from({ length: 3 + ((R() * 6) | 0) }, () => R()) }));
    this.out = Array.from({ length: 90 }, () => ({ a: R() * TAU, d: R() * 650, v: 20 + R() * 50, s: 1 + R() * 2.2, c: (R() * 3) | 0 }));
    this.ps = particles(80, 29);
  },
  rebuild() {
    this.s = Math.min(W, H) / 1000;
    this.gold = `rgb(${str(mix(P.accC, P.inkC, .25))})`;
    // sun disk, pre-rendered: pure light of one colour (bright core -> glow -> a touch of accent at the rim)
    const lum = c3 => (c3[0] * .3 + c3[1] * .59 + c3[2] * .11) / 255, gc = hex(P.glow);
    const hiC = lum(P.softC) > lum(gc) ? P.softC : mix(gc, [255, 255, 255], .55);
    this.HI = str(hiC);
    // other palette tones, diluted into the glow so they only tint the light
    this.tint = [P.accC, ...P.TC.slice(0, 3)].map(c3 => str(mix(gc, c3, .45)));
    const S = this.SUN, n = Math.ceil(S * 2 * this.s * DPR) + 2, c = canvas(n, n), g = c.getContext('2d');
    g.scale(n / (2 * S), n / (2 * S)); g.translate(S, S);
    const gr = g.createRadialGradient(-S * .2, -S * .2, S * .04, 0, 0, S);
    gr.addColorStop(0, `rgb(${this.HI})`); gr.addColorStop(.5, P.glow); gr.addColorStop(.86, `rgb(${str(mix(gc, P.accC, .22))})`); gr.addColorStop(1, `rgb(${str(mix(gc, P.accC, .38))})`);
    g.fillStyle = gr; g.beginPath(); g.arc(0, 0, S, 0, TAU); g.fill();
    this.foil = c;
  },
  // light leaves the sun in bursts of 3 waves every 5.5 s
  waves(t) {
    const out = [], P0 = 5.5, k0 = Math.floor(t / P0);
    for (let k = k0 - 1; k <= k0; k++) for (const [off, str_] of [[0, 1], [.5, .7], [1, .5]]) {
      const a = t - (k * P0 + off);
      if (a >= 0 && a < 3.4) out.push({ a, r: this.SUN + a * 250 + a * a * 22, al: (1 - a / 3.4) ** 2 * str_ });
    }
    return out;
  },
  boost(r, ws) { let b = 0; for (const w of ws) b += w.al * Math.exp(-(((r - w.r) / 55) ** 2)); return Math.min(1, b); },
  draw(t, dt) {
    const s = this.s, cx = W / 2, cy = H / 2, I = P.INK, S = this.SUN, ws = this.waves(t);
    const L = (d, fn) => { ctx.save(); ctx.translate(cx + px * d * 42, cy + py * d * 30); ctx.scale(s, s); fn(); ctx.restore(); };
    L(.08, () => {
      ctx.fillStyle = P.ink;
      for (const st of this.stars) { ctx.globalAlpha = .15 + .45 * Math.abs(Math.sin(t * st.w + st.ph)); ctx.fillRect(st.x - st.r / 2, st.y - st.r / 2, st.r, st.r); }
      ctx.globalAlpha = 1;
    });
    // wire sphere: partial great circles with beads, turning slowly (and with the device tilt)
    L(.2, () => {
      const Rs = 470, yaw = t * .05 + px * .5, pit = -.25 + py * .35, cyw = Math.cos(yaw), syw = Math.sin(yaw), cp = Math.cos(pit), sp = Math.sin(pit);
      const proj = (u, A) => {
        let x = Math.cos(u), y = Math.sin(u), z = 0;
        const ct = Math.cos(A.tilt), st = Math.sin(A.tilt); [y, z] = [y * ct, y * st];
        const cy0 = Math.cos(A.yaw0), sy0 = Math.sin(A.yaw0); [x, z] = [x * cy0 + z * sy0, -x * sy0 + z * cy0];
        [x, z] = [x * cyw + z * syw, -x * syw + z * cyw]; [y, z] = [y * cp - z * sp, y * sp + z * cp];
        return [x * Rs, y * Rs, z];
      };
      ctx.lineCap = 'round';
      for (const A of this.arcs) {
        ctx.strokeStyle = `rgba(${I},.32)`; ctx.lineWidth = A.w; ctx.beginPath();
        for (let i = 0; i <= 40; i++) { const [x, y] = proj(A.a0 + A.len * i / 40, A); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }
        ctx.stroke();
        ctx.fillStyle = P.ink;
        for (const f of A.dots) { const [x, y, z] = proj(A.a0 + A.len * f, A); ctx.globalAlpha = .25 + .45 * (z + 1) / 2; circle(x, y, 1.6 + 1.8 * (z + 1) / 2); ctx.fill(); }
        const [ex, ey] = proj(A.a0 + A.len, A); ctx.globalAlpha = .7; circle(ex, ey, A.w > 2 ? 4.5 : 2.6); ctx.fill(); ctx.globalAlpha = 1;
      }
      ctx.lineCap = 'butt';
    });
    // overlapping orbit rings drifting around the sun, beads riding each at its own speed
    L(.32, () => {
      for (const o of this.orbits) {
        const a = o.oa + t * o.sp, ox = Math.cos(a) * o.od, oy = Math.sin(a) * o.od;
        ctx.strokeStyle = `rgba(${I},${o.w > 1 ? .5 : .28})`; ctx.lineWidth = o.w; circle(ox, oy, o.r); ctx.stroke();
        for (const b of o.beads) { const ba = b.a + t * b.sp; ctx.fillStyle = P.ink; circle(ox + Math.cos(ba) * o.r, oy + Math.sin(ba) * o.r, b.r); ctx.fill(); }
      }
    });
    // spreading rings of light
    L(.4, () => {
      for (const w of ws) {
        const g = ctx.createRadialGradient(0, 0, Math.max(0, w.r - 46), 0, 0, w.r + 46);
        g.addColorStop(0, `rgba(${P.GLOW},0)`); g.addColorStop(.5, `rgba(${P.GLOW},${.55 * w.al})`); g.addColorStop(.62, `rgba(${P.ACC},${.22 * w.al})`); g.addColorStop(1, `rgba(${P.ACC},0)`);
        ctx.fillStyle = g; circle(0, 0, w.r + 46); ctx.fill();
        ctx.strokeStyle = `rgba(${P.ACC},${.45 * w.al})`; ctx.lineWidth = 1.2; circle(0, 0, w.r); ctx.stroke();
      }
    });
    // fine spike rays with a diamond swell; they flare as a wave passes
    L(.46, () => {
      ctx.save(); ctx.rotate(-t * .012); ctx.fillStyle = P.acc;
      for (const k of this.spikes) {
        const r0 = 330, l = k.l * (.85 + .15 * Math.sin(t * k.w * 2 + k.ph)), b = this.boost(r0 + l * .4, ws);
        ctx.globalAlpha = .35 + .55 * b; ctx.save(); ctx.rotate(k.a);
        const m = r0 + l * .35, hw = 2.2 + 2 * b;
        ctx.beginPath(); ctx.moveTo(r0, 0); ctx.lineTo(m, -hw); ctx.lineTo(r0 + l, 0); ctx.lineTo(m, hw); ctx.closePath(); ctx.fill();
        ctx.restore();
      }
      ctx.restore(); ctx.globalAlpha = 1;
    });
    // dot clusters (big - medium - small) circling slowly
    L(.55, () => {
      ctx.fillStyle = this.gold;
      for (const c of this.clusters) {
        const a = c.a + t * .02 * c.dir, ux = Math.cos(a), uy = Math.sin(a), tx = -uy, ty = ux;
        [[0, 11], [24, 6], [40, 3.2]].forEach(([d, r], j) => {
          ctx.globalAlpha = .55 + .45 * Math.sin(t * 1.2 + c.ph - j * .7);
          circle(ux * c.r + tx * d * c.dir, uy * c.r + ty * d * c.dir, r * (1 + .12 * Math.sin(t * 2 + c.ph + j))); ctx.fill();
        });
      }
      ctx.globalAlpha = 1;
    });
    // engraved ring with beams crossing it
    L(.62, () => {
      ctx.save(); ctx.rotate(t * .02);
      ctx.strokeStyle = this.gold; ctx.lineWidth = 2.2; circle(0, 0, 262); ctx.stroke();
      ctx.lineWidth = 1; circle(0, 0, 270); ctx.stroke(); ctx.lineWidth = 1.6; circle(0, 0, 278); ctx.stroke();
      ctx.lineCap = 'round';
      for (const b of this.beams) {
        const l = b.l * (.9 + .1 * Math.sin(t * .7 + b.ph)), bo = this.boost(b.r0 + l / 2, ws);
        ctx.globalAlpha = .7 + .3 * bo; ctx.strokeStyle = this.gold; ctx.lineWidth = b.w;
        ctx.beginPath(); ctx.moveTo(Math.cos(b.a) * b.r0, Math.sin(b.a) * b.r0); ctx.lineTo(Math.cos(b.a) * (b.r0 + l), Math.sin(b.a) * (b.r0 + l)); ctx.stroke();
      }
      ctx.restore(); ctx.globalAlpha = 1; ctx.lineCap = 'butt';
    });
    // dashed rays right around the disk
    L(.75, () => {
      ctx.save(); ctx.rotate(-t * .03); ctx.lineCap = 'round'; ctx.strokeStyle = P.acc;
      for (const d of this.dash) {
        const r0 = S + 16, l = d.l * (.82 + .18 * Math.sin(t * .9 + d.ph)) * (1 + .25 * this.boost(r0 + d.l / 2, ws)), c = Math.cos(d.a), si = Math.sin(d.a);
        ctx.lineWidth = d.w; ctx.beginPath();
        const segL = l / d.seg;
        for (let k = 0; k < d.seg; k++) { const a0 = r0 + k * segL, a1 = a0 + segL * (k === d.seg - 1 ? 1 : .62); ctx.moveTo(c * a0, si * a0); ctx.lineTo(c * a1, si * a1); }
        ctx.stroke();
      }
      ctx.restore(); ctx.lineCap = 'butt';
    });
    // the sun: breathing glow + gold foil + slow shimmer
    L(.85, () => {
      const br = .5 + .5 * Math.sin(t * .6);
      glow(P.GLOW, 0, 0, S * (3.1 + .5 * br), .55 + .15 * br); glow(P.ACC, 0, 0, S * (1.7 + .15 * br), .4 + .15 * br);
      ctx.drawImage(this.foil, -S, -S, S * 2, S * 2);
      ctx.save(); circle(0, 0, S); ctx.clip();
      // soft tints of the other colours drift slowly through the light, never pooling
      this.tint.forEach((c, i) => {
        const a = t * (.11 + i * .03) * (i % 2 ? -1 : 1) + i * 1.7, d = S * (.42 + .12 * Math.sin(t * .23 + i));
        glow(c, Math.cos(a) * d, Math.sin(a) * d, S * 1.05, .2 + .08 * Math.sin(t * .4 + i * 2));
      });
      glow(this.HI, Math.cos(t * .3) * S * .3, Math.sin(t * .3) * S * .3 - S * .12, S * 1.1, .5 + .25 * br);
      ctx.restore();
      ctx.strokeStyle = `rgba(${this.HI},.75)`; ctx.lineWidth = 2; circle(0, 0, S + 6); ctx.stroke();
    });
    // embers drifting outward from the sun
    L(.9, () => {
      for (const p of this.out) {
        p.d += p.v * dt; if (p.d > 650) { p.d = 0; p.a = Math.random() * TAU; }
        const r = S + 10 + p.d, al = (1 - p.d / 650) * Math.min(1, p.d / 40);
        glow(P.parts[p.c % P.parts.length], Math.cos(p.a) * r, Math.sin(p.a) * r, p.s * 3.5, al * .85);
      }
    });
    // bloom washing over everything at the start of each wave
    L(1, () => { for (const w of ws) if (w.a < 1) glow(P.GLOW, 0, 0, S * (2.2 + w.a * 6), (1 - w.a) ** 2 * .55 * w.al); });
    drawParticles(this.ps, t, dt, { rise: 5, wind: 1, par: 34, size: 2.2, alpha: .6 });
  },
};

// =====================================================================
// Scene 6 — moon charm: crescents strung on a thread, bead garlands, swirls and sparkles (line art)
// =====================================================================
const S6 = {
  orig: { bg: '#f4f4fa', ink: '#33398f', acc: '#6b4fd8', soft: '#ffffff', glow: '#cdd8ff', vig: 'rgba(50,55,120,.16)',
    tones: ['#a9bdf5', '#7f8fe0', '#c4b6f2', '#2c4a9c', '#e4e8fb'] },
  parts: p => [p.GLOW, p.ACC, p.T[0], p.INK],
  gap: { bead: 7, ring: 7, aster: 11, po: 22 },
  init() {
    const R = rng(66), fx = () => ({ gs: -99, next: 1 + R() * 8 });
    this.stars = Array.from({ length: 240 }, () => ({ x: (R() - .5) * 2300, y: (R() - .5) * 1400, z: .05 + R() * .5, r: .5 + R() * R() * 2.2, ph: R() * TAU, w: .4 + R() * 1.8 }));
    // sparkle styles: 0 filled, 1 filled with a hollow core, 2 = 1 + stippled halo, 3 outline, 4 thin cross + small star
    const sp = (x, y, r, st, k) => ({ x, y, r, st, k: k || .11, ph: R() * TAU, ...fx(),
      dots: st === 2 ? Array.from({ length: 110 }, () => { const a = R() * TAU, d = .3 + Math.pow(R(), .8) * .8; return [Math.cos(a) * d, Math.sin(a) * d, R() * TAU]; }) : null });
    const hang = (o, len, end, orn) => ({ ...o, len, end, orn, ph: R() * TAU, w: .45 + R() * .5, amp: .025 + R() * .04 });
    this.garlands = [
      { ph: 0, a: sp(-585, -330, 44, 2), b: sp(-305, -178, 30, 1),
        swags: [[[-566, -302], [-470, -70], [-318, -200], [[.28, 'aster'], [.52, 'bead'], [.78, 'aster']]],
          [[-545, -336], [-390, -20], [-290, -152], [[.22, 'po'], [.6, 'po'], [.85, 'bead']]]],
        hangs: [hang({ at: [-585, -272] }, 190, 'planet', [[.4, 'bead'], [.7, 'ring']]),
          hang({ at: [-522, -334] }, 270, 'drip', [[.32, 'aster'], [.6, 'po']]),
          hang({ sw: 0, u: .62 }, 150, 'star', [[.45, 'bead']]),
          hang({ at: [-305, -140] }, 115, 'drip', [])] },
      { ph: 2.1, a: sp(330, -360, 30, 1), b: sp(600, -215, 46, 2),
        swags: [[[345, -335], [450, -100], [580, -190], [[.3, 'bead'], [.55, 'aster'], [.8, 'bead']]],
          [[318, -330], [470, -30], [605, -168], [[.35, 'po'], [.7, 'po']]]],
        hangs: [hang({ at: [330, -322] }, 140, 'drip', [[.5, 'bead']]),
          hang({ at: [395, -330] }, 250, 'cross', [[.3, 'po'], [.62, 'bead']]),
          hang({ sw: 1, u: .55 }, 120, 'star', []),
          hang({ at: [600, -160] }, 210, 'drip', [[.4, 'aster']])] },
    ];
    this.center = sp(0, -100, 58, 0, .13);
    this.sparks = [sp(0, -440, 16, 4), sp(-92, -250, 13, 4), sp(118, -160, 12, 4), sp(-165, 40, 22, 4), sp(160, 110, 18, 4), sp(0, 300, 14, 4),
      sp(-120, 330, 26, 0, .1), sp(85, 250, 12, 0), sp(175, -300, 9, 0), sp(-60, 420, 10, 4), sp(-200, -120, 8, 0)];
    this.cluster = { x: -470, y: 250, list: [sp(0, -95, 62, 0, .1), sp(48, -30, 46, 3, .09), sp(84, 42, 24, 0, .12), sp(-96, -42, 15, 3, .12)] };
    this.curls = [[395, 330, 56, .3, 1], [585, 205, 44, 2.2, -1], [655, 395, 50, 4, 1], [300, 210, 32, 5.1, -1]]
      .map(([x, y, s, rot, dir]) => ({ x, y, s, rot, dir, ph: R() * TAU }));
    this.curl = this.mkCurl();
    this.ribbons = [{ p: [[255, 455], [420, 400], [520, 230], [700, 120]], w: 11, ph: R() * TAU }, { p: [[330, 480], [500, 450], [600, 330], [720, 250]], w: 7, ph: R() * TAU }];
    this.stars5 = [[480, 300, 11], [690, 160, 9], [360, 255, 8], [560, 420, 10], [-640, 70, 9]];
    this.arcs = [{ p: [[-780, 520], [-260, 430], [330, 60], [740, -520]], w: 1.3, acc: false, sp: .045, ph: 0 },
      { p: [[-640, 430], [-170, 300], [380, -40], [580, -380]], w: 1.1, acc: true, sp: .06, ph: .45 }];
    for (const a of this.arcs) a.pts = this.measure(this.cubic(a.p, 90));
    this.rings = [{ r: 94, d: 14, a: .3, sp: .07, w: .9 }, { r: 78, d: 20, a: 2.5, sp: -.05, w: 1.5 }, { r: 102, d: 9, a: 4.4, sp: .04, w: .8 }];
    this.dotted = [[-58, -300, -60], [74, -235, -80], [74, 60, 150], [-40, 170, 290]];
    this.tw = Array.from({ length: 26 }, () => ({ x: (R() - .5) * 1900, y: (R() - .5) * 1100, r: 3 + R() * R() * 10, ph: R() * TAU, w: .5 + R() * 1.5 }));
    this.shoot = []; this.nextShoot = 2;
    this.ps = particles(100, 61);
  },
  rebuild() {
    this.s = Math.min(W, H) / 1000;
    const lum = (P.bgC[0] * .3 + P.bgC[1] * .59 + P.bgC[2] * .11) / 255; this.light = lum > .5;
    this.cAs = this.light ? str(mix(P.accC, P.inkC, .3)) : P.GLOW;
    this.cA = `rgb(${this.cAs})`;
    this.cM = this.light ? `rgba(${P.ACC},.55)` : `rgba(${P.T[0]},.85)`;
    this.cB = this.light ? `rgba(${P.GLOW},.25)` : `rgba(${P.ACC},.35)`;
    this.pl1 = `rgb(${str(mix(P.bgC, P.softC, .5))})`; this.pl2 = `rgb(${str(mix(P.bgC, P.TC[0], .45))})`;
  },
  // ---- geometry helpers ----
  cubic(p, n) { const out = []; for (let i = 0; i <= n; i++) { const u = i / n, v = 1 - u; out.push([0, 1].map(k => v * v * v * p[0][k] + 3 * v * v * u * p[1][k] + 3 * v * u * u * p[2][k] + u * u * u * p[3][k])); } return out; },
  measure(pts) { let l = 0; pts.l = pts.map((q, i) => (l += i ? Math.hypot(q[0] - pts[i - 1][0], q[1] - pts[i - 1][1]) : 0)); pts.len = l; return pts; },
  at(pts, c) {
    let i = 1; while (i < pts.length - 1 && pts.l[i] < c) i++;
    const a = pts[i - 1], b = pts[i], k = clamp((c - pts.l[i - 1]) / ((pts.l[i] - pts.l[i - 1]) || 1), 0, 1);
    return [lerp(a[0], b[0], k), lerp(a[1], b[1], k), Math.atan2(b[1] - a[1], b[0] - a[0])];
  },
  // stroke a sampled path, leaving gaps where ornaments sit (like the line breaks in the drawings)
  gapped(pts, gaps) {
    ctx.beginPath(); let pen = false;
    for (let i = 0; i < pts.length; i++) {
      if (gaps.some(([c, h]) => Math.abs(pts.l[i] - c) < h)) { pen = false; continue; }
      pen ? ctx.lineTo(pts[i][0], pts[i][1]) : ctx.moveTo(pts[i][0], pts[i][1]); pen = true;
    }
    ctx.stroke();
  },
  // comma-shaped curl: a hair-thin tail spiralling into a fat head (unit size)
  mkCurl() {
    const N = 70, c = [], up = [], dn = [];
    for (let i = 0; i <= N; i++) { const s = i / N, th = s * TAU * 1.35, rho = 1.55 - 1.3 * Math.pow(s, .85); c.push([rho * Math.cos(th), rho * Math.sin(th), .014 + .26 * Math.pow(s, 2)]); }
    for (let i = 0; i <= N; i++) {
      const a = c[Math.max(0, i - 1)], b = c[Math.min(N, i + 1)], dx = b[0] - a[0], dy = b[1] - a[1], d = Math.hypot(dx, dy) || 1, w = c[i][2];
      up.push([c[i][0] - dy / d * w, c[i][1] + dx / d * w]); dn.push([c[i][0] + dy / d * w, c[i][1] - dx / d * w]);
    }
    return { c, edge: up.concat(dn.reverse()) };
  },
  // ---- shapes ----
  sparkPath(x, y, r, k, cont) {
    const v = r * 1.3, q = r * k; if (!cont) ctx.beginPath();
    ctx.moveTo(x, y - v); ctx.quadraticCurveTo(x + q, y - q, x + r, y); ctx.quadraticCurveTo(x + q, y + q, x, y + v);
    ctx.quadraticCurveTo(x - q, y + q, x - r, y); ctx.quadraticCurveTo(x - q, y - q, x, y - v); ctx.closePath();
  },
  spark(o, t, oy, col) {
    if (!still && t > o.next) { o.gs = t; o.next = t + 5 + Math.random() * 9; }
    const f = env(t, o.gs, 2.6), x = o.x, y = o.y + (oy || 0), r = o.r * (1 + .1 * f + .03 * Math.sin(t * 1.3 + o.ph));
    glow(P.ACC, x, y, r * (1.6 + 2.2 * f), .08 + .5 * f);
    if (o.dots) { ctx.fillStyle = P.ink; for (const [dx, dy, p] of o.dots) { ctx.globalAlpha = .2 + .4 * Math.abs(Math.sin(t * .8 + p)); ctx.fillRect(x + dx * r * 1.5 - .7, y + dy * r * 1.5 - .7, 1.4, 1.4); } ctx.globalAlpha = 1; }
    const path = () => {
      if (o.st === 4) { this.sparkPath(x, y, r * .55, .14); return; }
      this.sparkPath(x, y, r, o.k); if (o.st === 1 || o.st === 2) this.sparkPath(x, y, r * .3, .34, true);
    };
    if (o.st === 4) { ctx.strokeStyle = `rgba(${P.INK},.7)`; ctx.lineWidth = .9; ctx.beginPath(); ctx.moveTo(x, y - r * 1.9); ctx.lineTo(x, y + r * 1.9); ctx.moveTo(x - r * 1.4, y); ctx.lineTo(x + r * 1.4, y); ctx.stroke(); }
    path();
    if (o.st === 3) { ctx.strokeStyle = P.ink; ctx.lineWidth = 1.2; ctx.stroke(); } else { ctx.fillStyle = col || P.ink; ctx.fill('evenodd'); }
    if (f > .01) { ctx.globalAlpha = f; ctx.fillStyle = P.acc; path(); ctx.fill('evenodd'); ctx.globalAlpha = 1; glow(P.GLOW, x, y, r * .9, f * .9); }
  },
  star5(x, y, r) { ctx.beginPath(); for (let i = 0; i < 10; i++) { const a = -Math.PI / 2 + i * Math.PI / 5, q = i % 2 ? r * .45 : r; ctx.lineTo(x + Math.cos(a) * q, y + Math.sin(a) * q); } ctx.closePath(); },
  drip(y0, y1, r) {
    const y = y1 - r; ctx.beginPath(); ctx.moveTo(-.7, y0); ctx.quadraticCurveTo(-r * .5, y - r * 1.5, -r, y);
    ctx.arc(0, y, r, Math.PI, 0, true); ctx.quadraticCurveTo(r * .5, y - r * 1.5, .7, y0); ctx.closePath(); ctx.fill();
  },
  // crescent = disc minus a shifted disc (d = shift, a = direction of the dark side), gradient from the lit rim
  crescent(x, y, r, d, a, fill, lw) {
    const ca = Math.cos(a), sa = Math.sin(a), bx = x + ca * d, by = y + sa * d, rb = r * 1.03, m = r * 3;
    const minus = () => { ctx.beginPath(); ctx.rect(x - m, y - m, m * 2, m * 2); ctx.arc(bx, by, rb, 0, TAU); };
    if (fill) {
      ctx.save(); circle(x, y, r); ctx.clip();
      const g = ctx.createLinearGradient(x - ca * r, y - sa * r, bx - ca * rb, by - sa * rb);
      g.addColorStop(0, this.cA); g.addColorStop(.5, this.cM); g.addColorStop(1, this.cB);
      ctx.fillStyle = g; minus(); ctx.fill('evenodd'); ctx.restore();
    }
    ctx.lineWidth = lw;
    ctx.save(); circle(x, y, r + lw); ctx.clip(); circle(bx, by, rb); ctx.stroke(); ctx.restore();
    ctx.save(); minus(); ctx.clip('evenodd'); circle(x, y, r); ctx.stroke(); ctx.restore();
  },
  planet(x, y, r, tilt, glyph) {
    ctx.save(); ctx.translate(x, y); ctx.rotate(tilt); ctx.strokeStyle = P.ink; ctx.lineWidth = 1.1;
    const ring = (a0, a1) => { ctx.beginPath(); ctx.ellipse(0, 0, r * 2.3, r * .46, 0, a0, a1); ctx.stroke(); ctx.beginPath(); ctx.ellipse(0, 0, r * 1.95, r * .36, 0, a0, a1); ctx.stroke(); };
    ring(Math.PI, TAU);
    const g = ctx.createRadialGradient(-r * .35, -r * .35, r * .1, 0, 0, r); g.addColorStop(0, this.pl1); g.addColorStop(1, this.pl2);
    ctx.fillStyle = g; circle(0, 0, r); ctx.fill(); ctx.stroke();
    if (glyph === '8') { circle(0, -r * .27, r * .25); ctx.stroke(); circle(0, r * .28, r * .3); ctx.stroke(); }
    else if (glyph === 'x') { ctx.beginPath(); ctx.moveTo(-r * .8, 0); ctx.lineTo(r * .8, 0); ctx.moveTo(0, -r * .8); ctx.lineTo(0, r * .8); ctx.stroke(); circle(0, 0, r * .42); ctx.stroke(); }
    else { ctx.beginPath(); ctx.arc(r * .9, -r * .2, r * 1.1, Math.PI * .7, Math.PI * 1.25); ctx.stroke(); }
    ring(0, Math.PI);
    ctx.restore();
  },
  orn(k, x, y, a, t) {
    ctx.save(); ctx.translate(x, y); ctx.rotate(a); ctx.strokeStyle = ctx.fillStyle = P.ink; ctx.lineWidth = 1.1;
    const plus = u => { ctx.beginPath(); ctx.moveTo(u - 3.5, 0); ctx.lineTo(u + 3.5, 0); ctx.moveTo(u, -3.5); ctx.lineTo(u, 3.5); ctx.stroke(); };
    if (k === 'bead') { glow(P.ACC, 0, 0, 12, .3 + .25 * Math.sin(t * 1.5 + x * .1 + y * .1)); ctx.fillStyle = P.ink; circle(0, 0, 3.4); ctx.fill(); }
    else if (k === 'ring') { circle(0, 0, 4); ctx.stroke(); }
    else if (k === 'aster') { ctx.beginPath(); for (let i = 0; i < 4; i++) { const q = i * Math.PI / 4; ctx.moveTo(-Math.cos(q) * 8, -Math.sin(q) * 8); ctx.lineTo(Math.cos(q) * 8, Math.sin(q) * 8); } ctx.stroke(); }
    else if (k === 'po') { plus(-14); circle(0, 0, 4.2); ctx.stroke(); plus(14); }
    ctx.restore();
  },
  // a thread hanging from (x, y), swinging like a pendulum, with ornaments and a charm at the end
  thread(x, y, h, t) {
    const a = h.amp * Math.sin(t * h.w + h.ph), L = h.len * (.95 + .05 * Math.sin(t * h.w * .7 + h.ph));
    ctx.save(); ctx.translate(x, y); ctx.rotate(a);
    const stop = h.end === 'drip' ? L - 40 : L, n = Math.ceil(stop / 3), pts = this.measure(Array.from({ length: n + 1 }, (_, i) => [0, i / n * stop]));
    ctx.strokeStyle = `rgba(${P.INK},.75)`; ctx.lineWidth = 1.1;
    this.gapped(pts, h.orn.map(([f, k]) => [f * stop, this.gap[k]]));
    for (const [f, k] of h.orn) this.orn(k, 0, f * stop, Math.PI / 2, t);
    ctx.fillStyle = ctx.strokeStyle = P.ink; ctx.lineWidth = 1.1;
    const pulse = .3 + .25 * Math.sin(t * 1.2 + h.ph);
    if (h.end === 'drip') { glow(P.ACC, 0, L - 4, 18, pulse); ctx.fillStyle = P.ink; this.drip(L - 40, L, 4.6); circle(0, L + 14, 3.6); ctx.stroke(); }
    else if (h.end === 'star') { glow(P.ACC, 0, L + 12, 24, pulse); this.star5(0, L + 12, 11); ctx.stroke(); }
    else {
      const pr = h.end === 'planet' ? 15 : 17; glow(P.ACC, 0, L + 20, 40, pulse * .7);
      this.planet(0, L + 20, pr, -.3 + .1 * Math.sin(t * .4 + h.ph), h.end === 'planet' ? '8' : 'x');
      ctx.strokeStyle = ctx.fillStyle = P.ink; circle(0, L + 46, 3.2); ctx.stroke(); this.sparkPath(0, L + 64, 7, .14); ctx.fill();
    }
    ctx.restore();
  },
  garland(G, t) {
    const swags = G.swags.map(([p0, c, p1, orn], i) => {
      const cc = [c[0] + 8 * Math.sin(t * .37 + G.ph + i), c[1] + 12 * Math.sin(t * .5 + G.ph + i * 1.7)], pts = [];
      for (let k = 0; k <= 90; k++) { const u = k / 90, v = 1 - u; pts.push([v * v * p0[0] + 2 * v * u * cc[0] + u * u * p1[0], v * v * p0[1] + 2 * v * u * cc[1] + u * u * p1[1]]); }
      return { pts: this.measure(pts), orn };
    });
    ctx.strokeStyle = `rgba(${P.INK},.75)`; ctx.lineWidth = 1.3;
    for (const s of swags) {
      const Ln = s.pts.len; ctx.strokeStyle = `rgba(${P.INK},.75)`; ctx.lineWidth = 1.3;
      this.gapped(s.pts, s.orn.map(([f, k]) => [f * Ln, this.gap[k]]));
      for (const [f, k] of s.orn) { const [x, y, a] = this.at(s.pts, f * Ln); this.orn(k, x, y, a, t); }
    }
    for (const h of G.hangs) {
      let x, y; if (h.sw != null) { const s = swags[h.sw]; [x, y] = this.at(s.pts, h.u * s.pts.len); } else [x, y] = h.at;
      this.thread(x, y, h, t);
    }
    this.spark(G.a, t); this.spark(G.b, t);
  },
  burst(x, y, r, t, ph) {
    const pulse = .82 + .18 * Math.sin(t * 1.1 + ph);
    glow(P.GLOW, x, y, r * 1.3, .3 + .2 * pulse); ctx.save(); ctx.translate(x, y); ctx.rotate(t * .04 + ph);
    for (let i = 0; i < 8; i++) {
      const a = i / 8 * TAU, l = r * (i % 2 ? .62 : 1) * pulse, g = ctx.createLinearGradient(0, 0, Math.cos(a) * l, Math.sin(a) * l);
      g.addColorStop(0, `rgba(${this.cAs},.9)`); g.addColorStop(1, `rgba(${this.cAs},0)`);
      ctx.strokeStyle = g; ctx.lineWidth = i % 2 ? 2 : 3.2; ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(Math.cos(a) * l, Math.sin(a) * l); ctx.stroke();
    }
    ctx.restore();
  },
  draw(t, dt) {
    const s = this.s, cx = W / 2, cy = H / 2, I = P.INK;
    const L = (d, fn) => { ctx.save(); ctx.translate(cx + px * d * 42, cy + py * d * 30); ctx.scale(s, s); ctx.lineCap = 'round'; ctx.lineJoin = 'round'; fn(); ctx.restore(); };
    L(.08, () => {
      ctx.fillStyle = P.ink;
      for (const st of this.stars) {
        ctx.globalAlpha = (.2 + .7 * Math.abs(Math.sin(t * st.w + st.ph))) * (.35 + st.z);
        const x = st.x + px * st.z * 60, y = st.y + py * st.z * 40;
        if (st.r > 1.9) star4(x, y, st.r * 2.2, 0); else ctx.fillRect(x - st.r / 2, y - st.r / 2, st.r, st.r);
      }
      ctx.globalAlpha = 1;
    });
    // long sweeping arcs, a spark of light gliding along each
    L(.2, () => {
      for (const a of this.arcs) {
        ctx.strokeStyle = a.acc ? `rgba(${P.ACC},.55)` : `rgba(${I},.5)`; ctx.lineWidth = a.w; ctx.beginPath();
        a.pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.stroke();
        const u = (t * a.sp + a.ph) % 1, c = u * a.pts.len, fade = Math.sin(Math.PI * u);
        ctx.strokeStyle = `rgba(${P.GLOW},${.9 * fade})`; ctx.lineWidth = a.w + 1.6; ctx.beginPath();
        for (let k = 0; k <= 10; k++) { const [x, y] = this.at(a.pts, Math.max(0, c - k * 9)); k ? ctx.lineTo(x, y) : ctx.moveTo(x, y); } ctx.stroke();
        const [x, y] = this.at(a.pts, c); glow(P.ACC, x, y, 22, .7 * fade); glow(P.GLOW, x, y, 9, fade);
      }
    });
    L(.3, () => { this.burst(-215, -330, 80, t, 0); this.burst(-655, 135, 46, t, 2); this.burst(250, -150, 34, t, 4); });
    L(.42, () => this.garland(this.garlands[0], t));
    L(.5, () => this.garland(this.garlands[1], t));
    // bold sparkles over a half-circle (black sparkle drawing)
    L(.56, () => {
      const C = this.cluster, oy = 6 * Math.sin(t * .4 + 1);
      ctx.save(); ctx.translate(C.x, C.y + oy); ctx.strokeStyle = `rgba(${I},.8)`; ctx.lineWidth = 1.3;
      ctx.beginPath(); ctx.moveTo(0, -210); ctx.lineTo(0, 175); ctx.moveTo(84, 66); ctx.lineTo(84, 165); ctx.stroke();
      ctx.beginPath(); ctx.arc(-4, -12, 100, .02, Math.PI - .1); ctx.stroke();
      for (const o of C.list) this.spark(o, t);
      ctx.restore();
    });
    // swirls + brush-stroke sickles
    L(.62, () => {
      for (const rb of this.ribbons) {
        const pts = this.cubic(rb.p, 40), up = [], dn = [];
        for (let i = 0; i <= 40; i++) {
          const a = pts[Math.max(0, i - 1)], b = pts[Math.min(40, i + 1)], dx = b[0] - a[0], dy = b[1] - a[1], d = Math.hypot(dx, dy) || 1;
          const w = rb.w * Math.pow(Math.sin(Math.PI * i / 40), .8) * (1 + .12 * Math.sin(t * .8 + rb.ph + i * .15));
          up.push([pts[i][0] - dy / d * w, pts[i][1] + dx / d * w]); dn.push([pts[i][0] + dy / d * w, pts[i][1] - dx / d * w]);
        }
        const g = ctx.createLinearGradient(rb.p[0][0], rb.p[0][1], rb.p[3][0], rb.p[3][1]);
        g.addColorStop(0, this.cM); g.addColorStop(.5, this.cA); g.addColorStop(1, this.cB);
        ctx.fillStyle = g; ctx.beginPath(); up.concat(dn.reverse()).forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.fill();
        ctx.strokeStyle = `rgba(${P.SOFT},.6)`; ctx.lineWidth = 1.2; ctx.beginPath(); for (let i = 12; i <= 26; i++) i > 12 ? ctx.lineTo(pts[i][0], pts[i][1]) : ctx.moveTo(pts[i][0], pts[i][1]); ctx.stroke();
      }
      const C = this.curl;
      for (const c of this.curls) {
        ctx.save(); ctx.translate(c.x, c.y + 5 * Math.sin(t * .45 + c.ph)); ctx.rotate(c.rot + .12 * Math.sin(t * .3 + c.ph)); ctx.scale(c.s * c.dir, c.s);
        const g = ctx.createRadialGradient(C.c[70][0], C.c[70][1], 0, C.c[70][0], C.c[70][1], 1.6);
        g.addColorStop(0, this.cA); g.addColorStop(.5, this.cM); g.addColorStop(1, this.cA);
        ctx.fillStyle = g; ctx.beginPath(); C.edge.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.closePath(); ctx.fill();
        circle(C.c[70][0], C.c[70][1], .26); ctx.fill();
        ctx.strokeStyle = `rgba(${P.SOFT},.75)`; ctx.lineWidth = .045; ctx.beginPath(); for (let i = 44; i <= 66; i++) i > 44 ? ctx.lineTo(C.c[i][0], C.c[i][1]) : ctx.moveTo(C.c[i][0], C.c[i][1]); ctx.stroke();
        ctx.restore();
      }
      ctx.strokeStyle = P.ink; ctx.lineWidth = 1.1;
      for (const [x, y, r] of this.stars5) { this.star5(x, y + 4 * Math.sin(t * .6 + x), r); ctx.stroke(); }
      ctx.fillStyle = P.ink; for (let i = 0; i < 3; i++) { circle(560 + i * 11, 110, 2.6); ctx.fill(); }
    });
    // the moon charm: crescents on the axis thread, rings, saturn, the central star
    const bob = 7 * Math.sin(t * .33);
    L(.72, () => {
      ctx.translate(0, bob);
      for (let k = 0; k < 3; k++) { const rp = ((t + k * 2.2) % 6.6) / 6.6; ctx.strokeStyle = `rgba(${P.ACC},${.35 * (1 - rp) ** 1.5})`; ctx.lineWidth = 1.2; circle(0, -100, 30 + rp * 520); ctx.stroke(); }
      ctx.strokeStyle = `rgba(${I},.6)`; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(0, -520); ctx.lineTo(0, 470); ctx.stroke();
      ctx.fillStyle = P.ink; for (const y of [-470, 360, 395]) { circle(0, y, 3); ctx.fill(); }
      ctx.strokeStyle = `rgba(${I},.7)`; ctx.beginPath(); ctx.arc(52, -345, 14, .9, TAU - .3); ctx.stroke(); circle(60, -330, 2.4); ctx.fill(); circle(-30, -370, 4); ctx.stroke();
      for (let k = 0; k < 2; k++) { const y = ((t * 26 + k * 500) % 990) - 520; glow(P.ACC, 0, y, 14, .55); glow(P.GLOW, 0, y, 5, .95); }
      ctx.strokeStyle = `rgba(${I},.55)`; ctx.setLineDash([1, 6]); ctx.lineWidth = 1.6;
      for (const [x, y0, y1] of this.dotted) { ctx.beginPath(); ctx.moveTo(x, y0); ctx.lineTo(x, y1); ctx.stroke(); }
      ctx.setLineDash([]);
      for (const [x, y0, y1] of this.dotted) { glow(P.ACC, x, y1, 10, .4 + .3 * Math.sin(t * 1.4 + x)); circle(x, y1, 3.4); ctx.fill(); }
      // thin overlapping circles drifting around the small moon
      const sm = [6, -200];
      for (const c of this.rings) { const a = c.a + t * c.sp; ctx.strokeStyle = `rgba(${I},${c.w > 1 ? .5 : .32})`; ctx.lineWidth = c.w; circle(sm[0] + Math.cos(a) * c.d, sm[1] + Math.sin(a) * c.d, c.r); ctx.stroke(); }
      // moons: each waxes and wanes slowly on its own rhythm, echo outlines drift beside them
      const big = [0, 20, 150, Math.PI * 1.1 + .1 * Math.sin(t * .09 + 2), .42 + .14 * Math.sin(t * .1)];
      const small = [sm[0], sm[1], 82, Math.PI * .78 + .12 * Math.sin(t * .11), .55 + .2 * Math.sin(t * .13 + 1)];
      for (const [x, y, r, a, d] of [big, small]) {
        ctx.strokeStyle = `rgba(${I},.35)`; this.crescent(x - 16 + 4 * Math.sin(t * .2 + r), y + 9, r * 1.05, r * (d + .12), a - .25, false, .9);
        glow(P.GLOW, x - Math.cos(a) * r * .55, y - Math.sin(a) * r * .55, r * 1.9, .35 + .12 * Math.sin(t * .5 + r));
        ctx.strokeStyle = `rgba(${I},.6)`; this.crescent(x, y, r, r * d, a, true, 1);
      }
      this.planet(-48 + 10 * Math.sin(t * .21), 98 + 6 * Math.sin(t * .3), 30, -.18 + .05 * Math.sin(t * .17), '');
      for (const o of this.sparks) this.spark(o, t);
    });
    L(.9, () => {
      const y = this.center.y + bob, br = .5 + .5 * Math.sin(t * .7), rp = (t % 6.6) / 6.6;
      glow(P.GLOW, 0, y, 170 + 30 * br, .5 + .2 * br); glow(P.ACC, 0, y, 70, .2 + .15 * br);
      if (rp < .2) glow(P.GLOW, 0, y, 120 + rp * 900, (1 - rp / .2) ** 2 * .5);  // bloom with each ripple
      ctx.fillStyle = P.ink; for (let i = 1; i <= 4; i++) for (const sg of [-1, 1]) { ctx.globalAlpha = .7 - i * .12; circle(sg * (64 + i * 13), y, 1.8); ctx.fill(); }
      ctx.globalAlpha = 1;
      this.spark(this.center, t, bob, this.cA);
      glow(P.SOFT, 0, y, 26 + 6 * br, .7);
    });
    L(1.1, () => {
      ctx.fillStyle = P.acc;
      for (const sp of this.tw) { ctx.globalAlpha = .25 + .6 * Math.abs(Math.sin(t * sp.w + sp.ph)); star4(sp.x, sp.y, sp.r * (.8 + .2 * Math.sin(t * sp.w * 1.3 + sp.ph)), .2 * Math.sin(t * .4 + sp.ph)); }
      ctx.globalAlpha = 1;
      if (t > this.nextShoot && dt > 0) {
        const dir = Math.random() < .5 ? 1 : -1;
        this.shoot.push({ x: (Math.random() - .5) * 1600, y: -600 + Math.random() * 300, vx: dir * (500 + Math.random() * 300), vy: 300 + Math.random() * 200, life: 1 });
        this.nextShoot = t + 3 + Math.random() * 6;
      }
      for (const sh of this.shoot) {
        sh.x += sh.vx * dt; sh.y += sh.vy * dt; sh.life -= dt * .9;
        const tl = .22, g = ctx.createLinearGradient(sh.x, sh.y, sh.x - sh.vx * tl, sh.y - sh.vy * tl);
        g.addColorStop(0, `rgba(${P.GLOW},${Math.max(0, sh.life)})`); g.addColorStop(1, `rgba(${P.GLOW},0)`);
        ctx.strokeStyle = g; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(sh.x, sh.y); ctx.lineTo(sh.x - sh.vx * tl, sh.y - sh.vy * tl); ctx.stroke();
        glow(P.GLOW, sh.x, sh.y, 10, sh.life);
      }
      this.shoot = this.shoot.filter(sh => sh.life > 0);
    });
    drawParticles(this.ps, t, dt, { rise: 4, wind: -2, par: 36, size: 2.2, alpha: .6 });
    ctx.lineCap = 'butt'; ctx.lineJoin = 'miter';
  },
};

// ---- pick a scene: ?scene=1..6, else random (never the same twice in a row in this tab) ----
// =====================================================================
// Scene 7 — celestial kaleidoscope (mirrored crystal wedges bleeding to the edges, swirl on top, endless zoom)
// =====================================================================
const S7 = {
  orig: { bg: '#e6e0f4', ink: '#3a3272', acc: '#dcb265', soft: '#f8f6ff', glow: '#fff2d6', vig: 'rgba(60,50,110,.2)',
    tones: ['#b6a6ea', '#d8cef6', '#8f80d8', '#c4d2f6', '#efd3ea', '#eed9a8'] },
  parts: p => [p.GLOW, p.ACC, p.T[0], p.SOFT],
  Rk: 760,
  init() {
    const R = rng(71), E = 960;
    this.E = E;
    // crystal shards of the kaleidoscope source tile, long axis pointing at the centre
    this.shards = Array.from({ length: 700 }, () => {
      const r = Math.sqrt(R()) * E, a = R() * TAU, len = 30 + R() * 140, w = 10 + R() * 48, d = a + Math.PI + (R() - .5) * .9;
      const cx = Math.cos(a) * r, cy = Math.sin(a) * r, ux = Math.cos(d), uy = Math.sin(d), bx = cx - ux * len / 2, by = cy - uy * len / 2, k = .4 + R() * .6;
      return { pts: [[cx + ux * len / 2, cy + uy * len / 2], [bx + uy * w / 2, by - ux * w / 2], [bx - uy * w / 2 * k, by + ux * w / 2 * k]],
        c: (R() * 6) | 0, c2: (R() * 6) | 0, a: .35 + R() * .45, hi: R() < .25 };
    });
    this.lines = Array.from({ length: 80 }, () => [R() * TAU, R() * E * .9, 60 + R() * 220]);
    this.dots = Array.from({ length: 260 }, () => [(R() - .5) * 2 * E, (R() - .5) * 2 * E, .8 + R() * 2.2]);
    this.warp = Array.from({ length: 10 }, () => ({ a: R() * TAU / 6, ph: R(), sz: .6 + R() * .8 }));
    this.ps = particles(80, 17);
  },
  rebuild() {
    this.s = Math.min(W, H) / 1000 * .82; this.hw = W / this.s / 2; this.hh = H / this.s / 2;
    const lum = c3 => (c3[0] * .3 + c3[1] * .59 + c3[2] * .11) / 255, gc = hex(P.glow), n6 = P.TC.length;
    const light = this.light = lum(P.bgC) > .5;
    // no dark balls / shards: dark palette tones are lifted toward the glow colour
    const tones = this.tones = P.TC.map(c3 => { let k = 0; while (k < 1 && lum(mix(c3, gc, k)) < .58) k += .05; return mix(c3, gc, k); });
    const deep = light ? mix(P.inkC, P.TC[2 % n6], .22) : mix(P.bgC, P.accC, .16);
    this.core = `rgb(${str(light ? mix(deep, P.inkC, .3) : mix(P.bgC, P.accC, .07))})`;
    this.deep = `rgb(${str(deep)})`;
    this.rim = `rgb(${str(light ? mix(deep, P.TC[0], .45) : mix(P.bgC, P.accC, .28))})`;
    this.blade = str(light ? mix(P.softC, P.TC[0], .42) : mix(P.accC, gc, .4)); this.bladeK = light ? .72 : .3;
    this.edge = light ? P.SOFT : P.GLOW;
    this.cloud = str(light ? mix(P.softC, P.TC[0], .45) : mix(P.bgC, P.accC, .26));
    this.moonC = `rgb(${str(mix(gc, P.accC, light ? .4 : .15))})`;
    // kaleidoscope source tile (transparent; mirrored into 12 wedges every frame)
    const E = this.E, rs = Math.max(.3, this.s * DPR * .72), n = Math.ceil(2 * E * rs), c = canvas(n, n), g = c.getContext('2d');
    g.scale(n / (2 * E), n / (2 * E)); g.translate(E, E); g.lineJoin = 'round';
    for (const sh of this.shards) {
      const [a, b, d] = sh.pts, t1 = str(tones[sh.c % n6]), t2 = str(tones[sh.c2 % n6]);
      const gr = g.createLinearGradient(a[0], a[1], (b[0] + d[0]) / 2, (b[1] + d[1]) / 2);
      if (sh.hi) { g.globalCompositeOperation = 'screen'; gr.addColorStop(0, `rgba(${P.GLOW},.9)`); gr.addColorStop(.45, `rgba(${t1},.6)`); gr.addColorStop(1, `rgba(${t2},.12)`); }
      else { g.globalCompositeOperation = 'source-over'; gr.addColorStop(0, `rgba(${t1},${sh.a})`); gr.addColorStop(1, `rgba(${t2},${sh.a * .12})`); }
      g.fillStyle = gr; g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.lineTo(d[0], d[1]); g.closePath(); g.fill();
      g.strokeStyle = `rgba(${this.edge},${sh.hi ? .6 : .22})`; g.lineWidth = 1; g.stroke();
    }
    g.globalCompositeOperation = 'source-over';
    g.strokeStyle = `rgba(${P.ACC},.6)`; g.lineWidth = 1.1; g.beginPath();
    for (const [a, r0, l] of this.lines) { const c0 = Math.cos(a), s0 = Math.sin(a); g.moveTo(c0 * r0, s0 * r0); g.lineTo(c0 * (r0 + l), s0 * (r0 + l)); }
    g.stroke();
    g.fillStyle = `rgba(${P.GLOW},.8)`; for (const [x, y, r] of this.dots) { g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill(); }
    this.tile = c;
    // offscreen layer: the kaleidoscope is composed here, then feathered out so it bleeds into the page
    const nk = Math.ceil(2 * this.Rk * Math.max(.3, this.s * DPR * .85));
    this.kc = canvas(nk, nk); this.kg = this.kc.getContext('2d');
  },
  // 12 wedges, every second one mirrored: the source drifts, turns and breathes underneath
  kaleido(t) {
    const Rk = this.Rk, M = 12, th = TAU / M, E = this.E, g = this.kg, nk = this.kc.width, sc = nk / (2 * Rk);
    g.setTransform(1, 0, 0, 1, 0, 0); g.globalCompositeOperation = 'source-over'; g.clearRect(0, 0, nk, nk);
    g.setTransform(sc, 0, 0, sc, nk / 2, nk / 2);
    const bg = g.createRadialGradient(0, 0, 0, 0, 0, Rk);
    bg.addColorStop(0, this.core); bg.addColorStop(.4, this.deep); bg.addColorStop(1, this.rim);
    g.fillStyle = bg; g.fillRect(-Rk, -Rk, 2 * Rk, 2 * Rk);
    const rot = -t * .045, sr = t * .07, ox = 120 * Math.cos(t * .11), oy = 120 * Math.sin(t * .083), z = 1 + .08 * Math.sin(t * .23);
    for (let i = 0; i < M; i++) {
      g.save(); g.rotate(rot + (i >> 1) * 2 * th); if (i & 1) { g.rotate(2 * th); g.scale(1, -1); }
      g.beginPath(); g.moveTo(0, 0); g.arc(0, 0, Rk + 4, -.004, th + .004); g.closePath(); g.clip();
      g.rotate(sr); g.scale(z, z); g.translate(ox, oy); g.drawImage(this.tile, -E, -E, 2 * E, 2 * E);
      g.restore();
    }
    // endless zoom: 12-point star rings grow out of the centre and fade away
    g.lineWidth = 1.2;
    for (let j = 0; j < 9; j++) {
      const u = ((j + t * .16) % 9) / 9, r = 16 * Math.pow(Rk * .9 / 16, u), al = Math.sin(Math.PI * u);
      g.strokeStyle = `rgba(${j % 2 ? P.ACC : this.edge},${.6 * al})`;
      g.beginPath();
      for (let k = 0; k <= 24; k++) { const a = k / 24 * TAU + u * 1.4 + rot, rr = k % 2 ? r * .74 : r; k ? g.lineTo(Math.cos(a) * rr, Math.sin(a) * rr) : g.moveTo(Math.cos(a) * rr, Math.sin(a) * rr); }
      g.stroke();
    }
    // feather: solid in the middle, fading to nothing toward the edges
    const fe = g.createRadialGradient(0, 0, Rk * .3, 0, 0, Rk);
    fe.addColorStop(0, 'rgba(0,0,0,1)'); fe.addColorStop(.45, 'rgba(0,0,0,.78)'); fe.addColorStop(1, 'rgba(0,0,0,0)');
    g.globalCompositeOperation = 'destination-in'; g.fillStyle = fe; g.fillRect(-Rk, -Rk, 2 * Rk, 2 * Rk);
    g.globalCompositeOperation = 'source-over';
    ctx.drawImage(this.kc, -Rk, -Rk, 2 * Rk, 2 * Rk);
    // warp sparkles flying outwards, 6-fold symmetric
    ctx.fillStyle = `rgb(${P.GLOW})`;
    for (const w of this.warp) {
      const u = (w.ph + t * .09) % 1, r = 10 * Math.pow(Rk * .75 / 10, u), sz = (3 + 15 * u) * w.sz, al = Math.sin(Math.PI * u);
      for (let k = 0; k < 6; k++) {
        const a = w.a + k * TAU / 6 + rot, x = Math.cos(a) * r, y = Math.sin(a) * r;
        glow(P.GLOW, x, y, sz * 2.4, al * .55); ctx.globalAlpha = al; star4(x, y, sz, a);
      }
    }
    ctx.globalAlpha = 1;
  },
  // translucent swirl blades on top of everything; they run off the screen and their twist breathes
  blades(t) {
    // reach 1800: past every screen corner, so the bands run off the screen instead of ending inside it
    const B = 7, R0 = 26, R1 = 1800, tw = 4 + .5 * Math.sin(t * .2), rot = t * .075, k = this.bladeK, N = 72;
    const gr = ctx.createRadialGradient(0, 0, 0, 0, 0, R1);
    gr.addColorStop(0, `rgba(${this.blade},0)`); gr.addColorStop(.11, `rgba(${this.blade},${.3 * k})`);
    gr.addColorStop(.3, `rgba(${this.blade},${.74 * k})`); gr.addColorStop(.6, `rgba(${this.blade},${.62 * k})`); gr.addColorStop(1, `rgba(${this.blade},${.4 * k})`);
    const gl = ctx.createRadialGradient(0, 0, 0, 0, 0, R1);
    gl.addColorStop(0, `rgba(${P.ACC},.55)`); gl.addColorStop(.35, `rgba(${P.ACC},1)`); gl.addColorStop(1, `rgba(${P.ACC},.6)`);
    for (let b = 0; b < B; b++) {
      const f0 = b / B * TAU + rot, A = [], Bp = [];
      for (let i = 0; i <= N; i++) {
        const u = i / N, r = R0 + (R1 - R0) * u, a1 = f0 + tw * Math.pow(u, .85), a2 = a1 + .34 * (1 - .3 * u) * Math.pow(Math.sin(Math.PI / 2 * Math.min(1, u * 2.2)), .8) + .05 * Math.sin(t * .5 + b + u * 4);
        A.push([Math.cos(a1) * r, Math.sin(a1) * r]); Bp.push([Math.cos(a2) * r, Math.sin(a2) * r]);
      }
      ctx.beginPath(); A.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); for (let i = N; i >= 0; i--) ctx.lineTo(Bp[i][0], Bp[i][1]); ctx.closePath();
      ctx.fillStyle = gr; ctx.fill();
      ctx.strokeStyle = gl; ctx.lineWidth = 1.7; ctx.beginPath(); Bp.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.stroke();
    }
  },
  rings(t) {
    ctx.strokeStyle = `rgba(${P.ACC},.5)`; ctx.lineWidth = 1.2;
    for (const r of [522, 640]) { circle(0, 0, r); ctx.stroke(); }
    ctx.lineCap = 'round'; ctx.lineWidth = 2.2; ctx.strokeStyle = `rgba(${P.INK},.3)`;
    ctx.setLineDash([.01, TAU * 580 / 180]); ctx.lineDashOffset = t * .025 * 580; circle(0, 0, 580); ctx.stroke();
    ctx.setLineDash([]); ctx.lineCap = 'butt';
    // star nodes riding the outer ring
    for (let i = 0; i < 4; i++) {
      const a = i * TAU / 4 - t * .03, x = Math.cos(a) * 640, y = Math.sin(a) * 640, p = .5 + .5 * Math.sin(t * 1.3 + i * 1.7);
      glow(P.GLOW, x, y, 70, .55 + .3 * p); glow(P.ACC, x, y, 34, .35 * p);
      ctx.fillStyle = P.ink; star4(x, y, 30 + 4 * p, 0); ctx.fillStyle = P.soft; star4(x, y, 21 + 3 * p, 0); ctx.fillStyle = P.acc; star4(x, y, 8, 0);
    }
  },
  eye(t) {
    glow(P.ACC, 0, 0, 90, .45 + .15 * Math.sin(t * 1.4)); glow(P.GLOW, 0, 0, 60, .95);
    ctx.fillStyle = P.soft; star4(0, 0, 34 + 4 * Math.sin(t * 1.4), t * .1); ctx.fillStyle = P.acc; star4(0, 0, 11, -t * .2);
  },
  orbits(t, front) {
    if (!front) { ctx.strokeStyle = `rgba(${P.ACC},.55)`; ctx.lineWidth = 1.2; ctx.beginPath(); ctx.ellipse(0, 0, 700, 230, -.36, 0, TAU); ctx.stroke(); }
    const c = Math.cos(-.36), s = Math.sin(-.36);
    for (let i = 0; i < 3; i++) {
      const u = t * .1 + i * TAU / 3 + .5;
      if ((Math.sin(u) > 0) !== front) continue;
      const ex = 700 * Math.cos(u), ey = 230 * Math.sin(u), sc = .8 + .2 * Math.sin(u);
      this.orb(ex * c - ey * s, ex * s + ey * c, (30 + 6 * i) * sc, i, t);
    }
  },
  orb(x, y, r, ti, t) {
    const tc = this.tones[(ti * 2 + 1) % this.tones.length];
    glow(P.GLOW, x, y, r * 2.6, .5);
    const g = ctx.createRadialGradient(x - r * .35, y - r * .4, r * .1, x, y, r);
    g.addColorStop(0, `rgb(${str(mix(tc, P.softC, .6))})`); g.addColorStop(.6, `rgb(${str(tc)})`); g.addColorStop(1, `rgb(${str(mix(tc, P.inkC, .22))})`);
    ctx.fillStyle = g; circle(x, y, r); ctx.fill();
    ctx.save(); circle(x, y, r); ctx.clip();
    glow(P.GLOW, x + r * .5 * Math.cos(t * .4 + ti), y + r * .3 * Math.sin(t * .5 + ti), r * .9, .55);
    glow(P.ACC, x - r * .4 * Math.cos(t * .3 + ti), y + r * .5, r * .7, .3);
    ctx.restore();
    ctx.strokeStyle = `rgba(${P.INK},.4)`; ctx.lineWidth = 1; circle(x, y, r); ctx.stroke();
    ctx.strokeStyle = `rgba(${this.edge},.7)`; ctx.lineWidth = Math.max(1, r * .07); ctx.beginPath(); ctx.arc(x, y, r * .82, Math.PI * 1.05, Math.PI * 1.55); ctx.stroke();
  },
  decor(t) {
    const hw = this.hw;
    // crescent moon, top right, in a ticking halo
    const mx = hw - 200, my = -360, mr = 66;
    glow(P.GLOW, mx, my, mr * 2.6, .7);
    ctx.save(); ctx.translate(mx, my);
    ctx.strokeStyle = `rgba(${P.INK},.45)`; ctx.lineWidth = 1; circle(0, 0, mr * 1.32); ctx.stroke();
    ctx.beginPath(); for (let i = 0; i < 48; i++) { const a = i / 48 * TAU + t * .04, l = i % 4 ? 5 : 12, c = Math.cos(a), s = Math.sin(a); ctx.moveTo(c * mr * 1.45, s * mr * 1.45); ctx.lineTo(c * (mr * 1.45 + l), s * (mr * 1.45 + l)); }
    ctx.stroke();
    const g = ctx.createLinearGradient(-mr, -mr, mr, mr); g.addColorStop(0, P.glow); g.addColorStop(1, this.moonC);
    ctx.strokeStyle = `rgba(${P.INK},.25)`; ctx.lineWidth = 1; circle(0, 0, mr); ctx.stroke();
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, mr, 0, TAU); ctx.arc(-mr * .42, -mr * .2, mr * .88, 0, TAU, true); ctx.fill('evenodd');
    ctx.strokeStyle = `rgba(${P.INK},.6)`; ctx.lineWidth = 1.4; ctx.stroke();
    ctx.fillStyle = P.acc; star4(-mr * .3, -mr * .05, 11 + 2 * Math.sin(t * 1.5), 0);
    ctx.restore();
  },
  // swirling cloud curls in the lower corners (anchored to the bottom edge, so tall phone screens keep them there)
  clouds(t) {
    const hw = this.hw, hh = this.hh;
    for (const [x, y, dir, sc] of [[-hw + 170, hh - 230, 1, .9], [hw - 110, hh - 220, -1, .85]]) {
      ctx.save(); ctx.translate(x + 10 * Math.sin(t * .25 + dir), y + 5 * Math.sin(t * .31)); ctx.scale(dir * sc, sc);
      ctx.fillStyle = `rgba(${this.cloud},.9)`; ctx.strokeStyle = `rgba(${P.INK},.42)`; ctx.lineWidth = 1.3;
      const top = () => { ctx.moveTo(-230, 150); ctx.bezierCurveTo(-180, 40, -80, 60, -40, 10); ctx.bezierCurveTo(10, -60, 120, -70, 170, -10); ctx.bezierCurveTo(230, 60, 330, 40, 420, 120); };
      ctx.beginPath(); top(); ctx.bezierCurveTo(470, 170, 480, 300, 480, 520); ctx.lineTo(-300, 520); ctx.bezierCurveTo(-300, 330, -270, 220, -230, 150); ctx.fill();
      ctx.beginPath(); top(); ctx.stroke();
      for (const [cx, cy, r, sp] of [[-20, 40, 62, .12], [120, 10, 46, -.15], [-130, 90, 34, .18], [250, 80, 30, -.1]]) {
        ctx.fillStyle = `rgba(${this.cloud},.95)`; circle(cx, cy, r); ctx.fill();
        ctx.beginPath();
        for (let i = 0; i <= 50; i++) { const u = i / 50, a = u * 2.3 * Math.PI + t * sp, rr = r * (1 - u * .82); const X = cx + Math.cos(a) * rr, Y = cy + Math.sin(a) * rr; i ? ctx.lineTo(X, Y) : ctx.moveTo(X, Y); }
        ctx.stroke();
      }
      ctx.restore();
    }
  },
  draw(t, dt) {
    const s = this.s, cx = W / 2, cy = H / 2;
    const L = (d, fn) => { ctx.save(); ctx.translate(cx + px * d * 42, cy + py * d * 30); ctx.scale(s, s); fn(); ctx.restore(); };
    glow(P.GLOW, cx, cy, Math.min(W, H) * .62, .55);
    L(.28, () => this.decor(t));
    L(.5, () => this.kaleido(t));
    L(.6, () => { this.orbits(t, false); this.rings(t); });
    L(.8, () => { this.blades(t); this.eye(t); });
    L(.92, () => this.orbits(t, true));
    L(1.05, () => this.clouds(t));
    drawParticles(this.ps, t, dt, { rise: 5, wind: 2, par: 36, size: 2.4, alpha: .55 });
  },
};

// =====================================================================
// Scene 8 — black-hole kaleidoscope: an endless tunnel of mirrored crystal rings sucked into a bright core,
// tilted accretion disk, light streams and motes spiralling in
// =====================================================================
const S8 = {
  orig: { bg: '#dddaf3', ink: '#2e2b6c', acc: '#dfb765', soft: '#f7f5ff', glow: '#fff4dc', vig: 'rgba(46,42,118,.24)',
    tones: ['#a79bf0', '#cac1fa', '#7d79d8', '#b4caf8', '#e7cbf2', '#f0dcae'] },
  parts: p => [p.GLOW, p.ACC, p.T[0], p.SOFT],
  Rk: 1000, q: 2.2, tw: .9,
  init() {
    const R = rng(83), lq = this.lq = Math.log(this.q), hs = TAU / 24;
    // crystal shards of one half-sector, in log-polar units (u = angle, v = ln(Rk / r)); tips point inwards
    const sh = [];
    for (let i = 0; i < 40; i++) {
      const cu = -.04 + R() * (hs + .08), cv = .04 + R() * (lq - .08), len = .05 + R() * .24, w = .02 + R() * .09, k = .4 + R() * .6;
      const d = R() < .75 ? Math.PI / 2 + (R() - .5) * .9 : R() * TAU, ux = Math.cos(d), uy = Math.sin(d), bx = cu - ux * len / 2, by = cv - uy * len / 2;
      sh.push({ pts: [[cu + ux * len / 2, cv + uy * len / 2], [bx + uy * w / 2, by - ux * w / 2], [bx - uy * w / 2 * k, by + ux * w / 2 * k]],
        c: (R() * 6) | 0, c2: (R() * 6) | 0, a: .35 + R() * .45, hi: R() < .22 });
    }
    // crystal kites on the mirror lines: this half plus its mirror image make one whole kite
    sh.push({ pts: [[hs, .05], [hs - .085, .2], [hs, lq * .5]], c: 1, c2: 3, a: .8, hi: true });
    sh.push({ pts: [[0, lq * .53], [.075, lq * .66], [0, lq - .03]], c: 0, c2: 4, a: .75, hi: false });
    this.shards = sh;
    this.dots = Array.from({ length: 10 }, () => [R() * hs, .03 + R() * (lq - .06), .8 + R() * 1.6]);
    this.motes = Array.from({ length: 26 }, () => ({ th: R() * TAU / 6, ph: R(), sp: .045 + R() * .05, sz: .6 + R() * .9, gold: R() < .3 }));
    this.pv = [0, 0]; this.cs = [];
  },
  rebuild() {
    this.s = Math.min(W, H) / 1000 * .82; this.hw = W / this.s / 2; this.hh = H / this.s / 2;
    const lum = c3 => (c3[0] * .3 + c3[1] * .59 + c3[2] * .11) / 255, gc = hex(P.glow), n6 = P.TC.length;
    const light = lum(P.bgC) > .5;
    // no dark crystals: dark palette tones are lifted toward the glow colour
    const tones = P.TC.map(c3 => { let k = 0; while (k < 1 && lum(mix(c3, gc, k)) < .58) k += .05; return mix(c3, gc, k); });
    const deep = light ? mix(P.inkC, P.TC[2 % n6], .42) : mix(P.bgC, P.accC, .16), rim = light ? mix(deep, P.TC[0], .5) : mix(P.bgC, P.accC, .3);
    const edge = this.edge = light ? P.SOFT : P.GLOW;
    this.stream = str(light ? mix(P.softC, P.TC[1 % n6], .3) : mix(P.accC, gc, .45));
    this.moonC = `rgb(${str(mix(gc, P.accC, light ? .4 : .15))})`;
    this.holeC = str(mix(gc, tones[1 % n6], .3)); this.holeRim = str(mix(tones[0], gc, .2));
    this.bandC = str(light ? mix(tones[1 % n6], gc, .15) : mix(P.accC, gc, .3));
    // one ring of the tunnel: 12 sectors, each a mirrored pair, twisted into a spiral; nested copies of it make the tunnel
    const Rk = this.Rk, lq = this.lq, tw = this.tw, hs = TAU / 24, rin = Rk / this.q;
    const rs = clamp(this.s * DPR * FS, .25, 1.3), n = Math.ceil(2 * Rk * rs), c = canvas(n, n), g = c.getContext('2d');
    g.scale(n / (2 * Rk), n / (2 * Rk)); g.translate(Rk, Rk); g.lineJoin = 'round';
    const at = (al, v) => { const r = Rk * Math.exp(-v), a = al + tw * v / lq; return [Math.cos(a) * r, Math.sin(a) * r]; };
    const bg = g.createRadialGradient(0, 0, rin, 0, 0, Rk);
    bg.addColorStop(0, `rgb(${str(rim)})`); bg.addColorStop(1, `rgb(${str(deep)})`);
    g.fillStyle = bg; g.beginPath(); g.arc(0, 0, Rk, 0, TAU); g.arc(0, 0, rin * .78, 0, TAU, true); g.fill('evenodd');
    const vA = -.012, vB = lq + .012, rA = Rk * Math.exp(-vA), rB = Rk * Math.exp(-vB), tA = tw * vA / lq, tB = tw * vB / lq;
    for (let h = 0; h < 24; h++) {
      const a0 = h * hs, mir = h & 1, map = (u, v) => at(a0 + (mir ? hs - u : u), v);
      g.save(); g.beginPath();
      for (let i = 0; i <= 24; i++) { const [x, y] = at(a0, vA + (vB - vA) * i / 24); i ? g.lineTo(x, y) : g.moveTo(x, y); }
      g.arc(0, 0, rB, a0 + tB, a0 + hs + tB);
      for (let i = 24; i >= 0; i--) { const [x, y] = at(a0 + hs, vA + (vB - vA) * i / 24); g.lineTo(x, y); }
      g.arc(0, 0, rA, a0 + hs + tA, a0 + tA, true);
      g.clip();
      for (const sh of this.shards) {
        const pts = sh.pts.map(([u, v]) => [u, clamp(v, .012, lq - .012)]), path = [];
        for (let e = 0; e < 3; e++) {
          const [u0, v0] = pts[e], [u1, v1] = pts[(e + 1) % 3];
          for (let j = 0; j < 4; j++) path.push(map(u0 + (u1 - u0) * j / 4, v0 + (v1 - v0) * j / 4));
        }
        const p0 = path[0], p1 = path[4], p2 = path[8], t1 = str(tones[sh.c % n6]), t2 = str(tones[sh.c2 % n6]);
        const gr = g.createLinearGradient(p0[0], p0[1], (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2);
        if (sh.hi) { g.globalCompositeOperation = 'screen'; gr.addColorStop(0, `rgba(${P.GLOW},.9)`); gr.addColorStop(.45, `rgba(${t1},.6)`); gr.addColorStop(1, `rgba(${t2},.12)`); }
        else { g.globalCompositeOperation = 'source-over'; gr.addColorStop(0, `rgba(${t1},${sh.a})`); gr.addColorStop(1, `rgba(${t2},${sh.a * .12})`); }
        g.fillStyle = gr; g.beginPath(); path.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.closePath(); g.fill();
        g.strokeStyle = `rgba(${edge},${sh.hi ? .6 : .22})`; g.lineWidth = 1.3 * Math.exp(-(pts[0][1] + pts[1][1] + pts[2][1]) / 3); g.stroke();
      }
      g.globalCompositeOperation = 'source-over'; g.fillStyle = `rgba(${P.GLOW},.8)`;
      for (const [u, v, r] of this.dots) { const [x, y] = map(u, v); g.beginPath(); g.arc(x, y, r * Math.exp(-v), 0, TAU); g.fill(); }
      g.restore();
    }
    // gold lattice: two zigzags per sector cross at the sector centre, where the star flares sit
    g.strokeStyle = `rgba(${P.ACC},.85)`; g.lineWidth = 1.5; g.beginPath();
    for (let s = 0; s < 12; s++) {
      const a = s * 2 * hs, m = at(a + hs, lq / 2);
      for (const [p, e] of [[at(a, 0), at(a + 2 * hs, lq)], [at(a + 2 * hs, 0), at(a, lq)]]) { g.moveTo(p[0], p[1]); g.lineTo(m[0], m[1]); g.lineTo(e[0], e[1]); }
    }
    g.stroke();
    g.strokeStyle = `rgba(${edge},.35)`; g.lineWidth = 1; g.beginPath(); g.arc(0, 0, Rk * Math.exp(-lq / 2), 0, TAU); g.stroke();
    g.fillStyle = `rgba(${edge},.6)`;
    for (let i = 0; i < 96; i++) { const a = i / 96 * TAU, r = Rk * .955; g.beginPath(); g.arc(Math.cos(a) * r, Math.sin(a) * r, 1.6, 0, TAU); g.fill(); }
    // smaller copies for the far rings (no shimmer when the ring is drawn tiny)
    this.mips = [c];
    for (let i = 0; i < 2; i++) {
      const p = this.mips[i], m = canvas(p.width / this.q, p.height / this.q), mg = m.getContext('2d');
      mg.imageSmoothingQuality = 'high'; mg.drawImage(p, 0, 0, m.width, m.height); this.mips.push(m);
    }
    this.fr = Rk * Math.exp(-lq / 2); this.fa = hs + tw / 2;
    // star flare sprites in three designs (4-point star with rays, eight-point star in a ring, jewel), one alpha each
    const fz = Math.ceil(clamp(44 * 6.8 * this.s * DPR * FS, 64, 420)), u0 = fz / 6.8;
    this.fls = [0, 1, 2].map(kind => {
      const f = canvas(fz, fz), fg = f.getContext('2d');
      fg.translate(fz / 2, fz / 2);
      const rad = (col, r, a) => { const gg = fg.createRadialGradient(0, 0, 0, 0, 0, r); gg.addColorStop(0, `rgba(${col},${a})`); gg.addColorStop(.3, `rgba(${col},${a * .6})`); gg.addColorStop(1, `rgba(${col},0)`); fg.fillStyle = gg; fg.fillRect(-r, -r, 2 * r, 2 * r); };
      const st = (r, k, rot) => { fg.save(); fg.rotate(rot); fg.beginPath(); fg.moveTo(0, -r); fg.quadraticCurveTo(k, -k, r, 0); fg.quadraticCurveTo(k, k, 0, r); fg.quadraticCurveTo(-k, k, -r, 0); fg.quadraticCurveTo(-k, -k, 0, -r); fg.fill(); fg.restore(); };
      const dot = (x, y, r) => { fg.beginPath(); fg.arc(x, y, r, 0, TAU); fg.fill(); };
      rad(P.GLOW, u0 * 3.4, .8); rad(P.ACC, u0 * 1.6, .45);
      if (kind === 1) {
        fg.fillStyle = P.glow; st(u0 * 2.2, u0 * .05, Math.PI / 4);
        fg.strokeStyle = `rgba(${P.INK},.5)`; fg.lineWidth = u0 * .05; fg.beginPath(); fg.arc(0, 0, u0 * 1.2, 0, TAU); fg.stroke();
        fg.fillStyle = P.ink; st(u0 * .95, u0 * .15, 0); st(u0 * .62, u0 * .1, Math.PI / 4);
        fg.fillStyle = P.soft; st(u0 * .66, u0 * .1, 0); st(u0 * .4, u0 * .07, Math.PI / 4);
        fg.fillStyle = P.acc; dot(0, 0, u0 * .12);
      } else if (kind === 2) {
        fg.fillStyle = P.glow; st(u0 * 2.6, u0 * .05, 0);
        const rh = (w, h) => { fg.beginPath(); fg.moveTo(0, -h); fg.lineTo(w, 0); fg.lineTo(0, h); fg.lineTo(-w, 0); fg.closePath(); fg.fill(); };
        fg.fillStyle = P.ink; rh(u0 * .5, u0 * .95); fg.fillStyle = P.soft; rh(u0 * .33, u0 * .7); fg.fillStyle = P.acc; rh(u0 * .13, u0 * .3);
        fg.fillStyle = P.ink; for (const d of [-1, 1]) { dot(d * u0 * .85, 0, u0 * .08); dot(d * u0 * .62, -u0 * .62, u0 * .05); dot(d * u0 * .62, u0 * .62, u0 * .05); }
      } else {
        fg.fillStyle = P.glow; st(u0 * 2.5, u0 * .06, 0); st(u0 * 1.5, u0 * .05, Math.PI / 4);
        fg.fillStyle = P.ink; st(u0, u0 * .16, 0); fg.fillStyle = P.soft; st(u0 * .72, u0 * .115, 0); fg.fillStyle = P.acc; st(u0 * .28, u0 * .045, 0);
      }
      return f;
    });
  },
  // nested copies of the ring shrink towards the core forever; each turns a little more (spiral) and the far ones sit deeper
  tunnel(t) {
    const Rk = this.Rk, q = this.q, ph = (t * .09) % 1, step = this.tw + .12 * Math.sin(t * .12), rot = t * .03, [vx, vy] = this.pv;
    const cs = this.cs = [];
    for (let k = -2; k < 11; k++) {
      const e = k + ph, sc = Math.pow(q, -e);
      if (Rk / q * sc > 1600) continue;
      if (Rk * sc < 4) break;
      const r0 = rot + step * e, dk = .2 + .8 * Math.min(1, Math.sqrt(sc / 1.2)), m = this.mips[sc > .45 ? 0 : sc > .2 ? 1 : 2];
      ctx.save(); ctx.translate(vx * dk, vy * dk); ctx.rotate(r0); ctx.drawImage(m, -Rk * sc, -Rk * sc, 2 * Rk * sc, 2 * Rk * sc); ctx.restore();
      cs.push([e, sc, r0, dk, k]);
    }
    // suction wave: a ring of light contracts, faster and faster, into the core
    const u = (t / 6.5) % 1, pr = 1250 * (1 - u * u), pa = Math.pow(Math.sin(Math.PI * u), .8), pd = .2 + .8 * Math.min(1, Math.sqrt(pr / Rk / 1.2));
    ctx.save(); ctx.translate(vx * pd, vy * pd);
    ctx.strokeStyle = `rgba(${this.edge},${.3 * pa})`; ctx.lineWidth = 2 + 12 * (1 - u); circle(0, 0, pr); ctx.stroke();
    ctx.strokeStyle = `rgba(${P.ACC},${.6 * pa})`; ctx.lineWidth = 1.3; circle(0, 0, pr); ctx.stroke();
    ctx.restore();
    // light at the end of the tunnel
    ctx.save(); ctx.translate(vx * .25, vy * .25); glow(P.GLOW, 0, 0, 640, .55); glow(P.GLOW, 0, 0, 280, .6); ctx.restore();
    // fade toward the edges so the tunnel bleeds into the page
    ctx.save(); ctx.translate(vx * .9, vy * .9);
    const fe = ctx.createRadialGradient(0, 0, 420, 0, 0, 1450), b = str(P.bgC);
    fe.addColorStop(0, `rgba(${b},0)`); fe.addColorStop(.5, `rgba(${b},.28)`); fe.addColorStop(1, `rgba(${b},.7)`);
    ctx.fillStyle = fe; ctx.fillRect(-2600, -1800, 5200, 3600);
    ctx.restore();
    // star flares where the gold zigzags cross, riding the rings inwards
    for (const [e, sc, r0, dk, k] of cs) {
      const r = this.fr * sc, sz = Math.min(44, r * .068), en = clamp((r - 40) / 170, 0, 1) * clamp((1350 - r) / 520, 0, 1);
      if (sz < 2 || en <= 0) continue;
      for (let s = 0; s < 12; s += 2) {
        const a = r0 + s * TAU / 12 + this.fa, x = vx * dk + Math.cos(a) * r, y = vy * dk + Math.sin(a) * r, fs = sz * (s % 4 ? .82 : 1);
        ctx.globalAlpha = en * (.65 + .35 * Math.sin(t * 1.5 + s * 1.9 + e * 2.3));
        ctx.drawImage(this.fls[((s >> 1) + k + 30) % 3], x - fs * 3.4, y - fs * 3.4, fs * 6.8, fs * 6.8);
      }
    }
    ctx.globalAlpha = 1;
  },
  // luminous streams spiralling in; dashes flow along them toward the core
  streams(t) {
    const S = 5, R0 = 1500, R1 = 30, N = 70, rot = t * .05;
    const gr = ctx.createRadialGradient(0, 0, 0, 0, 0, R0), c = this.stream;
    gr.addColorStop(0, `rgba(${c},0)`); gr.addColorStop(.06, `rgba(${c},.5)`); gr.addColorStop(.35, `rgba(${c},.9)`); gr.addColorStop(.75, `rgba(${c},.5)`); gr.addColorStop(1, `rgba(${c},0)`);
    ctx.lineCap = 'round'; ctx.strokeStyle = gr;
    for (let i = 0; i < S; i++) {
      const a0 = i * TAU / S + rot, w = .62 + .06 * Math.sin(t * .17 + i * 1.3);
      const path = (da, dw) => {
        ctx.beginPath();
        for (let j = 0; j <= N; j++) { const r = R0 * Math.pow(R1 / R0, j / N), a = a0 + da + (w + dw) * Math.log(R0 / r); j ? ctx.lineTo(Math.cos(a) * r, Math.sin(a) * r) : ctx.moveTo(Math.cos(a) * r, Math.sin(a) * r); }
      };
      ctx.globalAlpha = .16; ctx.lineWidth = 46; path(0, 0); ctx.stroke();
      for (let j = 0; j < 5; j++) {
        ctx.globalAlpha = .38 + .12 * (j % 2); ctx.lineWidth = .8 + (j % 3) * .7;
        ctx.setLineDash([60 + j * 23, 30 + j * 17]); ctx.lineDashOffset = -t * (90 + j * 14);
        path((j - 2) * .028, (j - 2) * .012); ctx.stroke();
      }
      ctx.setLineDash([]);
    }
    ctx.globalAlpha = 1; ctx.lineCap = 'butt';
  },
  // the black hole, drawn in light: streams of softly broken light pour in along a whirlpool and melt into a
  // bright well with no rim; faint rings keep sliding down into it and each suction wave lands with a flash
  core(t) {
    const p = .5 + .5 * Math.sin(t * 1.2), u = (t / 6.5) % 1, fl = Math.exp(-Math.pow(Math.min(u, 1 - u) * 14, 2)), RH = 96, R0 = 470;
    glow(P.ACC, 0, 0, 340, .2 + .08 * p + .25 * fl); glow(P.GLOW, 0, 0, 330 * (1 + .15 * fl), .75);
    const spiral = (a0, r0, r1, n, tw) => {
      ctx.beginPath();
      for (let j = 0; j <= n; j++) { const r = r0 * Math.pow(r1 / r0, j / n), a = a0 + tw * Math.log(r0 / r); j ? ctx.lineTo(Math.cos(a) * r, Math.sin(a) * r) : ctx.moveTo(Math.cos(a) * r, Math.sin(a) * r); }
    };
    // each stream fades in from the outside and dissolves into the light in the middle
    const fade = (c, a, R) => {
      const g = ctx.createRadialGradient(0, 0, 0, 0, 0, R);
      g.addColorStop(0, `rgba(${c},0)`); g.addColorStop(.16, `rgba(${c},${a * .45})`); g.addColorStop(.36, `rgba(${c},${a})`); g.addColorStop(.7, `rgba(${c},${a * .55})`); g.addColorStop(1, `rgba(${c},0)`);
      return g;
    };
    const band = fade(this.bandC, .32, R0), lt = fade(this.edge, .95, R0), gd = fade(P.ACC, .85, R0);
    ctx.lineCap = 'round';
    for (let i = 0; i < 12; i++) {
      const a0 = i * TAU / 12 + t * .42, tw = 2.2 + .18 * Math.sin(i * 2.3);
      ctx.strokeStyle = band; ctx.lineWidth = 12 + 7 * (i % 3); spiral(a0, R0, 12, 64, tw); ctx.stroke();
      ctx.strokeStyle = i % 3 ? lt : gd; ctx.lineWidth = i % 3 ? 2.6 : 1.8;
      ctx.setLineDash([46 + 9 * (i % 5), 9 + 3 * (i % 3)]); ctx.lineDashOffset = -t * (56 + 8 * (i % 4)) - i * 31; ctx.stroke();
    }
    ctx.setLineDash([]);
    // the well: pure light
    const hg = ctx.createRadialGradient(0, 0, 0, 0, 0, RH * 1.8);
    hg.addColorStop(0, `rgba(${P.GLOW},1)`); hg.addColorStop(.3, `rgba(${P.GLOW},.96)`); hg.addColorStop(.6, `rgba(${this.holeC},.6)`); hg.addColorStop(1, `rgba(${this.holeC},0)`);
    ctx.fillStyle = hg; circle(0, 0, RH * 1.8); ctx.fill();
    // faint rings sliding down the well, broken curls of light turning into it
    ctx.lineWidth = 1.2;
    for (let j = 0; j < 6; j++) {
      const v = (j / 6 + t * .22) % 1, r = RH * 1.5 * Math.pow(1 - v, 1.5);
      ctx.strokeStyle = `rgba(${P.ACC},${.45 * Math.sin(Math.PI * v)})`; circle(0, 0, r); ctx.stroke();
    }
    ctx.strokeStyle = fade(this.holeRim, .6, RH * 1.5); ctx.lineWidth = 1.4; ctx.setLineDash([16, 8]); ctx.lineDashOffset = -t * 34;
    for (let i = 0; i < 8; i++) { spiral(i * TAU / 8 + t * 1.1, RH * 1.5, 3, 36, 1.7); ctx.stroke(); }
    ctx.setLineDash([]); ctx.lineCap = 'butt';
    glow(P.GLOW, 0, 0, RH * 1.1, .85 + .15 * fl); glow(P.GLOW, 0, 0, RH * .5, 1);
  },
  // motes fall in (free fall: slow far out, whooshing at the end) with 6-fold symmetry
  inflow(t) {
    const R0 = 1450, K = .55, rot = t * .03, [vx, vy] = this.pv;
    const pos = (m, tau) => { const r = R0 * Math.pow(1 - tau, 2 / 3); return [r, m.th + rot + K * (Math.sqrt(R0 / Math.max(r, 1)) - 1)]; };
    ctx.lineCap = 'round';
    for (const m of this.motes) {
      const tau = (m.ph + t * m.sp) % 1, r = R0 * Math.pow(1 - tau, 2 / 3);
      if (r < 26) continue;
      const al = clamp(tau / .12, 0, 1) * clamp((r - 26) / 110, 0, 1), dk = .25 + .7 * Math.sqrt(r / R0), ox = vx * dk, oy = vy * dk;
      const pts = [0, .006, .012, .018, .024].map(d => pos(m, Math.max(0, tau - d))), lw = m.sz * (.8 + 2 * Math.sqrt(r / R0));
      for (let j = 0; j < 6; j++) {
        const o = j * TAU / 6;
        ctx.lineWidth = lw; ctx.strokeStyle = `rgba(${m.gold ? P.ACC : P.GLOW},${al * .85})`; ctx.beginPath();
        pts.forEach(([rr, aa], i) => { const x = ox + Math.cos(aa + o) * rr, y = oy + Math.sin(aa + o) * rr; i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
        ctx.stroke();
        glow(P.GLOW, ox + Math.cos(pts[0][1] + o) * r, oy + Math.sin(pts[0][1] + o) * r, lw * 4, al * .5);
      }
    }
    ctx.lineCap = 'butt';
  },
  moon(x, y, r, ph) {
    ctx.save(); ctx.translate(x, y); if (ph > .5) { ctx.scale(-1, 1); ph = 1 - ph; }
    ctx.fillStyle = `rgba(${this.edge},.35)`; circle(0, 0, r); ctx.fill();
    if (ph > .01) {
      const k = Math.cos(ph * TAU), g = ctx.createLinearGradient(-r, -r, r, r); g.addColorStop(0, P.glow); g.addColorStop(1, this.moonC);
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, r, -Math.PI / 2, Math.PI / 2); ctx.ellipse(0, 0, Math.abs(k) * r, r, 0, Math.PI / 2, -Math.PI / 2, k > 0); ctx.fill();
    }
    ctx.strokeStyle = `rgba(${P.INK},.55)`; ctx.lineWidth = 1.1; circle(0, 0, r); ctx.stroke();
    ctx.restore();
  },
  // floating side ornaments (no rails): every spot gets its own charm design, the two sides differ;
  // moon phases in a row on the left, on an arc around the star on the right; compass rose top right
  decor(t) {
    const hw = this.hw, hh = this.hh, ph = [.12, .25, .5, .75, .88], K = [[1, 3, 2, 4, 5], [4, 5, 0, 3, 1]];
    for (const sd of [-1, 1]) {
      const x = sd * (hw - 175), y0 = hh - 150, p = .5 + .5 * Math.sin(t * 1.1 + sd), ks = K[sd < 0 ? 0 : 1];
      [-y0, -y0 * .55, 0, y0 * .55, y0].forEach((y, i) => {
        const mid = i === 2, r = mid ? 22 + 2 * p : i & 1 ? 10 : 13, yy = y + (mid ? 0 : 5 * Math.sin(t * .6 + i * 1.7 + sd));
        glow(P.GLOW, x, yy, mid ? 60 : r * 2.8, mid ? .7 : .55); if (mid) glow(P.ACC, x, yy, 30, .3 + .3 * p);
        charm(x, yy, r, ks[i], P.soft);
      });
      ctx.fillStyle = `rgba(${P.INK},.35)`;
      for (const y of [-y0 * .78, -y0 * .3, y0 * .3, y0 * .78]) { circle(x + sd * 6 * Math.sin(y), y, 1.6); ctx.fill(); }
      if (sd < 0) for (let i = 0; i < 5; i++) this.moon(x + 50 + i * 34, 0, 9 + i * .9, ph[i]);
      else for (let i = 0; i < 5; i++) { const a = Math.PI * (-.34 + i * .17); this.moon(x + Math.cos(a) * 72, Math.sin(a) * 72, i === 2 ? 12 : 9.5, ph[4 - i]); }
    }
    const cx = hw - 260, cy = -hh + 195, R = 50;
    glow(P.GLOW, cx, cy, R * 2.5, .6);
    ctx.strokeStyle = `rgba(${P.ACC},.85)`; ctx.lineWidth = 1.2; circle(cx, cy, R); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(cx - R * 1.6, cy); ctx.lineTo(cx + R * 1.6, cy); ctx.moveTo(cx, cy - R * 1.6); ctx.lineTo(cx, cy + R * 1.6); ctx.stroke();
    ctx.strokeStyle = `rgba(${P.INK},.4)`; ctx.lineWidth = 1; circle(cx, cy, R * .64); ctx.stroke();
    ctx.beginPath();
    for (let i = 0; i < 32; i++) { const a = i / 32 * TAU + t * .05, l = i % 4 ? 4 : 9, c = Math.cos(a), s = Math.sin(a); ctx.moveTo(cx + c * (R + 4), cy + s * (R + 4)); ctx.lineTo(cx + c * (R + 4 + l), cy + s * (R + 4 + l)); }
    ctx.stroke();
    ctx.fillStyle = P.acc; for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { ctx.beginPath(); ctx.arc(cx + dx * R * 1.6, cy + dy * R * 1.6, 2.4, 0, TAU); ctx.fill(); }
    charm(cx, cy, R * .7, 5, P.soft);
  },
  draw(t, dt) {
    const s = this.s;
    this.pv = [px * 46 / s, py * 32 / s];
    const at = (d, fn) => { ctx.save(); ctx.translate(this.pv[0] * d, this.pv[1] * d); fn(); ctx.restore(); };
    ctx.save(); ctx.translate(W / 2, H / 2); ctx.scale(s, s);
    this.tunnel(t);
    at(.6, () => this.streams(t));
    at(.25, () => this.core(t));
    this.inflow(t);
    at(.3, () => this.decor(t));
    ctx.restore();
  },
};

// =====================================================================
// Scene 9 — octagon bloom: an eight-petal crystal lotus that never stops blooming (new rings of petals open
// in its heart and spread outwards), the outer petals break loose into a mirrored storm of thousands of
// petals; kaleidoscope halo, octagon star geometry and an orbit ring around it
// =====================================================================
const S9 = {
  orig: { bg: '#e9e4fa', ink: '#5b59b4', acc: '#9893e3', soft: '#fbf8ff', glow: '#fffaff', vig: 'rgba(92,86,178,.18)',
    tones: ['#b5a8f3', '#d3d1fa', '#9894e4', '#a2a5e8', '#e5d5fa', '#d0bbf9'] },
  parts: p => [p.GLOW, p.ACC, p.T[0], p.SOFT],
  Rk: 900, q: 1.42, v: .15, R0: 22, Rf0: 420, Rf1: 640,
  init() {
    const R = rng(97), E = this.E = 900;
    // crystal shards of the halo's source tile, long axis pointing at the centre
    this.shards = Array.from({ length: 520 }, () => {
      const r = Math.sqrt(R()) * E, a = R() * TAU, len = 30 + R() * 130, w = 10 + R() * 44, d = a + Math.PI + (R() - .5) * .9;
      const cx = Math.cos(a) * r, cy = Math.sin(a) * r, ux = Math.cos(d), uy = Math.sin(d), bx = cx - ux * len / 2, by = cy - uy * len / 2, k = .4 + R() * .6;
      return { pts: [[cx + ux * len / 2, cy + uy * len / 2], [bx + uy * w / 2, by - ux * w / 2], [bx - uy * w / 2 * k, by + ux * w / 2 * k]],
        c: (R() * 6) | 0, c2: (R() * 6) | 0, a: .25 + R() * .4, hi: R() < .25 };
    });
    this.lines = Array.from({ length: 60 }, () => [R() * TAU, R() * E * .9, 60 + R() * 200]);
    this.dots = Array.from({ length: 200 }, () => [(R() - .5) * 2 * E, (R() - .5) * 2 * E, .8 + R() * 2]);
    // petal storm: every petal is drawn 16 times (8 turns, each one mirrored), like in a kaleidoscope
    this.fly = Array.from({ length: 128 }, (_, i) => ({ front: i % 9 < 5, th: R() * TAU / 16, ph: R(), sp: .035 + R() * .035, sz: .6 + R() * .8,
      spin: (R() - .5) * 2.4, fl: .8 + R() * 2.6, fp: R() * TAU, v: (R() * 3) | 0, curl: (R() < .8 ? 1 : -1) * (.12 + R() * .3), wob: R() * TAU, hi: R() < .1 }));
    this.spk = [];
    while (this.spk.length < 28) { const u = R() * 2 - 1, w = R() * 2 - 1; if ((u / .6) ** 2 + (w / 1.1) ** 2 < 1) continue; this.spk.push([u, w, 3 + R() * R() * 9, R() * TAU, .5 + R() * 1.5]); }
    this.curl = S6.mkCurl();
    this.ps = particles(80, 29);
    this.pv = [0, 0];
  },
  // one painted lotus petal, tip up, base at the bottom centre: a watercolour wash (deeper at the base,
  // pale at the tip), soft shading on one side, pigment pooled along the edge, fine curved veins, paper
  // grain and a drawn outline. Only the soft copies get a margin of PAD on every side (room to blur into).
  PAD: .12,
  mkPetal(h, tA, tB, tC, ink) {
    const w = Math.ceil(h * .78), c = canvas(w, h), g = c.getContext('2d');
    const L = h * .95, n6 = this.tones.length, hi = this.edge, sh = this.shade, R = rng(h * 31 + tA.length * 7 + tC.length);
    g.translate(w / 2, h * .985); g.scale(L, L); g.lineJoin = 'round'; g.lineCap = 'round';
    const out = (k, dy) => {
      g.beginPath(); g.moveTo(0, dy);
      g.bezierCurveTo(-.27 * k, dy - .06 * k, -.41 * k, dy - .34 * k, -.34 * k, dy - .6 * k);
      g.bezierCurveTo(-.28 * k, dy - .8 * k, -.1 * k, dy - .9 * k, 0, dy - k);
      g.bezierCurveTo(.1 * k, dy - .9 * k, .28 * k, dy - .8 * k, .34 * k, dy - .6 * k);
      g.bezierCurveTo(.41 * k, dy - .34 * k, .27 * k, dy - .06 * k, 0, dy);
      g.closePath();
    };
    out(1, 0); g.save(); g.clip();
    // watercolour wash, base to tip
    let gr = g.createLinearGradient(0, 0, 0, -1);
    gr.addColorStop(0, `rgb(${tA})`); gr.addColorStop(.22, `rgb(${tA})`); gr.addColorStop(.62, `rgb(${tB})`); gr.addColorStop(1, `rgb(${hi})`);
    g.fillStyle = gr; g.fillRect(-.5, -1.02, 1, 1.04);
    // gentle volume: the right side turns softly into shade (no hard fold)
    gr = g.createLinearGradient(-.42, 0, .42, 0);
    gr.addColorStop(0, `rgba(${tC},0)`); gr.addColorStop(.5, `rgba(${tC},.24)`); gr.addColorStop(1, `rgba(${tC},.65)`);
    g.fillStyle = gr; g.fillRect(-.5, -1.02, 1, 1.04);
    // a faint iridescent sheen and light in the heart of the petal
    const ir = i => str(this.tones[i % n6]);
    gr = g.createLinearGradient(-.4, -.95, .4, -.1);
    gr.addColorStop(0, `rgba(${ir(3)},0)`); gr.addColorStop(.4, `rgba(${ir(3)},.18)`); gr.addColorStop(.6, `rgba(${ir(4)},.16)`); gr.addColorStop(.85, `rgba(${P.GLOW},0)`);
    g.fillStyle = gr; g.fillRect(-.5, -1.02, 1, 1.04);
    let rg = g.createRadialGradient(-.05, -.62, 0, -.05, -.62, .36); rg.addColorStop(0, `rgba(${P.GLOW},.38)`); rg.addColorStop(1, `rgba(${P.GLOW},0)`);
    g.fillStyle = rg; g.fillRect(-.5, -1.02, 1, 1.04);
    // pigment pooled along the edge, like a drying wash
    out(1, 0); g.strokeStyle = `rgba(${tC},.5)`; g.lineWidth = .11; g.stroke();
    g.strokeStyle = `rgba(${sh},.09)`; g.lineWidth = .04; g.stroke();
    // fine painted veins fanning from the base, curving with the petal
    for (const [ex, ey] of [[-.27, -.6], [-.2, -.77], [-.1, -.9], [0, -.96], [.1, -.9], [.2, -.77], [.27, -.6]]) {
      const k = Math.abs(ex) / .27;
      g.strokeStyle = `rgba(${hi},${.5 - .2 * k})`; g.lineWidth = .009 - .003 * k;
      g.beginPath(); g.moveTo(ex * .05, -.03); g.quadraticCurveTo(ex * 1.3, ey * .5, ex, ey); g.stroke();
    }
    g.strokeStyle = `rgba(${tC},.3)`; g.lineWidth = .006; g.beginPath(); g.moveTo(.012, -.03); g.quadraticCurveTo(.03, -.5, .006, -.94); g.stroke();
    // paper grain: short strokes of light and shade
    for (let i = 0; i < 150; i++) {
      const x = (R() - .5) * .8, y = -R(), a = R() * TAU, l = .008 + R() * .026;
      g.strokeStyle = `rgba(${R() < .55 ? hi : tC},${.05 + R() * .1})`; g.lineWidth = .003 + R() * .006;
      g.beginPath(); g.moveTo(x, y); g.lineTo(x + Math.cos(a) * l, y + Math.sin(a) * l); g.stroke();
    }
    rg = g.createRadialGradient(0, -.92, 0, 0, -.92, .26); rg.addColorStop(0, `rgba(${P.GLOW},.6)`); rg.addColorStop(1, `rgba(${P.GLOW},0)`);
    g.fillStyle = rg; g.fillRect(-.5, -1.02, 1, .6);
    g.restore();
    // drawn outline: a fine ink line with a light line just inside it
    out(1, 0); g.strokeStyle = `rgba(${P.INK},${ink || .24})`; g.lineWidth = .014; g.stroke();
    out(.972, -.01); g.strokeStyle = `rgba(${hi},.7)`; g.lineWidth = .007; g.stroke();
    return c;
  },
  // cheap soft-focus copy of a sprite with a PAD margin: shrink it twice; drawImage enlarges it smoothly again
  soft(c, d) {
    const k = 1 + 2 * this.PAD, a = canvas(c.width * k * 2 / d, c.height * k * 2 / d), b = canvas(a.width / 2, a.height / 2), o = canvas(a.width, a.height);
    const ga = a.getContext('2d'); ga.imageSmoothingQuality = 'high'; ga.drawImage(c, a.width * this.PAD / k, a.height * this.PAD / k, a.width / k, a.height / k);
    for (const [dst, src] of [[b, a], [o, b]]) { const g = dst.getContext('2d'); g.imageSmoothingQuality = 'high'; g.drawImage(src, 0, 0, dst.width, dst.height); }
    return o;
  },
  rebuild() {
    this.s = Math.min(W, H) / 1000 * .82; const hw = this.hw = W / this.s / 2, hh = this.hh = H / this.s / 2;
    const lum = c3 => (c3[0] * .3 + c3[1] * .59 + c3[2] * .11) / 255, gc = hex(P.glow), n6 = P.TC.length;
    const light = this.light = lum(P.bgC) > .5;
    // no dark petals: dark palette tones are lifted toward the glow colour
    const tones = this.tones = P.TC.map(c3 => { let k = 0; while (k < 1 && lum(mix(c3, gc, k)) < .58) k += .05; return mix(c3, gc, k); });
    const T = i => str(tones[i % n6]);
    this.edge = light ? P.SOFT : P.GLOW; this.shade = light ? P.INK : str(P.bgC);
    this.moonC = `rgb(${str(mix(gc, P.accC, light ? .4 : .15))})`;
    this.rib = str(light ? mix(P.TC[0], P.TC[2 % n6], .35) : mix(P.accC, gc, .35));
    this.hc = light ? [`rgba(${P.GLOW},1)`, `rgba(${str(mix(tones[1 % n6], gc, .3))},.92)`, `rgba(${str(mix(tones[0], P.bgC, .3))},.85)`]
      : [`rgb(${str(mix(P.bgC, P.accC, .34))})`, `rgb(${str(mix(P.bgC, P.accC, .15))})`, `rgb(${str(mix(P.bgC, P.accC, .24))})`];
    this.G = Math.min(560, hh - 80); this.rx = Math.min(800, hw - 120);
    // painted lotus petals: 3 colourings, each at 3 sizes (big rings stay sharp, small ones don't shimmer),
    // plus a soft-focus copy for the outer rings drifting out of focus
    const k = this.s * DPR * FS, hB = Math.ceil(clamp(680 * k, 96, 960)), sets = [[2, 0, 3], [0, 1, 5], [3, 4, 2]];
    this.pet = sets.map(([a, b, c]) => [1, 3, 9].map(d => this.mkPetal(Math.max(24, Math.ceil(hB / d)), T(a), T(b), T(c))));
    this.petB = this.pet.map(m => this.soft(m[1], 10));
    this.flyS = [[2, 3, 0], [0, 2, 4], [3, 2, 1]].map(([a, b, c]) => this.mkPetal(Math.ceil(clamp(84 * k, 28, 150)), T(a), T(b), T(c), light ? .5 : .3));
    this.flyB = this.flyS.map(c => this.soft(c, 7));
    this.flyN = Q > .85 ? 1 : .55;
    // kaleidoscope halo: source tile (mirrored into 16 wedges every frame) and the layer it is composed on
    const E = this.E, rs = clamp(this.s * DPR * .55, .2, .75), n = Math.ceil(2 * E * rs), c = canvas(n, n), g = c.getContext('2d');
    g.scale(n / (2 * E), n / (2 * E)); g.translate(E, E); g.lineJoin = 'round';
    for (const sh of this.shards) {
      const [a, b, d] = sh.pts, t1 = str(tones[sh.c % n6]), t2 = str(tones[sh.c2 % n6]);
      const gr = g.createLinearGradient(a[0], a[1], (b[0] + d[0]) / 2, (b[1] + d[1]) / 2);
      if (sh.hi) { g.globalCompositeOperation = 'screen'; gr.addColorStop(0, `rgba(${P.GLOW},.85)`); gr.addColorStop(.45, `rgba(${t1},.5)`); gr.addColorStop(1, `rgba(${t2},.1)`); }
      else { g.globalCompositeOperation = 'source-over'; gr.addColorStop(0, `rgba(${t1},${sh.a})`); gr.addColorStop(1, `rgba(${t2},${sh.a * .12})`); }
      g.fillStyle = gr; g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.lineTo(d[0], d[1]); g.closePath(); g.fill();
      g.strokeStyle = `rgba(${this.edge},${sh.hi ? .6 : .25})`; g.lineWidth = 1; g.stroke();
    }
    g.globalCompositeOperation = 'source-over';
    g.strokeStyle = `rgba(${P.ACC},.5)`; g.lineWidth = 1.1; g.beginPath();
    for (const [a, r0, l] of this.lines) { const c0 = Math.cos(a), s0 = Math.sin(a); g.moveTo(c0 * r0, s0 * r0); g.lineTo(c0 * (r0 + l), s0 * (r0 + l)); }
    g.stroke();
    g.fillStyle = `rgba(${P.GLOW},.8)`; for (const [x, y, r] of this.dots) { g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill(); }
    this.tile = c;
    const nk = Math.ceil(2 * this.Rk * clamp(this.s * DPR * .6, .2, .8));
    this.kc = canvas(nk, nk); this.kg = this.kc.getContext('2d');
    // side ornaments, laid out from the screen edges: [x, y, star size, tail]
    this.hangs = [[[-(hw - 470), -410, 46, 150], [-(hw - 150), -300, 24, 110]], [[hw - 600, -470, 30, 100], [hw - 140, -300, 46, 120]]];
    this.ribs = [
      { p: [[-hw - 40, hh - 10], [-hw + 200, hh - 110], [-hw + 420, hh - 40], [-hw + 640, hh + 40]], w: 8 },
      { p: [[-hw - 40, 250], [-hw + 90, 300], [-hw + 150, 430], [-hw + 380, 440]], w: 6 },
      { p: [[hw - 560, hh + 30], [hw - 470, hh - 110], [hw - 300, 330], [hw - 60, 240]], w: 9 },
      { p: [[hw - 400, hh + 40], [hw - 330, hh - 60], [hw - 200, 420], [hw + 30, 380]], w: 6 },
    ].map((r, i) => ({ ...r, ph: i * 1.7 }));
    this.curls = [[-(hw - 140), 330, 44, .4, 1], [-(hw - 430), 430, 38, 2.6, -1], [hw - 470, 390, 44, 1.2, -1], [hw - 240, 250, 40, 3.3, 1]];
  },
  // kaleidoscope halo behind the lotus: 16 wedges, every second one mirrored. Nothing turns: the pattern
  // only swells outwards from the centre (two copies, each growing while the other fades in to take over)
  halo(t) {
    const Rk = this.Rk, M = 16, th = TAU / M, E = this.E, g = this.kg, nk = this.kc.width, sc = nk / (2 * Rk);
    g.setTransform(1, 0, 0, 1, 0, 0); g.globalCompositeOperation = 'source-over'; g.clearRect(0, 0, nk, nk);
    g.setTransform(sc, 0, 0, sc, nk / 2, nk / 2);
    const bg = g.createRadialGradient(0, 0, 0, 0, 0, Rk);
    bg.addColorStop(0, this.hc[0]); bg.addColorStop(.45, this.hc[1]); bg.addColorStop(1, this.hc[2]);
    g.fillStyle = bg; g.fillRect(-Rk, -Rk, 2 * Rk, 2 * Rk);
    const u0 = (t * .04) % 1, lay = [[u0, 0], [(u0 + .5) % 1, 1]].sort((a, b) => Math.sin(Math.PI * a[0]) - Math.sin(Math.PI * b[0]));
    for (const [u, li] of lay) {
      const z = .75 * Math.pow(1.7, u), ox = li ? -140 : 120, oy = li ? 60 : -90;
      g.globalAlpha = Math.pow(Math.sin(Math.PI * u), .7);
      for (let i = 0; i < M; i++) {
        g.save(); g.rotate((i >> 1) * 2 * th); if (i & 1) { g.rotate(2 * th); g.scale(1, -1); }
        g.beginPath(); g.moveTo(0, 0); g.arc(0, 0, Rk + 4, -.004, th + .004); g.closePath(); g.clip();
        g.scale(z, z); g.translate(ox, oy); g.drawImage(this.tile, -E, -E, 2 * E, 2 * E);
        g.restore();
      }
    }
    g.globalAlpha = 1;
    const fe = g.createRadialGradient(0, 0, Rk * .35, 0, 0, Rk);
    fe.addColorStop(0, 'rgba(0,0,0,1)'); fe.addColorStop(.5, 'rgba(0,0,0,.7)'); fe.addColorStop(1, 'rgba(0,0,0,0)');
    g.globalCompositeOperation = 'destination-in'; g.fillStyle = fe; g.fillRect(-Rk, -Rk, 2 * Rk, 2 * Rk);
    g.globalCompositeOperation = 'source-over';
    ctx.drawImage(this.kc, -Rk, -Rk, 2 * Rk, 2 * Rk);
  },
  // octagon star geometry: circles, two crossed squares, an octagram, ticking ring, nodes and diamonds
  geo(t) {
    const G = this.G, vt = k => { const a = k * TAU / 8 + TAU / 16; return [Math.cos(a) * G, Math.sin(a) * G]; };
    const poly = (ks) => { ctx.beginPath(); ks.forEach((k, i) => { const [x, y] = vt(k); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }); ctx.closePath(); ctx.stroke(); };
    ctx.lineWidth = 1;
    ctx.strokeStyle = `rgba(${P.INK},.16)`; poly([0, 3, 6, 1, 4, 7, 2, 5]);
    ctx.strokeStyle = `rgba(${P.ACC},.35)`; poly([0, 2, 4, 6]); poly([1, 3, 5, 7]);
    ctx.strokeStyle = `rgba(${P.ACC},.55)`; ctx.lineWidth = 1.2; circle(0, 0, G); ctx.stroke();
    ctx.strokeStyle = `rgba(${P.INK},.2)`; ctx.lineWidth = 1; circle(0, 0, G * 1.06); ctx.stroke(); circle(0, 0, G * .84); ctx.stroke();
    ctx.strokeStyle = `rgba(${P.INK},.3)`; ctx.beginPath();
    for (let i = 0; i < 96; i++) { const a = i / 96 * TAU, l = i % 6 ? 4 : 10, c = Math.cos(a), s = Math.sin(a); ctx.moveTo(c * G * 1.06, s * G * 1.06); ctx.lineTo(c * (G * 1.06 + l), s * (G * 1.06 + l)); }
    ctx.stroke();
    for (let k = 0; k < 8; k++) {
      const [x, y] = vt(k), p = .5 + .5 * Math.sin(t * 1.3 + k * 1.1);
      glow(P.GLOW, x, y, 26, .7); glow(P.ACC, x, y, 14, .3 * p);
      ctx.fillStyle = P.ink; circle(x, y, 4.2); ctx.fill(); ctx.fillStyle = `rgb(${this.edge})`; circle(x, y, 1.8); ctx.fill();
    }
    for (let k = 0; k < 4; k++) {
      const a = k * TAU / 4, x = Math.cos(a) * G, y = Math.sin(a) * G, p = .5 + .5 * Math.sin(t * 1.1 + k * 1.6);
      glow(P.GLOW, x, y, 40, .75); glow(P.ACC, x, y, 22, .25 + .25 * p);
      ctx.save(); ctx.translate(x, y); ctx.rotate(a + Math.PI / 2);
      ctx.fillStyle = `rgb(${this.edge})`; rhombus(0, 0, 15, 30); ctx.fill(); ctx.strokeStyle = `rgba(${P.INK},.75)`; ctx.lineWidth = 1.2; ctx.stroke();
      ctx.fillStyle = P.acc; rhombus(0, 0, 5, 10); ctx.fill();
      ctx.restore();
    }
  },
  // orbit ring around the flower (back half behind it, front half in front); it does not turn: its lights
  // only pulse in place
  ring(t, front) {
    const rx = this.rx, ry = rx * .115, a0 = front ? 0 : Math.PI, a1 = front ? Math.PI : TAU;
    ctx.save(); ctx.rotate(-.04);
    const el = (k, lw, col) => { ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.beginPath(); ctx.ellipse(0, 0, rx * k, ry * k, 0, a0, a1); ctx.stroke(); };
    el(1, 12, `rgba(${this.edge},${.24 + .1 * Math.sin(t * .8)})`); el(1, 2.4, `rgba(${this.edge},.95)`); el(1, 1, `rgba(${P.ACC},.7)`);
    el(1.07, 1, `rgba(${P.INK},.22)`); el(.92, 1, `rgba(${P.INK},.18)`);
    for (let k = 0; k < 4; k++) {
      const f = [.5, 2.3, 3.7, 5.4][k];
      if ((f < Math.PI) !== front) continue;
      const x = Math.cos(f) * rx, y = Math.sin(f) * ry, p = .5 + .5 * Math.sin(t * 1.6 + k * 1.9);
      glow(P.GLOW, x, y, 34, .9); glow(P.ACC, x, y, 18, .3 + .3 * p);
      ctx.fillStyle = `rgb(${this.edge})`; star4(x, y, 10 + 3 * p, 0); ctx.fillStyle = P.acc; star4(x, y, 3.5, 0);
    }
    ctx.restore();
  },
  // the lotus: rings of 8 petals are born in the heart and spread outwards forever without turning; each
  // ring sits half a petal off the one inside it, opens up as it grows, drifts out of focus and breaks loose
  lotus(t) {
    const E = t * this.v, q = this.q, lq = Math.log(q), emax = Math.log(this.Rf1 / this.R0) / lq, pd = this.PAD;
    for (let j = Math.floor(E - emax); j <= Math.floor(E); j++) {
      const e = E - j; if (e < 0 || e > emax) continue;
      const R = this.R0 * Math.pow(q, e), f = clamp((R - this.Rf0) / (this.Rf1 - this.Rf0), 0, 1);
      const al = clamp(e / 1.2, 0, 1) * (1 - f * f * (3 - 2 * f));
      if (al <= .01) continue;
      const op = clamp((e - .5) / 5, 0, 1), L = R * (.84 + .1 * op) * (1 + .18 * f), wd = L * .78 * (.48 + .52 * op);
      const v = ((j % 3) + 3) % 3, spr = this.pet[v][L > 300 ? 0 : L > 100 ? 1 : 2], sb = this.petB[v], lr = (j & 1) * Math.PI / 8;
      const bw = clamp((R - 280) / 330, 0, 1) * .8, dx = -wd * (.5 + pd), dy = -L * (1 + pd), dw = wd * (1 + 2 * pd), dh = L * (1 + 2 * pd);
      for (let i = 0; i < 8; i++) {
        const a = lr + i * TAU / 8, off = R * .1 + f * 80;
        ctx.save(); ctx.rotate(a); ctx.translate(off, 0); ctx.rotate(Math.PI / 2);
        if (bw > 0) { ctx.globalAlpha = al * bw; ctx.drawImage(sb, dx, dy, dw, dh); }
        ctx.globalAlpha = al * (1 - bw); ctx.drawImage(spr, -wd / 2, -L, wd, L); ctx.restore();
      }
      ctx.globalAlpha = al;
      // glints twinkling on the petal tips of the big rings
      if (R > 200) for (let i = 0; i < 8; i++) {
        const tw = Math.pow(Math.max(0, Math.sin(t * 1.7 + i * 2.1 + j * 1.3)), 6) * al;
        if (tw < .02) continue;
        const a = lr + i * TAU / 8, d = R * .1 + f * 80 + L * .97, x = Math.cos(a) * d, y = Math.sin(a) * d;
        glow(P.GLOW, x, y, 30, tw); ctx.globalAlpha = tw; ctx.fillStyle = `rgb(${this.edge})`; star4(x, y, 9, 0); ctx.globalAlpha = al;
      }
    }
    ctx.globalAlpha = 1;
  },
  // the heart: a light wave (octagon + circle) rolls out each time a new ring is born; jewel star in the middle
  heart(t) {
    const E = t * this.v, ph = E % 1, b = Math.exp(-ph * 6), p = .5 + .5 * Math.sin(t * 1.3), lr = (Math.floor(E) & 1) * Math.PI / 8;
    const r = 30 + 720 * (1 - Math.pow(1 - ph, 2.2)), wa = Math.pow(1 - ph, 1.6);
    ctx.strokeStyle = `rgba(${this.edge},${.4 * wa})`; ctx.lineWidth = 8; circle(0, 0, r * .96); ctx.stroke();
    ctx.strokeStyle = `rgba(${P.ACC},${.75 * wa})`; ctx.lineWidth = 1.6; ctx.beginPath();
    for (let k = 0; k <= 8; k++) { const a = lr + k * TAU / 8; k ? ctx.lineTo(Math.cos(a) * r, Math.sin(a) * r) : ctx.moveTo(Math.cos(a) * r, Math.sin(a) * r); }
    ctx.stroke();
    glow(P.GLOW, 0, 0, 230 + 40 * b, .8 + .2 * b); glow(P.ACC, 0, 0, 120, .2 + .3 * b);
    const spikes = (n, rr, w, a0) => { ctx.beginPath(); for (let i = 0; i < n; i++) { const a = a0 + i * TAU / n, c = Math.cos(a), s = Math.sin(a); ctx.moveTo(-s * w, c * w); ctx.lineTo(c * rr, s * rr); ctx.lineTo(s * w, -c * w); } ctx.fill(); };
    ctx.fillStyle = `rgba(${P.GLOW},.95)`; spikes(4, 175 + 35 * b + 10 * p, 3.2, 0); spikes(4, 95 + 18 * b, 2.4, Math.PI / 4);
    ctx.save(); ctx.scale(.62, 1); ctx.fillStyle = `rgba(${P.GLOW},.9)`; star4(0, 0, 62 + 6 * p, 0); ctx.restore();
    ctx.save(); ctx.scale(1, .62); ctx.fillStyle = `rgba(${P.GLOW},.9)`; star4(0, 0, 62 + 6 * p, 0); ctx.restore();
    ctx.fillStyle = P.ink; star4(0, 0, 24 + 2 * p, 0); ctx.fillStyle = `rgb(${this.edge})`; star4(0, 0, 17 + 2 * p, 0); ctx.fillStyle = P.acc; star4(0, 0, 6, 0);
    glow(P.GLOW, 0, 0, 40, .5 + .4 * b);
  },
  // thousands of petals flying straight out of the flower, mirrored 16 ways; they sway and flutter (no
  // spinning) and grow as they near, the nearest ones out of focus
  swarm(t, front) {
    const [vx, vy] = this.pv, base = ctx.getTransform(), a0 = base.a, b0 = base.b, c0 = base.c, d0 = base.d, e0 = base.e, f0 = base.f;
    const r0 = front ? 380 : 170, lr = Math.log(1750 / r0), n = Math.ceil(this.fly.length * this.flyN), gl = [], pd = this.PAD, s0 = -.5 - pd, s1 = 1 + 2 * pd;
    for (let i = 0; i < n; i++) {
      const m = this.fly[i]; if (m.front !== front) continue;
      const u = (m.ph + t * m.sp) % 1, r = r0 * Math.exp(u * lr), al = clamp(u / .1, 0, 1) * clamp((1 - u) / .12, 0, 1) * (front ? .95 : .7);
      if (al <= .01) continue;
      const th = m.th + .03 * Math.sin(t * .6 + m.wob), ori = th + m.spin * .25 + .4 * Math.sin(t * m.fl * .3 + m.fp);
      const len = m.sz * (front ? 13 + 46 * Math.pow(u, 1.2) : 9 + 24 * u), fl = Math.cos(t * m.fl * .55 + m.fp), wd = len * .78 * (Math.abs(fl) < .12 ? (fl < 0 ? -.12 : .12) : fl);
      const dk = front ? .5 + 1.1 * u : .25 + .45 * u, ox = vx * dk, oy = vy * dk, spr = this.flyS[m.v], sb = this.flyB[m.v];
      const bw = front ? clamp((u - .42) / .4, 0, 1) * .72 : 0, aB = al * bw, aS = al * (1 - bw);
      for (let k = 0; k < 8; k++) for (let mi = 0; mi < 2; mi++) {
        const A = (mi ? -th : th) + k * TAU / 8, o = (mi ? -ori : ori) + k * TAU / 8 + Math.PI / 2, w = mi ? -wd : wd;
        const x = ox + Math.cos(A) * r, y = oy + Math.sin(A) * r, ca = Math.cos(o), sa = Math.sin(o);
        const la = ca * w, lb = sa * w, lc = -sa * len, ld = ca * len;
        ctx.setTransform(a0 * la + c0 * lb, b0 * la + d0 * lb, a0 * lc + c0 * ld, b0 * lc + d0 * ld, a0 * x + c0 * y + e0, b0 * x + d0 * y + f0);
        if (aB > .005) { ctx.globalAlpha = aB; ctx.drawImage(sb, s0, -1 - pd, s1, s1); }
        if (aS > .005) { ctx.globalAlpha = aS; ctx.drawImage(spr, -.5, -1, 1, 1); }
        if (m.hi) gl.push(x + Math.cos(A) * len * .5, y + Math.sin(A) * len * .5, len, al);
      }
    }
    ctx.setTransform(base); ctx.globalAlpha = 1;
    for (let i = 0; i < gl.length; i += 4) glow(P.GLOW, gl[i], gl[i + 1], gl[i + 2] * 1.2, gl[i + 3] * (.35 + .3 * Math.sin(t * 3 + i)));
  },
  // pale crescent with faint globe lines, ink rim
  crescent(x, y, r, a, t) {
    ctx.save(); ctx.translate(x, y + 6 * Math.sin(t * .4 + x)); ctx.rotate(a);
    glow(P.GLOW, 0, 0, r * 2.4, .6);
    const bx = r * .5, by = -r * .1, rb = r * .86, minus = () => { ctx.beginPath(); ctx.rect(-r * 3, -r * 3, r * 6, r * 6); ctx.arc(bx, by, rb, 0, TAU); };
    ctx.save(); circle(0, 0, r); ctx.clip();
    const g = ctx.createLinearGradient(-r, 0, bx, 0); g.addColorStop(0, P.glow); g.addColorStop(1, this.moonC);
    ctx.fillStyle = g; minus(); ctx.fill('evenodd');
    minus(); ctx.clip('evenodd');
    ctx.strokeStyle = `rgba(${P.INK},.16)`; ctx.lineWidth = 1;
    for (const k of [.35, .7]) { ctx.beginPath(); ctx.ellipse(0, 0, r * k, r, 0, 0, TAU); ctx.stroke(); }
    ctx.beginPath(); for (const yy of [-.5, 0, .5]) { ctx.moveTo(-r, yy * r); ctx.lineTo(r, yy * r); } ctx.stroke();
    ctx.restore();
    ctx.strokeStyle = `rgba(${P.INK},.55)`; ctx.lineWidth = 1.3;
    ctx.save(); minus(); ctx.clip('evenodd'); circle(0, 0, r); ctx.stroke(); ctx.restore();
    ctx.save(); circle(0, 0, r + 1); ctx.clip(); circle(bx, by, rb); ctx.stroke(); ctx.restore();
    ctx.restore();
  },
  planet(x, y, r, tilt, ti, t) {
    const tc = this.tones[ti % this.tones.length];
    ctx.save(); ctx.translate(x, y + 5 * Math.sin(t * .5 + ti)); ctx.rotate(tilt);
    const ring = (a0, a1) => {
      ctx.strokeStyle = `rgba(${P.INK},.6)`; ctx.lineWidth = 1.1; ctx.beginPath(); ctx.ellipse(0, 0, r * 2.2, r * .5, 0, a0, a1); ctx.stroke();
      ctx.strokeStyle = `rgba(${P.ACC},.7)`; ctx.beginPath(); ctx.ellipse(0, 0, r * 1.8, r * .38, 0, a0, a1); ctx.stroke();
    };
    glow(P.GLOW, 0, 0, r * 2.6, .55); ring(Math.PI, TAU);
    const g = ctx.createRadialGradient(-r * .35, -r * .4, r * .1, 0, 0, r);
    g.addColorStop(0, `rgb(${str(mix(tc, P.softC, .6))})`); g.addColorStop(.6, `rgb(${str(tc)})`); g.addColorStop(1, `rgb(${str(mix(tc, P.inkC, .22))})`);
    ctx.fillStyle = g; circle(0, 0, r); ctx.fill(); ctx.strokeStyle = `rgba(${P.INK},.5)`; ctx.lineWidth = 1; ctx.stroke();
    ring(0, Math.PI);
    ctx.restore();
  },
  // a star hanging on a thread from the top edge, swinging, with a bead and a drop below it
  hang(x, y, r, tail, kind, t, ph) {
    const top = -this.hh - 60, L = y - top;
    ctx.save(); ctx.translate(x, top); ctx.rotate(.02 * Math.sin(t * .55 + ph));
    ctx.strokeStyle = `rgba(${P.INK},.55)`; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(0, L - r * 1.05); ctx.moveTo(0, L + r * 1.05); ctx.lineTo(0, L + r + tail - 12); ctx.stroke();
    const p = .5 + .5 * Math.sin(t * 1.2 + ph), yb = L + r + tail * .45, yd = L + r + tail;
    glow(P.GLOW, 0, L, r * 2.7, .7); glow(P.ACC, 0, L, r * 1.4, .2 + .25 * p);
    charm(0, L, r, kind, `rgba(${this.edge},.75)`);
    ctx.fillStyle = `rgb(${this.edge})`; circle(0, yb, 4); ctx.fill(); ctx.strokeStyle = `rgba(${P.INK},.7)`; ctx.stroke();
    glow(P.ACC, 0, yd, 14, .3 + .3 * p);
    ctx.fillStyle = P.ink; ctx.beginPath(); ctx.moveTo(0, yd - 14); ctx.quadraticCurveTo(-2.5, yd - 6, -4, yd - 2); ctx.arc(0, yd - 2, 4, Math.PI, 0, true); ctx.quadraticCurveTo(2.5, yd - 6, 0, yd - 14); ctx.fill();
    ctx.restore();
    return [x + Math.sin(-.02 * Math.sin(t * .55 + ph)) * L, y];
  },
  // a sagging chain with beads between two stars, a small star hanging from its middle
  chain(a, b, t, ph, kind) {
    const sag = 150 + 10 * Math.sin(t * .5 + ph), cx = (a[0] + b[0]) / 2, cy = Math.max(a[1], b[1]) + sag;
    ctx.strokeStyle = `rgba(${P.INK},.5)`; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.quadraticCurveTo(cx, cy, b[0], b[1]); ctx.stroke();
    const at = u => { const v = 1 - u; return [v * v * a[0] + 2 * v * u * cx + u * u * b[0], v * v * a[1] + 2 * v * u * cy + u * u * b[1]]; };
    ctx.fillStyle = P.ink;
    for (const u of [.2, .35, .65, .8]) { const [x, y] = at(u); circle(x, y, 2.6); ctx.fill(); }
    const [mx, my] = at(.5), sw = 6 * Math.sin(t * .7 + ph), p = .5 + .5 * Math.sin(t * 1.4 + ph);
    ctx.beginPath(); ctx.moveTo(mx, my); ctx.lineTo(mx + sw, my + 46); ctx.stroke();
    glow(P.GLOW, mx + sw, my + 60, 30, .7); glow(P.ACC, mx + sw, my + 60, 16, .3 * p);
    charm(mx + sw, my + 60, 13, kind, `rgb(${this.edge})`);
  },
  moon(x, y, r, ph) {
    ctx.save(); ctx.translate(x, y); if (ph > .5) { ctx.scale(-1, 1); ph = 1 - ph; }
    ctx.fillStyle = this.light ? `rgba(${P.INK},.16)` : `rgba(${this.edge},.4)`; circle(0, 0, r); ctx.fill();
    if (ph > .01) {
      const k = Math.cos(ph * TAU), g = ctx.createLinearGradient(-r, -r, r, r); g.addColorStop(0, P.glow); g.addColorStop(1, this.moonC);
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, r, -Math.PI / 2, Math.PI / 2); ctx.ellipse(0, 0, Math.abs(k) * r, r, 0, Math.PI / 2, -Math.PI / 2, k > 0); ctx.fill();
    }
    ctx.strokeStyle = `rgba(${P.INK},.55)`; ctx.lineWidth = 1.1; circle(0, 0, r); ctx.stroke();
    ctx.restore();
  },
  decor(t) {
    const hw = this.hw, hh = this.hh;
    for (const [u, w, r, ph, sp] of this.spk) {
      ctx.globalAlpha = .3 + .6 * Math.abs(Math.sin(t * sp + ph)); ctx.fillStyle = r > 7 ? P.ink : P.acc;
      star4(u * (hw - 60), w * (hh - 50), r, 0);
    }
    ctx.globalAlpha = 1;
    this.crescent(350, -hh + 120, 66, -.6, t);
    this.crescent(-hw + 300, 225, 80, .15, t);
    this.planet(-hw + 250, -110, 18, -.3, 1, t);
    this.planet(hw - 300, -110, 15, .25, 3, t);
    this.hangs.forEach((side, i) => {
      const a = this.hang(...side[0], [2, 1][i], t, i * 2), b = this.hang(...side[1], [4, 0][i], t, i * 2 + 1);
      this.chain(a, b, t, i * 3, [3, 5][i]);
    });
    // moon phases row, top right
    const my = -hh + 105, mx0 = hw - 460, ph = [.12, .25, .38, .5, .62, .75, .88];
    ctx.strokeStyle = `rgba(${P.ACC},.6)`; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(mx0 - 20, my + 34); ctx.lineTo(mx0 + 280, my + 34); ctx.stroke();
    ctx.fillStyle = P.ink; for (const dx of [-30, 290]) { circle(mx0 + dx, my + 34, 2.4); ctx.fill(); }
    ph.forEach((f, i) => {
      const x = mx0 + i * 43, r = i === 3 ? 16 : 11;
      if (i === 3) { glow(P.GLOW, x, my, 46, .8); ctx.strokeStyle = `rgba(${P.INK},.5)`; ctx.lineWidth = 1; circle(x, my, 22); ctx.stroke(); }
      this.moon(x, my, r, f);
    });
    // compass, bottom right
    const cx = hw - 230, cy = hh - 150, R = 46;
    glow(P.GLOW, cx, cy, R * 2.5, .6);
    ctx.strokeStyle = `rgba(${P.ACC},.85)`; ctx.lineWidth = 1.2; circle(cx, cy, R); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(cx - R * 1.7, cy); ctx.lineTo(cx + R * 1.7, cy); ctx.moveTo(cx, cy - R * 1.4); ctx.lineTo(cx, cy + R * 1.4); ctx.stroke();
    ctx.strokeStyle = `rgba(${P.INK},.4)`; ctx.lineWidth = 1; circle(cx, cy, R * .64); ctx.stroke();
    ctx.beginPath();
    for (let i = 0; i < 32; i++) { const a = i / 32 * TAU, l = i % 4 ? 4 : 9, c = Math.cos(a), s = Math.sin(a); ctx.moveTo(cx + c * (R + 4), cy + s * (R + 4)); ctx.lineTo(cx + c * (R + 4 + l), cy + s * (R + 4 + l)); }
    ctx.stroke();
    ctx.fillStyle = P.ink; for (const dx of [-1, 1]) for (let i = 1; i <= 3; i++) { circle(cx + dx * (R * 1.7 + i * 12), cy, 1.8); ctx.fill(); }
    charm(cx, cy, R * .72, 5, `rgb(${this.edge})`);
  },
  // flowing ribbons and comma curls in the lower corners
  swirls(t) {
    const C = this.curl, cA = `rgba(${this.rib},.95)`, cM = `rgba(${this.rib},.6)`, cB = `rgba(${this.rib},.12)`;
    for (const rb of this.ribs) {
      const p = rb.p.map(([x, y], i) => [x, y + (i === 1 || i === 2 ? 10 * Math.sin(t * .4 + rb.ph + i) : 0)]), pts = S6.cubic(p, 48), up = [], dn = [];
      for (let i = 0; i <= 48; i++) {
        const a = pts[Math.max(0, i - 1)], b = pts[Math.min(48, i + 1)], dx = b[0] - a[0], dy = b[1] - a[1], d = Math.hypot(dx, dy) || 1;
        const w = rb.w * Math.pow(Math.sin(Math.PI * i / 48), .8) * (1 + .12 * Math.sin(t * .8 + rb.ph + i * .15));
        up.push([pts[i][0] - dy / d * w, pts[i][1] + dx / d * w]); dn.push([pts[i][0] + dy / d * w, pts[i][1] - dx / d * w]);
      }
      const g = ctx.createLinearGradient(p[0][0], p[0][1], p[3][0], p[3][1]);
      g.addColorStop(0, cB); g.addColorStop(.5, cA); g.addColorStop(1, cB);
      ctx.fillStyle = g; ctx.beginPath(); up.concat(dn.reverse()).forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.fill();
      ctx.strokeStyle = `rgba(${this.edge},.6)`; ctx.lineWidth = 1.2; ctx.beginPath(); for (let i = 14; i <= 30; i++) i > 14 ? ctx.lineTo(pts[i][0], pts[i][1]) : ctx.moveTo(pts[i][0], pts[i][1]); ctx.stroke();
    }
    for (const [x, y, s, rot, dir] of this.curls) {
      ctx.save(); ctx.translate(x, y + 5 * Math.sin(t * .45 + rot)); ctx.rotate(rot + .12 * Math.sin(t * .3 + rot)); ctx.scale(s * dir, s);
      const g = ctx.createRadialGradient(C.c[70][0], C.c[70][1], 0, C.c[70][0], C.c[70][1], 1.6);
      g.addColorStop(0, cA); g.addColorStop(.5, cM); g.addColorStop(1, cA);
      ctx.fillStyle = g; ctx.beginPath(); C.edge.forEach(([px_, py_], i) => (i ? ctx.lineTo(px_, py_) : ctx.moveTo(px_, py_))); ctx.closePath(); ctx.fill();
      circle(C.c[70][0], C.c[70][1], .26); ctx.fill();
      ctx.strokeStyle = `rgba(${this.edge},.75)`; ctx.lineWidth = .045; ctx.beginPath(); for (let i = 44; i <= 66; i++) i > 44 ? ctx.lineTo(C.c[i][0], C.c[i][1]) : ctx.moveTo(C.c[i][0], C.c[i][1]); ctx.stroke();
      ctx.restore();
    }
  },
  draw(t, dt) {
    const s = this.s;
    this.pv = [px * 46 / s, py * 32 / s];
    const at = (d, fn) => { ctx.save(); ctx.translate(this.pv[0] * d, this.pv[1] * d); fn(); ctx.restore(); };
    ctx.save(); ctx.translate(W / 2, H / 2); ctx.scale(s, s); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    glow(P.GLOW, 0, 0, 900, .36);
    at(.15, () => this.decor(t));
    at(.35, () => this.halo(t));
    at(.45, () => this.geo(t));
    this.swarm(t, false);
    at(.55, () => this.ring(t, false));
    at(.65, () => { this.lotus(t); this.heart(t); });
    at(.75, () => this.ring(t, true));
    at(1, () => this.swirls(t));
    this.swarm(t, true);
    ctx.restore();
    ctx.lineCap = 'butt'; ctx.lineJoin = 'miter';
    drawParticles(this.ps, t, dt, { rise: 5, wind: 2, par: 36, size: 2.4, alpha: .55 });
  },
};

const SCENES = [S1, S2, S3, S4, S5, S6, S7, S8, S9];
let pick = -1;
try { const q = +new URLSearchParams(location.search).get('scene'); if (q >= 1 && q <= SCENES.length) pick = q - 1; } catch (e) { }
if (pick < 0) {
  let last = -1; try { last = +(sessionStorage.getItem('vie-offline-scene') ?? -1); } catch (e) { }
  const n = SCENES.length; pick = Math.floor(Math.random() * n); if (pick === last) pick = (pick + 1 + Math.floor(Math.random() * (n - 1))) % n;
  try { sessionStorage.setItem('vie-offline-scene', String(pick)); } catch (e) { }
}
const scene = SCENES[pick];
scene.init(); Doodles.init();

// ---- grain texture (CSS overlay, drawn once): one speck = one device pixel, so phones get the same fine grain ----
{
  const n = Math.round(160 * clamp(devicePixelRatio || 1, 1, 3));
  const g = canvas(n, n), x = g.getContext('2d'), d = x.createImageData(n, n), R = rng(5);
  for (let i = 0; i < d.data.length; i += 4) { const v = (R() * 255) | 0; d.data[i] = d.data[i + 1] = d.data[i + 2] = v; d.data[i + 3] = R() < .5 ? 13 : 0; }
  x.putImageData(d, 0, 0);
  const el = root.querySelector('.vie-scene-grain'); el.style.backgroundImage = `url(${g.toDataURL()})`; el.style.backgroundSize = '160px 160px';
}

// ---- theme switcher (bottom-left), remembered per visitor ----
let themeAt = -1e9;
const rowEl = root.querySelector('.vie-scene-themes div'), nameEl = root.querySelector('.vie-scene-themes span'), rootStyle = root.style;
function setTheme(id, animate) {
  const th = THEMES.find(x => x.id === id) || THEMES[0];
  P = palette(th.id === 'orig' ? scene.orig : th, scene);
  root.style.background = P.bg;
  rootStyle.setProperty('--bg', P.bg); rootStyle.setProperty('--ink', P.ink); rootStyle.setProperty('--acc', P.acc); rootStyle.setProperty('--accrgb', P.ACC); rootStyle.setProperty('--vig', P.vig);
  nameEl.textContent = th.name;
  for (const b of rowEl.children) b.classList.toggle('active', b.dataset.id === th.id);
  Doodles.build();
  if (W) scene.rebuild();
  if (animate) themeAt = performance.now();
  try { localStorage.setItem('vie-offline-theme', th.id); } catch (e) { }
  if (still && W) frame(performance.now());
}
for (const th of THEMES) {
  const tones = th.id === 'orig' ? scene.orig.tones.concat(scene.orig.ink) : th.tones;
  const b = document.createElement('button');
  b.type = 'button';
  b.dataset.id = th.id; b.title = th.name; b.setAttribute('aria-label', 'Bảng màu ' + th.name);
  b.style.background = `conic-gradient(${tones.map((c, i) => `${c} ${i / tones.length * 100}% ${(i + 1) / tones.length * 100}%`).join(',')})`;
  b.onclick = () => setTheme(th.id, true);
  rowEl.append(b);
}
let saved = 'orig'; try { saved = new URLSearchParams(location.search).get('theme') || localStorage.getItem('vie-offline-theme') || 'orig'; } catch (e) { }
setTheme(saved, false);

// ---- render loop; resolution drops automatically if frames are slow ----
function resize() {
  RW = innerWidth; RH = innerHeight;
  // small screens (phones) may render up to 2 device pixels per CSS pixel; big screens keep the 1.5 cap
  DPR = Math.min(devicePixelRatio || 1, clamp(Math.sqrt(1.6e6 / (RW * RH)), 1.5, 2)) * Q;
  // full screen everywhere: portrait and square screens are the stage themselves (scenes lay out from W, H);
  // very wide screens keep a 1.95 stage that fills the width and runs off the top and bottom
  const AMAX = 1.95;
  W = RW; H = RW / RH > AMAX ? RW / AMAX : RH;
  FS = 1; OX = 0; OY = (RH - H) / 2;
  cvs.width = Math.round(RW * DPR); cvs.height = Math.round(RH * DPR);
  scene.rebuild();
  if (still) frame(performance.now());
}
let last = performance.now(), slow = 0, cx_ = 0, cy_ = 0, cvx = 0, cvy = 0;
const t0 = last;
function frame(now) {
  if (stopped) return;
  const ms = now - last, dt = still ? 0 : Math.min(.05, ms / 1000); last = now;
  if (!still) {
    // below ~25 fps counts as slow (phones in battery saver run at a steady 30 fps: keep them sharp)
    if (ms > 40 && ms < 250) slow++; else if (slow > 0) slow -= .25;
    if (slow > 40 && Q > .55) { Q = Math.max(.55, Q - .15); slow = 0; resize(); }
  }
  const t = still ? 14 : (now - t0) / 1000;
  const idle = now - lastMove > (gyro ? 6000 : 3500), gx = idle ? .55 * Math.sin(t * .11) : tx, gy = idle ? .4 * Math.sin(t * .083 + 1) : ty;
  const live = gyro && !idle;  // device in hand: follow it tightly, no drift on top
  const kp = still ? 1 : 1 - Math.exp(-dt * (live ? 20 : 9)); px += (gx - px) * kp; py += (gy - py) * kp;
  // camera: critically damped spring towards the input, plus a slow cinematic drift when idle
  if (!still && dt > 0) {
    const d = live ? 0 : 1, ax = gx + d * .18 * Math.sin(t * .07 + 2), ay = gy + d * .14 * Math.sin(t * .053);
    const ks = live ? 140 : 30, kd = live ? 23 : 10;
    cvx += ((ax - cx_) * ks - cvx * kd) * dt; cvy += ((ay - cy_) * ks - cvy * kd) * dt;
    cx_ = clamp(cx_ + cvx * dt, -1.1, 1.1); cy_ = clamp(cy_ + cvy * dt, -1.1, 1.1);
  }
  const amp = Math.min(W, H) * (gyro ? .07 : .045), camX = -cx_ * amp, camY = -cy_ * amp * (gyro ? 1 : .8), camR = (gyro ? .018 : .008) * cx_;
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0); ctx.globalAlpha = 1; ctx.setLineDash([]); ctx.lineCap = 'butt'; ctx.lineJoin = 'miter';
  ctx.fillStyle = P.bg; ctx.fillRect(0, 0, RW, RH);
  const shift = OY !== 0;
  if (shift) { ctx.save(); ctx.translate(0, OY); }
  const e = 1 - Math.pow(1 - clamp(t / 1.8, 0, 1), 3);
  const over = 1 + 2.3 * amp / Math.min(W, H) + Math.abs(camR) * 1.15 * Math.max(W, H) / Math.min(W, H);  // overscan: edges never show
  const zoom = over * (1.08 - .08 * e) * (1 + .012 * Math.sin(t * .19));
  ctx.save(); ctx.translate(W / 2 + camX, H / 2 + camY); ctx.scale(zoom, zoom); ctx.rotate(camR + .004 * Math.sin(t * .13)); ctx.translate(-W / 2, -H / 2);
  aura(t);
  scene.draw(t, dt);
  Doodles.draw(t);
  ctx.restore();
  if (shift) ctx.restore();
  if (e < 1) { ctx.globalAlpha = 1 - e; ctx.fillStyle = P.bg; ctx.fillRect(0, 0, RW, RH); ctx.globalAlpha = 1; }
  const tf = (now - themeAt) / 700;  // soft wash when the theme changes
  if (tf >= 0 && tf < 1) { ctx.globalAlpha = (1 - tf) * (1 - tf) * .85; ctx.fillStyle = P.bg; ctx.fillRect(0, 0, RW, RH); ctx.globalAlpha = 1; }
  if (!still) requestAnimationFrame(frame);
}
listen('resize', resize);
resize();
if (!still) requestAnimationFrame(frame);

return () => { stopped = true; life.abort(); };
}
