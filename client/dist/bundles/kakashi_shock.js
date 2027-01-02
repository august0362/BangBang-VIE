// Kakashi: held shocks (Lôi Độn), their two buff counters and the evolved ultimate.
// Server rules live in server/bangbang/gameplay/tanks/kakashi.py.
import {art} from "./art.js?v=1";
const BLINK_BUFF = 330111, SHOCK_BUFF = 330112, STUN_BUFF = 330145;
const BLINK_SKILL = 330141, SHOCK_SKILL = 330161;
// One id per tier (5/10/15/20 shocks), so the aiming circle shows the real radius.
const STORM_RADIUS = {330321: 228, 330322: 288, 330323: 346, 330324: 415};
const STORM_SKILLS = Object.keys(STORM_RADIUS).map(Number), STORM_SKILL = 330321;

// ---- The copied skill on the E button ----
// MARK_BUFF: the opponent whose ultimate is being copied (1-3 tomoe, one per 0.5 s).
// HOLD_BUFF: first/last use, 1/2 for E or R and 3/4 for an ultimate.
const KAKASHI = 10000055, COPY_SKILLS = [330201, 470201];
const MARK_BUFF = 330211, HOLD_BUFF = 330212, CANCEL_BUFF = 330213, DRAIN_BUFF = 330214;
export const ULT_COPY_RANGE = 600, ULT_COPY_COST = 100;

const nativeSkills = new WeakMap();
// The base number of a copied skill: some of the donors' skins renumber theirs.
export function donorSkill(id, catalog) {
  const tanks = catalog?.dependencyManifests?.tanks;
  if (!tanks) return Number(id);
  let known = nativeSkills.get(tanks);
  if (!known) {
    known = new Map();
    for (const tank of Object.values(tanks)) for (const skin of Object.values(tank.skins ?? {}))
      for (const [base, own] of Object.entries(skin.presentationRemap?.skill ?? {})) known.set(Number(own), Number(base));
    nativeSkills.set(tanks, known);
  }
  return known.get(Number(id)) ?? Number(id);
}
// Remembered on the actor, because the buff is gone once the copy is used.
export function noteCopy(actor, buff) {
  if (buff.templateId === HOLD_BUFF) actor.bbCopyUlt = buff.stackCount >= 3;
}
// The hold buff arrives just before this skill event. A target may get a new actor
// object on respawn, so only its id is kept.
export function noteCopyTarget(caster, target) {
  if (Number(caster.tankId) !== KAKASHI) return;
  const hold = Object.values(caster.buffs ?? {}).find(buff => buff.templateId === HOLD_BUFF);
  if (hold) caster.bbCopyMark = {id: target.objectId, at: hold.receivedAt, ult: hold.stackCount >= 3};
}
// null: not Kakashi, or nothing copied. slot: where the donor keeps this skill.
export function copyState(actor, skillId, catalog) {
  if (Number(actor?.tankId) !== KAKASHI || !skillId || COPY_SKILLS.includes(Number(skillId))) return null;
  const skill = donorSkill(skillId, catalog), kind = Math.floor(skill / 100) % 10;
  const hold = Object.values(actor.buffs ?? {}).find(buff => buff.templateId === HOLD_BUFF);
  // After a reconnect in the middle of an ultimate only its number is left to tell.
  const ult = hold ? hold.stackCount >= 3 : actor.bbCopyUlt ?? (kind === 3 || skill === 819031);
  return {skill, ult, held: !!hold, uses: hold ? (hold.stackCount % 2 ? 2 : 1) : 0,
    slot: ult ? 2 : kind === 4 ? 10 : 1};
}
export function copyChannel(actors, selfId) {
  return Object.values(actors ?? {}).some(actor => Object.values(actor.buffs ?? {}).some(buff =>
    buff.templateId === MARK_BUFF && Number(buff.casterId) === Number(selfId)));
}
// Songoku's and Luffy's buttons follow the form that was copied.
export function copyIcon(catalog, actor, skillId) {
  if (Number(actor?.tankId) !== KAKASHI) return null;
  const form = actor.bbCopyForm ?? 0, luffy = catalog?.luffyCombat, goku = catalog?.songokuCombat;
  const key = !skillId ? null : skillId === luffy?.dash ? "e1" : skillId === luffy?.punch ? "e2" : skillId === luffy?.space ? "space" : null;
  if (key) return catalog.luffyV2?.icons?.[form]?.[key] ?? null;
  const own = !skillId ? null : skillId === goku?.teleport ? "e" : skillId === goku?.space ? "space" : null;
  return own ? catalog.songokuV2?.icons?.[form]?.[own] ?? null : null;
}
// Match the combat timers when a donor overrides the skill catalog.
const ultCooldownMs = {316301: 16000, 318301: 36000, 320201: 25000, 342301: 20000, 819031: 0};
export function copyTooltip(tip, copy) {
  if (!tip || !copy) return tip;
  const status = "• " + (copy.uses ? `Còn #COLOR_00ff00_${copy.uses} lượt_END#. ` : "") + "Giữ E 0,5 giây để bỏ chiêu.#ENTER#";
  if (!copy.ult) return {...tip, description: "#COLOR_ffd24a_◆ CHIÊU SAO CHÉP_END##ENTER#" + status + "#ENTER#" + (tip.description ?? "")};
  const drag = copy.skill === 342301
    ? "• Bước hai Long Sát kéo địch nếu nhả E từ 0,22 giây đến trước 0,5 giây. Giữ đủ 0,5 giây sẽ hủy chiêu.#ENTER#"
    : "";
  const gaps = copy.skill === 819031 ? "• Sau mỗi nhát chém, chờ lần lượt 0,5 giây, 0,5 giây và 1,5 giây.#ENTER#" : "";
  return {...tip, mpCost: copy.held ? ULT_COPY_COST : 0,
    cooldownMs: ultCooldownMs[copy.skill] ?? tip.cooldownMs,
    description: "#COLOR_ffd24a_◆ CHIÊU CUỐI SAO CHÉP_END##ENTER#" + status + "• Gây #COLOR_00ff00_99%_END# sát thương, hồi chiêu bằng chiêu cuối gốc.#ENTER#" + drag + gaps + "#ENTER#" + (tip.description ?? "")};
}

