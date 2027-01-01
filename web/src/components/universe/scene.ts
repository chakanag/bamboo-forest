/**
 * PixiJS로 그리는 별 우주
 *
 * React와 떨어진 순수 클래스입니다. React 쪽은 sync(stars, cosmos)로 별 목록과 우주 지도만
 * 넘기고, 별이나 은하를 누르거나 위에 올렸을 때 콜백을 받습니다.
 *
 * 단계: 우주(전체) → 은하(이어진 행성계 묶음) → 행성계(이야기가 도는 별).
 * 카메라는 zoomTo로 별·은하에 다가가고, 마우스 휠로도 확대·축소합니다.
 */

import { Application, Container, Graphics, Sprite, Text, Texture, Circle } from "pixi.js";

import { NO_INSETS, aimAt, type Insets } from "@/lib/camera";
import {
  EMPTY_COSMOS,
  galaxyBounds,
  galaxyLabel,
  isSystem,
  layoutPositions,
  planetCount,
  planetOrbits,
  type Orbit,
  type Point,
} from "@/lib/cosmos";

import {
  FADE_MS,
  FALL_MS,
  FALL_STAGGER_MS,
  MAX_FALLING,
  fallAngle,
  fallFrame,
  farewellOf,
  type Farewell,
} from "@/lib/farewell";
import {
  constellationEdges,
  hashString,
  remainingSeconds,
  seededRandom,
  starAlpha,
  starRadius,
  worldScale,
} from "@/lib/stars";
import type { Cosmos, LiveStar } from "@/lib/types";

/** 별이 많아지면 우주가 화면보다 넓어져 끌어서 둘러볼 수 있습니다(worldScale). */
const DUST_PER_SCREEN = 120; // 화면 하나 넓이당 배경 먼지 수
const MIN_HIT_RADIUS = 16; // 손가락으로도 누르기 쉽게

const COLOR_ACTIVE = 0xd6e6ff;
const COLOR_BRIGHT = 0xfff4d6;
const COLOR_PERMANENT = 0xffd27a;
const COLOR_BLINDED = 0x6f7685;
const COLOR_PLANET = 0xb8d0ff;
const COLOR_LINK = 0x9fc3ff;
const COLOR_NEBULA = 0x8a6cff;

const MIN_ZOOM = 1;
const MAX_ZOOM = 3.2;
export const SYSTEM_ZOOM = 2.4;

export interface SceneCallbacks {
  onSelect(id: string): void;
  onSelectGalaxy?(id: string): void;
  onHover(id: string | null, screen?: { x: number; y: number }): void;
}

interface StarNode {
  star: LiveStar;
  root: Container;
  orbitRing: Graphics;
  glow: Sprite;
  core: Sprite;
  planets: Sprite[];
  orbits: Orbit[];
  phase: number;
  born: number; // 나타나기 시작한 시각 (애니메이션용)
  leaving: Leaving | null; // 목록에서 빠져 떠나는 중
  target: Point; // 가야 할 자리 (0~1)
  pos: Point; // 지금 그려진 자리 (0~1), 은하로 모일 때 천천히 움직입니다
}

interface Leaving {
  kind: Farewell;
  start: number; // 떠나기 시작하는 시각. 여럿이 함께 떨어지면 조금씩 늦습니다.
  fromAlpha: number;
  angle: number;
  tail: Sprite | null;
}

interface GalaxyNode {
  id: string;
  root: Container;
  nebula: Sprite;
  label: Text;
}

interface Camera {
  zoom: number;
  /** 화면 가운데에 올 월드 좌표 (확대 전 픽셀) */
  cx: number;
  cy: number;
  slack: Insets;
}

function makeGlowTexture(): Texture {
  const size = 64;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const g = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  g.addColorStop(0, "rgba(255,255,255,1)");
  g.addColorStop(0.2, "rgba(255,255,255,0.8)");
  g.addColorStop(0.5, "rgba(255,255,255,0.18)");
  g.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, size, size);
  return Texture.from(canvas);
}

