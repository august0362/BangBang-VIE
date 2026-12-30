// Zoro (tank 10000077): Kiem Y, 3-tier Space sword waves, Sat Kiem / Dai Tram Thien, E dash, frontal R guard.
// Art: art_src/zoro, packed by tools/art.py. Rules live in zoro.py.
import {art, artOf} from "./art.js?v=1";
export const TANK = 10000077;
export const E1_SKILLS = new Set([351201, 467201, 468201]);
export const SPACE_SKILLS = new Set([351301, 467301, 468301]);
export const TAM_KIEM_SKILL = 351321;
// Space button while the next slash is a maximum one. The slash itself is still a SPACE_SKILLS bullet.
export const SPACE_MAX_SKILL = 351322;
export const SPACE_MAX_BASE_SIZE = 1.6;
export const R_SKILLS = new Set([351401, 467401, 468401]);
export const KIEM_Y_BUFF = 351431;
export const SAT_KIEM_BUFF = 351432;
export const TAM_KIEM_BUFF = 351433;
export const KNOCKUP_BUFF = 351312;

export const SAT_KIEM_DESC = "Mỗi tầng giúp đòn đánh trực tiếp gây thêm sát thương chuẩn bằng 3% máu tối đa của địch, tối đa 15% ở 5 tầng. Mỗi tầng còn tăng 2% hút máu, 10% chí mạng đòn thường và 5% tốc chạy. Giữ 15 giây, chết mất hết.";
export const DAI_TRAM_READY_DESC = "Đủ 5 tầng Sát Kiếm. Space hóa thành Đại Trảm Thiên, gây sát thương vật lý gốc bằng 800% công, gấp đôi nhát Space tối đa. Hất tung 1 giây, sau đó làm chậm 75% trong 1 giây.";

export const SPACE_BASE_RANGE = 480;
export const SPACE_RECHARGE_MS = 6500;
export const SPACE_RANGE_PER_SIZE = 300;
export const TAM_KIEM_RANGE = 960;
export const KIEM_Y_MAX = 20;

// Single table of frame geometry, playback rate, scale and anchor for every Zoro sprite.
// Replacing any PNG only requires editing its entry here and running tools/art.py.
export const ART = Object.freeze({
  wave: Object.freeze({cols: 6, count: 6, w: 348, h: 414, fps: 24, scale: 1 / 1.6, anchor: Object.freeze([174, 207])}),
  // Space's six frames with a denser wake. Anchor the crest to the moving hit front.
  dai_tram: Object.freeze({cols: 6, count: 6, w: 400, h: 464, fps: 24, scale: 1, anchor: Object.freeze([200, 128])}),
  impact: Object.freeze({cols: 4, count: 16, w: 241, h: 302, fps: 30, scale: 1, anchor: Object.freeze([121, 169])}),
  // Conqueror's Haki aura around a tank that holds Dai Tram Thien, see build_haki_aura.py.
  ready: Object.freeze({cols: 8, count: 24, w: 320, h: 320, fps: 14, scale: 1, anchor: Object.freeze([160, 160])}),
  icon_kiemy: Object.freeze({cols: 1, count: 1, w: 64, h: 64, fps: 1, scale: 1, anchor: Object.freeze([32, 32])}),
  icon_satkiem: Object.freeze({cols: 1, count: 1, w: 64, h: 64, fps: 1, scale: 1, anchor: Object.freeze([32, 32])}),
  icon_tamkiem: Object.freeze({cols: 1, count: 1, w: 128, h: 128, fps: 1, scale: 1, anchor: Object.freeze([64, 64])}),
  icon_space: Object.freeze({cols: 1, count: 1, w: 128, h: 128, fps: 1, scale: 1, anchor: Object.freeze([64, 64])}),
  icon_spacemax: Object.freeze({cols: 1, count: 1, w: 128, h: 128, fps: 1, scale: 1, anchor: Object.freeze([64, 64])}),
});

const LOOKS = ["base", "ghost", "hawk"];
const LOOKS_BY_SKIN = {593: "base", 594: "base", 595: "base", 10641: "ghost", 10642: "hawk"};
const LOOK_PREFIXES = Object.keys(ART);
const sound = name => art("zoro/" + name);
const sprite = name => art("zoro/" + name + ".png");

