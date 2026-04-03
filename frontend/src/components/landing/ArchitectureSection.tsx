import {
  type MotionValue,
  motion,
  useMotionValueEvent,
  useScroll,
  useTransform,
} from 'framer-motion'
import { useEffect, useRef } from 'react'

// ---------------------------------------------------------------------------
// AGENT DATA — each gets a full-screen scroll segment
// ---------------------------------------------------------------------------

interface AgentDef {
  step: string
  name: string
  tagline: string
  category: string
  capabilities: string[]
  highlight: string
}

const agents: AgentDef[] = [
  {
    step: '01',
    name: 'Scout',
    tagline: 'Eyes everywhere.',
    category: 'Intelligence',
    capabilities: [
      'Real-time web and news search',
      'Live market data aggregation',
      'Social sentiment analysis',
      'Macro indicator tracking',
    ],
    highlight: 'Finds what matters before you ask.',
  },
  {
    step: '02',
    name: 'Quant',
    tagline: 'Every number, earned.',
    category: 'Computation',
    capabilities: [
      'Monte Carlo simulation',
      'Portfolio stress testing',
      'Spending anomaly detection',
      'Scenario projection',
    ],
    highlight: 'Zero approximation. Every number earned.',
  },
  {
    step: '03',
    name: 'Guardian',
    tagline: 'Trust, but verify.',
    category: 'Verification',
    capabilities: [
      'Citation verification',
      'Tax rule compliance',
      'Regulatory audit',
      'Data quality validation',
    ],
    highlight: 'Every claim verified before it reaches you.',
  },
  {
    step: '04',
    name: 'Strategist',
    tagline: 'Your AI CFO.',
    category: 'Synthesis',
    capabilities: [
      'Tactical action plans',
      'Strategic simulation',
      'Deep context analysis',
      'Cited advisory output',
    ],
    highlight: 'Decisions, not dashboards.',
  },
]

// Total scroll height: intro + 4 agents + outro
const SECTION_HEIGHT = `${(agents.length + 2) * 100}vh`

// ---------------------------------------------------------------------------
// FULL-VIEWPORT DOT MATRIX — single canvas behind all panels
// ---------------------------------------------------------------------------
//
// A uniform grid of dots covers the entire viewport.
// Each agent applies a unique thematic distortion:
//
//   intro      → static grid, calm
//   scout      → world map — dots brighten along continental coastlines
//   quant      → code rain — vertical digit streams cascading downward
//   guardian   → shield wall — hexagonal honeycomb defensive lattice
//   strategist → neural net — constellation nodes with converging paths

const DPR = typeof window !== 'undefined' ? Math.min(window.devicePixelRatio || 1, 2) : 1
const GRID_SPACING = 22 // sparser grid for subtlety
const BASE_DOT_SIZE = 0.8
const MAX_DOT_SIZE = 3.0

// -- Simplified continental coastline data (normalized 0→1) --
// Each continent is an array of [x, y] waypoints forming a rough outline.
// Dots near these paths light up to create a map silhouette.
const CONTINENTS: [number, number][][] = [
  // North America
  [
    [0.1, 0.18],
    [0.14, 0.15],
    [0.18, 0.14],
    [0.22, 0.16],
    [0.24, 0.2],
    [0.22, 0.24],
    [0.2, 0.3],
    [0.18, 0.36],
    [0.15, 0.4],
    [0.12, 0.38],
    [0.08, 0.34],
    [0.06, 0.28],
    [0.08, 0.22],
  ],
  // South America
  [
    [0.2, 0.52],
    [0.22, 0.48],
    [0.24, 0.5],
    [0.26, 0.56],
    [0.25, 0.64],
    [0.24, 0.72],
    [0.22, 0.78],
    [0.2, 0.76],
    [0.18, 0.68],
    [0.18, 0.6],
    [0.19, 0.54],
  ],
  // Europe
  [
    [0.44, 0.14],
    [0.46, 0.16],
    [0.48, 0.18],
    [0.5, 0.2],
    [0.52, 0.18],
    [0.5, 0.15],
    [0.48, 0.14],
    [0.46, 0.12],
  ],
  // Africa
  [
    [0.44, 0.3],
    [0.48, 0.28],
    [0.52, 0.32],
    [0.54, 0.4],
    [0.52, 0.52],
    [0.5, 0.6],
    [0.48, 0.64],
    [0.44, 0.6],
    [0.42, 0.5],
    [0.42, 0.4],
    [0.43, 0.34],
  ],
  // Asia
  [
    [0.56, 0.12],
    [0.6, 0.14],
    [0.66, 0.16],
    [0.72, 0.18],
    [0.76, 0.22],
    [0.78, 0.28],
    [0.76, 0.34],
    [0.72, 0.38],
    [0.68, 0.36],
    [0.64, 0.32],
    [0.6, 0.28],
    [0.56, 0.22],
    [0.54, 0.16],
  ],
  // Australia
  [
    [0.76, 0.56],
    [0.8, 0.54],
    [0.84, 0.56],
    [0.86, 0.6],
    [0.84, 0.66],
    [0.8, 0.68],
    [0.76, 0.64],
    [0.76, 0.58],
  ],
]

