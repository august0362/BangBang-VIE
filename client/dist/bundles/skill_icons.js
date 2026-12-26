// Pictures for skill buttons whose original row only has the 1x1 transparent
// "offline_empty_skill.png": second presses, transformed forms and passives.
// Only empty rows are filled, always with a picture another skill already has.
const EMPTY = /(?:^|\/)offline_empty_skill\.png(?:[?#]|$)/;

// The R button of these tanks holds the active and the passive skill ("Skill bao gồm hiệu quả
// chủ động và bị động"), so an empty passive takes the picture of its own tank's or skin's R
// (…401). A few passives show the buff of another button instead: E …201, Space …301.
const PASSIVES = {
  401: [323101, 323111, 333101, 350101, 465101, 466101, 358911, 358931, 490911, 490931, 359101, 491101, 492101,
    367101, 607101, 370100, 370101, 371101, 612101, 372101, 373101, 615101, 374101, 674101, 375101, 375102, 675101,
    376101, 676101, 377101, 677101, 378101, 678101, 379101, 380101, 386101, 387101, 609101, 389101, 390101, 391101,
    416101, 606101, 451101, 452101, 651101],
  301: [314101, 616101, 914101, 329101, 613101, 338401, 413401, 457401, 343101, 449101, 473101, 368101, 608101],
  201: [322101, 443101, 444101, 458101],
};
const SAME = {
  // Skins without the picture their base tank has: Zoro, Dracula, Ngộ Không.
  467101: 351101, 468101: 351101, 469101: 332101, 611101: 310101,
  // Thiên Thần: R is number 101, and the fallen form has its own set of numbers.
  336401: 336101, 336501: 336101, 336601: 336201, 336701: 336301,
  410401: 410101, 410501: 410101, 410601: 410201, 410701: 410301,
  // Forms on E or R numbered apart: Thủy Tinh, Natsu, Optimus.
  478501: 478201, 603501: 603201, 603601: 603301, 819012: 819031, 819013: 819031,
  // Unreleased skins: Magneto, Bọt Biển and one whose tank is unknown (shield skills like Captain's).
  614101: 372401, 614201: 372201, 614301: 372301, 614401: 372401, 319501: 319101, 319601: 319201, 319701: 319301,
  479101: 323401, 479201: 323201, 479301: 323301,
  // Cầu Lửa mode, Q and Space: normal, giant, triple, super, rapid; reflect, shock wave.
  1040061: 380201, 1040071: 380301, 1040081: 350401, 1040091: 377401, 1040101: 380401,
  1040161: 323401, 1040181: 353201,
};
for (const [skill, ids] of Object.entries(PASSIVES)) for (const id of ids)
  SAME[id] = Math.floor(id / 1000) * 1000 + Number(skill);

const blockOf = id => Math.floor(id / 100);
// Numbers of one button share the hundreds: 387231 is the second press of 387201. Two tanks keep
// all buttons in one block (334021, 334031...), so the same tens come first.
function nearest(id, block) {
  const tens = Math.floor(id / 10);
  return block.find(other => Math.floor(other / 10) === tens) ?? block.find(other => other % 100 === 1) ?? block[0];
}

// has(id): the skill has a real picture. copy(id, from): give it the one of `from`.
function fill(ids, has, copy) {
  for (const [id, from] of Object.entries(SAME)) if (!has(id) && has(from)) copy(Number(id), from);
  const blocks = new Map();
  for (const id of [...ids].sort((a, b) => a - b)) {
    if (id < 300000 || id > 999999) continue; // tank skills only
    if (!blocks.has(blockOf(id))) blocks.set(blockOf(id), {real: [], empty: []});
    blocks.get(blockOf(id))[has(id) ? "real" : "empty"].push(id);
  }
  for (const {real, empty} of blocks.values()) if (real.length) for (const id of empty) copy(id, nearest(id, real));
}

// ui.hud: rows by skill id, for the battle. ui.garage: rows by "id:level", for the menus.
// Runs last: the catalogs check the hashes of their empty rows while they load.
export function installSkillIcons(ui) {
  const hud = ui?.hud?.skills, garage = ui?.garage?.skills;
  if (hud) {
    const has = id => {
      const {asset, logical} = hud[id] ?? {};
      return !!asset?.url && asset.exists !== false && !EMPTY.test(logical ?? asset.url);
    };
    fill(Object.keys(hud).map(Number), has, (id, from) => {
      const {szIconPath1, logical, asset} = hud[from];
      hud[id] = {...hud[id], nId: id, szIconPath1, logical, asset};
    });
  }
  if (garage) {
    const levels = new Map();
    for (const key of Object.keys(garage)) {
      const id = parseInt(key, 10);
      if (!levels.has(id)) levels.set(id, []);
      levels.get(id).push(garage[key]);
    }
    const icon = id => levels.get(Number(id))?.map(row => row.icon).find(name => name && !EMPTY.test(name));
    fill([...levels.keys()], id => !levels.has(Number(id)) || !!icon(id), (id, from) => {
      const name = icon(from);
      if (name) for (const row of levels.get(id)) if (!row.icon || EMPTY.test(row.icon)) row.icon = name;
    });
  }
  return ui;
}

// A tank without R shows its passive in that place, but the server only sends the skills that can
// be cast. This stands in for the missing one, so the button gets its picture and its text.
export function passiveSkill(catalog, actor) {
  const base = Number(catalog?.tanks?.[actor?.tankId]?.base?.nSkill3);
  if (!base) return null;
  const skin = catalog.dependencyManifests?.tanks?.[actor.tankId]?.skins?.[actor.externalId];
  return {skillId: Number(skin?.presentationRemap?.skill?.[base] ?? base), slot: 3, count: -1,
    remainingMs: 0, nextChargeRemainingMs: 0, ready: false};
}
