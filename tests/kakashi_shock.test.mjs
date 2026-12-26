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
  assert.deepEqual([330321,330322,330323,330324].map(id => catalog.skills[id].iSelectRange), [228,288,346,415]);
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
    if (id % 1000 === 101) assert.match(row.description2, /CHAKRA • Tối đa 200, mỗi giây hồi 6/);
    assert.match(row.description, /ĐẠI LÔI ĐỘN|LÔI KÍCH|LÔI THUẤN/);
    if (id % 1000 === 301) {
      assert.match(row.description2, /Mở Thần Uy: nhận 2 lượt/);
      assert.match(row.description2, /để đóng sớm: thêm 1 lượt, nhưng không nổ/);
    } else if (id % 1000 === 401) {
      assert.match(row.description2, /NHẬN 2 LƯỢT LÔI THUẤN/);
    } else {
      assert.match(row.description2, /R Lôi Thiết Đao: 2 lượt/);
      assert.match(row.description2, /E chép thành công: 1 lượt\. • Mỗi lần tung chiêu đã chép: 1 lượt/);
    }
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
  for (const id of [330301, 470301, 330321]) {
    const desc = ui.modes.skillText[id].description;
    assert.match(desc, /#EN_315%_ER#.*#EN_360%_ER#.*#EN_432%_ER#.*#EN_518%_ER#/);
  }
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
  for (const [id,drawn,radius] of [[330161,120,120],[330162,120,120],[330321,200,228],[330322,200,288],[330323,200,346],[330324,200,415]]) {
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
  const sent = [], messages = [], aims = [];
  const actor = (objectId,camp,x) => ({objectId,tankId:camp===1?10000055:10000064,camp,hp:100,mp:150,x,y:500,position:{x,y:500},buffs:{},accountId:objectId,lifeEpoch:1});
  const slots = Object.fromEntries(Object.entries({0:330100,1:330201,2:330301,10:330401,...skills})
    .map(([slot,skillId]) => [slot,{slot:+slot,skillId,endTime:"0",nextChargeTime:"0",count:-1}]));
  const combat = {selfObjectId:1,actors:{1:actor(1,1,500),2:actor(2,2,700)},objects:{},skills:{1:slots},
    clock:{serverTimeMs:"100000",receivedAt:0},selfFireRate:800,fireReadyAt:null};
  const client = {combat,generation:1,state:{meta:{settings:{options:{skillSlot:quick}}}},canControl:() => true,
    sceneAssets:{catalog},move(){},cacheSkillDestination(x,y){aims.push([x,y]);return true},useSkill(...cast){sent.push(cast);return true}};
  const canvas = {addEventListener(){},removeEventListener(){},focus(){},setAttribute(){},removeAttribute(){},
    getBoundingClientRect:() => ({left:0,top:0,right:2000,bottom:2000,width:2000,height:2000})};
  let now = 1000;
  const input = new __Input({canvas,client,worldPoint:(x,y) => ({x,y}),now:() => now,onMessage:m => messages.push(m),
    getGeometry:() => ({width:2000,height:2000,visibleToSelf:() => true,skillCatalog:catalog.skills,buffCatalog:catalog.buffs}),
    settingsStore:{snapshot:() => ({gameplay:{autoFire:false},controls:{movementKeys:{}}}),getSnapshot(){return this.snapshot()},subscribe(){}}});
  const mouse = {button:0,clientX:700,clientY:500,pointerType:"mouse",type:"mousedown",preventDefault(){}};
  input.activate(now); input.pointerMove(mouse);
  return {input,sent,messages,aims,combat,slots,aim:__aim,mouse,run(ms){for (const end = now+ms; now<end;) {now += 10; input.tick(now)}},now:() => now};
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
  for (const [id,radius] of [[330321,228],[330324,415]])
    assert.deepEqual(aim(catalog.skills[id],{x:0,y:0},{x:300,y:0}).shape,{kind:"circle",radius});
});

const KEY_E = {code:"KeyE",key:"e",keyCode:69,type:"keydown",preventDefault(){}};
// layers: Sharingan buff 330212 (1 = E or R, 3 = ultimate, none = the copy is already in use).
async function copying(skillId, layers, extra = {}) {
  const game = await driver({1:skillId},[1]), {input,combat} = game, me = combat.actors[1];
  Object.assign(me,extra);
  if (layers) me.buffs[7] = {templateId:330212,instanceId:7,casterId:1,stackCount:layers,receivedAt:0};
  game.run(20);
  return {...game,me,press:() => input.keyDown(KEY_E),release:() => input.keyUp({...KEY_E,type:"keyup"})};
}

test("E: a tap uses the copy on release, holding 0.5 s drops it", async () => {
  // 339201: Ichigo's E, needs an enemy target. 339301: his ultimate.
  for (const [skill,layers] of [[339201,1],[339201,2],[339301,3],[339301,4]]) {
    const {sent,messages,slots,me,run,press,release} = await copying(skill,layers);
    press(); run(100); assert.equal(sent.length,0);
    release();
    assert.deepEqual(sent.map(c => [c[0],c[4]]),[[1,0]]);
    sent.length = 0;
    press(); run(600); release();
    assert.deepEqual(sent,[[1,0,0,0,1]]);
    slots[1] = {...slots[1],skillId:330201}; me.buffs = {}; run(20);
    assert.deepEqual(messages,["Đã bỏ chiêu sao chép."]);
  }
});

