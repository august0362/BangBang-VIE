import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { installKakashiBattle, installKakashiUI, kakashiIcons, kakashiPinkIcons, kakashiStrike, kakashiStun } from "../client/dist/bundles/kakashi_shock.js";

const load = name => JSON.parse(readFileSync(new URL("../assets/html5/"+name+"_catalog.json",import.meta.url)));
const dist = new URL("../client/dist/",import.meta.url);
const html = readFileSync(new URL("index.html",dist),"utf8");
const {imports} = JSON.parse(html.match(/<script type="importmap">(.+?)<\/script>/)[1]);
const bundle = name => new URL(Object.values(imports).find(p => p.startsWith("./bundles/"+name)),dist);
globalThis.document = {createElement: () => ({relList: {supports: () => true}})};

const catalog = load("m6_asset");
catalog.modePresentation = {skillText: load("m810_modes").skillText};
installKakashiBattle(catalog);

test("new skills exist, cost nothing and are aimed at a point", () => {
  assert.equal(catalog.skills[330161].iSType, 1);
  assert.deepEqual([330321,330322,330323,330324].map(id => catalog.skills[id].iSelectRange), [240,288,346,415]);
  assert.equal(catalog.skills[330161].iRange, 480);
  for (const id of [330161,330321,330322,330323,330324]) {
    assert.equal(catalog.skills[id].iSType, 1);
    assert.equal(catalog.skills[id].nId, id);
    assert.ok(!catalog.skills[id].iMpCost && !catalog.skills[id].iCoolTime && !catalog.skills[id].iReadyEffect);
  }
  assert.equal(catalog.skills[330301].iMpCost, 75);
  assert.equal(catalog.skills[330411].iCoolTime, load("m6_asset").skills[330411].iCoolTime);
});

test("both charge counters show an icon, a count and the right countdown on both skins", () => {
  for (const [id,set] of [[330111,kakashiIcons],[470111,kakashiPinkIcons]]) {
    assert.equal(catalog.buffs[id].resources.szBuffIcon, set.blink);
    assert.equal(catalog.buffs[id].hudHideExistTime, false);
  }
  assert.equal(catalog.buffs[330112].resources.szBuffIcon, kakashiIcons.shock);
  assert.equal(catalog.buffs[330112].bbSkinIcons[10644], kakashiPinkIcons.shock);
  assert.equal(catalog.buffs[330112].hudHideExistTime, true);
  for (const id of [330111,470111,330112]) assert.ok(catalog.buffs[id].hudVisible && catalog.buffs[id].hudStackCountVisible);
  assert.ok(catalog.dependencyManifests.runtime.buff[330112]);
});

