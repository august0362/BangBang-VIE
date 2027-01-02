import {test} from "node:test";
import assert from "node:assert/strict";
import {existsSync, readFileSync} from "node:fs";
import vm from "node:vm";

const root = new URL("../", import.meta.url);
const read = path => readFileSync(new URL(path, root));
const site = new URL("https://example.test/html5/");
globalThis.location = site;
globalThis.window = globalThis;
globalThis.document = {
  baseURI: site.href, createElement: () => ({relList: {supports: () => true}, style: {}}),
  getElementById: () => null, addEventListener() {},
};
globalThis.addEventListener = () => {};
globalThis.matchMedia = () => ({matches: false});
globalThis.fetch = async input => {
  const path = new URL(input, site).pathname;
  if (path.includes("/api/")) return new Response(null, {status: 404});
  return new Response(read("assets/html5/" + path.split("/").pop()));
};
vm.runInThisContext(read("client/dist/entry/lang.js").toString());

const {bbLang} = globalThis;
const data = JSON.parse(read("assets/html5/m90_english_texts.json"));
const game = bbLang.translator(data);
const small = bbLang.translator({
  texts: {"Thể lực": "Stamina", "Hồi chiêu": "Cooldown", "Triệu Vân": "Zhao Yun", "Gây ¤% sát thương trong ¤ giây.": "Deals ¤0¤% damage for ¤1¤ seconds.",
    "Còn ¤ lượt": "¤0¤ turns left", "Giá ¤ Bạc": "Price: ¤0¤ Silver", "Bậc": "Tier"},
  patterns: [["{a} · Chuẩn PvP (CD {b}s)", "{a} · PvP standard (CD {b}s)"], ["Vào phe {a}, vị trí {b}", "Join team {a}, slot {b}"]],
});

test("Numbers keep their value: Vietnamese separators become English ones and 1 is singular", () => {
  assert.equal(small.translate("Gây 12,5% sát thương trong 3 giây."), "Deals 12.5% damage for 3 seconds.");
  assert.equal(small.translate("Gây 20% sát thương trong 1 giây."), "Deals 20% damage for 1 second.");
  assert.equal(small.translate("Giá 1.250.000 Bạc"), "Price: 1,250,000 Silver");
  assert.equal(small.translate("Còn 1 lượt"), "1 turn left");
  assert.equal(game.translate("Hạ gục 20 tank địch trong một trận."), "Kill 20 enemy tanks in a single match.");
  assert.equal(game.translate("Hạ gục 1 tank địch trong một trận."), "Kill 1 enemy tank in a single match.");
});

test("Names with an amount, punctuation or a bot number are recognised", () => {
  assert.equal(small.translate("Thể lực ×50"), "Stamina ×50");
  assert.equal(small.translate("• Hồi chiêu: "), "• Cooldown: ");
  assert.equal(small.translate("Triệu Vân 1"), "Zhao Yun 1");
});

test("A pattern never swallows the next line, and an unknown text stays as it is", () => {
  assert.equal(small.translate("Thể lực · Chuẩn PvP (CD 8s)\nHồi chiêu"), "Stamina · PvP standard (CD 8s)\nCooldown");
  assert.equal(small.translate("Vào phe 2, vị trí 3"), "Join team 2, slot 3");
  assert.equal(small.translate("Chưa có bản dịch"), "Chưa có bản dịch");
  assert.deepEqual([...small.missing], ["Chưa có bản dịch"]);
});

test("Every skill of every tank has English, in the garage and in battle, with the same numbers", async () => {
  const {imports} = JSON.parse(read("client/dist/index.html").toString().match(/<script type="importmap">(.+?)<\/script>/)[1]);
  const file = Object.values(imports).find(path => path.startsWith("./bundles/ui_asset_registry-"));
  const {M: Battle, be: Lobby} = await import(new URL("client/dist/" + file, root));
  const lobby = new Lobby();
  await lobby.load();
  const scene = await new Battle().loadCatalog();
  // The skills of the 83 tanks players can own, with every skin. These eight are not released.
  const {tanks, skins, skinAttributes, skills} = lobby.garage;
  const closed = new Set([10000001, 10000032, 10000033, 10000053, 10000060, 10000073, 10000109, 10000111]);
  const tankOf = new Map(Object.values(skins).map(skin => [String(skin.externalId), skin.tankId]));
  const owners = [...Object.values(tanks).map(tank => [tank.tankId, tank.skills]),
    ...Object.entries(skinAttributes).map(([skin, row]) => [tankOf.get(skin) ?? row.tankId, row.skills])]
    .filter(([tank]) => tanks[tank] && !closed.has(tank));
  assert.equal(new Set(owners.map(([tank]) => tank)).size, 83);
  const numbers = text => [...new Set((text.match(/\d+(?:[.,]\d+)*/g) || []).map(n => n.replace(/[.,]/g, "").replace(/^0+(?=\d)/, "")))].sort();  // "01s" is 1 second
  const texts = new Set(), names = new Set(), stale = [];
  const amounts = text => numbers(bbLang.plain(text).replace(/Hồi chiêu.*/g, "")).join();
  for (const id of new Set(owners.flatMap(([, list]) => Object.values(list || {})).filter(Boolean))) {
    const inGarage = skills[id + ":1"], inBattle = scene.skills[id], inMode = scene.modePresentation.skillText[id];
    if (inMode?.description && amounts(inMode.description) !== amounts(inBattle?.szDesc)) stale.push(id);
    for (const text of [inGarage?.description, inBattle?.szDesc, inMode?.description]) if (text) texts.add(text);
    for (const text of [inGarage?.name, inBattle?.szName, inMode?.name]) if (text) names.add(text);
  }
  assert.deepEqual(stale, [], "the battle tooltip shows other numbers than the garage");
  const bad = [];
  let checked = 0;
  for (const source of [...texts, ...names]) {
    const vi = bbLang.plain(source);
    if (!/\p{L}/u.test(vi)) continue;
    checked++;
    const en = game.translate(vi, true);
    if (/[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ\u4e00-\u9fff]/i.test(en)) bad.push(vi);
    else if (texts.has(source)) for (const n of numbers(vi)) if (!numbers(en).includes(n)) { bad.push(n + " is lost: " + vi); break; }
  }
  assert.ok(checked > 400, String(checked));
  assert.deepEqual(bad.slice(0, 20), [], bad.length + " of " + checked);
});

test("Every picture with an English twin exists, and so does the twin", () => {
  const all = Object.entries(data.images);
  assert.ok(all.length > 400);
  for (const [vi, en] of all) for (const path of [vi, en]) assert.ok(existsSync(new URL("assets" + path, root)), path);
});

test("The words to learn are complete and their examples use them", () => {
  for (const [en, vi, example, meaning, forms] of data.words) {
    assert.ok(en && vi && example && meaning, en);
    assert.match(example, new RegExp("\\b(?:" + [en, ...(forms || [])].join("|") + ")\\b", "i"), en);
  }
});
