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
const {M: Battle, be: Lobby, cd: mountTooltip, tankSkillTooltipContent: tooltipContent} = await import(new URL("client/dist/" + file, root));
const lobby = new Lobby();
await lobby.load();
const scene = await new Battle().loadCatalog();

function skillPanel(skill) {
  const original = document.createElement;
  const node = tag => ({
    tag, style:{}, className:"", textContent:"", children:[],
    append(...items){this.children.push(...items)}, setAttribute(){}, removeAttribute(){},
    addEventListener(){}, removeEventListener(){}, remove(){},
  });
  const root = node("div");
  document.createElement = node;
  try {
    const dispose = mountTooltip(node("button"), root, skill);
    const nodes = n => [n,...n.children.flatMap(nodes)];
    const flat = nodes(root);
    dispose();
    return {text:flat.map(n=>n.textContent).join(" "), rows:flat.filter(n=>n.tag==="tr")
      .map(row=>row.children.map(cell=>cell.textContent))};
  } finally {document.createElement = original}
}

test("Phoenix descriptions match across garage, selection and combat, with no raw placeholders", () => {
  for(const prefix of [334,627,628]) {
    for(const suffix of ["010","011","021","022","023","031","041","231","271"]) {
      const id=prefix+suffix, slot=lobby.garage.skills[id+":1"], battle=scene.skills[id];
      assert.equal(slot.description,battle.szDesc);
      const text=tooltipContent(slot).runs.map(r=>r.text).join("");
      assert.equal(text.replaceAll("\n"," "),battle.szDesc2);
      assert.doesNotMatch(text, /#(ENTER|COLOR|PH|EN)|X Tấn Công|Nhận buff|Trạng thái va chạm/i);
      const panel=skillPanel(slot);
      assert.doesNotMatch(panel.text,/Giới thiệu|Thời gian CD/);
      if(suffix==="041"){
        assert.match(text,/192.*214%.*câm lặng.*35%.*1,5 giây.*NỘI TẠI.*30%.*hồi phục/is);
        assert.match(panel.text,/8 giây/);
      }
      if(suffix==="031"){
        assert.match(text,/khiên vỡ|vỡ khiên/i);
        assert.match(text,/288.*0,5 giây.*88%.*60%.*50%/s);
        assert.match(text,/hồi.*E.*R.*choáng.*2 giây/is);
      }
      if(["021","023"].includes(suffix)){
        assert.deepEqual(panel.rows,[
          ["Lượt","Bấm sớm","Sau khi đáp","Khi trúng địch"],
          ["2","240 ms","2 giây","Đốt lại 4 giây"],["3","160 ms","0,5 giây","Đốt 1% máu tối đa/giây"],
          ["4","100 ms","0,2 giây","−20% hai giáp, −50% hồi máu"],
          ["5","60 ms","0,05 giây","−25% hồi chiêu còn lại của Space"],
          ["6","40 ms","0,02 giây","Hồi ngay R và Space"],
        ]);
        assert.match(text,/5% hút máu.*5% thời gian.*3 giây.*30%/s);
        assert.match(text,/240 ms.*160 ms.*100 ms.*60 ms.*40 ms/s);
        assert.match(panel.text,/138%.*91%.*6 lượt.*6 giây/is);
      }
    }
    for(const [id,buff] of Object.entries(scene.buffs).filter(([id])=>id.startsWith(String(prefix)))){
      assert.ok(buff.szBuffDesc,id);
      assert.doesNotMatch(buff.szBuffDesc,/nhận buff|trạng thái va chạm|bất tử|VP bay|HP và choáng/i);
    }
  }
  assert.match(skillPanel(lobby.garage.skills["351201:1"]).text,/Giới thiệu/);
});

test("Phoenix armor, mitigation and duration agree across all skin families", () => {
  for (const prefix of [334, 627, 628]) {
    const buff = scene.buffs[prefix + "303"];
    assert.equal(buff.fEffectValA, 1.7);
    assert.equal(buff.iPersistTime, 2500);
    const id = prefix + "031";
    for (const desc of [buff.szBuffDesc, scene.skills[id].szDesc, lobby.garage.skills[id + ":1"].description]) {
      assert.match(desc, /170%.*70%.*25%.*sát thương chuẩn/is);
      assert.doesNotMatch(desc, /250%/);
    }
    for (const desc of [scene.skills[id].szDesc, lobby.garage.skills[id + ":1"].description,
                        scene.buffs[prefix + "304"].szBuffDesc]) {
      assert.match(desc, /50%.*máu hiện tại.*15%.*máu tối đa/is);
      assert.doesNotMatch(desc, /tiêu hao|còn ít nhất 1 máu|tối thiểu 5%|70% máu tối đa/i);
    }
    assert.match(scene.skills[id].szDesc, /hồi đầy máu/i);
    assert.equal(scene.skills[id].iCoolTime, 25000);
  }
});

test("Phoenix E and its free recast show each window and the cooldown after the chain", () => {
  for (const prefix of [334, 627, 628]) {
    const recast = scene.buffs[prefix + "232"];
    assert.equal(recast.iPersistTime, 2000);
    assert.match(recast.szBuffDesc, /2.*0,5.*0,2.*0,05.*0,02/);
    assert.doesNotMatch(recast.szBuffDesc, /xuyên tâm|đang cháy/i);
    for (const suffix of ["021", "023"]) {
      const id = prefix + suffix;
      assert.equal(scene.skills[id].iCoolTime, suffix === "021" ? 6000 : 0);
      for (const desc of [scene.skills[id].szDesc, lobby.garage.skills[id + ":1"].description]) {
        assert.match(desc, /trúng địch.*đáp xuống.*2.*0,5.*0,2.*0,05.*0,02/is);
        assert.match(desc, /bấm sớm.*cuối/i);
        assert.match(desc, /0,72 giây/);
        assert.match(desc, /6 lượt/);
        assert.match(desc, /6 giây.*kết thúc/i);
        assert.match(desc, /hụt.*kết thúc/is);
        assert.doesNotMatch(desc, /xuyên tâm|đang cháy|0,75 giây|từ lần lướt đầu/i);
      }
    }
  }
});

test("Phoenix burn explains the stronger tiers and resets against new targets", () => {
  for (const prefix of [334, 627, 628]) {
    for (const suffix of ["011", "041", "021", "023"]) {
      const id = prefix + suffix;
      for (const desc of [scene.skills[id].szDesc, lobby.garage.skills[id + ":1"].description]) {
        assert.match(desc, /2 giây.*4 giây/s);
        assert.match(desc, /1%.*máu tối đa.*20%.*giáp.*50%.*hồi máu/is);
        assert.doesNotMatch(desc, /cùng mục tiêu lần nữa|0,01 giây|0,1 giây/i);
        if (suffix === "011" || suffix === "041") {
          assert.match(desc, /3%.*công vật lý.*0,5%.*máu tối đa.*mục tiêu/is);
          assert.match(desc, /30%.*tốc đánh/);
          assert.doesNotMatch(desc, /#EN_3%_ER#/);
        }
      }
    }
    assert.equal(scene.skills[prefix + "041"].iCoolTime, 8000);
    assert.equal(scene.buffs[prefix + "111"].iStackCount,4);
    assert.match(scene.buffs[prefix + "111"].szBuffDesc,/1%.*20%.*50%/);
    assert.match(scene.buffs[prefix + "111"].szBuffDesc, /3%.*công vật lý.*0,5%.*máu tối đa/is);
    assert.match(scene.buffs[prefix + "112"].szBuffDesc, /30%/);
  }
});

// Exercise real key events with the cooldown, flight buffs and recast sent by PhoenixActions.
const inputFile = Object.values(imports).find(path => path.startsWith("./bundles/visual_fixes-"));
const inputSource = read("client/dist/" + inputFile).toString().replace(/from"\.\/([^"]+)"/g, (_, name) =>
  "from" + JSON.stringify(new URL(imports["./bundles/" + name] || "./bundles/" + name, new URL("client/dist/", root)).href));