function sheet(name, look) {
  const spec = ART[name];
  const asset = sprite(name + "_" + look);
  const frames = Array.from({length: spec.count}, (_, i) => ({
    sourceFrame: i + 1,
    w: spec.w,
    h: spec.h,
    sx: (i % spec.cols) * spec.w,
    sy: Math.floor(i / spec.cols) * spec.h,
    drawWidth: spec.w * spec.scale,
    drawHeight: spec.h * (spec.scaleY ?? spec.scale),
    offsetX: -spec.anchor[0] * spec.scale,
    offsetY: -spec.anchor[1] * (spec.scaleY ?? spec.scale),
  }));
  return {...asset, derived: {asset, frames, timing: {nominalTickMs: 1000 / spec.fps, ticksPerFrame: 1}}};
}

function makeSkinFx(name) {
  return Object.fromEntries(LOOKS.map(look => [look, sheet(name, look)]));
}

const iconCache = {};
function iconsFor(look) {
  if (!iconCache[look]) {
    iconCache[look] = Object.freeze({
      kiemy: sprite("icon_kiemy_" + look),
      satkiem: sprite("icon_satkiem_" + look),
      tamkiem: sprite("icon_tamkiem_" + look),
      space: sprite("icon_space_" + look),
      spacemax: sprite("icon_spacemax_" + look),
    });
  }
  return iconCache[look];
}

const readyCache = {};
function readySheetFor(look) {
  return readyCache[look] ??= sheet("ready", look);
}

export function zoroSkin(actor) {
  return Number(actor?.tankId) === 10000055 ? actor.bbCopySkins?.[TANK] : actor?.externalId;
}

export function zoroLook(actor) {
  return LOOKS_BY_SKIN[Number(zoroSkin(actor))] ?? "base";
}

export function zoroKiemY(actor, now = null) {
  if (!actor?.buffs) return 0;
  for (const buff of Object.values(actor.buffs)) {
    if (Number(buff?.templateId) !== KIEM_Y_BUFF) continue;
    if (now != null && Number.isFinite(now) && buff.expiresAt != null && buff.expiresAt <= now) continue;
    return Math.max(0, Math.min(KIEM_Y_MAX, Math.trunc(Number(buff.stackCount) || 0)));
  }
  return 0;
}

// Space wave scale uses the server's original (unclipped) flight length so waves at the map edge keep exact size.
export function zoroProjectileScale(bullet) {
  const id = Number(bullet?.templateId);
  const dist = Math.hypot((bullet?.destX ?? 0) - (bullet?.startX ?? 0), (bullet?.destY ?? 0) - (bullet?.startY ?? 0));
  if (SPACE_SKILLS.has(id)) {
    if (!(dist > SPACE_BASE_RANGE)) return 1;
    return Math.min(2, 1 + (dist - SPACE_BASE_RANGE) / SPACE_RANGE_PER_SIZE);
  }
  return 1;
}

export function zoroBulletFx(exhibit, caster) {
  return exhibit?.bbSkinBullet?.[zoroLook(caster)] ?? exhibit?.resources?.szBulletImage;
}

export function zoroFireFx(exhibit, caster) {
  return exhibit?.bbSkinFx?.[zoroLook(caster)] ?? exhibit?.resources?.szFireEffectSwf;
}

export function zoroBladeLayer(shot) {
  return Number(shot?.templateId) === TAM_KIEM_SKILL ? "above-actors" : null;
}

