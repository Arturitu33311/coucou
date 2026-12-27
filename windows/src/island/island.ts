// The island: DOM shell, sizing animation, Mochi placement, mouse handling.
// Mirrors IslandRootView.swift + IslandWindowController.swift.

import { Tracked, Spring, clamp } from "../core/anim";
import { Bridge, IS_TAURI, onDragDrop } from "../core/bridge";
import {
  EXPANDED_CORNER, EXPANDED_W, NOTCH_W, PANEL_H, PANEL_W,
  ROUNDED_CORNER, VIEW_LAYOUTS, botGlowColor, botGlowOpacity, botPosition, chatPromptHeight,
  islandSize,
  QUESTION_PICKER_H,
  type BotEmoteName, type IslandMode, type IslandViewName,
} from "../core/layout";
import { Sound } from "../core/sound";
import { JINX_ID, BACKEND_MOCHI, State } from "../core/state";
import { pillDefinition } from "../core/pills";
import { answerJinxApproval } from "./jinx";
import { selectedAgent } from "./claude-sessions";
import { SPOTIFY_ID, islandDances } from "../core/spotify";
import { BotEngine, hexToRGB } from "../mochi/engine";
import { Greeting } from "../mochi/greeting";
import { createMiniBot, pruneMiniBots, syncMiniBotStates, tickMiniBots } from "../mochi/minibots";
import { parseOutfit } from "../mochi/outfits";
import { UploadCanvas } from "../upload/canvas";
import { USC, UploadSeq } from "../upload/sequence";
import { closePlanCard, openPlanColor, planCardOpen } from "../views/usage";
import { buildHeader, buildViews, type ViewActions, type ViewHost } from "../views/views";
import { buildMusicStrip, type MusicHost } from "../views/music";
import { barsWantedFor, setBarsWanted } from "./music";
import { foldsOnBlur, type PlayerHost } from "../views/player";
import { h, svg } from "../views/dom";
import { IslandStateMachine } from "./fsm";
import { refreshHookPills } from "./integrations";
import { DesktopLink } from "./desktop";
import type { ViewCommand } from "./shortcuts";
import { DRAG_THRESHOLD } from "../mochi/desktop-logic";

const BOT_OVERHANG = 40;
const CLAUDE_DESKTOP_ID = "agent_claude-desktop";
/** Extra canvas on each side of Mochi, for the witch hat's brim and the Santa hat's tip. */
const BOT_SIDE = 24;
import { Dodger, toBoxes, type Box } from "./dodge";
import { hubKey, hubTyping, selectTool, syncHubRuntime } from "../hub/hub";
import { buildStatusPill, pillTint, type PillHost } from "./pill";
import { pickOutfit } from "../mochi/outfits";
import { pillActivities } from "../core/state";
import { summarize } from "./activities";
import { pomodoroPill } from "../hub/pomodoro";

/** Seconds the island stays open after the pointer leaves it, with the Music pill. */
const MUSIC_LEAVE_S = 0.3;
/** How long a note (see above) stays up with the pointer elsewhere. */
const NOTE_LINGER_S = 6;
/**
 * The player is typed into with the pointer anywhere, so the "pointer left" countdown
 * must not fold it mid-search: it waits an hour, and the player folds itself after
 * PLAYER_IDLE_MS without use (views/player.ts).
 */
const PLAYER_HOLD_S = 3600;
/** With "open on hover": how long the pointer rests on the minimised island before it opens. */
const HOVER_OPEN_S = 0.9;
/** Frame interval while only the minimised Music pill animates (≈ 12 fps)… */
const STRIP_FRAME_MS = 80;
/** …and with the real-time bars, which need to keep up with the music (≈ 30 fps). */
const STRIP_FRAME_LIVE_MS = 33;
/** Same margin as the Rust hit test (src-tauri/src/island.rs). */
const HIT_MARGIN = 14;

/** The three views the drop sequence owns; leaving them stops the engine. */
const UPLOAD_VIEWS: ReadonlySet<IslandViewName> = new Set(["upload", "uploading", "choose"]);

/** Seconds between the drop and the moment the progress bar starts filling. */
const PRE_PROGRESS = USC.T_PROG_START - USC.T_DROP;

const modeOrder = (m: IslandMode) => (m === "hidden" ? 0 : m === "compact" ? 1 : 2);

export class Island {
  readonly fsm = new IslandStateMachine();
  /** Mochi on the desktop: his life cycle and the drag out of the island. */
  readonly desktop: DesktopLink;

  private root: HTMLElement;
  private islandEl!: HTMLElement;
  private clipEl!: HTMLElement;
  private contentEl!: HTMLElement;
  private viewsEl!: HTMLElement;
  private botCanvas!: HTMLCanvasElement;
  private botGlow!: HTMLElement;
  private greetingCanvas!: HTMLCanvasElement;
  private miniGrid!: HTMLElement;
  /** The Music pill shown on the minimised island. */
  private strip!: MusicHost;
  /** Its neighbour in the same place: a recording, a reminder, news, the Pomodoro. */
  private pill!: PillHost;
  /** The quiet details: a hairline along the lower edge (battery, recording) and an "offline" mark. */
  private hair!: HTMLElement;
  private hairFill!: HTMLElement;
  private netDot!: HTMLElement;
  private micDot!: HTMLElement;
  private actChip!: HTMLElement;
  private countdown!: HTMLElement;
  private wakeStrip!: HTMLElement;

  private header!: ViewHost;
  private views!: Map<IslandViewName, ViewHost>;
  private uploadCanvas!: UploadCanvas;

  private width = new Tracked(NOTCH_W);
  private height = new Tracked(0);
  private radius = new Tracked(ROUNDED_CORNER);
  /** How far the island has stepped aside for the buttons of a window behind it (see dodge.ts). */
  private dodge = new Tracked(0);
  private dodgeTarget = 0;
  /** Mochi's current tint; eased toward its target so covers crossfade. */
  private mochiTint: [number, number, number] | null = null;
  private dodger = new Dodger();
  private dodgeTimer: number | null = null;
  private lastWantsKeys = false;
  private zones: Box[] = [];
  private pointer: { x: number; y: number } | null = null;
  private botCx = new Spring(46);
  private botCy = new Spring(16);
  private botSize = new Spring(10);

  private engine = new BotEngine();
  private greeting = new Greeting();
  private greetingShown = false;

  private running = false;
  private lastFrame = 0;
  private dirty = true;
  private canvasPx = 0;

  // Rust starts the window at full size so the launch greeting has room.
  private collapsed = false;
  private collapseTimer: number | null = null;
  private wasInIsland = false;
  /** Last shape handed to Rust for the click-through test. */
  private pushedRect = { x: -1, y: -1, w: -1, h: -1 };

  // Bot hover → love (IslandWindowController.botHoverIn)
  private botHovering = false;
  private botHoverTimer: number | null = null;
  private lastLoveTime = 0;
  private botHoverStart = { x: 0, y: 0 };

  private confusedRecovery: number | null = null;
  private prevViewBeforeConfused: IslandViewName = "overview";
  private lastSyncedView: IslandViewName | null = null;

  /** The launch greeting ended, or the island came out of hidden — two of the
   *  moments the Monday recap may open (see src/recap/recap.ts). */
  onGreetingDone: (() => void) | null = null;
  onWake: (() => void) | null = null;

  /** Where a press on Mochi started: moving past DRAG_THRESHOLD drags him out. */
  private botPress: { x: number; y: number } | null = null;

  /** The next reveal from hidden makes no peek (music starting, as on macOS). */
  private silentReveal = false;

  /** Drop sequence bookkeeping: last tick played, and whether the ✓ has fired. */
  private uploadTens = 0;
  private uploadDone = false;

  constructor(root: HTMLElement) {
    this.root = root;
    this.desktop = new DesktopLink({
      reveal: () => this.reveal(),
      wardrobeFromDesktop: () => this.wardrobeFromDesktop(),
      dizzyFromDesktop: () => this.handleDizzy(),
    });
    this.build();
    this.wireFsm();
    this.wireInput();
    this.engine.onDizzy = () => this.handleDizzy();
    this.greeting.onComplete = () => {
      this.fsm.greetComplete();
      this.onGreetingDone?.();
    };
    State.subscribe(() => {
      this.dirty = true;
      this.ensureRunning();
    });
  }

  /** The request has its answer: the card goes and the session carries on. */
  private closeApproval() {
    State.endApproval();
    this.fsm.pinned = false;
    this.setView(State.defaultView());
  }

  /**
   * Folds a card that is waiting for an answer down to the compact island,
   * without answering it (Mac #290). Nothing is decided: the request keeps
   * waiting, the island stays on screen, and opening it shows the card again.
   */
  foldApproval() {
    if (!State.pendingApproval || State.mode !== "expanded") return;
    State.isPinned = true;
    this.fsm.pinned = true;
    this.fsm.forcePetit();
  }

  // ── DOM ─────────────────────────────────────────────────────────────────────

