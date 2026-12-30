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
const {M: Battle, be: Lobby, bY: selectionMode, lobbyBodyScale, tankSkillTooltipContent: tooltipContent} = await import(new URL("client/dist/" + file, root));
const lobby = new Lobby();
await lobby.load();
const scene = await new Battle().loadCatalog();

test("Wolf is a fighter with the same base HP curve as the battle server", () => {
  const wolf = lobby.garage.tanks[10000040];
  assert.equal(wolf.classification, 1);
  assert.match(wolf.nativeRole, /^Đấu sĩ/);
  assert.deepEqual([1,2,3,4,5,6].map(level => lobby.garage.levels["10000040:" + level].stats.iHp),
                   [3536, 3677, 3890, 4173, 4526, 4950]);
});

test("Kim Lang and Barbatos can aim all four actions like the base tank", () => {
  for (const id of [314100, 314201, 314301, 314401]) {
    const mode = selectionMode(scene.skills[id]);
    assert.ok(mode);
    for (const skinId of [id + 302000, id + 600000]) {
      assert.equal(selectionMode(scene.skills[skinId]), mode);
    }
  }
});

function skillText(id) {
  const skill = lobby.garage.skills[id + ":1"];
  assert.equal(skill.description, scene.skills[id].szDesc);
  assert.equal(skill.cooldownMs, scene.skills[id].iCoolTime);
  const text = tooltipContent(skill).runs.map(run => run.text).join("");
  assert.doesNotMatch(text, /#COLOR|#ENTER|_END#|VP [Bb]ay/);
  return text;
}

test("Người Sói shows the passive in the R slot and keeps all skin descriptions in sync", () => {
  for (const base of [314000, 616000, 914000]) {
    assert.match(skillText(base + 100), /100% công vật lý.*25%/s);
    const passive = skillText(base + 101).split("\n").slice(1).join("\n");
    assert.match(passive, /25%.*70%.*trụ hoặc nhà chính.*50%.*70%.*5% máu hiện tại.*50% tốc chạy.*1,5 giây.*0,25 giây/s);
    assert.match(scene.buffs[base + 104].szBuffDesc, /25%.*70%.*giảm một nửa.*đồ vật, tường hay vật cản/);
    assert.match(passive, /Mỗi lần mất máu do địch tấn công, có 25% cơ hội tự tung R mà không tốn lượt.*tối đa 50%/);
    assert.match(scene.buffs[base + 103].szBuffDesc, /25% đến 50%.*cách nhau ít nhất 0,5 giây/);
    for (const suffix of [201, 401, 301]) {
      const text = skillText(base + suffix);
      assert.match(text, /^Kỹ năng · Vật lý · Chuẩn\n\n◆ [^\n]+\n• /);
      assert.match(text, /\n\nHồi chiêu: [^\n]+$/);
      assert.equal((text.match(/Hồi chiêu:/g) || []).length, 1);
      assert.ok(lobby.garage.skills[(base + suffix) + ":1"].description.includes("#COLOR_fff333_Chuẩn_END#"));
    }
    const r = skillText(base + 401);
    assert.ok(r.includes(passive));
    assert.match(r, /185.*100% công vật lý.*5% máu đã mất.*2 lượt.*4 giây.*Hồi chiêu: 8 giây\/lượt/s);
    assert.match(skillText(base + 201), /360.*75%.*1,5 giây.*167%.*5% máu đã mất.*Hồi chiêu: 6 giây/s);
    assert.match(skillText(base + 211), /75%.*1,5 giây/);
    assert.match(skillText(base + 301), /192.*3 giây.*85%.*268%.*10% máu đã mất.*5% máu hiện tại.*Hồi chiêu: 30 giây/s);
    for (const suffix of [303, 304, 305]) assert.match(scene.buffs[base + suffix].szBuffDesc, /3 giây.*85%/);
  }
});

import {zoroSkillFx} from "../client/dist/bundles/zoro.js";
import {erlangSkillFx} from "../client/dist/bundles/duong_tien.js";

test("Golden Monster is SS in the owned list and skin filters, Barbatos is SSS", () => {
  const rows = lobby.presentation.skinCandidates[10000040];
  for (const [id, tier] of [[2907002,4], [2904013,5]]) {
    assert.equal(rows.find(s => s.itemId === id).quality, tier);
    assert.equal(lobby.garage.items[id].quality, tier);
  }
});

test("Barbatos R plays both 13-frame slashes with a two-frame lead", () => {
  const fx = scene.exhibits[75031].resources.szFireEffectSwf.derived;
  assert.equal(fx.frames.length, 15);
  assert.equal(fx.timing.nominalTickMs, 1000 / 24);
  const last = fx.frames.at(-1);
  assert.equal(last.sx + last.w, fx.asset.width);
  assert.equal(last.sy + last.h, fx.asset.height);
});

test("Only Barbatos loads the eight sheets, including when Kakashi borrows the skill", () => {
  const tank = scene.dependencyManifests.tanks[10000040];
  const paths = skin => (tank.skins?.[skin] ?? tank.baseByExternal[skin]).logicalResources.filter(p => p.startsWith("wolf/"));
  assert.equal(paths(10685).length, 8);
  assert.ok(paths(10685).every(p => p.startsWith("wolf/barbatos_")));
  assert.equal(paths(10400).length, 7);
  assert.ok(!paths(10400).some(path => /kimlang_(body|helm)\.png$/.test(path)));
  assert.ok(paths(10400).every(p => p.startsWith("wolf/kimlang_")));
  for (const skin of [243,244,245,10161,10162]) assert.deepEqual(paths(skin), []);
  for (const [id, name] of [[75001,"bolt"],[75021,"dash"]]) {
    assert.equal(scene.exhibits[id].resources.szBulletImage.logical, "wolf/barbatos_" + name + ".png");
    assert.equal(scene.exhibits[id].resources.szExplodeFileName.logical, "wolf/barbatos_spark.png");
  }
  for (const [id, name] of [[616202,"jet"],[616213,"cut"],[616303,"crown"]]) {
    assert.equal(scene.buffs[id].resources.szBuffSwf.logical, "wolf/barbatos_" + name + ".png");
  }
  for (const [id, look, expected] of [[75031,10685,"wolf/barbatos_whirl.png"],[75041,10685,"wolf/barbatos_nova.png"],[689411,10673,"duongtien/ring_red.png"]]) {
    const tankId = look === 10685 ? 10000040 : 10000087;
    const ex = scene.exhibits[id];
    for (const actor of [{tankId,externalId:look},{tankId:10000055,bbCopySkins:{[tankId]:look}}]) {
      const fx = zoroSkillFx(ex,{targetId:0},actor) || erlangSkillFx(ex,actor);
      assert.equal(fx.logical,expected);
    }
  }
  for (const id of [471,472,473,474,91471,91472,91473,91474]) {
    assert.ok(!Object.values(scene.exhibits[id].resources).some(a=>a?.logical?.startsWith("wolf/barbatos_")));
  }
});

import {wolfWhiteEffect, wolfWhirlScale, wolfProjectileScale} from "../client/dist/bundles/wolf.js";

test("Kim Lang keeps native R and Space with separate accents, dash trail and on-hit cut", () => {
  for (const [id, label, count] of [[91473, "whirl", 13], [91474, "roar", 20]]) {
    const fx = scene.exhibits[id];
    for (const actor of [{externalId:10400,tankId:10000040}, {tankId:10000055,bbCopySkins:{10000040:10400}}]) {
      const primary = zoroSkillFx(fx,{targetId:0},actor) || erlangSkillFx(fx,actor);
      assert.match(primary.logical, /kimlang_k/);
      assert.equal(fx.bbWolfAccent.logical, "wolf/kimlang_" + label + ".png");
      assert.equal(fx.bbWolfAccent.derived.frames.length, count);
    }
  }
  assert.equal(scene.exhibits[91471].resources.szBulletImage.logical, "wolf/kimlang_bolt.png");
  assert.equal(scene.exhibits[91472].resources.szBulletImage.logical, "wolf/kimlang_pounce.png");
  assert.equal(scene.buffs[914202].resources.szBuffSwf.logical, "wolf/kimlang_wake.png");
  assert.equal(scene.buffs[914213].resources.szBuffSwf.logical, "wolf/kimlang_impact.png");
  for (const id of [473, 474, 75031, 75041, 689411]) assert.equal(scene.exhibits[id].bbWolfAccent, undefined);
});

test("Only the shared regular Wolf shot is enlarged and Kim Lang keeps its native chassis and cannon", () => {
  assert.equal(wolfProjectileScale({templateId:314100}),1.55);
  for (const templateId of [314201,616100,914100,351100]) assert.equal(wolfProjectileScale({templateId}),1);
  const look = scene.appearances[10400];
  assert.equal(look.body.source.logical, "m81335/godot/c/1040001.json");
  assert.equal(look.cannon.source.logical, "m81335/godot/c/1040000.json");
});

test("Only the three requested SSS skins have larger bodies in the lobby and battle", () => {
  const bundle = Object.values(imports).find(path => path.startsWith("./bundles/battle_view-"));
  const view = read("client/dist/" + bundle.split("?")[0]).toString();
  const fn = view.match(/export (function battleBodyScale\(externalId\) \{[\s\S]*?\n\})/)[1];
  const battleScale = Function("return (" + fn + ")")();
  for (const [id, lobby, battle] of [[10400,1.08,1.10],[10685,1.19,1.08],[10638,1.26,1.08]]) {
    assert.equal(lobbyBodyScale(id), lobby);
    assert.equal(battleScale(id), battle);
  }
  for (const id of [243,10161,10162,573,10637,10723,10673,undefined]) {
    assert.equal(lobbyBodyScale(id), 1);
    assert.equal(battleScale(id), 1);
  }
});

test("Golden Monster recolors the native E, R and taunt tracks without skipping frames", () => {
  const slash = scene.exhibits[473].resources;
  assert.equal(slash.szFireEffectSwf.derived.frames.length, 13);
  assert.equal(slash.szExplodeFileName.derived.frames.length, 12);
  for (const actor of [{tankId:10000040, externalId:10162}, {tankId:10000055, bbCopySkins:{10000040:10162}}]) {
    for (const id of [472,473,474,314202,314213,314303]) assert.ok(wolfWhiteEffect(id, actor));
    for (const id of [471,75031,91473,689411,579321]) assert.equal(wolfWhiteEffect(id, actor),false);
    for (const buffs of [{}, {7:{templateId:314306}}]) {
      assert.equal(wolfWhirlScale(scene.exhibits[473], {...actor,buffs}),wolfWhirlScale(scene.exhibits[473], {externalId:243,buffs}));
    }
  }
  for (const externalId of [243,244,245,10161,10400,10685]) {
    for (const id of [472,473,474,314202,314213,314303]) assert.equal(wolfWhiteEffect(id, {externalId}),false);
  }
});

test("Khiêu Khích lasts 3s and the personal 5s boost expands only Wolf's whirl", () => {
  const buff = scene.buffs[314306];
  assert.equal(buff.iPersistTime, 5000);
  assert.ok(buff.resources.szBuffIcon?.url);
  const boosted = {buffs: {7: {templateId: 314306}}};
  for (const prefix of [314000, 616000, 914000]) {
    const id = prefix + 301;
    assert.equal(lobby.garage.skills[id + ":1"].name, "Khiêu Khích");
    assert.equal(scene.skills[id].szName, "Khiêu Khích");
    assert.match(skillText(id), /192.*3 giây.*5 giây.*75%.*185.*324.*đi theo.*0,15 giây/s);
    assert.match(skillText(prefix + 101), /PHẢN ĐÒN.*25% cơ hội.*50%.*cách nhau ít nhất 0,5 giây.*0,15 giây/s);
    const fx = scene.exhibits[scene.skills[prefix + 401].iSkillEffectId];
    assert.equal(wolfWhirlScale(fx, boosted), 1.925);
    assert.equal(wolfWhirlScale(fx, {buffs: {}}), 1.1);
    assert.equal(wolfWhirlScale(scene.exhibits[scene.skills[id].iSkillEffectId], boosted), 1);
  }
  for (const id of [689411,579321]) assert.equal(wolfWhirlScale(scene.exhibits[id], boosted), 1);
});
