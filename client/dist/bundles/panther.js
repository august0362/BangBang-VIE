// Black Panther (tank 10000100): Vibranium armour. The suit's lines light up in purple with the stored energy.
// From half a suit on, E becomes the burst: a leap that lets everything go as one wave. Rules live in panther.py.
// The energy is purple, gold on the red and gold skin 816, and blue lightning on the SS skin 10698.
// Art: art_src/panther, drawn by docs/tanks/panther_armour/*.py, packed by tools/art.py.
import {art, artSheet} from "./art.js?v=1";

export const ARMOR_BUFF = 375431;
export const WAVE_SKILL = 375432;
export const GROUND_EXHIBIT = 375434;  // the woven floor under the wave
export const BURST_SKILL = 375433;
export const BURST_RANGE = 320;
export const SPACE_RANGE = 288;
export const WAVE_RADIUS = 220;        // of a full suit; the sheets are drawn at this size
export const HALF_RADIUS = 150;        // of half a suit
export const ARMOR_STEPS = 20;
export const REST_BUFF = 375435;       // no new energy for 5 seconds after a burst
export const FINALE_SKILL = 375436;    // the last cut of Space; its event carries the radius like the wave

export const ARMOR_DESC = "Giảm 20% sát thương vật lý và năng lượng, 15% sát thương chuẩn. Khống chế từ địch có 20% cơ hội bị vô hiệu. Nếu trúng, thời gian khống chế giảm 20%. Cứ mất 1,5% máu tối đa thì tích 1 tầng, tối đa 20 tầng. Từ 10 tầng: E đổi thành Bộc Phát Vibranium, càng nhiều tầng càng mạnh. Bị choáng liên tục 3 giây mà có từ 10 tầng: giáp tự nổ tại chỗ và giải khống chế.";
export const REST_DESC = "Giáp vừa bộc phát, 5 giây sau mới tích tầng tiếp. Giảm 20% sát thương vật lý và năng lượng, 15% sát thương chuẩn. Khống chế từ địch có 20% cơ hội bị vô hiệu. Nếu trúng, thời gian khống chế giảm 20%.";
export const PASSIVE_DESC = [
  "• Tăng #COLOR_00ff00_30%_END# tốc độ di chuyển, đi xuyên qua xe khác.",
  "• #COLOR_fff333_Giáp Vibranium_END#: giảm #COLOR_00ff00_20%_END# sát thương vật lý và năng lượng, #COLOR_00ff00_15%_END# sát thương chuẩn. Khống chế từ địch có #COLOR_00ff00_20%_END# cơ hội bị vô hiệu. Nếu trúng, thời gian khống chế giảm #COLOR_00ff00_20%_END#. Cứ mất #COLOR_00ff00_1,5%_END# máu tối đa thì tích 1 tầng, tối đa #COLOR_00ff00_20_END# tầng, tan dần sau #COLOR_00ff00_8 giây_END# không mất máu.",
  "• Bị choáng liên tục #COLOR_00ff00_3 giây_END# mà có từ #COLOR_00ff00_10_END# tầng: giáp tự nổ tại chỗ và giải khống chế.",
].join("#ENTER#");
export const BURST_DESC = [
  "• #COLOR_fff333_Nhấn nhanh_END#: nổ ngay tại chỗ.",
  "• #COLOR_fff333_Nhấn giữ_END#: nhảy ngay tới chỗ con trỏ trong tầm #COLOR_00ff00_320_END# rồi nổ. Không thể bị khống chế khi đang nhảy.",
  "• Sóng toả dần ra, gây sát thương vật lý và đẩy lùi địch.",
  "• Từ #COLOR_00ff00_10_END# đến #COLOR_00ff00_20_END# tầng: sát thương #COLOR_00ff00_10%_END# đến #COLOR_00ff00_20%_END# máu tối đa, bán kính #COLOR_00ff00_150_END# đến #COLOR_00ff00_220_END#, đẩy lùi #COLOR_00ff00_80_END# đến #COLOR_00ff00_180_END#.",
  "• Dùng hết số tầng, #COLOR_00ff00_5 giây_END# sau mới tích tiếp. Không tốn hồi chiêu của E.",
].join("#ENTER#");