test("E with nothing copied: a tap copies E or R, holding 0.5 s copies the ultimate", async () => {
  const {sent,run,press,release} = await copying(330201,0);
  press(); assert.equal(sent.length,0); run(100); release();
  assert.deepEqual(sent,[[1,2,700,500,0]]);
  sent.length = 0;
  press(); run(480); assert.equal(sent.length,0);
  run(40); assert.deepEqual(sent,[[1,2,700,500,2]]);
  run(600); release();
  assert.equal(sent.length,1,"one hold sends one request");
});

test("the ultimate copy reaches 600, allies included, and says why it failed", async () => {
  const far = await copying(330201,0);
  const move = x => Object.assign(far.combat.actors[2],{x,position:{x,y:500}});
  move(1110); far.input.pointerMove({...far.mouse,clientX:1110});
  far.press(); far.run(600); far.release();
  assert.deepEqual(far.sent,[]);
  assert.match(far.messages[0],/Xa quá/);
  move(1090); far.combat.actors[2].camp = 1; far.input.pointerMove({...far.mouse,clientX:1090});
  far.press(); far.run(600); far.release();
  assert.deepEqual(far.sent,[[1,2,1090,500,2]]);
});

test("holding cancels a running E, R or ultimate, including across step changes", async () => {
  for (const id of [339201,339401]) {
    const e = await copying(id,0,{bbCopyUlt:false});
    e.press(); e.run(250); assert.equal(e.sent.length,0);
    assert.ok(e.me.bbCancelProgress > 0);
    e.slots[1].skillId = 339202;
    e.run(350); e.release();
    assert.deepEqual(e.sent,[[1,0,0,0,1]]);
    assert.equal(e.me.bbCancelProgress,0);
  }
  // 339305: the slash inside Ichigo's Bankai.
  const ult = await copying(339305,0,{bbCopyUlt:true});
  ult.press(); ult.run(600); ult.release();
  assert.deepEqual(ult.sent,[[1,0,0,0,1]]);
  ult.slots[1] = {...ult.slots[1],skillId:330201}; ult.run(20);
  assert.deepEqual(ult.messages,["Đã ngắt chiêu cuối sao chép."]);
});

test("each ultimate costs 100 Chakra, follow-up steps cost nothing", async () => {
  const first = await copying(339301,3,{mp:99});
  assert.equal(first.input.castAvailability(1,first.now()).reason,"mp");
  first.me.mp = 100;
  assert.equal(first.input.castAvailability(1,first.now()).ready,true);
  const second = await copying(339301,4,{mp:99});
  assert.equal(second.input.castAvailability(1,second.now()).reason,"mp");
  const later = await copying(339305,0,{mp:0,bbCopyUlt:true});
  assert.equal(later.input.castAvailability(1,later.now()).ready,true);
  const e = await copying(339201,1,{mp:0});
  assert.equal(e.input.castAvailability(1,e.now()).ready,!(catalog.skills[339201].iMpCost>0));
});

test("the donor's 'only the ultimate' seal leaves the E button open, an enemy's silence does not", async () => {
  // 377324 seals everything but the ultimate (mask 59).
  const {input,me,now} = await copying(377311,0,{bbCopyUlt:true});
  const seal = casterId => { me.buffs[9] = {templateId:377324,instanceId:9,casterId,stackCount:1,receivedAt:0}; };
  seal(1); assert.equal(input.castAvailability(1,now()).ready,true);
  seal(2); assert.equal(input.castAvailability(1,now()).ready,false);
});

test("no shot and no second copy while the ultimate is being copied", async () => {
  const {input,combat,sent,run,press,release,mouse,now} = await copying(330201,0);
  combat.actors[2].buffs[5] = {templateId:330211,instanceId:5,casterId:1,stackCount:1,receivedAt:0};
  input.autoFire = true; run(1000);
  press(); run(100); release();
  assert.deepEqual(sent,[]);
  press(); run(600); release();
  assert.deepEqual(sent,[[1,0,0,0,1]]);
  assert.equal(input.bbAimingUlt(now()),true);
  combat.actors[2].buffs = {}; run(20);
  assert.equal(input.bbAimingUlt(now()),false);
  assert.ok(sent.length>1,"shooting comes back");
});

test("Luffy's copied ultimate follows the mouse without holding a key", async () => {
  catalog.luffyCombat = {tankId:10000046,space:320401,dash:320901,punch:320301,markers:[],hakiMarkers:[],
    stages:[{channelRange:400,channelMs:2000,channelAngle:60}]};
  try {
    const {input,me,sent,run,aims,mouse} = await copying(320401,0,{bbCopyUlt:true,readyCast:{skillId:320401,receivedAt:900}});
    input.autoFire = true; run(100);
    input.pointerMove({...mouse,clientX:640,clientY:700}); run(100);
    assert.deepEqual(aims.at(-1),[640,700]);
    assert.deepEqual(sent,[]);
    me.readyCast = null; aims.length = 0; run(100);
    assert.deepEqual(aims,[]);
  } finally { delete catalog.luffyCombat; }
});
