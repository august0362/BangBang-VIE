import {test} from "node:test";
import assert from "node:assert/strict";
import {lobby, looks, pictures, registry} from "../tools/portrait_page.mjs";
import {PORTRAIT_BODIES} from "../client/dist/bundles/portrait_bodies.js";

const {fitPortraitBody} = registry;
const BOXES = {
  lobby: [{left: 16, top: 14, width: 168, height: 170}],
  selection: [{left: 9, top: 10, width: 78, height: 70}, {footY: 80, edge: {width: 96, height: 96}}],
  skins: [{left: 26, top: 18, width: 148, height: 112}, {footY: 130}],
  garage: [{left: 2, top: 6, width: 196, height: 194}],
};
const median = values => values.sort((a, b) => a - b)[values.length >> 1];
const shown = new Set(looks().map(look => String(look.externalId)));
const bodies = Object.entries(PORTRAIT_BODIES).filter(([key]) => shown.has(key.replace("h", "")));

test("Every tank and skin has a measured body", () => {
  const missing = pictures(1).map(([key]) => key).filter(key => !PORTRAIT_BODIES[key]);
  assert.deepEqual(missing, [], "run tools/portrait_fit.py");
});

test("All tanks show at one size and none leaves its box", () => {
  for (const [place, [box, options]] of Object.entries(BOXES)) {
    const sizes = bodies.map(([key, body]) => {
      const [left, top, width, height, area] = body, {scale, x, y} = fitPortraitBody(body, box, options);
      assert.ok(x + left * scale >= box.left - .01 && x + (left + width) * scale <= box.left + box.width + .01, `${place} ${key} width`);
      assert.ok(y + top * scale >= box.top - .01 && y + (top + height) * scale <= box.top + box.height + .01, `${place} ${key} height`);
      return scale * (area * width * height) ** .25;
    });
    const middle = median([...sizes]);
    assert.ok(Math.min(...sizes) > middle * .8 && Math.max(...sizes) < middle * 1.05,
      `${place}: ${Math.min(...sizes)} ${middle} ${Math.max(...sizes)}`);
  }
});

test("Feet share one ground line, glow stays inside a cropped frame", () => {
  const [box, options] = BOXES.selection;
  for (const [key, body] of bodies) {
    const [left, top, width, height, , overLeft, overTop, overRight, overBottom] = body;
    const {scale, x, y} = fitPortraitBody(body, box, options);
    assert.ok(Math.abs(y + (top + height) * scale - 80) < .01, key);
    assert.ok(x + (left - overLeft) * scale >= -.01 && x + (left + width + overRight) * scale <= 96.01, key);
    assert.ok(y + (top - overTop) * scale >= -.01 && y + (top + height + overBottom) * scale <= 96.01, key);
  }
});

test("An animated portrait and its still picture have the same size", () => {
  for (const id of [10687, 10261, 814]) {
    const place = animate => lobby.createPortrait(id, {size: 200, animate})
      .find(node => node.className.includes("m83-portrait-body"));
    const moving = place(true), before = moving.style.transform;
    assert.match(before, /scale/);
    for (const entry of lobby.animations) for (const time of [200, 700]) lobby.drawPortrait(entry, time);
    assert.equal(moving.style.transform, before, String(id));
    assert.equal(place(false).style.transform, before, String(id));
  }
});