/** 별똥별 꼬리: 오른쪽 끝(머리)이 밝고 왼쪽으로 가며 가늘어지고 흐려집니다. */
function makeTailTexture(): Texture {
  const w = 256;
  const h = 32;
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d")!;
  for (let x = 0; x < w; x++) {
    const k = x / (w - 1);
    const half = Math.max(0.6, (h / 2) * k ** 0.8);
    const g = ctx.createLinearGradient(0, h / 2 - half, 0, h / 2 + half);
    g.addColorStop(0, "rgba(255,255,255,0)");
    g.addColorStop(0.5, `rgba(255,255,255,${k ** 1.8})`);
    g.addColorStop(1, "rgba(255,255,255,0)");
    ctx.fillStyle = g;
    ctx.fillRect(x, h / 2 - half, 1, half * 2);
  }
  return Texture.from(canvas);
}

export class UniverseScene {
  private app: Application;
  private callbacks: SceneCallbacks;
  private reducedMotion: boolean;
  private glowTexture!: Texture;
  private tailTexture!: Texture;
  private dust = new Graphics();
  private world = new Container();
  private lines = new Graphics();
  private galaxyLayer = new Container();
  private systemLines = new Graphics();
  private starLayer = new Container();
  private selection = new Graphics();
  private nodes = new Map<string, StarNode>();
  private galaxies = new Map<string, GalaxyNode>();
  private cosmos: Cosmos = EMPTY_COSMOS;
  private positions = new Map<string, Point>();
  private zoom = 1;
  private camera: Camera | null = null;
  /** 다가가 있는 별이나 은하. 사람이 직접 끌거나 확대하면 놓아줍니다. */
  private followed: string | null = null;
  /** 제목줄·패널이 가린 자리 */
  private insets: Insets = NO_INSETS;
  /** 가려진 별을 꺼내려고 우주 가장자리를 넘어 움직여도 되는 거리. 물러날수록 줄어 전체 보기에서는 0입니다. */
  private slack: Insets = NO_INSETS;
  /** 이 별이 다 떨어지면 우주 전체로 물러납니다. */
  private zoomOutAfter: string | null = null;
  private onWheel = (e: WheelEvent) => this.handleWheel(e);
  private selectedId: string | null = null;
  private firstSync = true;
  private drag: { x: number; y: number; wx: number; wy: number; moved: boolean } | null = null;
  private suppressTap = false;
  private destroyed = false;
  private scale = 1;

  private constructor(app: Application, callbacks: SceneCallbacks, reducedMotion: boolean) {
    this.app = app;
    this.callbacks = callbacks;
    this.reducedMotion = reducedMotion;
  }

  static async create(host: HTMLElement, callbacks: SceneCallbacks): Promise<UniverseScene> {
    const app = new Application();
    await app.init({
      resizeTo: host,
      backgroundAlpha: 0,
      antialias: true,
      autoDensity: true,
      resolution: Math.min(window.devicePixelRatio || 1, 2),
    });
    host.appendChild(app.canvas);
    app.canvas.setAttribute("aria-hidden", "true");
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    const scene = new UniverseScene(app, callbacks, reduced);
    scene.setup();
    return scene;
  }

  private get worldW() {
    return this.app.screen.width * this.scale;
  }

  private get worldH() {
    return this.app.screen.height * this.scale;
  }

