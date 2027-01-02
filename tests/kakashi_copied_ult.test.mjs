// Kakashi's copied ultimate and R: rules, aim, icon, signs and text on the client.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const drawnPaths = [];
const context = new Proxy({}, { get: (_, key) => (...args) => drawnPaths.push([key, ...args]), set: () => true });
globalThis.document = { createElement: () => ({ relList: { supports: () => true }, getContext: () => context }) };
const dist = new URL("../client/dist/", import.meta.url);
const { c3: luffyRow, c4: songokuRow, c5: castRules, bj: control } = await import(new URL("bundles/ui_asset_registry-934f8b9bc9f2.js", dist));
const kakashiModule = await import(new URL("bundles/kakashi_shock.js", dist));
const { copyIcon, copyState, copyTooltip, donorSkill, drawTomoe, installKakashiBattle, installKakashiUI, noteCopy } = kakashiModule;
const load = name => JSON.parse(readFileSync(new URL("../assets/html5/" + name + "_catalog.json", import.meta.url)));
const read = name => readFileSync(new URL("bundles/" + name, dist), "utf8");
const catalog = load("m6_asset");
installKakashiBattle(catalog);
const KAKASHI = 10000055;
const holding = (layers, rest = {}) => ({ tankId: KAKASHI, ...rest, buffs: { 1: { templateId: 330212, stackCount: layers } } });

test("the copy's kind comes from the Sharingan buff, then from memory, then from the id", () => {
  assert.equal(copyState({ tankId: 10000064, buffs: {} }, 339301, catalog), null);
  for (const id of [330201, 470201]) assert.equal(copyState(holding(1), id, catalog), null);
  assert.deepEqual(copyState(holding(3), 339301, catalog), { skill: 339301, ult: true, held: true, slot: 2, uses: 2 });
  assert.deepEqual(copyState(holding(1), 339401, catalog), { skill: 339401, ult: false, held: true, slot: 10, uses: 2 });
  for (const [layers, id, slot] of [[2,339201,1],[2,339401,10],[4,339301,2]]) {
    const copy = copyState(holding(layers), id, catalog);
    assert.deepEqual([copy.uses, copy.slot], [1, slot]);
    assert.match(copyTooltip({}, copy).description, /Còn .*1 lượt.*Giữ E 0,5 giây/);
  }
  const used = { tankId: KAKASHI, buffs: {} };
  noteCopy(used, { templateId: 330212, stackCount: 3 });
  noteCopy(used, { templateId: 330111, stackCount: 1 });
  assert.deepEqual(copyState(used, 361601, catalog), { skill: 361601, ult: true, held: false, slot: 2, uses: 0 });
  noteCopy(used, { templateId: 330212, stackCount: 1 });
  assert.equal(copyState(used, 339201, catalog).ult, false);
  const reconnected = { tankId: KAKASHI, buffs: {} };
  assert.deepEqual([339301, 819031, 339201, 339401].map(id => copyState(reconnected, id, catalog).slot), [2, 2, 1, 10]);
});

test("presses made for a stunned or charging donor work from the E button, skins included", () => {
  const rules = (id, slot = 1, tankId = KAKASHI) => castRules({ ...catalog.skills[id], nId: id }, slot, { tankId }, catalog);
  for (const id of [363601, 374321, 377311, 385321, 381501, 347421, 388431, 674321, 677311, 453421, 454421]) {
    const { borrowed, ignoreReady, ignoreCC } = rules(id);
    assert.deepEqual([borrowed, ignoreReady, ignoreCC], [true, true, true], String(id));
  }
  assert.equal(rules(385321).ignoreCooldown, true);
  assert.equal(rules(377311).ignoreCooldown, false);
  for (const id of [339301, 361301, 320401]) assert.equal(rules(id).ignoreReady, false, String(id));
  assert.equal(rules(377311, 1, 10000102).ignoreReady, false, "only Kakashi has them on E");
  assert.equal(donorSkill(677311, catalog), 377311);
  assert.equal(donorSkill(339301, catalog), 339301);
});

