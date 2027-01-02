// In-match levels only. The page supplies BattleExpTemplate_table.xml (mode 1).
const maps = new Set([12, 14, 50, 169, 174]);
const raw = globalThis.document?.querySelector?.('meta[name="bb-battle-exp"]')?.content;
const costs = raw?.startsWith("[") ? JSON.parse(raw) : [];

export function tankLabel(name, actor, state) {
  return name && maps.has(Number(state.mapId)) && state.actors[actor.objectId] === actor
    ? `[${actor.battleLevel || 1}] ${name}` : name;
}

export function updateProgress(hud, actor, state) {
  if (!maps.has(Number(state.mapId)) || !costs.length) {
    if (hud.progress) hud.progress.root.hidden = true;
    return;
  }
  if (!hud.progress) {
    const root = hud.make("div", "bb-exp", hud.info);
    const level = hud.make("span", "bb-exp-level", root);
    const track = hud.make("div", "bb-exp-track", root);
    const fill = hud.make("div", "bb-exp-fill", track);
    const label = hud.make("span", "bb-exp-label", track);
    hud.progress = {root, level, fill, label};
  }
  const {root, level, fill, label} = hud.progress;
  root.hidden = false;
  const rank = actor.battleLevel || 1, exp = actor.battleExp || 0;
  const key = rank + "/" + exp;
  if (key === hud.progress.key) return;
  hud.progress.key = key;
  const cost = costs[rank - 1];
  level.textContent = rank;
  fill.style.width = (cost ? Math.min(100, 100 * exp / cost) : 100) + "%";
  label.textContent = cost ? `EXP ${exp}/${cost}` : "EXP tối đa";
}

// Each 1595 is followed by a zero 1585, then the remainder. Keep the
// previous level until that first EXP packet so a rollover still adds up.
export function expChange(actor, packet, table = costs) {
  if (!actor) return {};
  const level = actor.battleLevel || 1, before = actor.expLevel ?? level;
  let gain = packet.currentExp - (actor.battleExp || 0);
  for (let rank = before; rank < level; rank++) gain += table[rank - 1] || 0;
  actor.battleExp = packet.currentExp;
  actor.expLevel = level;
  return {gain, promoted: level > before ? level : 0};
}

export function collectProgress(world, effects, state) {
  if (!maps.has(Number(state.mapId))) return;
  for (const {kind, packet, gain, promoted, receivedAt} of effects) {
    if (kind !== "battleExp" || !(gain > 0 || promoted)) continue;
    const list = world.expFloats ??= [];
    const {x, y, killHit} = packet;
    // A kill can award a nearby share and a last-hit bonus in one tick.
    let item = list.find(f => f.x === x && f.y === y && receivedAt - f.at < 120);
    if (!item) {
      item = {x, y, at: receivedAt, gain: 0, row: list.filter(f =>
        receivedAt - f.at < 500 && Math.abs(x - f.x) < 90 && Math.abs(y - f.y) < 48).length % 4};
      list.push(item);
    }
    item.gain += gain;
    item.kill ||= killHit;
    if (promoted) world.levelNotice = {level: promoted, at: receivedAt};
  }
}

function caption(world, text, color, x, y) {
  const key = color + text;
  let canvas = world.textures.get(key);
  if (!canvas) {
    canvas = document.createElement("canvas");
    canvas.width = 168;
    canvas.height = 32;
    const ctx = canvas.getContext("2d");
    ctx.font = "bold 19px Tahoma, Arial, sans-serif";
    ctx.textAlign = "center";
    ctx.lineJoin = "round";
    ctx.strokeStyle = "#132036";
    ctx.lineWidth = 4;
    ctx.fillStyle = color;
    ctx.strokeText(text, 84, 23);
    ctx.fillText(text, 84, 23);
    world.textures.set(key, canvas);
  }
  world.drawCanvas(canvas, x - 84, y - 16);
}

export function drawProgress(world, now, state, positionAt) {
  if (world.expFloats?.length) {
    world.expFloats = world.expFloats.filter(f => now - f.at < 1250);
    for (const f of world.expFloats) {
      if (f.gain > 0) caption(world, `+${f.gain} EXP`, f.kill ? "#ffdf52" : "#98f6ff",
        f.x, f.y - 44 - f.row * 24 - (now - f.at) * .05);
    }
  }
  const notice = world.levelNotice;
  if (!notice) return;
  if (now - notice.at >= 1600) {
    world.levelNotice = null;
    return;
  }
  const self = state.actors[state.selfObjectId];
  if (!self) return;
  const p = positionAt(self, now);
  caption(world, `Lên cấp ${notice.level}!`, "#fff693", p.x, p.y - 126 - (now - notice.at) * .016);
}