const {B: BattleInput} = await import("data:text/javascript;base64," + Buffer.from(inputSource).toString("base64"));

function flightInput(prefix = 334, quick = true, tankId = 10000059) {
  let now = 1000, serial = 0;
  const sent = [], messages = [];
  const me = {objectId:1, tankId, hp:100, mp:150, lifeEpoch:1, camp:1, buffs:{}, position:{x:500,y:500}, x:500,y:500};
  const skills = {};
  function slot(suffix, endTime = "0") {
    skills[1] = {slot:1, skillId:prefix*1000+suffix, endTime, count:-1, nextChargeTime:"0"};
  }
  function buffs(...ids) {
    me.buffs = {};
    for (const id of ids) {
      const instanceId = ++serial;
      me.buffs[instanceId] = {templateId:id, instanceId, casterId:1, stackCount:1, receivedAt:now};
    }
  }
  const combat = {actors:{1:me}, skills:{1:skills}, selfObjectId:1, clock:{serverTimeMs:"100000",receivedAt:0}};
  const client = {combat, generation:1, state:{meta:{settings:{options:{skillSlot:quick?[1]:[]}}}},
    canControl:()=>true, sceneAssets:{catalog:scene}, useSkill(...args){sent.push(args);return true}};
  const canvas = {addEventListener(){}, focus(){}, removeAttribute(){}, setAttribute(){},
    getBoundingClientRect:()=>({left:0,top:0,right:2000,bottom:2000,width:2000,height:2000})};
  const input = new BattleInput({canvas,client,worldPoint:(x,y)=>({x,y}),now:()=>now,onMessage:m=>messages.push(m),
    getGeometry:()=>({width:2000,height:2000,visibleToSelf:()=>true,skillCatalog:scene.skills,buffCatalog:scene.buffs}),
    settingsStore:{get:()=>({gameplay:{autoFire:false}}),subscribe(){}}});
  function aim(x) {input.pointerMove({clientX:x,clientY:500})}
  function tap() {
    const e = {code:"KeyE", key:"e", keyCode:69, type:"keydown", preventDefault(){}};
    input.keyDown(e); input.keyUp({...e,type:"keyup"});
  }
  function fly(early = 160) {
    slot(21);
    skills[1].nextChargeTime = early ? String(100000+now+720-early) : "0";
    buffs(334210, 50353, 334261, 334212, 334252);
  }
  function landed(window = 2000) {
    buffs(334232);slot(23);
    Object.assign(Object.values(me.buffs)[0], {durationMs:window,expiresAt:now+window});
  }
  function tick(ms) {now+=ms;input.tick(now)}
  landed(); input.activate(now); aim(300);
  return {input,sent,messages,me,tap,fly,landed,buffs,slot,tick,aim};
}

