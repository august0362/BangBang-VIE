const CONTROL = {
  30: "Choáng / hất tung", 35: "Khóa kỹ năng", 36: "Định thân", 39: "Khống chế",
  62: "Mê hoặc", 66: "Khóa chiêu", 88: "Khống chế", 201: "Làm chậm",
};
const ZHAOYUN_COMBO = [null, "Long Định", "Long Sát", "Long Khí"];
const SKILL_KEYS = {1: "Chiêu E", 2: "Chiêu Space", 4: "Chiêu bổ trợ", 10: "Chiêu R"};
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

function skillInfo(row, catalog, control) {
  const [, , , skill, projectile, slot, phase, , reflected, buff, effect] = row;
  const main = catalog?.skills?.[skill];
  const text = catalog?.modePresentation?.skillText?.[skill];
  const bullet = catalog?.bullets?.[projectile];
  const status = control ? catalog?.buffs?.[buff] : null;
  const label = buff === 357402 ? "Choáng" : CONTROL[effect];
  const phaseName = skill === 342301 ? ZHAOYUN_COMBO[phase] : null;
  const description = plain(text?.description || main?.szDesc || main?.szDesc2 || bullet?.szDesc);
  const phaseDescription = phaseName && description.split("\n").find(line => line.startsWith(phaseName));
  const skillName = phaseName || plain(text?.name || main?.szName || bullet?.szName);
  if (control) {
    const effectName = plain(status?.szBuffName || status?.name);
    const effectDescription = plain(status?.szBuffDesc || status?.description);
    return {
      title: label ? (skillName ? label + " · " + skillName : label) : effectName || skillName || "Hiệu ứng khống chế",
      detail: [effectName && effectName !== skillName ? effectName : "", effectDescription, phaseDescription || description]
        .filter(Boolean).join("\n\n"),
    };
  }
  const fallback = slot === 0 ? "Đòn đánh thường" : SKILL_KEYS[slot] || (skill ? "Kỹ năng" : projectile ? "Đòn đánh" : row[0] ? "Sát thương khác" : "Sát thương môi trường");
  return {title: reflected ? "Phản sát thương" : skillName || fallback, detail: phaseDescription || description};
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
    return {accountId, name: name || "Người chơi", camp, tankId, externalId, tankLevel, own,
      scores: [stats?.[1] ?? personal?.kills ?? 0, stats?.[0] ?? personal?.deaths ?? 0, stats?.[3] ?? personal?.assists ?? 0]};
  }).sort((a, b) => a.camp - b.camp);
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
  panel.append(head);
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
    panel.append(group);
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
    const close = button("×", "battle-insight-button bi-close");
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
    }
    this.catalog = catalog;
    this.root.hidden = !scene || !!scene.result || !this.isActive();
    this.recap.hidden = !scene?.deathRecap;
    this.recap.classList.toggle("has-new-recap", !!scene?.deathRecap && scene.deathRecap !== this.reviewed);
    if (this.root.hidden) this.close(false);
    else if (this.mode === "kda") this.renderKda();
    else if (this.mode === "recap" && this.reviewed !== scene.deathRecap) this.renderRecap();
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
    const signature = JSON.stringify(rows);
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
        text.append(playerName(row));
        if (tank?.name) text.append(node("span", "bi-tank", tank.name));
        identity.append(picture(this.icon?.(this.catalog, this.hud, row), row.name[0]), text);
        player.append(identity);
        tr.append(player);
        for (const tally of row.scores) tr.insertCell().textContent = tally;
      }
      team.append(ribbon, table);
      board.append(team);
    }
    this.content.replaceChildren(board);
  }

  renderRecap() {
    const recap = this.scene?.deathRecap;
    if (!recap) return;
    this.hideTooltip();
    this.reviewed = recap;
    this.recap.classList.remove("has-new-recap");
    const total = node("div", "battle-recap-total");
    total.append(node("strong", "", HP.format(recap.total / 1000) + " HP đã mất"),
      node("span", "", (recap.windowMs || 10000) / 1000 + " giây trước khi tử trận"));
    const rows = node("div", "battle-recap-rows");
    if (!recap.control.length) {
      rows.classList.add("bi-no-control");
      total.append(node("span", "", "Không bị khống chế"));
    }
    const groups = [["Sát thương", recap.damage, false], ["Khống chế", recap.control, true]];
    for (const [title, entries, control] of groups) {
      if (control && !entries.length) continue;
      const group = node("section", "battle-recap-group");
      group.append(node("h3", "", title));
      if (!entries.length) group.append(node("p", "battle-recap-empty", "Không ghi nhận sát thương"));
      for (const row of entries) {
        const [id, name, tankId, skillId] = row;
        const info = skillInfo(row, this.catalog, control);
        const entry = node("div", "battle-recap-row");
        const actor = this.scene.actors?.[id] || {tankId};
        const url = this.icon?.(this.catalog, this.hud, actor, skillId, control ? row[9] : null);
        const icon = picture(url, control ? "CC" : "HP");
        const label = info.detail ? button("", "battle-recap-skill") : node("strong", "battle-recap-skill");
        label.append(icon, node("span", "", info.title));
        if (info.detail) {
          label.onmouseenter = label.onfocus = () => this.showTooltip(label, info);
          label.onmouseleave = label.onblur = () => this.hideTooltip();
          label.onclick = () => this.showTooltip(label, info);
        }
        const [amount, count, since] = row.slice(control ? 11 : 9);
        const time = since === 0 ? "Lúc tử trận" : "Trước " + HP.format(Math.max(0.1, since / 1000)) + " giây";
        const source = node("div", "battle-recap-source", name || "Môi trường");
        source.title = source.textContent;
        const value = control ? (amount < 0 ? "Duy trì" : HP.format(amount / 1000) + " giây") : HP.format(amount / 1000) + " HP";
        entry.append(label, node("strong", "battle-recap-value", value), source,
          node("span", "battle-recap-time", (count > 1 ? "×" + count + " · " : "") + time));
        if (!control) entry.append(meter(amount, recap.total));
        group.append(entry);
      }
      rows.append(group);
    }
    this.content.replaceChildren(total, rows);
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
