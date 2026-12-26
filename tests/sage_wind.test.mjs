import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { narutoSkins, sagePortraitSequence, sageProjectile, trackCloneHit, drawCloneHits, installSageBattle, installSageUI, sageVortex, sageSequence } from "../client/dist/bundles/sage_wind.js";

const load = name => JSON.parse(readFileSync(new URL("../assets/html5/"+name+"_catalog.json",import.meta.url)));
const catalog = load("m6_asset");
const hud = load("m7_robo_ui");
installSageBattle(catalog);
const garage = {};
installSageUI({hud,garage});

test("Hiền Nhân registers the complete native skin and both HUD assets", () => {
  const skin = catalog.appearances[10944];
  assert.equal(skin.body.frames.length,8);
  assert.equal(skin.cannon.frames.length,1);
  const manifest = catalog.dependencyManifests.tanks[10000044].skins[10944];
  const art = manifest.logicalResources.filter(name => name.startsWith("sage/"));
  assert.equal(art.length,17);
  for (const asset of [...art.map(key => catalog.assets[key]), hud.portraits[10944].asset]) {
    const bytes = readFileSync(new URL(asset.url));
    assert.equal(createHash("sha256").update(bytes).digest("hex"),asset.sha256);
    assert.equal(bytes.readUInt32BE(16),asset.width);
    assert.equal(bytes.readUInt32BE(20),asset.height);
    assert.equal(bytes[25],6); // RGBA
  }
  for (const part of [skin.body,skin.cannon]) assert.ok(manifest.imageUrls.includes(part.source.url));
});

test("Hiền Nhân shares icons between garage, hotbar and buff strip", () => {
  for (const [skill,buff] of [[318101,318111],[318201,318202],[318301,318311],[318401,318414]]) {
    const icon = hud.sageIcons[skill];
    assert.equal(icon, garage.sageIcons[skill]);
    assert.equal(icon, catalog.buffs[buff].bbSkinIcons[10944]);
    assert.notEqual(icon.url, hud.skills[skill]?.asset?.url);
    assert.equal(icon.width,96);
    assert.equal(icon.height,96);
  }
});

test("palette variants preserve game animation frames and stay skin specific", () => {
  let checked = 0;
  for (const source of Object.values(catalog.assets)) {
    if (!source.logical?.includes("xuanwo")) continue;
    const original = catalog.derivedAssets[source.derivedRef]?.asset || source;
    const sequence = {source,frames:[{}]};
    assert.equal(sageSequence({externalId:293},sequence,catalog),sequence);
    const variant = sageSequence({externalId:10944},sequence,catalog);
    if (!variant.sagePage) continue;
    assert.equal(variant.frames,sequence.frames);
    assert.equal(variant.sagePage.width,original.width);
    assert.equal(variant.sagePage.height,original.height);
    checked++;
  }
  assert.equal(checked,7);
});

test("vortex rotation follows the server tier without changing the radius", () => {
  const state = {actors:{1:{externalId:10944}}};
  const calls = [];
  const view = {prepared:{catalog},drawFrame(...args){calls.push(args);return true}};
  for (let tier=0;tier<=4;tier++) {
    const item = catalog.sceneItems[318304+tier];
    assert.equal(item.windRate,1+tier/2);
    assert.equal(item.nCampRadius,144);
    assert.ok(sageVortex(view,state,{ownerId:1,x:50,y:60},1000,item.windRate));
    assert.ok(Math.abs(calls.at(-1)[4]-calls[1][4]*item.windRate)<1e-6);
  }
  assert.ok(Math.abs(calls[1][4] - 4.6*1.5)<1e-6);
  assert.ok(Math.abs(calls[0][4] + 4.6*1.5*.56)<1e-6);
  const shot = {templateId:318301,objectId:1,startedAt:200};
  assert.ok(sageProjectile(view,state,shot,{x:87,y:96},300));
  assert.deepEqual(calls.at(-1).slice(2,4),[87,96]);
  assert.equal(calls.at(-1)[1].drawWidth,120);
  assert.ok(Math.abs(calls.at(-1)[4] - 1.7*1.5)<1e-6);
  state.actors[1].externalId = 293;
  assert.equal(sageVortex(view,state,{ownerId:1},1000,2),false);
});

