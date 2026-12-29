'use strict';
(() => {
  // Index by |R1-R2| + |G1-G2| + |B1-B2|. The legend uses that sum divided by 3.
  const stops = [
    [0, 15, 16, 27],
    [8, 54, 38, 103],
    [32, 147, 51, 141],
    [64, 224, 65, 103],
    [128, 255, 134, 49],
    [192, 255, 206, 86],
    [255, 255, 250, 213],
  ];
  const colors = new Uint8ClampedArray(766 * 3);
  for (let i = 1; i < stops.length; i++) {
    const left = stops[i - 1],
      right = stops[i];
    for (let s = left[0] * 3; s <= right[0] * 3; s++) {
      const t = (s / 3 - left[0]) / (right[0] - left[0]);
      for (let ch = 0; ch < 3; ch++) colors[s * 3 + ch] = left[ch + 1] * (1 - t) + right[ch + 1] * t;
    }
  }
  const gradient =
    'linear-gradient(90deg,' +
    stops.map(([p, r, g, b]) => `rgb(${r},${g},${b}) ${(100 * p) / 255}%`).join(',') +
    ')';

  function commonSize(a, b) {
    if (!a || !b || a.width * b.height !== a.height * b.width) return null;
    return { width: Math.min(a.width, b.width), height: Math.min(a.height, b.height) };
  }
  function scaled(source, width, height) {
    // Bitmap-to-canvas resampling can differ from canvas-to-canvas resampling.
    // Rebuild the original full-size raster for archived and imported PNGs.
    if (source.naturalWidth && (source.naturalWidth !== width || source.naturalHeight !== height)) {
      const original = scaled(source, source.naturalWidth, source.naturalHeight).canvas;
      try {
        return scaled(original, width, height);
      } finally {
        original.width = 0;
      }
    }
    if (source.width === width && source.height === height && source.getContext) {
      return source.getContext('2d');
    }
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d', { alpha: false, willReadFrequently: true });
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(source, 0, 0, width, height);
    return ctx;
  }
  // Strip reads bound temporary memory for 4K recordings. Raw evidence canvases
  // contain the full visible images, never the surrounding workspace or letterbox.
  function compareFrames(a, b, size, out) {
    const { width, height } = size;
    const left = scaled(a, width, height),
      right = scaled(b, width, height);
    let dest;
    if (out) {
      if (out.width !== width || out.height !== height) {
        out.width = width;
        out.height = height;
      }
      dest = out.getContext('2d', { alpha: false });
    }
    let sum = 0;
    for (let y = 0; y < height; y += 256) {
      const rows = Math.min(height - y, 256);
      const l = left.getImageData(0, y, width, rows),
        r = right.getImageData(0, y, width, rows);
      const p = l.data,
        q = r.data;
      for (let i = 0; i < p.length; i += 4) {
        const d = Math.abs(p[i] - q[i]) + Math.abs(p[i + 1] - q[i + 1]) + Math.abs(p[i + 2] - q[i + 2]);
        sum += d;
        if (dest) {
          const j = 3 * d;
          p[i] = colors[j];
          p[i + 1] = colors[j + 1];
          p[i + 2] = colors[j + 2];
          p[i + 3] = 255;
        }
      }
      if (dest) dest.putImageData(l, 0, y);
    }
    return { width, height, mae: sum / (3 * width * height) };
  }
  // Read only the marked part of the common image grid. The outline is a
  // separate DOM element and is never sampled. Keep full precision for MAE.
  function regionStats(a, b, size, rect) {
    if (!size || !rect || !a || !b) return null;
    const { width, height } = size;
    const x = Math.round(rect.x * width),
      y = Math.round(rect.y * height);
    const w = Math.round((rect.x + rect.w) * width) - x,
      h = Math.round((rect.y + rect.h) * height) - y;
    if (w <= 0 || h <= 0 || x < 0 || y < 0 || x + w > width || y + h > height) return null;
    const first = scaled(a, width, height),
      second = scaled(b, width, height);
    const left = [0, 0, 0],
      right = [0, 0, 0];
    let total = 0;
    for (let row = 0; row < h; row += 256) {
      const rows = Math.min(h - row, 256);
      const p = first.getImageData(x, y + row, w, rows).data;
      const q = second.getImageData(x, y + row, w, rows).data;
      for (let i = 0; i < p.length; i += 4) {
        for (let j = 0; j < 3; j++) {
          left[j] += p[i + j];
          right[j] += q[i + j];
          total += Math.abs(p[i + j] - q[i + j]);
        }
      }
    }
    const mean = (sums) => sums.map((sum) => Math.round(sum / (w * h)));
    return { x, y, w, h, width, height, left: mean(left), right: mean(right), mae: total / (3 * w * h) };
  }
  Object.assign(ML, { gradient, compareFrames, commonSize, regionStats });
})();
