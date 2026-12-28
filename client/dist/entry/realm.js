import {makeClouds, paintSky, blossom} from './palace-sky.js?v=1';
import { files } from '../bundles/art_data.js';

// Entry art loads before authentication and before the game catalog is available.
function art(logical) {
  const [file] = files[logical];
  return new URL('../assets/custom/' + file, import.meta.url).href;
}
const palace = art('entry/sky_palace.png');
document.documentElement.style.setProperty('--vie-palace', 'url("' + palace + '")');

class RealmMark extends HTMLElement {
  connectedCallback() {
    if (this.firstElementChild) return;
    this.innerHTML = `
      <svg aria-hidden="true" viewBox="0 0 240 64" fill="currentColor">
        <g id="vie-plume">
          <path d="M8 18Q22 32 65 29Q80 27 96 36L109 50Q92 39 72 39Q29 40 8 18Z"/>
          <path d="M30 36Q47 42 70 41Q88 40 103 49Q89 45 75 47Q49 51 30 36M60 50Q70 51 80 49Q94 47 103 52Q89 51 83 54Q72 58 60 50"/>
          <path d="M49 23L52 18L54 23L60 25L54 26L52 31L50 26L44 25Z"/>
        </g>
        <use href="#vie-plume" transform="translate(240) scale(-1 1)"/>
        <path d="M97 22L110 29L120 9L130 29L143 22L136 38H104ZM105 40H135L133 44H107Z"/>
        <path d="M120 0L123 5L120 10L117 5ZM97 16L100 19L97 22L94 19ZM143 16L146 19L143 22L140 19Z"/>
        <path d="M120 45L128 52L120 62L112 52Z" fill="#235785" stroke="currentColor" stroke-width="2"/>
        <path d="M120 22L124 31L120 35L116 31Z" fill="white"/>
      </svg>
      <span class="realm-name">Bang Bang</span>
      <span class="realm-vie">VIE</span>`;
  }
}
customElements.define('vie-realm-mark', RealmMark);

// Athena SSS — Nữ Thần Tình Yêu. Reuse the original portrait atlas and its
// registration points. Portrait loading never blocks login or lobby progress.
const athenaPath = new URL('../../organized-assets/tanks/athena/appearances/skin_10667/', import.meta.url).href;
let portrait;
async function loadAthena() {
  const image = new Image();
  image.fetchPriority = 'low';
  image.src = athenaPath + 'portrait.png';
  const [meta] = await Promise.all([
    fetch(athenaPath + 'portrait.meta.json', {priority:'low'}).then(r => {
      if (!r.ok) throw new Error('Athena portrait unavailable');
      return r.json();
    }),
    image.decode()
  ]);
  return {image, ...meta.animation};
}

// The palace trades pixels for animation speed. Draw Athena separately at the
// display's pixel density, without resizing the fullscreen effects layer.
class AthenaPortrait {
  constructor(host) {
    this.layer = document.createElement('canvas');
    this.layer.style.position = 'absolute';
    this.layer.style.display = 'none';
    host.append(this.layer);
    this.ctx = this.layer.getContext('2d');
    this.tile = document.createElement('canvas');
    this.tile.width = this.tile.height = 256;
    this.source = this.tile.getContext('2d', {willReadFrequently:true});
    this.samples = new Uint8ClampedArray(256*256*4);
  }

  place({x, y, size}, visible) {
    this.layer.style.display = visible ? 'block' : 'none';
    if (!visible) return;
    const dpr = Math.min(devicePixelRatio, 3);
    const side = Math.round(264 * size * dpr);
    const snap = value => Math.round(value*dpr)/dpr;
    const css = this.layer.style;
    css.left = snap(x-132*size) + 'px';
    css.top = snap(y-252*size) + 'px';
    css.width = css.height = side/dpr + 'px';
    if (this.layer.width !== side) {
      this.layer.width = this.layer.height = side;
      this.ctx.imageSmoothingQuality = 'high';
    }
  }

  // Restore local contrast on the opaque armor before magnification.
  // Keep translucent wing flares and particle edges free of dark outlines.
  prepare(image, f) {
    const {sx, sy, w, h} = f;
    const c = this.source;
    c.clearRect(0,0,256,256);
    c.drawImage(image,sx,sy,w,h,0,0,w,h);
    const pixels = c.getImageData(0,0,w,h);
    const dst = pixels.data;
    const src = this.samples;
    src.set(dst);
    const row = w*4;
    for (let y=2; y<h-2; y++) {
      for (let i=y*row+8, end=(y+1)*row-8; i<end; i+=4) {
        if (src[i+3]<210) continue;
        const alpha = Math.min(src[i-5],src[i+11],src[i-row*2+3],src[i+row*2+3]);
        if (alpha<180) continue;
        // Ease out in the pink bloom and near-white highlights, where the
        // original indexed-color frames have visible quantization steps.
        const light = (src[i]+2*src[i+1]+src[i+2])*.25;
        const gain = Math.min(1,(270-light)/80) * (src[i+2]>src[i+1] ? .52 : 1);
        for (let j=i; j<i+3; j++) {
          const near = (src[j-4]+src[j+4]+src[j-row]+src[j+row])*.25;
          const far = (src[j-8]+src[j+8]+src[j-row*2]+src[j+row*2])*.25;
          const delta = (src[j]-near)*.58 + (src[j]-far)*.48;
          dst[j] = src[j] + gain * Math.max(-24,Math.min(24,delta));
        }
      }
    }
    c.putImageData(pixels,0,0);
    this.last = f;
  }

