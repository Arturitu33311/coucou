// The desktop player at rest (a wallpaper up, nothing playing) and its wavy progress line.
import { test } from "node:test";
import assert from "node:assert/strict";

const { resting, REST_AFTER_MS } = await import("../src/desktop-player/logic.ts");
const { wavePath } = await import("../src/desktop-player/bar.ts");

test("rests only with a wallpaper up, nothing playing and the pointer still", () => {
  const later = 1000 + REST_AFTER_MS;
  assert.equal(resting(true, "Paused", 1000, later), true);
  assert.equal(resting(true, undefined, 1000, later), true);
  assert.equal(resting(false, "Paused", 1000, later), false);
  assert.equal(resting(true, "Playing", 1000, later), false);
  assert.equal(resting(true, "Paused", 1000, later - 1), false);
});

test("the played part waves while playing and is straight when paused", () => {
  const wave = wavePath(100, 3, 0);
  const ys = [...wave.matchAll(/ (-?[\d.]+)(?= L|$)/g)].map((m) => Number(m[1]));
  assert.ok(wave.startsWith("M0 "));
  assert.ok(wave.includes("L100 "), "it ends where the song is");
  assert.ok(Math.max(...ys) - Math.min(...ys) > 4);
  assert.notEqual(wavePath(100, 3, 1), wave, "the phase moves it");
  assert.equal(wavePath(100, 0, 0), "M0 8 L100 8");
  assert.equal(wavePath(0, 3, 0), "");
});
