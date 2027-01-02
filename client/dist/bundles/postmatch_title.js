// Smooth postmatch title animations (lose layers rebuilt at 60fps+, shared 300ms ready guard for win & lose).
import {art} from "./art.js?v=1";

export const LOSE_DURATION_MS = 3250;
export const TITLE_READY_TIMEOUT_MS = 300;
export const LOSE_FINAL_DEG = 132;
export const LOSE_LAYOUT = Object.freeze({
  left: 17, top: 33, width: 517, height: 341,
  that: {left: 156, top: 88, width: 160, height: 85},
  bai: {left: 236, top: 173, width: 108, height: 72, pivotX: 18, pivotY: 46.3},
  shards: [
    {name: "lose_shard_1.png", left: 153, top: 22, width: 58, height: 38, vx: -95, vy: -120, rot: -140},
    {name: "lose_shard_2.png", left: 445, top: 82, width: 38, height: 40, vx: 135, vy: -90, rot: 160},
    {name: "lose_shard_3.png", left: -17, top: 170, width: 38, height: 45, vx: -155, vy: 35, rot: -180},
    {name: "lose_shard_4.png", left: 445, top: 315, width: 48, height: 45, vx: 115, vy: 125, rot: 190},
  ],
});

const clamp01 = v => v < 0 ? 0 : v > 1 ? 1 : v;
const easeOutCubic = t => 1 - (1 - t) ** 3;
const easeOutBack = t => {
  const c1 = 1.70158, c3 = c1 + 1;
  return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2;
};

/** Exact damped pendulum matching original title_lose.png frames 34..54 (132 deg final). */
export function loseBaiAngle(elapsedMs) {
  const start = 1417; // frame 34 @ 24fps
  if (elapsedMs <= start) return 0;
  const s = (elapsedMs - start) / 1000;
  if (s >= 0.95) return LOSE_FINAL_DEG;
  // Critically damped-underdamped spring replicating f39 overshoot -> f41 bounce -> f46 -> f50 -> f54 settle.
  const decay = Math.exp(-5.4 * s);
  const osc = Math.cos(17.5 * s) + 0.31 * Math.sin(17.5 * s);
  return LOSE_FINAL_DEG * (1 - decay * osc);
}

/** Compute deterministic transform/opacity for every lose layer at elapsedMs. */
export function sampleLoseTitle(elapsedMs, reducedMotion = false) {
  if (reducedMotion) {
    return {
      frameOpacity: 1, frameScale: 1, shakeX: 0, shakeY: 0,
      textOpacity: 1, textScale: 1, baiDeg: LOSE_FINAL_DEG,
      shardProgress: 1, shardOpacity: 0, done: true,
    };
  }
  const t = Math.max(0, elapsedMs);
  // 0..167ms: prep before impact (matches frames 0..4)
  // 167..375ms: THẤT & BẠI slam down from giant faint scale (frames 5..9)
  const slamT = clamp01((t - 140) / 235);
  const slamE = easeOutCubic(slamT);
  const textOpacity = t < 140 ? 0 : clamp01(0.18 + 0.82 * easeOutCubic(clamp01((t - 140) / 160)));
  const textScale = t < 140 ? 2.4 : 2.4 - 1.4 * slamE;

  // 360..490ms: shattered mirror frame bursts in right as letters land
  const frameT = clamp01((t - 355) / 150);
  const frameOpacity = frameT <= 0 ? 0 : clamp01(frameT * 2.2);
  const frameScale = frameT <= 0 ? 0.65 : 0.65 + 0.35 * easeOutBack(frameT);

  // 370..690ms: brief damped shake on impact
  let shakeX = 0, shakeY = 0;
  if (t >= 370 && t < 690) {
    const k = (t - 370) / 320;
    const amp = 7.5 * (1 - k) * (1 - k);
    shakeX = Math.sin(k * Math.PI * 9) * amp;
    shakeY = Math.cos(k * Math.PI * 7.5) * amp * 0.7;
  }

  // 375..1000ms: glass shards fly outward and fade
  const shardProgress = clamp01((t - 375) / 625);
  const shardOpacity = t < 375 || shardProgress >= 1 ? 0 : clamp01((1 - shardProgress) * 1.45);

  return {
    frameOpacity, frameScale, shakeX, shakeY,
    textOpacity, textScale,
    baiDeg: loseBaiAngle(t),
    shardProgress, shardOpacity,
    done: t >= LOSE_DURATION_MS,
  };
}

export function raceReadyTimeout(promise, timeoutMs = TITLE_READY_TIMEOUT_MS) {
  return new Promise(resolve => {
    let settled = false;
    const finish = value => { if (!settled) { settled = true; clearTimeout(timer); resolve(value); } };
    const timer = setTimeout(() => finish(null), timeoutMs);
    Promise.resolve(promise).then(finish, () => finish(null));
  });
}

let losePreloadPromise = null;
const loseAssetList = () => [
  "postmatch/lose_frame.png",
  "postmatch/lose_that.png",
  "postmatch/lose_bai.png",
  ...LOSE_LAYOUT.shards.map(s => `postmatch/${s.name}`),
].map(key => art(key));

