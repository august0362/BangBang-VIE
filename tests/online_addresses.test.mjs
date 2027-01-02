import {test} from "node:test";
import assert from "node:assert/strict";
import {readdirSync, readFileSync} from "node:fs";

// The online game lives below /bangbang-vie. An address that starts with "/" leaves it, and the
// picture is missing there although it shows on a local server. CSS has to name files from its own folder.
test("Style sheets reach their pictures online as well", () => {
  const found = [];
  for (const folder of ["entry", "bundles"]) {
    const base = new URL("../client/dist/" + folder + "/", import.meta.url);
    for (const name of readdirSync(base).filter(name => name.endsWith(".css"))) {
      const css = readFileSync(new URL(name, base), "utf8");
      for (const [, url] of css.matchAll(/url\(\s*["']?(\/(?!\/)[^"')]*)/g)) found.push(name + ": " + url);
    }
  }
  assert.deepEqual(found, []);
});

test("Medals and the basic attack icon reach their pictures online as well", async () => {
  const {MEDALS} = await import("../client/dist/bundles/battle_insights.js");
  const source = readFileSync(new URL("../client/dist/bundles/battle_insights.js", import.meta.url), "utf8");
  for (const {url} of MEDALS) assert.match(url, /\/dist\/assets_m86\/postmatch\/medal_\w+\.png$/);
  assert.doesNotMatch(source, /["'`]\/(?:html5|rez)\//);
});

test("Bundles send every catalog address through the online path", () => {
  // Catalogs name files from "/". Only the helper (H inside the registry, exported as r) adds /bangbang-vie.
  // battle_view-x, main-x and ui_asset_registry-x are replaced by the import map; tankStudio is local only.
  const base = new URL("../client/dist/bundles/", import.meta.url);
  const raw = /url\(\\?["']?(?:\$\{|["']\s*\+\s*)(?![\w.]+\()(?!typeof )[^}+]*\.(?:url|stillUrl)\b|\.src=(?![\w.]+\()[\w.$?[\]]+\.(?:url|stillUrl)\b|new Audio\([\w.]+\.url\)|Fe\("\/api/g;
  const found = [];
  for (const name of readdirSync(base)) {
    if (!name.endsWith(".js") || /^(?:battle_view-x|main-x|ui_asset_registry-x|tankStudio)/.test(name)) continue;
    const source = readFileSync(new URL(name, base), "utf8");
    for (const match of source.matchAll(raw)) {
      // battleInsightIcon() already returns complete addresses.
      if (name !== "battle_insights.js" || !match[0].includes("layer.url")) found.push(name + ": " + match[0]);
    }
  }
  assert.deepEqual(found, []);
});