const TANK = 10000100, LOOKS = {816: "gold", 10698: "ss"};
const LEVELS = 6, FRAMES = 8;
const SPAN = 540;  // game units across one cell of the blast
const byLook = make => ({base: make("base"), gold: make("gold"), ss: make("ss")});
const hullSheets = byLook(look => artSheet(`panther/armour_hull_${look}.png`, {cols: FRAMES, count: LEVELS * FRAMES, w: 160, h: 160}).derived);
const cannonSheets = byLook(look => artSheet(`panther/armour_cannon_${look}.png`, {cols: FRAMES, count: LEVELS * FRAMES, w: 80, h: 80}).derived);
const waves = byLook(look => artSheet(`panther/burst_${look}.png`, {cols: 4, count: 16, w: 400, h: 400, fps: 28, scale: SPAN / 400}));
const finales = byLook(look => artSheet(`panther/finale_${look}.png`, {cols: 4, count: 16, w: 400, h: 400, fps: 28, scale: SPAN / 400}));
const grounds = byLook(look => artSheet(`panther/ground_${look}.png`, {cols: 3, count: 9, w: 300, h: 300, fps: 14, scale: SPAN / 300}));
const burstIcons = byLook(look => art(`panther/icon_burst_${look}.png`));
const armourIcons = byLook(look => art(`panther/icon_armour_${look}.png`));
const restIcons = byLook(look => art(`panther/icon_rest_${look}.png`));
const skinIcons = icons => Object.fromEntries(Object.entries(LOOKS).map(([skin, look]) => [skin, icons[look]]));
const FLASH_MS = 260;
// The cannon slides back after a shot: pixels per native frame, the same on all four skins.
const RECOIL = [0, 20, 20, 16, 12, 8, 4];

export function pantherLook(actor) {
  return Number(actor?.tankId) === TANK && LOOKS[actor.externalId] || "base";
}

// Row of the sheets: five steps of charge, then the full suit.
export function armorLevel(stacks) {
  const count = Math.max(1, Math.min(ARMOR_STEPS, Math.trunc(Number(stacks) || 0)));
  return count === ARMOR_STEPS ? LEVELS - 1 : Math.min(LEVELS - 2, Math.ceil(count * LEVELS / ARMOR_STEPS) - 1);
}

export function cannonRecoil(fireAge) {
  return fireAge >= 0 ? RECOIL[Math.floor(fireAge / (1000 / 24))] ?? 0 : 0;
}

// New energy flashes once; energy that drains away does not.
const shown = new Map();
function flash(actor, buff, now) {
  let last = shown.get(actor.objectId);
  if (!last || last.at !== buff.receivedAt) {
    last = {at: buff.receivedAt, stacks: buff.stackCount, grew: !last || buff.stackCount > last.stacks || buff.receivedAt - last.at > 20000};
    shown.set(actor.objectId, last);
  }
  const age = now - buff.receivedAt;
  return last.grew && age >= 0 && age < FLASH_MS ? 1 - age / FLASH_MS : 0;
}

// The glow lies on the metal only. Hull and cannon turn on their own, so each has its own sheet.
export function drawPantherArmor(view, actor, buff, {pos, hull, cannon, now, opacity = 1}) {
  if (!actor || actor.dead || actor.removed || !(opacity > 0)) return false;
  const level = armorLevel(buff.stackCount), full = level === LEVELS - 1, look = pantherLook(actor);
  const hullSheet = hullSheets[look], cannonSheet = cannonSheets[look];
  const index = level * FRAMES + Math.floor(now / (full ? 60 : 95)) % FRAMES;
  const lastFire = view.effects?.lastFire?.get(actor.objectId);
  const age = view.positions?.get(actor.objectId)?.nativeCannon?.fireAge ?? (lastFire == null ? -1 : now - lastFire);
  const back = cannonRecoil(age);
  const x = pos.x - back * Math.sin(cannon), y = pos.y + back * Math.cos(cannon);
  const boost = flash(actor, buff, now) * opacity;
  for (const [alpha, additive] of boost > 0 ? [[opacity, false], [boost, true]] : [[opacity, false]]) {
    view.drawFrame(hullSheet.asset, hullSheet.frames[index], pos.x, pos.y, hull, alpha, null, additive);
    view.drawFrame(cannonSheet.asset, cannonSheet.frames[index], x, y, cannon, alpha, null, additive);
  }
  return true;
}

// The server writes the real radius as the distance between the two points of the event.
export function pantherWaveScale(packet) {
  if (![WAVE_SKILL, FINALE_SKILL].includes(Number(packet?.skillId))) return 1;
  const radius = Math.hypot((packet.x ?? 0) - (packet.startX ?? 0), (packet.y ?? 0) - (packet.startY ?? 0));
  return Math.max(.5, Math.min(1.2, radius / WAVE_RADIUS));
}

