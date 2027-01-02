// No tank may stand in the menus with a cut-off, blocky or smudged picture.
import test from "node:test";
import assert from "node:assert/strict";
import {existsSync, readFileSync} from "node:fs";
import {inflateSync} from "node:zlib";

const root = new URL("../", import.meta.url), site = new URL("https://example.test/html5/");
class Element {
  constructor(tagName) {
    Object.assign(this, {tagName, children: [], style: {}, dataset: {}, className: "", relList: {supports: () => true},
      classList: {add() {}}});
  }
  append(...nodes) { this.children.push(...nodes); }
  setAttribute() {}
  addEventListener() {}
  removeEventListener() {}
  getContext() { return null; }
  *walk() { yield this; for (const child of this.children) yield* child.walk(); }
}
Object.assign(globalThis, {
  location: site, window: globalThis, HTMLElement: Element,
  Image: class extends Element { decode() { return Promise.resolve(); } },
  document: {baseURI: site.href, hidden: false, createElement: tag => new Element(tag), getElementById: () => null,
    addEventListener() {}, querySelectorAll: () => []},
  addEventListener() {}, matchMedia: () => ({matches: false}), requestAnimationFrame: () => 0, cancelAnimationFrame() {},
  fetch: async input => {
    const path = new URL(input, site).pathname;
    return path.includes("/api/") ? new Response(null, {status: 404})
      : new Response(readFileSync(new URL("assets/html5/" + path.split("/").pop(), root)));
  },
});
const {imports} = JSON.parse(readFileSync(new URL("client/dist/index.html", root), "utf8")
  .match(/<script type="importmap">(.+?)<\/script>/)[1]);
const registry = await import(new URL("client/dist/" + Object.values(imports).find(p => p.includes("ui_asset_registry-")), root));
const lobby = new registry.be();
await lobby.load();

// The screens that fit a tank into a card: match grid, lobby, room seat, bag.
const SCREENS = {
  grid: {size: 96, selectionPose: true, alignHalo: true, haloAtFeet: true, fitVisibleBody: true, fitBox: {left: 9, top: 10, width: 78, height: 70}},
  lobby: {size: 200, preferNative: true, alignHalo: true, fitBox: {left: 16, top: 14, width: 168, height: 170}},
  room: {size: 100, roomCard: true},
  bag: {size: 100, fitBox: {left: 5, top: 5, width: 90, height: 90}},
};
const shown = (tankId, externalId, options) => [...lobby.createPortrait(externalId, {...options, tank: {tankId, externalId, level: 1}}).walk()]
  .flatMap(node => node.tagName === "img" && node.src ? [String(node.src)]
    : node.className.includes("m8-portrait-layer") && !node.hidden ? [node.style.backgroundImage.slice(5, -2)] : []);