test("quickcast sends exactly one aim at the opening of each early window, never a seventh", () => {
  for (const [family,tank] of [[334,10000059],[627,10000059],[628,10000059],[334,10000055]]) {
    const d = flightInput(family,true,tank);
    d.buffs(); d.slot(21); d.tap();
    assert.equal(d.sent.length,1);
    for (const [i,early] of [240,160,100,60,40,0].entries()) {
      d.fly(early); d.tick(720-early-1); d.tap();
      assert.equal(d.sent.length,i+1);
      d.tick(1); d.aim(600+i); d.tap(); d.aim(800); d.tap();
      assert.equal(d.sent.length,Math.min(i+2,6));
      if (early) assert.deepEqual(d.sent.at(-1).slice(0,4),[1,0,600+i,500]);
      d.tick(early);
    }
    assert.deepEqual(d.messages,[]);
  }
});

test("too early or blocked E never waits to fire after landing", () => {
  for (const cancel of ["early","escape","respawn","stun"]) {
    const d=flightInput();
    d.fly(); d.tick(420); d.tap();
    if(cancel==="escape") d.input.keyDown({code:"Escape"});
    if(cancel==="respawn") d.me.lifeEpoch++;
    if(cancel==="stun") {d.buffs(334305,334210); d.tick(220); d.tap()}
    d.tick(300); d.landed(500); d.tick(20);
    assert.deepEqual(d.sent,[],cancel);
  }
});