// Pre-compute flattened segment list for fast distance queries
function buildMapSegments() {
  const segs: { x1: number; y1: number; x2: number; y2: number }[] = []
  for (const pts of CONTINENTS) {
    for (let i = 0; i < pts.length - 1; i++) {
      segs.push({ x1: pts[i][0], y1: pts[i][1], x2: pts[i + 1][0], y2: pts[i + 1][1] })
    }
    // close loop
    segs.push({
      x1: pts[pts.length - 1][0],
      y1: pts[pts.length - 1][1],
      x2: pts[0][0],
      y2: pts[0][1],
    })
  }
  return segs
}
const MAP_SEGMENTS = buildMapSegments()

function pointToSegDist(px: number, py: number, x1: number, y1: number, x2: number, y2: number) {
  const dx = x2 - x1,
    dy = y2 - y1
  const lenSq = dx * dx + dy * dy
  if (lenSq === 0) return Math.sqrt((px - x1) ** 2 + (py - y1) ** 2)
  const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / lenSq))
  const projX = x1 + t * dx,
    projY = y1 + t * dy
  return Math.sqrt((px - projX) ** 2 + (py - projY) ** 2)
}

function distToMap(nx: number, ny: number): number {
  let minD = 1
  for (const s of MAP_SEGMENTS) {
    const d = pointToSegDist(nx, ny, s.x1, s.y1, s.x2, s.y2)
    if (d < minD) minD = d
  }
  return minD
}