  private build() {
    const actions: ViewActions = {
      setView: (v) => this.setView(v),
      cancelDrop: () => this.discardDrop(),
      collapse: () => this.collapse(),
      foldApproval: () => this.foldApproval(),
      setFocus: (id) => {
        State.setFocus(id);
        Sound.play("blip");
        // A pill with a waiting request opens on its card: going back to it
        // after looking at another pill brings the card up again.
        const req = State.pendingApproval;
        if (req?.pillId === id) this.setView(req.questions ? "question" : "approval");
      },
      openTerminal: () => {
        const task = State.focusTask;
        // Sessions from the Claude desktop app live there, not in a terminal.
        if (task?.id === CLAUDE_DESKTOP_ID) void Bridge.openClaudeDesktop();
        else void Bridge.openSession(task?.sessionId ?? null, task?.sessionCwd ?? null);
      },
      // The ↗ button — same targets as openAgentTarget() on macOS.
      openTarget: () => {
        const task = State.focusTask;
        if (!task) return;
        const urls: Record<string, string> = {
          integration_resend: "https://resend.com/emails",
          integration_vercel: "https://vercel.com/dashboard",
          integration_github: "https://github.com/pulls",
          integration_stripe: "https://dashboard.stripe.com/payments",
          integration_notion: "https://notion.so",
          integration_calcom: "https://app.cal.com/bookings",
        };
        if (task.id === CLAUDE_DESKTOP_ID) void Bridge.openClaudeDesktop();
        else if (task.id === "integration_music") this.setView("music");
        else if (task.id === JINX_ID) actions.talkToJinx();
        else if (task.id === "integration_claude" || task.sessionId) {
          void Bridge.openSession(task.sessionId ?? null, task.sessionCwd ?? null);
        } else if (task.id === "integration_n8n") void Bridge.openN8n();
        else if (task.id === SPOTIFY_ID) void Bridge.spotifyOpen();
        else if (urls[task.id]) void Bridge.openUrl(urls[task.id]);
      },
      openUrl: (url) => {
        if (url) void Bridge.openUrl(url);
      },
      decide: (d, note, requestId) => {
        const req = State.pendingApproval;
        void Bridge.log(`decide ${d} req=${req?.requestId ?? "none"}`);
        if (!req) return;
        // If the card this click was made on has since been replaced by another request, the click
        // must not answer the new one.
        if (requestId !== undefined && requestId !== req.requestId) return;
        Sound.play(d === "deny" ? "blip" : "approve");
        // Jinx's requests go back to Hermes; everything else is the agent's relay.
        if (req.jinxRun) answerJinxApproval(d === "allow");
        else if (d === "deny" && note) void Bridge.approvalDenyNote(req.requestId, note);
        else void Bridge.approvalDecision(req.requestId, d);
        this.closeApproval();
      },
      answer: (answers) => {
        const req = State.pendingApproval;
        if (!req) return;
        Sound.play("approve");
        void Bridge.approvalAnswer(req.requestId, answers);
        this.closeApproval();
      },
      answerInTerminal: () => {
        const req = State.pendingApproval;
        if (!req) return;
        Sound.play("blip");
        void Bridge.approvalDecline(req.requestId);
        this.closeApproval();
      },
      talkToJinx: () => {
        State.chatTarget = "jinx";
        this.setView("prompt");
      },
      stopJinx: () => {
        void Bridge.jinxStop();
      },
      submitQuestion: () => {
        const req = State.pendingQuestion;
        if (!req) return;
        // Each question's text is the key of its answer: a label for a single-select
        // question, the list of labels for a multi-select one.
        const answers: Record<string, string | string[]> = {};
        req.questions.forEach((q, i) => {
          const picked = req.answers[i];
          if (picked && picked.length > 0) answers[q.question] = q.multiSelect ? picked : picked[0];
        });
        void Bridge.log(`question answered req=${req.requestId}`);
        Sound.play("approve");
        void Bridge.questionAnswer(req.requestId, answers);
        this.closeQuestion();
      },
      questionToTerminal: () => {
        const req = State.pendingQuestion;
        if (!req) return;
        void Bridge.log(`question → terminal req=${req.requestId}`);
        Sound.play("blip");
        void Bridge.approvalDecline(req.requestId);
        this.closeQuestion();
      },
      toggleSound: () => {
        State.settings.soundEnabled = !State.settings.soundEnabled;
        Sound.setEnabled(State.settings.soundEnabled);
        void Bridge.saveSettings(State.settings);
        State.notify();
      },
      setVolume: (v) => {
        State.settings.soundVolume = v;
        Sound.setVolume(v);
        void Bridge.saveSettings(State.settings);
        State.notify();
      },
      setAutoClose: (s) => {
        State.settings.autoCloseInterval = s;
        this.fsm.homeToPetitDelay = s;
        void Bridge.saveSettings(State.settings);
        State.notify();
      },
      openSettingsWindow: () => void Bridge.openSettingsWindow(),
      blip: () => Sound.play("blip"),
      chooseOutfit: (selection) => {
        if (parseOutfit(State.settings.mochiOutfit) === selection) return;
        State.settings.mochiOutfit = selection;
        void Bridge.saveSettings(State.settings);
        Sound.play("pop");
        this.engine.triggerEmote("proud");
        State.notify();
      },
      previewOutfit: (outfit) => {
        State.wardrobePreview = outfit;
        State.notify();
      },
    };

    this.wakeStrip = h("div", { id: "wake-strip" });
    this.botGlow = h("div", { id: "bot-glow" });
    this.botCanvas = h("canvas", { id: "bot-canvas" });
    this.greetingCanvas = h("canvas", { id: "greeting-canvas" });
    this.miniGrid = h("div", { id: "mini-grid" });
    this.countdown = h("div", { id: "countdown" });

    this.header = buildHeader(actions);
    this.views = buildViews(actions, () => this.animateGeometry(false));
    this.viewsEl = h("div", { id: "views" });
    for (const v of this.views.values()) this.viewsEl.append(v.el);
    this.contentEl = h("div", { id: "content" }, this.header.el, this.viewsEl);

    // The drop sequence draws the card, the bar and its own Mochi. It sits under
    // the header, which stays visible on top of it exactly as on macOS.
    this.uploadCanvas = new UploadCanvas({
      ask: () => {
        State.promptContext = State.droppedFile
          ? { kind: "file", name: State.droppedFile.name, path: State.droppedFile.path }
          : null;
        State.chatTarget = "mochi";
        this.setView("prompt");
      },
      askJinx: () => {
        State.promptContext = State.droppedFile
          ? { kind: "file", name: State.droppedFile.name, path: State.droppedFile.path }
          : null;
        State.chatTarget = "jinx";
        this.setView("prompt");
      },
      toCloud: (dest) => void this.sendToCloud(dest),
      cancel: () => this.discardDrop(),
    });

    this.clipEl = h(
      "div",
      { id: "island-clip" },
      this.greetingCanvas,
      this.uploadCanvas.el,
      this.contentEl,
    );
    // Same inputs as the GNOME extension's pill (its defaults): click plays or
    // pauses, double-click / right-click open the full view, middle-click raises
    // the player, the wheel changes track.
    this.strip = buildMusicStrip({
      toggle: () => void Bridge.musicControl("playpause"),
      next: () => void Bridge.musicControl("next"),
      previous: () => void Bridge.musicControl("previous"),
      raise: () => void Bridge.musicControl("raise"),
      open: () => this.alert("music"),
    });
    this.pill = buildStatusPill({
      openPomodoro: () => {
        selectTool("pomodoro");
        this.alert("tool");
      },
      openActivities: () => {
        selectTool("today");
        this.alert("tool");
      },
      blip: () => Sound.play("blip"),
    });
    this.hairFill = h("i");
    this.hair = h("div", { id: "sys-hair" }, this.hairFill);
    this.netDot = h("div", { id: "net-dot", title: "No internet" }, svg("M2 8.5a14 14 0 0 1 20 0 M5.5 12a9 9 0 0 1 13 0 M9 15.5a4.5 4.5 0 0 1 6 0 M12 19.2v.01 M3 3l18 18", 12, { stroke: 2 }));
    this.micDot = h("button", { id: "mic-dot", title: "Microphone in use" }, svg("M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3z M6 11a6 6 0 0 0 12 0 M12 17v4", 12, { stroke: 2.2 }));
    // It has its own action: the island must not open (or fold) because it was pressed.
    this.micDot.addEventListener("mousedown", (e) => e.stopPropagation());
    this.micDot.addEventListener("click", (e) => {
      e.stopPropagation();
      Sound.play("blip");
      selectTool("quick");
      this.alert("tool");
    });
    // The server's activities as a chip on the Music strip (the strip is the user's own: downloads
    // never take its place). The status pill carries its own chip when another pill owns the slot.
    this.actChip = h("button", { id: "act-chip" });
    this.actChip.addEventListener("mousedown", (e) => e.stopPropagation());
    this.actChip.addEventListener("click", (e) => {
      e.stopPropagation();
      Sound.play("blip");
      selectTool("today");
      this.alert("tool");
    });
    this.islandEl = h(
      "div",
      { id: "island" },
      this.clipEl,
      this.botGlow,
      this.botCanvas,
      this.strip.el,
      this.pill.el,
      this.hair,
      this.netDot,
      this.micDot,
      this.actChip,
      this.miniGrid,
      this.countdown,
    );

    const dpr = Math.min(2, window.devicePixelRatio || 1);
    this.greetingCanvas.width = Math.round(EXPANDED_W * dpr);
    this.greetingCanvas.height = Math.round(150 * dpr);
    this.greetingCanvas.style.width = `${EXPANDED_W}px`;
    this.greetingCanvas.style.height = "150px";

    this.root.append(this.wakeStrip, this.islandEl);
    this.applyGeometry();
  }

