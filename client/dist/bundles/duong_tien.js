// Dương Tiễn (tank 10000087): R two-hit ring, 7 s mark, 4-phase Space (whirl 360, plant spear, 1.5x straight eye).
// Art: art_src/duongtien, packed by tools/art.py. Rules live in erlang.py.
import {art, artOf} from "./art.js?v=1";
export const TANK = 10000087;
export const R_HIT2 = 361411;
export const PLANT = 361611;
export const OVERLORD = 361621;
export const SLASH_SKILLS = new Set([361301, 495301, 496301, 361601, 495601, 496601]);
export const EYE_SKILLS = new Set([361701, 495701, 496701]);
export const MARK_BUFFS = new Set([361403, 495403, 496403]);
export const ULT_BASE_RANGE = Object.freeze({
  361301: 192, 495301: 192, 496301: 192,
  361601: 192, 495601: 192, 496601: 192,
  [PLANT]: 400,
  361701: 600, 495701: 600, 496701: 600,
});
export const ULT_MAX_SCALE = 1.625;

export function erlangUltScale(markedCount) {
  const count = Math.max(0, Math.min(5, Math.trunc(Number(markedCount) || 0)));
  return 1 + 0.125 * count;
}

function clampUltScale(dist, base) {
  if (!(base > 0) || !(dist > base)) return 1;
  return Math.min(ULT_MAX_SCALE, dist / base);
}

const sprite = name => art("duongtien/" + name + ".png");
const LOOKS = ["base", "gold", "red"];
const LOOKS_BY_SKIN = {691: "base", 692: "base", 693: "base", 10672: "gold", 10673: "red"};


function sheet(fileBase, cols, count, [w, h], [px, py], look, extraOffsetY = 0) {
  const asset = sprite(fileBase + "_" + look);
  const frames = Array.from({length: count}, (_, i) => ({
    sourceFrame: i + 1,
    w,
    h,
    sx: (i % cols) * w,
    sy: Math.floor(i / cols) * h,
    drawWidth: w,
    drawHeight: h,
    offsetX: -px,
    offsetY: -py + extraOffsetY,
  }));
  return {...asset, derived: {asset, frames, timing: {nominalTickMs: 1000 / 24, ticksPerFrame: 1}}};
}

const RAISE_SPEC = ["raise", 7, 7, [200, 260], [100, 160]];
const PLANT_SPEC = ["plant", 5, 15, [480, 520], [240, 460]];
const WHIRL_SPEC = ["whirl", 4, 12, [440, 440], [220, 220]];
const EYE_SPEC = ["eye", 8, 8, [102, 213], [51, 106]];
const RING_SPEC = ["ring", 4, 12, [600, 600], [300, 300]];
const MARK_SPEC = ["mark", 8, 8, [64, 64], [32, 32]];
// The heavy blade slam of Quan Vũ's ultimate.
const PLANT_SOUND = "zh_CN/sound/bullet/guanyu4.mp3";
const LOOK_PREFIXES = ["raise", "plant", "whirl", "ring", "eye", "mark", "icon_plant", "icon_mark", "icon_bavuong"];

const icons = Object.fromEntries(LOOKS.map(look => [
  look,
  Object.freeze({plant: sprite("icon_plant_" + look), mark: sprite("icon_mark_" + look), overlord: sprite("icon_bavuong_" + look)}),
]));

export function erlangSkin(actor) {
  return Number(actor?.tankId) === 10000055 ? actor.bbCopySkins?.[TANK] : actor?.externalId;
}

export function erlangLook(actor) {
  return LOOKS_BY_SKIN[Number(erlangSkin(actor))] ?? "base";
}

export function erlangSkillFx(exhibit, caster) {
  return exhibit?.bbSkinFx?.[erlangLook(caster)] ?? exhibit?.resources?.szFireEffectSwf;
}

export function erlangSlashScale(packet) {
  const skillId = Number(packet?.skillId);
  if (skillId === PLANT) {
    if (Number(packet?.isReady) === 1) return 1;
    const dist = Math.hypot((packet.x ?? 0) - (packet.startX ?? 0), (packet.y ?? 0) - (packet.startY ?? 0));
    return clampUltScale(dist, 400);
  }
  if (!SLASH_SKILLS.has(skillId)) return 1;
  const dist = Math.hypot((packet.x ?? 0) - (packet.startX ?? 0), (packet.y ?? 0) - (packet.startY ?? 0));
  return clampUltScale(dist, 192);
}