test("manual aim needs a click and rapid taps cannot spend a grant twice", () => {
  const manual = flightInput(334,false);
  manual.fly(); manual.tick(620); manual.tap();
  assert.equal(manual.input.selectedSlot,1);
  assert.equal(manual.sent.length,0);
  manual.input.pointerDown({button:0,type:"mousedown",clientX:720,clientY:500});
  assert.equal(manual.sent.length,1);
  const fast = flightInput();
  fast.tap(); fast.tap(); fast.tick(40); fast.tap();
  assert.equal(fast.sent.length,1);
  fast.fly(); fast.tick(720); fast.landed(200); fast.tap(); fast.tap();
  assert.equal(fast.sent.length,2);
});

test("an unrelated E skill still respects its own cooldown", () => {
  const z = flightInput(351,true,10000077);
  z.slot(201,"106000"); z.tap(); z.slot(201); z.tick(100);
  assert.deepEqual(z.sent,[]);
});

// Use the live hotbar row builder and renderer. Stub only the DOM and animation assets.
const registryURL = new URL("client/dist/" + file.split("?")[0], root);
const registrySource = readFileSync(registryURL,"utf8")
  .replace(/((?:from|import)\s*)"(\.\.?\/[^"]+)"/g, (_,head,path) => head + JSON.stringify(new URL(path, registryURL).href));
const {X0: hudRows, q0: hudBuffs, bB: Hotbar, a2: createCombatState, a3: applyCombatPacket} = await import("data:text/javascript;base64," +
  Buffer.from(registrySource + "\nexport {X0,q0};").toString("base64"));
test("Phoenix flight count is visible from one to six on every skin and on a copied E", () => {
  const buff=scene.buffs[334233];
  assert.equal(buff.iPersistTime,3000);
  assert.equal(buff.iStackCount,6);
  assert.equal(buff.nEffectType,0);
  assert.equal(buff.hudHideExistTime,true);
  const icons = ["phoenix/icon_dash.png", "phoenix/icon_dash_ice.png", "phoenix/icon_dash_elf.png"];
  const tank=scene.dependencyManifests.tanks[10000059];
  for(const skin of [423,424,425,1264,1265]){
    const icon=icons[skin===1264?1:skin===1265?2:0];
    const manifest=tank.baseByExternal?.[skin]??tank.skins?.[skin];
    assert.deepEqual(manifest.logicalResources.filter(key=>icons.includes(key)),[icon]);
    for(const copy of [false,true]){
      const actor={objectId:1,tankId:copy?10000055:10000059,externalId:copy?10644:skin,
        bbCopySkins:copy?{10000059:skin}:{},buffs:{}};
      for(let stackCount=1;stackCount<=6;stackCount++){
        actor.buffs[99]={instanceId:99,templateId:334233,casterId:1,stackCount,receivedAt:10,durationMs:3000,expiresAt:3010};
        const rows=hudBuffs(actor,scene,{}, {actors:{1:actor}});
        assert.equal(rows.length,1);
        assert.equal(rows[0].stackText,String(stackCount));
        assert.equal(rows[0].icon.logical,icon);
        assert.ok(rows[0].icon.customArt);
        assert.match(rows[0].description,/3 giây/);
        assert.ok(rows[0].description.includes((5*stackCount)+"% hút máu"));
        assert.ok(rows[0].description.includes("giảm "+(5*stackCount)+"% thời gian"));
      }
      delete actor.buffs[99];
      assert.equal(hudBuffs(actor,scene).length,0);
    }
  }
  const full=Array.from({length:8},(_,i)=>({instanceId:i+1,templateId:334111}));
  full.push({instanceId:9,templateId:334233,stackCount:4});
  const rows=hudBuffs({buffs:full,externalId:1264},scene);
  assert.equal(rows.length,8);
  assert.equal(rows[0].stackText,"4");
  assert.equal(rows[0].icon.logical,icons[1]);
});

