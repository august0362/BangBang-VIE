// The new appearance shares the native eight-direction chassis and aim pivot.
import {art} from "./art.js?v=1";
const EXTERNAL = 10944;
const TANK = 10000044;
const sprite = name => art("sage/" + name + ".png");
const icons = {
  318401:sprite("icon_r"), 318201:sprite("icon_e"),
  318301:sprite("icon_space"), 318101:sprite("icon_passive"),
};
const effects = {
  "zh_CN/tank/bullet/bullet_xuanwo.png":"basic",
  "zh_CN/tank/bullet/bullet_xuanwo_e.png":"volley",
  "zh_CN/swf/skills/skill_xuanwo_k01.swf":"impact",
  "zh_CN/swf/skills/skill_xuanwo_r01.swf":"burst",
  "zh_CN/swf/buff/buff_xuanwo_b01.swf":"fox",
  "zh_CN/swf/buff/xuanwo_buff.swf":"clones",
  "zh_CN/swf/buff/buff_xuanwo_r01.swf":"trail",
};

const DARK = 10241;
const darkIcons = Object.fromEntries(Object.entries(icons).map(([id,icon]) =>
  [id,sprite("ink_"+icon.logical.slice(5,-4))]));

export function narutoSkins(rows, actor) {
  const seen = new Map();
  for (const item of rows) {
    const key = Number(item.externalId);
    if (key === DARK || key === EXTERNAL) item.quality = 5;
    if (key !== DARK) {
      seen.set(item, item);
      continue;
    }
    // A rental and a permanent item can unlock the same appearance.
    const previous = seen.get(key);
    if (!previous || (item.usable && !previous.usable) ||
        (item.owned && !previous.owned)) seen.set(key, item);
  }
  return [...seen.values(), {itemId:0,itemUuid:"",equipmentToken:"level-look:10944",
    levelLook:true,externalId:EXTERNAL,requiredLevel:1,quality:5,owned:true,ready:true,
    usable:true,lifeTime:0,active:actor.externalId===EXTERNAL,name:"Naruto · Hiền Nhân"}];
}

function addArt(catalog, manifest, asset) {
  if (manifest.logicalResources.includes(asset.logical)) return;
  catalog.assets[asset.logical] = asset;
  manifest.logicalResources.push(asset.logical);
  manifest.originalSources.push(asset);
  manifest.assetUrls.push(asset.url);
  manifest.imageUrls.push(asset.url);
  manifest.decodedImageBytes += asset.width*asset.height*4;
}

const inkEffects = {...effects,
  "zh_CN/tank/bullet/bullet_xuanwo_k.png":"wind",
  "zh_CN/swf/sceneItem/si_xuanwo_k01.swf":"ring",
  "zh_CN/swf/skills/fxstart_xuanwoxuli.swf":"charge",
  "zh_CN/swf/buff/yingfenshenjiansu.swf":"slow",
};

// Kakashi's copied E wears the skin of the Naruto he copied (set in the registry).
export function narutoSkin(actor) {
  return Number(actor?.tankId) === 10000055 ? actor.bbCopySkins?.[TANK] : actor?.externalId;
}

// Reuse the game timeline, pivots and audio. Only the texture page changes.
export function sageSequence(actor, sequence, catalog) {
  const skin = narutoSkin(actor);
  if (skin === DARK) {
    const name = inkEffects[sequence?.source?.logical];
    const page = name && catalog.assets["sage/ink_"+name+".png"];
    return page ? {...sequence,sagePage:page} : sequence;
  }
  if (skin !== EXTERNAL) return sequence;
  const name = effects[sequence?.source?.logical];
  const page = name && catalog.assets["sage/" + name + ".png"];
  return page ? {...sequence, sagePage:page} : sequence;
}