test("Phân Thân tracks the caster skin, timed hits, cleanse and target life separately", () => {
  const target = {objectId:9,lifeEpoch:3};
  const actors = {9:target};
  for (const [i,externalId] of [293,294,295,10241,10944].entries()) {
    actors[i] = {externalId,lifeEpoch:1};
    trackCloneHit({actors},target,{casterId:i,instanceId:123+i,stackCount:2},3000,500);
    assert.equal(target.cloneHits[i].skin,externalId);
  }
  const hit = (instanceId,stackCount) =>
    trackCloneHit({actors},target,{casterId:4,instanceId,stackCount},1000,600);
  hit(128,1);
  hit(127,0);
  assert.equal(target.cloneHits[4].count,1);
  hit(128,0);
  assert.equal(target.cloneHits[4],undefined);
  assert.equal(target.cloneHits[1].count,2);
  const view = {positions:new Map()};
  drawCloneHits(view,{actors},[target],482);
  assert.equal(target.cloneHits[1].count,2);
  trackCloneHit({actors},target,{casterId:1,instanceId:0,stackCount:3},4500,500);
  drawCloneHits(view,{actors},[target],510);
  assert.equal(target.cloneHits[1].count,3);
  assert.equal(target.cloneHits[2].count,2);
  drawCloneHits(view,{actors},[target],4999);
  assert.equal(target.cloneHits[1].count,3);
  assert.equal(target.cloneHits[2],undefined);
  drawCloneHits(view,{actors},[target],5000);
  assert.equal(target.cloneHits,undefined);
  trackCloneHit({actors},target,{casterId:1,instanceId:0,stackCount:1},4500,5100);
  actors[1].lifeEpoch++;
  drawCloneHits(view,{actors},[target],5200);
  assert.equal(target.cloneHits,undefined);
  hit(129,4);
  target.lifeEpoch++;
  drawCloneHits(view,{actors},[target],645);
  assert.equal(target.cloneHits,undefined);
});

test("Only Hiền Nhân has cloth animation, with fixed pivots and no stand-alone aura", () => {
  const tank = catalog.dependencyManifests.tanks[10000044];
  for (const id of [293,294,295,10241,10944]) {
    const manifest = tank.baseByExternal[id] ?? tank.skins[id];
    assert.ok(!manifest.logicalResources.includes("sage/aura.png"));
    assert.equal(manifest.logicalResources.includes("sage/body_flow.png"),id===10944);
    assert.ok(manifest.logicalResources.includes("sage/clone_seal.png"));
    assert.equal(!!catalog.appearances[id].body.cloth,id===10944);
  }
  const {cloth} = catalog.appearances[10944].body;
  const portrait = sagePortraitSequence();
  for (const seq of [cloth,portrait]) {
    const image = readFileSync(new URL(seq.asset.url));
    assert.equal(createHash("sha256").update(image).digest("hex"),seq.asset.sha256);
    assert.equal(seq.frames.length,32);
    for(const f of seq.frames) {
      assert.ok(f.sx+f.w<=seq.asset.width && f.sy+f.h<=seq.asset.height);
      if(seq===cloth) assert.deepEqual([f.offsetX,f.offsetY],[-75,-75]);
    }
  }
});

test("Naruto lists each SSS appearance once and preserves its equip token", () => {
  const candidates = [
    {itemId:2904401,externalId:10241,owned:true,usable:false},
    {itemId:2915001,externalId:10241,owned:true,usable:true,itemUuid:"permanent"},
    {itemId:2904411,externalId:294,quality:2}
  ];
  for (const rows of [candidates,[...candidates].reverse()]) {
    const list=narutoSkins(rows,{externalId:10944});
    assert.equal(list.length,3);
    assert.equal(list.find(row=>row.externalId===10241).itemUuid,"permanent");
    assert.equal(list.find(row=>row.externalId===294).quality,2);
    assert.equal(list.filter(row=>row.quality===5).length,2);
    assert.equal(list.find(row=>row.active).equipmentToken,"level-look:10944");
  }
});

