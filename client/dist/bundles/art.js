// Custom tank art (art_src/ -> tools/art.py -> art_data.js). Every custom picture or sound in the game comes from here.
import {files, tanks} from "./art_data.js";

// art("zoro/wave_base.png"): the asset record the battle and the lobby understand.
// The file name carries its hash, so a changed picture never meets an old browser cache.
export function art(logical) {
  const file = files[logical];
  if (!file) throw new Error("Thiếu ảnh " + logical + ": bỏ vào art_src/ rồi chạy tools/art.py");
  const [path, bytes, sha256, width, height] = file;
  const url = new URL("../assets/custom/" + path, import.meta.url).href;
  const asset = {logical, url, bytes, sha256, exists: true, category: "original", status: "ready", customArt: true};
  return width ? {...asset, width, height, mode: "RGBA"} : asset;
}

export const artOf = pack => Object.keys(files).filter(logical => logical.startsWith(pack + "/")).map(art);

// A sheet read left to right, top to bottom. anchor = the point of the cell that lands on the target.
export function artSheet(logical, {cols, count, w, h, anchor = [w / 2, h / 2], scale = 1, fps = 24}) {
  const asset = art(logical);
  const frames = Array.from({length: count}, (_, i) => ({
    sourceFrame: i + 1, w, h, sx: (i % cols) * w, sy: Math.floor(i / cols) * h,
    drawWidth: w * scale, drawHeight: h * scale, offsetX: -anchor[0] * scale, offsetY: -anchor[1] * scale,
  }));
  return {...asset, derived: {asset, frames, timing: {nominalTickMs: 1000 / fps, ticksPerFrame: 1}}};
}

// Puts each skin's art (pack.json) on the list that is ready before the battle starts.
export function installArt(catalog) {
  for (const [tank, skins] of Object.entries(tanks)) {
    const entry = catalog?.dependencyManifests?.tanks?.[tank];
    for (const [skin, names] of Object.entries(skins)) {
      const manifest = entry?.baseByExternal?.[skin] ?? entry?.skins?.[skin];
      for (const logical of manifest ? names : []) {
        const asset = (catalog.assets ??= {})[logical] ??= art(logical);
        if (manifest.logicalResources.includes(logical)) continue;
        manifest.logicalResources.push(logical);
        manifest.originalSources?.push(asset);
        manifest.assetUrls?.push(asset.url);
        (asset.width ? manifest.imageUrls : manifest.audioUrls)?.push(asset.url);
        manifest.decodedImageBytes += (asset.width ?? 0) * (asset.height ?? 0) * 4;
      }
    }
  }
  return catalog;
}