  private setup() {
    this.glowTexture = makeGlowTexture();
    this.tailTexture = makeTailTexture();
    const stage = this.app.stage;
    stage.addChild(this.dust, this.world);
    this.world.addChild(this.galaxyLayer, this.lines, this.systemLines, this.starLayer, this.selection);
    this.app.canvas.addEventListener("wheel", this.onWheel, { passive: false });

    stage.eventMode = "static";
    stage.hitArea = this.app.screen;
    stage.on("pointerdown", (e) => {
      this.camera = null; // 끌기 시작하면 카메라 이동을 멈춥니다.
      this.drag = { x: e.global.x, y: e.global.y, wx: this.world.x, wy: this.world.y, moved: false };
    });
    stage.on("globalpointermove", (e) => {
      if (!this.drag) return;
      const dx = e.global.x - this.drag.x;
      const dy = e.global.y - this.drag.y;
      if (!this.drag.moved && dx * dx + dy * dy < 25) return;
      this.drag.moved = true;
      this.followed = null;
      this.setWorldPosition(this.drag.wx + dx, this.drag.wy + dy);
    });
    const endDrag = () => {
      this.suppressTap = !!this.drag?.moved;
      this.drag = null;
    };
    stage.on("pointerup", endDrag);
    stage.on("pointerupoutside", endDrag);

    this.app.renderer.on("resize", () => this.layout());
    this.app.ticker.add(() => this.tick());
    this.layout(true);
  }

  private setWorldPosition(x: number, y: number) {
    const sw = this.app.screen.width;
    const sh = this.app.screen.height;
    const k = Math.min(1, Math.max(0, (this.zoom - 1) / (SYSTEM_ZOOM - 1)));
    const { top, right, bottom, left } = this.slack;
    this.world.x = Math.min(left * k, Math.max(sw - this.worldW * this.zoom - right * k, x));
    this.world.y = Math.min(top * k, Math.max(sh - this.worldH * this.zoom - bottom * k, y));
    // 먼지는 절반 속도로 움직여 깊이감을 줍니다.
    this.dust.x = this.world.x * 0.5;
    this.dust.y = this.world.y * 0.5;
  }

  /** 화면 크기가 바뀌면 먼지와 별 자리를 다시 잡습니다. */
  private layout(center = false) {
    const w = this.worldW;
    const h = this.worldH;
    this.dust.clear();
    const rand = seededRandom(42);
    const dustCount = Math.round(DUST_PER_SCREEN * this.scale * this.scale);
    for (let i = 0; i < dustCount; i++) {
      this.dust
        .circle(rand() * w, rand() * h, rand() < 0.9 ? 0.6 : 1.1)
        .fill({ color: 0xffffff, alpha: 0.15 + rand() * 0.35 });
    }
    for (const node of this.nodes.values()) this.placeNode(node);
    this.drawConstellations();
    this.drawSystemLinks();
    this.placeGalaxies();
    if (center) {
      this.setWorldPosition((this.app.screen.width - w) / 2, (this.app.screen.height - h) / 2);
    } else {
      this.setWorldPosition(this.world.x, this.world.y);
    }
    if (this.followed) this.approach(this.followed);
  }

  /** 제목줄·패널이 가린 자리가 바뀌면, 들여다보던 별을 보이는 곳으로 다시 옮깁니다. */
  setInsets(insets: Insets) {
    const same = (Object.keys(insets) as (keyof Insets)[]).every(
      (side) => Math.abs(insets[side] - this.insets[side]) < 1,
    );
    if (same) return;
    this.insets = insets;
    if (this.followed) this.approach(this.followed);
  }

  private placeNode(node: StarNode) {
    node.root.position.set(node.pos.x * this.worldW, node.pos.y * this.worldH);
  }

  private targetOf(star: LiveStar): Point {
    return this.positions.get(star.id) ?? { x: 0.5, y: 0.5 };
  }

  private styleNode(node: StarNode) {
    const s = node.star;
    const r = starRadius(s);
    let color = COLOR_ACTIVE;
    if (s.status === "permanent") color = COLOR_PERMANENT;
    else if (s.status === "blinded") color = COLOR_BLINDED;
    else if (s.brightness >= 0.5) color = COLOR_BRIGHT;
    node.glow.tint = color;
    node.core.tint = color;
    node.glow.scale.set((r * 5) / 32);
    node.core.scale.set((r * 1.3) / 32);
    node.root.hitArea = new Circle(0, 0, Math.max(MIN_HIT_RADIUS, r * 3));
    this.stylePlanets(node);
  }