let tomoeArt;
function tomoe() {
  if (tomoeArt) return tomoeArt;
  tomoeArt = document.createElement("canvas");
  tomoeArt.width = tomoeArt.height = 64;
  const ctx = tomoeArt.getContext("2d");
  const shape = () => {
    ctx.beginPath();
    ctx.arc(26, 38, 13, 0, 2 * Math.PI);
    ctx.moveTo(13, 37);
    ctx.quadraticCurveTo(16, 9, 53, 9);
    ctx.quadraticCurveTo(35, 17, 39, 37);
    ctx.closePath();
  };
  ctx.lineJoin = "round";
  shape(); ctx.lineWidth = 6; ctx.strokeStyle = "#16020699"; ctx.stroke();
  shape(); ctx.fillStyle = "#c3142a"; ctx.fill();
  return tomoeArt;
}
// The eye over a copied tank, drawn once per look (Kakashi's skin).
const LOOK_COLORS = {383: ["#e52943", "#77cbff"], 384: ["#007de7", "#65f7ff"],
  385: ["#4332e6", "#84c9ff"], 10644: ["#dc0060", "#ff9bde"]};
const lookOf = look => Object.hasOwn(LOOK_COLORS, look) ? Number(look) : 383;
const eyeArt = new Map();
function copyEye(look) {
  look = lookOf(look);
  if (eyeArt.has(look)) return eyeArt.get(look);
  const art = document.createElement("canvas");
  art.width = art.height = 64;
  const ctx = art.getContext("2d"), [iris, light] = LOOK_COLORS[look];
  ctx.scale(.25, .25);
  ctx.translate(128, 128);
  function circle(radius, fill, stroke, width) {
    ctx.beginPath(); ctx.arc(0, 0, radius, 0, 2 * Math.PI);
    if (fill) { ctx.fillStyle = fill; ctx.fill(); }
    ctx.lineWidth = width; ctx.strokeStyle = stroke; ctx.stroke();
  }
  circle(116, iris, "#110d24", 16);
  circle(107, null, light, 7);
  circle(70, iris + "38", "#160e25", 6);
  circle(30, "#120b20", light, 6);
  for (let i = 0; i < 3; i++) {
    ctx.rotate(2 * Math.PI / 3);
    ctx.beginPath(); ctx.arc(0, -70, 21, 0, Math.PI * 2);
    ctx.moveTo(-21, -70); ctx.quadraticCurveTo(-16, -103, 43, -89);
    ctx.quadraticCurveTo(22, -89, 21, -70);
    ctx.fillStyle = "#120a20"; ctx.fill();
  }
  eyeArt.set(look, art);
  return art;
}

// A small see-through eye turning above the copied tank for about 2 s, nothing on the
// ground: the whole 1.5 s channel of an ultimate and a moment more, or 1.8 s for E and R.
const EYE_MS = 1800, EYE_AFTER_CHANNEL_MS = 500, EYE_FADE_MS = 300;
function copyEyeOver(view, state, actor, point, now, opacity) {
  if (!state?.actors || actor.dead || actor.removed || actor.objectId >>> 26) return;
  let best = null;
  const offer = (caster, alpha) => {
    if (caster && !caster.dead && !caster.removed && alpha > (best?.alpha ?? 0)) best = {caster, alpha};
  };
  for (const id in state.actors) {
    const caster = state.actors[id], mark = caster?.bbCopyMark;
    if (mark?.id !== actor.objectId) continue;
    const left = mark.at + (mark.ult ? EYE_AFTER_CHANNEL_MS : EYE_MS) - now;
    offer(caster, .55 * Math.max(0, Math.min(1, left / EYE_FADE_MS)));
  }
  for (const id in actor.buffs) {
    const buff = actor.buffs[id];
    // It lights up with each 0.5 s step of the channel.
    if (buff.templateId === MARK_BUFF) offer(state.actors[buff.casterId], .25 + .1 * Math.min(3, buff.stackCount || 1));
  }
  if (!best) return;
  const {caster, alpha} = best;
  return () => {
    const zoom = view.camera.zoom, at = view.screenPoint(point.x, point.y);
    const side = Math.max(22, 34 * zoom);
    view.surface.draw(copyEye(caster.externalId), {sw: 64, sh: 64, x: at.x + 44 * zoom, y: at.y - 41 * zoom,
      width: side, height: side, rotation: now * .0016 % (Math.PI * 2), alpha: opacity * alpha});
  };
}

