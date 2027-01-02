import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const read = path => readFileSync(new URL("../" + path, import.meta.url), "utf8");

// Only what match-ready.js touches.
class Node {
  constructor(tag) {
    Object.assign(this, {tag, children: [], dataset: {}, style: {}, attributes: {}, listeners: {}, hidden: false, disabled: false, text: ""});
    const names = new Set();
    this.classList = {
      add: name => names.add(name), contains: name => names.has(name),
      toggle: (name, on) => { on ? names.add(name) : names.delete(name); },
    };
    Object.defineProperty(this, "className", {
      get: () => [...names].join(" "),
      set: value => { names.clear(); value.split(" ").filter(Boolean).forEach(name => names.add(name)); },
    });
  }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, listener) { this.listeners[name] = listener; }
  click() { if (!this.disabled) this.listeners.click(); }
  get textContent() { return this.text + this.children.map(child => child.textContent).join(""); }
  set textContent(value) { this.text = value; this.children = []; }
  all() { return [this, ...this.children.flatMap(child => child.all())]; }
  find(name) { return this.all().find(node => node.classList.contains(name) || node.dataset.testid === name); }
}

const settle = () => new Promise(done => setImmediate(done));

const {createMatchView, clock} = await import("../client/dist/entry/match-ready.js");

function setup() {
  const document = {createElement: tag => new Node(tag), title: "Bang Bang VIE", hidden: false, activeElement: null};
  const stage = new Node("div");
  const calls = [];
  const sounds = [];
  const state = {phase: "ready", play: {phase: "lobby", busy: false}, multiplayer: {queue: {status: "idle"}, receivedAt: 0}};
  const client = {
    state, reply: async () => {},
    answerRanked(id, accept) { calls.push(["answer", id, accept]); return this.reply(); },
    async playWithBots() { calls.push(["bots"]); },
    async cancelRanked() { calls.push(["cancel"]); },
  };
  const time = {now: 1_000_000};
  const view = createMatchView({
    document, stage, getClient: () => client, sound: name => sounds.push(name), now: () => time.now,
    frame: () => { const root = new Node("div"), content = new Node("div"); root.append(content); return {root, content}; },
  });
  const show = (queue, age = 0) => {
    state.multiplayer.queue = queue;
    state.multiplayer.receivedAt = time.now - age;
    view.sync();
  };
  return {document, stage, calls, sounds, state, client, time, view, show, find: name => stage.find(name)};
}

const check = (size, mine = [], foes = [], accepted = false, id = "c1") => ({
  status: "reserved", active: true, team_size: size,
  check: {id, accepted, seconds: 10, remaining_ms: 10000,
    teams: [mine, foes].map(on => Array.from({length: size}, (_, i) => on.includes(i)))},
});

test("The clock shows minutes and seconds", () => {
  assert.deepEqual([0, 999, 42_000, 61_000, 605_000, -5].map(clock), ["0:00", "0:00", "0:42", "1:01", "10:05", "0:00"]);
});

test("Searching shows size, time and people, and offers bots and cancel", async () => {
  const t = setup();
  t.show({status: "waiting", active: true, captain: true, team_size: 5, party: 1, searching: {1: 0, 3: 0, 5: 3}, waited_ms: 41_500, bots_ms: 198_500}, 600);
  assert.equal(t.find("vie-match-bar").hidden, false);
  assert.equal(t.find("vie-match-bar-text").textContent, "Đang tìm trận 5v5 · 0:42");
  assert.equal(t.find("vie-match-bar-people").textContent, "3/10 người đang chờ · đấu với bot sau 3:17");
  t.find("vie-match-bots").click();
  await settle();
  t.find("vie-match-cancel").click();
  await settle();
  assert.deepEqual(t.calls, [["bots"], ["cancel"]]);
  t.show({status: "waiting", active: true, captain: true, ranked: true, team_size: 5, party: 1, searching: {5: 3}, searching_ranked: 7, waited_ms: 0, bots_ms: 240_000});
  assert.equal(t.find("vie-match-bar-text").textContent, "Đang tìm trận xếp hạng 5v5 · 0:00");
  assert.equal(t.find("vie-match-bar-people").textContent, "7/10 người đang chờ · đấu với bot sau 4:00");
  t.show({status: "waiting", active: true, captain: false, team_size: 3, party: 2, searching: {3: 2}, waited_ms: 0});
  assert.ok(t.find("vie-match-bots").hidden && t.find("vie-match-cancel").hidden, "only the captain decides for the party");
  t.show({status: "idle"});
  assert.equal(t.find("vie-match-bar").hidden, true);
});