  /** 이야기 수만큼 행성을 두고, 행성계면 궤도를 그립니다. */
  private stylePlanets(node: StarNode) {
    const s = node.star;
    const count = s.status === "blinded" ? 0 : planetCount(s);
    if (node.orbits.length !== Math.min(count, 8)) {
      for (const p of node.planets) p.destroy();
      node.planets = [];
      node.orbits = planetOrbits(s.id, count);
      for (const orbit of node.orbits) {
        const planet = new Sprite(this.glowTexture);
        planet.anchor.set(0.5);
        planet.tint = COLOR_PLANET;
        planet.scale.set((orbit.size * 2.2) / 32);
        node.root.addChild(planet);
        node.planets.push(planet);
      }
    }
    const r = starRadius(s);
    node.orbitRing.clear();
    if (isSystem(s, this.cosmos.system_min_planets)) {
      for (const orbit of node.orbits) {
        node.orbitRing.ellipse(0, 0, orbit.radius * r, orbit.radius * r * 0.6);
      }
      node.orbitRing.stroke({ color: COLOR_PLANET, alpha: 0.16, width: 0.6 });
    }
  }

  private createNode(star: LiveStar): StarNode {
    const root = new Container();
    const orbitRing = new Graphics();
    const glow = new Sprite(this.glowTexture);
    const core = new Sprite(this.glowTexture);
    glow.anchor.set(0.5);
    core.anchor.set(0.5);
    root.addChild(orbitRing, glow, core);
    const target = this.targetOf(star);
    root.eventMode = "static";
    root.cursor = "pointer";
    const node: StarNode = {
      star,
      root,
      orbitRing,
      glow,
      core,
      planets: [],
      orbits: [],
      target,
      pos: { ...target },
      phase: (hashString(star.id) % 1000) / 159,
      born: this.firstSync ? 0 : performance.now(),
      leaving: null,
    };
    root.on("pointertap", () => {
      if (this.suppressTap) return;
      this.callbacks.onSelect(node.star.id);
    });
    root.on("pointerover", () => {
      const g = root.getGlobalPosition();
      this.callbacks.onHover(node.star.id, { x: g.x, y: g.y });
    });
    root.on("pointerout", () => this.callbacks.onHover(null));
    this.styleNode(node);
    this.placeNode(node);
    this.starLayer.addChild(root);
    return node;
  }

  /**
   * 새 별 목록과 우주 지도로 맞춥니다: 새 별은 태어나고, 빠진 별은 떠납니다.
   * 수명이 다한 별은 별똥별처럼 떨어지고, 지워지거나 가려진 별은 조용히 흐려집니다.
   * 은하에 들어간 행성계는 은하 자리로 천천히 옮겨 갑니다.
   */
  sync(stars: LiveStar[], cosmos: Cosmos = this.cosmos) {
    if (this.destroyed) return;
    this.cosmos = cosmos;
    this.positions = layoutPositions(stars, cosmos);
    const seen = new Set<string>();
    for (const star of stars) {
      seen.add(star.id);
      const node = this.nodes.get(star.id);
      if (node) {
        const statusChanged = node.star.status !== star.status;
        node.star = star;
        this.cancelLeaving(node); // 떨어지던 별도 살아 있다고 오면 제자리로 돌아옵니다.
        node.target = this.targetOf(star);
        if (statusChanged || this.firstSync || this.reducedMotion) {
          node.pos = { ...node.target };
          this.placeNode(node);
        }
        this.styleNode(node);
      } else {
        this.nodes.set(star.id, this.createNode(star));
      }
    }
    this.sendOff([...this.nodes.values()].filter((n) => !seen.has(n.star.id) && !n.leaving));
    const nextScale = worldScale(stars.length);
    if (nextScale !== this.scale) {
      // 넓이가 바뀌면 지금 보던 가운데를 유지한 채 다시 배치합니다.
      const cx = (this.app.screen.width / 2 - this.world.x) / this.worldW;
      const cy = (this.app.screen.height / 2 - this.world.y) / this.worldH;
      this.scale = nextScale;
      this.layout();
      this.setWorldPosition(
        this.app.screen.width / 2 - cx * this.worldW,
        this.app.screen.height / 2 - cy * this.worldH,
      );
    }
    this.firstSync = false;
    this.drawConstellations();
    this.syncGalaxies(stars);
    this.drawSystemLinks();
  }

