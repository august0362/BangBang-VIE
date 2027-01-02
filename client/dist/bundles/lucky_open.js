// Opens a lucky box by spinning a wheel or drawing a charm. The server draws the prize when the wheel starts or the
// charm is complete; the picture only shows it. Styles: .bb-lucky* in main-*.css.
const el = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
};
const sleep = ms => new Promise(done => setTimeout(done, ms));
const calm = () => !!globalThis.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;

// Points of each charm in a 300 × 300 square, drawn in one stroke.
const CHARMS = [
  [[150, 45], [215, 235], [50, 115], [250, 115], [85, 235], [150, 45]],
  [[70, 70], [230, 70], [110, 150], [200, 150], [80, 235], [235, 235]],
  [[150, 50], [70, 120], [150, 190], [230, 120], [150, 50], [150, 250]],
];

/* slices: [{outcome, key, picture(size), name}], the first is the main prize.
   cards: [{id, name, have, picture(size)}] when the player picks the tank, otherwise empty.
   open(card) → {outcome, rewards}; left() → boxes still in the bag; reward(result) shows the prize. */
export function openLucky({stage, name, odds, slices, cards, left, open, reward}) {
  const root = el("div", null, "bb-lucky"), box = el("section"), play = el("div", null, "bb-lucky-play"), side = el("div", null, "bb-lucky-side");
  root.dataset.testid = "lucky-open";
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-modal", "true");
  box.setAttribute("aria-label", "Mở " + name);
  let busy = false, mode = localStorage.getItem("bb-lucky") === "charm" ? "charm" : "wheel", turn = 0;
  const close = () => { if (!busy) { root.remove(); removeEventListener("keydown", key, true); } };
  const key = event => { if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); } };
  addEventListener("keydown", key, true);

  const shut = el("button", "×", "bb-lucky-close");
  shut.type = "button"; shut.title = "Đóng"; shut.onclick = close;
  const tabs = el("div", null, "bb-lucky-tabs"), count = el("p", null, "bb-lucky-count");
  for (const [id, label] of [["wheel", "Vòng quay"], ["charm", "Vẽ bùa"]]) {
    const tab = el("button", label);
    tab.type = "button"; tab.dataset.testid = "lucky-" + id;
    tab.onclick = () => { if (!busy) { mode = id; localStorage.setItem("bb-lucky", id); draw(); } };
    tab.dataset.mode = id;
    tabs.append(tab);
  }
  const list = el("ul", null, "bb-lucky-odds");
  for (const [percent, text] of odds) { const row = el("li"); row.append(el("b", percent + "%"), el("span", text)); list.append(row); }
  const pick = el("select");
  for (const card of cards) { const option = el("option", card.have ? `${card.name} (${card.have}/100)` : card.name); option.value = card.id; pick.append(option); }
  pick.setAttribute("aria-label", "Gom thẻ của tank"); pick.dataset.testid = "lucky-card";
  side.append(el("h2", name), tabs, list);
  if (cards.length) { const label = el("label", null, "bb-lucky-pick"); label.append(el("span", "Gom thẻ của tank"), pick); side.append(label); pick.onchange = () => draw(); }
  side.append(count);
  box.append(shut, play, side); root.append(box); stage.append(root);

  const card = () => cards.find(row => String(row.id) === pick.value);
  const shown = slice => slice.outcome === "card" && card() ? card() : slice;
  const message = (text, warn) => globalThis.bbNotice?.(text, warn);
  // Runs one opening: asks the server, lets `show` play the picture, then gives the prize panel.
  async function run(show) {
    if (busy) return;
    if (!left()) { message("Bạn đã mở hết hộp này.", true); return; }
    busy = true; root.dataset.busy = "true";
    try {
      const result = await open(card()?.id);
      await show(result);
      reward(result);
    } catch (error) {
      message(error?.message || "Chưa mở được hộp.", true);
    } finally {
      busy = false; delete root.dataset.busy;
      if (root.isConnected) { await sleep(calm() ? 0 : 700); mode === "charm" ? draw() : refresh(); }
    }
  }
  const indexOf = result => {
    const keys = (result.rewards || []).map(row => row.kind + ":" + row.id);
    const fits = slices.map((slice, index) => slice.outcome === result.outcome && (slice.outcome === "card" || keys.includes(slice.key)) ? index : -1).filter(index => index >= 0);
    return fits.length ? fits[Math.floor(Math.random() * fits.length)] : 0;
  };
  function refresh() {
    const rest = left();
    count.textContent = rest ? `Còn ${rest} hộp` : "Đã mở hết hộp";
    const go = play.querySelector(".bb-lucky-go");
    if (go) go.disabled = !rest;
  }

  function drawWheel() {
    const part = 360 / slices.length, wheel = el("div", null, "bb-lucky-wheel"), go = el("button", "QUAY", "bb-lucky-go");
    const colors = {main: "#ff9f1c", card: "#3aa0e0", material: "#1c6ea8"};
    wheel.style.background = `conic-gradient(from ${-part / 2}deg,${slices.map((slice, i) => `${colors[slice.outcome]} ${i * part}deg ${(i + 1) * part}deg`).join()})`;
    wheel.style.transform = `rotate(${turn}deg)`;
    slices.forEach((slice, i) => {
      const spot = el("span"), data = shown(slice), picture = data.picture(46);
      spot.style.transform = `rotate(${i * part}deg) translateY(-112px)`;
      spot.title = data.name;
      picture ? spot.append(picture) : spot.append(el("small", data.name));
      wheel.append(spot);
    });
    go.type = "button"; go.dataset.testid = "lucky-spin";
    go.onclick = () => run(async result => {
      const target = -indexOf(result) * part + (Math.random() - .5) * part * .6, start = turn;
      turn = start - (((start - target) % 360) + 360) % 360 + 360 * 6;
      wheel.style.transition = calm() ? "none" : "transform 4.2s cubic-bezier(.12,.72,.1,1)";
      wheel.style.transform = `rotate(${turn}deg)`;
      await sleep(calm() ? 50 : 4300);
    });
    play.replaceChildren(wheel, el("i", null, "bb-lucky-pin"), go);
  }

  function drawCharm() {
    const points = CHARMS[Math.floor(Math.random() * CHARMS.length)], paper = el("div", null, "bb-lucky-paper"), canvas = el("canvas");
    canvas.width = canvas.height = 300; canvas.dataset.testid = "lucky-canvas"; canvas.dataset.points = JSON.stringify(points);
    const pen = canvas.getContext("2d");
    const line = (rows, color, width, dash = []) => {
      pen.beginPath(); rows.forEach(([x, y], i) => i ? pen.lineTo(x, y) : pen.moveTo(x, y));
      Object.assign(pen, {strokeStyle: color, lineWidth: width, lineCap: "round", lineJoin: "round"}); pen.setLineDash(dash); pen.stroke();
    };
    let next = 0, path = [], held = false;
    const paint = () => {
      pen.clearRect(0, 0, 300, 300);
      line(points, "#c9a46a", 10, [2, 16]);
      if (path.length > 1) line(path, "#b3261e", 11);
      const dot = ([x, y], size, color) => { pen.beginPath(); pen.arc(x, y, size, 0, 7); pen.fillStyle = color; pen.fill(); };
      points.slice(next + 1).forEach(point => dot(point, 9, "#c9a46a"));
      if (next < points.length) {
        // Drawn last: a charm can start and end on the same point.
        const [x, y] = points[next];
        dot(points[next], 15, "#e0561b");
        pen.fillStyle = "#fff"; pen.font = "700 15px Tahoma"; pen.textAlign = "center"; pen.fillText(String(next + 1), x, y + 5);
      }
    };
    const at = event => { const r = canvas.getBoundingClientRect(); return [(event.clientX - r.left) * 300 / r.width, (event.clientY - r.top) * 300 / r.height]; };
    const move = event => {
      if (!held || busy) return;
      const spot = at(event); path.push(spot);
      if (next < points.length && Math.hypot(spot[0] - points[next][0], spot[1] - points[next][1]) < 26) next++;
      paint();
      if (next === points.length) {
        held = false; path = points.slice(); paint();
        run(async result => {
          paper.classList.add("is-done");
          const data = shown(slices[indexOf(result)]), prize = el("div", null, "bb-lucky-prize"), picture = data.picture(110);
          await sleep(calm() ? 0 : 900);
          prize.append(picture || el("b", data.name)); paper.append(prize);
          await sleep(calm() ? 50 : 900);
        });
      }
    };
    canvas.onpointerdown = event => { if (busy) return; try { canvas.setPointerCapture(event.pointerId); } catch {} held = true; next = 0; path = []; move(event); };
    canvas.onpointermove = move;
    canvas.onpointerup = canvas.onpointercancel = () => { if (held && !busy) { held = false; next = 0; path = []; paint(); } };
    paper.append(canvas);
    paint();
    play.replaceChildren(paper, el("p", "Giữ chuột và vẽ qua các điểm theo thứ tự số.", "bb-lucky-hint"));
  }

  function draw() {
    for (const tab of tabs.children) tab.setAttribute("aria-pressed", String(tab.dataset.mode === mode));
    mode === "charm" ? drawCharm() : drawWheel();
    refresh();
  }
  draw();
  shut.focus();
  return {close};
}