function DotMatrix({ progress }: { progress: MotionValue<number> }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const progressRef = useRef(0)
  const rafRef = useRef(0)

  useMotionValueEvent(progress, 'change', (v) => {
    progressRef.current = v
  })

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    let w = 0,
      h = 0,
      cols = 0,
      rows = 0

    const resize = () => {
      const rect = canvas.getBoundingClientRect()
      w = rect.width
      h = rect.height
      canvas.width = w * DPR
      canvas.height = h * DPR
      ctx.setTransform(DPR, 0, 0, DPR, 0, 0)
      cols = Math.ceil(w / GRID_SPACING) + 1
      rows = Math.ceil(h / GRID_SPACING) + 1
    }
    resize()
    window.addEventListener('resize', resize)

    const total = agents.length + 2

    const draw = () => {
      ctx.clearRect(0, 0, w, h)
      const p = progressRef.current
      const t = Date.now() * 0.001

      const rawIdx = p * total - 1
      const agentIdx = Math.max(0, Math.min(3, Math.floor(rawIdx)))
      const localT = rawIdx - agentIdx
      const blend =
        rawIdx < 0
          ? 0
          : Math.min(1, localT < 0.15 ? localT / 0.15 : localT > 0.85 ? (1 - localT) / 0.15 : 1)

      const cx = w / 2
      const cy = h / 2

      // Pre-compute for strategist neural net — dense hub constellation
      const hubs = [
        { x: cx, y: cy },
        { x: cx * 0.3, y: cy * 0.4 },
        { x: cx * 1.7, y: cy * 0.4 },
        { x: cx * 0.3, y: cy * 1.6 },
        { x: cx * 1.7, y: cy * 1.6 },
        { x: cx * 0.65, y: cy * 0.25 },
        { x: cx * 1.35, y: cy * 0.25 },
        { x: cx * 0.65, y: cy * 1.75 },
        { x: cx * 1.35, y: cy * 1.75 },
        { x: cx * 0.5, y: cy },
        { x: cx * 1.5, y: cy },
        { x: cx, y: cy * 0.35 },
        { x: cx, y: cy * 1.65 },
      ]

      for (let row = 0; row < rows; row++) {
        for (let col = 0; col < cols; col++) {
          const baseX = col * GRID_SPACING
          const baseY = row * GRID_SPACING

          let dx = 0,
            dy = 0,
            sizeBoost = 0,
            alphaBoost = 0

          if (blend > 0.01) {
            const distX = baseX - cx
            const distY = baseY - cy
            const dist = Math.sqrt(distX * distX + distY * distY)
            const maxDist = Math.sqrt(cx * cx + cy * cy)
            const normDist = dist / maxDist

            switch (agentIdx) {
              case 0: {
                // SCOUT — world map: dots form continental landmasses
                const nx = baseX / w
                const ny = baseY / h
                const mapDist = distToMap(nx, ny)
                // Wide proximity band so landmasses are thick, not hairlines
                const proximity = Math.max(0, 1 - mapDist * 10)
                const landFill = proximity * proximity // quadratic falloff = solid interiors
                // Sweeping scan line
                const scanX = ((t * 0.12) % 1.6) - 0.3
                const scanProx = Math.max(0, 1 - Math.abs(nx - scanX) * 5)
                // Breathing pulse across land
                const pulse = Math.sin(t * 1.2 + nx * 4 + ny * 3) * 0.2 + 0.8
                // Ping dots — random bright flickers on landmass
                const ping = Math.sin(col * 73.1 + row * 37.7 + t * 4) > 0.92 ? 1 : 0

                sizeBoost = (landFill * 2.0 * pulse + scanProx * 0.8 + ping * 1.0) * blend
                alphaBoost = (landFill * 0.5 * pulse + scanProx * 0.2 + ping * 0.3) * blend
                dx = (0.5 - nx) * landFill * 2 * blend
                dy = (0.4 - ny) * landFill * 2 * blend
                break
              }
              case 1: {
                // QUANT — dense code rain: many overlapping vertical streams
                const seed1 = Math.abs(Math.sin(col * 127.1 + 43.7) * 43758.5453) % 1
                const seed2 = Math.abs(Math.sin(col * 269.3 + 17.1) * 28461.7231) % 1
                // Two layered streams per column for density
                const speed1 = 2.0 + seed1 * 3.0
                const speed2 = 1.5 + seed2 * 2.5
                const phase1 = (((row * 0.08 - t * speed1 + col * 0.5) % 6) + 6) % 6
                const phase2 = (((row * 0.1 - t * speed2 + col * 0.9 + 3) % 7) + 7) % 7
                // Longer active tails
                const cell1 = phase1 < 4 ? Math.max(0, 1 - phase1 / 4) : 0
                const cell2 = phase2 < 3.5 ? Math.max(0, 1 - phase2 / 3.5) : 0
                const head1 = phase1 < 0.4 ? 1 : 0
                const head2 = phase2 < 0.4 ? 1 : 0
                // Most columns active
                const colBright = Math.sin(col * 1.7 + 0.3) > -0.6 ? 1 : 0.3
                const intensity = Math.max(cell1, cell2) * colBright
                const headMax = Math.max(head1, head2) * colBright

                sizeBoost = (intensity * 1.8 + headMax * 1.4) * blend
                alphaBoost = (intensity * 0.4 + headMax * 0.3) * blend
                dy = intensity * 2 * blend
                dx = Math.sin(t * 0.5 + col * 0.2) * intensity * 0.3 * blend
                break
              }
              case 2: {
                // GUARDIAN — dense shield: thick hex rings + wide scan beam + grid texture
                const hexCol = col + (row % 2) * 0.5
                const hexX = hexCol * GRID_SPACING
                const hexY = row * GRID_SPACING * 0.866

                const hdx = hexX - cx
                const hdy = hexY - cy
                const hexDist = Math.sqrt(hdx * hdx + hdy * hdy)
                const hexNorm = hexDist / maxDist

                // Thick concentric rings (wider bands)
                const ring1 = Math.max(0, 1 - Math.abs(hexNorm - 0.25) * 8)
                const ring2 = Math.max(0, 1 - Math.abs(hexNorm - 0.45) * 8)
                const ring3 = Math.max(0, 1 - Math.abs(hexNorm - 0.65) * 8)
                const ring4 = Math.max(0, 1 - Math.abs(hexNorm - 0.85) * 8)
                const rings = Math.max(ring1, ring2, ring3, ring4)

                // Wide rotating scan beam (two opposing beams)
                const hexAngle = Math.atan2(hdy, hdx)
                const scanAngle1 = t * 0.6
                const scanAngle2 = scanAngle1 + Math.PI
                const ad1 = Math.abs(
                  ((((hexAngle - scanAngle1) % (Math.PI * 2)) + Math.PI * 3) % (Math.PI * 2)) -
                    Math.PI
                )
                const ad2 = Math.abs(
                  ((((hexAngle - scanAngle2) % (Math.PI * 2)) + Math.PI * 3) % (Math.PI * 2)) -
                    Math.PI
                )
                const scan = Math.max(Math.max(0, 1 - ad1 * 1.5), Math.max(0, 1 - ad2 * 1.5))

                // Grid texture — every dot gets a base hex offset
                const hexBase = 0.15 + ((row + col) % 3 === 0 ? 0.25 : 0)
                // Breathing
                const breathe = Math.sin(t * 0.6 + hexNorm * 4) * 0.15 + 0.85

                dx = (row % 2) * 5 * blend
                dy = 0
                sizeBoost = (rings * 1.8 + scan * 1.4 + hexBase * 0.6) * blend * breathe
                alphaBoost = (rings * 0.4 + scan * 0.3 + hexBase * 0.1) * blend * breathe
                break
              }
              case 3: {
                // STRATEGIST — dense neural network with many hubs and thick paths
                let hubProximity = 0
                let pathGlow = 0

                for (const hub of hubs) {
                  const hd = Math.sqrt((baseX - hub.x) ** 2 + (baseY - hub.y) ** 2)
                  const hp = Math.max(0, 1 - hd / 140)
                  hubProximity = Math.max(hubProximity, hp * hp) // quadratic = bright core
                }

                // Thicker, more visible paths
                for (let i = 0; i < hubs.length - 1; i++) {
                  for (let j = i + 1; j < hubs.length; j++) {
                    const pd = pointToSegDist(
                      baseX,
                      baseY,
                      hubs[i].x,
                      hubs[i].y,
                      hubs[j].x,
                      hubs[j].y
                    )
                    const pg = Math.max(0, 1 - pd / 50)
                    pathGlow = Math.max(pathGlow, pg)
                  }
                }

                // Fast traveling pulses along paths
                const pulse = Math.sin(t * 3 + normDist * 10) * 0.5 + 0.5
                const pulse2 = Math.sin(t * 2.2 - normDist * 8 + 2) * 0.5 + 0.5

                // Convergence pull
                const pull = Math.max(0, 1 - normDist * 1.2)

                // Background web: faint grid connections everywhere
                const webLine =
                  Math.max(
                    Math.max(0, 1 - (baseX % 120) / 12),
                    Math.max(0, 1 - (baseY % 120) / 12)
                  ) * 0.2

                dx = -distX * pull * 0.06 * blend
                dy = -distY * pull * 0.06 * blend
                sizeBoost =
                  (hubProximity * 2.4 +
                    pathGlow * 1.4 * pulse +
                    pull * 0.5 +
                    webLine * 0.5 +
                    pathGlow * pulse2 * 0.8) *
                  blend
                alphaBoost =
                  (hubProximity * 0.5 +
                    pathGlow * 0.35 * pulse +
                    pull * 0.12 +
                    webLine * 0.05 +
                    pathGlow * pulse2 * 0.15) *
                  blend
                break
              }
            }
          }

          const x = baseX + dx
          const y = baseY + dy
          const size = Math.min(MAX_DOT_SIZE, BASE_DOT_SIZE + sizeBoost)
          const alpha = Math.min(0.5, 0.03 + alphaBoost * 0.4)

          ctx.beginPath()
          ctx.arc(x, y, size, 0, Math.PI * 2)
          ctx.fillStyle = `rgba(120,118,112,${alpha})`
          ctx.fill()
        }
      }

      rafRef.current = requestAnimationFrame(draw)
    }

    rafRef.current = requestAnimationFrame(draw)
    return () => {
      cancelAnimationFrame(rafRef.current)
      window.removeEventListener('resize', resize)
    }
  }, [])

  return (
    <canvas
      ref={canvasRef}
      className="absolute inset-0 w-full h-full pointer-events-none"
      aria-hidden
    />
  )
}