  /** 목록에서 빠진 별들을 떠나보냅니다. */
  private sendOff(leaving: StarNode[]) {
    const now = performance.now();
    const wall = Date.now();
    let falling = [...this.nodes.values()].filter((n) => n.leaving?.kind === "fall").length;
    let order = 0;
    for (const node of leaving) {
      let kind = farewellOf(node.star, wall, this.reducedMotion);
      if (kind === "fall" && falling >= MAX_FALLING) kind = "fade";
      let start = now;
      let tail: Sprite | null = null;
      const angle = fallAngle(node.star.id, node.pos.x);
      if (kind === "fall") {
        falling += 1;
        start += order * FALL_STAGGER_MS;
        order += 1;
        tail = new Sprite(this.tailTexture);
        tail.anchor.set(1, 0.5);
        tail.rotation = angle;
        tail.tint = node.core.tint;
        tail.visible = false;
        node.root.addChildAt(tail, 0);
        this.starLayer.addChild(node.root); // 다른 별 위로 지나가게 합니다.
      }
      node.leaving = { kind, start, fromAlpha: node.root.alpha, angle, tail };
      node.root.eventMode = "none";
      node.root.cursor = "default";
    }
  }

  private cancelLeaving(node: StarNode) {
    if (!node.leaving) return;
    node.leaving.tail?.destroy();
    node.leaving = null;
    node.root.eventMode = "static";
    node.root.cursor = "pointer";
    node.orbitRing.alpha = 1;
    for (const planet of node.planets) planet.alpha = 1;
    this.placeNode(node);
  }

  /** 행성들을 궤도 위에 놓습니다. spread를 줄이면 별 쪽으로 모입니다. */
  private placePlanets(node: StarNode, t: number, spread = 1) {
    const r = starRadius(node.star) * spread;
    node.orbits.forEach((orbit, i) => {
      const a = orbit.phase + (this.reducedMotion ? 0 : t * orbit.speed);
      node.planets[i].position.set(
        Math.cos(a) * orbit.radius * r,
        Math.sin(a) * orbit.radius * r * 0.6,
      );
    });
  }

  /** 떠나는 별을 한 장면 그립니다. 다 떠났으면 true를 돌려줍니다. */
  private drawLeaving(node: StarNode, leaving: Leaving, now: number): boolean {
    const { root } = node;
    if (leaving.kind === "fade") {
      const k = Math.min(1, (now - leaving.start) / FADE_MS);
      root.alpha = leaving.fromAlpha * (1 - k);
      if (!this.reducedMotion) root.scale.set(1 + k * 0.6);
      return k >= 1;
    }
    const k = (now - leaving.start) / FALL_MS;
    if (k >= 1) return true;
    const frame = fallFrame(k, leaving.fromAlpha);
    // 확대해서 보고 있어도 화면에서 떨어지는 거리는 같습니다.
    const reach = (Math.min(this.app.screen.width, this.app.screen.height) * 0.55) / this.zoom;
    const x = node.pos.x * this.worldW + Math.cos(leaving.angle) * frame.travel * reach;
    const y = node.pos.y * this.worldH + Math.sin(leaving.angle) * frame.travel * reach;
    root.position.set(x, y);
    root.scale.set(frame.size);
    root.alpha = frame.alpha;
    // 이야기(행성)는 별에게 모여 함께 떠납니다.
    node.orbitRing.alpha = frame.orbit;
    this.placePlanets(node, now / 1000, frame.orbit);
    for (const planet of node.planets) planet.alpha = frame.orbit;
    if (leaving.tail) {
      leaving.tail.visible = frame.tail > 0;
      leaving.tail.width = Math.max(1, (frame.tail * reach) / frame.size);
      leaving.tail.height = starRadius(node.star) * 2.4;
    }
    return false;
  }

