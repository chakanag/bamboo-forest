/**
 * PixiJS로 그리는 별 우주
 *
 * React와 떨어진 순수 클래스입니다. React 쪽은 sync(stars)로 별 목록만 넘기고,
 * 별을 누르거나 위에 올렸을 때 콜백을 받습니다.
 */

import { Application, Container, Graphics, Sprite, Texture, Circle } from "pixi.js";

import {
  constellationEdges,
  hashString,
  remainingSeconds,
  seededRandom,
  starAlpha,
  starPosition,
  starRadius,
  worldScale,
} from "@/lib/stars";
import type { LiveStar } from "@/lib/types";

/** 별이 많아지면 우주가 화면보다 넓어져 끌어서 둘러볼 수 있습니다(worldScale). */
const DUST_PER_SCREEN = 120; // 화면 하나 넓이당 배경 먼지 수
const MIN_HIT_RADIUS = 16; // 손가락으로도 누르기 쉽게

const COLOR_ACTIVE = 0xd6e6ff;
const COLOR_BRIGHT = 0xfff4d6;
const COLOR_PERMANENT = 0xffd27a;
const COLOR_BLINDED = 0x6f7685;

export interface SceneCallbacks {
  onSelect(id: string): void;
  onHover(id: string | null, screen?: { x: number; y: number }): void;
}

interface StarNode {
  star: LiveStar;
  root: Container;
  glow: Sprite;
  core: Sprite;
  phase: number;
  born: number; // 나타나기 시작한 시각 (애니메이션용)
  dying: number | null; // 사라지기 시작한 시각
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

export class UniverseScene {
  private app: Application;
  private callbacks: SceneCallbacks;
  private reducedMotion: boolean;
  private glowTexture!: Texture;
  private dust = new Graphics();
  private world = new Container();
  private lines = new Graphics();
  private starLayer = new Container();
  private selection = new Graphics();
  private nodes = new Map<string, StarNode>();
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
    const stage = this.app.stage;
    stage.addChild(this.dust, this.world);
    this.world.addChild(this.lines, this.starLayer, this.selection);

    stage.eventMode = "static";
    stage.hitArea = this.app.screen;
    stage.on("pointerdown", (e) => {
      this.drag = { x: e.global.x, y: e.global.y, wx: this.world.x, wy: this.world.y, moved: false };
    });
    stage.on("globalpointermove", (e) => {
      if (!this.drag) return;
      const dx = e.global.x - this.drag.x;
      const dy = e.global.y - this.drag.y;
      if (!this.drag.moved && dx * dx + dy * dy < 25) return;
      this.drag.moved = true;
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
    this.world.x = Math.min(0, Math.max(sw - this.worldW, x));
    this.world.y = Math.min(0, Math.max(sh - this.worldH, y));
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
    if (center) {
      this.setWorldPosition((this.app.screen.width - w) / 2, (this.app.screen.height - h) / 2);
    } else {
      this.setWorldPosition(this.world.x, this.world.y);
    }
  }

  private placeNode(node: StarNode) {
    const p = starPosition(node.star);
    node.root.position.set(p.x * this.worldW, p.y * this.worldH);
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
  }

  private createNode(star: LiveStar): StarNode {
    const root = new Container();
    const glow = new Sprite(this.glowTexture);
    const core = new Sprite(this.glowTexture);
    glow.anchor.set(0.5);
    core.anchor.set(0.5);
    root.addChild(glow, core);
    root.eventMode = "static";
    root.cursor = "pointer";
    const node: StarNode = {
      star,
      root,
      glow,
      core,
      phase: (hashString(star.id) % 1000) / 159,
      born: this.firstSync ? 0 : performance.now(),
      dying: null,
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

  /** 새 별 목록으로 맞춥니다: 새 별은 태어나고, 빠진 별은 흐려지며 사라집니다. */
  sync(stars: LiveStar[]) {
    if (this.destroyed) return;
    const seen = new Set<string>();
    for (const star of stars) {
      seen.add(star.id);
      const node = this.nodes.get(star.id);
      if (node) {
        const statusChanged = node.star.status !== star.status;
        node.star = star;
        node.dying = null;
        this.styleNode(node);
        if (statusChanged) this.placeNode(node);
      } else {
        this.nodes.set(star.id, this.createNode(star));
      }
    }
    const now = performance.now();
    for (const [id, node] of this.nodes) {
      if (!seen.has(id) && node.dying === null) node.dying = now;
    }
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
  }

  select(id: string | null) {
    this.selectedId = id;
  }

  /** 별 하나를 화면 가운데로 옮깁니다 (공유 링크로 들어왔을 때 등). */
  focus(id: string) {
    const node = this.nodes.get(id);
    if (!node) return;
    this.setWorldPosition(
      this.app.screen.width / 2 - node.root.x,
      this.app.screen.height / 2 - node.root.y,
    );
  }

  private drawConstellations() {
    const points = [...this.nodes.values()]
      .filter((n) => n.star.status === "permanent" && n.dying === null)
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
    for (const [id, node] of this.nodes) {
      let alpha = starAlpha(node.star, wall);
      let scale = 1;

      if (node.born > 0) {
        const k = Math.min(1, (now - node.born) / 700);
        scale = 0.2 + 0.8 * (1 - (1 - k) ** 3);
        alpha *= k;
        if (k >= 1) node.born = 0;
      }

      const expired = node.star.status !== "permanent" && remainingSeconds(node.star, wall) <= 0;
      if (expired && node.dying === null) node.dying = now;
      if (node.dying !== null) {
        const k = Math.min(1, (now - node.dying) / 900);
        alpha *= 1 - k;
        scale *= 1 + k * 0.6;
        if (k >= 1) {
          node.root.destroy({ children: true });
          this.nodes.delete(id);
          if (this.selectedId === id) this.selectedId = null;
          this.drawConstellations();
          continue;
        }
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

    this.selection.clear();
    const sel = this.selectedId ? this.nodes.get(this.selectedId) : null;
    if (sel) {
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
    this.app.destroy({ removeView: true }, { children: true, texture: false });
    this.glowTexture.destroy(true);
  }
}