// Other tanks are asked too: only answer for our own ids, or their skins lose their colour.
export function pantherSkillFx(exhibit, caster) {
  const id = Number(exhibit?.nBulletId);
  return ({[WAVE_SKILL]: waves, [GROUND_EXHIBIT]: grounds, [FINALE_SKILL]: finales})[id]?.[pantherLook(caster)] ?? null;
}

// While aiming with the HUD button, the circle lies where he lands and has the real size of the blast (see bbLanding in visual_fixes).
export function pantherSkillRange(actor, skill) {
  if (Number(skill?.nId) !== BURST_SKILL) return skill;
  const stacks = Object.values(actor?.buffs ?? {}).find(buff => Number(buff?.templateId) === ARMOR_BUFF)?.stackCount;
  const full = Math.max(0, Math.min(1, ((Number(stacks) || 0) * 2 - ARMOR_STEPS) / ARMOR_STEPS));
  return {...skill, bbCircle: true, bbLanding: true, iSelectRange: HALF_RADIUS + (WAVE_RADIUS - HALF_RADIUS) * full};
}

export function pantherSkillIcon(actor, skillId) {
  return Number(skillId) === BURST_SKILL ? burstIcons[pantherLook(actor)] : null;
}

const burstText = {skillId: BURST_SKILL, level: 1, name: "Bộc Phát Vibranium", description: BURST_DESC, mpCost: 0, cooldownMs: 0};

export function pantherSpaceActive(actor, slot, skill) {
  return actor?.tankId === TANK && slot === 2 && [375301, 675301].includes(skill)
    && Object.values(actor.buffs ?? {}).some(b => [375302, 375306, 675302, 675306].includes(Number(b.templateId)));
}

// Each inner copy adds one fainter ring and its sparks, in the same skin as the outer front.
export function drawPantherWave(draw, sequence, frame, x, y, options) {
  const radius = (options.scaleX ?? 1) * WAVE_RADIUS;
  const extra = Math.max(0, Math.min(10, Math.round((radius - HALF_RADIUS) / 7)));
  for (let i = 1; i <= extra; i++) {
    const scale = (radius - i * 12) / WAVE_RADIUS;
    draw(sequence, frame, x, y, i * 2.4, .1, {...options, scaleX: scale, scaleY: scale});
  }
  return draw(sequence, frame, x, y, 0, .55 + .045 * extra, options);
}

const KILLMONGER = "Erik Killmonger";
const SKIN_DESC = "Erik Killmonger · SS. Nhận khi Black Panther đạt cấp 5.";
const BASE_HP = [3280, 3411, 3609, 3871, 4198, 4592];

export function installPantherUI(ui) {
  BASE_HP.forEach((hp, index) => {
    const stats = ui?.garage?.levels?.[TANK + ":" + (index + 1)]?.stats;
    if (stats) stats.iHp = hp;
  });
  if (ui?.hud?.skinNames) ui.hud.skinNames[816] = KILLMONGER;
  const binding = ui?.hud?.skinNameBindings?.[816];
  if (binding) binding.rawName = KILLMONGER;
  const item = ui?.garage?.items?.[2910012];
  const ss = ui?.garage?.items?.[2910013]?.quality ?? 4;
  if (item) {
    item.name = item.nativeName = KILLMONGER;
    item.quality = ss;
    item.description = item.nativeDescription = SKIN_DESC;
  }
  const template = ui?.pve?.templates?.ItemTemplate_table?.find(row => row.nItemId === 2910012);
  if (template) Object.assign(template, {szName: KILLMONGER, iQuality: ss, szDesc: SKIN_DESC});
  const skins = ui?.presentation?.skinCandidates?.[TANK] ?? [];
  const gold = skins.find(row => row.externalId === 816);
  const blue = skins.find(row => row.externalId === 10698);
  if (gold && blue) {
    gold.quality = blue.quality;
    gold.weight = blue.weight;
    if (ui.presentation.skinWeights) ui.presentation.skinWeights[816] = blue.weight;
  }
  const icon = burstIcons.base;
  if (ui?.hud?.skills) ui.hud.skills[BURST_SKILL] = {nId: BURST_SKILL, szIconPath1: "icon_burst_base.png", logical: icon.logical, asset: icon};
  ui?.resources?.set?.(icon.logical, icon);
  if (ui?.garage?.skills) ui.garage.skills[BURST_SKILL + ":1"] ??= {...burstText, icon: icon.logical};
  if (ui?.modes?.skillText) ui.modes.skillText[BURST_SKILL] ??= {...burstText};
  return ui;
}