test("A found 5v5 match opens the panel once; accepting sends one answer and the slots light up", async () => {
  const t = setup();
  t.show(check(5));
  t.view.sync();
  assert.equal(t.find("vie-match").hidden, false);
  assert.equal(t.stage.all().filter(node => node.classList.contains("vie-match-slot")).length, 10);
  assert.equal(t.find("vie-match-size").textContent, "Đấu thường 5v5");
  assert.deepEqual(t.sounds, ["very_happy"]);
  t.find("vie-match-accept").click();
  t.find("vie-match-accept").click();
  t.find("vie-match-decline").click();
  await settle();
  assert.deepEqual(t.calls, [["answer", "c1", true]]);
  t.show(check(5, [0, 1], [3], true));
  assert.equal(t.find("vie-match-count").textContent, "3/10 người đã chấp nhận");
  const [mine, foes] = ["is-mine", "is-foes"].map(name => t.find(name).children.map(slot => slot.classList.contains("is-on")));
  assert.deepEqual(mine, [true, true, false, false, false]);
  assert.deepEqual(foes, [false, false, false, true, false]);
  assert.ok(t.find("vie-match-accept").disabled && t.find("vie-match-decline").disabled);
});

test("The countdown follows the time since the server's message and never goes below zero", () => {
  const t = setup();
  t.show(check(1), 6200);
  assert.equal(t.find("vie-match-seconds").textContent, "4");
  t.time.now += 9000;
  t.view.sync();
  assert.equal(t.find("vie-match-seconds").textContent, "0");
  assert.ok(t.find("vie-match-accept").disabled, "too late to answer");
});

test("Everyone accepted: the effect plays over the tank selection, then goes away", () => {
  const t = setup();
  t.show(check(1, [0], [], true));
  t.state.play.phase = "selecting";
  t.show({status: "idle"});
  assert.ok(t.find("vie-match").classList.contains("is-go"));
  assert.equal(t.find("vie-match-go").children[0].textContent, "Vào trận!");
  assert.equal(t.sounds.at(-1), "medal_down");
  t.time.now += 1600;
  t.view.sync();
  assert.equal(t.find("vie-match").hidden, true);
});

test("Nobody was found for too long: the match with bots is announced, one with people only is not", () => {
  const waiting = {status: "waiting", active: true, captain: true, team_size: 5, searching: {5: 1}, waited_ms: 239_000, bots_ms: 1000};
  for (const [bot_count, hidden] of [[9, false], [0, true]]) {
    const t = setup();
    t.show(waiting);
    t.state.play.phase = "selecting";
    t.show({status: "idle"});
    t.state.multiplayer.room = {phase: "selecting", bot_count};
    t.view.sync();
    assert.equal(t.find("vie-match-note").hidden, hidden);
  }
  const t = setup();
  t.show(waiting);
  t.show({status: "idle"});
  t.state.multiplayer.room = {phase: "waiting", bot_count: 2};
  t.view.sync();
  assert.equal(t.find("vie-match-note").hidden, true, "a cancelled search says nothing");
});

test("Somebody declined: the panel closes without the effect, the reason shows for a while, the search goes on", () => {
  const t = setup();
  t.show(check(1, [0], [], true));
  const back = {status: "waiting", active: true, captain: true, team_size: 1, searching: {1: 1}, waited_ms: 65_000,
    notice: {id: 7, code: "declined", who: "other", requeued: true}};
  t.show(back);
  assert.equal(t.find("vie-match").hidden, true);
  assert.ok(!t.sounds.includes("medal_down"));
  assert.equal(t.find("vie-match-note").textContent, "Có người từ chối trận. Đang tìm lại, thời gian chờ của bạn được giữ nguyên.");
  assert.equal(t.find("vie-match-bar-text").textContent, "Đang tìm trận 1v1 · 1:05");
  t.time.now += 9000;
  t.show(back);
  assert.equal(t.find("vie-match-note").hidden, true, "the same notice is not shown twice");
});

test("An answer that did not reach the server can be given again", async () => {
  const t = setup();
  t.show(check(1));
  t.client.reply = async () => { throw new Error("Mất kết nối."); };
  t.find("vie-match-accept").click();
  await settle();
  assert.equal(t.find("vie-match-accept").disabled, false);
  t.client.reply = async () => {};
  t.find("vie-match-accept").click();
  assert.equal(t.calls.length, 2);
});

test("The page title flashes only while the tab is hidden, and comes back", () => {
  const t = setup();
  t.document.hidden = true;
  t.show(check(1));
  assert.equal(t.document.title, "Đã tìm thấy trận!");
  t.time.now += 1000;
  t.view.sync();
  assert.equal(t.document.title, "Bang Bang VIE");
  t.time.now += 1000;
  t.view.sync();
  t.document.hidden = false;
  t.view.sync();
  assert.equal(t.document.title, "Bang Bang VIE");
  t.document.hidden = true;
  t.show({status: "idle"});
  assert.equal(t.document.title, "Bang Bang VIE");
});

