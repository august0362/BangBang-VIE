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

// Every id of a skill (base and skins), its cooldown and the numbers it must show.
const SKILLS = [
  [[385101], 0, /hồi 10 mỗi 3 giây.*150%.*3% máu tối đa \+ 5% máu đã mất/s],
  [[385201], 8000, /135%.*0,6 giây.*187%/s],
  [[385401, 385411, 385421], 8000, /101% \/ 126% \/ 158%/],
  [[301101, 301111, 404101, 404111], 0, /1% máu tối đa \+ 3% máu đã mất/],
  [[301401, 404401], 6000, /1% máu tối đa \+ 3% máu đã mất.*171%/s],
  [[375101, 675101], 0, /30% tốc độ.*30% sát thương/s],
  [[375201, 675201], 8000, /125%.*165%/s],
  [[375301, 675301], 25000, /222%.*350%.*15%.*30% sát thương/s],
  [[375401, 675401], 6000, /30% sát thương.*145%.*194%/s],
  [[332101, 469101], 0, /25% sát thương/],
  [[332201, 469201], 8000, /68%.*95%.*0,5 giây.*85%/s],
  [[332301, 469301], 30000, /1,5 giây.*50% mọi sát thương.*358%/s],
  [[332401, 469401], 6000, /25% sát thương.*100%.*10%/s],
];

test("Reworked skills show the same Vietnamese text in the garage and in battle, for every skin", () => {
  for (const [ids, cooldown, numbers] of SKILLS) {
    for (const id of ids) {
      const skill = lobby.garage.skills[id + ":1"];
      assert.equal(skill.description, scene.skills[id].szDesc, id);
      assert.equal(skill.cooldownMs, cooldown, id);
      const text = tooltipContent(skill).runs.map(run => run.text).join("");
      assert.match(text, numbers, id);
      assert.doesNotMatch(text, /#COLOR|#ENTER|_END#|[\u4e00-\u9fff]/, id);
    }
  }
});

test("The garage shows Dracula's HP from the battle server", () => {
  assert.deepEqual([1, 2, 3, 4, 5, 6].map(level => lobby.garage.levels["10000057:" + level].stats.iHp),
                   [3000, 3120, 3301, 3541, 3840, 4200]);
});