  // ── FSM ─────────────────────────────────────────────────────────────────────

  private wireFsm() {
    this.fsm.homeToPetitDelay = State.settings.autoCloseInterval;
    // With the Music pill showing a track, the minimised island stays up.
    // A program recording the microphone keeps it up too: it is the only place that says so.
    this.fsm.keepCompact = () => State.stripWanted() || State.micOn();
    // Upstream's open-on-hover opens at once; this fork's waits for the pointer to rest
    // (fsm.hoverOpenDelay, set in applyLeaveDelay). Only one of them may run.
    this.fsm.openOnHover = false;
    this.fsm.onTransition = (from, to) => {
      // The greeting is over, however it ended: back to his desktop spot.
      if (from === "coucou" && to !== "coucou") this.desktop.launch();
      switch (to) {
        case "hidden":
          this.setMode("hidden");
          break;
        case "petit":
          if (from === "coucou") this.greeting.interrupt();
          else if (from === "hidden" && !this.silentReveal) Sound.play("peek");
          this.setMode("compact");
          if (from === "coucou") State.view = State.defaultView();
          if (!this.wasInIsland) this.fsm.mouseLeft();
          break;
        case "home":
          this.expand(State.defaultView());
          if (!this.wasInIsland) {
            this.applyLeaveDelay();
            this.fsm.mouseLeft();
          }
          // Hooks may have been installed in a terminal since: the idle cards
          // say so on the next open, without polling while the island is shut.
          void refreshHookPills();
          break;
        case "coucou":
          this.expand("greeting");
          this.greeting.start();
          break;
      }
      State.notify();
      if (from === "hidden") this.onWake?.();
    };
  }

  launch() {
    this.fsm.launch();
  }

  /** Mochi's face, for whoever reads the room (see mochi/scene.ts). */
  get mochi(): BotEngine {
    return this.engine;
  }

  // ── Mode / view ─────────────────────────────────────────────────────────────

  private setMode(mode: IslandMode) {
    const prev = State.mode;
    if (mode === prev) return;
    State.mode = mode;
    if (mode === "expanded") Sound.play("open");
    if (prev === "expanded") {
      Sound.play("close");
      // A folded card is still waiting: it keeps the island pinned.
      if (!State.pendingApproval) State.isPinned = false;
      void Bridge.focusWindow(false);
    }
    if (mode !== "expanded") {
      closePlanCard();
      this.engine.resetMorph();
      // Nothing can be seen of the sequence once the island is shut, and leaving
      // it running would keep the frame loop awake — the island must cost
      // nothing while hidden.
      UploadSeq.deactivate();
    }
    this.updateWindowCollapsed();
    this.animateGeometry(modeOrder(mode) < modeOrder(prev));
    State.notify();
  }

  /** True while the drop sequence owns the island body. */
  private get uploadActive(): boolean {
    return State.mode === "expanded" && UploadSeq.isActive && UPLOAD_VIEWS.has(State.view);
  }

  /** Navigating out of the drop flow ends the sequence, as on macOS. */
  private stopSequenceIfLeaving(view: IslandViewName) {
    if (UploadSeq.isActive && !UPLOAD_VIEWS.has(view)) UploadSeq.deactivate();
  }

  /**
   * Entering the player remembers where from (Esc goes back to Music only from
   * there), and entering or leaving it changes how long the island waits once the
   * pointer has left: the player keeps itself open while it is used (views/player.ts).
   */
  private notePlayer(view: IslandViewName) {
    const entering = view === "player" && State.view !== "player";
    const leaving = view !== "player" && State.view === "player";
    if (entering) State.playerFrom = State.mode === "expanded" ? State.view : null;
    if (entering || leaving) {
      State.view = view;
      this.applyLeaveDelay();
    }
  }

  expand(view: IslandViewName) {
    this.stopSequenceIfLeaving(view);
    if (view !== "overview") closePlanCard();
    this.notePlayer(view);
    State.view = view;
    if (State.mode !== "expanded") this.setMode("expanded");
    else this.animateGeometry(false);
    State.lastActivity = performance.now();
    State.notify();
  }

  setView(view: IslandViewName) {
    this.stopSequenceIfLeaving(view);
    if (view !== "overview") closePlanCard();
    if (State.mode !== "expanded") {
      this.fsm.forceHome();
      this.notePlayer(view);
      State.view = view;
      this.animateGeometry(false);
      State.notify();
      return;
    }
    const grew = VIEW_LAYOUTS[view].height >= VIEW_LAYOUTS[State.view].height;
    this.notePlayer(view);
    State.view = view;
    State.lastActivity = performance.now();
    this.animateGeometry(!grew);
    State.notify();
  }

  /** The question card is done, whichever way: back to work, keyboard given back. */
  private closeQuestion() {
    State.pendingQuestion = null;
    State.isPinned = false;
    this.fsm.pinned = false;
    void Bridge.focusWindow(false);
    State.updateTask("integration_claude", "working");
    State.setPillBadge("integration_claude", null);
    const previous = State.focusBeforeApproval;
    State.focusBeforeApproval = null;
    if (previous && State.tasks.some((t) => t.id === previous)) {
      State.setFocus(previous);
    }
    this.setView(State.defaultView());
  }

  collapse() {
    // A waiting card is only ever folded, never dropped by a close.
    if (State.pendingApproval) {
      this.foldApproval();
      return;
    }
    State.isPinned = false;
    this.fsm.pinned = false;
    // Drive the state machine rather than the mode: setting the mode behind its
    // back left it thinking the island was still open, and a click on the compact
    // island then did nothing — the island could never be reopened.
    this.fsm.forcePetit();
  }

  /** Alert from the hook server: open on this view. Pinned alerts never auto-close. */
  alert(view: IslandViewName) {
    this.fsm.pinned = State.isPinned;
    this.fsm.forceHome();
    this.expand(view);
    // An alert that arrives while the pointer is elsewhere has no "pointer left" to start its
    // timer: start it now, so it is read and then folds away. forceHome has just armed that
    // timer with the glance delay (0.3 s, from openOnHover / the Music pill), which is meant
    // for a quick look at a track: a finished task or an error opened and shut in a blink.
    if (!this.wasInIsland && !State.isPinned) {
      const linger = view === "player" ? PLAYER_HOLD_S : view === "note" ? NOTE_LINGER_S : State.settings.autoCloseInterval;
      this.fsm.homeToPetitDelay = linger;
      this.fsm.mouseLeft();
    }
  }

  /**
   * Opened from the keyboard (the toggle shortcut): the pointer is elsewhere, so the short
   * "pointer left" delay of hover-opening would fold it away at once. It keeps the user's
   * auto-close time instead.
   */
  openFromKeyboard() {
    this.alert(State.defaultView());
    if (!this.wasInIsland && !State.isPinned) {
      this.fsm.homeToPetitDelay = State.settings.autoCloseInterval;
      this.fsm.mouseLeft();
    }
  }

  reveal() {
    this.fsm.reveal();
  }

  /**
   * The Music pill gained or lost a track, or was switched on or off: resize the
   * minimised island to carry it (or to drop it), bring it up if it was hidden,
   * and let it retract again once nothing keeps it there.
   */
  refreshMusicStrip() {
    this.refreshStrip();
  }

  /** The pill (Music, recording, reminder, news, Pomodoro) appeared or went: resize, reveal, settle. */
  refreshStrip() {
    if (State.mode === "compact") this.animateGeometry(false);
    if (State.stripWanted() || State.micOn()) {
      if (State.mode === "hidden") this.fsm.reveal();
    } else {
      this.fsm.settle();
    }
    this.ensureRunning();
    State.notify();
  }

  /** Music started playing: the compact island, without the peek sound (musicReveal). */
  revealSilently() {
    this.silentReveal = true;
    this.fsm.reveal();
    this.silentReveal = false;
  }

  /** Right-click on Mochi: wardrobe open ↔ back to the usual view. */
  toggleWardrobe() {
    if (State.paused || State.mode === "hidden") return;
    // The greeting and the drop sequence draw a Mochi of their own.
    if (State.mode === "expanded" && (State.view === "greeting" || this.uploadActive)) return;
    if (State.mode === "expanded" && State.view === "wardrobe") this.setView(State.defaultView());
    else this.setView("wardrobe");
  }

  /**
   * Right-click on the desktop Mochi (macOS openWardrobeFromDesktop): opens the
   * wardrobe from any state, or goes back if it is already open.
   */
  wardrobeFromDesktop() {
    this.wardrobeAnywhere();
  }

