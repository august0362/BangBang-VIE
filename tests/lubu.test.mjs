import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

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

const {imports} = JSON.parse(read("client/dist/index.html").toString().match(/<script type="importmap">(.+?)<\/script>/)[1]);
const file = Object.values(imports).find(path => path.startsWith("./bundles/ui_asset_registry-"));
const {M: Battle, be: Lobby, tankSkillTooltipContent: tooltipContent} = await import(new URL("client/dist/" + file, root));
const lobby = new Lobby();
await lobby.load();
const scene = await new Battle().loadCatalog();

test("Quỷ Thần describes the kill window in the garage and battle for both skill IDs", () => {
  for (const id of [349301, 463301]) {
    const skill = lobby.garage.skills[id + ":1"];
    const battle = scene.skills[id];
    assert.equal(skill.description, battle.szDesc);
    assert.equal(skill.cooldownMs, 25000);
    assert.equal(skill.mpCost, 50);
    const text = tooltipContent(skill).runs.map(run => run.text).join("");
    assert.match(text, /Lữ Bố tự hạ bất kỳ tank địch.*cú đáp.*3 giây.*hồi ngay/s);
    assert.match(text, /hoàn 50 MP.*Mỗi lần nhảy.*một lần/s);
    assert.match(text, /3 giây sau khi đáp.*mỗi lần hỗ trợ.*25 MP.*Hỗ trợ không hồi chiêu.*25 giây/s);
    assert.doesNotMatch(text, /Hỗ trợ hạ gục không tính/);
    assert.doesNotMatch(text, /#COLOR|#ENTER|_END#/);
  }
});