test("Luffy's and Songoku's ultimates reach as far as the copied form", () => {
  const luffy = { tankId: 10000046, space: 320401, dash: 1, punch: 2, markers: [], hakiMarkers: [],
    stages: [0, 1, 2, 3].map(n => ({ channelRange: 400 + n, channelAngle: 50 + n, channelMs: 2000 + n })) };
  const goku = { tankId: 10000042, space: 316301, teleport: 3, stages: [0, 1, 2].map(n => ({ beamRange: 700 + n, beamWidth: 90 + n, chargeMs: 600 + n })) };
  const kakashi = form => ({ tankId: KAKASHI, bbCopyForm: form });
  const arc = luffyRow(luffy, kakashi(3), catalog.skills[320401]);
  assert.deepEqual([arc.iRange, arc.iSRangeType, arc.iSRangeParam, arc.sectorAtHullCenter], [403, 2, 53, true]);
  const beam = songokuRow(goku, kakashi(2), catalog.skills[316301]);
  assert.deepEqual([beam.iRange, beam.iSRangeParam, beam.iReadyTime], [702, 92, 602]);
  assert.equal(songokuRow(goku, kakashi(), catalog.skills[316301]).iRange, 700);
});

test("a Gear that walks while punching lets Kakashi walk too", () => {
  const skills = { 320401: { iReadyTime: 3000, readyMoveBuffs: [5], bbMoveForms: [2, 3] } };
  const locked = (form, tankId = KAKASHI) => control({ tankId, hp: 1, buffs: {}, bbCopyForm: form,
    readyCast: { skillId: 320401, receivedAt: 0 } }, {}, 100, skills).movementBlocked;
  assert.deepEqual([locked(0), locked(2), locked(3), locked(2, 10000046)], [true, false, false, true]);
});

test("the E button shows the icon of the copied form", () => {
  const icons = kind => [0, 1].map(n => ({ e: kind + "e" + n, e1: kind + "a" + n, e2: kind + "b" + n, space: kind + "s" + n }));
  const kit = { luffyCombat: { dash: 1, punch: 2, space: 3 }, luffyV2: { icons: icons("l") },
    songokuCombat: { teleport: 4, space: 5 }, songokuV2: { icons: icons("g") } };
  const kakashi = { tankId: KAKASHI, bbCopyForm: 1 };
  assert.deepEqual([1, 2, 3, 4, 5, 6].map(id => copyIcon(kit, kakashi, id)), ["la1", "lb1", "ls1", "ge1", "gs1", null]);
  assert.equal(copyIcon(kit, { tankId: 10000046 }, 3), null);
  assert.equal(copyIcon({}, kakashi, undefined), null);
});

test("the tooltip of a copied ultimate shows Kakashi's price and cooldown", () => {
  const tip = { name: "x", description: "y", cooldownMs: 25000, mpCost: 40 };
  const copied = copyTooltip(tip, { ult: true, held: true });
  assert.deepEqual([copied.cooldownMs, copied.mpCost], [25000, 100]);
  assert.match(copied.description, /99%.*bằng chiêu cuối gốc.*y$/);
  assert.equal(copyTooltip(tip, { ult: true, held: false }).mpCost, 0);
  assert.match(copyTooltip(tip, { ult: false, held: true, uses: 2 }).description, /Còn .*2 lượt.*y$/);
  assert.equal(copyTooltip(tip, null), tip);
  for (const [skill, ms] of [[316301,16000], [318301,36000], [320201,25000], [342301,20000], [819031,0]]) {
    const actual = copyTooltip(tip, { ult: true, held: true, skill });
    assert.equal(actual.cooldownMs, ms);
    if (skill === 819031) assert.match(actual.description, /0,5 giây, 0,5 giây và 1,5 giây/);
  }
});

test("the tomoe under Kakashi show what he holds, for everybody", () => {
  const draw = (buffs, now = 1000) => {
    const out = [];
    const view = { camera: { zoom: 2 }, screenPoint: (x, y) => ({ x: 2 * x, y: 2 * y }), surface: { draw: (_, o) => out.push(o) } };
    drawTomoe(view, { buffs }, { x: 100, y: 50 }, now, .5);
    return out;
  };
  for (const [stackCount, count] of [[1, 1], [2, 1], [3, 3], [4, 3]]) {
    const seen = draw({ 1: { templateId: 330212, stackCount, receivedAt: 0 } });
    assert.equal(seen.length, count);
    for (const o of seen) {
      assert.ok(Math.abs(Math.hypot(o.x - 200, o.y - 100) - 94) < 1e-6);
      assert.ok(o.alpha > 0 && o.alpha < .5);
    }
  }
  assert.equal(draw({ 1: { templateId: 330111, stackCount: 1, receivedAt: 0 } }).length, 0);
  assert.equal(draw({ 1: { templateId: 330211, stackCount: 3, receivedAt: 0 } }).length, 0, "nothing under the copied tank");
  assert.ok(!drawnPaths.some(([name]) => name === "fillText"));
});