function hotbarE(d) {
  const node = () => ({hidden:false, dataset:{}, style:{setProperty(){}}, classList:{toggle(){}},
    textContent:"", append(){}, setAttribute(){}, removeAttribute(){}, ownerDocument:{createElement:node}});
  const slot = {index:1};
  for (const field of ["button","icon","border","mp","ban","lock","keycap","keytext","shade","timer","charge","chargeRing","circle"])
    slot[field] = node();
  const ui = {catalog:lobby.hud, onCast(){}, bindImage(){}, setAnimation(){}};
  return () => {
    const combat = d.input.client.combat, now = d.input.now();
    const row = hudRows(combat, scene, lobby.hud, now, (slot,t)=>d.input.castAvailability(slot,t))[1];
    Hotbar.prototype.updateSkill.call(ui,slot,{...row,tooltip:null},true);
    return slot;
  };
}

test("E has no cooldown in flight, accepts input only at the end, then shows all six seconds", () => {
  for (const prefix of [334,627,628]) {
    const d=flightInput(prefix), render=hotbarE(d);
    d.fly(); d.tick(559);
    const slot=render();
    assert.equal(slot.timer.textContent,"");
    assert.equal(slot.shade.hidden,true);
    assert.equal(slot.button.disabled,true);
    assert.equal(slot.icon.style.opacity,undefined);
    d.tick(1); render();
    assert.equal(slot.icon.style.opacity,undefined);
    assert.equal(slot.button.disabled,false);
    assert.equal(slot.phoenixBar.hidden,false);
    d.tap(); render();
    assert.equal(slot.button.disabled,true);
    assert.equal(slot.timer.textContent,"");
    assert.equal(d.sent.length,1);
    d.tick(160); d.buffs(); d.slot(21,"107720"); render();
    assert.equal(slot.button.disabled,true);
    assert.equal(slot.shade.hidden,false);
    assert.equal(slot.timer.textContent,"6.0");
    d.tick(6000); render();
    assert.equal(slot.button.disabled,false);
    assert.equal(slot.timer.textContent,"");
  }
});

test("the recast bar follows all five grants and leaves other tanks alone", () => {
  const d=flightInput(), render=hotbarE(d);
  for(const window of [2000,500,200,50,20]){
    d.landed(window);
    const slot=render();
    assert.equal(slot.timer.textContent,"");
    assert.equal(slot.shade.hidden,true);
    assert.equal(slot.phoenixBar.hidden,false);
    d.tick(window/2);render();
    assert.equal(slot.phoenixBar.style.transform,"scaleX(0.5)");
    d.tap();d.fly();render();
    assert.equal(slot.phoenixBar.hidden,true);
  }
  const z=flightInput(351,true,10000077);
  z.slot(201,"106000");
  const zoro=hotbarE(z)();
  assert.equal(zoro.button.disabled,true);
  assert.equal(zoro.timer.textContent,"5.0");
  assert.equal(zoro.shade.hidden,false);
  assert.equal(zoro.phoenixBar,undefined);
});

test("clicking a bright E during flight preserves the normal aim confirmation", () => {
  const d=flightInput();
  d.fly();d.tick(560);d.input.clearPointerAim();
  assert.equal(d.input.castFromButton(1),true);
  d.landed();d.tick(170);
  assert.equal(d.sent.length,0);
  assert.equal(d.input.buttonSelection,true);
  d.input.pointerDown({button:0,type:"mousedown",clientX:720,clientY:500});
  assert.equal(d.sent.length,1);
});

test("missing with the icon selected clears the pending aim as cooldown begins", () => {
  const d=flightInput();
  d.fly(); d.tick(610);
  assert.equal(d.input.castFromButton(1),true);
  d.buffs(); d.slot(21,"107720"); d.tick(110);
  assert.equal(d.input.selectedSlot,0);
  assert.equal(d.input.buttonSelection,false);
  assert.deepEqual(d.sent,[]);
});

