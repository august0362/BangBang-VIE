// Skin IDs are mapped by the server for both the owner and copied skills.
// Only Barbatos uses the 616xxx skill set and the 750xx exhibits.
import {artSheet} from "./art.js?v=1";

const WOLF = 10000040;
const GOLDEN_MONSTER = 2907002;
const GOLDEN_MONSTER_LOOK = 10162;
const SS = 4;

const WHIRL_BOOST = 314306;
const SPACE_IDS = [314301, 616301, 914301];
const TAUNT = "Khiêu Khích";

// Only recolor the original Wolf E, R and Space tracks. Never replace their frames.
const WHITE_EFFECTS = new Set([472, 473, 474, 314202, 314213, 314303]);
export function wolfWhiteEffect(id, caster) {
  if (!WHITE_EFFECTS.has(Number(id))) return false;
  const look = Number(caster?.tankId) === 10000055 ? caster.bbCopySkins?.[WOLF] : caster?.externalId;
  return Number(look) === GOLDEN_MONSTER_LOOK;
}

// Cache the white mask per decoded atlas. Alpha, timing, crop and pivot come
// from the native animation, and the original texture remains shared.
const whitePages = new WeakMap(), whiteSlashes = new WeakMap();
export function wolfWhitePage(image, slash = false) {
  if (!image) return image;
  const pages = slash ? whiteSlashes : whitePages;
  let page = pages.get(image);
  if (!page) {
    page = document.createElement("canvas");
    page.width = image.naturalWidth || image.width;
    page.height = image.naturalHeight || image.height;
    const ctx = page.getContext("2d");
    // Keep the dark fur, metal edges and claw grooves visible on opaque frames.
    if (!slash && "filter" in ctx) {
      ctx.filter = "grayscale(1) brightness(1.38)";
      ctx.drawImage(image, 0, 0);
    } else {
      ctx.drawImage(image, 0, 0);
      ctx.globalCompositeOperation = "source-in";
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, page.width, page.height);
    }
    pages.set(image, page);
  }
  return page;
}

export function wolfWhirlScale(exhibit, caster) {
  if (![473, 75031, 91473].includes(Number(exhibit?.nBulletId))) return 1;
  if (!Object.values(caster?.buffs ?? {}).some(buff => buff.templateId === WHIRL_BOOST)) return 1.1;
  return 1.925;
}

export function installWolfUI(lobby) {
  const tank = lobby.garage?.tanks?.[WOLF];
  const wizard = lobby.presentation?.panels?.wizardTanks?.[WOLF];
  if (tank) tank.classification = 1;
  const hpByLevel = [3536, 3677, 3890, 4173, 4526, 4950];
  hpByLevel.forEach((hp, index) => {
    const stats = lobby.garage?.levels?.[WOLF + ":" + (index + 1)]?.stats;
    if (stats) stats.iHp = hp;
  });
  for (const entry of [tank, wizard]) {
    if (entry) entry.nativeRole = "Đấu sĩ · Hút máu · Sinh tồn";
  }
  for (const id of SPACE_IDS) {
    const skill = lobby.garage?.skills?.[id + ":1"];
    if (skill) skill.name = TAUNT;
    const text = lobby.modes?.skillText?.[id];
    if (text) text.name = TAUNT;
  }
  const item = lobby.garage?.items?.[GOLDEN_MONSTER];
  if (item) item.quality = SS;
  for (const row of lobby.presentation?.skinCandidates?.[WOLF] ?? []) {
    if (row.itemId === GOLDEN_MONSTER) row.quality = SS;
  }
}

// The badge is baked into the bottom-right corner of every frame.
// Clip the body layer in its own 200px coordinates, leaving the halo alone.
export function hideBarbatosBadge(layer) {
  layer.style.clipPath = "path('M-100 -100 H300 V175 H176 Q157 175 161 198 L151 192 V300 H-100 Z')";
}

function sheet(name, w, h, count, cols, fps = 24) {
  return artSheet("wolf/barbatos_" + name + ".png", {w, h, count, cols, fps});
}

