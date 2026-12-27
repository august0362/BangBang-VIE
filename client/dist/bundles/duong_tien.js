// Dương Tiễn (tank 10000087): R two-hit ring, 7 s mark, 4-phase Space (whirl 360, plant spear, 1.5x straight eye).
// Art assets are validated & hashed by docs/tanks/duong_tien_r_ulti/hash_art.py. Rules live in erlang.py.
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

const files = {
  eye_base: [816, 213, 196257, "3204a382d3f0ff999149e4b937b7006d6e3f560bcd1c67b91cfa234ab524ab0d"],
  eye_gold: [816, 213, 192743, "3bb870bf25732b365c8996db8cbe6a586549360ec1b231bda4f6ee3b29d32eb0"],
  eye_red: [816, 213, 192190, "e64fcd0634cc6420444ec2a90d0a74246d6dab7285a57ea8f95f2ecc40a7ef41"],
  icon_bavuong_base: [64, 64, 10939, "09647c1d7f0062ce3ea8dca8f7ec61cc7d86cd449d813c9cccb5d7dd920d6490"],
  icon_bavuong_gold: [64, 64, 11011, "ef0151be4d40c5ba1f9e79c1246d62db1b12047b01906f22fec3d910c839c635"],
  icon_bavuong_red: [64, 64, 11220, "8f6ed5eac2f770eb6da4f9faaa5389ad8a06413180ada6f790dbf05dc6fcae36"],
  icon_mark_base: [64, 64, 10496, "439574b7266aeaed25e5e68fad4394451712473ec1a80198ff3c0c4335443135"],
  icon_mark_gold: [64, 64, 10477, "4579d00ee9ece7b947248791b1193312a5a1e303758ff9b66b946ad11cf872ef"],
  icon_mark_red: [64, 64, 10553, "23398832d261a30293d898cc36dc7fea501496b923cedb996f8d266daf8804d6"],
  icon_plant_base: [128, 128, 37714, "792b4bac124084d61e1f34d1459ff38e9119167a9234b6e359f893562a7f6047"],
  icon_plant_gold: [128, 128, 38418, "8cb93d918c1770086e02cf0bb3ce92fc0716afe51f1ac6b625d4feafc20eac4a"],
  icon_plant_red: [128, 128, 39635, "1eccdc81889dd342ebab46307c6e4c6e2779f1f85673d174e24c5cd335c4c6a4"],
  mark_base: [512, 64, 53194, "307acf719627a1087fe8a342342fbfc115bfa48bdc00abafb47360799f0e2cbb"],
  mark_gold: [512, 64, 47579, "35f52d0cd6f8264026e306e279afadf9a074b8acd441dfc571b33281b0bd522e"],
  mark_red: [512, 64, 54522, "f302b626d495d7d5256d4c0de3e247e09210b203ea9da0fcb6335a77ee2f0a13"],
  plant_base: [2400, 1560, 1955235, "4354200449b94a1876f6901eb35f0e520e20eb1abf8fe0f42aa12f31ba5ad8df"],
  plant_gold: [2400, 1560, 1941788, "dfa56b48f57482c54a3c2bd925368e7ab53be15defa99fcee72dacc375a7b196"],
  plant_red: [2400, 1560, 2038038, "0886e43ed33edc6e95de52431be2a74b820bd31883ac6fd96871e637812104be"],
  raise_base: [1400, 260, 82775, "0903652acaece798dad1ddaad3dc62c80d9303f935c107360142796e651d9ca3"],
  raise_gold: [1400, 260, 84524, "1cb25071133ce765bbcc1f23b43de358f38dfbad5e11de94fd6548b7988172d2"],
  raise_red: [1400, 260, 83249, "adc151555f6c1d07df73909908552c93210b66030e5b310b21a33625f244425a"],
  ring_base: [2400, 1800, 3898178, "bb4924e02363c510aa7fdabeeb3a1376500468c2326216014a5c345841e1ddb8"],
  ring_gold: [2400, 1800, 3251855, "1acaba493a3bd0077f5346e9ca4579b092940dfc293973f8ea7430cc245781bd"],
  ring_red: [2400, 1800, 3499146, "6ce9cee05a1e54a2b062676dc486976741ec6e237933f87a3a81caca9ca57453"],
  whirl_base: [1760, 1320, 1123678, "8edeb69645a70f014386716fcbd2be29c790070501977f2b15445216d0c93603"],
  whirl_gold: [1760, 1320, 1343190, "90a3886747e32fb06afee71eb1d6a80906995d78508bc20f567177d3d013418c"],
  whirl_red: [1760, 1320, 1326026, "122a11554f0ec5e2a46480340bac12f8066ad630b2e79cf79ec79819f734f6f9"],
};

const LOOKS = ["base", "gold", "red"];
const LOOKS_BY_SKIN = {691: "base", 692: "base", 693: "base", 10672: "gold", 10673: "red"};

function sprite(name) {
  const [width, height, bytes, sha256] = files[name];
  const logical = "duongtien/" + name + ".png";
  const url = new URL("../bb_icons/" + logical + "?v=" + sha256.slice(0, 12), import.meta.url).href;
  return {logical, url, width, height, bytes, sha256, exists: true, category: "original", status: "ready", mode: "RGBA"};
}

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
  for (const name of Object.keys(files)) {
    const asset = sprite(name);
    catalog.assets[asset.logical] = asset;
  }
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