export function installSageUI(ui) {
  if (!ui.hud?.portraits?.[293]) return;
  const asset = sprite("portrait");
  asset.url += "?v=" + asset.sha256.slice(0,12);
  ui.resources?.set?.(asset.logical, asset);
  ui.hud.portraits[EXTERNAL] = {...ui.hud.portraits[293],externalId:EXTERNAL,
    nBodyId:1094401,componentId:1094401,szAvatarImage1:"sage/portrait.png",logical:asset.logical,source:asset,asset};
  ui.hud.sageIcons = icons;
  ui.hud.darkIcons = darkIcons;
  if (ui.garage) ui.garage.darkIcons = darkIcons;
  if (ui.garage) ui.garage.sageIcons = icons;
  for (const icon of [...Object.values(icons),...Object.values(darkIcons)]) ui.resources?.set?.(icon.logical,icon);
  if (ui.hud.skinNames) ui.hud.skinNames[EXTERNAL] = "Hiền Nhân";
}
export function installSageBattle(catalog) {
  const original = catalog.appearances?.[293];
  const manifests = catalog.dependencyManifests?.tanks?.[TANK];
  if (!original || !manifests) return;
  const skin = structuredClone(original);
  skin.externalId = skin.raw.nId = EXTERNAL;
  const manifest = structuredClone(manifests.baseByExternal[293]);
  manifest.externalId = EXTERNAL;
  manifest.kind = "skin";
  const art = ["body","cannon","wind","ring",...Object.values(effects)].map(sprite);
  art.push(...Object.values(icons));
  for (const [skill, ids] of [
    [318101,[318111]], [318201,[318202,318212,318213,318214,318216]],
    [318301,[318302,318303,318311,318313]], [318401,[318414,318415]],
  ]) {
    for (const id of ids) {
      const buff = catalog.buffs[id];
      if (buff) {
        (buff.bbSkinIcons ??= {})[EXTERNAL] = icons[skill];
        buff.bbSkinIcons[DARK] = darkIcons[skill];
      }
    }
  }
  for (const part of ["body","cannon"]) {
    const component = skin[part], old = catalog.assets[component.source.logical];
    const asset = art[part === "body" ? 0 : 1];
    component.componentId = component.raw.nTemplateId = part === "body" ? 1094401 : 1094402;
    component.source = {...asset,assetRef:asset.logical};
    component.raw.szImageFile = "sage/" + part;
    for (const key of ["assetUrls","imageUrls"]) manifest[key] = manifest[key].filter(url=>url !== old.url);
    manifest.logicalResources = manifest.logicalResources.filter(key=>key !== old.logical);
    manifest.originalSources = manifest.originalSources.filter(src=>src.logical !== old.logical);
    manifest.decodedImageBytes -= old.width * old.height * 4;
  }
  skin.body.raw.szAvatarImage1 = "sage/portrait.png";
  skin.raw.nBodyId = skin.body.componentId;
  skin.raw.nCrenelId = skin.cannon.componentId;
  const dark = manifests.skins[DARK];
  const cloth = sprite("body_flow");
  skin.body.cloth = {asset:cloth,frames:clothFrames(150).map(f=>({...f,offsetX:-75,offsetY:-75}))};
  addArt(catalog,manifest,cloth);
  for (const asset of art) addArt(catalog,manifest,asset);
  const sealPage = sprite("clone_seal");
  for (const look of [manifest,manifests.baseByExternal[293],manifests.skins[294],manifests.skins[295],dark]) {
    if (look) addArt(catalog,look,sealPage);
  }
  if (dark) {
    for (const name of Object.values(inkEffects)) addArt(catalog,dark,sprite("ink_"+name));
    for (const icon of Object.values(darkIcons)) addArt(catalog,dark,icon);
  }
  catalog.appearances[EXTERNAL] = skin;
  manifests.skins[EXTERNAL] = manifest;
  catalog.tanks[TANK].supportedSkinIds.push(EXTERNAL);
  catalog.supportedSkins.ready.push({tankId:TANK,externalId:EXTERNAL});
  for (let id=318304; id<=318308; id++) {
    catalog.sceneItems[id] = {...catalog.sceneItems[318304],nItemId:id,windRate:(id-318302)/2};
  }
}
export function speedBadge(slot, row) {
  const on = row.skill?.skillId===318301 && row.skill.count===1;
  if (on && !slot.windBadge) {
    const badge = slot.button.ownerDocument.createElement("span");
    badge.className = "wind-speed-badge";
    badge.setAttribute("aria-hidden","true");
    badge.style.cssText="position:absolute;top:-2px;right:-2px;width:19px;height:19px;z-index:10;pointer-events:none;filter:drop-shadow(0 1px 2px #00152f)";
    badge.innerHTML='<svg viewBox="0 0 24 24"><path fill="#102340" stroke="currentColor" stroke-width="1.6" d="M12 1 23 6V18L12 23 1 18V6Z"/><path stroke="currentColor" stroke-width="3" fill="none" d="m5 18 7-5 7 5M5 12l7-5 7 5"/></svg>';
    slot.button.append(badge);
    slot.windBadge = badge;
  }
  if (slot.windBadge) {
    slot.windBadge.hidden = !on;
    slot.windBadge.style.color = row.windColor;
  }
  return on;
}
function drawWind(view, name, pos, angle, size, alpha) {
  const asset = view.prepared.catalog.assets["sage/" + name + ".png"];
  if (!asset) return false;
  return view.drawFrame(asset,{sx:0,sy:0,w:384,h:384,drawWidth:size,drawHeight:size,offsetX:-size/2,offsetY:-size/2},
    pos.x,pos.y,angle,alpha);
}
// Visual rotation only. Flight, lifetime and damage stay on the combat clock.
const SAGE_SPIN = 1.5;
export function sageProjectile(view,state,shot,pos,now) {
  const skin = narutoSkin(state.actors[shot.objectId]);
  if (shot.templateId!==318301 || skin!==EXTERNAL) return false;
  return drawWind(view,"wind",pos,(now-shot.startedAt)*.017*SAGE_SPIN,120,1);
}
export function sageVortex(view,state,obj,age,rate) {
  const skin = narutoSkin(state.actors[obj.ownerId]);
  if (skin!==EXTERNAL) return false;
  const size = rate>1 ? 1 : Math.min(1,.3+age/180);
  const angle = age*.0046*rate*SAGE_SPIN;
  drawWind(view,"ring",obj,-angle*.56,320*size,.96);
  return drawWind(view,"wind",obj,angle,310*size,.78);
}