  /**
   * The wardrobe from any state — compact or hidden island included — or back
   * to the usual view if it is already open. The desktop Mochi's right-click
   * and the wardrobe shortcut (`open-wardrobe`) both land here.
   */
  wardrobeAnywhere() {
    if (State.mode === "expanded" && State.view === "wardrobe") {
      this.setView(State.defaultView());
      return;
    }
    if (State.paused) return;
    this.alert("wardrobe");
  }

  /** An alert stopped waiting for an answer: let the island auto-close again. */
  dropPin() {
    this.fsm.pinned = false;
    // The countdown the pin held back starts now, if the mouse is elsewhere.
    if (!this.wasInIsland) this.fsm.mouseLeft();
  }

  // ── Keyboard shortcuts (island/shortcuts.ts) ────────────────────────────────

  emote(name: BotEmoteName, seconds?: number) {
    this.engine.triggerEmote(name, seconds);
    this.ensureRunning();
  }

  /** Ctrl+P: keep the open island from folding away, or let it fold again. */
  setPinned(on: boolean) {
    State.isPinned = on;
    this.fsm.pinned = on;
    if (on) {
      // The countdown bar reads the state machine's deadline, cleared with it.
      this.fsm.cancelTimers();
    } else if (!this.wasInIsland && this.fsm.state === "home") {
      this.fsm.mouseLeft();
    }
    State.notify();
  }

  /** The island takes the keyboard, so its own shortcuts work (Mac: makeKey).
   *  It gives it back when it closes, or when the chat is left. */
  takeKeyboard() {
    void Bridge.focusWindow(true);
  }

  /** The desktop shortcut needs a desktop Mochi: none on GNOME's Wayland. */
  canLeaveIsland(): boolean {
    return this.desktop.supported;
  }

  /** The desktop shortcut (macOS DesktopMochiController.flyOutOrHome). */
  flyOutOrHome() {
    // The greeting and the drop sequence draw a Mochi of their own: he stays
    // for them, as he does for a drag (canDragOut).
    const busy = State.mode === "expanded" && (State.view === "greeting" || this.uploadActive);
    if (busy && !State.mochiOnDesktop) return;
    this.desktop.flyOutOrHome();
  }

  /** Ctrl+O / Ctrl+E go to the view on screen. */
  viewCommand(command: ViewCommand) {
    this.views.get(State.view)?.command?.(command);
  }

  // ── File drop ───────────────────────────────────────────────────────────────

  private onDragDrop(e: { type: string; paths?: string[] }) {
    if (e.type !== "over") void Bridge.log(`drag ${e.type} ${e.paths?.length ?? 0} file(s)`);
    if (State.paused) return;
    switch (e.type) {
      case "enter":
      case "over": {
        if (State.fileDragOver) return;
        State.fileDragOver = true;
        // In a conversation the file belongs to it: the chat stays on screen and takes the file on drop.
        if (this.dropGoesToChat()) {
          this.engine.animateMorph(1);
          break;
        }
        this.engine.animateMorph(1);
        // enterZone must run before the island expands, so the sequence is
        // already active by the time the view becomes `upload`.
        UploadSeq.enterZone(State.mouseInIsland.x, State.mouseInIsland.y);
        this.alert("upload");
        // Waking the island from minimised goes through the home view, which ends the sequence
        // (leaving the drop flow): start it again now that the upload view is up.
        if (!UploadSeq.isActive) UploadSeq.enterZone(State.mouseInIsland.x, State.mouseInIsland.y);
        break;
      }
      case "leave": {
        if (!State.fileDragOver) return;
        State.fileDragOver = false;
        this.engine.animateMorph(0);
        // The island deliberately stays open: the drag session is still alive.
        UploadSeq.exitZone();
        State.notify();
        break;
      }
      case "drop": {
        State.fileDragOver = false;
        const path = e.paths?.[0];
        if (!path) {
          this.engine.animateMorph(0);
          if (!this.dropGoesToChat()) this.setView(State.defaultView());
          return;
        }
        if (this.dropGoesToChat()) this.attachToChat(path);
        else this.swallow(path);
        break;
      }
    }
  }

  /** Straight to the cloud, no model involved: the same upload as the Hub's Shelf. */
  private cloudBusy = false;
  private async sendToCloud(dest: "school" | "drive") {
    const file = State.droppedFile;
    if (!file || this.cloudBusy) return;
    this.cloudBusy = true;
    State.uploadStatus = dest === "school" ? "Sending to the server, then to OneDrive…" : "Uploading to Google Drive…";
    State.notify();
    try {
      const folder = (dest === "school" ? State.settings.schoolFolder : State.settings.driveFolder) || "";
      const r = await Bridge.shelfUpload(file.path, dest, folder);
      State.uploadStatus = `✓ ${r.location}`;
      Sound.play("approve");
    } catch (e) {
      const m = String(e).replace(/^Error:\s*/, "");
      State.uploadStatus = (m === "reauth" ? "The school sign-in expired: sign in again from the Hub, Shelf." : m).slice(0, 70);
      Sound.play("error");
    } finally {
      this.cloudBusy = false;
      State.notify();
    }
  }

  /** The chat with an agent (Claude Code, Jinx, a new session) is open: a dropped file goes into it. */
  private dropGoesToChat(): boolean {
    return State.mode === "expanded" && State.view === "prompt" && State.chatTarget !== "mochi";
  }

  /** Puts the file in the open conversation: it rides with the next message, as with the Shelf's Jinx/Claude buttons. */
  private attachToChat(path: string) {
    const name = path.split(/[\\/]/).pop() || "file";
    State.droppedFile = { name, path };
    State.promptContext = { kind: "file", name, path };
    State.jinxFilePath = null;
    State.agentFilePath = null;
    this.engine.animateMorph(0);
    this.engine.triggerEmote("happy");
    Sound.play("approve");
    State.notify();
    void Bridge.ingestFile(path)
      .then((file) => {
        State.droppedFile = { name: file.name, path: file.path };
        State.promptContext = { kind: "file", name: file.name, path: file.path };
        State.notify();
      })
      .catch((err) => {
        State.droppedFile = null;
        State.promptContext = null;
        State.noteMessage = String(err).replace(/^Error:\s*/, "");
        Sound.play("error");
        this.setView("note");
        window.setTimeout(() => this.setView("prompt"), 2400);
      });
  }

  /**
   * Mochi eats the file. Nothing here waits on the file system: the copy into
   * the inbox runs in the background and swaps the path in when it lands, so a
   * slow disk can never stall the animation — same as FileDropHandler on macOS.
   */
  private swallow(path: string) {
    const name = path.split(/[\\/]/).pop() || "file";
    State.droppedFile = { name, path };
    State.promptContext = { kind: "file", name, path };
    State.chatHistory = [];
    State.jinxHistory = [];
    State.jinxFilePath = null;
    void Bridge.chatReset();
    State.uploadStatus = "";

    UploadSeq.performDrop(State.uploadDuration);
    this.uploadTens = 0;
    this.uploadDone = false;

    this.engine.gulp();
    Sound.play("approve");
    this.engine.triggerEmote("happy");
    this.engine.animateMorph(0);

    State.uploadProgress = 0;
    this.setView("uploading");
    this.ensureRunning();

    void Bridge.ingestFile(path)
      .then((file) => {
        // Cancelled (or replaced by another drop) while the copy was running.
        if (State.droppedFile?.path !== path) return;
        State.droppedFile = { name: file.name, path: file.path };
        State.promptContext = { kind: "file", name: file.name, path: file.path };
        State.notify();
      })
      .catch((err) => {
        if (State.droppedFile?.path !== path) return;
        UploadSeq.deactivate();
        State.noteMessage = String(err).replace(/^Error:\s*/, "");
        this.engine.animateMorph(0);
        this.setView("note");
        Sound.play("error");
        window.setTimeout(() => this.setView(State.defaultView()), 2400);
      });
  }

  /** "Cancel" on the dropped file: forget it, so the chat does not pick it up. */
  private discardDrop() {
    State.droppedFile = null;
    State.promptContext = null;
    this.setView(State.defaultView());
  }

  /**
   * Sounds and view changes hung off the canvas timeline: a `tick` every 10 %,
   * the ✓ chime when the bar completes, then `choose` once Mochi has grown back.
   */
  private stepSequence() {
    const since = UploadSeq.sinceDrop();
    if (since == null) return;
    const dur = State.uploadDuration;
    const p = Math.max(0, Math.min(1, (since - PRE_PROGRESS) / dur));

    const tens = Math.floor(p * 10);
    if (tens > this.uploadTens && tens < 10) {
      this.uploadTens = tens;
      Sound.play("tick");
    }

    if (!this.uploadDone && since >= PRE_PROGRESS + dur) {
      this.uploadDone = true;
      Sound.play("approve");
      this.engine.triggerEmote("happy");
    }
    // The extra second is the grow-back, after which the choose card is up.
    if (since >= PRE_PROGRESS + dur + 1 && State.view === "uploading") {
      this.setView("choose");
    }
  }

  // ── Geometry ────────────────────────────────────────────────────────────────

