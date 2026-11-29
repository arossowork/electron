// The 3D board viewer engine. This module is the only one that imports three.js: ThreeViewer loads it with `import()`, so
// three lands in its own chunk and is fetched when the 3D tab opens. No Draco, no workers, no WASM (CSP: script-src 'self').
import {
  Box3,
  Box3Helper,
  BufferGeometry,
  CanvasTexture,
  Color,
  DirectionalLight,
  DoubleSide,
  Group,
  LineBasicMaterial,
  Material,
  Matrix4,
  Mesh,
  MeshBasicMaterial,
  MeshPhysicalMaterial,
  MeshStandardMaterial,
  NeutralToneMapping,
  Object3D,
  PCFShadowMap,
  PerspectiveCamera,
  PlaneGeometry,
  PMREMGenerator,
  Raycaster,
  Scene,
  ShadowMaterial,
  SRGBColorSpace,
  Vector2,
  Vector3,
  WebGLRenderer,
  type Texture,
  type WebGLRenderTarget,
} from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { GLTFLoader, type GLTF } from "three/addons/loaders/GLTFLoader.js";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";
import {
  angleDelta,
  boardSizeMm,
  boxCorners,
  dirFromAngles,
  easeInOut,
  explodeOffset,
  extractRef,
  faceOf,
  fitDistance,
  heightRanks,
  PRESET_ANGLES,
  surfaceFor,
  unitToMm,
  type BoardSizeMm,
  type PresetId,
} from "./threeLogic";

export class WebGLUnavailableError extends Error {
  constructor(message = "WebGL is not available") {
    super(message);
    this.name = "WebGLUnavailableError";
  }
}

export interface ModelInfo {
  size: BoardSizeMm;
  /** Reference designators of the component nodes, in file order. */
  refs: string[];
}

export interface HoverInfo {
  ref: string;
  /** Pointer position inside the container, in CSS pixels. */
  x: number;
  y: number;
}

export interface ViewerHandlers {
  onHover(h: HoverInfo | null): void;
  /** The user clicked a component (or empty space: null). */
  onSelect(ref: string | null): void;
  /** The user started to orbit, pan or zoom (the idle rotation stops for good). */
  onInteract(): void;
  onContextLost(): void;
  onContextRestored(): void;
}

type Role = "body" | "mask" | "silk" | "copper";
type ThemeName = "light" | "dark";

interface Part {
  ref: string;
  node: Object3D;
  meshes: Mesh[];
  footprint: string;
  baseY: number;
  /** Scale from the node's parent space to world (mm). */
  parentScale: number;
  face: 1 | -1;
  /** Signed lift at full explode, in mm. */
  lift: number;
  /** World Y extent at rest (mm). */
  yMin: number;
  yMax: number;
}

interface Tween {
  elapsed: number;
  duration: number;
  step(k: number): void;
}

const THEMES: Record<ThemeName, { exposure: number; env: number; key: number; fill: number; blob: number; shadow: number }> = {
  light: { exposure: 1.0, env: 1.0, key: 2.3, fill: 0.5, blob: 0.34, shadow: 0.16 },
  dark: { exposure: 1.05, env: 0.72, key: 2.0, fill: 0.35, blob: 0.8, shadow: 0.4 },
};

const FOV = 26;
const SHADOW_MAP = 2048;
const AUTO_ROTATE_SECONDS = 90;

const nextFrame = () => new Promise<void>((r) => requestAnimationFrame(() => r()));