test("Every text of the search and the panel has English", async () => {
  const seen = new Set();
  const t = setup();
  const keep = () => t.stage.all().forEach(node => node.text && seen.add(node.text));
  const collect = (...args) => { t.show(...args); keep(); };
  for (const size of [1, 3, 5]) {
    collect({status: "waiting", active: true, captain: true, team_size: size, searching: {[size]: 1}, waited_ms: 75_000});
    collect(check(size, [], [], false, "a" + size));
    collect(check(size, [0], [], true, "a" + size));
    collect({...check(size, [], [], false, "r" + size), ranked: true});
    collect({status: "waiting", active: true, captain: true, ranked: true, team_size: 5, searching_ranked: 1, waited_ms: 0, bots_ms: 9000});
    collect(check(size, [0], [], true, "b" + size));
    t.state.play.phase = "selecting";
    collect({status: "idle"});
    t.time.now += 1600;
    t.state.play.phase = "lobby";
  }
  collect(check(1, [], [], false, "no"));
  t.find("vie-match-decline").click();
  keep();
  let id = 0;
  for (const who of ["you", "party", "other"]) for (const code of ["declined", "timeout", "left", "cancelled"]) for (const requeued of [true, false]) {
    collect({status: "idle", notice: {id: ++id, who, code, requeued}});
  }
  // The texts of play-actions.js and the server errors, with their numbers filled in.
  for (const text of ["Lập đội", "Hủy tìm trận", "Đang chờ đủ người…", "Chế độ", "Hạng 5v5", "Xếp hạng 5v5", "Phòng đội", "3/5 người", "Mời",
    "Mời Minh vào đội", "Bấm rồi chờ ghép người", "2 người đang tìm trận 5v5", "2 người đang tìm trận xếp hạng 5v5", "Tìm trận 5v5", "Tìm trận xếp hạng 5v5",
    "Mở phòng đội 5 người, mời bạn rồi cùng tìm trận", "Chờ đội trưởng", "Chọn bản đồ", "Máy chọn bản đồ, dễ gặp đối thủ nhất", "Ghép với người cũng chọn bản đồ này", "Chưa đủ người nên trận này có thêm bot.", "Đang tìm trận", "Đã ghép trận",
    "Chỉ có 5v5 · Tự tìm trận hoặc lập đội với bạn · Bản đồ ngẫu nhiên", "Chờ quá 4 phút thì vào đấu với bot, trận đó không tính điểm. Mỗi mùa 14 ngày.",
    "Đấu 1v1 chỉ dành cho đội 1 hoặc 2 người.", "Mọi người trong đội phải đang kết nối.", "Phòng đội chỉ có một phe.", "Hãy lập đội tìm trận từ Đấu trường.",
    "Hãy bấm Tìm trận để ghép với đội khác.", "Phòng đội chỉ có người chơi cùng đội, bản đồ do máy chọn ngẫu nhiên."]) seen.add(text);
  const context = vm.createContext({
    location: new URL("https://example.test/html5/"), URL, localStorage: {getItem: () => null}, addEventListener() {},
    fetch: () => new Promise(() => {}), matchMedia: () => ({matches: false}), console, setTimeout,
    document: {baseURI: "https://example.test/html5/", createElement: () => ({relList: {supports: () => true}, style: {}}), getElementById: () => null, addEventListener() {}},
  });
  context.window = context;
  vm.runInContext(read("client/dist/entry/lang.js"), context);
  const {translate} = context.bbLang.translator(JSON.parse(read("assets/html5/m90_english_texts.json")));
  const left = [...seen].filter(text => /\p{L}/u.test(text) && /[à-ỹđ]/i.test(translate(text)));
  assert.deepEqual(left, []);
  assert.equal(translate("Đang tìm trận 5v5 · 1:05"), "Finding a match: 5v5 · 1:05");
  assert.equal(translate("1 người đang tìm trận 5v5"), "1 player searching for 5v5");
  assert.equal(translate("3/10 người đã chấp nhận"), "3/10 players accepted");
});