// ---------------------------------------------------------------------------
// SINGLE AGENT PANEL — full-screen sticky content
// ---------------------------------------------------------------------------

function AgentPanel({
  agent,
  index,
  progress,
}: {
  agent: AgentDef
  index: number
  progress: MotionValue<number>
}) {
  const total = agents.length + 2
  const segStart = (index + 1) / total
  const segEnd = (index + 2) / total
  const mid = (segStart + segEnd) / 2

  const panelOpacity = useTransform(
    progress,
    [segStart, segStart + 0.03, mid, segEnd - 0.03, segEnd],
    [0, 1, 1, 1, 0]
  )
  const panelY = useTransform(
    progress,
    [segStart, segStart + 0.05, segEnd - 0.05, segEnd],
    [80, 0, 0, -40]
  )

  // Staggered capability reveals
  const capProgress = useTransform(progress, [segStart + 0.04, segEnd - 0.06], [0, 1])

  return (
    <motion.div
      style={{ opacity: panelOpacity, y: panelY }}
      className="absolute inset-0 flex items-center px-6 md:px-12 will-change-transform"
    >
      <div className="max-w-[1400px] mx-auto w-full relative z-10">
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-16 lg:gap-24 items-center">
          {/* Left: Identity */}
          <div>
            {/* Step number */}
            <div className="text-zinc-400 text-[11px] tracking-tight mb-6">
              agent {agent.step} / {agent.category}
            </div>

            {/* Name */}
            <h3 className="text-6xl md:text-8xl lg:text-[9rem] font-normal tracking-[-0.05em] leading-[0.85] text-zinc-900 mb-6">
              {agent.name}
            </h3>

            {/* Tagline */}
            <p className="text-2xl md:text-3xl text-zinc-400 font-light tracking-tighter mb-8">
              {agent.tagline}
            </p>

            {/* Highlight stat */}
            <div className="inline-flex items-center gap-3 px-4 py-2 border border-zinc-300/60 rounded-sm">
              <div className="w-1.5 h-1.5 rounded-full bg-zinc-900" />
              <span className="text-[12px] text-zinc-600 tracking-tight">{agent.highlight}</span>
            </div>
          </div>

          {/* Right: Capabilities list */}
          <div className="lg:pl-8">
            <div className="space-y-0">
              {agent.capabilities.map((cap, i) => (
                <CapabilityRow
                  key={cap}
                  text={cap}
                  index={i}
                  total={agent.capabilities.length}
                  progress={capProgress}
                />
              ))}
            </div>
          </div>
        </div>
      </div>
    </motion.div>
  )
}

