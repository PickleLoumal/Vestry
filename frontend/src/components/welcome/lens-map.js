// Lens-map algorithm recovered from Wealthsimple AppearanceSliderParts.jsx.
const clamp = (v, min, max) => Math.min(max, Math.max(min, v));
function errorFunction(e) {
  let t = e < 0 ? -1 : 1,
    n = Math.abs(e),
    r = 1 / (1 + 0.3275911 * n);
  return t * (1 - ((((1.061405429 * r - 1.453152027) * r + 1.421413741) * r - 0.284496736) * r + 0.254829592) * r * Math.exp(-n * n));
}
export function createLensMap(e, t, n, r) {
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