function kimSheet(name, w, h, count, cols, extra = {}) {
  return artSheet("wolf/kimlang_" + name + ".png", {w, h, count, cols, ...extra});
}

export function wolfProjectileScale(shot) {
  // The two SSS skins use separate, already full-sized projectiles.
  return Number(shot?.templateId) === 314100 ? 1.55 : 1;
}

export function installWolfBattle(catalog) {
  const {exhibits, buffs, skills} = catalog;
  for (const id of SPACE_IDS) {
    if (skills?.[id]) skills[id].szName = TAUNT;
    const text = catalog.modePresentation?.skillText?.[id];
    if (text) text.name = TAUNT;
    for (const offset of [2, 3, 4]) {
      if (buffs?.[id + offset]) buffs[id + offset].szBuffName = TAUNT;
    }
  }
  if (buffs?.[314303]) {
    const icon = buffs[314303];
    buffs[WHIRL_BOOST] = {
      nBuffId: WHIRL_BOOST, nEffectType: 0, iAspect: 1, iUseNum: -1, isShow: 1,
      iPersistTime: 5000, iStackCount: 1, hudVisible: true, canonicalNativeBuffIds: [WHIRL_BOOST],
      szBuffName: TAUNT, szBuffDesc: "Bán kính R và phản đòn tăng từ 185 lên 324 trong 5 giây.",
      szBuffIcon: icon.szBuffIcon, resources: {szBuffIcon: icon.resources.szBuffIcon},
    };
    catalog.dependencyManifests.runtime.buff[WHIRL_BOOST] = {
      logicalResources: [icon.resources.szBuffIcon.logical], missing: [],
    };
  }
  function bind(row, key, fx) {
    if (!row) return;
    row[key] = fx?.logical ?? null;
    row.resources = {...row.resources, [key]: fx};
  }
  if (skills?.[914100]?.iBulletEffectId === 91471) {
    const spark = kimSheet("hit", 106, 106, 8, 4);
    bind(exhibits[91471], "szBulletImage", kimSheet("bolt", 76, 104, 6, 3));
    bind(exhibits[91471], "szExplodeFileName", spark);
    bind(exhibits[91472], "szBulletImage", kimSheet("pounce", 162, 208, 6, 3));
    bind(exhibits[91472], "szExplodeFileName", spark);
    bind(buffs[914202], "szBuffSwf", kimSheet("wake", 164, 240, 8, 4, {anchor: [82, 53]}));
    bind(buffs[914213], "szBuffSwf", kimSheet("impact", 210, 210, 10, 5));
    // Keep the native concentric slashes and taunt crest on their original timelines.
    if (exhibits[91473]) exhibits[91473].bbWolfAccent = kimSheet("whirl", 340, 340, 13, 5);
    if (exhibits[91474]) exhibits[91474].bbWolfAccent = kimSheet("roar", 448, 448, 20, 5);
  }
  if (skills?.[616100]?.iBulletEffectId !== 75001) return;
  const hit = sheet("spark", 126, 126, 8, 4);
  bind(exhibits[75001], "szBulletImage", sheet("bolt", 64, 96, 4, 4));
  bind(exhibits[75001], "szExplodeFileName", hit);
  bind(exhibits[75021], "szBulletImage", sheet("dash", 146, 252, 8, 4));
  bind(exhibits[75021], "szExplodeFileName", hit);
  bind(buffs[616202], "szBuffSwf", sheet("jet", 144, 192, 8, 4));
  bind(buffs[616213], "szBuffSwf", sheet("cut", 168, 168, 10, 5));
  bind(exhibits[75031], "szFireEffectSwf", sheet("whirl", 388, 388, 15, 5));
  bind(exhibits[75041], "szFireEffectSwf", sheet("nova", 460, 460, 20, 5));
  // Both area attacks are centred on the caster. No second blast at the cursor.
  bind(exhibits[75031], "szExplodeFileName", null);
  bind(exhibits[75041], "szExplodeFileName", null);
  bind(buffs[616303], "szBuffSwf", sheet("crown", 112, 148, 16, 4));
}
