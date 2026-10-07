import * as THREE from 'three';
import { SYMBOLS, COUNT, DURATION, HOLD, createTargets, capturePositions, seededRandom } from './geometry.js';

const canvas = document.querySelector('#particles');
const status = document.querySelector('#status');
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
const currencyButtons = [...document.querySelectorAll('[data-currency]')];
const playButton = document.querySelector('#play');
const rotateButton = document.querySelector('#rotate');
const hideButton = document.querySelector('#hide');
const params = new URLSearchParams(location.search);

let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'high-performance' });
} catch {
  status.className = 'error';
  status.textContent = '无法启动 WebGL，请在支持硬件加速的浏览器中打开预览。';
  document.querySelector('.controls').hidden = true;
}
if (renderer) start();

function start() {
  renderer.setClearColor(0x090a10, 0);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(38, 1, .1, 50);
  const targets = createTargets();
  let selected = Math.max(0, SYMBOLS.indexOf(params.get('currency')));
  const from = targets[selected].slice();
  const to = targets[selected].slice();
  const captured = new Float32Array(COUNT * 3);
  const metadata = new Float32Array(COUNT * 4);
  const random = seededRandom(913771);
  for (let i = 0; i < COUNT; i++) {
    metadata[i * 4] = .011 + random() ** 2 * .012;
    metadata[i * 4 + 1] = random() * Math.PI * 2;
    metadata[i * 4 + 2] = random() * .32;
    metadata[i * 4 + 3] = .52 + random() * .48;
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(from, 3).setUsage(THREE.DynamicDrawUsage));
  geometry.setAttribute('targetPosition', new THREE.BufferAttribute(to, 3).setUsage(THREE.DynamicDrawUsage));
  geometry.setAttribute('particleData', new THREE.BufferAttribute(metadata, 4));
  const uniforms = {
    uElapsed: { value: DURATION },
    uTime: { value: 0 },
    uViewport: { value: 1 },
    uMotion: { value: reducedMotion.matches ? 0 : 1 },
  };
  const material = new THREE.ShaderMaterial({
    uniforms,
    transparent: true,
    depthTest: true,
    depthWrite: false,
    blending: THREE.NormalBlending,
    vertexShader: `
      attribute vec3 targetPosition;
      attribute vec4 particleData;
      uniform float uElapsed;
      uniform float uTime;
      uniform float uViewport;
      uniform float uMotion;
      varying float vOpacity;
      varying float vDepth;
      void main() {
        float t = clamp((uElapsed - particleData.z) / ${(DURATION - .32).toFixed(2)}, 0.0, 1.0);
        float ease = t*t*t*(t*(t*6.0-15.0)+10.0);
        float arc = sin(t * 3.14159265);
        float phase = particleData.y;
        vec3 delta = targetPosition - position;
        float bend = sin(phase) * .18;
        vec3 p = mix(position, targetPosition, ease);
        p.x += -delta.y * arc * bend + cos(phase + t*4.0) * arc * .13;
        p.y += delta.x * arc * bend + sin(phase + t*4.0) * arc * .13;
        p.z += sin(phase + t*3.0) * arc * .78;
        p += vec3(sin(uTime*.65+phase), cos(uTime*.52+phase), sin(uTime*.4+phase)) * .009 * uMotion;
        vec4 view = modelViewMatrix * vec4(p, 1.0);
        gl_Position = projectionMatrix * view;
        gl_PointSize = clamp(particleData.x * uViewport / -view.z, 1.0, 9.0);
        vDepth = clamp((-view.z - 6.0) / 7.0, 0.0, 1.0);
        vOpacity = particleData.w;
      }
    `,
    fragmentShader: `
      varying float vOpacity;
      varying float vDepth;
      void main() {
        vec2 uv = gl_PointCoord * 2.0 - 1.0;
        float r2 = dot(uv, uv);
        if (r2 > 1.0) discard;
        float sphereZ = sqrt(max(0.0, 1.0 - r2));
        vec3 normal = normalize(vec3(uv, sphereZ));
        float light = .65 + .35 * max(0.0, dot(normal, normalize(vec3(-.4, .6, 1.0))));
        float edge = 1.0 - smoothstep(.62, 1.0, r2);
        vec3 color = mix(vec3(.91, .94, 1.0), vec3(.48, .57, .72), vDepth * .6);
        gl_FragColor = vec4(color * light, edge * vOpacity * (1.0 - vDepth*.28));
        #include <colorspace_fragment>
      }
    `,
  });
  const points = new THREE.Points(geometry, material);
  // Shader positions can exceed the CPU's initial bounds while morphing.
  points.frustumCulled = false;
  scene.add(points);
  let playing = !reducedMotion.matches;
  let rotating = !reducedMotion.matches;
  let manualMorph = false;
  let clock = 0, transitionStart = -DURATION, nextChange = HOLD;
  let lastFrame = 0, frameId = 0;
  let yaw = -.38, pitch = .12;
  let zoom = 1, distance = 10;
  let dragging = false, activePointer = null, pointerX = 0, pointerY = 0;
  let resumeRotationAt = 0, disposed = false, contextLost = false;
  let settlingUntil = 0;
  points.rotation.set(pitch, yaw, -.025);

  function updateControls() {
    currencyButtons.forEach((button, index) => button.setAttribute('aria-pressed', String(index === selected)));
    status.textContent = `当前货币：${SYMBOLS[selected]}。拖动可旋转三维视角。`;
    playButton.setAttribute('aria-pressed', String(playing));
    playButton.setAttribute('aria-label', playing ? '暂停动画' : '播放动画');
    playButton.title = playing ? '暂停动画' : '播放动画';
    playButton.innerHTML = playing
      ? '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M7 5v10M13 5v10"/></svg>'
      : '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="m7 5 8 5-8 5Z"/></svg>';
    rotateButton.setAttribute('aria-pressed', String(rotating));
    rotateButton.setAttribute('aria-label', rotating ? '关闭自动旋转' : '开启自动旋转');
  }

  function changeSymbol(index) {
    capturePositions(from, to, metadata, clock - transitionStart, captured);
    from.set(captured);
    to.set(targets[index]);
    if (reducedMotion.matches) from.set(to);
    geometry.attributes.position.needsUpdate = true;
    geometry.attributes.targetPosition.needsUpdate = true;
    selected = index;
    transitionStart = reducedMotion.matches ? clock - DURATION : clock;
    manualMorph = !playing && !reducedMotion.matches;
    uniforms.uElapsed.value = clock - transitionStart;
    nextChange = clock + DURATION + HOLD;
    updateControls(); wake();
  }

  function resize() {
    const width = innerWidth, height = innerHeight;
    renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    // Fit even the widest currency and its diagonal projection on narrow screens.
    distance = Math.max(10, 7.2 / camera.aspect);
    uniforms.uViewport.value = height * renderer.getPixelRatio() / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)));
    settlingUntil = performance.now() + 700;
    wake();
  }

  function frame(timestamp) {
    frameId = 0;
    if (disposed || contextLost || document.hidden) { lastFrame = 0; return; }
    const delta = lastFrame ? Math.min((timestamp - lastFrame) / 1000, .05) : 0;
    lastFrame = timestamp;
    if (playing || manualMorph) clock += delta;
    if (clock - transitionStart >= DURATION) manualMorph = false;
    if (playing && clock >= nextChange) changeSymbol((selected + 1) % SYMBOLS.length);
    uniforms.uElapsed.value = clock - transitionStart;
    uniforms.uTime.value = clock;
    if (playing && rotating && !dragging && timestamp >= resumeRotationAt) yaw += delta * .24;
    const damping = reducedMotion.matches ? 1 : 1 - Math.exp(-delta * 9);
    points.rotation.y += (yaw - points.rotation.y) * damping;
    points.rotation.x += (pitch - points.rotation.x) * damping;
    camera.position.z += (distance * zoom - camera.position.z) * damping;
    renderer.render(scene, camera);
    if (playing || manualMorph || dragging || timestamp < settlingUntil) wake();
    else lastFrame = 0;
  }

  function wake() {
    if (!disposed && !contextLost && !document.hidden && !frameId) frameId = requestAnimationFrame(frame);
  }

  currencyButtons.forEach((button, index) => button.addEventListener('click', () => changeSymbol(index)));
  playButton.addEventListener('click', () => {
    playing = !playing && !reducedMotion.matches;
    manualMorph = false;
    updateControls(); wake();
  });
  rotateButton.addEventListener('click', () => {
    rotating = !rotating && !reducedMotion.matches;
    updateControls(); wake();
  });
  document.querySelector('#reset').addEventListener('click', () => {
    yaw = Math.round(points.rotation.y / (Math.PI * 2)) * Math.PI * 2;
    pitch = 0; zoom = 1;
    resumeRotationAt = performance.now() + 3500;
    settlingUntil = performance.now() + 1200;
    wake();
  });
  hideButton.addEventListener('click', () => {
    const hidden = document.body.classList.toggle('clean');
    hideButton.setAttribute('aria-pressed', String(hidden));
    hideButton.setAttribute('aria-label', hidden ? '显示控制栏' : '隐藏控制栏');
    hideButton.title = hidden ? '显示控制栏' : '隐藏控制栏';
  });

  canvas.addEventListener('pointerdown', event => {
    if (activePointer !== null || (event.pointerType === 'mouse' && event.button !== 0)) return;
    activePointer = event.pointerId;
    dragging = true; pointerX = event.clientX; pointerY = event.clientY;
    canvas.setPointerCapture(event.pointerId);
    canvas.classList.add('dragging'); wake();
  });
  canvas.addEventListener('pointermove', event => {
    if (!dragging || event.pointerId !== activePointer) return;
    yaw += (event.clientX - pointerX) * .007;
    pitch = THREE.MathUtils.clamp(pitch + (event.clientY - pointerY) * .005, -.65, .65);
    pointerX = event.clientX; pointerY = event.clientY;
    settlingUntil = performance.now() + 600;
    wake();
  });
  function endDrag(event) {
    if (event.pointerId !== activePointer) return;
    activePointer = null; dragging = false;
    resumeRotationAt = performance.now() + 2000;
    canvas.classList.remove('dragging');
  }
  canvas.addEventListener('pointerup', endDrag);
  canvas.addEventListener('pointercancel', endDrag);
  canvas.addEventListener('lostpointercapture', endDrag);
  canvas.addEventListener('wheel', event => {
    event.preventDefault();
    zoom = THREE.MathUtils.clamp(zoom + event.deltaY * .00065, .72, 1.5);
    settlingUntil = performance.now() + 800;
    wake();
  }, { passive: false });
  addEventListener('resize', resize);
  document.addEventListener('visibilitychange', () => {
    cancelAnimationFrame(frameId); frameId = 0; lastFrame = 0;
    if (!document.hidden) wake();
  });
  reducedMotion.addEventListener('change', () => {
    playing = !reducedMotion.matches;
    rotating = !reducedMotion.matches;
    uniforms.uMotion.value = reducedMotion.matches ? 0 : 1;
    changeSymbol(selected);
  });
  canvas.addEventListener('webglcontextlost', event => {
    event.preventDefault(); contextLost = true;
    cancelAnimationFrame(frameId); frameId = 0; lastFrame = 0;
  });
  canvas.addEventListener('webglcontextrestored', () => { contextLost = false; wake(); });
  addEventListener('pagehide', event => {
    cancelAnimationFrame(frameId); frameId = 0; lastFrame = 0;
    if (!event.persisted) {
      disposed = true;
      geometry.dispose(); material.dispose(); renderer.dispose();
    }
  });
  addEventListener('pageshow', () => wake());
  if (params.get('clean') === '1') hideButton.click();
  updateControls();
  resize();
  camera.position.z = distance;
}
