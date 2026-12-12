// The animated cover that stands in for the video (logic.ts `coverAnimShown`): the blurred cover drifting
// behind, the cover itself breathing, and a visualizer. The idea (blurred moving art plus bars) is the one
// Android players such as Mochy-Music use; this is Coucou's own code, nothing is copied from them.
//
// This WebKitGTK paints on the CPU, so it is one small canvas, no CSS filter (the blur is the page's baked
// 160x90 picture, only moved), drawn at half size and enlarged by the browser, about 15 frames a second, and no
// timer at all unless `moving`.
//
// The bars are cava's real levels (the `music-bars` event) when it is installed; otherwise, or after a moment
// without news, a made-up wave that does not follow the sound.

import { Bridge } from "../core/bridge";

const W = 760;
const H = 270;
const FRAME_MS = 66;
/** The canvas's pixels per stage pixel: a quarter of the pixels to paint each frame. */
const SCALE = 0.5;
const BARS = 40;
/** Levels older than this are no longer drawn. */
const FRESH_MS = 500;

export interface AuraView {
  root: HTMLCanvasElement;
  /** `shown`: it is on screen. `moving`: it animates (else one still frame). */
  set(shown: boolean, moving: boolean, accent: string): void;
  /** 0–255 per band, from cava. */
  levels(bands: number[]): void;
  /** A cover finished loading. */
  redraw(): void;
}

/** `bands` grouped into `count` heights 0–1. */
export function barHeights(bands: number[], count: number): number[] {
  const out: number[] = [];
  for (let i = 0; i < count; i++) {
    const from = Math.floor((i * bands.length) / count);
    const to = Math.max(from + 1, Math.floor(((i + 1) * bands.length) / count));
    let sum = 0;
    for (let k = from; k < to; k++) sum += bands[k] ?? 0;
    out.push(Math.min(1, sum / (to - from) / 255));
  }
  return out;
}

export function buildAura(blurred: HTMLCanvasElement, cover: HTMLImageElement): AuraView {
  const canvas = document.createElement("canvas");
  canvas.className = "dp-aura";
  canvas.width = W * SCALE;
  canvas.height = H * SCALE;
  canvas.setAttribute("aria-hidden", "true");

  let shown = false;
  let moving = false;
  let accent = "#5eead4";
  let timer: number | null = null;
  let phase = 0;
  let real: number[] = [];
  let realAt = 0;

  function rounded(c: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
    c.beginPath();
    c.moveTo(x + r, y);
    c.arcTo(x + w, y, x + w, y + h, r);
    c.arcTo(x + w, y + h, x, y + h, r);
    c.arcTo(x, y + h, x, y, r);
    c.arcTo(x, y, x + w, y, r);
    c.closePath();
  }

  function draw() {
    const c = canvas.getContext("2d");
    if (!c) return;
    c.setTransform(SCALE, 0, 0, SCALE, 0, 0);
    c.clearRect(0, 0, W, H);
    c.save();
    rounded(c, 0, 0, W, H, 28);
    c.clip();
    // two copies of the blurred cover, turning against each other
    if (blurred.width > 0) {
      for (const [dir, alpha] of [[1, 1], [-1, 0.5]]) {
        c.save();
        c.globalAlpha = alpha;
        c.translate(W / 2 + Math.sin(phase * 0.23 * dir) * 70, H / 2 + Math.cos(phase * 0.31) * 34 * dir);
        c.rotate(phase * 0.07 * dir);
        c.drawImage(blurred, -W * 0.7, -W * 0.5, W * 1.4, W);
        c.restore();
      }
    }
    c.globalAlpha = 1;
    c.fillStyle = "rgba(8, 10, 16, 0.35)";
    c.fillRect(0, 0, W, H);

    const heights =
      Date.now() - realAt < FRESH_MS
        ? barHeights(real, BARS)
        : Array.from({ length: BARS }, (_, i) =>
            moving ? 0.28 + 0.22 * Math.sin(phase * 4 + i * 0.55) * Math.sin(phase * 1.7 + i * 0.21) : 0.08,
          );
    const left = 276;
    const step = (W - left - 28) / BARS;
    c.fillStyle = accent;
    heights.forEach((v, i) => {
      const h = 6 + Math.max(0, v) * 168;
      rounded(c, left + i * step, H - 36 - h, step * 0.62, h, 3);
      c.fill();
    });

    // the cover, breathing
    if (cover.complete && cover.naturalWidth > 0) {
      const side = 206 * (1 + Math.sin(phase * 1.2) * 0.025);
      const x = 138 - side / 2;
      const y = H / 2 - side / 2;
      c.save();
      rounded(c, x, y, side, side, 20);
      c.clip();
      // the picture's centre square, never stretched (a 16:9 thumbnail stays in proportion)
      const cut = Math.min(cover.naturalWidth, cover.naturalHeight);
      c.imageSmoothingQuality = "high";
      c.drawImage(cover, (cover.naturalWidth - cut) / 2, (cover.naturalHeight - cut) / 2, cut, cut, x, y, side, side);
      c.restore();
      c.strokeStyle = "rgba(255, 255, 255, 0.35)";
      c.lineWidth = 1.5;
      rounded(c, x, y, side, side, 20);
      c.stroke();
    }
    c.restore();
  }

  function tick() {
    phase += FRAME_MS / 1000;
    draw();
  }

  return {
    root: canvas,
    set(nowShown, nowMoving, nowAccent) {
      accent = nowAccent;
      shown = nowShown;
      canvas.classList.toggle("on", shown);
      if (nowMoving !== moving) {
        moving = nowMoving;
        if (moving) {
          timer = window.setInterval(tick, FRAME_MS);
        } else if (timer != null) {
          window.clearInterval(timer);
          timer = null;
        }
        // cava runs for this page only while the cover moves (Rust keeps it for the island if it asked)
        void Bridge.musicBars(moving);
      }
      if (shown) draw();
    },
    levels(bands) {
      real = bands;
      realAt = Date.now();
    },
    redraw() {
      if (shown) draw();
    },
  };
}
