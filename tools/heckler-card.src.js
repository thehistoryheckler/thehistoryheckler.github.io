// Meet the Heckler: a subtle Three.js "card" scene. The approved logo figure is staged flat on a plane, with a faint
// ink shadow behind it; nothing is redrawn, deformed or animated inside the drawing, so his face (and mouth) never moves.
// Motion: still by default; a small eased tilt toward the pointer, and a polite half-turn when selected, then stillness.
// prefers-reduced-motion or no WebGL: the static drawing stays and nothing animates.
import { Scene, OrthographicCamera, WebGLRenderer, PlaneGeometry, MeshBasicMaterial, Mesh, Group, TextureLoader, SRGBColorSpace, Color } from 'three';

const stage = document.querySelector('[data-heckler-stage]');
const reduce = window.matchMedia('(prefers-reduced-motion: reduce)');

function webglOK() {
  try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2') || c.getContext('webgl')); } catch (e) { return false; }
}

if (stage && !reduce.matches && webglOK()) {
  new TextureLoader().loadAsync(stage.dataset.base + 'heckler-figure.webp').then((t) => {
    t.colorSpace = SRGBColorSpace; t.anisotropy = 4; build(t);
  }).catch(() => { /* keep the static fallback */ });
}

function build(tex) {
  const W = stage.clientWidth, H = stage.clientHeight;
  const renderer = new WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(W, H);
  renderer.domElement.setAttribute('aria-hidden', 'true');
  const scene = new Scene();
  const cam = new OrthographicCamera(-W / H, W / H, 1, -1, 0.1, 10);
  cam.position.z = 5;

  const h = 1.42, w = h * tex.image.width / tex.image.height;
  const rig = new Group();
  scene.add(rig);
  const shadow = new Mesh(new PlaneGeometry(w, h), new MeshBasicMaterial({ map: tex, transparent: true, color: new Color(0x1d1815), opacity: 0.10, depthWrite: false }));
  shadow.position.set(0.035, -0.04, -0.2);
  rig.add(shadow);
  rig.add(new Mesh(new PlaneGeometry(w, h), new MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false })));
  rig.position.y = -0.02;

  const fallback = stage.querySelector('img.fallback');
  stage.appendChild(renderer.domElement);
  if (fallback) fallback.hidden = true;

  let tx = 0, ty = 0, rx = 0, ry = 0, turnUntil = 0, turnDir = 1;
  let running = true, last = 0;

  stage.addEventListener('pointermove', (e) => {
    const r = stage.getBoundingClientRect();
    tx = ((e.clientX - r.left) / r.width - 0.5) * 2;
    ty = ((e.clientY - r.top) / r.height - 0.5) * 2;
  });
  stage.addEventListener('pointerleave', () => { tx = 0; ty = 0; });
  const react = () => { turnDir = -turnDir; turnUntil = performance.now() + 1400; if (running) requestAnimationFrame(tick); };
  stage.addEventListener('click', react);
  stage.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); react(); } });

  new IntersectionObserver((es) => { running = es[0].isIntersecting; if (running) requestAnimationFrame(tick); }).observe(stage);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && running) requestAnimationFrame(tick); });
  reduce.addEventListener('change', () => { if (reduce.matches) { running = false; renderer.domElement.remove(); if (fallback) fallback.hidden = false; } });
  window.addEventListener('resize', () => {
    const W2 = stage.clientWidth, H2 = stage.clientHeight;
    cam.left = -W2 / H2; cam.right = W2 / H2; cam.updateProjectionMatrix(); renderer.setSize(W2, H2);
  });

  function tick(now) {
    if (!running || document.hidden) return;
    const dt = Math.min(0.05, (now - (last || now)) / 1000); last = now;
    const k = 1 - Math.exp(-dt * 4);
    const turn = now < turnUntil ? 0.16 * turnDir : 0;          // a polite half-turn to regard you, then back
    rx += (ty * 0.08 - rx) * k; ry += (tx * 0.09 + turn - ry) * k;
    rig.rotation.x = rx; rig.rotation.y = ry;
    shadow.position.x = 0.035 - ry * 0.12; shadow.position.y = -0.04 + rx * 0.12;
    renderer.render(scene, cam);
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
}