function currentTheme(): ThemeName {
  const t = document.documentElement.dataset.theme;
  if (t === "light" || t === "dark") return t;
  return typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function disposeMaterial(m: Material | Material[]): void {
  for (const x of Array.isArray(m) ? m : [m]) {
    for (const v of Object.values(x)) if (v && typeof v === "object" && "isTexture" in v) (v as Texture).dispose();
    x.dispose();
  }
}

function disposeTree(o: Object3D): void {
  o.traverse((c) => {
    const m = c as Mesh;
    if (m.isMesh) {
      m.geometry.dispose();
      disposeMaterial(m.material);
    }
  });
}

/** Merge the meshes under `container` that share a material into one mesh each (matrices relative to `rel`). */
function mergeByMaterial(meshes: Mesh[], rel: Matrix4): Mesh[] {
  const inv = rel.clone().invert();
  const byMat = new Map<Material, BufferGeometry[]>();
  for (const m of meshes) {
    const g = m.geometry.clone();
    g.applyMatrix4(new Matrix4().multiplyMatrices(inv, m.matrixWorld));
    const mat = Array.isArray(m.material) ? m.material[0] : m.material;
    (byMat.get(mat) ?? byMat.set(mat, []).get(mat)!).push(g);
  }
  const out: Mesh[] = [];
  for (const [mat, geoms] of byMat) {
    // all KiCad primitives carry position + normal + index; a stray one without would make the merge fail
    const ok = geoms.filter((g) => g.index && g.attributes.position && g.attributes.normal);
    for (const g of geoms) if (!ok.includes(g)) g.dispose();
    if (!ok.length) continue;
    const merged = ok.length === 1 ? ok[0] : mergeGeometries(ok, false);
    if (ok.length > 1) ok.forEach((g) => g.dispose());
    if (!merged) continue;
    merged.computeBoundingBox();
    merged.computeBoundingSphere();
    out.push(new Mesh(merged, mat));
  }
  return out;
}

export class BoardViewer {
  readonly canvas: HTMLCanvasElement;
  private readonly container: HTMLElement;
  private readonly handlers: ViewerHandlers;
  private readonly renderer: WebGLRenderer;
  private readonly scene = new Scene();
  private readonly camera = new PerspectiveCamera(FOV, 1, 1, 1000);
  private readonly controls: OrbitControls;
  private readonly pivot = new Group();
  private readonly key = new DirectionalLight(0xffffff, 2);
  private readonly fill = new DirectionalLight(0xffffff, 0.4);
  private readonly raycaster = new Raycaster();
  private readonly pmrem: PMREMGenerator;
  private envTarget: WebGLRenderTarget | null = null;
  private model: Group | null = null;
  private groundBlob: Mesh | null = null;
  private groundShadow: Mesh | null = null;
  private selBox: Box3Helper | null = null;
  private readonly hoverMat = new MeshBasicMaterial({ transparent: true, opacity: 0.34, depthWrite: false, toneMapped: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
  private readonly selectMat = new MeshBasicMaterial({ transparent: true, opacity: 0.5, depthWrite: false, toneMapped: false, polygonOffset: true, polygonOffsetFactor: -3, polygonOffsetUnits: -3 });
  private readonly overlays: Record<"hover" | "select", Mesh[]> = { hover: [], select: [] };

  private parts: Part[] = [];
  private partByRef = new Map<string, Part>();
  private bodyMeshes: Mesh[] = [];
  private bodyBox = new Box3();
  private radius = 100;
  private boardSize = 100;
  private hasMask = false;

  private theme: ThemeName = "light";
  private active = true;
  private inView = true;
  private lost = false;
  private disposed = false;
  private raf = 0;
  private pickRaf = 0;
  private inFrame = false;
  private frames = 0;
  private last = 0;
  private reduced = false;
  private rotateLeft = 0;
  private interacted = false;
  private tweens: Tween[] = [];

  private explodeCur = 0;
  private explodeTarget = 0;
  private flipCur = 0;
  private flipTarget = 0;
  private componentsOn = true;
  private hoverRef: string | null = null;
  private selectRef: string | null = null;
  private pointer: { x: number; y: number } | null = null;
  private down: { x: number; y: number; t: number } | null = null;
  private viewDir: [number, number, number] = dirFromAngles(PRESET_ANGLES.iso.azimuth, PRESET_ANGLES.iso.polar);

  private readonly ro: ResizeObserver;
  private readonly io: IntersectionObserver | null;
  private readonly mo: MutationObserver;
  private readonly mq: MediaQueryList | null;
  private readonly onMq = () => {
    this.reduced = !!this.mq?.matches;
    if (this.reduced) this.controls.autoRotate = false;
  };

  constructor(container: HTMLElement, handlers: ViewerHandlers) {
    this.container = container;
    this.handlers = handlers;
    this.canvas = document.createElement("canvas");
    this.canvas.className = "three-canvas";
    let renderer: WebGLRenderer;
    try {
      renderer = new WebGLRenderer({ canvas: this.canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
    } catch (e) {
      throw new WebGLUnavailableError(e instanceof Error ? e.message : undefined);
    }
    this.renderer = renderer;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.outputColorSpace = SRGBColorSpace;
    renderer.toneMapping = NeutralToneMapping;
    renderer.setClearColor(0x000000, 0);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = PCFShadowMap;
    renderer.shadowMap.autoUpdate = false; // the light is fixed: the map is redrawn only when something moves
    container.appendChild(this.canvas);

    this.pmrem = new PMREMGenerator(renderer);
    this.buildEnvironment();

    this.key.castShadow = true;
    this.key.shadow.mapSize.set(SHADOW_MAP, SHADOW_MAP);
    this.scene.add(this.key, this.key.target, this.fill, this.pivot);

    this.camera.position.set(0, 80, 160);
    this.controls = new OrbitControls(this.camera, this.canvas);
    const c = this.controls;
    c.enableDamping = true;
    c.dampingFactor = 0.09;
    c.zoomToCursor = true;
    c.screenSpacePanning = true;
    c.minPolarAngle = 0;
    c.maxPolarAngle = Math.PI;
    c.rotateSpeed = 0.8;
    c.zoomSpeed = 0.9;
    c.addEventListener("change", this.onControlsChange);
    c.addEventListener("start", this.onControlsStart);
    c.addEventListener("end", this.onControlsEnd);

    this.canvas.addEventListener("pointermove", this.onPointerMove);
    this.canvas.addEventListener("pointerleave", this.onPointerLeave);
    this.canvas.addEventListener("pointerdown", this.onPointerDown);
    this.canvas.addEventListener("pointerup", this.onPointerUp);
    this.canvas.addEventListener("webglcontextlost", this.onContextLost);
    this.canvas.addEventListener("webglcontextrestored", this.onContextRestored);

    this.mq = typeof matchMedia === "function" ? matchMedia("(prefers-reduced-motion: reduce)") : null;
    this.reduced = !!this.mq?.matches;
    this.mq?.addEventListener("change", this.onMq);

    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(container);
    this.io = typeof IntersectionObserver === "function" ? new IntersectionObserver((e) => this.setInView(e[e.length - 1]?.isIntersecting ?? true)) : null;
    this.io?.observe(container);
    document.addEventListener("visibilitychange", this.onVisibility);
    this.mo = new MutationObserver(() => this.applyTheme());
    this.mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    this.applyTheme();
    this.resize();
  }

  // ---- loading -----------------------------------------------------------------------------------------------------

  /** Parse a GLB and build the scene. `onStage` reports the phases for the progress line. */
  async load(buffer: ArrayBuffer, onStage?: (s: "parse" | "prepare") => void): Promise<ModelInfo> {
    onStage?.("parse");
    await nextFrame();
    const gltf = await new GLTFLoader().parseAsync(buffer, "");
    if (this.disposed) {
      disposeTree(gltf.scene);
      throw new Error("disposed");
    }
    onStage?.("prepare");
    await nextFrame();
    const info = this.prepare(gltf);
    if (this.disposed) throw new Error("disposed");
    this.frameNow("iso");
    this.controls.autoRotate = !this.reduced;
    this.controls.autoRotateSpeed = 0.7;
    this.rotateLeft = AUTO_ROTATE_SECONDS;
    this.invalidateShadows();
    this.requestRender();
    return info;
  }

  /** The glTF mesh name (KiCad: the footprint name, or `<board>_PCB` / `_silkscreen` / `_soldermask`) of a node or of what is under it. */
  private meshName(gltf: GLTF, o: Object3D, down: boolean): string {
    const nameOf = (x: Object3D): string | null => {
      const a = gltf.parser.associations.get(x) as { meshes?: number } | undefined;
      return a?.meshes !== undefined ? String(gltf.parser.json.meshes?.[a.meshes]?.name ?? "") : null;
    };
    if (down) {
      const stack: Object3D[] = [o];
      while (stack.length) {
        const x = stack.shift()!;
        const n = nameOf(x);
        if (n !== null) return n;
        stack.push(...x.children);
      }
    } else {
      for (let p: Object3D | null = o; p; p = p.parent) {
        const n = nameOf(p);
        if (n !== null) return n;
      }
    }
    return "";
  }

  private prepare(gltf: GLTF): ModelInfo {
    const root = gltf.scene;
    root.updateMatrixWorld(true);

    // 1. component nodes: named like a reference, outermost only
    const comps: { ref: string; node: Object3D; footprint: string }[] = [];
    const walk = (o: Object3D) => {
      for (const c of o.children) {
        const ref = extractRef(c.name);
        if (ref && !comps.some((x) => x.ref === ref)) comps.push({ ref, node: c, footprint: this.meshName(gltf, c, true) });
        else walk(c);
      }
    };
    walk(root);
    const compSet = new Set(comps.map((c) => c.node));
    const meshesOf = (o: Object3D) => {
      const out: Mesh[] = [];
      o.traverse((c) => {
        if ((c as Mesh).isMesh) out.push(c as Mesh);
      });
      return out;
    };
    const rest: Mesh[] = [];
    const visit = (o: Object3D) => {
      if (compSet.has(o)) return;
      if ((o as Mesh).isMesh) rest.push(o as Mesh);
      o.children.forEach(visit);
    };
    visit(root);

    // 2. the rest (board body, mask, silkscreen, ...) by role, merged into one mesh per material
    const board = new Group();
    board.name = "board";
    const roles = new Map<Role, Mesh[]>();
    const names = new Map<Mesh, string>();
    for (const m of rest) {
      const n = this.meshName(gltf, m, false).toLowerCase();
      names.set(m, n);
      const mat = (Array.isArray(m.material) ? m.material[0] : m.material) as MeshStandardMaterial;
      const role = roleOf(n, mat);
      (roles.get(role) ?? roles.set(role, []).get(role)!).push(m);
    }
    this.hasMask = roles.has("mask");
    for (const [role, list] of roles) {
      const merged = mergeByMaterial(list, new Matrix4());
      for (const m of merged) {
        const old = m.material as MeshStandardMaterial;
        m.material = finishFor(role, old, this.hasMask);
        m.userData.role = role;
        m.castShadow = role === "body";
        m.receiveShadow = true;
        if (role === "mask" || role === "silk" || role === "copper") m.renderOrder = 1;
        board.add(m);
        if (role === "body") this.bodyMeshes.push(m);
      }
    }
    for (const m of rest) {
      m.removeFromParent();
      m.geometry.dispose();
    }

    // 3. components: merge their primitives per material (hundreds of draw calls become tens), tune the materials
    const tuned = new Set<Material>();
    for (const { node } of comps) {
      const list = meshesOf(node);
      const merged = mergeByMaterial(list, node.matrixWorld);
      for (const m of list) {
        m.removeFromParent();
        m.geometry.dispose();
      }
      for (const m of merged) {
        const mat = m.material as MeshStandardMaterial;
        if (!tuned.has(mat)) {
          tuned.add(mat);
          tuneComponentMaterial(mat);
        }
        m.castShadow = true;
        m.receiveShadow = true;
        node.add(m);
      }
    }
    root.add(board);

    // 4. units, centring, board bounds
    root.updateMatrixWorld(true);
    const body = new Box3();
    for (const m of this.bodyMeshes.length ? this.bodyMeshes : board.children) body.expandByObject(m);
    if (body.isEmpty()) body.setFromObject(root);
    const rawSize = body.getSize(new Vector3());
    const k = unitToMm(Math.max(rawSize.x, rawSize.z));
    const model = root;
    model.scale.setScalar(k);
    model.position.copy(body.getCenter(new Vector3())).multiplyScalar(-k);
    this.pivot.add(model);
    this.model = model;
    this.pivot.updateMatrixWorld(true);
    this.bodyBox = new Box3();
    for (const m of this.bodyMeshes.length ? this.bodyMeshes : board.children) this.bodyBox.expandByObject(m);
    if (this.bodyBox.isEmpty()) this.bodyBox.setFromObject(root);
    const size = boardSizeMm(rawSize);
    const bodySize = this.bodyBox.getSize(new Vector3());
    this.boardSize = Math.max(bodySize.x, bodySize.z);

    // 5. parts: height, face, lift at full explode
    const midY = (this.bodyBox.min.y + this.bodyBox.max.y) / 2;
    const heights: number[] = [];
    const tmp = new Box3();
    for (const { ref, node, footprint } of comps) {
      tmp.setFromObject(node);
      const face = faceOf((tmp.min.y + tmp.max.y) / 2, midY);
      const part: Part = {
        ref,
        node,
        meshes: meshesOf(node),
        footprint,
        baseY: node.position.y,
        parentScale: node.parent ? new Vector3().setFromMatrixScale(node.parent.matrixWorld).y || 1 : 1,
        face,
        lift: 0,
        yMin: tmp.min.y,
        yMax: tmp.max.y,
      };
      heights.push(face === 1 ? tmp.max.y - this.bodyBox.max.y : this.bodyBox.min.y - tmp.min.y);
      this.parts.push(part);
      this.partByRef.set(ref, part);
    }
    const ranks = heightRanks(heights);
    this.parts.forEach((p, i) => {
      p.lift = explodeOffset({ amount: 1, boardSize: this.boardSize, rank: ranks[i], height: Math.max(0, heights[i]), side: p.face });
    });

    // 6. extents, lights, ground
    this.setupLightAndGround();
    this.selBox = new Box3Helper(new Box3(), new Color(this.accent()));
    const sm = this.selBox.material as LineBasicMaterial;
    sm.depthTest = false;
    sm.toneMapped = false;
    this.selBox.visible = false;
    this.selBox.renderOrder = 5;
    this.scene.add(this.selBox);

    // 7. what the camera has to fit
    const ext = this.extents(1);
    this.radius = Math.hypot(this.boardSize / 2, Math.max(Math.abs(ext.hi), Math.abs(ext.lo)), Math.max(bodySize.x, bodySize.z) / 2);
    this.setupShadowCamera();
    this.applyTheme();
    return { size, refs: comps.map((c) => c.ref) };
  }

  // ---- lights, ground, environment ---------------------------------------------------------------------------------

  private buildEnvironment(): void {
    this.envTarget?.dispose();
    const room = new RoomEnvironment();
    this.envTarget = this.pmrem.fromScene(room, 0.035);
    this.scene.environment = this.envTarget.texture;
    room.traverse((o) => {
      const m = o as Mesh;
      if (m.isMesh) {
        m.geometry.dispose();
        disposeMaterial(m.material);
      }
    });
  }

  private setupLightAndGround(): void {
    const w = this.bodyBox.max.x - this.bodyBox.min.x;
    const h = this.bodyBox.max.z - this.bodyBox.min.z;
    const m = Math.max(w, h) * 0.22;
    const planeW = w + 2 * m;
    const planeH = h + 2 * m;
    const s = 1024 / Math.max(planeW, planeH);
    const cw = Math.max(64, Math.round(planeW * s));
    const ch = Math.max(64, Math.round(planeH * s));
    const cv = document.createElement("canvas");
    cv.width = cw;
    cv.height = ch;
    const ctx = cv.getContext("2d");
    if (ctx) {
      const rr = (x: number, y: number, ww: number, hh: number, r: number) => {
        ctx.beginPath();
        ctx.roundRect(x, y, ww, hh, r);
        ctx.fill();
      };
      ctx.fillStyle = "#000";
      ctx.filter = `blur(${Math.round(m * s * 0.55)}px)`;
      ctx.globalAlpha = 0.55;
      rr(m * s, m * s, w * s, h * s, Math.max(w, h) * s * 0.02);
      ctx.filter = `blur(${Math.max(2, Math.round(m * s * 0.12))}px)`;
      ctx.globalAlpha = 0.7;
      rr(m * s, m * s, w * s, h * s, Math.max(w, h) * s * 0.01);
    }
    const tex = new CanvasTexture(cv);
    tex.colorSpace = SRGBColorSpace;
    const plane = new PlaneGeometry(planeW, planeH);
    plane.rotateX(-Math.PI / 2);
    this.groundBlob = new Mesh(plane, new MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, toneMapped: false }));
    this.groundBlob.renderOrder = -2;
    const big = new PlaneGeometry(this.boardSize * 4, this.boardSize * 4);
    big.rotateX(-Math.PI / 2);
    this.groundShadow = new Mesh(big, new ShadowMaterial({ opacity: 0.2, depthWrite: false }));
    this.groundShadow.receiveShadow = true;
    this.groundShadow.renderOrder = -1;
    this.scene.add(this.groundBlob, this.groundShadow);
    this.updateGround();
  }

  private setupShadowCamera(): void {
    const r = this.radius * 1.05;
    const cam = this.key.shadow.camera;
    cam.left = -r;
    cam.right = r;
    cam.top = r;
    cam.bottom = -r;
    cam.near = r * 0.2;
    cam.far = r * 7;
    cam.updateProjectionMatrix();
    this.key.position.set(-0.55, 1.15, 0.7).normalize().multiplyScalar(r * 3.2);
    this.key.target.position.set(0, 0, 0);
    this.fill.position.set(0.8, 0.5, -0.6).normalize().multiplyScalar(r * 3);
    this.key.shadow.bias = -0.0004;
    this.key.shadow.normalBias = r * 0.0016;
    this.key.shadow.radius = 3;
  }

  private accent(): string {
    return getComputedStyle(this.container).getPropertyValue("--accent").trim() || "#2563eb";
  }

  private applyTheme(): void {
    this.theme = currentTheme();
    const t = THEMES[this.theme];
    this.renderer.toneMappingExposure = t.exposure;
    this.scene.environmentIntensity = t.env;
    this.key.intensity = t.key;
    this.fill.intensity = t.fill;
    if (this.groundBlob) (this.groundBlob.material as MeshBasicMaterial).opacity = t.blob;
    if (this.groundShadow) (this.groundShadow.material as ShadowMaterial).opacity = t.shadow;
    const accent = new Color(this.accent());
    this.hoverMat.color.copy(accent);
    this.selectMat.color.copy(accent);
    if (this.selBox) (this.selBox.material as LineBasicMaterial).color.copy(accent);
    this.requestRender();
  }

  // ---- extents, ground, camera -------------------------------------------------------------------------------------

  /** Lowest and highest Y (mm) of the visible model with the explode at `amount`. */
  private extents(amount: number): { lo: number; hi: number } {
    let lo = this.bodyBox.min.y;
    let hi = this.bodyBox.max.y;
    if (this.componentsOn) {
      for (const p of this.parts) {
        const d = p.lift * amount;
        lo = Math.min(lo, p.yMin + d);
        hi = Math.max(hi, p.yMax + d);
      }
    }
    return { lo, hi };
  }

  private framingPoints(amount: number): { min: [number, number, number]; max: [number, number, number] } {
    const e = this.extents(amount);
    const f = this.flipTarget / Math.PI;
    // flipped, the model's Y extent is mirrored
    const lo = e.lo * (1 - f) + -e.hi * f;
    const hi = e.hi * (1 - f) + -e.lo * f;
    return { min: [this.bodyBox.min.x, lo, this.bodyBox.min.z], max: [this.bodyBox.max.x, hi, this.bodyBox.max.z] };
  }

  private updateGround(): void {
    const e = this.extents(this.explodeCur);
    const f = this.flipCur / Math.PI;
    const lowest = e.lo * (1 - f) + -e.hi * f;
    const y = lowest - Math.max(0.15, this.boardSize * 0.004);
    if (this.groundBlob) this.groundBlob.position.set(0, y - 0.02, 0);
    if (this.groundShadow) this.groundShadow.position.set(0, y, 0);
  }

  /** Distance and target that frame the model from `dir`, for the current explode and flip. */
  private fitFor(dir: [number, number, number]): { dist: number; target: Vector3 } {
    const { min, max } = this.framingPoints(this.explodeTarget);
    const target = new Vector3((min[0] + max[0]) / 2, (min[1] + max[1]) / 2, (min[2] + max[2]) / 2);
    const dist = fitDistance(boxCorners(min, max), [target.x, target.y, target.z], dir, FOV, this.camera.aspect, 1.16);
    return { dist, target };
  }

  private setLimits(fit: number): void {
    this.controls.minDistance = fit * 0.08;
    this.controls.maxDistance = fit * 4;
    this.camera.near = Math.max(0.05, fit * 0.01);
    this.camera.far = fit * 12;
    this.camera.updateProjectionMatrix();
  }

  /** Put the camera on a preset at once (first frame, resize before any interaction). */
  private frameNow(preset: PresetId): void {
    const a = PRESET_ANGLES[preset];
    this.viewDir = dirFromAngles(a.azimuth, clampPolar(a.polar));
    const { dist, target } = this.fitFor(this.viewDir);
    this.setLimits(dist);
    this.controls.target.copy(target);
    this.camera.position.copy(target).addScaledVector(new Vector3(...this.viewDir), dist);
    this.camera.lookAt(target);
    this.controls.update();
  }

  /** Animate the camera to a preset. */
  setPreset(preset: PresetId): void {
    const a = PRESET_ANGLES[preset];
    this.stopAutoRotate();
    this.moveCameraTo(a.azimuth, clampPolar(a.polar));
  }

  /** After an explode: zoom out (never in) so the lifted parts stay in view. */
  private refit(): void {
    const off = this.camera.position.clone().sub(this.controls.target);
    const r = off.length() || 1;
    const dir = off.clone().normalize();
    const { dist, target } = this.fitFor([dir.x, dir.y, dir.z]);
    this.setLimits(dist);
    if (r >= dist && this.controls.target.distanceTo(target) < dist * 0.02) return;
    this.moveCamera(Math.atan2(off.x, off.z), Math.acos(Math.min(1, Math.max(-1, dir.y))), Math.max(r, dist), target, 0.6);
  }

  private moveCameraTo(azimuth: number, polar: number): void {
    const { dist, target } = this.fitFor(dirFromAngles(azimuth, polar));
    this.setLimits(dist);
    this.moveCamera(azimuth, polar, dist, target, 0.75);
  }

  private moveCamera(toAz: number, toPolar: number, toDist: number, toTarget: Vector3, duration: number): void {
    const off = this.camera.position.clone().sub(this.controls.target);
    const r = off.length() || 1;
    const fromAz = Math.atan2(off.x, off.z);
    const fromPolar = Math.acos(Math.min(1, Math.max(-1, off.y / r)));
    const dAz = angleDelta(fromAz, toAz);
    const fromTarget = this.controls.target.clone();
    this.addTween(duration, (k) => {
      const e = easeInOut(k);
      const t = fromTarget.clone().lerp(toTarget, e);
      this.controls.target.copy(t);
      this.camera.position.copy(t).addScaledVector(new Vector3(...dirFromAngles(fromAz + dAz * e, fromPolar + (toPolar - fromPolar) * e)), r + (toDist - r) * e);
      this.camera.lookAt(t);
    });
  }

  // ---- state setters -----------------------------------------------------------------------------------------------

  setExplode(amount: number): void {
    this.explodeTarget = Math.min(1, Math.max(0, amount));
    this.requestRender();
  }

  setComponentsVisible(on: boolean): void {
    this.componentsOn = on;
    for (const p of this.parts) p.node.visible = on;
    if (!on) {
      this.setOverlay("hover", null);
      this.setOverlay("select", null);
      this.hoverRef = null;
      this.selectRef = null;
      this.handlers.onHover(null);
      this.handlers.onSelect(null);
    }
    this.updateGround();
    this.invalidateShadows();
    this.requestRender();
  }

  setFlipped(on: boolean): void {
    this.flipTarget = on ? Math.PI : 0;
    this.requestRender();
  }

  select(ref: string | null): void {
    this.selectRef = ref && this.partByRef.has(ref) ? ref : null;
    this.setOverlay("select", this.selectRef);
    this.requestRender();
  }

  private stopAutoRotate(): void {
    this.controls.autoRotate = false;
    this.interacted = true;
  }

  // ---- overlays (hover tint, selection tint and box) ---------------------------------------------------------------

  private setOverlay(kind: "hover" | "select", ref: string | null): void {
    for (const o of this.overlays[kind]) o.removeFromParent();
    this.overlays[kind] = [];
    const part = ref ? this.partByRef.get(ref) : undefined;
    if (part) {
      for (const m of part.meshes) {
        const o = new Mesh(m.geometry, kind === "hover" ? this.hoverMat : this.selectMat);
        o.raycast = () => {};
        o.renderOrder = 3;
        m.add(o);
        this.overlays[kind].push(o);
      }
    }
    if (kind === "select" && this.selBox) this.selBox.visible = !!part;
  }

  private updateSelectionBox(): void {
    const part = this.selectRef ? this.partByRef.get(this.selectRef) : undefined;
    if (!part || !this.selBox) return;
    this.selBox.box.setFromObject(part.node);
    this.selBox.box.expandByScalar(Math.max(0.1, this.boardSize * 0.002));
  }

  // ---- render loop (on demand) -------------------------------------------------------------------------------------

  readonly requestRender = (): void => {
    if (this.disposed || !this.active || this.raf) return;
    if (!this.inFrame) this.last = performance.now() - 16;
    this.raf = requestAnimationFrame(this.frame);
  };

  private invalidateShadows(): void {
    this.renderer.shadowMap.needsUpdate = true;
  }

  private addTween(duration: number, step: (k: number) => void): void {
    this.tweens = [];
    this.tweens.push({ elapsed: 0, duration: this.reduced ? 0.0001 : duration, step });
    this.requestRender();
  }

  private readonly frame = (now: number): void => {
    this.raf = 0;
    if (this.disposed || !this.active) return;
    this.inFrame = true;
    const dt = Math.min(Math.max((now - this.last) / 1000, 0), 0.1);
    this.last = now;
    let busy = false;

    for (const t of this.tweens) {
      t.elapsed += dt;
      const k = Math.min(1, t.elapsed / t.duration);
      t.step(k);
      if (k < 1) busy = true;
    }
    this.tweens = this.tweens.filter((t) => t.elapsed < t.duration);

    // explode and flip follow their targets with exponential smoothing
    const ease = 1 - Math.exp(-dt * (this.reduced ? 60 : 7.5));
    if (Math.abs(this.explodeTarget - this.explodeCur) > 0.0005) {
      this.explodeCur += (this.explodeTarget - this.explodeCur) * ease;
      const settled = Math.abs(this.explodeTarget - this.explodeCur) <= 0.0005;
      if (settled) this.explodeCur = this.explodeTarget;
      this.applyExplode();
      busy = true;
      if (settled) this.refit();
    }
    if (Math.abs(this.flipTarget - this.flipCur) > 0.001) {
      this.flipCur += (this.flipTarget - this.flipCur) * ease;
      if (Math.abs(this.flipTarget - this.flipCur) <= 0.001) this.flipCur = this.flipTarget;
      this.pivot.rotation.x = this.flipCur;
      this.updateGround();
      this.invalidateShadows();
      busy = true;
    }

    if (this.controls.autoRotate) {
      this.rotateLeft -= dt;
      if (this.rotateLeft <= 0) this.controls.autoRotate = false;
      else busy = true;
    }
    if (this.controls.update(dt)) busy = true;
    this.updateSelectionBox();
    this.renderer.render(this.scene, this.camera);
    this.container.dataset.frames = String(++this.frames);
    this.inFrame = false;
    if (busy) this.requestRender();
  };

  private applyExplode(): void {
    for (const p of this.parts) p.node.position.y = p.baseY + (p.lift * this.explodeCur) / p.parentScale;
    this.updateGround();
    this.invalidateShadows();
  }

  // ---- picking -----------------------------------------------------------------------------------------------------

  private gesture: "idle" | "down" | "moved" = "idle";

  private readonly onControlsStart = (): void => {
    this.tweens = [];
    this.stopAutoRotate();
    this.clearHover();
    this.gesture = "down";
  };

  private readonly onControlsEnd = (): void => {
    this.gesture = "idle";
  };

  /** A click that selects a part is not a camera move: the preset stays highlighted until the camera really moves. */
  private readonly onControlsChange = (): void => {
    if (this.gesture === "down") {
      this.gesture = "moved";
      this.handlers.onInteract();
    }
    this.requestRender();
  };

  private readonly onPointerMove = (e: PointerEvent): void => {
    if (e.buttons) {
      this.clearHover();
      return;
    }
    this.pointer = { x: e.clientX, y: e.clientY };
    if (!this.pickRaf) {
      this.pickRaf = requestAnimationFrame(() => {
        this.pickRaf = 0;
        if (this.pointer) this.hover(this.pickAt(this.pointer.x, this.pointer.y), this.pointer.x, this.pointer.y);
      });
    }
  };

  private readonly onPointerLeave = (): void => {
    this.pointer = null;
    this.clearHover();
  };

  private readonly onPointerDown = (e: PointerEvent): void => {
    this.down = e.button === 0 ? { x: e.clientX, y: e.clientY, t: performance.now() } : null;
  };

  private readonly onPointerUp = (e: PointerEvent): void => {
    const d = this.down;
    this.down = null;
    if (!d || e.button !== 0) return;
    if (Math.hypot(e.clientX - d.x, e.clientY - d.y) > 5 || performance.now() - d.t > 600) return;
    const ref = this.pickAt(e.clientX, e.clientY);
    this.selectRef = ref;
    this.setOverlay("select", ref);
    if (ref === this.hoverRef) this.setOverlay("hover", null);
    this.handlers.onSelect(ref);
    this.requestRender();
  };

  private pickAt(clientX: number, clientY: number): string | null {
    if (!this.active || !this.model) return null;
    const r = this.canvas.getBoundingClientRect();
    if (!r.width || !r.height) return null;
    const ndc = new Vector2(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1);
    this.raycaster.setFromCamera(ndc, this.camera);
    const targets: Object3D[] = [...this.bodyMeshes];
    if (this.componentsOn) for (const p of this.parts) targets.push(p.node);
    const hit = this.raycaster.intersectObjects(targets, true)[0];
    if (!hit) return null;
    for (let o: Object3D | null = hit.object; o; o = o.parent) {
      const ref = extractRef(o.name);
      if (ref && this.partByRef.get(ref)?.node === o) return ref;
    }
    return null; // the board itself hides what is behind it
  }

  private hover(ref: string | null, x: number, y: number): void {
    const box = this.container.getBoundingClientRect();
    if (ref !== this.hoverRef) {
      this.hoverRef = ref;
      this.setOverlay("hover", ref && ref !== this.selectRef ? ref : null);
      this.canvas.style.cursor = ref ? "pointer" : "";
      this.requestRender();
    }
    this.handlers.onHover(ref ? { ref, x: x - box.left, y: y - box.top } : null);
  }

  private clearHover(): void {
    if (this.hoverRef === null) return;
    this.hover(null, 0, 0);
  }

  // ---- housekeeping ------------------------------------------------------------------------------------------------

  private resize(): void {
    const w = this.container.clientWidth;
    const h = this.container.clientHeight;
    if (!w || !h) return;
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    // the control bar covers the bottom of the stage: lift the picture a little
    this.camera.setViewOffset(w, h, 0, Math.min(40, h * 0.06), w, h);
    this.camera.updateProjectionMatrix();
    // before the first interaction the framing follows the container (layout settling, fullscreen)
    if (this.model && !this.interacted) this.frameNow("iso");
    this.invalidateShadows();
    this.requestRender();
  }

  private setInView(v: boolean): void {
    this.inView = v;
    this.syncActive();
  }

  private readonly onVisibility = (): void => this.syncActive();

  private syncActive(): void {
    const a = this.inView && !document.hidden && !this.lost && !this.disposed;
    if (a === this.active) return;
    this.active = a;
    if (a) this.requestRender();
    else if (this.raf) {
      cancelAnimationFrame(this.raf);
      this.raf = 0;
    }
  }

  private readonly onContextLost = (e: Event): void => {
    e.preventDefault();
    this.lost = true;
    this.syncActive();
    this.handlers.onContextLost();
  };

  private readonly onContextRestored = (): void => {
    this.lost = false;
    this.buildEnvironment(); // render targets are empty after a loss
    this.invalidateShadows();
    this.syncActive();
    this.handlers.onContextRestored();
    this.requestRender();
  };

  /** Footprint name of a component (from the glTF mesh name), if the file has one. */
  footprintOf(ref: string): string {
    return this.partByRef.get(ref)?.footprint ?? "";
  }

  get componentCount(): number {
    return this.parts.length;
  }

  /** Frames drawn so far (the loop is on demand: it does not run while nothing changes). */
  get frameCount(): number {
    return this.frames;
  }

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    if (this.raf) cancelAnimationFrame(this.raf);
    if (this.pickRaf) cancelAnimationFrame(this.pickRaf);
    this.ro.disconnect();
    this.io?.disconnect();
    this.mo.disconnect();
    this.mq?.removeEventListener("change", this.onMq);
    document.removeEventListener("visibilitychange", this.onVisibility);
    this.controls.removeEventListener("change", this.onControlsChange);
    this.controls.removeEventListener("start", this.onControlsStart);
    this.controls.removeEventListener("end", this.onControlsEnd);
    this.controls.dispose();
    for (const ev of ["pointermove", "pointerleave", "pointerdown", "pointerup"] as const) {
      this.canvas.removeEventListener(ev, ev === "pointermove" ? this.onPointerMove : ev === "pointerleave" ? this.onPointerLeave : ev === "pointerdown" ? this.onPointerDown : this.onPointerUp);
    }
    this.canvas.removeEventListener("webglcontextlost", this.onContextLost);
    this.canvas.removeEventListener("webglcontextrestored", this.onContextRestored);
    this.scene.traverse((o) => {
      const m = o as Mesh;
      if (m.isMesh || (o as unknown as { isLineSegments?: boolean }).isLineSegments) {
        m.geometry?.dispose();
        if (m.material) disposeMaterial(m.material);
      }
    });
    this.hoverMat.dispose();
    this.selectMat.dispose();
    this.key.shadow.map?.dispose();
    this.envTarget?.dispose();
    this.scene.environment = null;
    this.pmrem.dispose();
    this.renderer.dispose();
    // frees the GPU context now; React StrictMode and tab switches mount viewers repeatedly and browsers cap live contexts
    this.renderer.forceContextLoss();
    this.canvas.remove();
    this.parts = [];
    this.partByRef.clear();
    this.model = null;
  }
}

function clampPolar(p: number): number {
  return Math.min(Math.PI - 0.002, Math.max(0.002, p));
}

// ---- materials -----------------------------------------------------------------------------------------------------

function roleOf(meshName: string, mat: MeshStandardMaterial): Role {
  const tail = meshName.split(/[_\s]+/).pop() ?? "";
  if (/^silk/.test(tail)) return "silk";
  if (/^(solder)?mask/.test(tail)) return "mask";
  if (/^(copper|cu|tracks?|pads?|zones?|vias?)$/.test(tail)) return "copper";
  if (/^(pcb|board|body)$/.test(tail)) return "body";
  if (mat.transparent) {
    const c = mat.color;
    return c.r > 0.7 && c.g > 0.7 && c.b > 0.7 ? "silk" : "mask";
  }
  return "body";
}

function finishFor(role: Role, old: MeshStandardMaterial, hasMask: boolean): Material {
  let m: Material;
  if (role === "mask" || (role === "body" && !hasMask)) {
    // solder mask: deep green, glossy. In a bare board the body mesh is the mask.
    const c = new Color().copy(old.color);
    const hsl = { h: 0, s: 0, l: 0 };
    c.getHSL(hsl, SRGBColorSpace);
    c.setHSL(hsl.h, Math.min(0.8, Math.max(hsl.s, 0.5) * 1.4), 0.19, SRGBColorSpace);
    m = new MeshPhysicalMaterial({ color: c, roughness: 0.34, metalness: 0, clearcoat: 0.45, clearcoatRoughness: 0.3, side: DoubleSide, polygonOffset: role === "mask", polygonOffsetFactor: -1, polygonOffsetUnits: -1 });
  } else if (role === "silk") {
    m = new MeshStandardMaterial({ color: new Color(0.72, 0.72, 0.69), roughness: 0.55, metalness: 0, side: DoubleSide, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
  } else if (role === "copper") {
    m = new MeshStandardMaterial({ color: old.color.clone(), roughness: 0.28, metalness: 1, side: DoubleSide });
  } else {
    // FR4 core, seen at the board edge
    const c = old.color.clone().multiplyScalar(0.8);
    m = new MeshStandardMaterial({ color: c, roughness: 0.7, metalness: 0, side: DoubleSide });
  }
  old.dispose();
  return m;
}

function tuneComponentMaterial(m: MeshStandardMaterial): void {
  const s = surfaceFor(m.color.r, m.color.g, m.color.b);
  m.metalness = s.metalness;
  m.roughness = s.roughness;
  m.transparent = false;
  m.opacity = 1;
  m.needsUpdate = true;
}