test("a small see-through eye turns above the copied tank for about 2 s", () => {
  const hold = (stackCount, receivedAt) => ({ 1: { templateId: 330212, stackCount, receivedAt } });
  const mine = { objectId: 1, tankId: KAKASHI, externalId: 10644, buffs: hold(1, 1000) };
  const target = { objectId: 2, externalId: 385, buffs: {} };
  const state = { selfObjectId: 1, actors: { 1: mine, 2: target } };
  const draw = (now, actor = target) => {
    const out = [];
    const view = { camera: { zoom: 1 }, screenPoint: (x, y) => ({ x, y }), surface: { draw: (art, props) => out.push({ art, ...props }) } };
    const above = drawTomoe(view, actor, { x: 70, y: 130 }, now, 1, state);
    assert.equal(out.length, 0, "nothing on the ground");
    above?.();
    return out;
  };
  kakashiModule.noteCopyTarget(mine, target);
  const [eye] = draw(1100);
  assert.ok(eye.x > 70 && eye.y < 130 && eye.width < 40 && eye.alpha <= .55);
  mine.buffs = {};  // Used at once: the sign still lasts.
  const [later] = draw(2400);
  assert.notEqual(later.rotation, eye.rotation);
  assert.ok(draw(2700)[0].alpha < .4);
  assert.equal(draw(2801).length, 0);
  assert.equal(draw(1100, { objectId: 4, buffs: {} }).length, 0);
  // An ultimate: the 1.5 s channel, then half a second.
  target.buffs = { 4: { templateId: 330211, casterId: 1, stackCount: 1, receivedAt: 5000 } };
  const first = draw(5100)[0].alpha;
  target.buffs[4].stackCount = 3;
  assert.ok(draw(6100)[0].alpha > first);
  target.buffs = {};
  mine.buffs = hold(3, 6500);
  kakashiModule.noteCopyTarget(mine, target);
  assert.equal(draw(6900).length, 1);
  assert.equal(draw(7001).length, 0);
  assert.equal(draw(180000).length, 0);
  mine.buffs = hold(3, 200000);
  kakashiModule.noteCopyTarget(mine, target);
  target.dead = true;
  assert.equal(draw(200100).length, 0);
});

test("Lôi Kích draws the stolen life into Kakashi in his skin's colour", () => {
  const out = [], caster = { objectId: 1, tankId: KAKASHI, externalId: 384, buffs: {} };
  const view = { camera: { zoom: 1 }, positions: new Map([[1, { x: 400, y: 0 }]]), screenPoint: (x, y) => ({ x, y }),
    surface: { draw: (art, props) => out.push(props) } };
  const target = { objectId: 2, buffs: { 9: { templateId: 330214, casterId: 1, stackCount: 1, receivedAt: 1000 } } };
  const mean = now => {
    out.length = 0;
    drawTomoe(view, target, { x: 0, y: 0 }, now, 1, { actors: { 1: caster, 2: target } })?.();
    return out.reduce((sum, o) => sum + o.x, 0) / out.length;
  };
  const early = mean(1120), late = mean(1330);
  assert.ok(early > 0 && late > early + 100 && late < 400);
  assert.ok(out.every(o => o.alpha > 0 && o.alpha <= 1 && Math.abs(o.y) < 60));
  mean(1500); assert.equal(out.length, 0);
});