  private targetSize(): { w: number; h: number; r: number } {
    let { w, h } = islandSize(State.mode, State.view, State.chatHistory.length, State.stripWanted());
    if (State.mode === "expanded" && State.view === "question" && State.pendingApproval?.questions) {
      h = QUESTION_PICKER_H;
    }
    const r = State.mode === "expanded" ? EXPANDED_CORNER : ROUNDED_CORNER;
    return { w, h, r };
  }

  private animateGeometry(shrinking: boolean) {
    const { w, h, r } = this.targetSize();
    if (shrinking) {
      this.width.curveTowards(w);
      this.height.curveTowards(h);
      this.radius.curveTowards(r);
    } else {
      this.width.springTo(w);
      this.height.springTo(h);
      this.radius.springTo(r);
    }
    this.ensureRunning();
  }

  private applyGeometry() {
    const w = this.width.value;
    const hh = this.height.value;
    const r = this.radius.value;
    this.islandEl.style.width = `${w}px`;
    this.islandEl.style.height = `${hh}px`;
    this.islandEl.style.borderRadius = `0 0 ${r}px ${r}px`;
    const shift = this.dodgeNow(w);
    this.islandEl.style.transform = `translateX(calc(-50% + ${shift}px))`;
    // These follow the island as it resizes, so they belong here rather than in
    // the state-driven DOM sync.
    this.miniGrid.style.left = `${w - 40 - 14.5}px`;
    this.miniGrid.style.top = `${hh / 2 - 14.5}px`;
    // The Music pill sits between Mochi (left) and the mini grid (right).
    const stripH = Math.max(0, Math.min(30, hh - 8));
    this.strip.el.style.left = "58px";
    this.strip.el.style.width = `${Math.max(0, w - 58 - 68)}px`;
    this.strip.el.style.height = `${stripH}px`;
    this.strip.el.style.top = `${(hh - stripH) / 2}px`;
    this.pill.el.style.left = "58px";
    this.pill.el.style.width = `${Math.max(0, w - 58 - 68)}px`;
    this.pill.el.style.height = `${stripH}px`;
    this.pill.el.style.top = `${(hh - stripH) / 2}px`;
    // The offline mark: in a corner of the minimised island, beside the header's buttons when open.
    this.netDot.style.top = State.mode === "expanded" ? "11px" : "3px";
    this.netDot.style.left = State.mode === "expanded" ? `${w - 96}px` : `${w - 18}px`;
    // The microphone dot sits just inside it.
    // (Minimised: the free corner opposite the mini pills, beside Mochi.)
    this.micDot.style.top = State.mode === "expanded" ? "9px" : "8px";
    this.micDot.style.left = State.mode === "expanded" ? `${w - 124}px` : "4px";
    this.greetingCanvas.style.left = `${(w - EXPANDED_W) / 2}px`;
    this.uploadCanvas.el.style.left = `${(w - EXPANDED_W) / 2}px`;

    // The mouse area goes to where the island is headed, not where it is: a click on the
    // button it stepped away from must reach the button at once.
    const rect = { x: (this.viewportW() - w) / 2 + this.dodgeEnd(w), y: 0, w, h: hh };
    const p = this.pushedRect;
    if (Math.abs(p.x - rect.x) > 0.5 || Math.abs(p.w - rect.w) > 0.5 || Math.abs(p.h - rect.h) > 0.5) {
      this.pushedRect = rect;
      void Bridge.setIslandRect(rect.x, rect.y, rect.w, rect.h);
    }
  }

  /** Island rect in window coordinates (origin top-left of the window). */
  private islandRect(): { x: number; y: number; w: number; h: number } {
    const w = this.width.value;
    const hh = this.height.value;
    return { x: (this.viewportW() - w) / 2 + this.dodgeNow(w), y: 0, w, h: hh };
  }

  /** The window's real width (the webview's zoom changes it), the panel's when it is not known yet. */
  private viewportW(): number {
    return window.innerWidth > 0 ? window.innerWidth : PANEL_W;
  }

  /** The step aside is never more than the window has room for at this width. */
  private dodgeNow(w: number): number {
    const room = (this.viewportW() - w) / 2;
    return clamp(this.dodge.value, -room, room);
  }

  private dodgeEnd(w: number): number {
    const room = (this.viewportW() - w) / 2;
    return clamp(this.dodgeTarget, -room, room);
  }

  /** The areas where other windows' buttons are (Linux/X11, from Rust). */
  setObstacles(zones: number[][]) {
    const next = toBoxes(zones);
    // The same areas again (they are repeated every couple of seconds): nothing to do.
    if (JSON.stringify(next) === JSON.stringify(this.zones)) return;
    this.zones = next;
    this.evaluateDodge(performance.now());
  }

  /**
   * Decides, from the pointer and the buttons behind the island, whether it steps
   * aside. Only while minimised: an open island is in use and stays where it is.
   */
  private evaluateDodge(now: number) {
    if (!State.settings.dodgeWindows || State.mode === "hidden") {
      this.dodger.reset();
      this.setDodgeTarget(0);
      return;
    }
    if (State.mode !== "compact") return;
    const w = this.width.value;
    const rest: Box = { x: (this.viewportW() - w) / 2, y: 0, w, h: this.height.value };
    this.setDodgeTarget(this.dodger.update(now, this.pointer, rest, this.zones, (this.viewportW() - w) / 2));
    if (this.dodger.takeNoRoom()) void Bridge.log(`dodge: no room to step aside (island ${Math.round(w)} px, window ${Math.round(this.viewportW())} px)`);
    // The pointer resting is silence, not an event: look again when the waiting is over.
    if (this.dodgeTimer != null) window.clearTimeout(this.dodgeTimer);
    const wait = this.dodger.pending(now);
    this.dodgeTimer = wait == null ? null : window.setTimeout(() => {
      this.dodgeTimer = null;
      this.evaluateDodge(performance.now());
    }, wait);
  }

  private setDodgeTarget(target: number) {
    if (target === this.dodgeTarget) return;
    void Bridge.log(`dodge ${this.dodgeTarget} -> ${target}`);
    this.dodgeTarget = target;
    this.dodge.curveTowards(target, 170);
    this.ensureRunning();
  }

  // ── Window collapse (hidden → tiny wake strip, zero polling) ────────────────

  private updateWindowCollapsed() {
    if (this.collapseTimer != null) {
      window.clearTimeout(this.collapseTimer);
      this.collapseTimer = null;
    }
    if (State.mode === "hidden") {
      // Let the island finish retracting, then drop the window to the wake strip:
      // from there the OS delivers no cursor events, so nothing polls at all.
      this.collapseTimer = window.setTimeout(() => {
        this.collapseTimer = null;
        if (State.mode !== "hidden") return;
        this.collapsed = true;
        void Bridge.setCollapsed(true);
      }, 420);
    } else if (this.collapsed) {
      // Grow the window back before the island animates open.
      this.collapsed = false;
      void Bridge.setCollapsed(false);
    }
  }

  // ── Input ───────────────────────────────────────────────────────────────────