test("Party map, size and search follow the captain and reset on entering another room", async () => {
  const room = {room_id: 1, owner_id: 1, rank_party: true, phase: "waiting", human_count: 1};
  const state = {accountId: 1, phase: "ready", play: {phase: "room"}, multiplayer: {room, queue: {}}};
  const root = new Node("div");
  const createElement = tag => {
    const el = new Node(tag);
    el.remove = () => { root.children = root.children.filter(child => child !== el); };
    return el;
  };
  root.append = el => { el.parentElement = root; root.children.push(el); };
  root.querySelector = () => null;
  let sent;
  const random = {mode: "random_pk", name: "Ngẫu nhiên", src: null}, maya = {mode: "pk_maya", name: "Maya", src: "maya.png"};
  const window = {
    __bbClient: {state, startRanked(...args) { sent = args; throw new Error("Lỗi ghép trận"); }},
    __bbShell: {partyMaps: size => size === 3 ? [random, maya] : [random]},
  };
  const source = read("client/dist/entry/play-actions.js").split("function attachContent")[0];
  const sync = vm.runInNewContext(source + "\ncontent=root; sync", {
    window, root, setInterval: () => 1,
    document: {getElementById: () => ({dataset: {screen: "room"}}), createElement},
  });
  const tiles = () => root.find("vie-party-maps").children;
  const chosen = () => tiles().filter(tile => tile.attributes["aria-pressed"] === "true").map(tile => tile.textContent);
  const pickMaya = () => { root.find("vie-match-size-3").click(); root.find("vie-party-map-pk_maya").click(); };
  sync();
  assert.deepEqual(chosen(), ["Ngẫu nhiên"]);
  pickMaya();
  assert.deepEqual(chosen(), ["Maya"]);
  assert.equal(root.find("vie-match-size-3").attributes["aria-pressed"], "true");
  assert.equal(root.find("vie-party-error").textContent, "");
  root.find("vie-party-find-match").click();
  await settle();
  assert.deepEqual(sent, [3, false, "pk_maya"]);
  assert.equal(root.find("vie-party-error").textContent, "Lỗi ghép trận");
  root.find("vie-match-size-5").click();
  assert.deepEqual(chosen(), ["Ngẫu nhiên"], "a map that does not fit the new size is dropped");
  pickMaya();
  root.find("vie-match-size-ranked").click();
  assert.deepEqual([tiles().length, tiles()[0].disabled, ...chosen()], [1, true, "Ngẫu nhiên"]);
  pickMaya();
  room.room_id++;
  sync();
  assert.deepEqual(chosen(), ["Ngẫu nhiên"]);
  room.owner_id = 2;
  state.multiplayer.queue = {active: true, team_size: 3, mode: "pk_maya"};
  sync();
  assert.ok(tiles().every(tile => tile.disabled));
  assert.deepEqual(chosen(), ["Maya"]);
});

test("The bundle sends the new requests in the server's format and refuses wrong sizes", () => {
  const main = read("client/dist/bundles/main-8dbfca2011e2.js");
  const start = main.indexOf("function lc(t,e,n={}){");
  const end = main.indexOf('if(t==="match_chat")', start);
  const isId = main.match(/lt=(t=>typeof t=="string"&&\/[^/]+\/\.test\(t\))/)[1];
  assert.ok(start > 0 && end > start);
  const encode = vm.runInNewContext(`(() => {
    const oa=["status","rank_queue","rank_party","rank_accept","rank_decline"],lt=${isId},
      Ee=v=>v&&typeof v==="object",es=v=>[1,3,5].includes(v);
    function ae(ok,text="bad"){if(!ok)throw new RangeError(text)}
    ${main.slice(start, end)} return s} return lc})()`);
  const plain = (...args) => JSON.parse(JSON.stringify(encode(...args)));
  assert.deepEqual(plain("status", "r1"), {v: 1, request_id: "r1", action: "status", ready_check: true});
  assert.deepEqual(plain("rank_queue", "r2", {team_size: 3}), {v: 1, request_id: "r2", action: "rank_queue", team_size: 3});
  assert.deepEqual(plain("rank_queue", "r3", {team_size: 5, ranked: true}), {v: 1, request_id: "r3", action: "rank_queue", team_size: 5, ranked: true});
  assert.deepEqual(plain("rank_party", "r6", {team_size: 3}), {v: 1, request_id: "r6", action: "rank_party"});
  assert.deepEqual(plain("rank_accept", "r4", {check_id: "c9"}), {v: 1, request_id: "r4", action: "rank_accept", check_id: "c9"});
  assert.throws(() => encode("rank_queue", "r5", {team_size: 2}));
  for (const mode of ["random_pk", "pk_maya", "occupy_desert"]) {
    assert.deepEqual(plain("rank_queue", "r7", {team_size: 1, mode}),
      {v: 1, request_id: "r7", action: "rank_queue", team_size: 1, mode});
  }
  for (const mode of [null, 7, "", "bad map", "a".repeat(65)]) {
    assert.throws(() => encode("rank_queue", "r8", {mode}));
  }
});