// Lôi Kích steals life: sparks in the skin's colour run from the tank it hit into Kakashi.
// The original game has no such effect.
const DRAIN_MS = 500, DRAIN_SPARKS = 7;
const sparkArt = new Map();
function spark(look) {
  look = lookOf(look);
  if (sparkArt.has(look)) return sparkArt.get(look);
  const art = document.createElement("canvas");
  art.width = 64; art.height = 32;
  const ctx = art.getContext("2d"), [color, light] = LOOK_COLORS[look];
  for (const [fill, r] of [[color + "55", 15], [color, 9], [light, 5], ["#ffffff", 2.5]]) {
    ctx.beginPath(); ctx.arc(46, 16, r, -Math.PI / 2, Math.PI / 2);
    ctx.lineTo(46 - r * 3, 16); ctx.closePath();
    ctx.fillStyle = fill; ctx.fill();
  }
  sparkArt.set(look, art);
  return art;
}
function drainOver(view, state, actor, point, now, opacity) {
  const shows = Object.values(actor.buffs ?? {}).filter(buff => buff.templateId === DRAIN_BUFF);
  if (!shows.length || !state?.actors) return;
  return () => {
    for (const buff of shows) {
      const caster = state.actors[buff.casterId], to = view.positions?.get(buff.casterId);
      if (!caster || caster.dead || !to) continue;
      const t = (now - buff.receivedAt) / DRAIN_MS, zoom = view.camera.zoom;
      if (t < 0 || t > 1) continue;
      const from = view.screenPoint(point.x, point.y), end = view.screenPoint(to.x, to.y);
      const dx = end.x - from.x, dy = end.y - from.y, length = Math.hypot(dx, dy) || 1;
      for (let i = 0; i < DRAIN_SPARKS; i++) {
        // Each spark leaves a little later and bends to its own side.
        const p = (t * 1.6 - i * .08) / 1.04;
        if (p <= 0 || p >= 1) continue;
        const bend = (i - (DRAIN_SPARKS - 1) / 2) * 13 * zoom, side = Math.sin(p * Math.PI) * bend;
        const slope = Math.cos(p * Math.PI) * Math.PI * bend;
        view.surface.draw(spark(caster.externalId), {sw: 64, sh: 32,
          x: from.x + dx * p - dy / length * side, y: from.y + dy * p + dx / length * side,
          width: 34 * zoom, height: 17 * zoom, rotation: Math.atan2(dy + dx / length * slope, dx - dy / length * slope),
          alpha: opacity * Math.min(1, p * 5, (1 - p) * 5)});
      }
    }
  };
}

let cancelArt;
function cancelSign() {
  if (cancelArt) return cancelArt;
  cancelArt = document.createElement("canvas");
  cancelArt.width = cancelArt.height = 128;
  const ctx = cancelArt.getContext("2d");
  ctx.drawImage(copyEye(383), 9, 9, 110, 110);
  ctx.lineCap = "round";
  ctx.beginPath();
  ctx.moveTo(27, 27); ctx.lineTo(101, 101);
  ctx.moveTo(27, 101); ctx.lineTo(101, 27);
  for (const [color, width] of [["#280a19", 23], ["#ff462f", 16], ["#fff5c9", 8]]) {
    ctx.strokeStyle = color; ctx.lineWidth = width; ctx.stroke();
  }
  return cancelArt;
}

