const CONTROL = {
  30: "Choáng / hất tung", 35: "Khóa kỹ năng", 36: "Định thân", 39: "Khống chế",
  62: "Mê hoặc", 66: "Khóa chiêu", 88: "Khống chế", 201: "Làm chậm",
};
const SKILL_KEYS = {1: "Chiêu E", 2: "Chiêu Space", 3: "Nội tại", 4: "Chiêu bổ trợ", 10: "Chiêu R"};
const ATTACK_ICON = new URL("../assets_m7/bitmaps/battleui_51_2f137bf1075f.png", import.meta.url).href;
const CHINESE = /[\u3400-\u9fff]/; // Some original rows were never translated.
const HP = new Intl.NumberFormat("vi-VN", {maximumFractionDigits: 1});

function node(tag, className, text) {
  const item = document.createElement(tag);
  item.className = className;
  if (text != null) item.textContent = text;
  return item;
}

function button(text, className = "battle-insight-button") {
  const item = node("button", className, text);
  item.type = "button";
  return item;
}

function plain(text) {
  return String(text ?? "").replace(/#ENTER#/g, "\n").replace(/#COLOR_[^_]*_|_END#|<[^>]*>/g, "")
    .replace(/#(?:PH|EN)_([^#]*?)_(?:IC|ER)#/g, "$1").trim();
}

// The server names a skill by its basic number; a skin can have its own row for the same skill.
function wornSkill(catalog, actor, skill) {
  return catalog?.dependencyManifests?.tanks?.[actor?.tankId]?.skins?.[actor?.externalId]
    ?.presentationRemap?.skill?.[skill] ?? skill;
}

function firstName(...names) {
  return names.map(plain).find(name => name && !CHINESE.test(name)) || "";
}

// What the player knows the hit by: its skill, "Đòn thường" for the basic attack.
function skillInfo(row, catalog, actor) {
  const [, , , skill, projectile, slot, , , reflected] = row;
  if (reflected) return {title: "Phản sát thương", detail: ""};
  if (slot === 0) return {title: "Đòn thường", detail: ""};
  const worn = wornSkill(catalog, actor, skill);
  const texts = catalog?.modePresentation?.skillText;
  const main = catalog?.skills?.[skill];
  const bullet = catalog?.bullets?.[projectile];
  const title = firstName(texts?.[worn]?.name, texts?.[skill]?.name, catalog?.skills?.[worn]?.szName, main?.szName,
    bullet?.szName) || SKILL_KEYS[slot] || (skill ? "Kỹ năng" : projectile ? "Đòn đánh" : "Sát thương khác");
  const detail = plain(texts?.[worn]?.description || texts?.[skill]?.description || main?.szDesc || main?.szDesc2 || bullet?.szDesc);
  return {title, detail: CHINESE.test(detail) ? "" : detail};
}

function controlTitle(buff, effect, catalog) {
  const status = catalog?.buffs?.[buff];
  return buff === 357402 ? "Choáng" : CONTROL[effect] || firstName(status?.szBuffName, status?.name) || "Hiệu ứng khống chế";
}

// Whole numbers that add up to `total`: the largest remainders take what rounding leaves over.
function wholeParts(values, total) {
  const sum = values.reduce((a, b) => a + b, 0);
  if (!(sum > 0)) return values.map(() => 0);
  const exact = values.map(value => value * total / sum);
  const parts = exact.map(Math.floor);
  const order = exact.map((value, i) => i).sort((a, b) => (exact[b] - parts[b]) - (exact[a] - parts[a]));
  for (let left = total - parts.reduce((a, b) => a + b, 0), i = 0; left > 0; left--, i++) parts[order[i]]++;
  return parts;
}

// The recap packet as a list of attackers, strongest first. Every tank has its skills below it; towers, minions
// and the map share one group. hp and share are whole numbers that add up to the HP really lost and to 100%.
export function recapGroups(recap, catalog, actors) {
  const groups = new Map();
  const find = (id, name, tankId) => {
    // Object numbers below 1 << 26 are tanks, players and bots alike.
    const tank = id > 0 && id >>> 26 === 0;
    const key = tank ? id : "other";
    if (!groups.has(key)) {
      const actor = tank ? {tankId, ...actors?.[id]} : null;
      groups.set(key, {id: tank ? id : 0, tank, actor, amount: 0, rows: new Map(),
        name: tank ? name || actor.name || "Người chơi" : "Trụ, lính và bản đồ",
        tankName: tank ? plain(catalog?.tanks?.[actor.tankId]?.name) : ""});
    }
    return groups.get(key);
  };
  const line = source => {
    const [id, name, tankId, skill, , slot, , , reflected] = source;
    const group = find(id, name, tankId);
    const info = group.tank ? skillInfo(source, catalog, group.actor)
      : {title: plain(name).replace(/\s*\([^)]*\).*$/, "") || "Môi trường", detail: ""};
    const key = group.tank ? (reflected ? "reflected" : slot + ":" + info.title) : info.title;
    if (!group.rows.has(key)) {
      group.rows.set(key, {...info, skill: group.tank && !reflected && slot !== 0 ? skill : 0,
        slot: reflected ? -1 : slot, amount: 0, count: 0, since: Infinity, controls: []});
    }
    return [group, group.rows.get(key)];
  };
  for (const entry of recap.damage || []) {
    const [amount, count, since] = entry.slice(9);
    const [group, row] = line(entry);
    group.amount += amount;
    row.amount += amount;
    row.count += count;
    row.since = Math.min(row.since, since);
  }
  for (const entry of recap.control || []) {
    const [buff, effect, duration, count, since] = entry.slice(9);
    const [, row] = line(entry);
    const title = controlTitle(buff, effect, catalog);
    const same = row.controls.find(control => control.title === title);
    if (same) {
      same.duration = same.duration < 0 || duration < 0 ? -1 : Math.max(same.duration, duration);
      same.count += count;
    } else row.controls.push({title, duration, count});
    if (!row.count) row.since = Math.min(row.since, since);
  }
  const list = [...groups.values()];
  const known = list.reduce((sum, group) => sum + group.amount, 0);
  const total = Math.max(recap.total || 0, known);
  if (total > known) { // The server only sends the 64 largest sources.
    const group = find(0);
    group.amount += total - known;
    group.rows.set("rest", {title: "Sát thương khác", detail: "", skill: 0, slot: -1, amount: total - known,
      count: 0, since: Infinity, controls: []});
    if (!list.includes(group)) list.push(group);
  }
  list.sort((a, b) => b.amount - a.amount);
  const hp = wholeParts(list.map(group => group.amount), Math.round(total / 1000));
  const share = wholeParts(list.map(group => group.amount), 100);
  list.forEach((group, i) => {
    group.hp = hp[i];
    group.share = share[i];
    group.rows = [...group.rows.values()].sort((a, b) => b.amount - a.amount);
    const parts = wholeParts(group.rows.map(row => row.amount), group.hp);
    group.rows.forEach((row, j) => { row.hp = parts[j]; });
  });
  return {hp: Math.round(total / 1000), groups: list};
}

function picture(url, fallback) {
  const frame = node("span", "bi-picture", fallback);
  frame.setAttribute("aria-hidden", "true");
  if (Array.isArray(url)) {
    const canvas = node("span", "bi-portrait");
    frame.replaceChildren(canvas);
    for (const layer of url) {
      const view = node("span", "bi-layer");
      Object.assign(view.style, {
        left: layer.left + "px", top: layer.top + "px",
        width: layer.width + "px", height: layer.height + "px",
        backgroundImage: 'url("' + layer.url + '")',
        backgroundPosition: layer.backgroundX + "px " + layer.backgroundY + "px",
        backgroundSize: layer.backgroundWidth && layer.backgroundHeight
          ? layer.backgroundWidth + "px " + layer.backgroundHeight + "px" : "auto",
      });
      canvas.append(view);
    }
  } else if (url) {
    const img = node("img", "");
    img.alt = "";
    img.onerror = () => { frame.textContent = fallback; };
    img.src = url;
    frame.replaceChildren(img);
  }
  return frame;
}

function meter(value, max) {
  const track = node("span", "bi-track");
  const fill = node("span", "");
  fill.style.width = (max > 0 ? Math.min(100, value * 100 / max) : 0) + "%";
  track.setAttribute("aria-hidden", "true");
  track.append(fill);
  return track;
}

export function scoreboardRows(scene) {
  const actors = Object.values(scene.actors || {});
  const roster = new Map(actors.map(actor => [actor.accountId, actor]));
  for (const character of scene.characters || []) {
    const live = roster.get(character.accountId);
    roster.set(character.accountId, {...character, ...live, camp: live?.camp || character.camp});
  }
  return Array.from(roster.values()).filter(actor => actor.accountId > 0).map(actor => {
    const {accountId, name, tankId, externalId, tankLevel, camp} = actor;
    const stats = scene.stats?.[accountId]?.stats;
    const own = accountId === scene.selfAccountId;
    const personal = own ? scene.selfKda : null;
    // 16 and 17: points for support and MVP, counted by honors.py on the server.
    return {accountId, objectId: actor.objectId ?? accountId, damage: stats?.[6] ?? 0, support: stats?.[16] ?? 0, mvp: stats?.[17] ?? 0, name: name || "Người chơi", camp, tankId, externalId, tankLevel, own,
      scores: [stats?.[1] ?? personal?.kills ?? 0, stats?.[0] ?? personal?.deaths ?? 0, stats?.[3] ?? personal?.assists ?? 0]};
  }).sort((a, b) => a.camp - b.camp);
}

// The medals of the original game, with what they say in the KDA table.
export const MEDALS = [
  {kind: "kda", label: "MVP tạm thời"},
  {kind: "kill", label: "Hạ gục nhiều nhất"},
  {kind: "assist", label: "Hỗ trợ tốt nhất"},
].map(medal => ({...medal, url: new URL("../assets_m86/postmatch/medal_" + medal.kind + ".png", import.meta.url).href}));

// MVP comes from the leading team, or from both when tied. Kills exclude robots (stats[2]).
// On a tie the medal stays with its holder; without one, the tie-breaks of honors.medals count.
export function liveHonors(rows, scores, holders = []) {
  const lead = (scores?.camp1 ?? 0) - (scores?.camp2 ?? 0);
  const best = (value, holder, camp = 0) => {
    let winner = null, high = 0;
    for (const row of rows) {
      if (camp && row.camp !== camp) continue;
      const score = value(row);
      if (score > high || (winner && score === high && winner.objectId !== holder && (row.objectId === holder ||
          row.damage > winner.damage || (row.damage === winner.damage && row.objectId < winner.objectId)))) {
        high = score;
        winner = row;
      }
    }
    return winner;
  };
  return [
    best(row => row.mvp, holders[0], lead > 0 ? 1 : lead < 0 ? 2 : 0),
    best(row => row.scores[0], holders[1]),
    best(row => row.support, holders[2]),
  ];
}

function playerName(row) {
  const name = node("span", "bi-name", row.name);
  name.title = row.name;
  const label = node("span", "bi-player");
  label.append(name);
  if (row.own) label.append(node("small", "", "Bạn"));
  return label;
}

// Slots 6, 7 and 15 are disjoint (tanks/PvE, structures, other units and summons).
export function combatTotals(stats = []) {
  return [(stats[6] || 0) + (stats[7] || 0) + (stats[15] || 0), stats[14] || 0, stats[13] || 0];
}

const METRICS = ["Sát thương gây ra", "HP hồi phục", "Sát thương chống chịu"];

export function addResultStats(stage, model) {
  if (model.soloPve) {
    const summary = node("div", "bi-pve-stats");
    combatTotals(model.soloPve.self.stats).forEach((value, i) => {
      const cell = node("span", "", METRICS[i]);
      cell.append(node("strong", "", HP.format(value)));
      summary.append(cell);
    });
    stage.append(summary);
    return;
  }
  const toggle = button("Thống kê", "bi-results-toggle");
  toggle.dataset.testid = "postmatch-stats";
  toggle.setAttribute("aria-expanded", "false");
  const panel = node("section", "bi-results");
  panel.hidden = true;
  const head = node("div", "bi-results-line bi-results-heading");
  for (const title of ["Người chơi", ...METRICS]) head.append(node("strong", "", title));
  const board = node("div", "bi-results-board");
  panel.append(head, board);
  const teams = [model.teams.own, model.teams.enemy].map(team => team.map(player => ({
    name: player.name, own: player.accountId === model.selfAccountId, values: combatTotals(player.stats),
  })));
  const max = METRICS.map((_, i) => Math.max(0, ...teams.flat().map(row => row.values[i])));
  teams.forEach((rows, team) => {
    if (!rows.length) return;
    const group = node("div", team ? "bi-red" : "bi-blue");
    const totals = node("div", "bi-results-line bi-team-total");
    totals.append(node("strong", "", team ? "Tổng đội đối thủ" : "Tổng đội bạn"));
    METRICS.forEach((_, i) => totals.append(node("strong", "", HP.format(rows.reduce((n, row) => n + row.values[i], 0)))));
    group.append(totals);
    for (const row of rows) {
      const line = node("div", "bi-results-line" + (row.own ? " bi-self" : ""));
      line.append(playerName(row));
      row.values.forEach((value, i) => {
        const metric = node("span", "bi-metric");
        metric.append(meter(value, max[i]), node("b", "", HP.format(value)));
        line.append(metric);
      });
      group.append(line);
    }
    board.append(group);
  });
  toggle.onclick = () => {
    panel.hidden = !panel.hidden;
    toggle.textContent = panel.hidden ? "Thống kê" : "Kết quả";
    toggle.setAttribute("aria-expanded", String(!panel.hidden));
  };
  stage.append(panel, toggle);
}

export class BattleInsights {
  constructor(host, input, isActive) {
    this.host = host;
    this.input = input;
    this.isActive = isActive;
    this.root = node("div", "battle-insights");
    this.root.hidden = true;
    const actions = node("div", "battle-insight-actions");
    this.kda = button("KDA · Tab");
    this.recap = button("Tử trận");
    this.recap.hidden = true;
    this.kda.onclick = () => this.toggle("kda");
    this.recap.onclick = () => this.toggle("recap");
    actions.append(this.kda, this.recap);
    this.holders = []; // Who wears each of MEDALS now: object numbers, drawn beside their HP bars.
    this.backdrop = node("div", "battle-insight-backdrop");
    this.backdrop.hidden = true;
    this.backdrop.addEventListener("click", event => {
      if (event.target === this.backdrop) this.close();
    });
    const panel = node("section", "battle-insight-panel");
    panel.setAttribute("aria-labelledby", "battle-insight-heading");
    const header = node("header", "battle-insight-header");
    this.title = node("h2", "battle-insight-title");
    this.title.id = "battle-insight-heading";
    const close = button("", "bi-close");
    close.setAttribute("aria-label", "Đóng");
    close.onclick = () => this.close();
    header.append(this.title, close);
    this.content = node("div", "battle-insight-content");
    this.content.addEventListener("scroll", () => this.hideTooltip());
    panel.append(header, this.content);
    this.backdrop.append(panel);
    this.tooltip = node("div", "battle-insight-tooltip");
    this.tooltip.id = "battle-insight-tooltip";
    this.tooltip.setAttribute("role", "tooltip");
    this.tooltip.hidden = true;
    this.root.append(actions, this.backdrop, this.tooltip);
    host.append(this.root);
    host.ownerDocument.defaultView.addEventListener("keydown", event => this.onKey(event), true);
  }

  onKey(event) {
    if (!this.isActive() || this.root.hidden || event.defaultPrevented) return;
    if (event.target?.closest?.("input, textarea, select, [contenteditable], [aria-modal=true], [role=dialog]")) return;
    if (event.key === "Escape" && this.mode) {
      event.preventDefault();
      event.stopImmediatePropagation();
      this.close();
      return;
    }
    if (event.key !== "Tab" || event.shiftKey || event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.target?.closest?.(".battle-insight-backdrop")) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (!event.repeat) this.toggle("kda");
  }

  update(scene, catalog, hud, icon) {
    this.hud = hud;
    this.icon = icon;
    if (scene !== this.scene) {
      this.close(false);
      this.scene = scene;
      this.nextHonors = 0;
      this.holders = [];
    }
    this.catalog = catalog;
    this.root.hidden = !scene || !!scene.result || !this.isActive();
    this.recap.hidden = !scene?.deathRecap;
    this.recap.classList.toggle("has-new-recap", !!scene?.deathRecap && scene.deathRecap !== this.reviewed);
    if (!this.root.hidden && performance.now() >= this.nextHonors) {
      this.nextHonors = performance.now() + 250;
      const rows = scoreboardRows(scene);
      const own = rows.find(row => row.own);
      const kda = own ? own.scores.join(" / ") : "KDA";
      const label = kda + " · Tab";
      if (this.kda.textContent !== label) this.kda.textContent = label;
      this.holders = rows.length < 2 ? []
        : liveHonors(rows, scene.scores, this.holders).map(row => row?.objectId);
    }
    if (this.root.hidden) this.close(false);
    else if (this.mode === "kda") this.renderKda();
    else if (this.mode === "recap" && this.reviewed !== scene.deathRecap) this.renderRecap();
  }

  medals(objectId) {
    return MEDALS.filter((medal, i) => this.holders[i] === objectId);
  }

  toggle(mode) {
    if (this.mode === mode) return this.close();
    this.input.releaseAll();
    this.mode = mode;
    this.backdrop.hidden = false;
    this.hideTooltip();
    this.kdaSignature = null;
    this.backdrop.dataset.mode = mode;
    this.content.scrollTop = 0;
    this.title.textContent = mode === "kda" ? "Bảng KDA" : "Chi tiết tử trận";
    this.kda.setAttribute("aria-expanded", String(mode === "kda"));
    this.recap.setAttribute("aria-expanded", String(mode === "recap"));
    if (mode === "kda") this.renderKda();
    else this.renderRecap();
  }

  close(resume = true) {
    if (!this.mode) return;
    this.mode = null;
    this.backdrop.hidden = true;
    this.hideTooltip();
    this.kda.setAttribute("aria-expanded", "false");
    this.recap.setAttribute("aria-expanded", "false");
    if (resume) this.input.activate();
  }

  renderKda() {
    if (!this.scene) return;
    const rows = scoreboardRows(this.scene);
    const signature = JSON.stringify([rows, this.holders]);
    if (signature === this.kdaSignature) return;
    this.kdaSignature = signature;
    const board = node("div", "bi-board");
    const self = rows.find(row => row.own);
    for (const camp of new Set(rows.map(row => row.camp))) {
      const members = rows.filter(row => row.camp === camp);
      const team = node("section", camp === 2 ? "bi-red" : "bi-blue");
      const ribbon = node("div", "bi-ribbon");
      const teamName = self ? (camp === self.camp ? "Đội bạn" : "Đối thủ") : "Đội " + camp;
      ribbon.append(node("strong", "", teamName), node("span", "", "Hạ gục"),
        node("b", "", members.reduce((sum, row) => sum + row.scores[0], 0)));
      const table = node("table", "battle-kda-table");
      const head = table.createTHead().insertRow();
      for (const label of ["Người chơi", "Hạ gục", "Tử trận", "Hỗ trợ"]) head.append(node("th", "", label));
      const body = table.createTBody();
      for (const row of members) {
        const tr = body.insertRow();
        if (row.own) tr.className = "bi-self";
        const player = node("th", "");
        const tank = this.catalog?.tanks?.[row.tankId];
        const identity = node("div", "bi-identity");
        const text = node("div", "");
        const label = playerName(row);
        for (const medal of this.medals(row.objectId)) {
          const img = node("img", "bi-medal");
          img.src = medal.url;
          img.alt = img.title = medal.label;
          label.append(img);
        }
        text.append(label);
        if (tank?.name) text.append(node("span", "bi-tank", tank.name));
        identity.append(picture(this.icon?.(this.catalog, this.hud, row), row.name[0]), text);
        player.append(identity);
        tr.append(player);
        for (const tally of row.scores) tr.insertCell().textContent = tally;
      }
      team.append(ribbon, table);
      board.append(team);
    }
    const legend = node("div", "bi-legend");
    for (const medal of MEDALS) {
      const item = node("span", "");
      const img = node("img", "bi-medal");
      img.src = medal.url;
      img.alt = "";
      item.append(img, node("span", "", medal.label));
      legend.append(item);
    }
    this.content.replaceChildren(board, legend);
  }

  renderRecap() {
    const recap = this.scene?.deathRecap;
    if (!recap) return;
    this.hideTooltip();
    this.reviewed = recap;
    this.recap.classList.remove("has-new-recap");
    const {hp, groups} = recapGroups(recap, this.catalog, this.scene.actors);
    const total = node("div", "battle-recap-total");
    total.append(node("strong", "", HP.format(hp) + " HP đã mất"),
      node("span", "", (recap.windowMs || 10000) / 1000 + " giây trước khi tử trận"));
    if (!recap.control.length) total.append(node("span", "", "Không bị khống chế"));
    const list = node("div", "battle-recap-groups" + (groups.length > 1 ? "" : " bi-single"));
    if (!groups.length) list.append(node("p", "battle-recap-empty", "Không ghi nhận sát thương"));
    const strongest = Math.max(0, ...groups.flatMap(group => group.rows.map(row => row.amount)));
    for (const group of groups) {
      const section = node("section", "battle-recap-group" + (group.tank ? "" : " bi-other"));
      const head = node("header", "battle-recap-source");
      const who = node("div", "");
      const own = group.tank && group.actor.accountId === this.scene.selfAccountId;
      who.append(playerName({name: group.name, own}));
      if (group.tankName) who.append(node("span", "bi-tank", group.tankName));
      head.append(picture(group.tank ? this.icon?.(this.catalog, this.hud, group.actor) : ATTACK_ICON, group.name[0]), who);
      if (group.amount) {
        const sum = node("div", "battle-recap-sum");
        sum.append(node("strong", "", HP.format(group.hp) + " HP"), node("span", "", group.share + "%"));
        head.append(sum);
      }
      section.append(head);
      for (const row of group.rows) section.append(this.recapRow(group, row, strongest));
      list.append(section);
    }
    this.content.replaceChildren(total, list);
  }

  recapRow(group, row, strongest) {
    const entry = node(row.detail ? "button" : "div", "battle-recap-row");
    const url = row.skill ? this.icon?.(this.catalog, this.hud, group.actor, row.skill) : ATTACK_ICON;
    const text = node("span", "battle-recap-skill");
    text.append(node("strong", "", row.title));
    const facts = node("span", "battle-recap-facts");
    if (row.count) facts.append(node("span", "", row.count + " lần trúng"));
    if (Number.isFinite(row.since)) {
      facts.append(node("span", "", row.since === 0 ? "Lúc tử trận" : "Trước " + HP.format(Math.max(0.1, row.since / 1000)) + " giây"));
    }
    for (const control of row.controls) {
      const tag = node("span", "battle-recap-control");
      tag.append(node("span", "", control.title),
        node("span", "", control.duration < 0 ? "Duy trì" : HP.format(control.duration / 1000) + " giây"));
      if (control.count > 1) tag.append(node("span", "", "×" + control.count));
      facts.append(tag);
    }
    text.append(facts);
    entry.append(picture(url, row.title[0]), text, node("strong", "battle-recap-value", row.amount ? HP.format(row.hp) + " HP" : "–"));
    if (row.amount) entry.append(meter(row.amount, strongest));
    if (row.detail) {
      entry.type = "button";
      entry.onmouseenter = entry.onfocus = entry.onclick = () => this.showTooltip(entry, row);
      entry.onmouseleave = entry.onblur = () => this.hideTooltip();
    }
    return entry;
  }

  showTooltip(anchor, info) {
    this.hideTooltip();
    this.tooltipAnchor = anchor;
    anchor.setAttribute("aria-describedby", this.tooltip.id);
    this.tooltip.replaceChildren(node("strong", "", info.title), node("p", "", info.detail));
    this.tooltip.hidden = false;
    const host = this.host.getBoundingClientRect();
    const box = anchor.getBoundingClientRect();
    const pop = this.tooltip.getBoundingClientRect();
    const x = Math.max(8, Math.min(box.left - host.left, host.width - pop.width - 8));
    const below = box.bottom - host.top + 6;
    const y = below + pop.height <= host.height ? below : Math.max(8, box.top - host.top - pop.height - 6);
    this.tooltip.style.left = x + "px";
    this.tooltip.style.top = y + "px";
  }

  hideTooltip() {
    this.tooltipAnchor?.removeAttribute("aria-describedby");
    this.tooltipAnchor = null;
    this.tooltip.hidden = true;
  }
}