export function erlangEyeScale(bullet) {
  if (!EYE_SKILLS.has(Number(bullet?.templateId))) return 1;
  const dist = Math.hypot((bullet.destX ?? 0) - (bullet.startX ?? 0), (bullet.destY ?? 0) - (bullet.startY ?? 0));
  return clampUltScale(dist, 600);
}

export function erlangMarkedCount(state, actor, now = null) {
  if (!state || !actor) return 0;
  const selfId = Number(actor.objectId);
  const selfCamp = actor.camp;
  let count = 0;
  for (const pool of [state.actors, state.objects]) {
    if (!pool) continue;
    for (const entity of Object.values(pool)) {
      if (!entity || entity.dead || entity.removed || entity.alive === false) continue;
      if (entity.maxHp > 0 && entity.hp <= 0) continue;
      if (entity.camp === selfCamp) continue;
      const kind = Number(entity.objectId) >>> 26;
      if (kind !== 0 && kind !== 5) continue;
      const marked = Object.values(entity.buffs ?? {}).some(buff =>
        MARK_BUFFS.has(Number(buff?.templateId)) &&
        Number(buff?.casterId) === selfId &&
        (buff.expiresAt == null || !Number.isFinite(now) || buff.expiresAt > now)
      );
      if (marked) count += 1;
    }
  }
  return count;
}

export function erlangSkillRange(state, actor, skill, now = null) {
  if (!skill) return skill;
  const base = ULT_BASE_RANGE[Number(skill.nId)];
  if (!base) return skill;
  const scale = erlangUltScale(erlangMarkedCount(state, actor, now));
  if (scale === 1) return skill;
  const range = Math.round(base * scale);
  return {...skill, iRange: range, iSelectRange: range};
}

export function erlangPlantIcon(hud, actor, skillId) {
  return Number(skillId) === PLANT ? (hud?.erlangPlantIcons?.[erlangLook(actor)] ?? null) : null;
}

function makeSkinFx(spec) {
  return Object.fromEntries(LOOKS.map(look => [look, sheet(...spec, look)]));
}

function addToManifest(catalog, manifest, asset) {
  if (!manifest) return;
  catalog.assets[asset.logical] = asset;
  if (manifest.logicalResources.includes(asset.logical)) return;
  manifest.logicalResources.push(asset.logical);
  manifest.originalSources?.push(asset);
  manifest.assetUrls?.push(asset.url);
  manifest.imageUrls?.push(asset.url);
  manifest.decodedImageBytes += asset.width * asset.height * 4;
}

const MARK_DESC = "Giảm 30% giáp trong 7 giây và gây ít hơn 20% sát thương lên người đánh dấu. Mỗi đòn của người đánh dấu trúng mục tiêu này gây thêm 45% công, hồi 1,5% máu tối đa và giảm 10% hồi chiêu E còn lại.";