// Kakashi's own tomoe turn under him. The returned function draws what belongs above the hull.
export function drawTomoe(view, actor, point, now, opacity = 1, state) {
  const over = [copyEyeOver, drainOver].map(make => make(view, state, actor, point, now, opacity)).filter(Boolean);
  let cancel = null;
  for (const id in actor.buffs) {
    const buff = actor.buffs[id];
    if (buff.templateId === CANCEL_BUFF) cancel = buff;
    if (buff.templateId !== HOLD_BUFF) continue;
    const count = buff.stackCount >= 3 ? 3 : 1;
    const zoom = view.camera.zoom;
    const at = view.screenPoint(point.x, point.y), turn = now * .0005 % (2 * Math.PI);
    const fresh = Math.max(0, Math.min(1, (now - buff.receivedAt) / 180));
    for (let i = 0; i < count; i++) {
      const angle = turn + i * 2 * Math.PI / 3;
      view.surface.draw(tomoe(), {sw: 64, sh: 64, x: at.x + Math.cos(angle) * 47 * zoom, y: at.y + Math.sin(angle) * 47 * zoom,
        width: 21 * zoom, height: 21 * zoom, rotation: angle,
        alpha: opacity * .6 * (i === count - 1 ? fresh || .01 : 1)});
    }
  }
  // Preview locally during the hold. Only the server's confirmation bursts
  // outwards, so all observers can distinguish cancellation from a normal cast.
  const preview = actor.bbCancelProgress || 0;
  if (!actor.dead && (cancel || preview)) over.push(() => {
    const at = view.screenPoint(point.x, point.y), zoom = view.camera.zoom;
    const t = cancel ? Math.min(1, Math.max(0, (now - cancel.receivedAt) / 800)) : 0;
    const size = Math.max(.75, zoom) * (cancel ? 58 + 22 * Math.sin(Math.min(t * 4, 1) * Math.PI) : 28 + 26 * preview);
    if (cancel) for (let i = 0; i < 6; i++) {
      const a = i * Math.PI / 3 + t, r = (28 + 65 * t) * zoom;
      view.surface.draw(tomoe(), {sw:64, sh:64, x:at.x + r*Math.cos(a), y:at.y + r*Math.sin(a),
        width:24*zoom, height:24*zoom, rotation:a, alpha:opacity*(1-t)});
    }
    view.surface.draw(cancelSign(), {sw:128, sh:128, x:at.x, y:at.y - (55 + t*24)*zoom,
      width:size, height:size, alpha:opacity * (cancel ? Math.min(1, (1-t)*3) : .4 + .6*preview)});
  });
  if (over.length) return () => over.forEach(draw => draw());
}

// Skin 10644 uses the pink set; "_10644" is its blue-white alternative.
const LOOKS = {383: "", 384: "_384", 385: "_385", 10644: "_10644_pink"};
const PINK = 10644;
const sprite = name => art("kakashi/" + name + ".png");
const iconSet = suffix => Object.freeze({shock: sprite("icon_shock" + suffix), blink: sprite("icon_blink_shock" + suffix),
  storm: sprite("icon_storm" + suffix), stun: sprite("icon_stun" + suffix)});
export const kakashiIcons = iconSet("");
export const kakashiPinkIcons = iconSet("_10644_pink");

// [file, columns, frames, cell, impact point, scale]: 24 fps sheets read left to right.
// The shock circle is 120 px in its cell, the storm's is 200 px and grows with the tier.
const SHOCK = ["shock", 4, 12, [320, 320], [160, 160], 1];
const BLINK = ["blink_shock", 4, 12, [384, 512], [192, 352], 1];
const STUN = ["stun", 6, 6, [128, 128], [64, 64], 1];
const storm = (file, radius) => [file, 4, 16, [512, 512], [256, 256], radius / 200];
// Scene items: the server drops a marker and its removal plays the sheet.
const STRIKES = {330161: SHOCK, 330162: BLINK, 330321: storm("storm", 228), 330322: storm("storm_10", 288),
  330323: storm("storm_15", 346), 330324: storm("storm_20", 415)};
function sheet([file, columns, count, [w, h], [x, y], scale], look) {
  const asset = sprite(file + LOOKS[look]);
  const frames = Array.from({length: count}, (_, i) => ({sourceFrame: i + 1, w, h,
    sx: i % columns * w, sy: Math.floor(i / columns) * h,
    drawWidth: w * scale, drawHeight: h * scale, offsetX: -x * scale, offsetY: -y * scale}));
  return {...asset, derived: {asset, frames, timing: {nominalTickMs: 1000 / 24, ticksPerFrame: 1}}};
}
// The removed marker's picture for its owner's skin; other items keep their own.
export function kakashiStrike(item, owner) {
  return item?.bbSkinFx?.[owner?.externalId] ?? item?.resources?.szRemoveSwf;
}
// Skins 384 and 385 share the stun buff id with the original look.
export function kakashiStun(actor, sequence, catalog) {
  if (sequence?.source?.logical !== "kakashi/stun.png" || !LOOKS[actor?.externalId]) return sequence;
  const page = catalog.assets["kakashi/stun" + LOOKS[actor.externalId] + ".png"];
  return page ? {...sequence, sagePage: page} : sequence;
}
function installArt(catalog) {
  const manifests = catalog.dependencyManifests?.tanks?.[10000055];
  const marker = catalog.sceneItems?.[330151];
  if (!manifests || !marker) return;
  for (const [id, spec] of Object.entries(STRIKES)) {
    const bbSkinFx = Object.fromEntries(Object.keys(LOOKS).map(look => [look, sheet(spec, look)]));
    catalog.sceneItems[id] = {...marker, nItemId: Number(id), nShakeType: id >= STORM_SKILL ? 2 : null, bbSkinFx,
      resources: {...marker.resources, szRemoveSwf: bbSkinFx[383]}};
  }
  for (const look of Object.keys(LOOKS)) {
    const manifest = manifests.baseByExternal?.[look] ?? manifests.skins?.[look];
    if (!manifest) continue;
    const icons = look == PINK ? kakashiPinkIcons : kakashiIcons;
    for (const asset of [...[...Object.values(STRIKES), STUN].map(([file]) => sprite(file + LOOKS[look])), ...Object.values(icons)]) {
      if (manifest.logicalResources.includes(asset.logical)) continue;
      catalog.assets[asset.logical] = asset;
      manifest.logicalResources.push(asset.logical);
      manifest.originalSources.push(asset);
      manifest.assetUrls.push(asset.url);
      manifest.imageUrls.push(asset.url);
      manifest.decodedImageBytes += asset.width * asset.height * 4;
    }
  }
}

