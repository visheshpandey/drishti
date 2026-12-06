import { useEffect, useRef } from "react";
import * as THREE from "three";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import type { FC } from "../types";

/** Keyframes the camera flies through as the page scrolls: [lat, lon, distance]. */
export const STAGES: [number, number, number][] = [
  [18, 60, 3.6], // hero: whole subcontinent, slightly west
  [30.5, 75.5, 1.75], // Punjab / Haryana: crop fires
  [28.6, 77.2, 1.5], // Delhi: where the smoke lands
  [25.5, 74.5, 1.7], // Aravallis: mining
  [21, 80, 2.35], // every district
];

export interface District {
  id: string; name: string; state: string; pm25: number; p10: number; p90: number;
  cigarettes_per_day: number; naqi_category: string; who_multiple: number;
  has_monitor: boolean; n_monitors: number; nearest_monitor: string | null; nearest_monitor_km: number | null;
  lat: number; lon: number;
  /** polygons -> rings -> [lon, lat] */
  polys: number[][][][]; bbox: [number, number, number, number];
}

/** Flatten the GeoJSON into a list with centroids and bounding boxes for picking. */
export function indexDistricts(fc: FC | null): District[] {
  if (!fc) return [];
  const out: District[] = [];
  for (const f of fc.features) {
    const g = f.geometry as GeoJSON.Polygon | GeoJSON.MultiPolygon;
    if (!g || (g.type !== "Polygon" && g.type !== "MultiPolygon")) continue;
    const polys = (g.type === "Polygon" ? [g.coordinates] : g.coordinates) as number[][][][];
    let x0 = 180, y0 = 90, x1 = -180, y1 = -90, best = polys[0][0], bestN = 0;
    for (const p of polys) {
      for (const [x, y] of p[0]) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
      if (p[0].length > bestN) { bestN = p[0].length; best = p[0]; }
    }
    let cx = 0, cy = 0;
    for (const [x, y] of best) { cx += x; cy += y; }
    const pr = (f.properties ?? {}) as Record<string, unknown>;
    out.push({ ...(pr as unknown as District), lat: cy / best.length, lon: cx / best.length, polys, bbox: [x0, y0, x1, y1] });
  }
  return out;
}

