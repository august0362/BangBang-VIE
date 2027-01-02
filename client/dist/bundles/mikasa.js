// Mikasa (tank 10000078), SS skin 10648 "Xạ Thủ Bóng Đêm". The client files of this skin were missing for a long time.
// Every rule is copied from the SSS skin 10649, which has the same build; only the pictures and the ids differ.
// Art: art_src/mikasa, cut by docs/tanks/mikasa_dark/build.py, packed by tools/art.py.
import {art, artSheet} from "./art.js?v=1";

const TANK = 10000078, SKIN = 10648, TWIN = 10649, BODY = 9663, CANNON = 9662;
const sheet = (name, grid) => artSheet(`mikasa/${name}.png`, grid);

// One cell for every 4 pixels of rope; a short cell shares its row with a long one (same sums as build.py).
function hook() {
  const step = 4, count = 180, pair = 945, wide = 4, left = 49, top = 65, h = 128;
  const width = k => left + Math.floor(k * step * .989 + .5) + 69;
  const cells = Array.from({length: count}, (_, k) => {
    const short = Math.min(k, count - 1 - k);
    return {sx: short % wide * pair + (k === short ? 0 : width(short)), sy: Math.floor(short / wide) * h,
      w: width(k), h, offsetX: -left, offsetY: -top};
  });
  const asset = art("mikasa/hook.png");
  const frames = Array.from({length: count * step}, (_, i) => ({...cells[Math.floor(i / step)], sourceFrame: i + 1}));
  return {...asset, derived: {asset, frames, mode: "distance-frames", nativePlayback: "distance-indexed"}};
}

const effects = () => ({
  "zh_CN/swf/buff/buff_sanli02_pf02.swf": sheet("mark", {cols: 8, count: 16, w: 78, h: 79, anchor: [39, 63]}),
  "zh_CN/swf/buff/buff_sanli03_pf02.swf": sheet("storm", {cols: 4, count: 16, w: 162, h: 162, anchor: [82, 85]}),
  "zh_CN/swf/skills/skill_sanli02_pf02.swf": sheet("spin", {cols: 4, count: 11, w: 339, h: 318, anchor: [175, 159]}),
  "zh_CN/swf/skills/skill_sanli03_pf02.swf": sheet("slash", {cols: 5, count: 20, w: 194, h: 428, anchor: [98, 257]}),
  "zh_CN/tank/bullet/swf/bullet_sanli02_pf02.swf": hook(),
  "zh_CN/tank/bullet/bullet_sanli01_pf02.png": art("mikasa/shot.png"),
  "zh_CN/icon/buff/buff_sanli01_pf02.jpg": art("mikasa/icon_mark.png"),
  "zh_CN/icon/buff/buff_sanli02_pf02.jpg": art("mikasa/icon_slow.png"),
  "zh_CN/tank/body/sanli_pf02_body.png": art("mikasa/body.png"),
  "zh_CN/tank/cannon/sanli_pf02_cannon.png": art("mikasa/cannon.png"),
});

// 475xxx -> 474xxx (skills, buffs), 592xx -> 591xx (effects), 10649 -> 10648.
const twinId = id => {
  const n = Number(id);
  if (n === TWIN) return SKIN;
  if (n >= 475000 && n < 476000) return n - 1000;
  return n >= 59200 && n < 59300 ? n - 100 : n;
};
const isTwin = id => twinId(id) !== Number(id);

