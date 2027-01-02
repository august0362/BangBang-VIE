import {artBytes, pictureSize} from "./art_file.mjs";
import {test} from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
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
const file = prefix => "client/dist/" + Object.values(imports).find(path => path.startsWith("./bundles/" + prefix)).split("?")[0];
const registry = read(file("ui_asset_registry-")).toString(), view = read(file("battle_view-")).toString();
const url = (source, name) => new URL(source.match(new RegExp(`"\\./(${name}\\.js\\?v=[^"]+)"`))[1], new URL("client/dist/bundles/", root));
const {M: Battle, bY: aimMode} = await import(new URL(file("ui_asset_registry-"), root));
const panther = await import(url(registry, "panther"));
const {zoroSkillFx} = await import(url(registry, "zoro"));
const {erlangSkillFx} = await import(url(registry, "duong_tien"));
const scene = await new Battle().loadCatalog();
const {ARMOR_BUFF, BURST_SKILL, FINALE_SKILL, GROUND_EXHIBIT, REST_BUFF, WAVE_SKILL, armorLevel, cannonRecoil, drawPantherArmor, installPantherBattle, pantherSkillFx, pantherSkillIcon, pantherWaveScale} = panther;

test("The registry and the battle view load the same copy of the bundle", () => {
  const input = read(file("visual_fixes-")).toString();
  for (const user of [view, input]) assert.equal(url(registry, "panther").href, url(user, "panther").href);
});