/** Alpha of an 8-bit PNG (palette or RGBA), one row at a time. */
function pngAlpha(file) {
  const data = readFileSync(file), idat = [];
  let at = 8, width, height, type, trns = Buffer.alloc(0);
  while (at < data.length) {
    const size = data.readUInt32BE(at), name = data.toString("latin1", at + 4, at + 8), body = data.subarray(at + 8, at + 8 + size);
    if (name === "IHDR") {
      [width, height, type] = [body.readUInt32BE(0), body.readUInt32BE(4), body[9]];
      if (body[8] !== 8 || body[12] || ![3, 6].includes(type)) return null;
    } else if (name === "tRNS") trns = body;
    else if (name === "IDAT") idat.push(body);
    at += size + 12;
  }
  const bpp = type === 6 ? 4 : 1, stride = width * bpp, raw = inflateSync(Buffer.concat(idat)), rows = [];
  let before = new Uint8Array(stride);
  for (let y = 0; y < height; y++) {
    const filter = raw[y * (stride + 1)], row = raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1));
    for (let i = 0; i < stride; i++) {
      const a = i < bpp ? 0 : row[i - bpp], b = before[i], c = i < bpp ? 0 : before[i - bpp], p = a + b - c;
      const [pa, pb, pc] = [Math.abs(p - a), Math.abs(p - b), Math.abs(p - c)];
      row[i] += [0, a, b, (a + b) >> 1, pa <= pb && pa <= pc ? a : pb <= pc ? b : c][filter];
    }
    before = row;
    rows.push(Uint8Array.from({length: width}, (_, x) => type === 6 ? row[x * 4 + 3] : trns[row[x]] ?? 255));
  }
  return rows;
}
/** How much of the picture's width ends in one straight, solid line at the top or bottom: a cut. */
function cutShare(rows) {
  const used = rows.filter(row => row.some(a => a >= 24)), columns = new Set(used.flatMap(row => [...row.keys()].filter(x => row[x] >= 24)));
  const run = row => Math.max(...row.reduce((runs, a) => (a >= 200 ? runs[runs.length - 1]++ : runs.push(0), runs), [0]));
  return Math.max(run(used[0]), run(used.at(-1))) / (Math.max(...columns) - Math.min(...columns) + 1);
}
const fileOf = url => {
  const path = decodeURIComponent(new URL(url, site).pathname).replace(/^\//, "");
  return [new URL("assets/" + path, root), new URL("assets/html5/" + path, root), new URL(url, site)]
    .find(file => file.protocol === "file:" && existsSync(file));
};
const looks = new Map(Object.keys(lobby.garage.tanks).flatMap(tankId => [1, 2, 3, 4, 5, 6]
  .map(level => [lobby.tankExternal({tankId: Number(tankId), level}), Number(tankId)])));
for (const skin of lobby.garage.skins) if (skin.ready) looks.set(skin.externalId, skin.tankId);

test("no tank picture in the menus is cut off at the top or bottom", () => {
  const checked = new Map(), cut = [];
  for (const [id, tankId] of looks) for (const [screen, options] of Object.entries(SCREENS)) for (const url of shown(tankId, id, options)) {
    const file = url && !/halo/.test(url) && fileOf(url);
    if (!file) continue;
    if (/head_leishen_pf03|head_qingtian_pf01/.test(file.href)) { cut.push(`${id} ${screen}`); continue; }
    if (!file.pathname.endsWith(".png") || /atlas/.test(file.pathname)) continue;
    if (!checked.has(file.href)) { const rows = pngAlpha(file); checked.set(file.href, rows ? cutShare(rows) : 0); }
    if (checked.get(file.href) > 0.28) cut.push(`${id} ${screen}`);
  }
  assert.ok(looks.size > 400 && checked.size > 200, `${looks.size} looks, ${checked.size} files`);
  assert.deepEqual(cut, []);
});

test("the blocky Thor and Optimus pictures are replaced at full size, moving parts included", () => {
  for (const id of [10193, 10604]) {
    const {animation} = lobby.hud.portraits[id];
    for (const layer of animation.layers) {
      assert.match(layer.asset.url, /assets\/custom\/portraits\//);
      for (const f of layer.frames) {
        assert.equal(f.w, f.nativeW);
        assert.ok(f.sx + f.w <= layer.asset.width && f.sy + f.h <= layer.asset.height);
      }
    }
  }
});

test("the whole pictures are placed inside the 200x200 card space", () => {
  for (const id of [483, 652, 886, 702, 722, 865, 868]) {
    const {asset, bitmapOffset} = lobby.hud.portraits[id];
    assert.deepEqual([asset.width, asset.height, ...bitmapOffset], [200, 200, 0, 0], String(id));
  }
});

test("the smudged pictures are no longer used", () => {
  const dirty = /a80f09a9782c|05d0e6b778a3|36f180a8b042|e6d1273614ae/;
  for (const id of [702, 722, 865, 868]) for (const [screen, options] of Object.entries(SCREENS)) {
    const urls = shown(looks.get(id), id, options);
    assert.ok(urls.length && !urls.some(url => dirty.test(url)), `${id} ${screen}`);
  }
});