// What each new or changed id loads when it first shows up in a match. The big sheets come with
// the tank's own look (installArt), so one Kakashi never downloads the other looks.
function registerRuntime(catalog) {
  const runtime = (catalog.dependencyManifests ??= {}).runtime ??= {};
  const add = (kind, id, ...assets) => {
    for (const asset of assets) catalog.assets[asset.logical] ??= asset;
    (runtime[kind] ??= {})[id] = {logicalResources: assets.map(asset => asset.logical), missing: []};
  };
  add("skill", SHOCK_SKILL, kakashiIcons.shock, kakashiPinkIcons.shock);
  for (const id of STORM_SKILLS) add("skill", id, kakashiIcons.storm, kakashiPinkIcons.storm);
  add("buff", SHOCK_BUFF, kakashiIcons.shock, kakashiPinkIcons.shock);
  add("buff", BLINK_BUFF, kakashiIcons.blink);
  add("buff", 470111, kakashiPinkIcons.blink);
  add("buff", STUN_BUFF, kakashiIcons.stun);
  for (const id of [MARK_BUFF, HOLD_BUFF, CANCEL_BUFF, DRAIN_BUFF]) add("buff", id);
  add("buff", 470145, kakashiPinkIcons.stun, sprite("stun" + LOOKS[PINK]));
  const marker = catalog.sceneItems?.[330151]?.resources ?? {};
  const own = Object.entries(marker).filter(([key, asset]) => key !== "szRemoveSwf" && asset?.logical).map(([, asset]) => asset);
  for (const id of Object.keys(STRIKES)) if (catalog.sceneItems?.[id]) add("scene", id, ...own);
}

