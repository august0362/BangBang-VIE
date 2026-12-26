// The new appearance shares the native eight-direction chassis and aim pivot.
const EXTERNAL = 10944;
const TANK = 10000044;
const files = {
  "ink_basic": [38, 211, 6574, "3a57e69af3200758d81c7fcff83346543493647aef44f90452276ad36167d821"],
  "ink_burst": [2048, 708, 449405, "91e3b92ebbf63cfd98741a49de0c51b206c278e7510e397e04e88ebdc8b93e66"],
  "ink_charge": [1024, 326, 287001, "4edbba492ad4b115e532e7025a59cc0deaa62435ccb6867795766a8cb2b8bebe"],
  "ink_clones": [2048, 1388, 1612867, "05d6e8111197d8b00d58a79598358c03a1d78e01d922a86eb0c8dc56e5f1da8b"],
  "ink_fox": [1024, 1125, 494824, "0076dbd37ef687828a9c1d194ddfa1c0f8d3dff69da8e1706156b0f0f21a91f0"],
  "ink_icon_e": [50, 50, 3487, "43b9e8fc223019cf380c2d3ad8867d09cfd86fd6c50e0a97c573ea348cb84f8e"],
  "ink_icon_passive": [50, 50, 4215, "b73718706f079731caa5eae59cab8f1b0e208d4db2af31c8c55efeefaf650a3e"],
  "ink_icon_r": [50, 50, 4672, "d7cc4d2d930bb8701ba3dfeb6ddb247dfa7db706021b177c007f547e145e67c5"],
  "ink_icon_space": [50, 50, 5042, "8d000cf8d678f2dc046523690c0c234e78bf916d6ac5cb185db8eb3dde2eb54f"],
  "ink_impact": [1024, 1079, 546847, "2b13e0f80fedbf08d567f96269c098719736b58da1c8079159375d05131b6ff5"],
  "ink_ring": [2048, 671, 812337, "86475520b9300ef57043504452d64a4792d2c2e503d15607a0ff448a01a50158"],
  "ink_slow": [1024, 832, 528501, "e1c9500aea64b1ab6dfed9eee6dab0424807315d87fd9f656c141b7df05fb5c6"],
  "ink_trail": [1024, 1188, 464531, "a2025b8073b4aa64bb2d8a3443b2ceb87cb525ac63127a4f2f5c00c7799ec19c"],
  "ink_volley": [1116, 288, 212664, "3e29c22f580e00006b0ae39a88c9e8ea66689806326cac698e178f83fa70b1d5"],
  "ink_wind": [1002, 168, 217714, "b4e0f9bd7121fd18b5307bcbe53171f584dd9291514ae06d234ab680320bd5b9"],
  "clone_seal": [640, 128, 178051, "cee2bb75aaf320a34d76d46f2637ebe65d328d4ee341cb762746922c0eb9a272"],
  "basic": [38, 211, 5386, "5c193ad34ef9bd6918d63251c9d7ef0bdc4b372bc3482a060312f72d4c2c4b9c"],
  "body": [150, 1200, 154786, "e63bd1880c06142b588a6a318a39449baec7a38296a7db3b84e440335bc5d8f6"],
  "burst": [2048, 708, 473458, "a7adac35290dad3728c417aa507873e52488e080e532ba3aea7deba8885e191b"],
  "cannon": [150, 150, 6644, "253734b9d9f4a766d117f2fc88cdf04ab2fdc3551c0e16ccc5e5c234d08d21d9"],
  "clones": [2048, 1388, 1462424, "2f40021a5cd6c0d08ff2c66ca6ec8dd2a3f9882bf3789ccb98b8235c2691f099"],
  "fox": [1024, 1125, 517698, "54fdf7b7cfe2e95fbadf1b9dc94e5e023d5b3f859f8c879ca88e0fdfaeb0117c"],
  "icon_e": [96, 96, 23027, "bd8e322a731694d6b57800ee4b17a9ef2296398f38158794651966223e475cae"],
  "icon_passive": [96, 96, 24373, "c41be6be9f90244d96080297728a57ba843791cdf90f537bdc5b32dd92660beb"],
  "icon_r": [96, 96, 23684, "5d462913c9fe9ab6823b86eaae01ae137017d39f8b2ef7321f6d2b3f3ec3b9bc"],
  "icon_space": [96, 96, 23483, "0c8b97e82ca24faee3b341cfcfd61654a0947b64139429ca95c46868ec00c45d"],
  "impact": [1024, 1079, 517850, "97085626b3323b19efcfb06949d4654a960eca9a99d80421740cfba43839950a"],
  "portrait": [200, 200, 56072, "a9a7dce0e86160467036b240bd8bd6c7d44325a719c24d4ed983fae07809e3ec"],
  "ring": [384, 384, 155470, "e94431b7299b2c64a0fe79ac628ea0d3903a98003d25200ba6e08a33ce601554"],
  "trail": [1024, 1188, 402266, "e98e0bcc6a672f42b6edb53548c01918214bb9ca72da100ff85609c2a76314ff"],
  "volley": [1116, 288, 181396, "23fdce987230b9064c9945467adee3ea5bbe97bb09501bfd322951065cbbdf2f"],
  "wind": [384, 384, 106415, "ccbc4720f4464d0e3c7ca8236cd0fa421f49dddc27637305ed7dc05c23a3d668"],
  "body_flow": [1200, 600, 271673, "9c4c430a758a7ae93cee7ba2862ca140d2d7533030ade1873e39efd522806375"],
  "portrait_flow": [1600, 800, 630636, "ba23bfb8a27b725ab1a6c980ef4db5f0a9dfe36586ea64215cf1e27ed02ad5ad"]
};
function sprite(name) {
  const [width,height,bytes,sha256] = files[name];
  const logical = "sage/" + name + ".png";
  let url = new URL("../bb_icons/" + logical, import.meta.url).href;
  if (name === "fox") url += "?v=" + sha256.slice(0,12);
  return {logical,url,width,height,bytes,sha256,exists:true,category:"original",status:"ready",mode:"RGBA"};
}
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
  const skin = state.actors[shot.objectId]?.externalId;
  if (shot.templateId!==318301 || skin!==EXTERNAL) return false;
  return drawWind(view,"wind",pos,(now-shot.startedAt)*.017*SAGE_SPIN,120,1);
}
export function sageVortex(view,state,obj,age,rate) {
  const skin = state.actors[obj.ownerId]?.externalId;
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
