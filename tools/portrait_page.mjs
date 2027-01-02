// Loads the real lobby code in node with a page that only remembers what it is given.
// Used by tools/portrait_fit.py (to list the tank pictures) and tests/portrait_fit.test.mjs.
import {readFileSync, writeFileSync} from "node:fs";
import {pathToFileURL} from "node:url";

const root = new URL("../", import.meta.url);
const read = path => readFileSync(new URL(path, root));
const site = new URL("https://example.test/html5/");

export class Element {
  constructor(tagName) {
    Object.assign(this, {tagName, children: [], style: {}, dataset: {}, className: "", relList: {supports: () => true}});
    this.classList = {add: (...names) => { this.className += " " + names.join(" "); }};
  }
  append(...nodes) { for (const node of nodes) { node.parent = this; this.children.push(node); } }
  setAttribute() {}
  addEventListener() {}
  *walk() { yield this; for (const child of this.children) yield* child.walk(); }
  find(test) { for (const node of this.walk()) if (test(node)) return node; }
}
Object.assign(globalThis, {
  location: site, window: globalThis, HTMLElement: Element,
  Image: class extends Element { decode() { return Promise.resolve(); } },
  document: {baseURI: site.href, hidden: false, createElement: tag => new Element(tag),
             getElementById: () => null, addEventListener() {}, querySelectorAll: () => []},
  addEventListener() {}, matchMedia: () => ({matches: false}), requestAnimationFrame: () => 0,
  cancelAnimationFrame() {},
  fetch: async input => {
    const path = new URL(input, site).pathname;
    return path.includes("/api/") ? new Response(null, {status: 404})
      : new Response(read("assets/html5/" + path.split("/").pop()));
  },
});

const {imports} = JSON.parse(read("client/dist/index.html").toString().match(/<script type="importmap">(.+?)<\/script>/)[1]);
const file = Object.values(imports).find(path => path.startsWith("./bundles/ui_asset_registry-"));
export const registry = await import(new URL("client/dist/" + file, root));
export const lobby = new registry.be();
await lobby.load();

/** Every look a player can see: each level of each tank, then the skins. */
export function looks() {
  const {tanks, levels, skins} = lobby.garage, rows = new Map();
  const add = (tankId, externalId, kind) => {
    if (externalId && !rows.has(`${tankId}:${externalId}`)) {
      rows.set(`${tankId}:${externalId}`, {tankId, externalId, kind, name: tanks[tankId].name});
    }
  };
  for (const tankId of Object.keys(tanks).map(Number)) {
    for (let level = 1; level <= 6; level++) {
      const row = levels[`${tankId}:${level}`];
      if (row) add(tankId, Number(lobby.tankExternal({tankId, level}) || row.externalId), level === 1 ? "base" : "level");
    }
  }
  for (const skin of skins) if (skin.ready && tanks[skin.tankId]) add(skin.tankId, Number(skin.externalId), "skin");
  return [...rows.values()];
}

/** The ways the menus ask for a portrait. The sizes do not matter here, only which picture each one picks. */
const box = {left: 16, top: 14, width: 168, height: 170};
const REQUESTS = [
  {size: 200, animate: true}, {size: 100, roomCard: true}, {size: 100, animate: true, fitBox: box},
  {size: 200, animate: true, alignHalo: true, fitBox: box},
  {size: 96, selectionPose: true, alignHalo: true, fitBox: box},
];

/** Every picture the menus can show, as [name in portrait_bodies.js, poses]; a pose is a list of pieces. */
export function pictures(poseCount) {
  const found = new Map();
  const ids = new Set([...looks().map(look => `${look.tankId}:${look.externalId}`),
                       ...Object.keys(lobby.hud.portraits).map(id => `0:${id}`)]);
  for (const id of ids) for (const request of REQUESTS) {
    const [tankId, externalId] = id.split(":").map(Number);
    const portrait = lobby.createPortrait(externalId, {...request, tank: tankId ? {tankId, externalId, level: 1} : null});
    const key = portrait.dataset.portraitBody;
    if (key && !found.has(key)) found.set(key, poses(key, portrait, poseCount));
  }
  return [...found];
}

function poses(key, portrait, count) {
  const source = lobby.hud.portraits[key], sequence = source?.animation || lobby.hud.effects?.[source?.effect];
  if (sequence && portrait.dataset.portraitSource !== "fullPikaPortrait") {
    const layers = sequence.layers || [sequence];
    const frameMs = Math.min(...layers.map(layer => layer.frameMs || sequence.frameMs || 1000 / 24));
    const frames = Math.max(...layers.map(layer => layer.frames.length)), shown = Math.min(frames, count);
    return Array.from({length: shown}, (_, i) =>
      layersAt(sequence, source.bitmapOffset || [0, 0], (Math.floor(i * frames / shown) + 0.01) * frameMs));
  }
  const image = portrait.find(node => node.tagName === "img" && node.src);
  const {style} = image.style.width?.endsWith("px") ? image : image.parent;
  return [[{url: image.src, x: px(style.left), y: px(style.top), w: px(style.width), h: px(style.height)}]];
}

const px = value => parseFloat(value) || 0;

/** The pieces of picture one animation shows at a time, as the lobby draws them. */
export function layersAt(sequence, offset, time) {
  const content = new Element("span");
  lobby.drawPortrait({still: sequence, sequence, offset, content, layers: []}, time);
  return content.children.filter(layer => !layer.hidden).map(({style}) => {
    const [x, y] = style.transform.match(/-?[\d.]+(?:e-?\d+)?(?=px)/g).map(Number);
    const [cropX, cropY] = style.backgroundPosition.split(" ").map(px);
    const [sheetWidth] = (style.backgroundSize || "0").split(" ").map(px);
    return {url: style.backgroundImage.slice(5, -2), x, y, w: px(style.width), h: px(style.height), cropX, cropY, sheetWidth};
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  writeFileSync(process.argv[2], JSON.stringify(pictures(12)));
  process.exit(0);
}