  select(id: string | null) {
    this.selectedId = id;
  }

  /** 은하마다 성운 빛과 이름표를 둡니다. */
  private syncGalaxies(stars: LiveStar[]) {
    const seen = new Set<string>();
    for (const galaxy of this.cosmos.galaxies) {
      seen.add(galaxy.id);
      let node = this.galaxies.get(galaxy.id);
      if (!node) {
        const root = new Container();
        const nebula = new Sprite(this.glowTexture);
        nebula.anchor.set(0.5);
        nebula.tint = COLOR_NEBULA;
        nebula.alpha = 0.22;
        const label = new Text({
          text: "",
          style: { fill: 0xcfc3ff, fontSize: 12, fontFamily: "Pretendard, sans-serif" },
        });
        label.anchor.set(0.5, 0);
        label.alpha = 0.8;
        root.addChild(nebula, label);
        root.eventMode = "static";
        root.cursor = "pointer";
        const id = galaxy.id;
        root.on("pointertap", () => {
          if (this.suppressTap) return;
          this.callbacks.onSelectGalaxy?.(id);
        });
        node = { id, root, nebula, label };
        this.galaxies.set(id, node);
        this.galaxyLayer.addChild(root);
      }
      node.label.text = galaxyLabel(galaxy, stars);
    }
    for (const [id, node] of this.galaxies) {
      if (!seen.has(id)) {
        node.root.destroy({ children: true });
        this.galaxies.delete(id);
      }
    }
    this.placeGalaxies();
  }

  private placeGalaxies() {
    for (const galaxy of this.cosmos.galaxies) {
      const node = this.galaxies.get(galaxy.id);
      if (!node) continue;
      const { center, span } = galaxyBounds(galaxy, this.positions);
      const cx = center.x * this.worldW;
      const cy = center.y * this.worldH;
      const size = Math.max(140, span * Math.min(this.worldW, this.worldH) * 2.2);
      node.root.position.set(cx, cy);
      node.nebula.scale.set(size / 64, (size * 0.7) / 64);
      node.label.position.set(0, size * 0.32);
      node.root.hitArea = new Circle(0, 0, size * 0.3);
    }
  }

  /** 서로 허락해 이어진 행성계 사이의 선 */
  private drawSystemLinks() {
    this.systemLines.clear();
    let drawn = false;
    for (const link of this.cosmos.links) {
      const a = this.nodes.get(link.a);
      const b = this.nodes.get(link.b);
      if (!a || !b || a.leaving || b.leaving) continue;
      this.systemLines.moveTo(a.root.x, a.root.y).lineTo(b.root.x, b.root.y);
      drawn = true;
    }
    if (drawn) this.systemLines.stroke({ color: COLOR_LINK, alpha: 0.45, width: 1.2 });
  }

  /**
   * 카메라를 옮깁니다.
   * - 별 ID: 그 별(행성계)에 다가갑니다.
   * - "galaxy:" + 은하 ID: 은하 하나가 화면에 다 들어오게 다가갑니다.
   * - null: 우주 전체로 물러납니다.
   */
  zoomTo(target: string | null) {
    this.followed = target;
    // 들여다보던 별이 떨어지는 중이면, 다 떨어진 다음에 물러납니다.
    const watched = this.selectedId ? this.nodes.get(this.selectedId) : null;
    this.zoomOutAfter = target === null && watched?.leaving?.kind === "fall" ? watched.star.id : null;
    if (this.zoomOutAfter) return;
    if (target !== null) {
      this.approach(target);
      return;
    }
    const sw = this.app.screen.width;
    const sh = this.app.screen.height;
    this.camera = {
      zoom: 1,
      cx: (sw / 2 - this.world.x) / this.zoom,
      cy: (sh / 2 - this.world.y) / this.zoom,
      slack: this.slack,
    };
    if (this.reducedMotion) this.applyCamera(1);
  }