test("the second use waits for the first one's effect with its own message", () => {
  const source = read("visual_fixes-xa463159c3ad.js");
  const body = source.slice(source.indexOf("bbSealed(p,t,e,m,i){"), source.indexOf("bbCopyTarget(t,e,i,s){"));
  const Input = new Function("P", "return class {" + body + "}")(m => ({ blockedSlots: Object.values(m.buffs).flatMap(b => b.seals) }));
  const sealed = (copy, buffs) => {
    const input = Object.assign(new Input(), { bbCopy: () => copy });
    const m = { buffs }, p = { blockedSlots: Object.values(buffs).flatMap(b => b.seals) };
    return input.bbSealed(p, 1, { self: { objectId: 1 }, geometry: {} }, m, 0);
  };
  const own = { 1: { casterId: 1, templateId: 304303, seals: [2] } }, enemy = { 1: { casterId: 2, templateId: 314303, seals: [1] } };
  assert.equal(sealed({ held: true, uses: 1, slot: 2 }, own), 2);
  assert.equal(sealed({ held: true, uses: 2, slot: 2 }, own), false);
  assert.equal(sealed({ held: true, uses: 1, slot: 2 }, enemy), true);
  assert.equal(sealed({ held: false, uses: 0, slot: 2 }, own), true);
  assert.match(source, /bbSeal===2\)return s\("control","Chiêu chép lượt trước còn hiệu lực/);
});

test("Long Sat on E distinguishes tap, drag, expiration and give-up across skins", () => {
  const source = read("visual_fixes-xa463159c3ad.js");
  const body = source.slice(source.indexOf("bbBeginDrop(s,t,e,i){"), source.indexOf("bbCopyUlt(e,t){"));
  const Input = new Function("longSatHoldMs","bbDropMs","return class {"+body+"}")(220,500);
  for (const k of [342301,447301,448301]) {
    for (const [ms, expected] of [[219,[3,0]],[220,[3,4]],[499,[3,4]],[500,[3,1]]]) {
      const sent = [], cd = {count:-1,nextChargeTime:2000,nextChargeRemainingMs:900};
      const input = Object.assign(new Input(), {
        bbCopied:()=>k, bbCopy:()=>({held:false,ult:true}),
        resolveCast:()=>({ready:true,cooldown:cd}),
        client:{useSkill(...args){sent.push(args[4]);return true}},
        sendCast(...args){sent.push(args[6])}, selectOrCast(){sent.push(0)}
      });
      input.bbBeginDrop("KeyE",1000,{},false);
      input.bbWatchCopy({},1000+ms,true);
      assert.deepEqual(sent, expected);
      sent.length=0;
      input.bbBeginDrop("KeyE",1000,{},false);
      cd.nextChargeRemainingMs=0;
      input.bbWatchCopy({},1300,true);
      assert.deepEqual(sent,[3]);
    }
  }
});

test("a hold previews the cross, a confirmed cancellation bursts above the hull", () => {
  const out = [], view = {camera:{zoom:1},screenPoint:(x,y)=>({x,y}),surface:{draw:(_,o)=>out.push(o)}};
  const actor = {bbCancelProgress:.5,buffs:{}};
  const draw = now => drawTomoe(view, actor, {x:100,y:100}, now, 1)?.();
  draw(50);
  assert.equal(out.length,1);
  actor.bbCancelProgress = 0;
  actor.buffs[9] = {templateId:330213,receivedAt:100};
  draw(200);
  assert.equal(out.length,8);
  assert.ok(out.at(-1).width > out[0].width && out.at(-1).y < out[0].y);
  draw(850);
  assert.ok(out.at(-1).alpha < .2);
  actor.buffs = {};
  draw(910);
  assert.equal(out.length,15);
});

test("copy buffs are known, need no art and stay out of the buff bar", () => {
  for (const id of [330211, 330212, 330213, 330214]) {
    assert.equal(catalog.buffs[id].nEffectType, 0);
    assert.equal(catalog.buffs[id].hudVisible, false);
    assert.deepEqual(catalog.dependencyManifests.runtime.buff[id], { logicalResources: [], missing: [] });
  }
});

test("the E text explains tap, hold and every cooldown", () => {
  const ui = { garage: load("m8_garage"), modes: load("m810_modes"), resources: new Map() };
  installKakashiUI(ui);
  for (const id of [330201, 470201]) {
    const { description, description2 } = ui.garage.skills[id + ":1"];
    for (const part of ["960", "600", "1,5 giây", "99%", "giữ tới khi dùng", "75%", "22,5 giây", "bằng chiêu gốc", "Chép xong nhận", "mỗi lần tung nhận thêm", "2 lượt", "Ichigo", "5 giây", "10 giây", "70%", "Hồi chiêu: 10 giây"]) assert.ok(description.includes(part), part);
    assert.doesNotMatch(description, /[\u4e00-\u9fff]/);
    assert.doesNotMatch(description2, /#|_END|_ER/);
    assert.doesNotMatch(description, /92%|1,2 lần/);
    assert.equal(catalog.skills[id].szDesc, description);
  }
});

test("every importer loads the same copy of the Kakashi and sage modules", () => {
  for (const file of ["kakashi_shock", "sage_wind"]) {
    const versions = ["ui_asset_registry-934f8b9bc9f2.js", "battle_view-a83da8382125.js", "visual_fixes-xa463159c3ad.js"]
      .flatMap(name => [...read(name).matchAll(new RegExp(file + "\\.js\\?v=(\\w+)", "g"))].map(m => m[1]));
    assert.ok(versions.length >= 2);
    assert.equal(new Set(versions).size, 1, file);
  }
});