function inRing(x: number, y: number, r: number[][]) {
  let c = false;
  for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
    const [xi, yi] = r[i], [xj, yj] = r[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
}
function pick(items: District[], lat: number, lon: number): District | null {
  for (const d of items) {
    const [x0, y0, x1, y1] = d.bbox;
    if (lon < x0 || lon > x1 || lat < y0 || lat > y1) continue;
    for (const p of d.polys) if (inRing(lon, lat, p[0]) && !p.slice(1).some((h) => inRing(lon, lat, h))) return d;
  }
  return null;
}

const FIRES: [number, number][] = [
  [30.2, 75.0], [30.5, 75.6], [30.0, 74.9], [31.0, 75.4], [30.8, 76.1], [29.9, 75.7], [30.4, 74.6],
  [29.6, 76.0], [29.3, 75.5], [30.1, 76.4], [31.3, 74.7], [30.7, 75.2], [29.8, 74.8], [30.3, 75.9],
];
const CITIES: [number, number][] = [
  [28.61, 77.21], [26.85, 80.95], [25.59, 85.14], [26.45, 80.33], [27.18, 78.01], [30.73, 76.78], [30.9, 75.86], [31.63, 74.87],
];
/** Illustrative plume paths for the landing animation (the Air Trace tab computes the real ones). */
const PLUMES: [number, number, number, number, number][] = [
  [30.3, 75.4, 28.61, 77.21, 0.05],
  [30.9, 75.9, 28.98, 77.7, 0.04],
  [29.7, 76.1, 26.85, 80.95, 0.09],
  [30.1, 74.8, 27.18, 78.01, 0.07],
];

const ll = (lat: number, lon: number, r = 1) => {
  const phi = THREE.MathUtils.degToRad(90 - lat), th = THREE.MathUtils.degToRad(lon + 180);
  return new THREE.Vector3(-r * Math.sin(phi) * Math.cos(th), r * Math.cos(phi), r * Math.sin(phi) * Math.sin(th));
};
const toLL = (v: THREE.Vector3) => {
  const n = v.clone().normalize();
  const lat = 90 - THREE.MathUtils.radToDeg(Math.acos(n.y));
  let lon = THREE.MathUtils.radToDeg(Math.atan2(n.z, -n.x)) - 180;
  if (lon < -180) lon += 360;
  return { lat, lon };
};

export function pmColor(v: number): [number, number, number] {
  const stops: [number, [number, number, number]][] = [
    [30, [70, 190, 120]], [60, [215, 215, 80]], [90, [245, 165, 50]], [120, [235, 100, 40]], [250, [190, 40, 45]], [400, [120, 20, 70]],
  ];
  if (v <= stops[0][0]) return stops[0][1];
  for (let i = 1; i < stops.length; i++) {
    if (v <= stops[i][0]) {
      const [a, ca] = stops[i - 1], [b, cb] = stops[i], t = (v - a) / (b - a);
      return ca.map((c, k) => c + (cb[k] - c) * t) as [number, number, number];
    }
  }
  return stops[stops.length - 1][1];
}

function paintIndia(items: District[]): THREE.CanvasTexture {
  const W = 4096, H = 2048, c = document.createElement("canvas");
  c.width = W; c.height = H;
  const g = c.getContext("2d")!;
  const X = (lon: number) => ((lon + 180) / 360) * W, Y = (lat: number) => ((90 - lat) / 180) * H;
  for (const d of items) {
    const [r, gg, b] = typeof d.pm25 === "number" ? pmColor(d.pm25) : [70, 90, 80];
    g.beginPath();
    for (const p of d.polys) for (const ring of p) ring.forEach(([lo, la], i) => (i ? g.lineTo(X(lo), Y(la)) : g.moveTo(X(lo), Y(la))));
    g.fillStyle = `rgb(${r},${gg},${b})`; g.fill("evenodd");
    g.strokeStyle = "rgba(255,255,255,.22)"; g.lineWidth = 0.8; g.stroke();
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8;
  return t;
}

const TRAIL = 16;
const NOISE = `
float h(vec3 p){ return fract(sin(dot(p,vec3(127.1,311.7,74.7)))*43758.5453); }
float n(vec3 p){ vec3 i=floor(p),f=fract(p); f=f*f*(3.-2.*f);
 return mix(mix(mix(h(i),h(i+vec3(1,0,0)),f.x),mix(h(i+vec3(0,1,0)),h(i+vec3(1,1,0)),f.x),f.y),
            mix(mix(h(i+vec3(0,0,1)),h(i+vec3(1,0,1)),f.x),mix(h(i+vec3(0,1,1)),h(i+vec3(1,1,1)),f.x),f.y),f.z); }
float fbm(vec3 p){ float a=.5,s=0.; for(int i=0;i<5;i++){ s+=a*n(p); p*=2.1; a*=.5; } return s; }`;
const EARTH_VS = `varying vec2 vUv; varying vec3 vN; varying vec3 vW; varying vec3 vPos;
void main(){ vUv=uv; vN=normalize(normalMatrix*normal); vW=normalize(mat3(modelMatrix)*normal); vPos=position; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }`;
const EARTH_FS = `uniform sampler2D map; uniform vec3 sunDir; uniform float time; uniform float revealAll;
uniform vec3 trail[${TRAIL}]; uniform float trailW[${TRAIL}];
varying vec2 vUv; varying vec3 vN; varying vec3 vW; varying vec3 vPos;
${NOISE}
void main(){
  vec3 p=normalize(vPos); float t=fbm(p*3.2);
  float landM=smoothstep(.5,.56,t);
  vec3 ocean=mix(vec3(.015,.06,.12),vec3(.03,.13,.2),fbm(p*9.));
  vec3 land=mix(vec3(.09,.13,.07),vec3(.2,.17,.1),fbm(p*7.));
  vec3 base=mix(ocean,land,landM);
  float d=max(dot(normalize(vW),sunDir),0.);
  vec4 m=texture2D(map,vUv);
  float lit=.42+.75*d;
  // liquid cursor lens: a trail of soft, noisy blobs that reveal the PM2.5 layer
  float wob=(fbm(p*60.+vec3(time*.6))-.5)*.035;
  float mask=0.;
  for(int i=0;i<${TRAIL};i++){
    float r=.15*trailW[i];
    mask=max(mask,smoothstep(r,r*.35,distance(p,trail[i])+wob));
  }
  float rev=max(revealAll,mask);
  float edge=smoothstep(.15,.5,mask)*smoothstep(.95,.55,mask)*(1.-revealAll);
  vec3 natural=mix(vec3(.16,.18,.1),vec3(.26,.22,.14),fbm(p*24.))*lit*1.1 + vec3(dot(m.rgb,vec3(.33)))*.05;
  vec3 data=m.rgb*(.72+.3*d);
  vec3 india=mix(natural,data,rev)+vec3(1.05,.5,.18)*edge*m.a*.75;
  vec3 col=mix(base*lit, india, m.a);
  vec3 R=reflect(-normalize((viewMatrix*vec4(sunDir,0.)).xyz),normalize(vN));
  col+=vec3(.45,.6,.7)*pow(max(R.z,0.),140.)*(1.-m.a)*(1.-landM)*.16;
  float rim=pow(1.-max(dot(normalize(vN),vec3(0.,0.,1.)),0.),3.); col+=vec3(.15,.42,.65)*rim*.55;
  gl_FragColor=linearToOutputTexel(vec4(col,1.)); }`;
const CLOUD_FS = `uniform vec3 sunDir; uniform float time; varying vec2 vUv; varying vec3 vN; varying vec3 vW; varying vec3 vPos;
${NOISE}
void main(){
  vec3 p=normalize(vPos);
  float c=fbm(p*4.5+vec3(time*.012,0.,time*.008));
  float a=smoothstep(.55,.78,c)*.5;
  float lat=degrees(asin(p.y)); float lon=degrees(atan(p.z,-p.x))-180.; if(lon<-180.) lon+=360.;
  float india=step(6.,lat)*step(lat,37.)*step(68.,lon)*step(lon,98.);
  a*=mix(1.,.15,india);
  float d=max(dot(normalize(vW),sunDir),0.);
  gl_FragColor=linearToOutputTexel(vec4(vec3(.85,.9,.95)*(.35+.75*d),a)); }`;
const ATMO_VS = `varying vec3 vN; varying vec3 vW; void main(){ vN=normalize(normalMatrix*normal); vW=normalize(mat3(modelMatrix)*normal); gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }`;
const ATMO_FS = `varying vec3 vN; varying vec3 vW; uniform vec3 sunDir;
void main(){ float i=pow(.72-dot(normalize(vN),vec3(0.,0.,1.)),3.); float s=.5+.5*clamp(dot(normalize(vW),sunDir)+.4,0.,1.);
 gl_FragColor=linearToOutputTexel(vec4(.3,.6,.95,1.)*i*s*1.25); }`;

function glowTex(inner: string, mid: string, outer: string) {
  const c = document.createElement("canvas"); c.width = c.height = 64; const g = c.getContext("2d")!;
  const gr = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  gr.addColorStop(0, inner); gr.addColorStop(0.35, mid); gr.addColorStop(1, outer);
  g.fillStyle = gr; g.fillRect(0, 0, 64, 64);
  return new THREE.CanvasTexture(c);
}

export interface GlobeProps {
  districts: District[];
  progress: React.MutableRefObject<number>;
  focus: React.MutableRefObject<District | null>;
  hud: React.MutableRefObject<HTMLDivElement | null>;
  onHover: (d: District | null, x: number, y: number) => void;
  onSelect: (d: District | null, x: number, y: number) => void;
  onReady: () => void;
}

export default function Globe3D({ districts, progress, focus, hud, onHover, onSelect, onReady }: GlobeProps) {
  const host = useRef<HTMLDivElement>(null);
  const setData = useRef<(items: District[]) => void>(() => {});
  const cbs = useRef({ onHover, onSelect, onReady });
  cbs.current = { onHover, onSelect, onReady };

  useEffect(() => { setData.current(districts); }, [districts]);

  useEffect(() => {
    const el = host.current!;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x05090d);
    const cam = new THREE.PerspectiveCamera(35, 1, 0.02, 200);
    scene.add(cam);
    const sun = new THREE.Vector3(-0.5, 0.45, 0.8).normalize();

    const composer = new EffectComposer(renderer);
    composer.addPass(new RenderPass(scene, cam));
    composer.addPass(new UnrealBloomPass(new THREE.Vector2(256, 256), 0.45, 0.5, 0.98));
    composer.addPass(new OutputPass());

    const earth = new THREE.Group(); scene.add(earth);
    const tmpQ0 = new THREE.Quaternion();
    const trail = Array.from({ length: TRAIL }, () => new THREE.Vector3(0, 0, 0));
    const trailW = new Array(TRAIL).fill(0);
    const mat = new THREE.ShaderMaterial({
      vertexShader: EARTH_VS, fragmentShader: EARTH_FS,
      uniforms: { map: { value: paintIndia([]) }, sunDir: { value: sun }, time: { value: 0 }, revealAll: { value: 0 }, trail: { value: trail }, trailW: { value: trailW } },
    });
    earth.add(new THREE.Mesh(new THREE.SphereGeometry(1, 160, 160), mat));
    const cloudMat = new THREE.ShaderMaterial({ vertexShader: EARTH_VS, fragmentShader: CLOUD_FS, uniforms: { sunDir: { value: sun }, time: { value: 0 } }, transparent: true, depthWrite: false });
    const clouds = new THREE.Mesh(new THREE.SphereGeometry(1.012, 128, 128), cloudMat);
    earth.add(clouds);
    scene.add(new THREE.Mesh(new THREE.SphereGeometry(1.15, 96, 96),
      new THREE.ShaderMaterial({ vertexShader: ATMO_VS, fragmentShader: ATMO_FS, uniforms: { sunDir: { value: sun } }, side: THREE.BackSide, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false })));

    const key = new THREE.DirectionalLight(0xffffff, 2.2); scene.add(key);
    scene.add(new THREE.AmbientLight(0xffffff, 0.9));

    for (const [count, size, r0] of [[2200, 0.07, 30], [500, 0.16, 45]] as const) {
      const sp = new Float32Array(count * 3);
      for (let i = 0; i < count; i++) { const v = new THREE.Vector3().randomDirection().multiplyScalar(r0 + Math.random() * 25); sp.set([v.x, v.y, v.z], i * 3); }
      const sg = new THREE.BufferGeometry(); sg.setAttribute("position", new THREE.BufferAttribute(sp, 3));
      scene.add(new THREE.Points(sg, new THREE.PointsMaterial({ color: 0xcfe3ff, size, sizeAttenuation: true, transparent: true, opacity: 0.85, depthWrite: false })));
    }

    // hyperspace tunnel: streaks in camera space that fade as the intro lands
    const WN = 700, wpos = new Float32Array(WN * 6), wseed = new Float32Array(WN * 3);
    for (let i = 0; i < WN; i++) {
      const a = Math.random() * Math.PI * 2, r = 0.6 + Math.random() * 5;
      wseed.set([Math.cos(a) * r, Math.sin(a) * r, -2 - Math.random() * 60], i * 3);
    }
    const warpGeo = new THREE.BufferGeometry(); warpGeo.setAttribute("position", new THREE.BufferAttribute(wpos, 3));
    const warpMat = new THREE.LineBasicMaterial({ color: new THREE.Color(1.6, 2.0, 2.8), transparent: true, blending: THREE.AdditiveBlending, depthWrite: false });
    const warp = new THREE.LineSegments(warpGeo, warpMat); warp.frustumCulled = false; cam.add(warp);

    const rings: THREE.Mesh[] = [];
    for (const [la, lo] of CITIES) {
      const m = new THREE.Mesh(new THREE.CircleGeometry(0.0028, 24), new THREE.MeshBasicMaterial({ color: 0xfff3dc, side: THREE.DoubleSide }));
      m.position.copy(ll(la, lo, 1.0032)); m.lookAt(m.position.clone().multiplyScalar(2)); earth.add(m);
      const ring = new THREE.Mesh(new THREE.RingGeometry(0.0045, 0.0052, 48), new THREE.MeshBasicMaterial({ color: 0xffe2b8, transparent: true, opacity: 0.5, side: THREE.DoubleSide, depthWrite: false }));
      ring.position.copy(m.position); ring.lookAt(m.position.clone().multiplyScalar(2)); earth.add(ring); rings.push(ring);
    }

    // fires: small flat "thermal pixels" like FIRMS detections, scattered around each cluster, over a soft heat haze
    let rs = 7; const rnd = () => ((rs = (rs * 16807) % 2147483647) / 2147483647);
    const PIX = 90, pixGeo = new THREE.PlaneGeometry(1, 1);
    const pixMat = new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.95, depthWrite: false, side: THREE.DoubleSide });
    const firePix = new THREE.InstancedMesh(pixGeo, pixMat, PIX);
    const pixPhase: number[] = [], pixHeat: number[] = [];
    const pixCol = new THREE.Color();
    for (let q = 0; q < PIX; q++) {
      const [la, lo] = FIRES[q % FIRES.length];
      const p = ll(la + (rnd() - 0.5) * 0.9, lo + (rnd() - 0.5) * 0.9, 1.0028), nrm = p.clone().normalize();
      const sz = 0.0016 + rnd() * 0.0018;
      tmpQ0.setFromUnitVectors(new THREE.Vector3(0, 0, 1), nrm);
      firePix.setMatrixAt(q, new THREE.Matrix4().compose(p, tmpQ0, new THREE.Vector3(sz, sz, 1)));
      const heat = rnd(); pixHeat.push(heat); pixPhase.push(rnd() * 10);
      firePix.setColorAt(q, pixCol.setRGB(0.9, 0.12 + heat * 0.3, 0.03));
    }
    earth.add(firePix);
    const hazeTex = glowTex("rgba(150,30,10,.6)", "rgba(130,30,10,.28)", "rgba(110,25,10,0)");
    const hazeMat = new THREE.MeshBasicMaterial({ map: hazeTex, transparent: true, depthWrite: false, opacity: 0.5 });
    const haze = new THREE.Mesh(new THREE.CircleGeometry(0.03, 48), hazeMat);
    haze.position.copy(ll(30.25, 75.4, 1.0024)); haze.lookAt(haze.position.clone().multiplyScalar(2)); earth.add(haze);

    const curves = PLUMES.map(([a, b, c, d, lift]) => {
      const from = ll(a, b, 1.004), to = ll(c, d, 1.004);
      const mid = from.clone().add(to).multiplyScalar(0.5).normalize().multiplyScalar(1 + lift);
      return new THREE.QuadraticBezierCurve3(from, mid, to);
    });
    curves.forEach((cv) => earth.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(cv.getPoints(80)),
      new THREE.LineBasicMaterial({ color: 0xff9a4d, transparent: true, opacity: 0.22 }))));
    const N = 1400;
    const seed = new Float32Array(N * 4).map(() => Math.random());
    const pos = new Float32Array(N * 3), disp = new Float32Array(N * 3);
    const smokeGeo = new THREE.BufferGeometry(); smokeGeo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    const smoke = new THREE.Points(smokeGeo, new THREE.PointsMaterial({ map: glowTex("rgba(170,140,115,.5)", "rgba(150,125,105,.2)", "rgba(150,125,105,0)"),
      size: 0.009, transparent: true, opacity: 0.22, depthWrite: false, sizeAttenuation: true }));
    smoke.frustumCulled = false; earth.add(smoke);
    const TS = 24;
    const comets = curves.flatMap((cv, ci) => [0, 1].map((k) => {
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(TS * 3), 3));
      const c = new Float32Array(TS * 3);
      for (let q = 0; q < TS; q++) { const f = Math.pow(q / (TS - 1), 2); c.set([1 * f, 0.62 * f, 0.3 * f], q * 3); } // tail fades to black (= invisible when added)
      g.setAttribute("color", new THREE.BufferAttribute(c, 3));
      const line = new THREE.Line(g, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false }));
      line.frustumCulled = false; earth.add(line); return { line, cv, off: k / 2 + ci * 0.21 };
    }));

    // click shockwave
    const shock = new THREE.Mesh(new THREE.RingGeometry(0.93, 1, 64), new THREE.MeshBasicMaterial({ color: new THREE.Color(1, 0.7, 0.4), transparent: true, side: THREE.DoubleSide, depthWrite: false, blending: THREE.AdditiveBlending }));
    shock.visible = false; earth.add(shock);
    let shockT = -1; const shockC = new THREE.Vector3();

    let items: District[] = [];
    let spikes: THREE.InstancedMesh | null = null;
    let spikeGrow = -1;
    const spikeGeo = new THREE.CylinderGeometry(1, 1, 1, 8).translate(0, 0.5, 0);
    const spikeMat = new THREE.MeshLambertMaterial({ transparent: true, opacity: 0.95, emissive: 0x111111 });
    const up = new THREE.Vector3(0, 1, 0), tmpM = new THREE.Matrix4(), tmpQ = new THREE.Quaternion(), tmpS = new THREE.Vector3(), tmpP = new THREE.Vector3();
    const layoutSpikes = (g: number) => {
      if (!spikes) return;
      items.forEach((d, i) => {
        const n = ll(d.lat, d.lon, 1).normalize();
        tmpP.copy(n).multiplyScalar(1.001); tmpQ.setFromUnitVectors(up, n);
        // stagger: southern districts rise first, so the columns sweep north like a wave
        const lag = THREE.MathUtils.clamp((d.lat - 8) / 30, 0, 1) * 0.5;
        const gi = THREE.MathUtils.clamp((g - lag) / 0.5, 0, 1), ge = 1 - Math.pow(1 - gi, 3);
        const h = (0.012 + Math.min(d.pm25 ?? 0, 300) / 300 * 0.2) * ge;
        tmpS.set(0.0034, Math.max(h, 1e-5), 0.0034);
        spikes!.setMatrixAt(i, tmpM.compose(tmpP, tmpQ, tmpS));
      });
      spikes.instanceMatrix.needsUpdate = true;
      spikes.visible = g > 0.001;
    };
    const outline = (d: District, color: THREE.Color, r: number) => {
      const g = new THREE.Group();
      for (const p of d.polys) g.add(new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(p[0].map(([lo, la]) => ll(la, lo, r))), new THREE.LineBasicMaterial({ color, transparent: true, depthWrite: false })));
      earth.add(g); return g;
    };
    const drop = (g: THREE.Group | null) => { if (!g) return; earth.remove(g); g.traverse((o) => { const l = o as THREE.Line; l.geometry?.dispose(); (l.material as THREE.Material | undefined)?.dispose(); }); };
    let hoverLine: THREE.Group | null = null, hoverId: string | null = null;
    let selLine: THREE.Group | null = null, selId: string | null = null;
    const selRing = new THREE.Mesh(new THREE.RingGeometry(0.008, 0.0095, 48), new THREE.MeshBasicMaterial({ color: new THREE.Color(1, 0.65, 0.3), transparent: true, side: THREE.DoubleSide, depthWrite: false }));
    selRing.visible = false; earth.add(selRing);

    setData.current = (list: District[]) => {
      items = list;
      const old = mat.uniforms.map.value as THREE.Texture;
      mat.uniforms.map.value = paintIndia(list); old.dispose();
      if (spikes) { earth.remove(spikes); spikes.dispose(); }
      if (!list.length) { spikes = null; return; }
      spikes = new THREE.InstancedMesh(spikeGeo, spikeMat, list.length);
      const col = new THREE.Color();
      list.forEach((d, i) => { const [r, g, b] = pmColor(d.pm25 ?? 0); spikes!.setColorAt(i, col.setRGB(r / 255, g / 255, b / 255, THREE.SRGBColorSpace)); });
      earth.add(spikes); spikeGrow = -1;
    };

    // ---- interaction ----
    const ndc = new THREE.Vector2(), mouse = new THREE.Vector2();
    const ray = new THREE.Raycaster(), globe = new THREE.Sphere(new THREE.Vector3(), 1), hit = new THREE.Vector3();
    const cursorHit = new THREE.Vector3(); let cursorOn = 0, lastUserMove = -1e9, trailIdx = 0;
    let needPick = false, client = { x: 0, y: 0 };
    let down: { x: number; y: number; moved: number } | null = null, lastDrag = -1e9;
    let offLat = 0, offLon = 0, vLat = 0, vLon = 0;
    const canvas = renderer.domElement;
    canvas.style.cursor = "grab"; canvas.style.touchAction = "pan-y";
    const hitAt = (cx: number, cy: number) => {
      const r = canvas.getBoundingClientRect();
      ndc.set(((cx - r.left) / r.width) * 2 - 1, -((cy - r.top) / r.height) * 2 + 1);
      ray.setFromCamera(ndc, cam);
      return ray.ray.intersectSphere(globe, hit) ? hit : null;
    };
    const pushTrail = (v: THREE.Vector3, w = 1) => { trail[trailIdx].copy(v).normalize(); trailW[trailIdx] = w; trailIdx = (trailIdx + 1) % TRAIL; };
    const onDown = (e: PointerEvent) => { down = { x: e.clientX, y: e.clientY, moved: 0 }; canvas.style.cursor = "grabbing"; };
    const onMove = (e: PointerEvent) => {
      mouse.set((e.clientX / innerWidth) * 2 - 1, (e.clientY / innerHeight) * 2 - 1);
      if (down) {
        const dx = e.clientX - down.x, dy = e.clientY - down.y; down.moved += Math.abs(dx) + Math.abs(dy);
        down.x = e.clientX; down.y = e.clientY;
        const s = 0.12 * (cur.d - 0.9);
        vLon = -dx * s; vLat = dy * s; offLon += vLon; offLat = THREE.MathUtils.clamp(offLat + vLat, -50, 50);
        lastDrag = performance.now();
      } else if (e.target === canvas) { needPick = true; client = { x: e.clientX, y: e.clientY }; }
      else { cursorOn = 0; if (hoverId) { hoverId = null; drop(hoverLine); hoverLine = null; cbs.current.onHover(null, 0, 0); } }
    };
    const onUp = (e: PointerEvent) => {
      if (down && down.moved < 6 && e.target === canvas) {
        const h = hitAt(e.clientX, e.clientY);
        if (h) {
          shockC.copy(h).normalize(); shockT = 0; shock.visible = true;
          shock.position.copy(shockC).multiplyScalar(1.004); shock.lookAt(shockC.clone().multiplyScalar(2));
          const { lat, lon } = toLL(h);
          cbs.current.onSelect(pick(items, lat, lon), e.clientX, e.clientY);
        } else cbs.current.onSelect(null, e.clientX, e.clientY);
      }
      down = null; canvas.style.cursor = hoverId ? "pointer" : "grab";
    };
    canvas.addEventListener("pointerdown", onDown);
    addEventListener("pointermove", onMove);
    addEventListener("pointerup", onUp);
    const onLeave = () => { cursorOn = 0; if (hoverId) { hoverId = null; drop(hoverLine); hoverLine = null; } cbs.current.onHover(null, 0, 0); };
    canvas.addEventListener("pointerleave", onLeave);

    const resize = () => {
      const w = el.clientWidth, h = el.clientHeight;
      renderer.setSize(w, h); composer.setSize(w, h); composer.setPixelRatio(Math.min(devicePixelRatio, 2));
      cam.aspect = w / h; cam.updateProjectionMatrix();
    };
    resize(); const ro = new ResizeObserver(resize); ro.observe(el);

    const cur = { lat: STAGES[0][0], lon: STAGES[0][1] - 25, d: STAGES[0][2] };
    let raf = 0, frameN = 0, readySent = false, prev = performance.now();
    const t0 = performance.now();
    const ghost = new THREE.Vector3();
    const frame = () => {
      raf = requestAnimationFrame(frame);
      const now = performance.now(), t = (now - t0) / 1000, dt = Math.min((now - prev) / 1000, 0.05); prev = now;
      const sp = Math.min(Math.max(progress.current, 0), 1) * (STAGES.length - 1);
      const i = Math.min(Math.floor(sp), STAGES.length - 2), f = sp - i, e = f * f * (3 - 2 * f);
      const a = STAGES[i], b = STAGES[i + 1];
      const fo = focus.current;
      const tg = fo ? { lat: fo.lat - 4, lon: fo.lon, d: 1.85 } : { lat: a[0] + (b[0] - a[0]) * e, lon: a[1] + (b[1] - a[1]) * e, d: a[2] + (b[2] - a[2]) * e };
      const intro = reduce ? 1 : Math.min(t / 2.8, 1), ie = 1 - Math.pow(1 - intro, 3);
      const k = reduce ? 1 : 0.06;
      cur.lat += (tg.lat - cur.lat) * k; cur.lon += (tg.lon - cur.lon) * k; cur.d += (tg.d - cur.d) * k;
      if (!down) {
        offLon += vLon; offLat += vLat; vLon *= 0.92; vLat *= 0.92;
        if (now - lastDrag > 2500 || fo) { offLon *= 0.965; offLat *= 0.965; }
      }
      const idle = reduce || fo ? 0 : progress.current < 0.02 ? Math.sin(t * 0.12) * 5 : 0;
      const camLat = THREE.MathUtils.clamp(cur.lat + offLat + mouse.y * -2, -80, 80), camLon = cur.lon + offLon + idle + mouse.x * 2.5;
      const dist = cur.d * (1 + 4.5 * (1 - ie));
      const dir = ll(camLat, camLon, 1).normalize();
      cam.position.copy(dir).multiplyScalar(dist); cam.up.set(0, 1, 0); cam.lookAt(0, 0, 0);
      sun.copy(dir).add(new THREE.Vector3(-0.8, 0.55, 0)).normalize();
      key.position.copy(sun).multiplyScalar(10);
      cloudMat.uniforms.time.value = t; mat.uniforms.time.value = t; clouds.rotation.y = t * 0.004;

      // warp streaks
      const speed = (1 - ie) * 90;
      warp.visible = ie < 0.995; warpMat.opacity = Math.min(1, (1 - ie) * 1.6);
      if (warp.visible) {
        for (let w = 0; w < WN; w++) {
          let z = wseed[w * 3 + 2] + speed * dt; if (z > -1) z = -62; wseed[w * 3 + 2] = z;
          const x = wseed[w * 3], y = wseed[w * 3 + 1], len = 0.2 + speed * 0.06;
          wpos.set([x, y, z, x, y, z - len], w * 6);
        }
        warpGeo.attributes.position.needsUpdate = true;
      }

      // liquid lens: fade the trail; reveal everything once the user scrolls past the hero
      for (let q = 0; q < TRAIL; q++) trailW[q] *= 0.975;
      mat.uniforms.revealAll.value = THREE.MathUtils.smoothstep(sp, 0.25, 0.85);
      if (!reduce && intro >= 1 && now - lastUserMove > 3500 && sp < 0.3 && frameN % 3 === 0) {
        // nobody is touching it: a phantom cursor sweeps India so the reveal shows itself
        const u = t * 0.35;
        ghost.copy(ll(22 + Math.sin(u * 1.3) * 7, 79 + Math.sin(u) * 8, 1));
        pushTrail(ghost, 0.85);
      }

      for (let q = 0; q < PIX; q++) {
        const fl = 0.55 + 0.45 * Math.sin(t * (3 + pixHeat[q] * 4) + pixPhase[q]) * Math.sin(t * 1.7 + pixPhase[q] * 2);
        const hq = pixHeat[q];
        // embers: flicker between deep red and hot orange
        firePix.setColorAt(q, pixCol.setRGB(0.55 + 0.45 * fl, 0.06 + (0.1 + hq * 0.32) * fl, 0.02 + 0.05 * fl * hq));
      }
      firePix.instanceColor!.needsUpdate = true;
      hazeMat.opacity = 0.42 + 0.1 * Math.sin(t * 1.3);
      rings.forEach((r, j) => { const ph = (t * 0.55 + j * 0.37) % 1; r.scale.setScalar(1 + ph * 2.6); (r.material as THREE.MeshBasicMaterial).opacity = 0.7 * (1 - ph); });

      // smoke particles: drift along plumes, scatter away from the cursor and from click shockwaves
      const shockR = shockT >= 0 ? shockT * 0.35 : -1;
      for (let n = 0; n < N; n++) {
        const cv = curves[n % curves.length], life = (t * 0.06 + seed[n * 4]) % 1, pt = cv.getPoint(life);
        const spread = 0.006 + life * 0.032;
        let x = pt.x + (seed[n * 4 + 1] - 0.5) * spread + Math.sin(t * 0.7 + n) * 0.0015;
        let y = pt.y + (seed[n * 4 + 2] - 0.5) * spread;
        let z = pt.z + (seed[n * 4 + 3] - 0.5) * spread;
        let dx = disp[n * 3], dy = disp[n * 3 + 1], dz = disp[n * 3 + 2];
        if (cursorOn > 0.01) {
          const ux = x - cursorHit.x, uy = y - cursorHit.y, uz = z - cursorHit.z, dd = Math.hypot(ux, uy, uz);
          if (dd < 0.07 && dd > 1e-5) { const push = (0.07 - dd) * 0.35 * cursorOn / dd; dx += ux * push; dy += uy * push; dz += uz * push; }
        }
        if (shockR > 0) {
          const ux = x - shockC.x, uy = y - shockC.y, uz = z - shockC.z, dd = Math.hypot(ux, uy, uz);
          if (Math.abs(dd - shockR) < 0.03 && dd > 1e-5) { const push = 0.012 / dd; dx += ux * push; dy += uy * push; dz += uz * push; }
        }
        dx *= 0.94; dy *= 0.94; dz *= 0.94;
        disp[n * 3] = dx; disp[n * 3 + 1] = dy; disp[n * 3 + 2] = dz;
        x += dx; y += dy; z += dz;
        pos[n * 3] = x; pos[n * 3 + 1] = y; pos[n * 3 + 2] = z;
      }
      smokeGeo.attributes.position.needsUpdate = true;
      comets.forEach(({ line, cv, off }) => {
        const u = (t * 0.1 + off) % 1, arr = line.geometry.attributes.position.array as Float32Array, len = 0.16;
        for (let q = 0; q < TS; q++) { const v = cv.getPoint(Math.max(0, Math.min(1, u - len + (q / (TS - 1)) * len))); arr[q * 3] = v.x; arr[q * 3 + 1] = v.y; arr[q * 3 + 2] = v.z; }
        line.geometry.attributes.position.needsUpdate = true;
        (line.material as THREE.LineBasicMaterial).opacity = Math.sin(Math.PI * u);
      });
      if (shockT >= 0) {
        shockT += dt; const r = 0.005 + shockT * 0.35; shock.scale.setScalar(r);
        (shock.material as THREE.MeshBasicMaterial).opacity = Math.max(0, 1 - shockT / 0.7);
        if (shockT > 0.7) { shockT = -1; shock.visible = false; }
      }

      const gTarget = THREE.MathUtils.smoothstep(sp, 3.15, 3.85);
      const g = spikeGrow < 0 ? gTarget : spikeGrow + (gTarget - spikeGrow) * 0.05;
      if (Math.abs(g - spikeGrow) > 0.0005) { spikeGrow = g; layoutSpikes(g); }

      if (needPick && !down) {
        needPick = false;
        const h = hitAt(client.x, client.y);
        let d: District | null = null;
        if (h) {
          cursorHit.copy(h).normalize().multiplyScalar(1.004); cursorOn = 1; lastUserMove = now; pushTrail(h);
          const { lat, lon } = toLL(h); d = pick(items, lat, lon);
        } else cursorOn = 0;
        if ((d?.id ?? null) !== hoverId) {
          drop(hoverLine); hoverLine = null; hoverId = d?.id ?? null;
          if (d) hoverLine = outline(d, new THREE.Color(1.15, 1.15, 1.15), 1.0025);
          canvas.style.cursor = d ? "pointer" : "grab";
        }
        cbs.current.onHover(d, client.x, client.y);
      }
      if ((fo?.id ?? null) !== selId) {
        drop(selLine); selLine = null; selId = fo?.id ?? null;
        if (fo) { selLine = outline(fo, new THREE.Color(1.2, 0.7, 0.3), 1.003); selRing.position.copy(ll(fo.lat, fo.lon, 1.004)); selRing.lookAt(selRing.position.clone().multiplyScalar(2)); }
        selRing.visible = !!fo;
      }
      if (fo) { const ph = (t * 0.8) % 1; selRing.scale.setScalar(1 + ph * 2.2); (selRing.material as THREE.MeshBasicMaterial).opacity = 0.8 * (1 - ph); }

      if (hud.current && frameN % 6 === 0) {
        const ns = camLat >= 0 ? "N" : "S", L = ((camLon + 540) % 360) - 180, ew = L >= 0 ? "E" : "W";
        hud.current.textContent = `LAT ${Math.abs(camLat).toFixed(2)}°${ns}  ·  LON ${Math.abs(L).toFixed(2)}°${ew}  ·  ALT ${Math.round((dist - 1) * 6371).toLocaleString()} km`;
      }
      frameN++;
      composer.render();
      if (!readySent && t > 0.3) { readySent = true; cbs.current.onReady(); }
    };
    frame();
    return () => {
      cancelAnimationFrame(raf); ro.disconnect();
      canvas.removeEventListener("pointerdown", onDown); canvas.removeEventListener("pointerleave", onLeave);
      removeEventListener("pointermove", onMove); removeEventListener("pointerup", onUp);
      scene.traverse((o) => { const m = o as THREE.Mesh; m.geometry?.dispose(); const mm = m.material as THREE.Material | THREE.Material[] | undefined; (Array.isArray(mm) ? mm : mm ? [mm] : []).forEach((x) => x.dispose()); });
      composer.dispose(); renderer.dispose(); el.removeChild(canvas);
    };
  }, [progress, focus, hud]);

  return <div ref={host} className="globe3d" />;
}
