// Whole tank pictures for the looks whose original picture is cut off, blocky or dirty.
// The original game framed a 178x98 "head" strip in its cards, so the cut edges never showed. Our cards
// show the tank standing free, where the same strip looks like a tank with pieces missing.
import {art} from "./art.js?v=1";

const still = name => ({asset: art(`portraits/${name}.png`)});

function film(name, {cols, count, w, h, x, y, ms}) {
  const frames = Array.from({length: count}, (_, i) => ({
    sourceFrame: i + 1, sx: (i % cols) * w, sy: Math.floor(i / cols) * h, w, h, nativeW: w, nativeH: h, offsetX: x, offsetY: y,
  }));
  return {asset: art(`${name.includes("/") ? name : "portraits/" + name}.png`), frames, frameMs: ms};
}
const tick = 1000 / 24;
// Layers from back to front; the last one is the body.
const moving = (...layers) => ({asset: layers.at(-1).asset, animation: {mode: "full-layers", frameMs: layers.at(-1).frameMs, layers}});

const WHOLE = {
  10648: () => moving(film("mikasa/portrait", {cols: 4, count: 16, w: 227, h: 214, x: 6, y: -29, ms: tick})),
  483: () => still("groot_base"),
  652: () => ({...still("strange_ii"), bitmapOffset: [0, 0]}),
  886: () => still("tsubasa_base"),
  702: () => still("gilgamesh_ii"),
  865: () => still("hikari_ii"),
  10193: () => moving(
    film("thor_judge_flame", {cols: 4, count: 8, w: 100, h: 105, x: 125, y: 0, ms: 2 * tick}),
    film("thor_judge_body", {cols: 4, count: 12, w: 212, h: 194, x: 4, y: 6, ms: 2 * tick})),
  10604: () => moving(
    film("optimus_sky_flame", {cols: 4, count: 7, w: 190, h: 125, x: 20, y: -15, ms: tick}),
    film("optimus_sky_body", {cols: 4, count: 16, w: 196, h: 140, x: 4, y: 28, ms: tick})),
};
// The game has a clean copy of these two under another name.
const CLEAN_HEAD = [722, 868];

export function installFullPortraits(assets) {
  const {portraits} = assets.hud, {selectionHeads} = assets.panels;
  for (const [id, whole] of Object.entries(WHOLE)) {
    portraits[id] = {externalId: Number(id), defaultSize: 200, bitmapOffset: [0, 0], ...portraits[id], ...whole()};
  }
  for (const id of CLEAN_HEAD) {
    portraits[id] = {...portraits[id], asset: {...selectionHeads[id], width: 200, height: 200}};
  }
}