const bladeCache = {};
export function drawZoroBlade(view, state, shot, pos, now) {
  if (Number(shot?.templateId) !== TAM_KIEM_SKILL) return false;
  const dx = shot.destX - shot.startX, dy = shot.destY - shot.startY;
  const length = Math.hypot(dx, dy);
  const radius = Math.min(length, Math.hypot(pos.x - shot.startX, pos.y - shot.startY));
  if (!(radius > 0)) return true;
  const look = zoroLook(state?.actors?.[String(shot.objectId)]);
  const {asset, frames} = (bladeCache[look] ??= sheet("dai_tram", look)).derived;
  const done = radius / length;
  // Loop the Space animation on its native clock, independently of projectile speed.
  const elapsed = Math.max(0, now - shot.startedAt) || 0;
  const frame = frames[Math.floor(elapsed * ART.dai_tram.fps / 1000) % frames.length];
  // The source faces up. Grow both axes equally to preserve the Space curvature.
  const scale = radius / 300;
  const alpha = Math.min(1, (1 - done) * 18);
  view.drawFrame(asset, frame, pos.x, pos.y, Math.atan2(dy, dx) + Math.PI / 2, alpha, {a: scale, d: scale, preserveMatrix: true});
  return true;
}

// Other tanks (Dương Tiễn) use bbSkinFx too: only answer for our own exhibits, or their skins lose their colour.
const OWN_EXHIBITS = new Set([579321, 579322]);

export function zoroSkillFx(exhibit, packet, caster) {
  if (!OWN_EXHIBITS.has(Number(exhibit?.nBulletId))) return null;
  const look = zoroLook(caster);
  if (Number(packet?.targetId) > 0 && exhibit?.bbSkinHitFx) {
    return exhibit.bbSkinHitFx[look] ?? exhibit.bbSkinHitFx.base;
  }
  if (exhibit?.bbSkinFx) {
    return exhibit.bbSkinFx[look] ?? exhibit.bbSkinFx.base;
  }
  return null;
}

const READY_FADE_MS = 350;

export function zoroReadyFrame(elapsed) {
  const t = Math.max(0, Number(elapsed) || 0);
  return {index: Math.floor((t * ART.ready.fps) / 1000) % ART.ready.count, alpha: Math.min(1, t / READY_FADE_MS)};
}

export function drawZoroReady(view, actor, buff, pos, now, opacity = 1) {
  if (!actor || actor.dead || actor.removed) return false;
  const {index, alpha} = zoroReadyFrame(now - (buff?.receivedAt ?? now));
  const seq = readySheetFor(zoroLook(actor)).derived;  // drawSequence takes {asset, frames}, not the catalog entry.
  return view.drawSequence(seq, index, pos.x, pos.y, 0, opacity * alpha);  // The aura rises: it never turns with the tank.
}

export function zoroSkillIcon(hud, actor, skillId) {
  const id = Number(skillId);
  const look = zoroLook(actor);
  if (id === TAM_KIEM_SKILL) return hud?.zoroIcons?.[look]?.tamkiem ?? null;
  if (id === SPACE_MAX_SKILL) return hud?.zoroIcons?.[look]?.spacemax ?? null;
  if (SPACE_SKILLS.has(id) && Number(actor?.tankId) === TANK) return hud?.zoroIcons?.[look]?.space ?? null;
  return null;
}

