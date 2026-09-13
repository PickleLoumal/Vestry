import { toCanvas } from 'html-to-image'
import { type RefObject, useEffect, useRef } from 'react'
import * as three from 'three'

type Props = {
  contentKey: string
  letterRef: RefObject<HTMLElement | null>
  covered: boolean
  onReady: (ready: boolean) => void
  onSettled: (covered: boolean) => void
}

const vertexShader = `
  varying vec2 vUv;
  varying vec3 vPosition;
  varying vec3 vNormal;
  void main() {
    vUv = uv;
    vPosition = position;
    vNormal = normal;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`
const fragmentShader = `
  uniform sampler2D letter;
  uniform sampler2D distantLetter;
  uniform vec2 letterSize;
  uniform float ratio;
  varying vec2 vUv;
  varying vec3 vPosition;
  varying vec3 vNormal;
  float grain(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
  vec3 backdrop(vec2 p, float lift) {
    if (p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0)
      return vec3(0.902, 0.890, 0.863);
    return mix(texture2D(letter, p).rgb, texture2D(distantLetter, p).rgb,
      smoothstep(0.0, 0.35, lift));
  }
  void main() {
    vec3 n = normalize(vNormal);
    float lift = max(0.0, vPosition.z);
    vec2 point = vec2(vPosition.x + 0.5, vPosition.y / ratio + 0.5);
    point += n.xy * lift * 0.003;
    vec3 transmitted = backdrop(point, lift);
    float light = 0.94 + 0.06 * abs(dot(n, normalize(vec3(-0.35, 0.5, 1.0))));
    float fibre = (grain(vUv * letterSize * 1.3) - 0.5) * 0.022;
    vec3 paper = vec3(0.967, 0.961, 0.935) * light + fibre;
    float scattering = 0.38 + 0.16 * (1.0 - abs(n.z));
    vec3 color = mix(transmitted, paper, scattering);
    float edge = min(min(vUv.x, 1.0-vUv.x), min(vUv.y, 1.0-vUv.y));
    color += (1.0-smoothstep(0.0, 0.0012, edge)) * 0.035;
    gl_FragColor = vec4(color, 1.0);
  }
`