export function installDuongTienBattle(catalog) {
  if (!catalog?.skills?.[361301] || !catalog?.exhibits) return catalog;
  catalog.assets ??= {};

  // Phase 1 (half-circle): play sweep on cast, keep angle centered on hull.
  for (const [skillId, exId] of [[361301, 68061], [495301, 68161], [496301, 68261]]) {
    const skill = catalog.skills[skillId];
    if (skill) catalog.skills[skillId] = {
      ...skill,
      iChargeEffectId: null,
      iSkillEffectId: exId,
      sectorAtHullCenter: true,
    };
  }

  // Phase 2 (360 whirl): play whirl sheet on cast, aim ring covers full 360.
  for (const [skillId, exId, look] of [[361601, 68071, "base"], [495601, 68171, "gold"], [496601, 68271, "red"]]) {
    const skill = catalog.skills[skillId];
    if (skill) catalog.skills[skillId] = {
      ...skill,
      iChargeEffectId: null,
      iSkillEffectId: exId,
      iSRangeType: 2,
      iSRangeParam: 360,
      sectorAtHullCenter: true,
    };
    const exhibit = catalog.exhibits[exId];
    if (exhibit) {
      const fx = sheet(...WHIRL_SPEC, look);
      catalog.exhibits[exId] = {
        ...exhibit,
        szFireEffectSwf: fx.logical,
        resources: {...exhibit.resources, szFireEffectSwf: fx},
      };
    }
  }

  // Phase 3 (Cắm Thương): raise on ready=1, plant on ready=0. The slam fans out over 60 degrees.
  const raiseFx = makeSkinFx(RAISE_SPEC);
  const plantFx = makeSkinFx(PLANT_SPEC);
  const plantSound = catalog.assets[PLANT_SOUND];
  catalog.exhibits[689611] = {
    nBulletId: 689611,
    iIsSkill: 1,
    iIsKeepFireEffect: 1,
    iIsNeedDirection: 1,
    szFireEffectSwf: raiseFx.base.logical,
    bbSkinFx: raiseFx,
    lifecycle: {layer: "above-actors", keepFireEffect: true, keepExplodeEffect: false, needDirection: true, rotateBlow: false},
    resources: {szFireEffectSwf: raiseFx.base},
  };
  catalog.exhibits[689612] = {
    nBulletId: 689612,
    iIsSkill: 1,
    iIsKeepFireEffect: 1,
    iIsNeedDirection: 1,
    szFireEffectSwf: plantFx.base.logical,
    bbSkinFx: plantFx,
    lifecycle: {layer: "below-actors", keepFireEffect: true, keepExplodeEffect: false, needDirection: true, rotateBlow: false},
    bbShake: 2,
    resources: {szFireEffectSwf: plantFx.base, ...(plantSound && {szFireSound: plantSound})},
  };
  catalog.skills[PLANT] = {
    ...catalog.skills[361601],
    nId: PLANT,
    szName: "Cắm Thương",
    iCoolTime: 0,
    iMpCost: null,
    iReadyTime: 300,
    iSkillBreakCoolTime: 500,
    iSType: 1,
    iSRangeType: 2,
    iRange: 400,
    iSelectRange: 400,
    iSRangeParam: 60,
    sectorAtHullCenter: true,
    iChargeEffectId: 689611,
    iSkillEffectId: 689612,
    iSkillEffectId2: null,
    iBulletEffectId: null,
    szIconPath1: "icon_plant_base.png",
    exhibitIds: [689611, 689612],
    resources: {...(catalog.skills[361601].resources || {}), szIconPath1: icons.base.plant},
  };
  if (catalog.modePresentation?.skillText) {
    catalog.modePresentation.skillText[PLANT] ??= {
      skillId: PLANT, level: 1, name: "Cắm Thương", mpCost: 0, cooldownMs: 0,
    };
  }

  // R hit 2 ring (361411).
  const ringFx = makeSkinFx(RING_SPEC);
  catalog.exhibits[689411] = {
    nBulletId: 689411,
    iIsSkill: 1,
    iIsKeepFireEffect: 1,
    iIsNeedDirection: null,
    szFireEffectSwf: ringFx.base.logical,
    bbSkinFx: ringFx,
    lifecycle: {layer: "above-actors", keepFireEffect: true, keepExplodeEffect: false, needDirection: false, rotateBlow: false},
    resources: {szFireEffectSwf: ringFx.base},
  };
  catalog.skills[R_HIT2] = {
    ...catalog.skills[361401],
    nId: R_HIT2,
    iCoolTime: 0,
    iChargeEffectId: null,
    iSkillEffectId: 689411,
    iSkillEffectId2: null,
    exhibitIds: [689411],
  };

  // Phase 4 (Thiên Nhãn): 1.5x eye projectile sprite per look.
  for (const [exId, look] of [[68041, "base"], [68141, "gold"], [68241, "red"]]) {
    const exhibit = catalog.exhibits[exId];
    if (!exhibit) continue;
    // Frames are spelled out: the game only slices bullet images whose URL ends in ".png", not "?v=".
    const eye = sheet(...EYE_SPEC, look);
    catalog.exhibits[exId] = {
      ...exhibit,
      nBulletImageFrame: 8,
      nBulletLoopType: 1,
      nBulletRefreshFrame: 1,
      iBulletOffsetY: null,
      szBulletImage: eye.logical.split("/").at(-1),
      resources: {...exhibit.resources, szBulletImage: eye},
    };
  }

  // Mark buff (7 s) and caster helper buffs (7 s).
  if (catalog.buffs) {
    for (const [buffId, look] of [[361403, "base"], [495403, "gold"], [496403, "red"]]) {
      const existing = catalog.buffs[buffId];
      if (!existing) continue;
      const markFx = sheet(...MARK_SPEC, look, -64);
      catalog.buffs[buffId] = {
        ...existing,
        iPersistTime: 7000,
        hudVisible: true,
        hudHideExistTime: false,
        iBuffLayer: null,
        nFollowType: 0,
        szBuffName: "Dấu Trảm Tiên",
        szBuffDesc: MARK_DESC,
        szBuffIcon: "icon_mark_" + look + ".png",
        szBuffSwf: "mark_" + look + ".png",
        resources: {szBuffIcon: icons[look].mark, szBuffSwf: markFx},
      };
    }
    // Bá Vương: control resistance after an ultimate hit, one id for every skin.
    catalog.buffs[OVERLORD] = {
      nBuffId: OVERLORD, iAspect: 1, iBuffLayer: null, iUseNum: -1, nEffectType: 0, nBuffShowType: null, isShow: 1,
      iStackCount: 1, iPersistTime: 3000, hudVisible: true, hudHideExistTime: false, hudStackCountVisible: false,
      canonicalNativeBuffIds: [OVERLORD],
      szBuffName: "Bá Vương",
      szBuffDesc: "Mọi khống chế ngắn đi 25% và mỗi đòn khống chế có 30% bị miễn nhiễm. Chém trúng địch bằng chiêu cuối để làm mới 3 giây.",
      szBuffIcon: "icon_bavuong_base.png",
      szBuffSwf: null,
      bbSkinIcons: {10672: icons.gold.overlord, 10673: icons.red.overlord},
      resources: {szBuffIcon: icons.base.overlord},
    };
    for (const buffId of [361404, 495404, 496404, 361405, 495405, 496405]) {
      if (catalog.buffs[buffId]) {
        catalog.buffs[buffId] = {...catalog.buffs[buffId], iPersistTime: 7000};
      }
    }
  }

  // Register all 27 assets globally, but preload only each skin's own 9 PNGs in its manifest.
  for (const asset of artOf("duongtien")) catalog.assets[asset.logical] = asset;
  const tankManifests = catalog.dependencyManifests?.tanks?.[TANK];
  if (tankManifests) {
    for (const [ext, look] of Object.entries(LOOKS_BY_SKIN)) {
      const manifest = tankManifests.baseByExternal?.[ext] ?? tankManifests.skins?.[ext];
      if (!manifest) continue;
      for (const prefix of LOOK_PREFIXES) {
        addToManifest(catalog, manifest, sprite(prefix + "_" + look));
      }
      if (plantSound && !manifest.logicalResources.includes(PLANT_SOUND)) {
        manifest.logicalResources.push(PLANT_SOUND);
        manifest.assetUrls?.push(plantSound.url);
        manifest.audioUrls?.push(plantSound.url);
      }
    }
  }

  const runtime = (catalog.dependencyManifests ??= {}).runtime ??= {};
  const setRuntime = (kind, id, assets) => {
    (runtime[kind] ??= {})[id] = {logicalResources: assets.map(a => a.logical), missing: []};
  };
  setRuntime("skill", PLANT, [icons.base.plant, icons.gold.plant, icons.red.plant]);
  setRuntime("skill", R_HIT2, []);
  setRuntime("buff", OVERLORD, [icons.base.overlord, icons.gold.overlord, icons.red.overlord]);
  for (const [skillId, look] of [[361701, "base"], [495701, "gold"], [496701, "red"]]) {
    setRuntime("skill", skillId, [sprite("eye_" + look)]);
  }
  for (const [buffId, look] of [[361403, "base"], [495403, "gold"], [496403, "red"]]) {
    setRuntime("buff", buffId, [icons[look].mark, sprite("mark_" + look)]);
  }
  return catalog;
}