export function installPantherBattle(catalog) {
  const {skills, buffs, exhibits} = catalog;
  if (!skills?.[375210] || !buffs || !exhibits) return catalog;
  const icon = armourIcons.base, burstIcon = burstIcons.base;
  buffs[ARMOR_BUFF] = {
    nBuffId: ARMOR_BUFF, iAspect: 1, iBuffLayer: 1, iUseNum: -1, nEffectType: 0, nFollowType: 1,
    nBuffShowType: null, isShow: 1, iStackCount: ARMOR_STEPS, iPersistTime: -1,
    hudVisible: true, hudHideExistTime: true, hudStackCountVisible: true, canonicalNativeBuffIds: [ARMOR_BUFF],
    szBuffName: "Giáp Vibranium", szBuffDesc: ARMOR_DESC,
    szBuffIcon: "icon_armour_base.png", szBuffSwf: null, resources: {szBuffIcon: icon}, bbSkinIcons: skinIcons(armourIcons),
  };
  buffs[REST_BUFF] = {
    ...buffs[ARMOR_BUFF], nBuffId: REST_BUFF, iStackCount: 1, iPersistTime: 5000, hudHideExistTime: false, hudStackCountVisible: false,
    canonicalNativeBuffIds: [REST_BUFF], szBuffName: "Giáp đang nghỉ", szBuffDesc: REST_DESC,
    szBuffIcon: "icon_rest_base.png", resources: {szBuffIcon: restIcons.base}, bbSkinIcons: skinIcons(restIcons),
  };
  for (const id of [375301, 675301]) {
    if (skills[id]) Object.assign(skills[id], {iRange: SPACE_RANGE, iFlyRange: SPACE_RANGE, iRangeLimit: null});
  }
  // E while the suit holds enough energy: aimed at a spot on the ground.
  skills[BURST_SKILL] = {
    ...skills[375201], nId: BURST_SKILL, szName: burstText.name, szDesc: BURST_DESC, szDesc2: BURST_DESC, iCoolTime: 0,
    iRange: BURST_RANGE, iRangeLimit: null, iSelectRange: WAVE_RADIUS, iSRangeType: null,
    szIconPath1: "icon_burst_base.png", resources: {...skills[375201].resources, szIconPath1: burstIcon},
    iSkillEffectId: BURST_SKILL, iSkillEffectId2: null, exhibitIds: [BURST_SKILL],  // the sound of the leap
  };
  if (catalog.modePresentation?.skillText) catalog.modePresentation.skillText[BURST_SKILL] ??= {...burstText};
  // Drawing only: the server sends this event where he lands.
  skills[WAVE_SKILL] = {
    ...skills[375210], nId: WAVE_SKILL, szName: "Sóng Vibranium", iSkillEffectId: WAVE_SKILL, iSkillEffectId2: GROUND_EXHIBIT,
    exhibitIds: [WAVE_SKILL, GROUND_EXHIBIT],
  };
  skills[FINALE_SKILL] = {
    ...skills[WAVE_SKILL], nId: FINALE_SKILL, szName: "Nhát Chém Cuối", iSkillEffectId: FINALE_SKILL, exhibitIds: [FINALE_SKILL, GROUND_EXHIBIT],
  };
  const sounds = {[BURST_SKILL]: art("panther/leap.wav"), [WAVE_SKILL]: art("panther/burst.wav"), [FINALE_SKILL]: art("panther/finale.wav")};
  const show = (id, sheet, layer, extra) => {
    exhibits[id] = {
      nBulletId: id, iIsSkill: 1, iIsKeepFireEffect: 1, szFireEffectSwf: sheet?.logical ?? null, ...extra,
      lifecycle: {layer, keepFireEffect: true, keepExplodeEffect: false, needDirection: false, rotateBlow: false},
      resources: {...(sheet ? {szFireEffectSwf: sheet} : {}), ...(sounds[id] ? {szFireSound: sounds[id]} : {})},
    };
  };
  show(WAVE_SKILL, waves.base, "above-actors", {bbShake: 2});  // 2 = the strong shake, for everyone who sees it
  show(FINALE_SKILL, finales.base, "above-actors", {bbShake: 2});
  show(BURST_SKILL, null, "above-actors");
  show(GROUND_EXHIBIT, grounds.base, "below-actors");
  const manifests = catalog.dependencyManifests?.runtime;
  // pack.json already preloads the set of the chosen skin.
  if (manifests?.buff) manifests.buff[ARMOR_BUFF] = manifests.buff[REST_BUFF] = {logicalResources: [], missing: []};
  if (manifests?.skill) {
    manifests.skill[WAVE_SKILL] = manifests.skill[BURST_SKILL] = manifests.skill[FINALE_SKILL] = {logicalResources: [], missing: []};
  }
  return catalog;
}
