// Geometry for the standalone study; coordinates are in Three.js world units.
export const SYMBOLS = ['₭', '¥', '$', '€', '£', '₩'];
export const COUNT = 9000;
export const DURATION = 2.6;
export const HOLD = 3.8;
export const DEPTH = 0.62;

export function seededRandom(initialSeed) {
  let seed = initialSeed;
  return () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 4294967296;
  };
}

function polygon(context, points) {
  context.beginPath();
  context.moveTo(...points[0]);
  for (const point of points.slice(1)) context.lineTo(...point);
  context.closePath();
  context.fill();
}

function spatialKey(x, y) {
  let key = 0;
  for (let bit = 0; bit < 10; bit++) {
    key |= ((x >> bit) & 1) << (bit * 2);
    key |= ((y >> bit) & 1) << (bit * 2 + 1);
  }
  return key;
}

export function createTargets() {
  return SYMBOLS.map((symbol, index) => {
    const random = seededRandom(7315821 + index * 1009);
    const mask = document.createElement('canvas');
    mask.width = mask.height = 800;
    const pen = mask.getContext('2d', { willReadFrequently: true });
    pen.fillStyle = '#fff';
    if (symbol === '₭') {
      pen.fillRect(190, 90, 94, 620);
      polygon(pen, [[268, 389], [521, 90], [637, 90], [368, 405], [642, 710], [521, 710], [268, 434]]);
      pen.fillRect(130, 370, 484, 52);
    } else if (symbol === '¥') {
      polygon(pen, [[143, 90], [258, 90], [400, 344], [542, 90], [657, 90], [449, 435], [449, 710], [351, 710], [351, 435]]);
      pen.fillRect(209, 411, 382, 53);
      pen.fillRect(209, 527, 382, 53);
    } else {
      pen.font = '700 680px Arial, sans-serif';
      pen.textAlign = 'center';
      pen.textBaseline = 'middle';
      pen.fillText(symbol, 400, 425);
    }
    const pixels = pen.getImageData(0, 0, 800, 800).data;
    const filled = [], edges = [];
    let left = 800, right = 0, top = 800, bottom = 0;
    const inside = (x, y) => x >= 0 && y >= 0 && x < 800 && y < 800
      && pixels[(y * 800 + x) * 4 + 3] > 180;
    for (let y = 0; y < 800; y += 2) {
      for (let x = 0; x < 800; x += 2) {
        if (!inside(x, y)) continue;
        filled.push([x, y]);
        if (!inside(x - 3, y) || !inside(x + 3, y) || !inside(x, y - 3) || !inside(x, y + 3)) edges.push([x, y]);
        left = Math.min(left, x); right = Math.max(right, x);
        top = Math.min(top, y); bottom = Math.max(bottom, y);
      }
    }
    const height = bottom - top;
    const centerX = (left + right) / 2, centerY = (top + bottom) / 2;
    const points = Array.from({ length: COUNT }, (_, i) => {
      // Front/back skins plus side walls and an interior volume; not a flat plane.
      const side = i % 10 < 2;
      const candidates = side ? edges : filled;
      const [x, y] = candidates[Math.floor(random() * candidates.length)];
      const z = side || i % 10 > 7 ? (random() - .5) * DEPTH
        : (i % 2 ? 1 : -1) * (DEPTH / 2 - random() * .035);
      return {
        x: (x - centerX + (random() - .5) * 2) / height * 4.4,
        y: -(y - centerY + (random() - .5) * 2) / height * 4.4,
        z,
        order: spatialKey(x, y) + (z / DEPTH + .5) * .01,
      };
    }).sort((a, b) => a.order - b.order);
    return Float32Array.from(points.flatMap(point => [point.x, point.y, point.z]));
  });
}

// The CPU capture and GPU shader use the same path, so rapid switches don't snap.
export function capturePositions(from, to, metadata, elapsed, output) {
  for (let i = 0; i < COUNT; i++) {
    const p = i * 3, m = i * 4;
    const t = Math.max(0, Math.min(1, (elapsed - metadata[m + 2]) / (DURATION - .32)));
    const ease = t * t * t * (t * (t * 6 - 15) + 10);
    const arc = Math.sin(Math.PI * t);
    const phase = metadata[m + 1];
    const dx = to[p] - from[p], dy = to[p + 1] - from[p + 1];
    const bend = Math.sin(phase) * .18;
    output[p] = from[p] + dx * ease - dy * arc * bend + Math.cos(phase + t * 4) * arc * .13;
    output[p + 1] = from[p + 1] + dy * ease + dx * arc * bend + Math.sin(phase + t * 4) * arc * .13;
    output[p + 2] = from[p + 2] + (to[p + 2] - from[p + 2]) * ease + Math.sin(phase + t * 3) * arc * .78;
  }
  return output;
}
