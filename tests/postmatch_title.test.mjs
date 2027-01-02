import {test} from "node:test";
import assert from "node:assert/strict";
import {artBytes} from "./art_file.mjs";

globalThis.document ??= {baseURI: "https://example.test/html5/"};
globalThis.location ??= new URL("https://example.test/html5/");
const {art, artOf} = await import("../client/dist/bundles/art.js");
const {
  LOSE_DURATION_MS,
  LOSE_FINAL_DEG,
  LOSE_LAYOUT,
  loseBaiAngle,
  raceReadyTimeout,
  sampleLoseTitle,
} = await import("../client/dist/bundles/postmatch_title.js");

test("all lose title layers are packed and stay tiny (< 100 KB total)", () => {
  const files = artOf("postmatch");
  assert.equal(files.length, 7);
  let total = 0;
  for (const name of ["lose_frame.png", "lose_that.png", "lose_bai.png", ...LOSE_LAYOUT.shards.map(s => s.name)]) {
    const asset = art(`postmatch/${name}`);
    total += artBytes(asset).length;
  }
  assert.ok(total < 100_000, `postmatch layers too large: ${total} bytes`);
});

test("lose title motion slams smoothly, swings BẠI like a pendulum to 132 deg, and respects reduced motion", () => {
  const t0 = sampleLoseTitle(0);
  const tMid = sampleLoseTitle(250);
  const tLand = sampleLoseTitle(375);
  assert.ok(tMid.textScale > tLand.textScale && tMid.textScale < t0.textScale);
  assert.equal(tLand.baiDeg, 0);
  assert.ok(tLand.frameOpacity > 0);
  // Pendulum overshoots slightly past 132 deg before settling smoothly at 132
  const swingPeak = Math.max(...Array.from({length: 60}, (_, i) => loseBaiAngle(1417 + i * 16)));
  assert.ok(swingPeak > LOSE_FINAL_DEG, `expected overshoot past ${LOSE_FINAL_DEG}, got ${swingPeak}`);
  assert.equal(sampleLoseTitle(LOSE_DURATION_MS).baiDeg, LOSE_FINAL_DEG);
  assert.equal(sampleLoseTitle(LOSE_DURATION_MS).done, true);
  assert.equal(sampleLoseTitle(0, true).done, true);
  assert.equal(sampleLoseTitle(0, true).baiDeg, LOSE_FINAL_DEG);
});

test("raceReadyTimeout resolves null on timeout and never swaps later", async () => {
  const late = new Promise(resolve => setTimeout(() => resolve("late"), 120));
  assert.equal(await raceReadyTimeout(late, 20), null);
  assert.equal(await raceReadyTimeout(Promise.resolve("fast"), 20), "fast");
});
