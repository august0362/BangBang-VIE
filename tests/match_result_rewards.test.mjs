import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

const bundle = name => readFileSync(new URL(`../client/dist/bundles/${name}`, import.meta.url), "utf8");

test("Fun Mode history names the items and shows the Bound Coins", () => {
  const source = bundle("ui_asset_registry-934f8b9bc9f2.js");
  const start = source.indexOf("function za(e)"), end = source.indexOf("let Ht=null", start);
  const line = new Function(source.slice(start, end) + ";return Zu")();
  assert.equal(line({entertainment_mode: "happy", placement: 1, entertainment_rewards: {xu_khoa: 160, exp: 60,
    items: [{item_id: 2004063, count: 1}, {item_id: 3000052, count: 2}, {item_id: 3000001, count: 3}]}}, 1),
  "Giải Đấu Vui Vẻ · Hạng 1 · Thưởng: +160 Xu khóa, Trứng Vui Vẻ (Lớn) ×1, Hồng bảo ×2, Mảnh Sắt ×3");
  assert.equal(line({match_rewards: {xu_khoa: 500}}, 1), "");
});

test("The header fields for level and EXP match the numbers the server sends", () => {
  const server = readFileSync(new URL("../server/bangbang/services/ranked_service.py", import.meta.url), "utf8");
  assert.match(server, /\(\(240, 'level'\), \(241, 'exp'\)\)/);
  assert.ok(bundle("main-8dbfca2011e2.js").includes('240:"level",241:"exp"'));
});