test("HUD, garage and tooltips are patched without leftover Chinese or markup", () => {
  const ui = {hud: load("m7_robo_ui"), garage: load("m8_garage"), modes: load("m810_modes"), resources: new Map()};
  installKakashiUI(ui);
  assert.equal(ui.hud.skills[330321].asset, kakashiIcons.storm);
  for (const id of [330101,470101,330301,470301,330401,470401]) {
    const row = ui.garage.skills[id+":1"];
    assert.match(row.description, /ĐẠI LÔI ĐỘN|LÔI KÍCH/);
    for (const text of [row.description, row.nativeDescription, ui.modes.skillText[id].description])
      assert.doesNotMatch(text, /[\u4e00-\u9fff]/);
    assert.doesNotMatch(row.description2, /#|_END|_ER/);
    assert.equal(row.name, load("m8_garage").skills[id+":1"].name);
  }
  assert.equal(ui.hud.skills[330324].asset, kakashiIcons.storm);
  assert.equal(ui.hud.skills[470141].asset, kakashiPinkIcons.blink);
  assert.equal(ui.hud.kakashiPink[330161], kakashiPinkIcons.shock);
  assert.equal(ui.hud.kakashiPink[330323], kakashiPinkIcons.storm);
  assert.equal(ui.modes.skillText[330321].name, "Đại Lôi Độn");
  assert.equal(catalog.modePresentation.skillText[330161].name, "Lôi Kích");
});

test("each look preloads exactly its own art, and every file matches its record", () => {
  const manifests = catalog.dependencyManifests.tanks[10000055];
  for (const [look,suffix,icons] of [[383,"",""],[384,"_384",""],[385,"_385",""],[10644,"_10644_pink","_10644_pink"]]) {
    const manifest = manifests.baseByExternal[look] ?? manifests.skins[look];
    const art = manifest.logicalResources.filter(name => name.startsWith("kakashi/"));
    const names = [...["shock","blink_shock","storm","storm_10","storm_15","storm_20","stun"].map(n => n+suffix),
      ...["icon_shock","icon_blink_shock","icon_storm","icon_stun"].map(n => n+icons)].map(n => "kakashi/"+n+".png");
    assert.deepEqual([...art].sort(),names.sort());
    for (const asset of art.map(key => catalog.assets[key])) {
      const url = new URL(asset.url); url.search = "";
      const bytes = readFileSync(url);
      assert.equal(createHash("sha256").update(bytes).digest("hex"),asset.sha256);
      assert.deepEqual([bytes.readUInt32BE(16),bytes.readUInt32BE(20)],[asset.width,asset.height]);
      assert.ok(manifest.imageUrls.includes(asset.url));
    }
  }
});

test("every new id is registered with art that exists, without the other looks' sheets", () => {
  const {runtime} = catalog.dependencyManifests, icon = (...names) => names.map(n => "kakashi/icon_"+n+".png");
  const expected = {skill:{330161:icon("shock","shock_10644_pink")},
    buff:{330111:icon("blink_shock"),470111:icon("blink_shock_10644_pink"),330112:icon("shock","shock_10644_pink"),
      330145:icon("stun"),470145:[...icon("stun_10644_pink"),"kakashi/stun_10644_pink.png"]},scene:{}};
  for (const id of [330321,330322,330323,330324]) expected.skill[id] = icon("storm","storm_10644_pink");
  const marker = catalog.sceneItems[330151].resources;
  const native = runtime.scene[330151].logicalResources.filter(name => name !== marker.szRemoveSwf.logical);
  assert.equal(native.length,2);
  for (const id of [330161,330162,330321,330322,330323,330324]) expected.scene[id] = native;
  for (const [kind,rows] of Object.entries(expected)) for (const [id,names] of Object.entries(rows)) {
    assert.deepEqual([...runtime[kind][id].logicalResources].sort(),[...names].sort(),kind+id);
    for (const name of names) assert.equal(catalog.assets[name].logical,name);
  }
});

test("strike sheets follow the owner's skin and cover the real hit circle", () => {
  // Circle radius drawn in the sheet cell -> radius on the map.
  for (const [id,drawn,radius] of [[330161,120,120],[330162,120,120],[330321,200,240],[330322,200,288],[330323,200,346],[330324,200,415]]) {
    const item = catalog.sceneItems[id];
    for (const [look,suffix] of [[383,""],[384,"_384"],[385,"_385"],[10644,"_10644_pink"]]) {
      const {logical,derived} = kakashiStrike(item,{externalId:look});
      assert.ok(logical.endsWith(suffix+".png"));
      for (const frame of derived.frames) {
        assert.ok(Math.abs(drawn*frame.drawWidth/frame.w-radius)<1e-6);
        assert.equal(frame.drawWidth/frame.w,frame.drawHeight/frame.h);
        assert.ok(frame.sx+frame.w<=derived.asset.width && frame.sy+frame.h<=derived.asset.height);
      }
    }
    assert.equal(kakashiStrike(item,undefined).logical,item.resources.szRemoveSwf.logical);
  }
  const native = catalog.sceneItems[330151];
  assert.equal(kakashiStrike(native,{externalId:10644}),native.resources.szRemoveSwf);
});

test("the stun ring uses the caster's skin", () => {
  const source = catalog.buffs[330145].resources.szBuffSwf, sequence = {source,frames:source.derived.frames};
  assert.equal(kakashiStun({externalId:383},sequence,catalog),sequence);
  assert.equal(kakashiStun({externalId:385},sequence,catalog).sagePage.logical,"kakashi/stun_385.png");
  assert.equal(kakashiStun({externalId:385},{source:{logical:"x"}},catalog).sagePage,undefined);
  assert.equal(catalog.buffs[470145].resources.szBuffSwf.logical,"kakashi/stun_10644_pink.png");
});

test("the live registry loads with the Kakashi module", async () => {
  assert.ok(await import(bundle("ui_asset_registry-")));
});

// The gun's rhythm: only a real shot may start a new interval on the client.
test("a clicked shock does not delay the next bullet", () => {
  const source = readFileSync(bundle("visual_fixes-"),"utf8");
  const body = source.match(/bbNoteBasic\(k,o,e,r\)\{.+?:e\}/s)[0];
  const input = new Function("return {"+body+"}")();
  input.lastBasicRequestAt = 500;
  input.bbNoteBasic(330161,0,900,1000); assert.equal(input.lastBasicRequestAt,500);
  input.bbNoteBasic(470141,0,900,1000); assert.equal(input.lastBasicRequestAt,500);
  input.bbNoteBasic(470141,0,1400,1000); assert.equal(input.lastBasicRequestAt,1000);
  input.bbNoteBasic(330161,1,1600,1000); assert.equal(input.lastBasicRequestAt,1600);
});

// Drives the real input class: one press may spend one charge, a held button none.
test("holding the mouse sends the auto-fire flag after the first shot", () => {
  const source = readFileSync(bundle("visual_fixes-"),"utf8");
  const body = source.match(/bbManualFire\(e,t\)\{.+?return r\}/s)[0];
  const input = new Function("return {"+body+"}")();
  const held = [];
  Object.assign(input,{lastBasicRequestAt:0,bbStealthKey:()=>"",primaryCast(){held.push(this.bbHeld);return true}});
  input.bbClickAt = 1000; input.bbManualFire({},1050);  // The press is still waiting to be sent.
  input.bbManualFire({},1070);
  assert.deepEqual(held,[false,true]);
  assert.equal(input.bbHeld,false);
  assert.match(source,/if\(t===0&&this\.bbHeld\)option=1;/);
});

// The real input class on a fake match: Kakashi against one enemy.
async function driver(skills, quick) {
  const registry = bundle("ui_asset_registry-").href;
  let source = readFileSync(bundle("visual_fixes-"),"utf8");
  const name = source.match(/([\w$]+) as BattleInput/)?.[1] ?? "vt";
  source = source.replaceAll('"./ui_asset_registry-xaea911b380b.js"',JSON.stringify(registry))
    .replace(/from"\.\/([^"]+)"/g,(_,f) => "from"+JSON.stringify(new URL("bundles/"+f,dist).href));
  const {__Input, __aim} = await import("data:text/javascript;base64,"+
    Buffer.from(source+`\nexport{${name} as __Input,bt as __aim};`).toString("base64"));
  const sent = [], messages = [];
  const actor = (objectId,camp,x) => ({objectId,tankId:camp===1?10000055:10000064,camp,hp:100,mp:150,x,y:500,position:{x,y:500},buffs:{},accountId:objectId,lifeEpoch:1});
  const slots = Object.fromEntries(Object.entries({0:330100,1:330201,2:330301,10:330401,...skills})
    .map(([slot,skillId]) => [slot,{slot:+slot,skillId,endTime:"0",nextChargeTime:"0",count:-1}]));
  const combat = {selfObjectId:1,actors:{1:actor(1,1,500),2:actor(2,2,700)},objects:{},skills:{1:slots},
    clock:{serverTimeMs:"100000",receivedAt:0},selfFireRate:800,fireReadyAt:null};
  const client = {combat,generation:1,state:{meta:{settings:{options:{skillSlot:quick}}}},canControl:() => true,
    sceneAssets:{catalog},move(){},cacheSkillDestination(){},useSkill(...cast){sent.push(cast);return true}};
  const canvas = {addEventListener(){},removeEventListener(){},focus(){},setAttribute(){},removeAttribute(){},
    getBoundingClientRect:() => ({left:0,top:0,right:2000,bottom:2000,width:2000,height:2000})};
  let now = 1000;
  const input = new __Input({canvas,client,worldPoint:(x,y) => ({x,y}),now:() => now,onMessage:m => messages.push(m),
    getGeometry:() => ({width:2000,height:2000,visibleToSelf:() => true,skillCatalog:catalog.skills,buffCatalog:catalog.buffs}),
    settingsStore:{snapshot:() => ({gameplay:{autoFire:false},controls:{movementKeys:{}}}),getSnapshot(){return this.snapshot()},subscribe(){}}});
  const mouse = {button:0,clientX:700,clientY:500,pointerType:"mouse",type:"mousedown",preventDefault(){}};
  input.activate(now); input.pointerMove(mouse);
  return {input,sent,messages,slots,aim:__aim,mouse,run(ms){for (const end = now+ms; now<end;) {now += 10; input.tick(now)}},now:() => now};
}