  draw(atlas, now) {
    const {image, frames, frameMs} = atlas;
    const f = frames[Math.floor(now/frameMs) % frames.length];
    const c = this.ctx;
    const side = this.layer.width;
    c.clearRect(0,0,side,side);
    if (f.empty) return;
    if (this.last !== f) this.prepare(image,f);
    const k = side/264;
    const left = Math.round((21+f.offsetX)*k);
    const top = Math.round((44+f.offsetY+5*Math.sin(now*Math.PI/1500))*k);
    c.drawImage(this.tile,0,0,f.w,f.h,left,top,Math.round(f.w*k),Math.round(f.h*k));
  }
}

function drawShadow(c,x,y,scale) {
  c.save();
  c.translate(x,y);
  c.scale(scale,scale*.16);
  const shadow = c.createRadialGradient(0,0,0,0,0,83);
  shadow.addColorStop(0,'#553a6280');
  shadow.addColorStop(1,'#57345a00');
  c.fillStyle = shadow;
  c.fillRect(-84,-84,168,168);
  c.restore();
}

// The background stage can be mounted twice (fallback login and loading).
// Only the visible scene owns a frame loop. No timers survive entry into the lobby.
class PalaceWind extends HTMLElement {
  connectedCallback() {
    if (!this.canvas) {
      this.canvas = document.createElement('canvas');
      this.append(this.canvas);
      this.ctx = this.canvas.getContext('2d');
      this.petals = Array.from({length:72}, (_,i) => ({
        flower: i%7 === 0,
        x: Math.random(), y: Math.random(), z: .48 + Math.random() ** 2,
        angle: Math.random() * 6.28, spin: .95 + Math.random() * 1.6,
      })).sort((a,b) => a.z - b.z);
    }
    this.reduce = matchMedia('(prefers-reduced-motion: reduce)');
    this.reduce.addEventListener('change', this.sync);
    document.addEventListener('visibilitychange', this.sync);
    this.resize = new ResizeObserver(this.sync);
    this.resize.observe(this);
    this.covered = new MutationObserver(this.sync);
    const loading = document.getElementById('loading');
    if (loading) this.covered.observe(loading, {attributes:true, attributeFilter:['class','hidden']});
    this.gallery = this.parentElement.querySelector('.vie-gallery');
    this.gallery?.addEventListener('toggle', this.sync);
    this.front = this.parentElement.querySelector('.m8-login, vie-realm-mark');
    if (this.front) this.resize.observe(this.front);
    this.sync();
  }
  disconnectedCallback() {
    this.gallery?.removeEventListener('toggle', this.sync);
    this.resize.disconnect();
    this.covered.disconnect();
    this.reduce.removeEventListener('change', this.sync);
    document.removeEventListener('visibilitychange', this.sync);
    cancelAnimationFrame(this.frame);
  }
  sync = () => {
    cancelAnimationFrame(this.frame);
    const w = this.clientWidth, h = this.clientHeight;
    const loader = document.getElementById('loading');
    if (!w || !h || document.hidden || (loader?.offsetWidth && !loader.contains(this))) return;
    const scale = Math.min(devicePixelRatio, 1.5, Math.sqrt(1700000 / (w * h)));
    this.canvas.width = Math.round(w * scale);
    this.canvas.height = Math.round(h * scale);
    this.ctx?.setTransform(scale, 0, 0, scale, 0, 0);
    this.w = w;
    this.h = h;
    this.last = 0;
    if (!this.ctx || this.reduce.matches) return;
    const ratio = Math.max(w/1672,h/941);
    const small = w <= 760;
    const gap = this.front ? this.front.getBoundingClientRect().top - this.getBoundingClientRect().top : 0;
    this.stage = {
      loading: loader?.contains(this),
      x: small ? w/2 : Math.max(w*.19, (w-1672*ratio)*.5+508*ratio),
      y: small ? gap-8 : Math.min(h*.81, (h-941*ratio)*.5+760*ratio),
      size: small ? Math.min((gap-16)/250, w/350, 1) : Math.min(w/1060, h/595, 1.7)
    };
    this.showAthena = !this.gallery?.open && this.stage.size > .36;
    if (this.showAthena) this.figure ??= new AthenaPortrait(this);
    this.figure?.place(this.stage, this.showAthena);
    if (this.showAthena && !this.athena) {
      portrait ??= loadAthena().catch(() => null);
      portrait.then(atlas => { if (this.isConnected) this.athena = atlas; });
    }
    this.clouds ??= makeClouds();
    this.frame = requestAnimationFrame(this.tick);
  };
  tick = now => {
    this.frame = requestAnimationFrame(this.tick);
    if (now - this.last < 32) return;
    const dt = this.last ? Math.min(.08, (now-this.last)/1000) : 0;
    this.last = now;
    const {ctx:c,w,h} = this;
    c.clearRect(0,0,w,h);
    this.elapsed = (this.elapsed || 0) + dt;
    const t = this.elapsed;
    const gust = (.5+.5*Math.cos(1.05*t-1.4)) ** 3;
    const breeze = 43 + 142*gust + 16*Math.sin(.67*t);
    paintSky(c,this.clouds,w,h,t,this.stage,gust);
    for (let i=0; i<(w<=760 ? 38 : this.petals.length); i++) {
      const p = this.petals[i];
      const a = p.angle + t * p.spin;
      p.x = (p.x + dt * (breeze + 38*Math.cos(a)) * p.z / (w+60) + 1) % 1;
      p.y = (p.y + dt * (39 + 26*Math.sin(a*1.4) - 87*gust*Math.cos(p.x*7-t)) * p.z / (h+50)) % 1;
      const size = (p.flower ? 5 : 8)*p.z;
      c.save();
      c.translate(p.x*(w+60)-30, p.y*(h+50)-25);
      c.rotate(.6*Math.sin(a) + a*.54);
      c.scale(size, size*(.16+.84*Math.abs(Math.cos(a*.8))));
      if (p.flower) {
        c.globalAlpha = .85;
        blossom(c);
        c.restore();
        continue;
      }
      const color = c.createLinearGradient(-1,0,1,0);
      color.addColorStop(0,'#fffdf8');
      color.addColorStop(.55,'#ffb4c9');
      color.addColorStop(1,'#e87199');
      c.fillStyle = color;
      c.globalAlpha = Math.min(.96,.42+p.z*.5);
      c.beginPath();
      c.moveTo(-1,0);
      c.bezierCurveTo(-.35,-.86,.85,-.67,1,-.14);
      c.lineTo(.73,0);
      c.bezierCurveTo(1.21,.3,.05,.82,-1,0);
      c.fill();
      c.restore();
    }
    // Project the luminous compass onto the terrace in the cover-scaled artwork.
    const {x, y, size} = this.stage;
    const ratio = Math.min(w/1150,h/910);
    if(w>760 && y<h) {
      c.save();
      c.translate(x,y);
      c.scale(ratio,ratio*.225);
      c.rotate(t*.13);
      c.shadowBlur=9;
      c.shadowColor='#ffad36';
      c.strokeStyle='#fffce3';
      c.fillStyle='#fffdf5';
      c.lineWidth=3;
      c.globalAlpha=.68+.19*Math.sin(t*1.4);
      for(const r of [188,230,238]) {
        c.beginPath();c.arc(0,0,r,0,Math.PI*2);c.stroke();
      }
      for(let i=0;i<16;i++) {
        c.rotate(Math.PI/8);
        c.beginPath();
        c.moveTo(105,0);c.lineTo(94,20);c.lineTo(i%2?163:212,0);c.lineTo(94,-20);c.closePath();c.stroke();
        c.beginPath();c.moveTo(225,0);c.lineTo(238,10);c.lineTo(252,0);c.lineTo(238,-10);c.fill();
      }
      c.restore();
    }
    if (this.showAthena && this.athena) {
      drawShadow(c,x,y,size);
      this.figure.draw(this.athena,now);
    }
    if (w<=760) return;
    for(let i=0;i<46;i++) {
      const f=(t*.11+i*.371)%1, pulse=Math.sin(f*Math.PI)**2;
      const px=x+ratio*(Math.sin(i*4.1)*215+25*Math.cos(2*t+i)),py=y+ratio*(22*Math.cos(i)-220*f);
      const glow=c.createRadialGradient(px,py,0,px,py,11);
      glow.addColorStop(0,'#ffffff');glow.addColorStop(.25,'#ffeb99');glow.addColorStop(1,'#ffab1800');
      c.globalAlpha=pulse;c.fillStyle=glow;
      c.fillRect(px-11,py-11,22,22);
      if(i%4===0) {
        c.fillStyle='#fff';c.fillRect(px-.8,py-9*pulse,1.6,18*pulse);c.fillRect(px-6*pulse,py-.8,12*pulse,1.6);
      }
    }
    c.globalAlpha=1;
  };
}
customElements.define('vie-palace-wind', PalaceWind);