function appearance(twin) {
  const look = structuredClone(twin), {body, cannon} = look;
  const grid = (cols, count, size) => Array.from({length: count}, (_, i) => ({
    sx: i % cols * size, sy: Math.floor(i / cols) * size, w: size, h: size, offsetX: -size / 2, offsetY: -size / 2, sourceFrame: i,
  }));
  look.externalId = SKIN;
  Object.assign(look.raw, {nId: SKIN, nBodyId: BODY, nCrenelId: CANNON});
  Object.assign(body, {componentId: BODY, source: art("mikasa/body.png"),
    grid: {width: 220, height: 220}, offsetX: -110, offsetY: -110, frames: grid(6, 48, 220)});
  Object.assign(body.raw, {nTemplateId: BODY, iGridWidth: 220, iGridHeight: 220, iOffsetX: -110, iOffsetY: -110, iReuseA: 6,
    szImageFile: "sanli_pf01_body", szAvatarImage1: "sanli_pf01.swf"});
  body.directionLayout.framesPerDirection = 6;
  const shots = grid(6, 6, 200);
  Object.assign(cannon, {componentId: CANNON, source: art("mikasa/cannon.png"),
    frames: [shots[5], ...shots.slice(0, 5)]});
  Object.assign(cannon.raw, {nTemplateId: CANNON, strReuseB: "6", szImageFile: "sanli_pf01_cannon"});
  Object.assign(cannon.animation, {ticksPerFrame: 6, fireFrames: [0, 1, 2, 3, 4, 5]});
  return look;
}

export function installMikasaBattle(catalog) {
  const twin = catalog.appearances?.[TWIN], tank = catalog.dependencyManifests?.tanks?.[TANK];
  if (!twin || !tank?.skins?.[TWIN] || catalog.appearances[SKIN]) return;
  const swap = effects(), twinFiles = new Set(Object.keys(swap));
  for (const asset of Object.values(swap)) catalog.assets[asset.logical] = asset;
  const bind = resources => Object.fromEntries(Object.entries(resources ?? {})
    .map(([key, ref]) => [key, swap[ref?.logical] ?? ref]));
  for (const group of ["buffs", "exhibits"]) {
    for (const [id, row] of Object.entries(catalog[group])) {
      const own = isTwin(id) && catalog[group][twinId(id)];
      if (!own) continue;
      own.resources = bind(row.resources);
      if (row.rendererBinding) own.rendererBinding = {...row.rendererBinding};
      if (row.canonicalNativeBuffIds) own.canonicalNativeBuffIds = row.canonicalNativeBuffIds.map(twinId);
    }
  }
  catalog.appearances[SKIN] = appearance(twin);

  const ids = typed => Object.fromEntries(Object.entries(typed ?? {}).map(([kind, list]) => [kind, list.map(twinId)]));
  const manifest = source => {
    const files = source.logicalResources.filter(name => !twinFiles.has(name));
    const own = source.logicalResources.filter(name => twinFiles.has(name)).map(name => swap[name]);
    const urls = new Set([...twinFiles].flatMap(name => {
      const asset = catalog.assets[name], drawn = asset?.derived;
      return [asset?.url, drawn?.asset?.url, ...(drawn?.assets ?? []).map(page => page.url)];
    }));
    const keep = list => list?.filter(url => !urls.has(url));
    const out = {...source, typedIds: ids(source.typedIds), logicalResources: [...files, ...own.map(a => a.logical)]};
    if (source.assetUrls) out.assetUrls = [...keep(source.assetUrls), ...own.map(a => a.url)];
    if (source.imageUrls) out.imageUrls = [...keep(source.imageUrls), ...own.map(a => a.url)];
    if (source.originalSources) out.originalSources = [...source.originalSources.filter(a => !twinFiles.has(a.logical)), ...own.map(a => art(a.logical))];
    return out;
  };
  const skin = manifest(tank.skins[TWIN]);
  const remap = skin.presentationRemap;
  const pairs = group => Object.fromEntries(Object.entries(group ?? {}).map(([base, shown]) => [base, twinId(shown)]));
  skin.externalId = SKIN;
  skin.presentationRemap = {...remap, skill: pairs(remap.skill), buff: pairs(remap.buff)};
  tank.skins[SKIN] = skin;
  for (const group of Object.values(catalog.dependencyManifests.runtime)) {
    for (const [id, row] of Object.entries(group)) if (isTwin(id)) group[twinId(id)] = manifest(row);
  }
  const supported = catalog.tanks?.[TANK]?.supportedSkinIds;
  if (supported && !supported.includes(SKIN)) supported.push(SKIN);
}
