// Full-screen lyrics (shown only while #dp is `immersive`, kinetic.css): the line being sung, word by word.
// Each new line rises in a word at a time; the words light up in the album's accent as the line goes by
// (karaoke-style, paced on the line's length); the line before drifts up and away, the next one waits
// dimly underneath. Only single words move, briefly (WebKit paints this page on the CPU: a full-line
// "breathe" and animated glows made it stutter live), and every motion is a CSS animation with a delay:
// no timers. Paused song, paused animations.

/** The words of a line, with when each one enters and lights up (ms after the line starts). */
export interface WordPlan {
  text: string;
  enterMs: number;
  litMs: number;
  /** How long the light takes to cross it. */
  durMs: number;
}

/** How a line of `words` unfolds over `lineMs` (the time until the next line). */
export function planWords(line: string, lineMs: number): WordPlan[] {
  const words = line.split(/\s+/).filter(Boolean);
  const n = words.length;
  if (!n) return [];
  const span = Math.min(Math.max(lineMs, 800), 12_000);
  // they all arrive within the first part of the line (a long line does not crawl in)...
  const enterStep = Math.min(90, (span * 0.35) / n);
  // ...and the light crosses them one after another over most of it, each for as long as it is to say
  // (the lyrics only time whole lines: a long word is guessed to take longer than a short one)
  const weight = words.map((w) => w.length + 2);
  const perUnit = (span * 0.85) / weight.reduce((a, b) => a + b, 0);
  let at = 0;
  return words.map((text, i) => {
    const dur = weight[i] * perUnit;
    const plan = { text, enterMs: Math.round(i * enterStep), litMs: Math.round(at), durMs: Math.round(dur) };
    at += dur;
    return plan;
  });
}

/** Letters the wave reaches behind and ahead of the one being sung (Mochy's Style 2). */
const BEHIND = 4;
const AHEAD = 3;

/** When each letter of a word starts moving and for how long: the wave's head reaches letter j at
 * `litMs + durMs * j / n`, the letter rising from AHEAD letter-times before it to BEHIND after it. */
export function planLetters(word: WordPlan): { text: string; startMs: number; durMs: number }[] {
  const letters = Array.from(word.text);
  const each = word.durMs / (letters.length || 1);
  return letters.map((text, j) => ({
    text,
    startMs: Math.round(word.litMs + (j - AHEAD) * each),
    durMs: Math.round(Math.max(220, (AHEAD + BEHIND) * each)),
  }));
}

export interface KineticView {
  root: HTMLElement;
  /** The line being sung now, the next one ("" for none) and how long until it (ms). */
  show(line: string, next: string, lineMs: number): void;
  setPlaying(playing: boolean): void;
  setOn(on: boolean): void;
}

/** How long the old line takes to leave (kinetic.css `k-out`); the new line's words wait for it. */
export const OUT_MS = 180;

export function buildKinetic(): KineticView {
  const root = document.createElement("div");
  root.className = "dp-kinetic";
  root.setAttribute("aria-hidden", "true");
  /** The line just sung, dimmed above (full screen only). */
  const prevEl = document.createElement("div");
  prevEl.className = "k-prev";
  const stage = document.createElement("div");
  stage.className = "k-stage";
  const nextEl = document.createElement("div");
  nextEl.className = "k-next";
  root.append(prevEl, stage, nextEl);
  let current: HTMLElement | null = null;
  let shown = "";

  function show(line: string, next: string, lineMs: number) {
    if (line === shown) {
      if (nextEl.textContent !== next) nextEl.textContent = next;
      return;
    }
    prevEl.textContent = shown;
    shown = line;
    // the old line leaves first; the new one's words start once it is gone (no overlap)
    const wait = current ? OUT_MS : 0;
    if (current) {
      const old = current;
      old.classList.add("out");
      window.setTimeout(() => old.remove(), OUT_MS + 50);
    }
    current = null;
    if (line) {
      const el = document.createElement("div");
      el.className = "k-line";
      el.style.setProperty("--wait", `${wait}ms`);
      for (const w of planWords(line, lineMs - wait)) {
        const span = document.createElement("span");
        span.className = "k-word";
        for (const l of planLetters(w)) {
          const letter = document.createElement("span");
          letter.className = "k-letter";
          letter.textContent = l.text;
          letter.style.setProperty("--at", `${wait + l.startMs}ms`);
          letter.style.setProperty("--dur", `${l.durMs}ms`);
          span.append(letter);
        }
        el.append(span, " ");
      }
      stage.append(el);
      current = el;
    }
    nextEl.classList.remove("in");
    nextEl.textContent = next;
    // restart its fade-in (a reflow between removing and adding the class)
    void nextEl.offsetWidth;
    if (next) nextEl.classList.add("in");
  }

  return {
    root,
    show,
    setPlaying: (playing) => root.classList.toggle("paused", !playing),
    setOn: (on) => root.classList.toggle("on", on),
  };
}