/** A subdivided, inextensible sheet; the local tangent bends progressively toward its free edge. */
export function VellumPage({ contentKey, letterRef, covered, onReady, onSettled }: Props) {
  const hostRef = useRef<HTMLDivElement>(null)
  const turnRef = useRef<((covered: boolean) => void) | null>(null)
  const refreshRef = useRef<(() => void) | null>(null)
  const targetRef = useRef(covered)
  targetRef.current = covered

  useEffect(() => {
    if (!hostRef.current || !letterRef.current) return
    const host = hostRef.current
    const letterElement = letterRef.current
    let renderer: three.WebGLRenderer
    try {
      renderer = new three.WebGLRenderer({ alpha: true, antialias: true })
    } catch {
      onReady(false)
      return
    }
    renderer.setClearColor(0x000000, 0)
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5))
    host.appendChild(renderer.domElement)
    const scene = new three.Scene()
    const camera = new three.OrthographicCamera(-1.5, 1.5, 1, -1, 0.01, 10)
    camera.position.z = 4
    const geometry = new three.PlaneGeometry(1, 1, 96, 32)
    const positions = geometry.attributes.position
    const uvs = geometry.attributes.uv
    const material = new three.ShaderMaterial({
      vertexShader,
      fragmentShader,
      uniforms: {
        letter: { value: new three.Texture() },
        distantLetter: { value: new three.Texture() },
        letterSize: { value: new three.Vector2(860, 1113) },
        ratio: { value: 1113 / 860 },
      },
      side: three.DoubleSide,
    })
    const sheet = new three.Mesh(geometry, material)
    sheet.frustumCulled = false
    scene.add(sheet)
    const shadowGeometry = geometry.clone()
    const shadowMaterial = new three.ShaderMaterial({
      vertexShader,
      fragmentShader: `
        varying vec2 vUv;
        uniform float opacity;
        void main() {
          float d = min(min(vUv.x,1.0-vUv.x),min(vUv.y,1.0-vUv.y));
          gl_FragColor=vec4(0.22,0.20,0.15,opacity*smoothstep(0.0,0.055,d));
        }
      `,
      uniforms: { opacity: { value: 0 } },
      transparent: true,
      depthWrite: false,
      side: three.DoubleSide,
    })
    const shadow = new three.Mesh(shadowGeometry, shadowMaterial)
    shadow.frustumCulled = false
    shadow.renderOrder = -1
    scene.add(shadow)
    let ratio = 1113 / 860
    let progress = 0
    let frame = 0
    let disposed = false
    let captureVersion = 0
    let resizeTimer = 0
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')

    function render(p: number) {
      progress = p
      // Start edge-on at the spine: never reveal a full resting sheet to the left.
      const angle = -(Math.PI / 2) * (1 - p)
      const bend = Math.sin(Math.PI * p)
      for (let i = 0; i < positions.count; i++) {
        const u = uvs.getX(i)
        const v = uvs.getY(i)
        // The lower corner lags slightly; arc length stays constant along each row.
        const curl = bend * (0.4 + 0.08 * (1 - v))
        const local = angle + curl * u
        const x = curl > 0.0001 ? (Math.sin(local) - Math.sin(angle)) / curl : u * Math.cos(angle)
        const z = curl > 0.0001 ? (Math.cos(angle) - Math.cos(local)) / -curl : -u * Math.sin(angle)
        const y = (v - 0.5) * ratio + 0.018 * bend * u * u * Math.sin(v * Math.PI)
        positions.setXYZ(i, x - 0.5, y, z + 0.003)
        shadowGeometry.attributes.position.setXYZ(i, x - 0.5 + z * 0.1, y - z * 0.04, 0.001)
      }
      positions.needsUpdate = true
      geometry.computeVertexNormals()
      shadowGeometry.attributes.position.needsUpdate = true
      shadowMaterial.uniforms.opacity.value = 0.1 * bend
      renderer.render(scene, camera)
      // Reveal only after drawing the new geometry, so the previous frame cannot flash.
      host.style.visibility = p > 0.0001 ? 'visible' : 'hidden'
    }

    function turn(toCovered: boolean) {
      cancelAnimationFrame(frame)
      onSettled(false)
      const from = progress
      const to = toCovered ? 1 : 0
      if (reducedMotion.matches) {
        render(to)
        onSettled(toCovered)
        return
      }
      const start = performance.now()
      const duration = 1450 * Math.max(0.25, Math.abs(to - from))
      function tick(now: number) {
        if (disposed) return
        const t = Math.min(1, (now - start) / duration)
        // Smooth acceleration without the long, nearly motionless quintic lead-in.
        const ease = t * t * (3 - 2 * t)
        render(from + (to - from) * ease)
        if (t < 1) frame = requestAnimationFrame(tick)
        else onSettled(toCovered)
      }
      frame = requestAnimationFrame(tick)
    }
    turnRef.current = turn

    async function resize() {
      const version = ++captureVersion
      const width = letterElement.offsetWidth
      const height = letterElement.offsetHeight
      if (!width || !height) return
      ratio = height / width
      camera.top = (ratio + 0.3) / 2
      camera.bottom = -camera.top
      camera.updateProjectionMatrix()
      renderer.setSize(width * 3, height + width * 0.3)
      host.style.top = `${-width * 0.15}px`
      material.uniforms.ratio.value = ratio
      material.uniforms.letterSize.value.set(width, height)
      try {
        await document.fonts.ready
        await Promise.all(
          [...letterElement.querySelectorAll('img')].map((img) => img.decode().catch(() => {}))
        )
        const canvas = await toCanvas(letterElement, {
          pixelRatio: 1.5,
          backgroundColor: '#f4f1e9',
          style: { margin: '0', boxShadow: 'none' },
        })
        if (disposed || version !== captureVersion) return
        // Preconvolve continuous Gaussian images; sparse offset taps create visible duplicate glyphs.
        function blurredTexture(radius: number) {
          const blurred = document.createElement('canvas')
          blurred.width = canvas.width
          blurred.height = canvas.height
          const context = blurred.getContext('2d')
          if (!context) throw new Error('Cannot prepare vellum texture')
          context.fillStyle = '#f4f1e9'
          context.fillRect(0, 0, blurred.width, blurred.height)
          context.filter = `blur(${radius * 1.5}px)`
          context.drawImage(canvas, 0, 0)
          return new three.CanvasTexture(blurred)
        }
        const texture = blurredTexture(2.2)
        const distantTexture = blurredTexture(12)
        material.uniforms.letter.value.dispose()
        material.uniforms.distantLetter.value.dispose()
        material.uniforms.letter.value = texture
        material.uniforms.distantLetter.value = distantTexture
        render(progress)
        onReady(true)
        if (targetRef.current !== (progress === 1)) turn(targetRef.current)
      } catch (error) {
        console.error('Invitation vellum texture failed', error)
        onReady(false)
      }
    }
    const observer = new ResizeObserver(() => {
      clearTimeout(resizeTimer)
      resizeTimer = window.setTimeout(() => {
        void resize()
      }, 120)
    })
    refreshRef.current = () => {
      void resize()
    }
    observer.observe(letterElement)
    return () => {
      disposed = true
      captureVersion++
      clearTimeout(resizeTimer)
      cancelAnimationFrame(frame)
      observer.disconnect()
      turnRef.current = null
      refreshRef.current = null
      geometry.dispose()
      shadowGeometry.dispose()
      material.uniforms.letter.value.dispose()
      material.uniforms.distantLetter.value.dispose()
      material.dispose()
      shadowMaterial.dispose()
      renderer.dispose()
      renderer.domElement.remove()
    }
  }, [letterRef, onReady, onSettled])

  useEffect(() => {
    turnRef.current?.(covered)
  }, [covered])

  useEffect(() => {
    if (contentKey) refreshRef.current?.()
  }, [contentKey])

  return <div ref={hostRef} className="invitation-vellum-webgl" aria-hidden="true" />
}