// ---------------------------------------------------------------------------
// CAPABILITY ROW — staggered reveal within each agent panel
// ---------------------------------------------------------------------------

function CapabilityRow({
  text,
  index,
  total,
  progress,
}: {
  text: string
  index: number
  total: number
  progress: MotionValue<number>
}) {
  const start = index / total
  const end = Math.min(start + 2 / total, 1)
  const opacity = useTransform(progress, [start, end], [0.08, 1])
  const x = useTransform(progress, [start, end], [20, 0])

  return (
    <motion.div
      style={{ opacity, x }}
      className="flex items-baseline gap-4 py-4 border-b border-zinc-200/40 will-change-transform"
    >
      <span className="text-[10px] text-zinc-300 tracking-tight tabular-nums shrink-0">
        {String(index + 1).padStart(2, '0')}
      </span>
      <span className="text-[15px] md:text-[17px] text-zinc-700 tracking-tight font-light">
        {text}
      </span>
    </motion.div>
  )
}

// ---------------------------------------------------------------------------
// MAIN SECTION
// ---------------------------------------------------------------------------

export function ArchitectureSection() {
  const sectionRef = useRef<HTMLDivElement>(null)
  const { scrollYProgress } = useScroll({
    target: sectionRef as React.RefObject<HTMLElement>,
    offset: ['start start', 'end end'],
  })

  const total = agents.length + 2

  // Intro panel opacity (first 1/total of scroll)
  const introOpacity = useTransform(
    scrollYProgress,
    [0, 0.5 / total, 0.8 / total, 1 / total],
    [0, 1, 1, 0]
  )
  const introY = useTransform(scrollYProgress, [0, 0.5 / total, 1 / total], [60, 0, -40])

  // Outro panel (last 1/total of scroll)
  const outroStart = (total - 1) / total
  const outroOpacity = useTransform(scrollYProgress, [outroStart, outroStart + 0.03, 1], [0, 1, 1])
  const outroY = useTransform(scrollYProgress, [outroStart, outroStart + 0.05], [60, 0])

  return (
    <section
      id="architecture"
      ref={sectionRef}
      className="relative bg-[#f5f4f0]"
      style={{ height: SECTION_HEIGHT }}
    >
      {/* Progress dots */}

      {/* Sticky viewport */}
      <div className="sticky top-0 h-screen overflow-hidden">
        {/* ── FULL-VIEWPORT DOT MATRIX ── */}
        <DotMatrix progress={scrollYProgress} />

        {/* ── INTRO PANEL ── */}
        <motion.div
          style={{ opacity: introOpacity, y: introY }}
          className="absolute inset-0 flex items-center justify-center px-6 md:px-12"
        >
          <div className="max-w-[1400px] mx-auto w-full text-center">
            <div className="flex items-center justify-center gap-4 mb-10">
              <span className="text-[11px] text-zinc-400 tracking-tight">02</span>
              <div className="w-12 h-px bg-zinc-300/60" />
              <span className="text-[11px] text-zinc-400 tracking-tight">architecture</span>
            </div>
            <h2 className="text-5xl md:text-7xl lg:text-[6rem] font-sans tracking-tighter text-zinc-900 mb-6">
              One question.
              <br />
              Four agents.
            </h2>
            <p className="text-zinc-400 font-light text-2xl md:text-4xl tracking-tighter mb-8">
              Zero hallucination.
            </p>
            <p className="text-zinc-500 text-lg max-w-xl mx-auto leading-relaxed font-light">
              Every query activates a coordinated intelligence pipeline. Each agent has a role. Each
              output is verified.
            </p>
          </div>
        </motion.div>

        {/* ── AGENT PANELS ── */}
        {agents.map((agent, i) => (
          <AgentPanel key={agent.step} agent={agent} index={i} progress={scrollYProgress} />
        ))}

        {/* ── OUTRO PANEL — flow summary ── */}
        <motion.div
          style={{ opacity: outroOpacity, y: outroY }}
          className="absolute inset-0 flex items-center justify-center px-6 md:px-12"
        >
          <div className="max-w-[900px] mx-auto w-full text-center">
            <div className="flex flex-col items-center gap-8">
              {/* Flow */}
              <div className="flex items-center gap-3 text-[11px] font-mono text-zinc-500 tracking-tight flex-wrap justify-center">
                <span className="text-zinc-900">your question</span>
                <span className="text-zinc-300">→</span>
                <span>scout</span>
                <span className="text-zinc-300">→</span>
                <span>quant</span>
                <span className="text-zinc-300">→</span>
                <span>guardian</span>
                <span className="text-zinc-300">→</span>
                <span>strategist</span>
                <span className="text-zinc-300">→</span>
                <span className="text-zinc-900">your answer</span>
              </div>

              <div className="w-px h-12 bg-zinc-300/40" />

              <p className="text-2xl md:text-3xl text-zinc-400 font-light tracking-tighter">
                Four minds. One verdict.
                <br />
                <span className="text-zinc-900">Every claim verified.</span>
              </p>
            </div>
          </div>
        </motion.div>
      </div>
    </section>
  )
}