test("Ninja Hắc Ám loads native recolors and keeps native pivots and timelines", () => {
  const manifest=catalog.dependencyManifests.tanks[10000044].skins[10241];
  let count=0;
  for (const name of manifest.logicalResources.filter(name=>name.startsWith("sage/ink_"))) {
    const asset=catalog.assets[name];
    const bytes=readFileSync(new URL(asset.url));
    assert.equal(createHash("sha256").update(bytes).digest("hex"),asset.sha256);
    assert.equal(bytes.readUInt32BE(16),asset.width);
    assert.equal(bytes.readUInt32BE(20),asset.height);
    assert.equal(bytes[25],6);
    count++;
  }
  assert.equal(count,15);
  let matches=0;
  for(const source of Object.values(catalog.assets)) {
    const sequence={source,frames:[{}]};
    const variant=sageSequence({externalId:10241},sequence,catalog);
    if(!variant.sagePage)continue;
    const original=catalog.derivedAssets[source.derivedRef]?.asset || source;
    assert.equal(variant.frames,sequence.frames);
    assert.equal(variant.sagePage.width,original.width);
    assert.equal(variant.sagePage.height,original.height);
    matches++;
  }
  assert.equal(matches,11);
  const state={actors:{1:{externalId:10241}}};
  assert.equal(sageVortex({},state,{ownerId:1},500,2),false);
  assert.equal(sageProjectile({},state,{templateId:318301,objectId:1},{},1000),false);
  for(const id of [318101,318201,318301,318401]){
    assert.equal(hud.darkIcons[id].width,hud.skills[id].asset.width);
    assert.equal(hud.darkIcons[id].height,hud.skills[id].asset.height);
  }
  assert.equal(hud.darkIcons[318301],garage.darkIcons[318301]);
  assert.equal(catalog.buffs[318111].bbSkinIcons[10241],hud.darkIcons[318101]);
});

test("Hiền Nhân uses the 24 native Cửu Vĩ frames on its own page", () => {
  const source = catalog.assets[catalog.buffs[318111].resources.szBuffSwf.logical];
  const {frames} = catalog.derivedAssets[source.derivedRef];
  assert.equal(frames.length,24);
  const seq = sageSequence({externalId:10944},{source,frames},catalog);
  assert.equal(seq.sagePage.logical,"sage/fox.png");
  assert.equal(seq.frames,frames);
  for (const f of frames) {
    assert.ok(f.sx+f.w <= seq.sagePage.width && f.sy+f.h <= seq.sagePage.height);
  }
});

test("E counter rotates counterclockwise with a stationary numeral for each skin", () => {
  const target = {objectId:9,lifeEpoch:1};
  const calls = [], stack = [];
  let angle = 0;
  const context = {
    save(){stack.push(angle)}, restore(){angle=stack.pop()},rotate(r){angle+=r},
    drawImage(image,x){calls.push([x,angle])},fillText(n){calls.push([n,angle])},
    translate(){},scale(){},beginPath(){},arc(){},stroke(){},fill(){},strokeText(){}
  };
  const view = {prepared:{catalog},context,positions:new Map([[9,{x:80,y:80}]]),
    screenPoint:(x,y)=>({x,y}),camera:{zoom:1},store:{image:asset=>asset}};
  for (const [index,externalId] of [293,294,295,10241,10944].entries()) {
    const state = {actors:{1:{externalId,lifeEpoch:1},9:target}};
    for (let count=1;count<=4;count++) {
      trackCloneHit(state,target,{casterId:1,instanceId:1,stackCount:count},1000,100);
      calls.length=0;
      for (const now of [110,290,440,510]) drawCloneHits(view,state,[target],now);
      for(let i=0;i<8;i+=2) {
        assert.equal(calls[i][0],128*index);
        assert.deepEqual(calls[i+1],[count,0]);
        if (i>0) assert.ok(calls[i][1]<calls[i-2][1]);
      }
      assert.equal(stack.length,0);
    }
    drawCloneHits(view,state,[target],1100);
    assert.equal(target.cloneHits,undefined);
  }
});