export function installDuongTienUI(ui) {
  if (ui?.hud?.skills) {
    ui.hud.skills[PLANT] = {
      nId: PLANT,
      szIconPath1: "icon_plant_base.png",
      logical: icons.base.plant.logical,
      asset: icons.base.plant,
    };
    ui.hud.erlangPlantIcons = {
      base: icons.base.plant,
      gold: icons.gold.plant,
      red: icons.red.plant,
    };
  }
  for (const look of LOOKS) {
    ui?.resources?.set?.(icons[look].plant.logical, icons[look].plant);
    ui?.resources?.set?.(icons[look].mark.logical, icons[look].mark);
    ui?.resources?.set?.(icons[look].overlord.logical, icons[look].overlord);
  }
  if (ui?.garage?.skills) {
    ui.garage.skills[PLANT + ":1"] ??= {
      skillId: PLANT,
      level: 1,
      name: "Cắm Thương",
      icon: icons.base.plant.logical,
      cooldownMs: 0,
      mpCost: 0,
    };
  }
  if (ui?.modes?.skillText) {
    ui.modes.skillText[PLANT] ??= {
      skillId: PLANT,
      level: 1,
      name: "Cắm Thương",
      mpCost: 0,
      cooldownMs: 0,
    };
  }
  return ui;
}