export function preloadLoseTitle(resolveUrl = a => a.url) {
  if (losePreloadPromise) return losePreloadPromise;
  const assets = loseAssetList();
  losePreloadPromise = Promise.all(assets.map(asset => new Promise(resolve => {
    const img = new Image();
    img.decoding = "async";
    img.src = resolveUrl(asset);
    const ok = () => resolve(img);
    if (typeof img.decode === "function") img.decode().then(ok, () => resolve(null));
    else { img.onload = ok; img.onerror = () => resolve(null); }
  }))).then(list => list.every(Boolean) ? list : null);
  return losePreloadPromise;
}

export function createLoseTitleNodes(doc, resolveUrl = a => a.url) {
  const mk = (tag, cls) => {
    const el = doc.createElement(tag);
    el.className = cls;
    return el;
  };
  const root = mk("div", "m86-lose-anim");
  root.setAttribute("role", "img");
  root.setAttribute("aria-label", "THẤT BẠI");
  Object.assign(root.style, {
    position: "absolute", left: `${LOSE_LAYOUT.left}px`, top: `${LOSE_LAYOUT.top}px`,
    width: `${LOSE_LAYOUT.width}px`, height: `${LOSE_LAYOUT.height}px`,
    pointerEvents: "none", transformOrigin: "260px 168px", willChange: "transform",
  });

  const frame = mk("img", "m86-lose-frame");
  frame.alt = ""; frame.draggable = false; frame.src = resolveUrl(art("postmatch/lose_frame.png"));
  Object.assign(frame.style, {
    position: "absolute", left: "0px", top: "0px",
    width: `${LOSE_LAYOUT.width}px`, height: `${LOSE_LAYOUT.height}px`,
    transformOrigin: "260px 168px", willChange: "transform,opacity",
  });

  const textGroup = mk("div", "m86-lose-words");
  Object.assign(textGroup.style, {
    position: "absolute", left: "0px", top: "0px",
    width: `${LOSE_LAYOUT.width}px`, height: `${LOSE_LAYOUT.height}px`,
    transformOrigin: "252px 162px", willChange: "transform,opacity",
  });

  const that = mk("img", "m86-lose-that");
  that.alt = ""; that.draggable = false; that.src = resolveUrl(art("postmatch/lose_that.png"));
  Object.assign(that.style, {
    position: "absolute",
    left: `${LOSE_LAYOUT.that.left}px`, top: `${LOSE_LAYOUT.that.top}px`,
    width: `${LOSE_LAYOUT.that.width}px`, height: `${LOSE_LAYOUT.that.height}px`,
  });

  const bai = mk("img", "m86-lose-bai");
  bai.alt = ""; bai.draggable = false; bai.src = resolveUrl(art("postmatch/lose_bai.png"));
  Object.assign(bai.style, {
    position: "absolute",
    left: `${LOSE_LAYOUT.bai.left}px`, top: `${LOSE_LAYOUT.bai.top}px`,
    width: `${LOSE_LAYOUT.bai.width}px`, height: `${LOSE_LAYOUT.bai.height}px`,
    transformOrigin: `${LOSE_LAYOUT.bai.pivotX}px ${LOSE_LAYOUT.bai.pivotY}px`,
    willChange: "transform",
  });

  textGroup.append(that, bai);

  const shards = LOSE_LAYOUT.shards.map(spec => {
    const el = mk("img", "m86-lose-shard");
    el.alt = ""; el.draggable = false; el.src = resolveUrl(art(`postmatch/${spec.name}`));
    Object.assign(el.style, {
      position: "absolute", left: `${spec.left}px`, top: `${spec.top}px`,
      width: `${spec.width}px`, height: `${spec.height}px`,
      opacity: "0", willChange: "transform,opacity",
    });
    return {el, spec};
  });

  root.append(frame, ...shards.map(s => s.el), textGroup);
  return {root, frame, textGroup, that, bai, shards};
}

export function applyLoseTitleFrame(nodes, elapsedMs, reducedMotion = false) {
  const s = sampleLoseTitle(elapsedMs, reducedMotion);
  nodes.root.style.transform = `translate3d(${s.shakeX.toFixed(2)}px, ${s.shakeY.toFixed(2)}px, 0)`;
  nodes.frame.style.opacity = s.frameOpacity.toFixed(3);
  nodes.frame.style.transform = `scale(${s.frameScale.toFixed(4)})`;
  nodes.textGroup.style.opacity = s.textOpacity.toFixed(3);
  nodes.textGroup.style.transform = `scale(${s.textScale.toFixed(4)})`;
  nodes.bai.style.transform = `rotate(${s.baiDeg.toFixed(2)}deg)`;
  for (const {el, spec} of nodes.shards) {
    el.style.opacity = s.shardOpacity.toFixed(3);
    const p = s.shardProgress;
    const x = spec.vx * p, y = spec.vy * p + 120 * p * p, r = spec.rot * p;
    el.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0) rotate(${r.toFixed(1)}deg)`;
  }
  return !s.done;
}

export function isEnglishMode() {
  return globalThis.bbLang?.lang === "en";
}

export function isReducedMotion() {
  return !!globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}