export function zoroSkillRange(state, actor, skill, now = null) {
  if (!skill || !actor) return skill;
  const id = Number(skill.nId);
  const k = zoroKiemY(actor, now);
  if (SPACE_SKILLS.has(id)) {
    const range = Math.round(SPACE_BASE_RANGE + SPACE_RANGE_PER_SIZE * (k / KIEM_Y_MAX));
    return {...skill, iRange: range, iSelectRange: range};
  }
  if (id === SPACE_MAX_SKILL) {
    const size = SPACE_MAX_BASE_SIZE + (2 - SPACE_MAX_BASE_SIZE) * (k / KIEM_Y_MAX);
    const range = Math.round(SPACE_BASE_RANGE + SPACE_RANGE_PER_SIZE * (size - 1));
    return {...skill, iRange: range, iSelectRange: range};
  }
  return skill;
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

export function installZoroBattle(catalog) {
  if (!catalog?.skills?.[351301] || !catalog?.exhibits) return catalog;
  catalog.assets ??= {};

  const waveFx = makeSkinFx("wave");
  const bladeFx = makeSkinFx("dai_tram");
  const launchFx = {};
  const impactFx = makeSkinFx("impact");
  const baseIcons = iconsFor("base");
  const ghostIcons = iconsFor("ghost");
  const hawkIcons = iconsFor("hawk");
  const hitSound = sound("tamkiem_hit.mp3");

  // Space wave projectile sprites (3 skins).
  for (const [exId, look] of [[57031, "base"], [57131, "ghost"], [57231, "hawk"]]) {
    const exhibit = catalog.exhibits[exId];
    if (!exhibit) continue;
    launchFx[look] = exhibit.resources?.szFireEffectSwf;
    const wave = waveFx[look];
    catalog.exhibits[exId] = {
      ...exhibit,
      nBulletImageFrame: ART.wave.count,
      nBulletLoopType: 1,
      nBulletRefreshFrame: 1,
      iBulletOffsetY: null,
      szBulletImage: wave.logical.split("/").at(-1),
      bbSkinBullet: waveFx,
      resources: {...exhibit.resources, szBulletImage: wave},
    };
  }

  // Stored slashes can fire back-to-back while the next charge refills.
  for (const skillId of SPACE_SKILLS) {
    if (catalog.skills[skillId]) {
      catalog.skills[skillId] = {
        ...catalog.skills[skillId],
        iCoolTime: SPACE_RECHARGE_MS,
        iStackCoolTime: 0,
      };
    }
  }

  // Dai Tram Thien exhibits (579321 Space swing + expanding arc, 579322 impact only).
  catalog.exhibits[579321] = {
    nBulletId: 579321,
    iIsSkill: 1,
    iIsKeepFireEffect: 1,
    iIsNeedDirection: null,
    szFireEffectSwf: catalog.exhibits[57031]?.szFireEffectSwf,
    bbSkinFx: launchFx,
    nBulletImageFrame: ART.dai_tram.count,
    nBulletLoopType: 1,
    nBulletRefreshFrame: 1,
    szBulletImage: bladeFx.base.logical.split("/").at(-1),
    bbSkinBullet: bladeFx,
    lifecycle: {layer: "above-actors", keepFireEffect: true, keepExplodeEffect: false, needDirection: false, rotateBlow: false},
    resources: {szBulletImage: bladeFx.base, szFireEffectSwf: launchFx.base},
  };
  catalog.exhibits[579322] = {
    nBulletId: 579322,
    iIsSkill: 1,
    iIsKeepFireEffect: 1,
    iIsNeedDirection: 1,
    bbSkinHitFx: impactFx,
    bbHitSound: hitSound,
    lifecycle: {layer: "above-actors", keepFireEffect: true, keepExplodeEffect: false, needDirection: true, rotateBlow: false},
    resources: {},
  };

  catalog.skills[TAM_KIEM_SKILL] = {
    ...catalog.skills[351301],
    nId: TAM_KIEM_SKILL,
    szName: "Đại Trảm Thiên",
    fCondition: 2,
    iCoolTime: 0,
    iStackCoolTime: 0,
    iStackCount: -1,
    iMpCost: null,
    iReadyTime: null,
    iSType: 1,
    iSRangeType: 2,
    iSRangeParam: 60,
    sectorAtHullCenter: true,
    iRange: TAM_KIEM_RANGE,
    iSelectRange: TAM_KIEM_RANGE,
    iFlyRange: TAM_KIEM_RANGE,
    iLifeTime: 1200,
    iChargeEffectId: null,
    iBulletEffectId: 579321,
    iSkillEffectId: 579322,
    iSkillEffectId2: null,
    szIconPath1: "icon_tamkiem_base.png",
    exhibitIds: [579321, 579322],
    resources: {...(catalog.skills[351301].resources || {}), szIconPath1: baseIcons.tamkiem},
  };
  catalog.skills[SPACE_MAX_SKILL] = {
    ...catalog.skills[351301],
    nId: SPACE_MAX_SKILL,
    szIconPath1: "icon_spacemax_base.png",
    resources: {...(catalog.skills[351301].resources || {}), szIconPath1: baseIcons.spacemax},
  };
  if (catalog.modePresentation?.skillText) {
    const slash = catalog.modePresentation.skillText[351301];
    if (slash) catalog.modePresentation.skillText[SPACE_MAX_SKILL] ??= {...slash, skillId: SPACE_MAX_SKILL};
    catalog.modePresentation.skillText[TAM_KIEM_SKILL] ??= {
      skillId: TAM_KIEM_SKILL, level: 1, name: "Đại Trảm Thiên", mpCost: 0, cooldownMs: 0,
    };
  }

  // New buff rows: Kiem Y (351431), Sat Kiem (351432), Dai Tram Thien ready (351433), Knockup (351312).
  if (catalog.buffs) {
    catalog.buffs[KIEM_Y_BUFF] = {
      nBuffId: KIEM_Y_BUFF, iAspect: 1, iBuffLayer: null, iUseNum: -1, nEffectType: 201, nTypeParam: 11,
      iValType: 2, fEffectValA: 0.005, iStackAdd: 0.005, nBuffShowType: null, isShow: 1,
      iStackCount: 20, iPersistTime: 12000, hudVisible: true, hudHideExistTime: false, hudStackCountVisible: true,
      canonicalNativeBuffIds: [KIEM_Y_BUFF],
      szBuffName: "Kiếm Ý",
      szBuffDesc: "Mỗi tầng +0,5% tốc chạy và +0,5% hồi phục (hồi máu và hút máu). Giữ 12 giây, hết giờ rụng 1 tầng mỗi giây.",
      szBuffIcon: "icon_kiemy_base.png",
      szBuffSwf: null,
      bbSkinIcons: {10641: ghostIcons.kiemy, 10642: hawkIcons.kiemy},
      resources: {szBuffIcon: baseIcons.kiemy},
    };
    catalog.buffs[SAT_KIEM_BUFF] = {
      nBuffId: SAT_KIEM_BUFF, iAspect: 1, iBuffLayer: null, iUseNum: -1, nEffectType: 201, nTypeParam: 11,
      iValType: 2, fEffectValA: 0.05, iStackAdd: 0.05, nBuffShowType: null, isShow: 1,
      iStackCount: 5, iPersistTime: 15000, hudVisible: true, hudHideExistTime: false, hudStackCountVisible: true,
      canonicalNativeBuffIds: [SAT_KIEM_BUFF],
      szBuffName: "Sát Kiếm",
      szBuffDesc: SAT_KIEM_DESC,
      szBuffIcon: "icon_satkiem_base.png",
      szBuffSwf: null,
      bbSkinIcons: {10641: ghostIcons.satkiem, 10642: hawkIcons.satkiem},
      resources: {szBuffIcon: baseIcons.satkiem},
    };
    catalog.buffs[TAM_KIEM_BUFF] = {
      nBuffId: TAM_KIEM_BUFF, iAspect: 1, iBuffLayer: 1, iUseNum: -1, nEffectType: 0, nFollowType: 1,
      nBuffShowType: null, isShow: 1,
      iStackCount: 1, iPersistTime: 15000, hudVisible: true, hudHideExistTime: false, hudStackCountVisible: false,
      canonicalNativeBuffIds: [TAM_KIEM_BUFF],
      szBuffName: "Đại Trảm Thiên",
      szBuffDesc: DAI_TRAM_READY_DESC,
      szBuffIcon: "icon_tamkiem_base.png",
      szBuffSwf: null,
      bbSkinIcons: {10641: ghostIcons.tamkiem, 10642: hawkIcons.tamkiem},
      resources: {szBuffIcon: baseIcons.tamkiem},
    };
    for (const id of [351303, 467303, 468303]) {
      if (!catalog.buffs[id]) continue;
      Object.assign(catalog.buffs[id], {
        iPersistTime: 1000, fEffectValA: -0.75, fTimeEffectValA: null, iCoolTime: 0,
        szBuffName: "Kiếm khí", szBuffDesc: "Giảm 75% tốc chạy trong 1 giây.",
      });
    }
    const baseKnockup = catalog.buffs[339315] || {};
    catalog.buffs[KNOCKUP_BUFF] = {
      ...baseKnockup,
      nBuffId: KNOCKUP_BUFF,
      iAspect: -1,
      iPersistTime: 1000,
      iStackCount: 1,
      nEffectType: 30,
      nLogicType: 18,
      nBuffShowType: 1,
      hudVisible: true,
      hudHideExistTime: false,
      hudStackCountVisible: false,
      canonicalNativeBuffIds: [KNOCKUP_BUFF],
      szBuffName: "Đại Trảm Thiên Hất Tung",
      szBuffDesc: "Bị hất tung 1 giây, sau đó bị làm chậm 75% trong 1 giây.",
    };
  }

  // Register every PNG globally, preload only each skin's own ones in its manifest.
  for (const asset of artOf("zoro")) catalog.assets[asset.logical] = asset;
  catalog.assets[hitSound.logical] = hitSound;
  const tankManifests = catalog.dependencyManifests?.tanks?.[TANK];
  if (tankManifests) {
    for (const [ext, look] of Object.entries(LOOKS_BY_SKIN)) {
      const manifest = tankManifests.baseByExternal?.[ext] ?? tankManifests.skins?.[ext];
      if (!manifest) continue;
      for (const prefix of LOOK_PREFIXES) {
        addToManifest(catalog, manifest, sprite(prefix + "_" + look));
      }
      if (!manifest.logicalResources.includes(hitSound.logical)) {
        manifest.logicalResources.push(hitSound.logical);
        manifest.assetUrls?.push(hitSound.url);
        manifest.audioUrls?.push(hitSound.url);
      }
    }
  }

  const runtime = (catalog.dependencyManifests ??= {}).runtime ??= {};
  const setRuntime = (kind, id, assets) => {
    (runtime[kind] ??= {})[id] = {logicalResources: assets.map(a => a.logical), missing: []};
  };
  setRuntime("skill", SPACE_MAX_SKILL, LOOKS.map(l => iconsFor(l).spacemax));
  setRuntime("skill", TAM_KIEM_SKILL, LOOKS.map(l => iconsFor(l).tamkiem));
  setRuntime("buff", KIEM_Y_BUFF, LOOKS.map(l => iconsFor(l).kiemy));
  setRuntime("buff", SAT_KIEM_BUFF, LOOKS.map(l => iconsFor(l).satkiem));
  setRuntime("buff", TAM_KIEM_BUFF, [
    ...LOOKS.map(l => iconsFor(l).tamkiem),
    ...LOOKS.map(l => sprite("ready_" + l)),
  ]);
  setRuntime("buff", KNOCKUP_BUFF, []);
  return catalog;
}

export function installZoroUI(ui) {
  const baseIcons = iconsFor("base");
  if (ui?.hud?.skills) {
    ui.hud.skills[TAM_KIEM_SKILL] = {
      nId: TAM_KIEM_SKILL,
      szIconPath1: "icon_tamkiem_base.png",
      logical: baseIcons.tamkiem.logical,
      asset: baseIcons.tamkiem,
    };
    ui.hud.skills[SPACE_MAX_SKILL] = {
      nId: SPACE_MAX_SKILL,
      szIconPath1: "icon_spacemax_base.png",
      logical: baseIcons.spacemax.logical,
      asset: baseIcons.spacemax,
    };
    ui.hud.zoroIcons = Object.fromEntries(LOOKS.map(look => [look, iconsFor(look)]));
  }
  for (const look of LOOKS) {
    const ic = iconsFor(look);
    ui?.resources?.set?.(ic.kiemy.logical, ic.kiemy);
    ui?.resources?.set?.(ic.satkiem.logical, ic.satkiem);
    ui?.resources?.set?.(ic.tamkiem.logical, ic.tamkiem);
    ui?.resources?.set?.(ic.space.logical, ic.space);
    ui?.resources?.set?.(ic.spacemax.logical, ic.spacemax);
  }
  if (ui?.garage?.skills) {
    ui.garage.skills[TAM_KIEM_SKILL + ":1"] ??= {
      skillId: TAM_KIEM_SKILL, level: 1, name: "Đại Trảm Thiên",
      icon: baseIcons.tamkiem.logical, cooldownMs: 0, mpCost: 0,
    };
  }
  if (ui?.modes?.skillText) {
    ui.modes.skillText[TAM_KIEM_SKILL] ??= {
      skillId: TAM_KIEM_SKILL, level: 1, name: "Đại Trảm Thiên", mpCost: 0, cooldownMs: 0,
    };
  }
  return ui;
}