test("Ids and sizes match the server", () => {
  const kit = read("server/bangbang/gameplay/tanks/panther.py").toString();
  const value = name => Number(kit.match(new RegExp(`^${name} = (?:D\\(')?([\\d.]+)`, "m"))[1]);
  assert.equal(value("ARMOR_BUFF"), ARMOR_BUFF);
  assert.equal(value("WAVE_SKILL"), WAVE_SKILL);
  assert.equal(value("REST_BUFF"), REST_BUFF);
  assert.equal(value("FINALE_SKILL"), FINALE_SKILL);
  assert.equal(value("ARMOR_STEPS"), panther.ARMOR_STEPS);
  assert.equal(value("BURST_SKILL"), BURST_SKILL);
  assert.equal(value("BURST_RANGE"), panther.BURST_RANGE);
  const pair = name => kit.match(new RegExp(`^${name} = \\((\\d+), (\\d+)\\)`, "m")).slice(1).map(Number);
  const radius = pair("WAVE_RADIUS"), push = pair("WAVE_PUSH"), full = value("WAVE_PER_STACK") * value("ARMOR_STEPS") * 100, half = value("BURST_STEPS");
  assert.equal(radius[1], panther.WAVE_RADIUS);
  const aimed = stackCount => panther.pantherSkillRange({buffs: {1: {templateId: ARMOR_BUFF, stackCount}}}, {nId: BURST_SKILL, iSelectRange: 1});
  assert.deepEqual([aimed(half).iSelectRange, aimed(20).iSelectRange, aimed(20).bbCircle, aimed(20).bbLanding], [...radius, true, true]);
  const other = {nId: 375201};
  assert.equal(panther.pantherSkillRange({buffs: {}}, other), other);
  const steps = value("ARMOR_STEPS"), rest = value("BURST_REST_MS") / 1000;
  assert.match(panther.ARMOR_DESC, new RegExp(`Giảm ${value("ARMOR_REDUCTION") * 100}% .*mất ${String(value("STACK_COST") * 100).replace(".", ",")}% máu tối đa thì tích 1 tầng, tối đa ${steps} tầng.*Từ ${half} tầng`));
  assert.match(panther.REST_DESC, new RegExp(`${rest} giây sau`));
  assert.equal(scene.buffs[REST_BUFF].iPersistTime, rest * 1000);
  const text = panther.BURST_DESC.replace(/#COLOR_\w{6}_|_END#/g, "");
  assert.match(text, new RegExp(`tầm ${value("BURST_RANGE")} .*Từ ${half} đến ${steps} tầng: sát thương ${full * half / steps}% đến ${full}% máu tối đa, ` +
    `bán kính ${radius[0]} đến ${radius[1]}, đẩy lùi ${push[0]} đến ${push[1]}.*${rest} giây sau`));
  // The last cut of Space: text, server and drawing agree.
  assert.equal(value("SPACE_RANGE"), 288);
  for (const id of [375301, 675301]) assert.equal(scene.skills[id].iRange, value("SPACE_RANGE"));
  const space = scene.skills[375301].szDesc2.replace(/#COLOR_\w{6}_|_END#/g, "");
  assert.match(space, /288.*6 nhát.*245%.*Space.*408.*70%.*30%.*350%.*15%/);
  assert.match(space, new RegExp(`${Math.round(value("SLASH_POWER") * 100)}%.*rộng ${value("FINALE_RADIUS")} .*${Math.round(value("FINALE_POWER") * 100)}%.*đẩy lùi ${value("FINALE_PUSH")}`, "s"));
});

test("The button, the wave and the ground are drawn at the size of the hit area", () => {
  const button = scene.skills[BURST_SKILL];
  assert.deepEqual([button.iSType, button.iRange, button.iSelectRange, button.iCoolTime], [1, panther.BURST_RANGE, panther.WAVE_RADIUS, 0]);
  assert.equal(button.resources.szIconPath1.logical, "panther/icon_burst_base.png");
  assert.equal(scene.modePresentation.skillText[BURST_SKILL].description, panther.BURST_DESC);  // the tooltip in battle
  assert.equal(aimMode(button, BURST_SKILL), "point");  // Without this the client refuses the key.
  assert.deepEqual([scene.skills[WAVE_SKILL].iSkillEffectId, scene.skills[WAVE_SKILL].iSkillEffectId2], [WAVE_SKILL, GROUND_EXHIBIT]);
  assert.deepEqual([scene.skills[FINALE_SKILL].iSkillEffectId, scene.skills[FINALE_SKILL].iSkillEffectId2], [FINALE_SKILL, GROUND_EXHIBIT]);
  for (const [id, frames, layer] of [[WAVE_SKILL, 16, "above-actors"], [FINALE_SKILL, 16, "above-actors"], [GROUND_EXHIBIT, 9, "below-actors"]]) {
    const {lifecycle, resources} = scene.exhibits[id], sheet = resources.szFireEffectSwf.derived.frames;
    assert.deepEqual([sheet.length, lifecycle.layer, sheet[0].drawWidth, sheet[0].offsetX], [frames, layer, 540, -270]);
  }
  assert.equal(scene.exhibits[WAVE_SKILL].resources.szFireSound.logical, "panther/burst.wav");
  assert.equal(scene.exhibits[FINALE_SKILL].resources.szFireSound.logical, "panther/finale.wav");
  assert.deepEqual([scene.exhibits[WAVE_SKILL].bbShake, scene.exhibits[FINALE_SKILL].bbShake], [2, 2]);
  assert.deepEqual([scene.skills[BURST_SKILL].iSkillEffectId, scene.skills[BURST_SKILL].iSkillEffectId2], [BURST_SKILL, null]);
  assert.deepEqual(Object.keys(scene.exhibits[BURST_SKILL].resources), ["szFireSound"]);  // the leap is heard, not drawn
  assert.equal(scene.exhibits[BURST_SKILL].resources.szFireSound.logical, "panther/leap.wav");
  // The event's second point carries the radius; other skills are never scaled.
  const event = (skillId, radius) => ({skillId, startX: 400, startY: 300, x: 400 + radius, y: 300});
  assert.deepEqual([220, 110].map(radius => pantherWaveScale(event(WAVE_SKILL, radius))), [1, .5]);
  assert.equal(pantherWaveScale(event(FINALE_SKILL, 200)), 200 / 220);
  assert.equal(pantherWaveScale(event(375201, 110)), 1);
  assert.match(registry, /wolfWhirlScale\(_, zoroCaster\) \* pantherWaveScale\(o\)/);
});

test("Every skin preloads only its own colour, and the files are intact", () => {
  const sizes = {armour_hull: [1280, 960], armour_cannon: [640, 480], burst: [1600, 1600], finale: [1600, 1600], ground: [900, 900],
    icon_armour: [128, 128], icon_burst: [128, 128], icon_rest: [128, 128]};
  const tank = scene.dependencyManifests.tanks[10000100];
  for (const [skin, look] of [[814, "base"], [815, "base"], [816, "gold"], [10698, "ss"]]) {
    const list = (tank.baseByExternal[skin] ?? tank.skins[skin]).logicalResources.filter(name => name.startsWith("panther/"));
    assert.deepEqual(list.sort(), [...Object.keys(sizes).map(name => `panther/${name}_${look}.png`), "panther/burst.wav", "panther/finale.wav", "panther/leap.wav"].sort(), skin);
    for (const [name, size] of Object.entries(sizes)) {
      const asset = scene.assets[`panther/${name}_${look}.png`], bytes = artBytes(asset);
      assert.equal(createHash("sha256").update(bytes).digest("hex"), asset.sha256);
      assert.deepEqual(pictureSize(bytes), size);
    }
  }
});

test("Only Black Panther's own rows are added; other tanks keep their effects", () => {
  const catalog = {skills: {375201: {nId: 375201}, 375210: {nId: 375210}, 351321: {nId: 351321}}, buffs: {361621: {nBuffId: 361621}}, exhibits: {689612: {nBulletId: 689612}}};
  const before = structuredClone(catalog);
  installPantherBattle(catalog);
  for (const [kind, own] of [["skills", WAVE_SKILL], ["skills", BURST_SKILL], ["skills", FINALE_SKILL], ["buffs", ARMOR_BUFF], ["buffs", REST_BUFF],
    ["exhibits", WAVE_SKILL], ["exhibits", FINALE_SKILL], ["exhibits", GROUND_EXHIBIT], ["exhibits", BURST_SKILL]]) {
    assert.ok(catalog[kind][own], kind);
    delete catalog[kind][own];
  }
  assert.deepEqual(catalog, before);
});

test("Skin 816 is gold, the SS skin 10698 blue lightning, the others stay purple, and every other tank keeps its own colour", () => {
  // The same order as in the registry.
  assert.match(registry, /zoroSkillFx\(_,o,zoroCaster\)\|\|pantherSkillFx\(_,zoroCaster\)\|\|erlangSkillFx\(_, zoroCaster\)/);
  const ask = (id, caster) => {
    const exhibit = scene.exhibits[id];
    return (zoroSkillFx(exhibit, {targetId: 0}, caster) || pantherSkillFx(exhibit, caster) || erlangSkillFx(exhibit, caster))?.logical;
  };
  for (const [externalId, look] of [[814, "base"], [815, "base"], [816, "gold"], [10698, "ss"]]) {
    const actor = {tankId: 10000100, externalId};
    assert.equal(ask(WAVE_SKILL, actor), `panther/burst_${look}.png`);
    assert.equal(ask(FINALE_SKILL, actor), `panther/finale_${look}.png`);
    assert.equal(ask(GROUND_EXHIBIT, actor), `panther/ground_${look}.png`);
    assert.equal(pantherSkillIcon(actor, BURST_SKILL).logical, `panther/icon_burst_${look}.png`);
    for (const [id, icon] of [[ARMOR_BUFF, "armour"], [REST_BUFF, "rest"]]) {
      const buff = scene.buffs[id];
      assert.equal((buff.bbSkinIcons[externalId] ?? buff.resources.szBuffIcon).logical, `panther/icon_${icon}_${look}.png`);
    }
    assert.equal(pantherSkillIcon(actor, 375201), null);
  }
  assert.equal(ask(689612, {tankId: 10000087, externalId: 10673}), "duongtien/plant_red.png");
  assert.equal(ask(689612, {tankId: 10000087, externalId: 10672}), "duongtien/plant_gold.png");
  assert.match(registry, /zoroSkillIcon\(s,r,id\)\|\|pantherSkillIcon\(r,id\)/);
  assert.match(view, /m\.templateId === ARMOR_BUFF\) \{\s*if \(!r\) drawPantherArmor\(/);
});

test("Twenty stacks fill five steps and a clearly different full row", () => {
  assert.deepEqual([1, 3, 4, 6, 7, 10, 11, 13, 14, 19, 20, 99].map(armorLevel), [0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5]);
  assert.deepEqual([-1, 0, 84, 130, 200, 300].map(cannonRecoil), [0, 0, 20, 16, 12, 0]);
});

test("Hull and cannon overlays follow their own angle, in the colour of the skin", () => {
  const draw = (stackCount, now, lastFire, receivedAt = 0, externalId = 814) => {
    const calls = [];
    const fake = {
      effects: {lastFire: new Map(lastFire == null ? [] : [[7, lastFire]])}, positions: new Map([[7, {}]]),
      drawFrame: (asset, frame, x, y, angle, alpha, placement, additive) => calls.push([asset.logical, frame.sy / frame.h, x, y, angle, alpha, !!additive]),
    };
    drawPantherArmor(fake, {objectId: 7, tankId: 10000100, externalId}, {stackCount, receivedAt}, {pos: {x: 100, y: 50}, hull: 1, cannon: 0, now, opacity: 1});
    return calls;
  };
  assert.deepEqual(draw(6, 1000), [
    ["panther/armour_hull_base.png", 1, 100, 50, 1, 1, false], ["panther/armour_cannon_base.png", 1, 100, 50, 0, 1, false]]);
  assert.deepEqual(draw(20, 1000, null, 0, 816).map(call => call[0]), ["panther/armour_hull_gold.png", "panther/armour_cannon_gold.png"]);
  assert.deepEqual(draw(20, 1000, null, 0, 10698).map(call => call[0]), ["panther/armour_hull_ss.png", "panther/armour_cannon_ss.png"]);
  // The cannon overlay slides back with the cannon after a shot.
  assert.deepEqual(draw(20, 1000, 900).map(call => call[3]), [50, 70]);
  // New energy flashes, drained energy does not.
  assert.equal(draw(9, 2100, null, 2000).length, 4);
  assert.equal(draw(8, 3100, null, 3000).length, 2);
  assert.deepEqual(draw(20, 4000, null, 4000).map(call => call[6]), [false, false, true, true]);
});

test("All eleven burst sizes add a ring with sparks and brighten the front evenly", () => {
  for (let i = 0; i <= 10; i++) {
    const calls = [], scale = (150 + 7 * i) / 220;
    panther.drawPantherWave((...args) => calls.push(args), {}, 1, 4, 5, {scaleX: scale, scaleY: scale});
    assert.equal(calls.length, 1 + i);
    assert.equal(calls.at(-1)[6].scaleX, scale);
    assert.ok(Math.abs(calls.at(-1)[5] - (.55 + .045 * i)) < 1e-8);
  }
  assert.match(registry, /d.exhibitId===375432 .*drawPantherWave/);
});

test("Garage HP and Killmonger name, sorting and SS quality survive a second load", () => {
  const catalog = name => JSON.parse(read("assets/html5/" + name + "_catalog.json"));
  const garage = catalog("m8_garage"), hud = catalog("m7_robo_ui"), presentation = catalog("m83_presentation");
  const ui = {garage, hud, presentation, pve: catalog("m81314_assets")};
  panther.installPantherUI(ui);
  panther.installPantherUI(ui);
  const hp = [1, 2, 3, 4, 5, 6].map(level => garage.levels["10000100:" + level].stats.iHp);
  assert.deepEqual(hp, [3124,3249,3437,3687,3998,4373].map(old => Math.round(old * 1.05)));
  const item = garage.items[2910012], template = ui.pve.templates.ItemTemplate_table.find(row => row.nItemId === 2910012);
  for (const name of [item.name, item.nativeName, hud.skinNames[816], hud.skinNameBindings[816].rawName, template.szName])
    assert.equal(name, "Erik Killmonger");
  assert.equal(item.quality, garage.items[2910013].quality);
  assert.equal(template.iQuality, 4);
  const skin = id => presentation.skinCandidates[10000100].find(row => row.externalId === id);
  assert.deepEqual([skin(816).quality, skin(816).weight], [skin(10698).quality, skin(10698).weight]);
});