// 318215 is a visual event, separate from temporary slow and stun buffs.
export function trackCloneHit(state, target, buff, duration, now) {
  const {casterId, instanceId, stackCount:count} = buff;
  const marks = target.cloneHits ??= {};
  if (!count) {
    if (marks[casterId]?.generation === instanceId) delete marks[casterId];
    return;
  }
  const source = state.actors[casterId];
  marks[casterId] = {count, generation:instanceId, skin:narutoSkin(source),
    epoch:target.lifeEpoch, casterEpoch:source?.lifeEpoch, start:now, end:duration===0xffffffff ? Infinity : now+duration};
}

// Frame, numeral outline and core of the caster's Rasenshuriken.
const cloneInks = {
  293: [0,"#ffad39","#102961"],
  294: [1,"#ffc847","#652009"],
  295: [2,"#ffed7a","#761625"],
  10241: [3,"#9acaff","#070e1d"],
  10944: [4,"#8bf5ff","#083c78"]
};
function seal(ctx, page, count, now, age, [frame,accent,base], animate) {
  const full = count === 4;
  const pulse = animate ? Math.max(0,1-age/310)**2 : 0;
  const scale = (full ? 1.12 : 1) + pulse*.19;
  ctx.scale(scale,scale);
  ctx.save();
  // Canvas positive angles turn clockwise. Keep text outside this transform.
  if (animate) ctx.rotate(-now*.0029 + pulse*Math.PI/2);
  if (page) ctx.drawImage(page,128*frame,0,128,128,-24,-24,48,48);
  else {
    ctx.strokeStyle=accent;ctx.lineWidth=2;
    ctx.beginPath();ctx.arc(0,0,15,0,1.8*Math.PI);ctx.stroke();
  }
  ctx.restore();
  if (pulse>0) {
    ctx.save();
    ctx.globalAlpha*=pulse;
    ctx.beginPath();ctx.arc(0,0,18+(1-pulse)*(full?16:8),0,2*Math.PI);
    ctx.strokeStyle=accent;ctx.lineWidth=2;ctx.stroke();
    ctx.restore();
  }
  ctx.beginPath();ctx.arc(0,0,10.7,0,2*Math.PI);
  ctx.fillStyle=base;ctx.fill();
  ctx.strokeStyle=accent;ctx.lineWidth=1.4;ctx.stroke();
  ctx.textAlign="center";ctx.textBaseline="middle";ctx.font="900 18px Arial";
  ctx.lineWidth=2;ctx.strokeStyle="#030916";ctx.strokeText(count,0,1);
  ctx.fillStyle="#fff";ctx.fillText(count,0,1);
}
export function drawCloneHits(view,state,visible,now) {
  if (state.result) return;
  const asset = view.prepared?.catalog.assets["sage/clone_seal.png"];
  const animate = view.effectsRuntime?.effectsQuality !== "low";
  let page;
  for (const target of visible) {
    if (!target.cloneHits) continue;
    const pos = view.positions.get(target.objectId);
    const ctx = view.context;
    let index = 0, active = false;
    for (const id in target.cloneHits) {
      const mark = target.cloneHits[id], caster = state.actors[id];
      // The animation frame can be timestamped just before a packet is decoded.
      const age = Math.max(0,now-mark.start);
      if (target.dead || target.lifeEpoch!==mark.epoch || now>=mark.end ||
          !caster || caster.lifeEpoch!==mark.casterEpoch) {
        delete target.cloneHits[id];
        continue;
      }
      active = true;
      if (!pos) continue;
      const p = view.screenPoint(pos.x,pos.cloneY ?? pos.y);
      const colors = cloneInks[mark.skin] ?? cloneInks[293];
      ctx.save();
      ctx.translate(p.x,p.y);
      ctx.globalAlpha = Math.min(1,(mark.end-now)/160);
      if (asset) page ??= view.store.image(asset);
      ctx.translate(43*view.camera.zoom,-55*view.camera.zoom-index++*48);
      seal(ctx,page,mark.count,now,age,colors,animate);
      ctx.restore();
    }
    if (!active) delete target.cloneHits;
  }
}

// The animated cloth uses the original 150 px body pivot. Its turret remains independent.
function clothFrames(size) {
  return Array.from({length:32},(_,j)=>({
    sourceFrame:j,sx:j%8*size,sy:Math.floor(j/8)*size,w:size,h:size
  }));
}
export function sagePortraitSequence() {
  return {asset:sprite("portrait_flow"),frameMs:50,frames:clothFrames(200)};
}