test("one click with the storm or the copy selected casts it once", async () => {
  for (const [slot,skill] of [[2,330322],[1,330201]]) {
    const {input,sent,mouse,run,now} = await driver({0:330161,[slot]:skill},[]);
    input.selectOrCast(slot,now()); assert.equal(input.selectedSlot,slot);
    input.pointerDown(mouse); run(80);
    assert.equal(sent.filter(c => c[0]===slot).length,1);
    assert.ok(sent.every(c => c[0]===slot || c[4]===1), "the held mouse spends no charge");
  }
});

test("a held mouse is flagged even before the charge reaches the client", async () => {
  const {input,sent,mouse,run} = await driver({},[]);
  input.pointerDown(mouse); run(1700);
  assert.deepEqual(sent.map(c => c[4]),[0,...Array(sent.length-1).fill(1)]);
  assert.ok(sent.length>=2);
});

test("a new storm tier keeps the aim and the circle has the tier's radius", async () => {
  const {input,slots,run,now,aim} = await driver({2:330321},[]);
  input.selectOrCast(2,now());
  slots[2] = {...slots[2],skillId:330322}; run(30);
  assert.equal(input.selectedSlot,2);
  slots[2] = {...slots[2],skillId:330301}; run(30);
  assert.equal(input.selectedSlot,0);
  for (const [id,radius] of [[330321,240],[330324,415]])
    assert.deepEqual(aim(catalog.skills[id],{x:0,y:0},{x:300,y:0}).shape,{kind:"circle",radius});
});

test("E: a tap uses the copy on release, holding 0.5 s drops it", async () => {
  // 339201: Ichigo's E, needs an enemy target.
  const {input,sent,messages,slots,run,now} = await driver({1:339201},[1]);
  const key = {code:"KeyE",key:"e",keyCode:69,type:"keydown",preventDefault(){}};
  const press = () => input.keyDown(key), release = () => input.keyUp({...key,type:"keyup"});
  run(20);
  press(); run(100); assert.equal(sent.length,0);
  release();
  assert.deepEqual(sent.map(c => [c[0],c[4]]),[[1,0]]);
  sent.length = 0;
  press(); run(600); release();
  assert.deepEqual(sent,[[1,0,0,0,1]]);
  slots[1] = {...slots[1],skillId:330201}; run(20);
  assert.deepEqual(messages,["Đã bỏ chiêu sao chép."]);
  sent.length = 0;
  press(); assert.equal(sent.length,1,"copying itself stays instant");
});
