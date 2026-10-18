// Vendored from the source-restored Wealthsimple AppearanceSliderParts.jsx.
// Host adapters only: id, valueText, and background. Optics and interactions are unchanged.
import * as React from "react";
const clamp = (e, t, n) => Math.min(n, Math.max(t, e));
const overshoot = (e, t, n) => e < t ? e - t : e > n ? e - n : 0;
const colorCache = {};
const parseHex = e => {
  let t = colorCache[e];
  if (t) return t;
  let n = [parseInt(e.slice(1, 3), 16), parseInt(e.slice(3, 5), 16), parseInt(e.slice(5, 7), 16)];
  return colorCache[e] = n, n;
};
const lerp = (e, t, n) => e + (t - e) * n;
const mixTrackColors = (e, t, n, r) => {
  let i = parseHex(e),
    a = parseHex(t);
  r[0] = lerp(i[0], a[0], n), r[1] = lerp(i[1], a[1], n), r[2] = lerp(i[2], a[2], n);
};
const copyColor = (e, t) => {
  let n = parseHex(e);
  t[0] = n[0], t[1] = n[1], t[2] = n[2];
};
const blendInto = (e, t, n) => {
  e[0] = lerp(t[0], e[0], n), e[1] = lerp(t[1], e[1], n), e[2] = lerp(t[2], e[2], n);
};
const sampleBuffer = [0, 0, 0];
const rgba = ([e, t, n, r]) => `rgba(${Math.round(e)},${Math.round(t)},${Math.round(n)},${r.toFixed(3)})`;
const fadeColor = ([e, t, n, r], i) => [e, t, n, r * i];
let cachedLensMap = null;
const LIGHT_THEME = {
  page: `#F2F2F2`,
  ink: `#000000`,
  thumb: `#FFFFFF`,
  tint: 0.14,
  rimRest: [0, 0, 0, 0.11],
  tick: `rgba(0,0,0,0.14)`,
  shadowContact: [0, 0, 0, 0.1],
  shadowPool: [0, 0, 0, 0.06],
  shadowRest: {
    pool: [0, 0, 0, 0.05],
    hair: [0, 0, 0, 0.05],
    inner: [255, 255, 255, 0.6]
  },
  linear: {
    trackRest: `#E0E7F3`,
    fill: [`#A9BCE5`, `#557CBE`]
  },
  stepped: {
    trackRest: `#F6DEDB`,
    fill: [`#ED4F3C`, `#A3433E`]
  },
  focus: `#305FAA`
};
const DARK_THEME = {
  page: `#0D0D0D`,
  ink: `#FFFFFF`,
  thumb: `#F2F2F2`,
  tint: 0.2,
  rimRest: [255, 255, 255, 0.06],
  tick: `rgba(255,255,255,0.18)`,
  shadowContact: [0, 0, 0, 0.5],
  shadowPool: [0, 0, 0, 0.35],
  shadowRest: {
    pool: [0, 0, 0, 0.5],
    hair: [0, 0, 0, 0.4],
    inner: [255, 255, 255, 0.5]
  },
  linear: {
    trackRest: `#22262E`,
    fill: [`#43669D`, `#9CB7ED`]
  },
  stepped: {
    trackRest: `#3D2420`,
    fill: [`#A3433E`, `#ED4F3C`]
  },
  focus: `#9CB7ED`
};
const TRACK_HEIGHT = 8;
const TICK_COUNT = 21;
const TICK_SIZE = 2;
const TICK_GAP = 6;
const TICK_INSET = 5;
const TRACK_RADIUS = 2;
const SEGMENT_GAP = 2;
const THUMB_WIDTH = 28;
const THUMB_HEIGHT = 18;
const HIT_HEIGHT = 44;
const HIT_INSET = 16;
const PAIR_GAP = 16;
const READOUT_GAP = 36;
const READOUT_FONT_SIZE = 14;
const READOUT_WIDTH = 34;
const INITIAL_TRACK_WIDTH = 316;
const PRESS_WIDTH_GROWTH = 0.3;
const PRESS_HEIGHT_GROWTH = 0.3;
const CORNER_SKEW = 0.11;
const CORNER_RIPPLE = 0.03;
const VELOCITY_SCALE = 0.045;
const MAP_WIDTH = 112;
const MAP_HEIGHT = 72;
const LENS_DEPTH = 0.125;
const REFRACTION_X = 27;
const REFRACTION_Y = 13;
const REFRACTION_SCALE = Math.max(REFRACTION_X, REFRACTION_Y);
const CHROMATIC_SHIFT = 0.13;
const SPECULAR_ANGLE = 45;
const SPECULAR_GLOW = 0.4;
const GLOW_SPREAD = 1;
const GLOW_EXPONENT = 1.5;
const SPECULAR_EDGE = 0.3;
const EDGE_WIDTH = 0.1;
const EDGE_EXPONENT = 1.5;
const SPECULAR_GAIN = 0.55;
const DISPLACEMENT_MATRIX = ((e, t) => `${e} 0 0 0 ${0.5 * (1 - e)}  0 ${t} 0 0 ${0.5 * (1 - t)}  0 0 1 0 0  0 0 0 1 0`)(REFRACTION_X / REFRACTION_SCALE, REFRACTION_Y / REFRACTION_SCALE);
const FILTER_HEIGHT = 64;
const FILTER_PADDING = 52;
const RIM_WIDTH = 1;
const HIGHLIGHT_OPACITY = 0.45;
const SHADOW_Y = 4;
const SHADOW_BLUR = 8;
const HAIRLINE_WIDTH = 0.75;
const INNER_HAIRLINE_WIDTH = 1.25;
const RIM_MASK = `linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0)`;
const FILL_BLEND_WIDTH = 0.008;
const SEGMENT_BLEND_WIDTH = 0.005;
const DRAG_SPRING = {
  stiffness: 0.55,
  damping: 0.3
};
const RELEASE_SPRING = {
  stiffness: 0.48,
  damping: 0.3
};
const THUMB_OVERSHOOT = 0.025;
const KICK_SPRING = {
  stiffness: 0.34,
  damping: 0.42
};
const PRESS_SPRING = {
  stiffness: 0.22,
  damping: 0.55
};
const KICK_DISTANCE = 7;
const KICK_DELAY = 90;
const MAX_OVERSHOOT = 0.16;
const DEMO_BACKGROUND = `linear-gradient(180deg, #F5F5F5 0%, #EFEFEF 100%)`;
function useTrackSpring(target, dragging, enabled) {
  let {
    value: r,
    velocity: i
  } = useDiscreteSpring(target, dragging ? DRAG_SPRING : RELEASE_SPRING, enabled);
  return {
    velocity: i,
    fill: clamp(r, 0, 1),
    thumb: clamp(r, -THUMB_OVERSHOOT, 1 + THUMB_OVERSHOOT)
  };
}
function useDiscreteSpring(target, {
  stiffness: stiffness,
  damping: damping
}, enabled = !0) {
  let [state, setState] = (0, React.useState)({
      value: target,
      velocity: 0
    }),
    position = (0, React.useRef)(target),
    velocity = (0, React.useRef)(0),
    latestTarget = (0, React.useRef)(target),
    frame = (0, React.useRef)(null);
  return (0, React.useEffect)(() => {
    if (latestTarget.current = target, !enabled) {
      position.current = target, velocity.current = 0, setState({
        value: target,
        velocity: 0
      });
      return;
    }
    let i = () => {
      let e = latestTarget.current - position.current;
      if (velocity.current = velocity.current * damping + e * stiffness, position.current += velocity.current, Math.abs(e) < 4e-4 && Math.abs(velocity.current) < 4e-4) {
        position.current = latestTarget.current, setState({
          value: position.current,
          velocity: 0
        });
        return;
      }
      setState({
        value: position.current,
        velocity: velocity.current
      }), frame.current = requestAnimationFrame(i);
    };
    return frame.current = requestAnimationFrame(i), () => {
      frame.current !== null && cancelAnimationFrame(frame.current);
    };
  }, [target, stiffness, damping, enabled]), state;
}
function useReducedMotionPreference() {
  let [e, t] = (0, React.useState)(!1);
  return (0, React.useEffect)(() => {
    let e = window.matchMedia(`(prefers-reduced-motion: reduce)`);
    t(e.matches);
    let n = e => t(e.matches);
    return e.addEventListener(`change`, n), () => e.removeEventListener(`change`, n);
  }, []), e;
}
function useGlassSupport() {
  let [e, t] = (0, React.useState)(!0);
  return (0, React.useEffect)(() => {
    let e = navigator.userAgent;
    (/iP(hone|od|ad)/.test(e) || /Macintosh/.test(e) && navigator.maxTouchPoints > 1) && t(!1);
  }, []), e;
}
function useBoundaryKick(e = !0) {
  let [t, n] = (0, React.useState)(0),
    r = (0, React.useRef)(null),
    i = useDiscreteSpring(t, KICK_SPRING, e).value;
  return (0, React.useEffect)(() => () => {
    r.current !== null && clearTimeout(r.current);
  }, []), {
    kicked: i,
    bump: (0, React.useCallback)(t => {
      e && (n(t), r.current !== null && clearTimeout(r.current), r.current = setTimeout(() => n(0), KICK_DELAY));
    }, [e]),
    kicking: t !== 0 || Math.abs(i) > 0.001
  };
}
function useTrackGeometry(e) {
  let t = (0, React.useRef)({
    origin: 0,
    travel: 1
  });
  return {
    geom: t,
    held: (0, React.useRef)(!1),
    measure: (0, React.useCallback)(() => {
      let n = e.current;
      return n && (t.current = {
        origin: n.getBoundingClientRect().left,
        travel: Math.max(1, n.offsetWidth)
      }), t.current;
    }, [e])
  };
}
function errorFunction(e) {
  let t = e < 0 ? -1 : 1,
    n = Math.abs(e),
    r = 1 / (1 + 0.3275911 * n);
  return t * (1 - ((((1.061405429 * r - 1.453152027) * r + 1.421413741) * r - 0.284496736) * r + 0.254829592) * r * Math.exp(-n * n));
}
function createLensMap(e, t, n, r) {
  let i = document.createElement(`canvas`);
  i.width = e, i.height = t;
  let a = i.getContext(`2d`);
  if (!a) return ``;
  let o = a.createImageData(e, t),
    s = o.data,
    c = e / 2,
    l = t / 2,
    u = Math.min(c, l),
    d = Math.min(n, u),
    f = u * r.depth,
    p = f > 0 ? 1 / (f * Math.SQRT2) : 1e6,
    m = u * r.edgeWidth,
    h = r.specAngle * Math.PI / 180,
    g = Math.cos(h),
    _ = Math.sin(h),
    v = (1 - r.glowSpread) * Math.SQRT2,
    y = r.glowSpread * Math.SQRT2,
    b = 0;
  for (let n = 0; n < t; n++) {
    let t = n + 0.5 - l;
    for (let n = 0; n < e; n++, b += 4) {
      let e = n + 0.5 - c,
        i = Math.abs(e) - c + d,
        a = Math.abs(t) - l + d,
        o = Math.max(i, 0),
        h = Math.max(a, 0),
        x = Math.hypot(o, h),
        S = x + Math.min(Math.max(i, a), 0) - d;
      if (S >= 0) {
        s[b] = 128, s[b + 1] = 128, s[b + 2] = 128, s[b + 3] = 255;
        continue;
      }
      let C, w;
      if (i > 0 || a > 0) {
        let n = 1 / Math.max(x, 1e-6);
        C = o * n * Math.sign(e), w = h * n * Math.sign(t);
      } else i > a ? (C = Math.sign(e), w = 0) : (C = 0, w = Math.sign(t));
      let T = clamp((u + S) / u, 0, 1),
        E = C * T,
        D = w * T,
        O = 0.5 * (1 + errorFunction((S + f) * p));
      s[b] = clamp(Math.round((0.5 - 0.5 * E * O) * 255), 0, 255), s[b + 1] = clamp(Math.round((0.5 - 0.5 * D * O) * 255), 0, 255);
      let k = Math.abs(E * g + D * _),
        A = 0;
      if (r.glow > 0) {
        let e = y > 0.001 ? clamp((k - v) / y, 0, 1) : 0;
        A += r.glow * e ** r.glowExp * O;
      }
      r.edge > 0 && (A += r.edge * Math.max(0, 1 + S / m) * k ** r.edgeExp), s[b + 2] = clamp(Math.round(127 * Math.min(1, A) + 128), 0, 255), s[b + 3] = 255;
    }
  }
  return a.putImageData(o, 0, 0), i.toDataURL();
}
function useLensMap(e) {
  let [t, n] = (0, React.useState)(null);
  return (0, React.useEffect)(() => {
    e && (cachedLensMap ||= createLensMap(MAP_WIDTH, MAP_HEIGHT, MAP_HEIGHT / 2, {
      depth: LENS_DEPTH,
      specAngle: SPECULAR_ANGLE,
      glow: SPECULAR_GLOW,
      glowSpread: GLOW_SPREAD,
      glowExp: GLOW_EXPONENT,
      edge: SPECULAR_EDGE,
      edgeWidth: EDGE_WIDTH,
      edgeExp: EDGE_EXPONENT
    }), n(cachedLensMap));
  }, [e]), t;
}
function lensGeometry(e, t, n) {
  let r = THUMB_WIDTH * (1 + PRESS_WIDTH_GROWTH * e),
    i = THUMB_HEIGHT * (1 + PRESS_HEIGHT_GROWTH * e),
    a = i / 2,
    o = CORNER_SKEW * t * n,
    s = CORNER_RIPPLE * t,
    c = t > 0.02 ? performance.now() / 130 : 0;
  return {
    w: r,
    h: i,
    rad: a,
    corners: [1 + o, 1 - o, 1 - o, 1 + o].map((e, t) => `${(a * (e + s * Math.sin(c + t * 1.7))).toFixed(2)}px`).join(` `)
  };
}
function RefractedTrack({
  frac: e,
  lens: t,
  trackW: n,
  kick: r,
  filterId: sourceFilterId,
  map: a,
  glass: s,
  ticks: c,
  children: l
}) {
  const instanceId = React.useId();
  const i = `${sourceFilterId}-${instanceId.replace(/:/g, "")}`;
  // Limit refraction to the rounded lens; never paint a rectangular page backdrop.
  const lensMask = `data:image/svg+xml,${encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="${t.w}" height="${t.h}"><rect width="100%" height="100%" rx="${t.rad}" fill="white"/></svg>`
  )}`;
  let {
      w: u,
      h: d
    } = t,
    f = e * n + r * KICK_DISTANCE - u / 2,
    p = (FILTER_HEIGHT - d) / 2,
    m = s && !!a && n > 0;
  return <div style={{
    position: `absolute`,
    left: 0,
    top: `50%`,
    width: `100%`,
    height: FILTER_HEIGHT,
    transform: `translateY(-50%)`,
    filter: m ? `url(#${i})` : `none`,
    pointerEvents: `none`
  }}>{m && <svg width={`0`} height={`0`} aria-hidden={`true`} style={{
      position: `absolute`
    }}><filter id={i} filterUnits={`userSpaceOnUse`} primitiveUnits={`userSpaceOnUse`} x={-FILTER_PADDING} y={-REFRACTION_SCALE} width={n + 2 * FILTER_PADDING} height={FILTER_HEIGHT + 2 * REFRACTION_SCALE} colorInterpolationFilters={`sRGB`}><feFlood floodColor={`rgb(128,128,128)`} floodOpacity={`1`} result={`flat`} /><feImage href={a ?? void 0} x={f} y={p} width={u} height={d} preserveAspectRatio={`none`} result={`lens`} /><feComposite in={`lens`} in2={`flat`} operator={`over`} result={`raw`} /><feColorMatrix in={`raw`} type={`matrix`} values={DISPLACEMENT_MATRIX} result={`map`} /><feDisplacementMap in={`SourceGraphic`} in2={`map`} scale={(REFRACTION_SCALE * (1 + 0.2 * CHROMATIC_SHIFT)).toFixed(2)} xChannelSelector={`R`} yChannelSelector={`G`} /><feColorMatrix type={`matrix`} values={`1 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1 0`} result={`dispR`} /><feDisplacementMap in={`SourceGraphic`} in2={`map`} scale={(REFRACTION_SCALE * (1 + 0.1 * CHROMATIC_SHIFT)).toFixed(2)} xChannelSelector={`R`} yChannelSelector={`G`} /><feColorMatrix type={`matrix`} values={`0 0 0 0 0  0 1 0 0 0  0 0 0 0 0  0 0 0 1 0`} result={`dispG`} /><feDisplacementMap in={`SourceGraphic`} in2={`map`} scale={REFRACTION_SCALE.toFixed(2)} xChannelSelector={`R`} yChannelSelector={`G`} /><feColorMatrix type={`matrix`} values={`0 0 0 0 0  0 0 0 0 0  0 0 1 0 0  0 0 0 1 0`} result={`dispB`} /><feComposite in={`dispR`} in2={`dispG`} operator={`arithmetic`} k1={`0`} k2={`1`} k3={`1`} k4={`0`} /><feComposite in2={`dispB`} operator={`arithmetic`} k1={`0`} k2={`1`} k3={`1`} k4={`0`} result={`bent`} /><feColorMatrix in={`map`} type={`matrix`} values={`0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  0 0 1 0 ${(-128 / 255).toFixed(4)}`} result={`spec`} /><feComposite in={`spec`} in2={`bent`} operator={`arithmetic`} k1={`0`} k2={SPECULAR_GAIN.toFixed(3)} k3={`1`} k4={`0`} result={`lit`} /><feImage href={lensMask} x={f} y={p} width={u} height={d} preserveAspectRatio={`none`} result={`window`} /><feComposite in={`lit`} in2={`window`} operator={`in`} result={`pane`} /><feComposite in={`SourceGraphic`} in2={`window`} operator={`out`} result={`rest`} /><feComposite in={`pane`} in2={`rest`} operator={`over`} /></filter></svg>}<div style={{
      position: `absolute`,
      left: 0,
      top: `50%`,
      width: `100%`,
      height: TRACK_HEIGHT,
      transform: `translateY(-50%)`,
      display: `flex`,
      gap: SEGMENT_GAP,
      borderRadius: TRACK_RADIUS
    }}>{l}</div>{c}</div>;
}
function TrackTicks({
  count: e,
  color: t
}) {
  return <div aria-hidden={`true`} style={{
    position: `absolute`,
    left: TICK_INSET,
    right: TICK_INSET,
    top: `50%`,
    marginTop: TRACK_HEIGHT / 2 + TICK_GAP,
    height: TICK_SIZE,
    pointerEvents: `none`
  }}>{Array.from({
      length: e
    }, (n, r) => <div style={{
      position: `absolute`,
      left: `${r / (e - 1) * 100}%`,
      top: 0,
      width: TICK_SIZE,
      height: TICK_SIZE,
      marginLeft: -TICK_SIZE / 2,
      borderRadius: `50%`,
      background: t
    }} key={r} />)}</div>;
}
function GlassThumb({
  frac: e,
  lens: t,
  kick: n,
  press: r,
  theme: i,
  sampleTrack: a,
  glass: o
}) {
  let {
    w: s,
    h: c,
    rad: l,
    corners: u
  } = t;
  a(clamp(e, 0, 1), sampleBuffer);
  let d = rgba(i.rimRest);
  return <div style={{
    position: `absolute`,
    left: `${e * 100}%`,
    top: `50%`,
    width: 0,
    height: 0,
    transform: `translateX(${(n * KICK_DISTANCE).toFixed(2)}px)`,
    pointerEvents: `none`
  }}><div className={`ws-slider-thumb`} style={{
      position: `absolute`,
      left: -s / 2,
      top: -c / 2,
      width: s,
      height: c,
      borderRadius: `${u} / ${l}px`,
      boxShadow: [`0 ${SHADOW_Y}px ${SHADOW_BLUR}px ${rgba(fadeColor(i.shadowRest.pool, 1 - r))}`, `0 0 0 ${HAIRLINE_WIDTH}px ${rgba(fadeColor(i.shadowRest.hair, 1 - r))}`, `inset 0 0 0 ${INNER_HAIRLINE_WIDTH}px ${rgba(fadeColor(i.shadowRest.inner, 1 - r))}`, `0 1px 1.5px ${rgba(fadeColor(i.shadowContact, r))}`, `0 3px 8px ${rgba(fadeColor(i.shadowPool, r))}`, `0 ${(2 + 3 * r).toFixed(1)}px ${(5 + 8 * r).toFixed(1)}px ${rgba([...sampleBuffer, (0.16 + 0.12 * r) * r])}`].join(`,`),
      background: rgba([...parseHex(i.thumb), o ? lerp(1, i.tint, r) : 1])
    }}><div style={{
        position: `absolute`,
        inset: 0,
        borderRadius: `inherit`,
        opacity: HIGHLIGHT_OPACITY * r,
        background: `linear-gradient(180deg, rgba(255,255,255,0.34) 0%, rgba(255,255,255,0) 30%, rgba(255,255,255,0) 86%, rgba(255,255,255,0.42) 100%)`
      }} /><div style={{
        opacity: r,
        position: `absolute`,
        inset: 0,
        borderRadius: `inherit`,
        boxSizing: `border-box`,
        padding: RIM_WIDTH,
        background: d,
        mask: RIM_MASK,
        maskComposite: `exclude`,
        WebkitMask: RIM_MASK,
        WebkitMaskComposite: `xor`
      }} /></div></div>;
}
function sliderStyle({
  dragging: e,
  overN: t,
  stretchDir: n,
  springing: r,
  focus: i
}) {
  return {
    position: `relative`,
    flex: 1,
    height: HIT_HEIGHT,
    padding: `0 ${HIT_INSET}px`,
    margin: `0 ${-HIT_INSET}px`,
    display: `flex`,
    alignItems: `center`,
    outline: `none`,
    touchAction: `none`,
    userSelect: `none`,
    WebkitUserSelect: `none`,
    WebkitTapHighlightColor: `transparent`,
    cursor: e ? `grabbing` : `pointer`,
    transform: `scaleX(${1 + 0.022 * t})`,
    transformOrigin: n < 0 ? `right center` : `left center`,
    transition: r ? `none` : `transform 0.32s cubic-bezier(0.22,1,0.36,1)`,
    "--ws-slider-focus": i
  };
}
function AppearanceLinearSlider({
  value: value,
  onChange: onChange,
  min = 0,
  max = 100,
  step = 1,
  label: label,
  id,
  valueText,
  background,
  trackColors,
  glassAtRest = false,
  disabled = false,
  showTicks = true,
  scheme = `light`
}) {
  let [dragging, setDragging] = (0, React.useState)(!1),
    [overdrag, setOverdrag] = (0, React.useState)(0),
    [keyboardMode, setKeyboardMode] = (0, React.useState)(!0),
    [trackWidth, setTrackWidth] = (0, React.useState)(INITIAL_TRACK_WIDTH),
    sliderRef = (0, React.useRef)(null),
    trackRef = (0, React.useRef)(null),
    grabOffset = (0, React.useRef)(0),
    {
      geom: geometry,
      held: held,
      measure: measure
    } = useTrackGeometry(trackRef),
    baseTheme = scheme === `dark` ? DARK_THEME : LIGHT_THEME,
    theme = background ? { ...baseTheme, page: background } : baseTheme,
    reducedMotion = useReducedMotionPreference(),
    {
      kicked: kick,
      bump: bump,
      kicking: kicking
    } = useBoundaryKick(!reducedMotion),
    track = useTrackSpring((value - min) / (max - min), dragging, !reducedMotion),
    press = useDiscreteSpring(dragging && !reducedMotion ? 1 : 0, PRESS_SPRING, !reducedMotion).value,
    speed = clamp(Math.abs(track.velocity) / VELOCITY_SCALE, 0, 1),
    glass = useGlassSupport(),
    lensMap = useLensMap(glass),
    sampleTrack = (e, t) => {
      if (trackColors?.length >= 2) {
        const position = clamp(e, 0, 1) * (trackColors.length - 1);
        const index = Math.min(Math.floor(position), trackColors.length - 2);
        mixTrackColors(trackColors[index], trackColors[index + 1], position - index, t);
        return;
      }
      let n = track.fill,
        r = n > 0 ? clamp((n - e) / FILL_BLEND_WIDTH + 0.5, 0, 1) : 0;
      if (r <= 0) {
        copyColor(theme.linear.trackRest, t);
        return;
      }
      mixTrackColors(theme.linear.fill[0], theme.linear.fill[1], clamp(e / n, 0, 1), t), r < 1 && blendInto(t, parseHex(theme.linear.trackRest), r);
    };
  (0, React.useEffect)(() => {
    let e = trackRef.current;
    if (!e || typeof ResizeObserver > `u`) return;
    let t = new ResizeObserver(() => setTrackWidth(e.getBoundingClientRect().width));
    return t.observe(e), () => t.disconnect();
  }, []);
  let quantize = (0, React.useCallback)(e => clamp(Math.round((min + e * (max - min)) / step) * step, min, max), [min, max, step]),
    handlePointerDown = e => {
      if (disabled) return;
      e.preventDefault(), setKeyboardMode(!1), sliderRef.current?.focus();
      let {
          origin: n,
          travel: r
        } = measure(),
        i = n + track.thumb * r,
        a = THUMB_WIDTH * (1 + PRESS_WIDTH_GROWTH * press) / 2;
      Math.abs(e.clientX - i) <= a ? grabOffset.current = e.clientX - i : (grabOffset.current = 0, onChange(quantize((e.clientX - n) / r))), held.current = !0, setDragging(!0), e.currentTarget.setPointerCapture?.(e.pointerId);
    },
    handlePointerMove = e => {
      if (disabled || !held.current) return;
      let {
          origin: n,
          travel: r
        } = geometry.current,
        i = (e.clientX - grabOffset.current - n) / r;
      setOverdrag(overshoot(i, 0, 1)), onChange(quantize(clamp(i, 0, 1)));
    },
    endDrag = () => {
      held.current = !1, setDragging(!1), setOverdrag(0);
    },
    handleKeyDown = a => {
      if (disabled) return;
      let o = a.shiftKey ? 10 * step : step,
        s = {
          ArrowRight: () => value + o,
          ArrowUp: () => value + o,
          ArrowLeft: () => value - o,
          ArrowDown: () => value - o,
          PageUp: () => value + 10 * step,
          PageDown: () => value - 10 * step,
          Home: () => min,
          End: () => max
        }[a.key];
      if (!s) return;
      a.preventDefault(), setKeyboardMode(!0);
      let c = s(),
        l = clamp(Math.round(c / step) * step, min, max);
      l === value && c !== value && bump(Math.sign(c - value)), onChange(l);
    },
    stretch = Math.max(clamp(Math.abs(overdrag) / MAX_OVERSHOOT, 0, 1), Math.abs(kick)),
    lens = lensGeometry(press, speed, Math.sign(track.velocity) || 1);
  return <div ref={sliderRef} id={id} role={`slider`} tabIndex={disabled ? -1 : 0} aria-disabled={disabled || undefined} aria-label={label} aria-valuetext={valueText} aria-valuemin={min} aria-valuemax={max} aria-valuenow={Math.round(value)} className={`ws-slider`} data-kb={keyboardMode ? `` : void 0} onKeyDown={handleKeyDown} onPointerDown={handlePointerDown} onPointerMove={handlePointerMove} onPointerUp={endDrag} onPointerCancel={endDrag} onLostPointerCapture={endDrag} style={sliderStyle({
    dragging: dragging,
    overN: stretch,
    stretchDir: overdrag < 0 || kick < 0 ? -1 : 1,
    springing: dragging || kicking,
    focus: theme.focus
  })}><div ref={trackRef} style={{
      position: `relative`,
      width: `100%`,
      height: TRACK_HEIGHT
    }}><RefractedTrack frac={track.thumb} lens={lens} trackW={trackWidth} kick={kick} filterId={`lens-linear`} map={lensMap} glass={glass} ticks={showTicks ? <TrackTicks count={TICK_COUNT} color={theme.tick} /> : null}><div style={{
          position: `relative`,
          flex: 1,
          borderRadius: TRACK_RADIUS,
          background: trackColors?.length >= 2 ? `linear-gradient(90deg, ${trackColors.join(', ')})` : theme.linear.trackRest
        }}>{!(trackColors?.length >= 2) && <div style={{
            position: `absolute`,
            inset: 0,
            width: `${track.fill * 100}%`,
            borderRadius: TRACK_RADIUS,
            background: `linear-gradient(90deg, ${theme.linear.fill[0]}, ${theme.linear.fill[1]})`
          }} />}</div></RefractedTrack><GlassThumb frac={track.thumb} lens={lens} kick={kick} press={glassAtRest ? 1 : press} theme={theme} sampleTrack={sampleTrack} glass={glass} /></div><style>{`
                /* An outline again, and it follows the border-radius. It only worked as a
           path while the shape was an svg; the box it would have drawn then was
           square and much bigger than the pill inside it. */
        .ws-slider[data-kb]:focus-visible .ws-slider-thumb {
          outline: 2px solid var(--ws-slider-focus);
          outline-offset: 2px;
        }
      `}</style></div>;
}
function AppearanceStepSlider({
  value: value,
  includeEndpoints = false,
  valueText,
  onChange: onChange,
  steps = 4,
  label: label,
  scheme = `light`
}) {
  let [dragging, setDragging] = (0, React.useState)(!1),
    [overdrag, setOverdrag] = (0, React.useState)(0),
    [keyboardMode, setKeyboardMode] = (0, React.useState)(!0),
    [trackWidth, setTrackWidth] = (0, React.useState)(INITIAL_TRACK_WIDTH),
    sliderRef = (0, React.useRef)(null),
    trackRef = (0, React.useRef)(null),
    {
      geom: geometry,
      held: held,
      measure: measure
    } = useTrackGeometry(trackRef),
    theme = scheme === `dark` ? DARK_THEME : LIGHT_THEME,
    reducedMotion = useReducedMotionPreference(),
    {
      kicked: kick,
      bump: bump,
      kicking: kicking
    } = useBoundaryKick(!reducedMotion),
    C = e => includeEndpoints ? (e - 1) / Math.max(1, steps - 1) : e / steps,
    track = useTrackSpring(C(value), dragging, !reducedMotion),
    press = useDiscreteSpring(dragging && !reducedMotion ? 1 : 0, PRESS_SPRING, !reducedMotion).value,
    speed = clamp(Math.abs(track.velocity) / VELOCITY_SCALE, 0, 1),
    glass = useGlassSupport(),
    lensMap = useLensMap(glass);
  (0, React.useEffect)(() => {
    let e = trackRef.current;
    if (!e || typeof ResizeObserver > `u`) return;
    let t = new ResizeObserver(() => setTrackWidth(e.getBoundingClientRect().width));
    return t.observe(e), () => t.disconnect();
  }, []);
  let stepAtPointer = e => {
      let {
        origin: t,
        travel: r
      } = geometry.current;
      return clamp(includeEndpoints ? Math.round((e - t) / r * (steps - 1)) + 1 : Math.round((e - t) / r * steps), 1, steps);
    },
    handlePointerDown = e => {
      e.preventDefault(), setKeyboardMode(!1), sliderRef.current?.focus(), measure(), held.current = !0, setDragging(!0), e.currentTarget.setPointerCapture?.(e.pointerId), onChange(stepAtPointer(e.clientX));
    },
    handlePointerMove = e => {
      if (!held.current) return;
      let {
        origin: r,
        travel: i
      } = geometry.current;
      setOverdrag(overshoot((e.clientX - r) / i, C(1), C(steps))), onChange(stepAtPointer(e.clientX));
    },
    endDrag = () => {
      held.current = !1, setDragging(!1), setOverdrag(0);
    },
    handleKeyDown = r => {
      let i = {
        ArrowRight: () => value + 1,
        ArrowUp: () => value + 1,
        ArrowLeft: () => value - 1,
        ArrowDown: () => value - 1,
        Home: () => 1,
        End: () => steps
      }[r.key];
      if (!i) return;
      r.preventDefault(), setKeyboardMode(!0);
      let a = i(),
        o = clamp(a, 1, steps);
      o === value && a !== value && bump(Math.sign(a - value)), onChange(o);
    },
    stretch = Math.max(clamp(Math.abs(overdrag) / MAX_OVERSHOOT, 0, 1), Math.abs(kick)),
    segmentCount = includeEndpoints ? Math.max(1, steps - 1) : steps,
    segmentWidth = (trackWidth - SEGMENT_GAP * (segmentCount - 1)) / segmentCount,
    filledWidth = track.fill * trackWidth,
    lens = lensGeometry(press, speed, Math.sign(track.velocity) || 1),
    segmentFraction = (segmentWidth + SEGMENT_GAP) / trackWidth;
  return <div ref={sliderRef} role={`slider`} tabIndex={0} aria-label={label} aria-valuemin={1} aria-valuemax={steps} aria-valuenow={value} aria-valuetext={valueText ?? `${value} of ${steps}`} className={`ws-slider`} data-kb={keyboardMode ? `` : void 0} onKeyDown={handleKeyDown} onPointerDown={handlePointerDown} onPointerMove={handlePointerMove} onPointerUp={endDrag} onPointerCancel={endDrag} onLostPointerCapture={endDrag} style={sliderStyle({
    dragging: dragging,
    overN: stretch,
    stretchDir: overdrag < 0 || kick < 0 ? -1 : 1,
    springing: dragging || kicking,
    focus: theme.focus
  })}><div ref={trackRef} style={{
      position: `relative`,
      width: `100%`,
      height: TRACK_HEIGHT
    }}><RefractedTrack frac={track.thumb} lens={lens} trackW={trackWidth} kick={kick} filterId={`lens-stepped`} map={lensMap} glass={glass}>{Array.from({
          length: segmentCount
        }, (e, t) => {
          let n = t * (segmentWidth + SEGMENT_GAP);
          return <div style={{
            position: `relative`,
            flex: 1,
            borderRadius: TRACK_RADIUS,
            background: theme.stepped.trackRest,
            overflow: `hidden`
          }} key={t}><div style={{
              position: `absolute`,
              inset: 0,
              width: clamp(filledWidth - n, 0, segmentWidth),
              backgroundImage: `linear-gradient(90deg, ${theme.stepped.fill[0]}, ${theme.stepped.fill[1]})`,
              backgroundSize: `${Math.max(1, filledWidth)}px 100%`,
              backgroundPosition: `-${n}px 0`,
              backgroundRepeat: `no-repeat`
            }} /></div>;
        })}</RefractedTrack><GlassThumb frac={track.thumb} lens={lens} kick={kick} press={press} theme={theme} sampleTrack={(e, t) => {
        let n = track.fill,
          r = n > 0 ? clamp((n - e) / FILL_BLEND_WIDTH + 0.5, 0, 1) : 0;
        if (r <= 0 ? copyColor(theme.stepped.trackRest, t) : (mixTrackColors(theme.stepped.fill[0], theme.stepped.fill[1], clamp(e / n, 0, 1), t), r < 1 && blendInto(t, parseHex(theme.stepped.trackRest), r)), trackWidth > 0 && e < 1) {
          let n = clamp((e % segmentFraction - segmentWidth / trackWidth) / SEGMENT_BLEND_WIDTH + 0.5, 0, 1);
          n > 0 && blendInto(t, parseHex(theme.page), 1 - n);
        }
      }} glass={glass} /></div><style>{`
                /* An outline again, and it follows the border-radius. It only worked as a
           path while the shape was an svg; the box it would have drawn then was
           square and much bigger than the pill inside it. */
        .ws-slider[data-kb]:focus-visible .ws-slider-thumb {
          outline: 2px solid var(--ws-slider-focus);
          outline-offset: 2px;
        }
      `}</style></div>;
}
function AppearanceSliderPair({
  level: level,
  onLevelChange: onLevelChange,
  risk: risk,
  onRiskChange: onRiskChange,
  steps = 4,
  scheme = `light`,
  showReadouts = !0
}) {
  let readoutStyle = {
    width: READOUT_WIDTH,
    flex: `none`,
    fontSize: READOUT_FONT_SIZE,
    lineHeight: 1,
    whiteSpace: `nowrap`,
    color: (scheme === `dark` ? DARK_THEME : LIGHT_THEME).ink,
    fontVariantNumeric: `tabular-nums`
  };
  return <div style={{
    display: `flex`,
    flexDirection: `column`,
    gap: PAIR_GAP
  }}><div style={{
      display: `flex`,
      alignItems: `center`,
      gap: READOUT_GAP
    }}><AppearanceLinearSlider value={level} onChange={onLevelChange} label={`Brightness`} scheme={scheme} />{showReadouts && <div style={readoutStyle}>{Math.round(level)}</div>}</div><div style={{
      display: `flex`,
      alignItems: `center`,
      gap: READOUT_GAP
    }}><AppearanceStepSlider value={risk} onChange={onRiskChange} steps={steps} label={`Risk level`} scheme={scheme} />{showReadouts && <div style={readoutStyle}>{risk}{` / `}{steps}</div>}</div></div>;
}
export { AppearanceLinearSlider, AppearanceStepSlider, AppearanceSliderPair };