test("live HUD uses Phoenix timing rows, including Kakashi's copy, without styling other tanks", () => {
  for(const tank of [10000059,10000055,10000077]) {
    const d=flightInput(tank===10000077?351:334,true,tank);
    if(tank===10000077) d.slot(201);
    const now=d.input.now();
    const row=hudRows(d.input.client.combat,scene,lobby.hud,now,(slot,t)=>d.input.castAvailability(slot,t))[1];
    const panel=skillPanel(row.tooltip);
    assert.equal(panel.rows.length,tank===10000077?0:6);
    if(tank===10000055){
      assert.match(panel.text,/CHIÊU SAO CHÉP/);
      assert.doesNotMatch(panel.text,/1% máu tối đa|−20% hai giáp|Đốt lại 4 giây/);
      assert.match(panel.text,/25%.*Space.*Hồi ngay R và Space/);
    }
    if(tank===10000077) assert.match(panel.text,/Giới thiệu/);
  }
});

test("rapid dash buff packets keep 334233 pinned first, update stacks/icons/tooltip, hide clock, expire cleanly, and reset to 1", () => {
  function domNode(tag = "div") {
    const attrs = {};
    const classes = new Set();
    const n = {
      tag, attrs, dataset: {}, style: {setProperty(){}}, textContent: "", hidden: false,
      children: [], src: "", tabIndex: 0,
      append(...items) { this.children.push(...items); },
      replaceChildren(...items) { this.children = [...items]; },
      setAttribute(k, v) { attrs[k] = String(v); },
      getAttribute(k) { return attrs[k] ?? null; },
      removeAttribute(k) { delete attrs[k]; },
      addEventListener() {},
      classList: {
        toggle(cls, force) { force ? classes.add(cls) : classes.delete(cls); },
        contains(cls) { return classes.has(cls); },
      },
    };
    return n;
  }

  function makeHud() {
    return {
      catalog: {localizedText: {}},
      root: domNode("div"),
      buffs: domNode("div"),
      document: {createElementNS: (_, tag) => domNode(tag)},
      make(tag, cls, parent) {
        const el = domNode(tag);
        el.className = cls;
        parent?.append(el);
        return el;
      },
      image(src, parent) {
        const el = domNode("img");
        el.src = src;
        parent?.append(el);
        return el;
      },
      bindImage(el, icon) {
        if (!icon?.url) { el.hidden = true; return false; }
        el.hidden = false;
        el.src = icon.url;
        return true;
      },
      updateBuffs: Hotbar.prototype.updateBuffs,
      animateBuffs: Hotbar.prototype.animateBuffs,
    };
  }

  const cssText = read("client/dist/bundles/main-D5bKcn0c.css").toString();
  assert.doesNotMatch(cssText, /\.m7-buff\[data-template-id="334233"\]/);
  assert.match(cssText, /\.m7-buff-stack\{position:absolute;left:1px;top:19px;width:36px;font-size:12px;text-align:right;text-shadow:0 0 2px #000\}/);

  const cases = [
    {skin: 423, copy: false, icon: "phoenix/icon_dash.png"},
    {skin: 1264, copy: false, icon: "phoenix/icon_dash_ice.png"},
    {skin: 1265, copy: false, icon: "phoenix/icon_dash_elf.png"},
    {skin: 423, copy: true, icon: "phoenix/icon_dash.png"},
    {skin: 1264, copy: true, icon: "phoenix/icon_dash_ice.png"},
    {skin: 1265, copy: true, icon: "phoenix/icon_dash_elf.png"},
  ];

  for (const {skin, copy, icon} of cases) {
    const state = createCombatState({sceneId: 1, mapId: 12, roomType: 1, characters: []}, 1, 0);
    state.selfObjectId = 1;
    state.actors["1"] = {
      objectId: 1,
      accountId: 1,
      camp: 1,
      tankId: copy ? 10000055 : 10000059,
      externalId: copy ? 10644 : skin,
      bbCopySkins: copy ? {10000059: skin} : {},
      lifeEpoch: 1,
      x: 500, y: 500,
      buffs: {},
      buffPresentation: {sequence: 0, hudSequence: 0, nativeOrder: [], changes: {}, history: [], nativeHistory: []},
    };
    const hud = makeHud();
    const expectedUrl = scene.assets[icon].url;

    // Seed another visible buff first so we verify 334233 always pins to slot 0.
    let serial = 100;
    let now = 1000;
    assert.equal(applyCombatPacket(state, {
      type: "buffAdd", objectId: 1, durationMs: 5000,
      buff: {instanceId: 10, templateId: 334111, casterId: 2, stackCount: 1},
    }, now), true);

    let prevDashId = null;
    for (let step = 1; step <= 6; step++) {
      now += step === 1 ? 0 : 720;
      if (prevDashId != null) {
        assert.equal(applyCombatPacket(state, {type: "buffRemove", objectId: 1, instanceId: prevDashId}, now), true);
      }
      const nextId = ++serial;
      assert.equal(applyCombatPacket(state, {
        type: "buffAdd", objectId: 1, durationMs: 3000,
        buff: {instanceId: nextId, templateId: 334233, casterId: 1, stackCount: step},
      }, now), true);
      prevDashId = nextId;

      hud.updateBuffs(state.actors["1"], scene, now, state);
      const first = hud.buffNodes[0];
      assert.equal(first.node.dataset.templateId, "334233");
      assert.equal(first.node.dataset.phoenixTheme, undefined);
      assert.equal(first.node.dataset.instanceId, String(nextId));
      assert.equal(first.node.hidden, false);
      assert.equal(first.stack.hidden, false);
      assert.equal(first.stack.textContent, String(step));
      assert.equal(first.icon.src, expectedUrl);
      assert.ok(first.tipDescription.textContent.includes(`${step * 5}% hút máu`));
      assert.ok(first.tipDescription.textContent.includes(`giảm ${step * 5}% thời gian`));
      assert.equal(first.clock.getAttribute("hidden"), "");
      assert.equal(first.maskVisible, false);

      // Interleave a transient buff mid-chain; 334233 must remain pinned first.
      if (step === 3) {
        assert.equal(applyCombatPacket(state, {
          type: "buffAdd", objectId: 1, durationMs: 2000,
          buff: {instanceId: 20, templateId: 334232, casterId: 1, stackCount: 1},
        }, now + 100), true);
        hud.updateBuffs(state.actors["1"], scene, now + 100, state);
        assert.equal(hud.buffNodes[0].node.dataset.templateId, "334233");
        assert.equal(hud.buffNodes[0].stack.textContent, "3");
        assert.equal(applyCombatPacket(state, {type: "buffRemove", objectId: 1, instanceId: 20}, now + 200), true);
      }
    }

    // Still bright just before expiry, then hidden cleanly at t === expiresAt.
    hud.animateBuffs(now + 2999);
    assert.equal(hud.buffNodes[0].node.hidden, false);
    assert.equal(hud.buffNodes[0].clock.getAttribute("hidden"), "");
    hud.animateBuffs(now + 3000);
    assert.equal(hud.buffNodes[0].node.hidden, true);
    assert.equal(hud.buffNodes[0].node.dataset.buffActive, "false");
    assert.equal(hud.buffNodes[0].tooltip.hidden, true);

    // A fresh chain after expiry/cooldown restarts cleanly at stack 1.
    const restartAt = now + 6000;
    assert.equal(applyCombatPacket(state, {type: "buffRemove", objectId: 1, instanceId: prevDashId}, restartAt), true);
    assert.equal(applyCombatPacket(state, {
      type: "buffAdd", objectId: 1, durationMs: 3000,
      buff: {instanceId: ++serial, templateId: 334233, casterId: 1, stackCount: 1},
    }, restartAt), true);
    hud.updateBuffs(state.actors["1"], scene, restartAt, state);
    assert.equal(hud.buffNodes[0].node.dataset.templateId, "334233");
    assert.equal(hud.buffNodes[0].node.hidden, false);
    assert.equal(hud.buffNodes[0].stack.textContent, "1");
    assert.ok(hud.buffNodes[0].tipDescription.textContent.includes("5% hút máu"));
    assert.equal(hud.buffNodes[0].icon.src, expectedUrl);
  }
});