  /** 별이나 은하에 다가갑니다. 제목줄·패널에 가려지지 않는 자리에 둡니다. */
  private approach(target: string) {
    const screen = { w: this.app.screen.width, h: this.app.screen.height };
    const world = { w: this.worldW, h: this.worldH };
    let zoom = SYSTEM_ZOOM;
    let point: Point;
    if (target.startsWith("galaxy:")) {
      const galaxy = this.cosmos.galaxies.find((g) => g.id === target.slice(7));
      if (!galaxy) return;
      const { center, span } = galaxyBounds(galaxy, this.positions);
      zoom = clampZoom(Math.min(screen.w, screen.h) / Math.max(1, span * Math.min(world.w, world.h) * 2.4));
      point = center;
    } else {
      const node = this.nodes.get(target);
      if (!node) return;
      point = node.target;
    }
    const aim = aimAt({ x: point.x * world.w, y: point.y * world.h }, zoom, screen, world, this.insets);
    // setWorldPosition이 배율에 맞춰 줄이는 만큼 미리 늘려 둡니다.
    const k = Math.min(1, (zoom - 1) / (SYSTEM_ZOOM - 1));
    const grow = (v: number) => (k > 0 ? v / k : 0);
    const { top, right, bottom, left } = aim.slack;
    this.camera = {
      zoom,
      cx: aim.cx,
      cy: aim.cy,
      slack: { top: grow(top), right: grow(right), bottom: grow(bottom), left: grow(left) },
    };
    if (this.reducedMotion) this.applyCamera(1);
  }

  private applyCamera(k: number) {
    const cam = this.camera;
    if (!cam) return;
    const sw = this.app.screen.width;
    const sh = this.app.screen.height;
    const nextZoom = this.zoom + (cam.zoom - this.zoom) * k;
    // 지금 가운데에 있는 월드 점을 목표 점으로 조금씩 옮깁니다.
    const curCx = (sw / 2 - this.world.x) / this.zoom;
    const curCy = (sh / 2 - this.world.y) / this.zoom;
    const cx = curCx + (cam.cx - curCx) * k;
    const cy = curCy + (cam.cy - curCy) * k;
    const lerp = (side: keyof Insets) => this.slack[side] + (cam.slack[side] - this.slack[side]) * k;
    this.slack = { top: lerp("top"), right: lerp("right"), bottom: lerp("bottom"), left: lerp("left") };
    this.zoom = nextZoom;
    this.world.scale.set(this.zoom);
    this.setWorldPosition(sw / 2 - cx * this.zoom, sh / 2 - cy * this.zoom);
    if (Math.abs(cam.zoom - this.zoom) < 0.003 && Math.hypot(cam.cx - cx, cam.cy - cy) < 0.5) {
      this.zoom = cam.zoom;
      this.world.scale.set(this.zoom);
      this.camera = null;
    }
  }

  /** 마우스 휠: 마우스가 가리키는 곳을 중심으로 확대·축소 */
  private handleWheel(e: WheelEvent) {
    e.preventDefault();
    this.camera = null;
    this.followed = null;
    const rect = this.app.canvas.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const py = e.clientY - rect.top;
    const wx = (px - this.world.x) / this.zoom;
    const wy = (py - this.world.y) / this.zoom;
    const next = clampZoom(this.zoom * Math.exp(-e.deltaY * 0.0015));
    if (next === this.zoom) return;
    this.zoom = next;
    this.world.scale.set(this.zoom);
    this.setWorldPosition(px - wx * this.zoom, py - wy * this.zoom);
  }