const lines = (...rows) => rows.join("#ENTER#");
const plain = text => text.replaceAll("#ENTER#", " ").replace(/#(?:COLOR_\w{6}|EN|PH)_/g, "")
  .replace(/_(?:END|ER|IC)#/g, "").replace(/\s+/g, " ").trim();
const SKILL = "#COLOR_f108e3_Kỹ năng_END#", ENERGY = "#COLOR_df84f3_Năng lượng_END#";

// Numbers are green, #EN_x_ER# is a share of Kakashi's energy attack.
const n = text => `#COLOR_00ff00_${text}_END#`;
const head = (text, color = "ffd24a") => `#COLOR_${color}_◆ ${text}_END#`;
const key = text => `#COLOR_fff333_${text}_END#`;
const cost = text => `#COLOR_7fd8ff_${text}_END#`;
const DAMAGE = "sát thương " + ENERGY;

const texts = [
  {ids: [330101, 470101], cooldownMs: 0, description: lines(
    "Đánh trúng địch để mạnh dần, dùng chiêu để tích sét, thoát chết nhờ khúc gỗ.",
    "",
    head("CHAKRA"),
    `• Tối đa ${n("200")}, mỗi giây hồi ${n("6")}.`,
    `• Kỹ năng trúng Tank địch: hồi ${n("10")} Chakra, tăng ${n("10%")} sát thương trong ${n("5 giây")}.`,
    `• Sát thương tăng cộng dồn tối đa ${n("5")} tầng.`,
    "",
    head("THẾ THÂN"),
    `• Sắp bị hạ: giữ lại ${n("1")} Máu, xóa hiệu ứng xấu, để lại khúc gỗ.`,
    `• Bất tử ${n("0,5 giây")}, tàng hình và chạy nhanh hơn ${n("50%")} trong ${n("2,5 giây")}.`,
    "• Trúng đòn thì lộ diện.",
    "",
    head("NHẬN LÔI THUẤN"),
    `• ${key("R")} Lôi Thiết Đao: ${n("2")} lượt.`,
    `• ${key("Space")} Thần Uy: ${n("2")} lượt, tự đóng sớm thêm ${n("1")} lượt.`,
    `• ${key("E")} chép thành công: ${n("1")} lượt.`,
    `• Mỗi lần tung chiêu đã chép: ${n("1")} lượt.`,
    "",
    head("DÙNG SÉT", "ff2340"),
    `• Lôi Thuấn: ${key("bấm chuột")} để dịch chuyển và phóng sét quanh mình.`,
    `• Quá ${n("3 giây")} chưa dùng, mỗi lượt Lôi Thuấn đổi thành ${n("1")} lượt Lôi Kích.`,
    `• Lôi Kích: ${key("bấm chuột")} để gọi sét xuống chỗ con trỏ.`,
    `• Đủ ${n("5")} lượt Lôi Kích: ${key("Space")} đổi thành #COLOR_ff2340_Đại Lôi Độn_END#.`,
    "",
    cost("Thế Thân hồi lại sau 30 giây"))},
  {ids: [330201, 470201], cooldownMs: 10000, description: lines(
    SKILL,
    "Chép chiêu của một Tank địch hoặc đồng đội rồi tung ra như chiêu của mình.", "",
    head("BẤM E: CHÉP E HOẶC R"),
    `• Trỏ vào Tank trong tầm ${n("960")} để chép E hoặc R nó dùng gần nhất.`,
    "• Nếu nó chưa dùng chiêu nào, hoặc R đó không chép được, sẽ chép E.",
    "",
    head("GIỮ E 0,5 GIÂY: CHÉP CHIÊU CUỐI", "ff2340"),
    `• Trỏ vào Tank trong tầm ${n("600")}, niệm ${n("1,5 giây")}. Lúc niệm chạy chậm, không bắn được.`,
    `• Bị khống chế, bị đẩy hoặc mất mục tiêu: #COLOR_fb0404_chép hỏng_END#, E hồi ${n("5 giây")}.`,
    `• Chiêu chép gây ${n("99%")} sát thương, mỗi lượt tốn ${n("100")} Chakra.`,
    "• Muốn chép chiêu mới: chờ bằng chiêu gốc. Hồi được một nửa thì dừng, tung lượt 1 mới hồi tiếp.",
    "",
    head("TUNG CHIÊU ĐÃ CHÉP", "ff8a3d"),
    `• ${key("Bấm E")} để tung. Mỗi lần chép có ${n("2 lượt")}, giữ tới khi dùng, #COLOR_fb0404_chết thì mất_END#.`,
    `• Xong lượt 1, chờ ${n("75%")} hồi chiêu gốc mới tung được lượt 2. Ví dụ chiêu gốc 30 giây thì chờ 22,5 giây.`,
    "• Chiêu nhiều bước chỉ tính 1 lượt.",
    `• Chép xong nhận ${n("1")} lượt Lôi Thuấn, mỗi lần tung nhận thêm ${n("1")} lượt.`,
    `• Chép #COLOR_ffd24a_Ichigo_END#: mỗi lần tung nhận ${n("1")} Kiếm Áp, tối đa ${n("2")}. Bấm chuột sẽ chém Kiếm Áp trước.`,
    "",
    head("BỎ CHIÊU ĐÃ CHÉP: GIỮ E 0,5 GIÂY", "ff8a3d"),
    `• Chưa tung lượt nào: E, R hồi tối đa ${n("5 giây")}, chiêu cuối tối đa ${n("10 giây")}.`,
    "• Đã tung một lượt: mất lượt còn lại, hồi chiêu như thường.",
    `• Chiêu cuối đang chạy: dừng ngay, thời gian hồi còn lại giảm ${n("70%")}.`,
    "",
    cost("Hồi chiêu: 10 giây từ lúc chép · 10 Chakra"))},
  {ids: [330301, 470301], cooldownMs: 30000, description: lines(
    SKILL + " · " + ENERGY,
    "Mở không gian quanh mình, khóa mọi Tank bên trong để hồi Máu rồi phát nổ.",
    "",
    head("THẦN UY"),
    `• Trong ${n("3 giây")}, Tank bên trong không di chuyển, không tấn công, gần như không mất Máu.`,
    "• #COLOR_fb0404_Khóa cả Kakashi lẫn đồng đội_END#.",
    "• Kakashi ở trong: mỗi giây hồi Máu bằng #EN_75%_ER# Công Năng lượng.",
    `• Hết giờ thì nổ: #EN_339%_ER# ${DAMAGE} lên địch bên trong.`,
    "",
    head("LÔI THUẤN", "ff8a3d"),
    `• Mở Thần Uy: nhận ${n("2")} lượt.`,
    `• ${key("Bấm Space lần nữa")} sau ${n("1 giây")} để đóng sớm: thêm ${n("1")} lượt, nhưng không nổ.`,
    "",
    head("ĐẠI LÔI ĐỘN", "ff2340"),
    `• Đủ ${n("5")} lượt Lôi Kích, Space đổi thành chiêu này, gây ${DAMAGE}:`,
    `     ${n("5")} lượt: #EN_315%_ER# · bán kính ${n("228")}`,
    `   ${n("10")} lượt: #EN_360%_ER# · bán kính ${n("288")}`,
    `   ${n("15")} lượt: #EN_432%_ER# · bán kính ${n("346")}`,
    `   ${n("20")} lượt: #EN_518%_ER# · bán kính ${n("415")}`,
    "• Phải tung Đại Lôi Độn trước thì mới mở lại được Thần Uy.",
    "",
    cost("Hồi chiêu Thần Uy: 30 giây · 75 Chakra"))},
  {ids: [330401, 470401, 330411, 470411], description: lines(
    SKILL + " · " + ENERGY,
    "Lao tới, chém địch đầu tiên trên đường và mọi địch đứng cạnh.",
    "",
    head("LÔI THIẾT ĐAO"),
    `• Lao tối đa ${n("480")}, gây #EN_175%_ER# ${DAMAGE}.`,
    `• Đẩy lùi và làm chậm ${n("50%")} trong ${n("2 giây")}.`,
    `• Trúng kỹ năng địch trong ${n("2 giây")} sau khi dùng: tự Thế Thân, tàng hình và chạy nhanh.`,
    "",
    head("NHẬN 2 LƯỢT LÔI THUẤN"),
    `• ${key("Bấm chuột")} để dịch chuyển và phóng sét, giữ được ${n("3 giây")}.`,
    "",
    cost("Hồi chiêu: 8 giây · 25 Chakra"))},
  {ids: [BLINK_SKILL, 470141], cooldownMs: 0, name: "Lôi Thuấn", description: lines(
    "#COLOR_e88f1c_Đánh thường_END# · " + ENERGY,
    "Dịch chuyển về phía con trỏ rồi phóng sét quanh mình.",
    "",
    head("LÔI THUẤN"),
    `• Dịch chuyển tối đa ${n("300")}, không bị trúng đòn trong lúc đó.`,
    `• Sét gây #EN_100%_ER# ${DAMAGE}, ${n("70%")} làm choáng ${n("0,5 giây")}.`,
    `• Sau ${n("3 giây")} chưa dùng, lượt này đổi thành ${n("1")} lượt Lôi Kích.`,
    "",
    head("CÁCH DÙNG", "ff8a3d"),
    `• ${key("Bấm chuột")}: tốn 1 lượt, không chờ nhịp bắn, dùng trước Lôi Kích.`,
    "• Giữ chuột hoặc tự động bắn: vẫn ra đạn thường, không tốn lượt.")},
  {ids: [SHOCK_SKILL], cooldownMs: 0, name: "Lôi Kích", description: lines(
    "#COLOR_e88f1c_Đánh thường_END# · " + ENERGY,
    "Gọi sét đánh xuống chỗ con trỏ và hút máu địch trúng đòn.",
    "",
    head("LÔI KÍCH"),
    `• Tầm ${n("480")}, bán kính ${n("120")}, gây #EN_60%_ER# ${DAMAGE}.`,
    `• ${n("Hút máu 15%")}, ${n("25%")} làm choáng ${n("0,5 giây")}.`,
    `• Tích tối đa ${n("20")} lượt, #COLOR_fb0404_chết thì mất hết_END#.`,
    `• Đủ ${n("5")} lượt, ${key("Space")} đổi thành #COLOR_ff2340_Đại Lôi Độn_END#.`,
    "",
    head("CÁCH DÙNG", "ff8a3d"),
    `• ${key("Bấm chuột")}: tốn 1 lượt, không chờ nhịp bắn. Lôi Thuấn được dùng trước.`,
    "• Giữ chuột hoặc tự động bắn: vẫn ra đạn thường, không tốn lượt.")},
  {ids: STORM_SKILLS, cooldownMs: 0, name: "Đại Lôi Độn", description: lines(
    SKILL + " · " + ENERGY,
    "Dồn các lượt Lôi Kích thành một trận sét lớn đánh xuống chỗ con trỏ.",
    "",
    head("ĐẠI LÔI ĐỘN", "ff2340"),
    `• ${key("Bấm Space")}: gây ${DAMAGE} trong vùng sét, tầm ${n("600")}.`,
    `• ${n("25%")} làm choáng ${n("0,5 giây")}.`,
    "",
    head("CÀNG NHIỀU LƯỢT CÀNG MẠNH"),
    `     ${n("5")} lượt: #EN_315%_ER# · bán kính ${n("228")}`,
    `   ${n("10")} lượt: #EN_360%_ER# · bán kính ${n("288")}`,
    `   ${n("15")} lượt: #EN_432%_ER# · bán kính ${n("346")}`,
    `   ${n("20")} lượt: #EN_518%_ER# · bán kính ${n("415")}`,
    `• Lượt lẻ được giữ lại. Ví dụ có ${n("13")} lượt: dùng ${n("10")}, còn ${n("3")}.`,
    "• Tung xong, Space trở lại Thần Uy, hồi chiêu Thần Uy không đổi.",
    "",
    cost("Không hồi chiêu · Không tốn Chakra"))},
];

function patch(map, suffix, fields) {
  if (!map) return;
  for (const text of texts) for (const id of text.ids) {
    const row = map[id + suffix];
    if (row && typeof row === "object") map[id + suffix] = {...row, ...fields(text)};
  }
}
const withName = (text, key, fields) => text.name ? {...fields, [key]: text.name} : fields;
const withCooldown = (text, key, fields) => text.cooldownMs == null ? fields : {...fields, [key]: text.cooldownMs};
function patchSkillText(map) {
  if (!map) return;
  for (const id of [SHOCK_SKILL, ...STORM_SKILLS]) map[id] ??= {skillId: id, level: 1, mpCost: 0};
  patch(map, "", text => withName(text, "name", withCooldown(text, "cooldownMs", {description: text.description})));
}

export function installKakashiBattle(catalog) {
  const {skills, buffs} = catalog ?? {};
  if (!skills?.[BLINK_SKILL] || !skills[330301] || !buffs?.[BLINK_BUFF]) return catalog;
  const instant = {iCoolTime: 0, iMpCost: null, iReadyEffect: null, iReadyTime: null, nSingBreakType: null};
  // The point class (iSType 1) keeps the cursor aim for auto-fire while shocks are held.
  skills[SHOCK_SKILL] = {...skills[BLINK_SKILL], ...instant, nId: SHOCK_SKILL, fEffect: null, iRange: 480, iSelectRange: 120};
  for (const id of STORM_SKILLS) skills[id] = {...skills[330301], ...instant, nId: id, fEffect: null,
    iSType: 1, iSRangeType: 0, bbCircle: true, iRange: 600, iSelectRange: STORM_RADIUS[id],
    szIconPath1: "icon_storm.png", resources: {...skills[330301].resources, szIconPath1: kakashiIcons.storm}};
  // R's row covers the dash and its hit (330411); only R itself has a cooldown.
  patch(skills, "", text => withName(text, "szName", withCooldown(text, "iCoolTime",
    {szDesc: text.description, szDesc2: plain(text.description)})));
  patchSkillText(catalog.modePresentation?.skillText);

  const counter = {iStackCount: 20, isShow: 1, hudVisible: true, hudStackCountVisible: true};
  const icon = asset => ({szBuffIcon: asset.logical.split("/").at(-1), resources: {szBuffIcon: asset}});
  for (const id of [BLINK_BUFF, 470111]) if (buffs[id]) buffs[id] = {...buffs[id], ...counter,
    ...icon(id === BLINK_BUFF ? kakashiIcons.blink : kakashiPinkIcons.blink),
    iPersistTime: 3000, hudHideExistTime: false, szBuffName: "Lôi Thuấn",
    szBuffDesc: "Bấm chuột để dịch chuyển và phóng sét quanh mình. Sau 3 giây chưa dùng thì đổi thành Lôi Kích."};
  buffs[SHOCK_BUFF] = {nBuffId: SHOCK_BUFF, iAspect: 1, iBuffLayer: null, iUseNum: -1, nEffectType: 0,
    nBuffShowType: null, szBuffSwf: null, ...counter, ...icon(kakashiIcons.shock), bbSkinIcons: {[PINK]: kakashiPinkIcons.shock},
    iPersistTime: -1, hudHideExistTime: true, canonicalNativeBuffIds: [SHOCK_BUFF], szBuffName: "Lôi Kích",
    szBuffDesc: "Bấm chuột để gọi sét xuống chỗ con trỏ và hút máu. Đủ 5 lượt, Space đổi thành Đại Lôi Độn."};
  // Drawn by drawTomoe and hidden from the buff bar.
  for (const [id, name] of [[MARK_BUFF, "Bị sao chép"], [HOLD_BUFF, "Sharingan"], [CANCEL_BUFF, "Hủy sao chép"], [DRAIN_BUFF, "Bị hút máu"]]) buffs[id] = {nBuffId: id, iAspect: 0,
    iBuffLayer: null, iUseNum: -1, nEffectType: 0, nBuffShowType: null, szBuffSwf: null, iStackCount: id === HOLD_BUFF ? 4 : id === MARK_BUFF ? 3 : 1, isShow: null,
    iPersistTime: {[CANCEL_BUFF]: 800, [DRAIN_BUFF]: 500}[id] ?? -1, hudVisible: false, hudHideExistTime: true, hudStackCountVisible: false, resources: {},
    canonicalNativeBuffIds: [id], szBuffName: name, szBuffDesc: name};
  for (const id of [STUN_BUFF, 470145]) if (buffs[id]) buffs[id] = {...buffs[id], iPersistTime: 500, resources: {
    szBuffIcon: (id === STUN_BUFF ? kakashiIcons : kakashiPinkIcons).stun, szBuffSwf: sheet(STUN, id === STUN_BUFF ? 383 : PINK)},
    szBuffName: "Lôi Độn", szBuffDesc: "Bị choáng 0,5 giây."};
  installArt(catalog);
  registerRuntime(catalog);
  return catalog;
}

export function installKakashiUI(ui) {
  if (ui?.hud?.skills) {
    const row = (id, asset) => ui.hud.skills[id] =
      {nId: id, szIconPath1: asset.logical.split("/").at(-1), logical: asset.logical, asset};
    for (const id of STORM_SKILLS) row(id, kakashiIcons.storm);
    row(SHOCK_SKILL, kakashiIcons.shock);
    row(BLINK_SKILL, kakashiIcons.blink);
    row(470141, kakashiPinkIcons.blink);
    ui.hud.kakashiPink = Object.fromEntries([[SHOCK_SKILL, kakashiPinkIcons.shock],
      ...STORM_SKILLS.map(id => [id, kakashiPinkIcons.storm])]);
  }
  for (const icon of [...Object.values(kakashiIcons), ...Object.values(kakashiPinkIcons)]) ui?.resources?.set?.(icon.logical, icon);
  patch(ui?.garage?.skills, ":1", text => withName(text, "name", withCooldown(text, "cooldownMs", {
    description: text.description, description2: plain(text.description),
    nativeDescription: plain(text.description), nativeDescription2: plain(text.description)})));
  patchSkillText(ui?.modes?.skillText);
  return ui;
}
