// Skin 10673 "Ma Vương" of Dương Tiễn: E hurls its demon spear instead of the dog.
// Art source: docs/tanks/mavuong_ma_thuong/build_spear.py (only the skin's own game art). Rules stay in erlang.py.
import {art} from "./art.js?v=1";
const SKIN = 10673, TANK = 10000087;
const SEND = 496201, FLIGHT = 496501, JUMP = 496801, EXHIBIT = 68231;
const sprite = name => art("mavuong/" + name + ".png");
const spear = sprite("spear");
// 8 cells of 128x262; the spear's middle sits 39 px above the middle of its cell.
const flying = {...spear, derived: {asset: spear, frames: Array.from({length: 8}, (_, i) => ({sourceFrame: i + 1, w: 128, h: 262,
  sx: i * 128, sy: 0, drawWidth: 128, drawHeight: 262, offsetX: -64, offsetY: -92})), timing: {nominalTickMs: 1000 / 24, ticksPerFrame: 1}}};
// The second press keeps its original icon.
const icons = {[SEND]: sprite("icon_spear")};

const n = text => `#COLOR_00ff00_${text}_END#`;
const head = text => `#COLOR_ffd24a_◆ ${text}_END#`;
const farther = `• Nhảy càng xa càng đau: từ ${n("229%")} lên tối đa ${n("458%")} công khi nhảy xa ${n("1440")}.`;
const plain = text => text.replaceAll("#ENTER#", " ").replace(/#(?:COLOR_\w{6}|PH)_/g, "")
  .replace(/_(?:END|IC)#/g, "").replace(/\s+/g, " ").trim();
export const texts = {
  [SEND]: {name: "Ma Thương Xuất Kích", description: [
    "#COLOR_f108e3_Kỹ năng_END# · #COLOR_ffae0d_Vật lý_END##ENTER#",
    head("BẤM LẦN 1"),
    `• Phóng Ma Thương bay thẳng tới ${n("rìa bản đồ")}, xuyên tường (cả tường nước của Thủy Tinh), gây #PH_112%_IC# sát thương vật lý cho mọi địch trên đường.#ENTER#`,
    head("BẤM LẦN 2 (khi Ma Thương còn bay)"),
    "• Dịch chuyển tới Ma Thương, hiện ra ngay tại đó, gây sát thương vật lý cho địch xung quanh.",
    farther + "#ENTER#",
    "#COLOR_7fd8ff_Hồi chiêu: 8 giây_END#",
  ].join("#ENTER#")},
  [JUMP]: {name: "Thuấn Di Ma Thương", description: [
    "• Dịch chuyển tới Ma Thương, hiện ra ngay tại đó, gây sát thương vật lý cho địch xung quanh.", farther].join("#ENTER#")},
};

export function installMaVuongBattle(catalog) {
  for (const [id, {name, description}] of Object.entries(texts)) {
    if (catalog.skills?.[id]) catalog.skills[id] = {...catalog.skills[id], szName: name, szDesc: description, szDesc2: plain(description)};
    const text = catalog.modePresentation?.skillText;
    if (text?.[id]) text[id] = {...text[id], name, description};
  }
  const exhibit = catalog.exhibits?.[EXHIBIT];
  if (!exhibit) return catalog;
  catalog.exhibits[EXHIBIT] = {...exhibit, nBulletImageFrame: 8, iBulletOffsetY: 39, szBulletImage: "spear.png",
    resources: {...exhibit.resources, szBulletImage: flying}};
  const all = [spear, ...Object.values(icons)];
  for (const asset of all) catalog.assets[asset.logical] = asset;
  const flight = catalog.dependencyManifests?.runtime?.skill?.[FLIGHT];
  if (flight) catalog.dependencyManifests.runtime.skill[FLIGHT] = {...flight, logicalResources: [spear.logical]};
  const manifest = catalog.dependencyManifests?.tanks?.[TANK]?.skins?.[SKIN];
  if (manifest) for (const asset of all) {
    if (manifest.logicalResources.includes(asset.logical)) continue;
    manifest.logicalResources.push(asset.logical);
    manifest.originalSources?.push(asset);
    manifest.assetUrls?.push(asset.url);
    manifest.imageUrls?.push(asset.url);
    manifest.decodedImageBytes += asset.width * asset.height * 4;
  }
  return catalog;
}

export function installMaVuongUI(ui) {
  for (const [id, {name, description}] of Object.entries(texts)) {
    const asset = icons[id], row = ui?.garage?.skills?.[id + ":1"];
    if (row) ui.garage.skills[id + ":1"] = {...row, name, description, description2: plain(description),
      ...(asset && {icon: asset.logical})};
    if (!asset) continue;
    if (ui?.hud?.skills) ui.hud.skills[id] = {...ui.hud.skills[id], nId: Number(id),
      szIconPath1: asset.logical.split("/").at(-1), logical: asset.logical, asset};
    ui?.resources?.set?.(asset.logical, asset);
  }
  return ui;
}