  /** 별 하나를 화면 가운데로 옮깁니다 (공유 링크로 들어왔을 때 등). */
  focus(id: string) {
    const node = this.nodes.get(id);
    if (!node) return;
    this.setWorldPosition(
      this.app.screen.width / 2 - node.root.x * this.zoom,
      this.app.screen.height / 2 - node.root.y * this.zoom,
    );
  }

  private drawConstellations() {
    const points = [...this.nodes.values()]
      .filter((n) => n.star.status === "permanent" && !n.leaving)
      .map((n) => ({ id: n.star.id, x: n.root.x, y: n.root.y }));
    const byId = new Map(points.map((p) => [p.id, p]));
    this.lines.clear();
    for (const [a, b] of constellationEdges(points)) {
      const pa = byId.get(a)!;
      const pb = byId.get(b)!;
      this.lines.moveTo(pa.x, pa.y).lineTo(pb.x, pb.y);
    }
    this.lines.stroke({ color: COLOR_PERMANENT, alpha: 0.22, width: 1 });
  }

  private tick() {
    const now = performance.now();
    const wall = Date.now();
    const t = now / 1000;
    if (this.camera) this.applyCamera(this.reducedMotion ? 1 : 0.12);
    let moved = false;
    for (const [id, node] of this.nodes) {
      // 은하로 모이거나 흩어질 때 자리를 천천히 옮깁니다.
      const dx = node.target.x - node.pos.x;
      const dy = node.target.y - node.pos.y;
      if (dx !== 0 || dy !== 0) {
        if (Math.abs(dx) < 0.0005 && Math.abs(dy) < 0.0005) node.pos = { ...node.target };
        else node.pos = { x: node.pos.x + dx * 0.06, y: node.pos.y + dy * 0.06 };
        this.placeNode(node);
        moved = true;
      }
      this.placePlanets(node, t);
      if (node.leaving) {
        if (this.drawLeaving(node, node.leaving, now)) {
          node.root.destroy({ children: true });
          this.nodes.delete(id);
          if (this.selectedId === id) this.selectedId = null;
          if (this.zoomOutAfter === id) this.zoomTo(null);
        }
        continue;
      }

      let alpha = starAlpha(node.star, wall);
      let scale = 1;

      if (node.born > 0) {
        const k = Math.min(1, (now - node.born) / 700);
        scale = 0.2 + 0.8 * (1 - (1 - k) ** 3);
        alpha *= k;
        if (k >= 1) node.born = 0;
      }

      if (!this.reducedMotion) {
        // 반짝임: 사라질 때가 가까운 별은 더 불안하게 깜빡입니다.
        const left = remainingSeconds(node.star, wall);
        const speed = left < 60 ? 6 : 1.4;
        const depth = left < 60 ? 0.35 : 0.12;
        alpha *= 1 - depth + depth * Math.sin(t * speed + node.phase);
      }

      node.root.alpha = alpha;
      node.root.scale.set(scale);
    }

    if (moved) {
      this.drawConstellations();
      this.drawSystemLinks();
      this.placeGalaxies();
    }

    this.selection.clear();
    const sel = this.selectedId ? this.nodes.get(this.selectedId) : null;
    if (sel && !sel.leaving) {
      const r = Math.max(10, starRadius(sel.star) * 3);
      const pulse = this.reducedMotion ? 0 : Math.sin(t * 3) * 2;
      this.selection
        .circle(sel.root.x, sel.root.y, r + pulse)
        .stroke({ color: 0xffffff, alpha: 0.6, width: 1.2 });
    }
  }

  destroy() {
    if (this.destroyed) return;
    this.destroyed = true;
    this.app.canvas.removeEventListener("wheel", this.onWheel);
    this.app.destroy({ removeView: true }, { children: true, texture: false });
    this.glowTexture.destroy(true);
    this.tailTexture.destroy(true);
  }
}

function clampZoom(z: number): number {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, z));
}
