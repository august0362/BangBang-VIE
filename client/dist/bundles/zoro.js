// Zoro (tank 10000077): Kiem Y, 3-tier Space sword waves, Sat Kiem / Tam Kiem, E1+E2, frontal R guard.
// Art: art_src/zoro, packed by tools/art.py. Rules live in zoro.py.
import {art, artOf} from "./art.js?v=1";
export const TANK = 10000077;
export const E1_SKILLS = new Set([351201, 467201, 468201]);
export const E2_SKILL = 351211;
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

export const SPACE_BASE_RANGE = 480;
export const SPACE_RANGE_PER_SIZE = 300;
export const E2_BASE_RANGE = 450;
export const E2_KIEM_Y_STEP = 0.025;
export const E2_SCALE = 0.65;
export const TAM_KIEM_RANGE = 650;
export const KIEM_Y_MAX = 20;

// Single table of frame geometry, playback rate, scale and anchor for every Zoro sprite.
// Replacing any PNG only requires editing its entry here and running tools/art.py.
export const ART = Object.freeze({
  wave: Object.freeze({cols: 6, count: 6, w: 348, h: 414, fps: 24, scale: 1 / 1.6, anchor: Object.freeze([174, 207])}),
  // Upright half-moon blades (Tam Kiem: left, middle, right; E2: middle). They fly to the right in the sheet
  // and are projected on the flight direction by drawZoroBlade.
  blade_l: Object.freeze({cols: 8, count: 29, w: 169, h: 230, fps: 60, scale: 1, anchor: Object.freeze([120, 99])}),
  blade_m: Object.freeze({cols: 8, count: 29, w: 213, h: 203, fps: 60, scale: 1, anchor: Object.freeze([165, 98])}),
  blade_r: Object.freeze({cols: 8, count: 29, w: 220, h: 187, fps: 60, scale: 1, anchor: Object.freeze([172, 126])}),
  // Ground scar behind a blade: 932 pack px at 0.4 px each, stretched so that its tip ends at TAM_KIEM_RANGE.
  scar: Object.freeze({cols: 32, count: 64, w: 34, h: 379, fps: 60, scale: 1, scaleY: 650 / (813.058 * 0.4), anchor: Object.freeze([17, 370])}),
  launch: Object.freeze({cols: 6, count: 24, w: 186, h: 222, fps: 40, scale: 1, anchor: Object.freeze([93, 125])}),
  impact: Object.freeze({cols: 4, count: 16, w: 241, h: 302, fps: 30, scale: 1, anchor: Object.freeze([121, 169])}),
  // Conqueror's Haki aura around a tank that holds Tam Kiem, see build_haki_aura.py.
  ready: Object.freeze({cols: 8, count: 24, w: 320, h: 320, fps: 14, scale: 1, anchor: Object.freeze([160, 160])}),
  icon_kiemy: Object.freeze({cols: 1, count: 1, w: 64, h: 64, fps: 1, scale: 1, anchor: Object.freeze([32, 32])}),
  icon_satkiem: Object.freeze({cols: 1, count: 1, w: 64, h: 64, fps: 1, scale: 1, anchor: Object.freeze([32, 32])}),
  icon_tamkiem: Object.freeze({cols: 1, count: 1, w: 128, h: 128, fps: 1, scale: 1, anchor: Object.freeze([64, 64])}),
  icon_e2: Object.freeze({cols: 1, count: 1, w: 128, h: 128, fps: 1, scale: 1, anchor: Object.freeze([64, 64])}),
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

// The scar was animated for a blade that covers its range in 25/60 s. Ours are slower: repeat frames while the
// blade flies so that the scar always ends at its foot, then play the fade out at normal speed.
const SCAR_FLIGHT_S = 25 / 60;
const scarCache = new Map();
export function zoroScar(look, flightMs) {
  const flight = Math.max(1, Math.round((flightMs * ART.scar.fps) / 1000));
  const key = look + ":" + flight;
  if (!scarCache.has(key)) {
    const scar = sheet("scar", look);
    const frames = [];
    for (let tick = 0; ; tick++) {
      const s = tick < flight ? (tick / flight) * SCAR_FLIGHT_S : SCAR_FLIGHT_S + (tick - flight) / ART.scar.fps;
      const i = Math.max(0, Math.round(s * ART.scar.fps) - 1);
      if (i >= ART.scar.count) break;
      frames.push(scar.derived.frames[i]);
    }
    scarCache.set(key, {...scar, derived: {...scar.derived, frames}});
  }
  return scarCache.get(key);
}

const iconCache = {};
function iconsFor(look) {
  if (!iconCache[look]) {
    iconCache[look] = Object.freeze({
      kiemy: sprite("icon_kiemy_" + look),
      satkiem: sprite("icon_satkiem_" + look),
      tamkiem: sprite("icon_tamkiem_" + look),
      e2: sprite("icon_e2_" + look),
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
  if (id === E2_SKILL) {
    const ratio = dist > 0 ? Math.max(1, Math.min(1.5, dist / E2_BASE_RANGE)) : 1;
    return E2_SCALE * ratio;
  }
  return 1;
}

export function zoroBulletFx(exhibit, caster) {
  return exhibit?.bbSkinBullet?.[zoroLook(caster)] ?? exhibit?.resources?.szBulletImage;
}

const BLADE_SPEED = {[E2_SKILL]: 600, [TAM_KIEM_SKILL]: 500};
const flightLength = p => Math.hypot((p.destX ?? 0) - (p.startX ?? 0), (p.destY ?? 0) - (p.startY ?? 0));

export function zoroFireFx(exhibit, caster, packet) {
  const speed = BLADE_SPEED[Number(packet?.templateId)];
  if (speed && exhibit?.bbSkinFx) return zoroScar(zoroLook(caster), (flightLength(packet) * 1000) / speed);
  return exhibit?.bbSkinFx?.[zoroLook(caster)] ?? exhibit?.resources?.szFireEffectSwf;
}

// Blades stand above the tanks, their exhibit's scar stays on the ground.
export function zoroBladeLayer(shot) {
  return BLADE_SPEED[Number(shot?.templateId)] ? "above-actors" : null;
}

// Direction each blade sheet was drawn for (screen degrees, y down).
const BLADE_ANGLES = {blade_l: -49.25827408, blade_m: -29.25827408, blade_r: -9.25827408};
const bladeCache = {};

// Three slashes of one Tam Kiem leave together: the first is the left one, the last the right one.
function bladeName(state, shot) {
  if (Number(shot.templateId) !== TAM_KIEM_SKILL) return "blade_m";
  if (!shot.bbZoroBlade) {
    const volley = Object.values(state?.projectiles ?? {}).filter(p => Number(p.templateId) === TAM_KIEM_SKILL
      && p.objectId === shot.objectId && Math.abs(p.startedAt - shot.startedAt) < 60)
      .sort((a, b) => a.bulletId - b.bulletId);
    volley.forEach((p, i) => { p.bbZoroBlade = volley.length === 3 ? ["blade_l", "blade_m", "blade_r"][i] : "blade_m"; });
  }
  return shot.bbZoroBlade ?? "blade_m";
}

// The sheet's horizontal axis follows the flight direction, its vertical axis always points up the screen,
// so the slash stands on the ground whatever the direction.
export function zoroBladeMatrix(angle, reference, size) {
  const ref = (reference * Math.PI) / 180;
  const ux = Math.cos(angle), uy = Math.sin(angle);
  const along = (ux < 0 ? -1 : 1) * Math.max(0.14, Math.abs(ux));
  return {
    a: (along / Math.cos(ref)) * size,
    b: ((uy - Math.sin(ref)) / Math.cos(ref)) * size,
    c: 0,
    d: size,
    preserveMatrix: true,
  };
}

export function drawZoroBlade(view, state, shot, pos) {
  if (!BLADE_SPEED[Number(shot?.templateId)]) return false;
  const name = bladeName(state, shot);
  const look = zoroLook(state?.actors?.[String(shot.objectId)]);
  const key = name + "_" + look;
  const {asset, frames} = (bladeCache[key] ??= sheet(name, look)).derived;
  const length = flightLength(shot);
  const done = length > 0 ? Math.hypot(pos.x - shot.startX, pos.y - shot.startY) / length : 0;
  const frame = frames[Math.min(frames.length - 1, Math.floor(done * frames.length))];
  const angle = Math.atan2(shot.destY - shot.startY, shot.destX - shot.startX);
  view.drawFrame(asset, frame, pos.x, pos.y, 0, 1, zoroBladeMatrix(angle, BLADE_ANGLES[name], zoroProjectileScale(shot)));
  return true;
}

export function zoroFireScale(packet) {
  if (Number(packet?.templateId) === E2_SKILL) {
    const dist = Math.hypot((packet.destX ?? 0) - (packet.startX ?? 0), (packet.destY ?? 0) - (packet.startY ?? 0));
    const sy = dist > 0 ? dist / TAM_KIEM_RANGE : E2_SCALE;
    return {scaleX: E2_SCALE, scaleY: sy};
  }
  return {};
}

// Other tanks (Dương Tiễn) use bbSkinFx too: only answer for our own exhibits, or their skins lose their colour.
const OWN_EXHIBITS = new Set([579321, 579322, 579211, 579212]);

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

export function zoroSkillScale(packet, caster) {
  const id = Number(packet?.skillId);
  if (id === E2_SKILL) {
    if (Number(packet?.targetId) > 0) {
      return E2_SCALE * (1 + E2_KIEM_Y_STEP * zoroKiemY(caster));
    }
    const dist = Math.hypot((packet.x ?? 0) - (packet.startX ?? 0), (packet.y ?? 0) - (packet.startY ?? 0));
    const ratio = dist > 0 ? Math.max(1, Math.min(1.5, dist / E2_BASE_RANGE)) : 1;
    return E2_SCALE * ratio;
  }
  return 1;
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
  if (id === E2_SKILL) return hud?.zoroIcons?.[look]?.e2 ?? null;
  if (id === TAM_KIEM_SKILL) return hud?.zoroIcons?.[look]?.tamkiem ?? null;
  if (id === SPACE_MAX_SKILL) return hud?.zoroIcons?.[look]?.spacemax ?? null;
  if (SPACE_SKILLS.has(id) && Number(actor?.tankId) === TANK) return hud?.zoroIcons?.[look]?.space ?? null;
  return null;
}

export function zoroSkillRange(state, actor, skill, now = null) {
  if (!skill || !actor) return skill;
  const id = Number(skill.nId);
  const k = zoroKiemY(actor, now);
  if (id === E2_SKILL) {
    const range = Math.round(E2_BASE_RANGE * (1 + E2_KIEM_Y_STEP * k));
    return {...skill, iRange: range, iSelectRange: range};
  }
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
  const bladeFx = makeSkinFx("blade_m");
  const scarFx = makeSkinFx("scar");
  const launchFx = makeSkinFx("launch");
  const impactFx = makeSkinFx("impact");
  const baseIcons = iconsFor("base");
  const ghostIcons = iconsFor("ghost");
  const hawkIcons = iconsFor("hawk");
  const launchSound = sound("tamkiem_launch.wav");
  const hitSound = sound("tamkiem_hit.mp3");

  // Space wave projectile sprites (3 skins).
  for (const [exId, look] of [[57031, "base"], [57131, "ghost"], [57231, "hawk"]]) {
    const exhibit = catalog.exhibits[exId];
    if (!exhibit) continue;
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

  // Space base skills: 7 s recharge, 0.4 s gap between slashes.
  for (const skillId of SPACE_SKILLS) {
    if (catalog.skills[skillId]) {
      catalog.skills[skillId] = {
        ...catalog.skills[skillId],
        iCoolTime: 7000,
        iStackCoolTime: 400,
      };
    }
  }

  // Tam Kiem exhibits (579321 blade + ground scar, 579322 launch + impact).
  catalog.exhibits[579321] = {
    nBulletId: 579321,
    iIsSkill: 1,
    iIsKeepFireEffect: 1,
    iIsNeedDirection: 1,
    nBulletImageFrame: ART.blade_m.count,
    nBulletLoopType: 1,
    nBulletRefreshFrame: 1,
    szBulletImage: bladeFx.base.logical.split("/").at(-1),
    szFireEffectSwf: scarFx.base.logical,
    bbSkinBullet: bladeFx,
    bbSkinFx: scarFx,
    lifecycle: {layer: "below-actors", keepFireEffect: true, keepExplodeEffect: false, needDirection: true, rotateBlow: false},
    resources: {szBulletImage: bladeFx.base, szFireEffectSwf: scarFx.base, szFireSound: launchSound},
  };
  catalog.exhibits[579322] = {
    nBulletId: 579322,
    iIsSkill: 1,
    iIsKeepFireEffect: 1,
    iIsNeedDirection: 1,
    szFireEffectSwf: launchFx.base.logical,
    bbSkinFx: launchFx,
    bbSkinHitFx: impactFx,
    bbHitSound: hitSound,
    lifecycle: {layer: "above-actors", keepFireEffect: true, keepExplodeEffect: false, needDirection: true, rotateBlow: false},
    resources: {szFireEffectSwf: launchFx.base},
  };

  // E2 exhibits (579211 and 579212): the same, smaller.
  catalog.exhibits[579211] = {
    nBulletId: 579211,
    iIsSkill: 1,
    iIsKeepFireEffect: 1,
    iIsNeedDirection: 1,
    nBulletImageFrame: ART.blade_m.count,
    nBulletLoopType: 1,
    nBulletRefreshFrame: 1,
    szBulletImage: bladeFx.base.logical.split("/").at(-1),
    szFireEffectSwf: scarFx.base.logical,
    bbSkinBullet: bladeFx,
    bbSkinFx: scarFx,
    lifecycle: {layer: "below-actors", keepFireEffect: true, keepExplodeEffect: false, needDirection: true, rotateBlow: false},
    resources: {szBulletImage: bladeFx.base, szFireEffectSwf: scarFx.base, szFireSound: launchSound},
  };
  catalog.exhibits[579212] = {
    nBulletId: 579212,
    iIsSkill: 1,
    iIsKeepFireEffect: 1,
    iIsNeedDirection: 1,
    szFireEffectSwf: launchFx.base.logical,
    bbSkinFx: launchFx,
    bbSkinHitFx: impactFx,
    bbHitSound: hitSound,
    lifecycle: {layer: "above-actors", keepFireEffect: true, keepExplodeEffect: false, needDirection: true, rotateBlow: false},
    resources: {szFireEffectSwf: launchFx.base},
  };

  // New skill rows: E2 (351211) & Tam Kiem (351321).
  catalog.skills[E2_SKILL] = {
    ...catalog.skills[351301],
    nId: E2_SKILL,
    szName: "Quỷ Trảm Lần 2",
    fCondition: 2,
    iCoolTime: 0,
    iStackCoolTime: 0,
    iStackCount: -1,
    iMpCost: null,
    iReadyTime: null,
    iSType: 1,
    iSRangeType: 1,
    iRange: E2_BASE_RANGE,
    iSelectRange: E2_BASE_RANGE,
    iFlyRange: E2_BASE_RANGE,
    iLifeTime: 750,
    iChargeEffectId: null,
    iBulletEffectId: 579211,
    iSkillEffectId: 579212,
    iSkillEffectId2: null,
    szIconPath1: "icon_e2_base.png",
    exhibitIds: [579211, 579212],
    resources: {...(catalog.skills[351301].resources || {}), szIconPath1: baseIcons.e2},
  };
  catalog.skills[TAM_KIEM_SKILL] = {
    ...catalog.skills[351301],
    nId: TAM_KIEM_SKILL,
    szName: "Tam Kiếm",
    fCondition: 2,
    iCoolTime: 0,
    iStackCoolTime: 0,
    iStackCount: -1,
    iMpCost: null,
    iReadyTime: null,
    iSType: 1,
    iSRangeType: 2,
    iSRangeParam: 40,
    sectorAtHullCenter: true,
    iRange: TAM_KIEM_RANGE,
    iSelectRange: TAM_KIEM_RANGE,
    iFlyRange: TAM_KIEM_RANGE,
    iLifeTime: 1300,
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
    catalog.modePresentation.skillText[E2_SKILL] ??= {
      skillId: E2_SKILL, level: 1, name: "Quỷ Trảm Lần 2", mpCost: 0, cooldownMs: 0,
    };
    catalog.modePresentation.skillText[TAM_KIEM_SKILL] ??= {
      skillId: TAM_KIEM_SKILL, level: 1, name: "Tam Kiếm", mpCost: 0, cooldownMs: 0,
    };
  }

  // New buff rows: Kiem Y (351431), Sat Kiem (351432), Tam Kiem ready (351433), Knockup (351312).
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
      szBuffDesc: "Mỗi tầng +2% hút máu, +2% sát thương chuẩn trực tiếp, +10% chí mạng đòn thường và +5% tốc chạy. Đủ 5 tầng mở Tam Kiếm.",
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
      szBuffName: "Tam Kiếm",
      szBuffDesc: "Đã đủ 5 tầng Sát Kiếm. Space hóa thành Tam Kiếm, chém 3 kiếm khí hất tung 0,8 giây.",
      szBuffIcon: "icon_tamkiem_base.png",
      szBuffSwf: null,
      bbSkinIcons: {10641: ghostIcons.tamkiem, 10642: hawkIcons.tamkiem},
      resources: {szBuffIcon: baseIcons.tamkiem},
    };
    const baseKnockup = catalog.buffs[339315] || {};
    catalog.buffs[KNOCKUP_BUFF] = {
      ...baseKnockup,
      nBuffId: KNOCKUP_BUFF,
      iAspect: -1,
      iPersistTime: 800,
      iStackCount: 1,
      nEffectType: 30,
      nLogicType: 18,
      nBuffShowType: 1,
      hudVisible: true,
      hudHideExistTime: false,
      hudStackCountVisible: false,
      canonicalNativeBuffIds: [KNOCKUP_BUFF],
      szBuffName: "Tam Kiếm Hất Tung",
      szBuffDesc: "Bị hất tung 0,8 giây.",
    };
  }

  // Register every PNG globally, preload only each skin's own ones in its manifest.
  for (const asset of artOf("zoro")) catalog.assets[asset.logical] = asset;
  for (const clip of [launchSound, hitSound]) catalog.assets[clip.logical] = clip;
  const tankManifests = catalog.dependencyManifests?.tanks?.[TANK];
  if (tankManifests) {
    for (const [ext, look] of Object.entries(LOOKS_BY_SKIN)) {
      const manifest = tankManifests.baseByExternal?.[ext] ?? tankManifests.skins?.[ext];
      if (!manifest) continue;
      for (const prefix of LOOK_PREFIXES) {
        addToManifest(catalog, manifest, sprite(prefix + "_" + look));
      }
      for (const clip of [launchSound, hitSound]) {
        if (manifest.logicalResources.includes(clip.logical)) continue;
        manifest.logicalResources.push(clip.logical);
        manifest.assetUrls?.push(clip.url);
        manifest.audioUrls?.push(clip.url);
      }
    }
  }

  const runtime = (catalog.dependencyManifests ??= {}).runtime ??= {};
  const setRuntime = (kind, id, assets) => {
    (runtime[kind] ??= {})[id] = {logicalResources: assets.map(a => a.logical), missing: []};
  };
  setRuntime("skill", E2_SKILL, LOOKS.map(l => iconsFor(l).e2));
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
    ui.hud.skills[E2_SKILL] = {
      nId: E2_SKILL,
      szIconPath1: "icon_e2_base.png",
      logical: baseIcons.e2.logical,
      asset: baseIcons.e2,
    };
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
    ui?.resources?.set?.(ic.e2.logical, ic.e2);
    ui?.resources?.set?.(ic.space.logical, ic.space);
    ui?.resources?.set?.(ic.spacemax.logical, ic.spacemax);
  }
  if (ui?.garage?.skills) {
    ui.garage.skills[E2_SKILL + ":1"] ??= {
      skillId: E2_SKILL, level: 1, name: "Quỷ Trảm Lần 2",
      icon: baseIcons.e2.logical, cooldownMs: 0, mpCost: 0,
    };
    ui.garage.skills[TAM_KIEM_SKILL + ":1"] ??= {
      skillId: TAM_KIEM_SKILL, level: 1, name: "Tam Kiếm",
      icon: baseIcons.tamkiem.logical, cooldownMs: 0, mpCost: 0,
    };
  }
  if (ui?.modes?.skillText) {
    ui.modes.skillText[E2_SKILL] ??= {
      skillId: E2_SKILL, level: 1, name: "Quỷ Trảm Lần 2", mpCost: 0, cooldownMs: 0,
    };
    ui.modes.skillText[TAM_KIEM_SKILL] ??= {
      skillId: TAM_KIEM_SKILL, level: 1, name: "Tam Kiếm", mpCost: 0, cooldownMs: 0,
    };
  }
  return ui;
}