  private wireInput() {
    // The wake strip is the only thing the OS can hit while the island is hidden.
    this.wakeStrip.addEventListener("mouseenter", () => {
      Sound.resume();
      this.applyLeaveDelay();
      if (State.mode === "hidden") this.fsm.mouseEntered();
    });

    // Using the minimised pill (wheel, click) must not open the menu under the pointer.
    this.islandEl.addEventListener("wheel", () => this.fsm.cancelHoverOpen(), { capture: true, passive: true });
    this.islandEl.addEventListener("mousedown", () => this.fsm.cancelHoverOpen(), { capture: true });

    this.islandEl.addEventListener("mousedown", (e) => {
      Sound.resume();
      State.lastActivity = performance.now();
      // A click makes a hover-opened island an ordinary open one.
      this.fsm.userInteracted();
      // A press on Mochi may become a drag out to the desktop.
      if (e.button === 0 && this.isBotHit(e.clientX, e.clientY)) {
        this.botPress = { x: e.clientX, y: e.clientY };
      }
      // Right-click on Mochi opens the wardrobe, and closes it again.
      if (e.button === 2 && this.isBotHit(e.clientX, e.clientY)) {
        this.cancelBotHover();
        this.toggleWardrobe();
        return;
      }
      if (State.mode !== "expanded") {
        this.fsm.click();
        return;
      }
      if (this.isBotHit(e.clientX, e.clientY)) {
        this.cancelBotHover();
        this.engine.slap();
      }
    });

    // No browser menu over Mochi: his right-click is the wardrobe. Everywhere
    // else (the chat field) the webview keeps its own menu.
    this.islandEl.addEventListener("contextmenu", (e) => {
      if (this.isBotHit(e.clientX, e.clientY)) e.preventDefault();
    });

    // Dragging Mochi out of the island puts him on the desktop.
    window.addEventListener("mousemove", (e) => {
      if (this.desktop.carrying) {
        this.desktop.carry(e.clientX, e.clientY);
        return;
      }
      const press = this.botPress;
      if (!press) return;
      if (!(e.buttons & 1)) {
        this.botPress = null;
        return;
      }
      if (Math.hypot(e.clientX - press.x, e.clientY - press.y) <= DRAG_THRESHOLD) return;
      this.botPress = null;
      if (!this.canDragOut()) return;
      this.cancelBotHover();
      this.desktop.pickUp(e.clientX, e.clientY);
    });
    window.addEventListener("mouseup", (e) => {
      this.botPress = null;
      if (this.desktop.carrying) this.desktop.carryEnd(e.clientX, e.clientY);
    });

    // Only keys typed into the island itself land here, never Escape typed in
    // a terminal — so it may fold a waiting card away, as Escape in the notch
    // does on macOS.
    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && State.mode === "expanded") {
        if (State.pendingApproval) this.foldApproval();
        // The player decides: back from an artist, back to Music, or fold.
        else if (State.view === "player") (this.views.get("player") as PlayerHost | undefined)?.escape();
        else if (!State.isPinned) this.collapse();
      } else if (hubKey(e)) e.preventDefault();
      State.lastActivity = performance.now();
    });

    // The player waits an hour for the pointer (PLAYER_HOLD_S), so a click outside it is
    // what folds it: the window then loses the keyboard while the pointer is elsewhere.
    window.addEventListener("blur", () => {
      if (foldsOnBlur(State)) this.collapse();
    });

    void onDragDrop((e) => this.onDragDrop(e));

    // Outside Tauri (plain browser) drive the cursor from DOM events so the
    // island can be inspected with `npm run dev`.
    if (!IS_TAURI) this.followPageCursor();
  }

  /**
   * Takes the cursor from the page's own mouse events instead of Rust's poll.
   * Used where the OS has no global cursor position (Wayland): the events only
   * fire while the pointer is over the island, so leaving the window is
   * reported as a cursor far away, which is what the poll would have said.
   */
  followPageCursor() {
    window.addEventListener("mousemove", (e) => this.onCursor(e.clientX, e.clientY));
    window.addEventListener("mouseout", (e) => {
      if (e.relatedTarget == null) this.onCursor(-10_000, -10_000);
    });
    // Some window managers (GNOME's, over its own panel) report the pointer
    // leaving the window as this instead of a mouseout with no target.
    document.documentElement.addEventListener("mouseleave", () => this.onCursor(-10_000, -10_000));
  }

  /**
   * How long the open island waits after the pointer leaves before it folds back.
   * With the Music pill it is something you glance at and leave, so it folds back
   * almost at once — from its own view and from the overview; the chat, Settings
   * and the drop views keep the user's auto-close time.
   */
  private applyLeaveDelay() {
    const hover = State.settings.openOnHover;
    const glance = hover || (State.musicStrip() && (State.view === "music" || State.view === "overview"));
    // A short message (a notification, the end of a Pomodoro period) needs time to be read.
    this.fsm.homeToPetitDelay =
      State.view === "player" ? PLAYER_HOLD_S
      : State.view === "note" ? NOTE_LINGER_S
      : glance ? MUSIC_LEAVE_S
      : State.settings.autoCloseInterval;
    this.fsm.hoverOpenDelay = hover ? State.settings.hoverOpenDelay || HOVER_OPEN_S : null;
  }

  /**
   * The pointer elsewhere on screen (X11 only): turns Mochi's head, nothing more.
   * While the pointer is over the island the page's own events are the source.
   */
  onGaze(x: number, y: number) {
    if (State.mode === "hidden") return;
    this.pointer = { x, y };
    this.evaluateDodge(performance.now());
    if (this.wasInIsland) {
      // The page learns the pointer left from a mouseout, which a quick move off the
      // window does not always deliver: the island then stayed open until the pointer
      // came back and left again. The screen-wide position settles it.
      const rect = this.islandRect();
      const inside =
        x >= rect.x - HIT_MARGIN && x <= rect.x + rect.w + HIT_MARGIN &&
        y >= rect.y - HIT_MARGIN && y <= rect.y + rect.h + HIT_MARGIN;
      if (!inside) this.onCursor(x, y);
      return;
    }
    State.mouse = { x, y };
    this.ensureRunning();
  }

  /**
   * Pointer on/off the island as the compositor sees it (Linux only). Null
   * until the first report, so a platform that never sends it is not gated.
   */
  private pointerInside: boolean | null = null;

  setPointerInside(inside: boolean) {
    this.pointerInside = inside;
  }

  /** Cursor in window-logical coordinates. */
  onCursor(x: number, y: number) {
    // WebKitGTK can deliver a mousemove after the pointer has left the layer
    // surface; trusting it re-enters the island and the auto-close never runs.
    if (this.pointerInside === false) {
      x = -10_000;
      y = -10_000;
    }
    State.mouse = { x, y };
    this.pointer = x < -5000 ? null : { x, y };
    this.evaluateDodge(performance.now());
    const rect = this.islandRect();
    State.mouseInIsland = { x: x - rect.x, y: y - rect.y };

    // Windows sends no cursor position with an OLE drag, so the drop sequence is
    // fed from the Win32 cursor poll instead — it runs throughout the drag.
    if (UploadSeq.isActive && !UploadSeq.dropped) {
      UploadSeq.updateCursor(State.mouseInIsland.x, State.mouseInIsland.y);
    }

    const inIsland =
      x >= rect.x - HIT_MARGIN && x <= rect.x + rect.w + HIT_MARGIN &&
      y >= rect.y - HIT_MARGIN && y <= rect.y + rect.h + HIT_MARGIN;

    // Recorded before the state machine hears of it: a transition it makes
    // right away (open on hover) reads where the pointer is, and must not see
    // the pointer as still outside.
    const wasIn = this.wasInIsland;
    this.wasInIsland = inIsland;
    // The player's idle fold reads this, not the page's mouse events: once the pointer is off
    // the island the window ignores the cursor and no mouseleave may ever come.
    State.pointerInIsland = inIsland;
    if (inIsland !== wasIn) (this.views.get("player") as PlayerHost | undefined)?.pointer(inIsland);
    if (inIsland && !wasIn) {
      if (this.fsm.state === "coucou") this.greeting.hover();
      this.applyLeaveDelay();
      this.fsm.mouseEntered();
    }
    if (!inIsland && wasIn) {
      if (State.hubEngaged) {
        State.hubEngaged = false; // the keyboard goes back to whatever the user is working in
        State.notify();
      }
      this.applyLeaveDelay();
      this.fsm.mouseLeft();
    }

    // Bot hover → love
    const overBot = State.mode === "expanded" && State.stateOverride == null && this.isBotHit(x, y);
    if (overBot && !this.botHovering) this.botHoverIn(x, y);
    if (!overBot && this.botHovering) this.cancelBotHover();
    this.botHovering = overBot;
    if (this.botHovering) {
      const d = Math.hypot(x - this.botHoverStart.x, y - this.botHoverStart.y);
      if (d > 40) {
        this.botHoverStart = { x, y };
        this.scheduleLove();
      }
    }

    this.ensureRunning();
  }

  /** The greeting and the drop sequence draw a Mochi of their own: not that one. */
  private canDragOut(): boolean {
    if (State.mode === "hidden" || !this.desktop.canPickUp()) return false;
    return !(State.mode === "expanded" && (State.view === "greeting" || this.uploadActive));
  }

  private isBotHit(x: number, y: number): boolean {
    // Out on the desktop, the island's Mochi is invisible: nothing to hit.
    if (State.mochiOnDesktop) return false;
    const rect = this.islandRect();
    const cx = rect.x + this.botCx.value;
    const cy = rect.y + this.botCy.value;
    const radius = this.botSize.value / 2;
    return (x - cx) ** 2 + (y - cy) ** 2 <= radius * radius;
  }

  private botHoverIn(x: number, y: number) {
    if (performance.now() / 1000 - this.lastLoveTime < 6) return;
    this.botHoverStart = { x, y };
    this.engine.blink();
    this.engine.tgEs = 1.08;
    Sound.play("hover");
    this.scheduleLove();
  }

  private scheduleLove() {
    if (this.botHoverTimer != null) window.clearTimeout(this.botHoverTimer);
    this.botHoverTimer = window.setTimeout(() => {
      this.botHoverTimer = null;
      if (!this.botHovering || State.stateOverride != null) return;
      if (performance.now() / 1000 - this.lastLoveTime < 6) return;
      this.lastLoveTime = performance.now() / 1000;
      this.engine.triggerEmote("love");
      Sound.play("love");
    }, 1900);
  }

  private cancelBotHover() {
    if (this.botHoverTimer != null) window.clearTimeout(this.botHoverTimer);
    this.botHoverTimer = null;
    this.engine.tgEs = 1;
  }

  /** Three slaps → dizzy + confused view for 3.3 s, then back. */
  handleDizzy() {
    this.prevViewBeforeConfused = State.view;
    State.stateOverride = "dizzy";
    this.engine.setState("dizzy");
    Sound.play("dizzy");
    this.alert("confused");
    if (this.confusedRecovery != null) window.clearTimeout(this.confusedRecovery);
    this.confusedRecovery = window.setTimeout(() => {
      this.confusedRecovery = null;
      State.stateOverride = null;
      this.engine.setState(State.effectiveState);
      if (State.view === "confused") {
        const fallback = State.defaultView();
        this.setView(this.prevViewBeforeConfused === "confused" ? fallback : this.prevViewBeforeConfused);
      }
      this.engine.triggerEmote("happy");
    }, 3300);
  }

  // ── Frame loop ──────────────────────────────────────────────────────────────

  ensureRunning() {
    if (this.running) return;
    this.running = true;
    this.lastFrame = performance.now();
    requestAnimationFrame(this.frame);
  }

  private frame = (nowMs: number) => {
    const dt = Math.min(0.05, (nowMs - this.lastFrame) / 1000);
    this.lastFrame = nowMs;

    this.width.step(dt, nowMs);
    this.height.step(dt, nowMs);
    this.radius.step(dt, nowMs);
    this.dodge.step(dt, nowMs);
    this.applyGeometry();

    if (this.dirty) {
      this.dirty = false;
      this.syncDom();
    }

    this.updateBotTargets();
    this.botCx.step(dt);
    this.botCy.step(dt);
    this.botSize.step(dt);

    const greetingActive = State.mode === "expanded" && State.view === "greeting";
    if (greetingActive) {
      const gctx = this.greetingCanvas.getContext("2d");
      if (gctx) {
        const dpr = Math.min(2, window.devicePixelRatio || 1);
        gctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        this.greeting.draw(gctx);
      }
    } else {
      // Kept running even while the drop canvas is up, so the island's own Mochi
      // is already in the right place the moment the canvas fades out.
      this.drawBot(dt);
    }

    const uploadActive = this.uploadActive;
    if (uploadActive) this.uploadCanvas.draw(UploadSeq.frame(), nowMs / 1000);
    this.uploadCanvas.el.classList.toggle("on", uploadActive);
    this.viewsEl.classList.toggle("hidden-by-upload", uploadActive);

    tickMiniBots(dt);
    // A ticker scroll that loses its frames freezes mid-way, rows overlapping.
    const viewAnimating = this.views.get(State.view)?.tick?.(nowMs) === true;
    const stripShown = State.mode === "compact" && State.musicStrip() && State.pillKind() === null;
    if (stripShown) this.strip.tick(nowMs);
    if (UploadSeq.isActive) this.stepSequence();
    this.updateCountdown(nowMs);

    // Nothing is drawn while the island is hidden, so nothing may keep the loop
    // alive either. This used to read `... || this.engine.busy || State.mode !==
    // "hidden"`, and engine.busy is permanently true for any state with a
    // looping animation — breathing, ratelimit sweat, sleeping z's, the search
    // sweep — so a hidden island went on burning frames in exactly the states it
    // spends most of its life in. Geometry still has to finish retracting.
    const settling =
      this.width.animating || this.height.animating || this.radius.animating || this.dodge.animating;
    const busy = State.mode === "hidden"
      ? settling
      : settling ||
        !this.botCx.settled || !this.botCy.settled || !this.botSize.settled ||
        greetingActive || this.engine.busy || UploadSeq.isActive || viewAnimating;

    if (busy) {
      requestAnimationFrame(this.frame);
    } else if ((stripShown || State.mode === "expanded") && State.music?.status === "Playing") {
      // Only the Music pill's bars and its lyric line are moving (the minimised strip,
      // or the music card inside the open menu): that does not need 60 frames a second,
      // and without this the loop stopped and the open menu froze while the mouse rested.
      const live = State.settings.musicVisualizer === "realtime";
      window.setTimeout(() => requestAnimationFrame(this.frame), live ? STRIP_FRAME_LIVE_MS : STRIP_FRAME_MS);
    } else {
      this.running = false;
      Sound.idle();
    }
  };

  private updateBotTargets() {
    const p = botPosition(State.mode, State.view, this.height.value, State.uploadProgress);
    this.botCx.target = p.cx;
    this.botCy.target = p.cy;
    this.botSize.target = p.diameter / 0.6;

    const greetingActive = State.mode === "expanded" && State.view === "greeting";
    // The drop canvas draws its own Mochi; two of them would overlap. Out on the
    // desktop, he isn't here at all.
    const away = State.mochiOnDesktop;
    const visible = p.opacity > 0 && !greetingActive && !this.uploadActive && !away;
    this.botCanvas.style.opacity = visible ? "1" : "0";

    if (State.mode === "expanded" && State.view !== "uploading" && !greetingActive && !this.uploadActive && !away) {
      const d = p.diameter;
      // In the Music view Mochi glows in the cover's colour.
      const color =
        State.view === "music" && State.music ? State.music.accent : botGlowColor(State.effectiveState);
      this.botGlow.style.display = "block";
      this.botGlow.style.width = `${d * 2.2}px`;
      this.botGlow.style.height = `${d * 2.2}px`;
      this.botGlow.style.left = `${this.botCx.value - d * 1.1}px`;
      this.botGlow.style.top = `${this.botCy.value - d * 1.1}px`;
      this.botGlow.style.background = `radial-gradient(circle, ${color} 0%, transparent 62%)`;
      this.botGlow.style.opacity = String(botGlowOpacity(State.effectiveState));
    } else {
      this.botGlow.style.display = "none";
    }
  }

  private drawBot(dt: number) {
    const size = this.botSize.value;
    const w = Math.max(1, Math.round(size));
    const hCss = w + BOT_OVERHANG;
    const wCss = w + BOT_SIDE * 2;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (this.canvasPx !== w) {
      this.canvasPx = w;
      this.botCanvas.width = Math.round(wCss * dpr);
      this.botCanvas.height = Math.round(hCss * dpr);
      this.botCanvas.style.width = `${wCss}px`;
      this.botCanvas.style.height = `${hCss}px`;
    }
    this.botCanvas.style.left = `${this.botCx.value - wCss / 2}px`;
    this.botCanvas.style.top = `${this.botCy.value - BOT_OVERHANG / 2 - hCss / 2}px`;

    // Software canvas: with an accelerated one, WebKitGTK can leave the frame of a previous
    // (bigger) size on screen as a frozen Mochi over the live one.
    const ctx = this.botCanvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return;

    const focus = State.focusTask;
    // Mochi takes the colour of the pill in focus. The Music pill's colour is the
    // cover's: it also tints him in its full view, and on the minimised island
    // while a track plays and he has nothing else to say (an alert keeps its own).
    let body = focus?.isIntegration ? hexToRGB(focus.color) : null;
    if (State.music && State.musicHome()) {
      const quiet = State.effectiveState === "idle" || State.effectiveState === "sleeping";
      if (State.mode === "expanded" && State.view === "music") body = hexToRGB(State.music.accent);
      else if (State.mode === "compact" && State.musicStrip() && quiet) body = hexToRGB(State.music.accent);
    }
    // In the chat he wears the colour of who he is talking to: each CLI's own
    // Mochi for a session (or the picked backend for a new one), Jinx's green,
    // and plain white for Mochi's own API chat.
    if (State.mode === "expanded" && State.view === "prompt") {
      const agent = State.chatTarget === "agent" ? selectedAgent() : undefined;
      const backend = agent ? (agent.kind === "opencode" ? "opencode" : "claude")
        : State.chatTarget === "new" ? State.chatBackend : null;
      const who = State.chatTarget === "jinx" ? JINX_ID : State.chatTarget === "mochi" ? null : "integration_claude";
      const proto = who ? pillDefinition(who) : null;
      body = backend ? hexToRGB(BACKEND_MOCHI[backend].color) : proto ? hexToRGB(proto.color) : null;
    }
    // A recording, a reminder, news or the Pomodoro tint him too (a recording in any view).
    const kind = State.pillKind();
    if (kind && (State.mode === "compact" || kind === "dictation") && State.effectiveState !== "working") {
      const tint = pillTint(kind);
      if (tint) body = hexToRGB(tint);
    }
    // Crossfade, not a jump: a new cover's colour eases in over a fraction of
    // a second, the way the mobile island crossfades between tracks.
    if (!body) {
      this.mochiTint = null;
    } else if (!this.mochiTint) {
      this.mochiTint = [body[0], body[1], body[2]];
    } else {
      const k = Math.min(1, dt * 5);
      const c = this.mochiTint;
      this.mochiTint = [c[0] + (body[0] - c[0]) * k, c[1] + (body[1] - c[1]) * k, c[2] + (body[2] - c[2]) * k];
    }
    // While a plan card is open Mochi wears the plan's colour, like its pill.
    this.engine.bodyColor = planCardOpen() ? hexToRGB(openPlanColor()) : this.mochiTint;
    this.engine.particleOverhang = BOT_OVERHANG;
    this.engine.lookX = this.lookX();
    this.engine.lookY = this.lookY();
    if (this.engine.morph > 0.3) {
      this.engine.slotHTarget = State.fileDragOver ? 0.2 : 0;
    } else {
      this.engine.slotHTarget = 0;
      if (this.engine.morph < 0.05) {
        this.engine.slotH = 0;
        this.engine.slotHVel = 0;
      }
    }
    const pomo = pomodoroPill();
    const calm = this.engine.state === "idle" || this.engine.state === "working" || this.engine.state === "thinking" || this.engine.state === "searching";
    // As on the Mac: with another pill in focus in the open island he is that pill, not himself.
    // The main pill is the focus by default, so he keeps his outfit there; the wardrobe always shows it.
    // In the wardrobe the hovered outfit swaps in at once, without the drop-in.
    const inWardrobe = State.mode === "expanded" && State.view === "wardrobe";
    const showOutfit = State.mode !== "expanded" || !focus?.isIntegration || focus.id === State.mainPillId || inWardrobe;
    const outfit = State.wardrobePreview ?? pickOutfit(State.settings.mochiOutfit, {
      sleeping: State.effectiveState === "sleeping",
      musicPlaying: State.musicPlaying,
      focusing: pomo.phase === "focus" && pomo.running,
      eyesBusy: !calm || this.engine.eyeOverride != null || this.engine.permanentEmote != null,
      date: new Date(),
    });
    this.engine.setOutfit(showOutfit ? outfit : null, !inWardrobe);
    // Dances while music plays: always in the compact island, expanded only on
    // the music pill's card (BotCanvasView, macOS). Asked every frame.
    this.engine.setDancing(islandDances({
      music: State.musicPlaying,
      state: State.effectiveState,
      mode: State.mode,
      view: State.view,
      focusId: State.focusTask?.id,
    }));

    this.engine.update(dt);
    ctx.setTransform(dpr, 0, 0, dpr, BOT_SIDE * dpr, 0);
    ctx.clearRect(-BOT_SIDE, 0, wCss, hCss);
    ctx.save();
    this.engine.applyDance(ctx, w, hCss);
    this.engine.draw(ctx, w, hCss);
    ctx.restore();
  }

  /** BotCanvasView.lookX / lookY — tanh of the distance to the bot. */
  private lookX(): number {
    const rect = this.islandRect();
    const botScreenX = rect.x + this.botCx.value;
    return Math.tanh((State.mouse.x - botScreenX) / 260);
  }

  private lookY(): number {
    return -Math.tanh((State.mouse.y - this.botCy.value) / 200);
  }

  private updateCountdown(nowMs: number) {
    // The state machine's own deadline, so the bar follows an auto-close delay
    // edited while the countdown runs.
    const dueAt = this.fsm.homeCollapseDueAt;
    if (State.mode !== "expanded" || State.isPinned || dueAt == null) {
      this.countdown.style.width = "0px";
      return;
    }
    const autoClose = this.fsm.homeToPetitDelay;
    const windowS = Math.min(10, autoClose * 0.6);
    const remaining = (dueAt - nowMs) / 1000;
    this.countdown.style.width =
      remaining < windowS ? `${Math.max(0, clamp(remaining / windowS, 0, 1) * 160)}px` : "0px";
  }

  // ── DOM sync ────────────────────────────────────────────────────────────────

  private syncDom() {
    // a white halo while it sits over the bare desktop, so it stands out from black wallpapers
    this.islandEl.classList.toggle("on-desktop", State.desktopPlayerShown);
    const expanded = State.mode === "expanded";
    const greetingActive = expanded && State.view === "greeting";

    const live = expanded && !greetingActive;
    this.contentEl.style.opacity = live ? "1" : "0";
    // Looping CSS animations (the Music title's marquee) must not run while the
    // island is shut: nothing is visible, and the hidden island costs nothing.
    this.contentEl.classList.toggle("idle", !expanded);
    // While the drop sequence owns the body its buttons are painted on the canvas
    // underneath, so only the header may keep taking clicks up here.
    this.contentEl.style.pointerEvents = live && !this.uploadActive ? "auto" : "none";
    this.header.el.style.pointerEvents = live ? "auto" : "none";
    this.greetingCanvas.style.display = greetingActive ? "block" : "none";

    // Leaving the greeting, however it ends, lets its sound fade out.
    if (this.greetingShown && !greetingActive) this.greeting.leave();
    this.greetingShown = greetingActive;
    // A wardrobe try-on never outlives the wardrobe.
    if (State.wardrobePreview && !(expanded && State.view === "wardrobe")) State.wardrobePreview = null;

    this.header.sync();
    for (const [name, view] of this.views) {
      const on = name === State.view;
      view.el.classList.toggle("on", on);
      if (on) view.sync();
    }

    // The chat is the only view with a text field, so it is the only time the
    // island is allowed to take keyboard focus.
    // The chat, and a Hub tool with a text field (Notes), are the only times it is.
    if (State.view !== "tool" || State.mode !== "expanded") State.hubEngaged = false;
    const wantsKeys =
      State.view === "prompt" || State.view === "player" || (State.view === "tool" && (hubTyping() || State.hubEngaged));
    if (this.lastSyncedView !== State.view || this.lastWantsKeys !== wantsKeys) {
      const hadKeys = this.lastWantsKeys;
      this.lastSyncedView = State.view;
      this.lastWantsKeys = wantsKeys;
      if (wantsKeys) {
        void Bridge.focusWindow(true);
        const view = State.view;
        window.setTimeout(() => this.views.get(view)?.focus?.(), 120);
      } else if (hadKeys) {
        void Bridge.focusWindow(false);
      }
    }
    // A Hub tool reads its source only while its panel is on screen.
    syncHubRuntime();

    // cava (the real-time bars) runs only while they can be seen and music plays.
    const musicOnScreen = barsWantedFor(State.view, State.mode);
    setBarsWanted(
      State.settings.musicVisualizer === "realtime" &&
        State.music?.status === "Playing" &&
        !State.paused &&
        musicOnScreen,
    );

    // The Music pill on the minimised island
    const showPill = State.mode === "compact" && State.pillKind() !== null;
    const showStrip = State.mode === "compact" && State.musicStrip() && !showPill;
    this.strip.el.style.opacity = showStrip ? "1" : "0";
    this.strip.el.style.pointerEvents = showStrip ? "auto" : "none";
    if (State.musicStrip()) this.strip.sync();
    this.pill.sync();
    this.pill.el.style.opacity = showPill ? "1" : "0";
    this.pill.el.style.pointerEvents = showPill ? "auto" : "none";
    // Server activity riding on the Music strip.
    const running = pillActivities(State.activities);
    const chip = showStrip && running.length > 0;
    if (chip) {
      const s = summarize(State.activities);
      this.actChip.textContent = `⬇ ${s.count}${s.progress != null ? ` · ${Math.round(s.progress * 100)} %` : ""}`;
      this.actChip.title = s.label;
    }
    this.actChip.style.opacity = chip ? "1" : "0";
    this.actChip.style.pointerEvents = chip ? "auto" : "none";
    this.syncSys();

    // Compact mini grid
    const showGrid = State.mode === "compact";
    this.miniGrid.style.opacity = showGrid ? "1" : "0";
    if (showGrid) {
      // The pill on show is not repeated as a mini Mochi next to it.
      const others = State.otherTasks.filter((t) => !(showStrip && t.id === "integration_music")).slice(0, 4);
      const key = others.map((t) => t.id).join("|");
      if (this.miniGrid.dataset.key !== key) {
        this.miniGrid.dataset.key = key;
        this.miniGrid.replaceChildren();
        for (const t of others) {
          this.miniGrid.append(createMiniBot(t, 13, t.id === JINX_ID ? () => State.musicHome() && State.musicPlaying : undefined));
        }
        pruneMiniBots();
      }
    }

    syncMiniBotStates(State.tasks);
    this.engine.setState(State.effectiveState);
  }

  /**
   * The quiet details. A hairline along the lower edge: red and breathing while Handy records,
   * green and breathing while the battery charges (its length is the level), amber under 20 %
   * and red under 10 % when running on the battery; nothing otherwise. And a small mark when
   * there is no internet.
   */
  private syncSys() {
    const s = State.sys;
    const on = State.mode !== "hidden";
    let cls = "";
    let pct = 100;
    if (State.dictation === "listening") cls = "dict";
    else if (s.battery != null && s.charging) [cls, pct] = ["chg", s.battery];
    else if (s.battery != null && !s.plugged && s.battery <= 10) [cls, pct] = ["crit", s.battery];
    else if (s.battery != null && !s.plugged && s.battery <= 20) [cls, pct] = ["low", s.battery];
    this.hair.className = on ? cls : "";
    this.hairFill.style.width = `${Math.max(4, pct)}%`;
    this.netDot.style.opacity = on && !s.online ? "0.85" : "0";
    const mic = on && State.micOn();
    this.micDot.style.opacity = mic ? "1" : "0";
    this.micDot.style.pointerEvents = mic ? "auto" : "none";
    this.micDot.title = mic ? `Microphone in use: ${State.micApps.join(", ")}` : "";
  }

  /** Applies settings coming from Rust at boot. */
  applySettings() {
    Sound.setEnabled(State.settings.soundEnabled);
    Sound.setVolume(State.settings.soundVolume);
    Sound.setFinish(State.settings.finishSound, State.settings.finishSoundFile);
    this.fsm.homeToPetitDelay = State.settings.autoCloseInterval;
    this.fsm.openOnHover = false; // see the constructor: this fork's delayed hover is the one used
    State.notify();
  }

  get panelSize() {
    return { w: PANEL_W, h: PANEL_H };
  }

  get chatHeight() {
    return chatPromptHeight(State.chatHistory.length);
  }
}
