// Draws a picture with a limited number of turned rectangles, ellipses and triangles, the shapes interface image controls have.
// stdin: one line of JSON {width, height, count, effort, least, kinds, seed, opacity}, then width*height*4 bytes of RGBA.
// stdout: JSON {shapes: [[kind, cx, cy, w, h, degrees, r, g, b, a], ...] bottom to top, error, history}.
import {readFileSync} from 'node:fs';

const input = readFileSync(0);
const cut = input.indexOf(10);
const cfg = JSON.parse(input.subarray(0, cut).toString('utf8'));
const W = cfg.width, H = cfg.height, N = W * H, bytes = input.subarray(cut + 1);
let seed = (cfg.seed ?? 1) >>> 0;
const rnd = () => { seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
const gauss = () => Math.sqrt(-2 * Math.log(1 - rnd())) * Math.cos(6.283185307 * rnd());

const goal = new Float32Array(N * 4);
const margin = cfg.detail?.border ?? 0;
const importance = cfg.detail && new Float32Array(N).fill(1);
for (const [left, top, right, bottom, weight] of cfg.detail?.regions ?? []) {
  for (let y = top; y < bottom; y++) for (let x = left; x < right; x++) {
    const i = y * W + x;
    importance[i] = Math.max(importance[i], weight);
  }
}
for (let i = 0; i < N; i++) {
  const a = bytes[i * 4 + 3] / 255;
  for (let c = 0; c < 3; c++) goal[i * 4 + c] = bytes[i * 4 + c] / 255 * a;
  goal[i * 4 + 3] = a;
}

// A shape covers one run of pixels in every row: from L to R, with partly covered pixels at both ends.
const L = new Float64Array(H), R = new Float64Array(H);
let top = 0, bottom = 0, out = false, work = 0;     // work: pixels looked at, the clock of the search, so that every computer draws the same
function rows(s) {
  const rad = s.t * Math.PI / 180, co = Math.cos(rad), si = Math.sin(rad), a = s.w / 2, b = s.h / 2;
  if (s.k === 'ellipse') {
    const ey = Math.hypot(a * si, b * co);
    out = s.y - ey < 0 || s.y + ey > H;
    if (margin) {
      const ex = Math.hypot(a * co, b * si);
      out = s.x - ex < margin || s.x + ex > W - margin || s.y - ey < margin || s.y + ey > H - margin;
    }
    top = Math.max(0, Math.ceil(s.y - ey - .5)); bottom = Math.min(H - 1, Math.floor(s.y + ey - .5));
    for (let y = top; y <= bottom; y++) {
      const v = (y + .5 - s.y) / ey, mid = s.x + v * (a * a - b * b) * co * si / ey, half = a * b / ey * Math.sqrt(Math.max(0, 1 - v * v));
      L[y] = mid - half; R[y] = mid + half;
    }
    return;
  }
  const local = s.k === 'triangle' ? [[0, -b], [a, b], [-a, b]] : [[-a, -b], [a, -b], [a, b], [-a, b]];
  const p = local.map(([x, y]) => [s.x + x * co - y * si, s.y + x * si + y * co]);
  let lo = Infinity, hi = -Infinity;
  for (const q of p) { if (q[1] < lo) lo = q[1]; if (q[1] > hi) hi = q[1]; }
  out = lo < 0 || hi > H;
  if (margin) out = lo < margin || hi > H - margin || p.some(([x]) => x < margin || x > W - margin);
  top = Math.max(0, Math.ceil(lo - .5)); bottom = Math.min(H - 1, Math.floor(hi - .5));
  for (let y = top; y <= bottom; y++) { L[y] = Infinity; R[y] = -Infinity; }
  for (let i = 0; i < p.length; i++) {
    let [x0, y0] = p[i], [x1, y1] = p[(i + 1) % p.length];
    if (y0 > y1) [x0, y0, x1, y1] = [x1, y1, x0, y0];
    if (y1 - y0 < 1e-9) continue;
    const from = Math.max(top, Math.ceil(y0 - .5)), to = Math.min(bottom, Math.floor(y1 - .5)), k = (x1 - x0) / (y1 - y0);
    for (let y = from; y <= to; y++) { const x = x0 + (y + .5 - y0) * k; if (x < L[y]) L[y] = x; if (x > R[y]) R[y] = x; }
  }
}
const cover = (x, l, r) => Math.min(x + 1, r) - Math.max(x, l);

const LEAST = cfg.least ?? .05;     // a shape that makes less than this many pixels right is not worth a control
const INVALID = cfg.detail ? -Infinity : -1;
const SOLID = 4;     // something where the picture is empty is worse than a colour that is off: it shows against any background

// What is under a shape (B), and what the shapes over it let through (T) and add (C), inside one box.
const B = new Float32Array(N * 4), C = new Float32Array(N * 4), T = new Float32Array(N), rest = new Float32Array(N * 4);
const box = {x0: 0, y0: 0, x1: W - 1, y1: H - 1};
const E = new Float64Array(3);
let coverage = 0;

/** How much less wrong the picture is with this shape in the colour that suits it best; the colour is left in E. */
function gain(s) {
  rows(s);
  if (out) return INVALID;     // a control is drawn whole, also where it sticks out of the picture
  let w2 = 0, wa = 0, a0 = 0, s0 = 0, r1 = 0, g1 = 0, b1 = 0, area = 0;
  const from = Math.max(top, box.y0), to = Math.min(bottom, box.y1);
  work += 40;
  if (top < box.y0 && box.y0 > 0 || bottom > box.y1 && box.y1 < H - 1) return INVALID;
  for (let y = from; y <= to; y++) {
    const l = L[y], r = R[y];
    if (r <= l) continue;
    if (l < 0 || r > W) return INVALID;
    if (l < box.x0 || r > box.x1 + 1) return INVALID;
    const first = Math.floor(l), last = Math.min(W - 1, Math.ceil(r) - 1);
    work += last - first + 4;
    for (let x = first; x <= last; x++) {
      const i = y * W + x, j = i * 4, m = (x === first || x === last ? cover(x, l, r) : 1), w = T[i] * s.a * m;
      area += m;
      if (w <= 0) continue;
      const qr = rest[j] + w * B[j], qg = rest[j + 1] + w * B[j + 1], qb = rest[j + 2] + w * B[j + 2], qa = rest[j + 3] + w * B[j + 3];
      const weight = importance ? importance[i] : 1;
      s0 += weight * (qr * qr - rest[j] * rest[j] + qg * qg - rest[j + 1] * rest[j + 1] + qb * qb - rest[j + 2] * rest[j + 2] + SOLID * (qa * qa - rest[j + 3] * rest[j + 3]));
      const weighted = weight * w;
      w2 += weighted * w; r1 += weighted * qr; g1 += weighted * qg; b1 += weighted * qb; wa += weighted * qa;
    }
  }
  coverage = area;
  if (w2 < 1e-6 || area < (cfg.detail ? .5 : 1.5)) return INVALID;
  let better = -s0 + SOLID * (2 * wa - w2);
  const sums = [r1, g1, b1];
  for (let c = 0; c < 3; c++) { const v = Math.min(1, Math.max(0, sums[c] / w2)); E[c] = v; better += 2 * v * sums[c] - v * v * w2; }
  return better;
}
const paint = (s) => { const v = gain(s); if (Number.isFinite(v)) s.c = [E[0], E[1], E[2]]; return v; };

/** Look at the picture without shape `at` (or with a new one on top), inside a box. */
function look(shapes, at, x0, y0, x1, y1) {
  box.x0 = Math.max(0, Math.floor(x0)); box.y0 = Math.max(0, Math.floor(y0)); box.x1 = Math.min(W - 1, Math.ceil(x1)); box.y1 = Math.min(H - 1, Math.ceil(y1));
  for (let y = box.y0; y <= box.y1; y++) {
    B.fill(0, (y * W + box.x0) * 4, (y * W + box.x1 + 1) * 4); C.fill(0, (y * W + box.x0) * 4, (y * W + box.x1 + 1) * 4); T.fill(1, y * W + box.x0, y * W + box.x1 + 1);
  }
  for (let n = 0; n < shapes.length; n++) {
    if (n === at) continue;
    const s = shapes[n], reach = Math.sqrt(s.w * s.w + s.h * s.h) / 2 + 1, over = n > at && at >= 0, D = over ? C : B;
    if (s.x + reach < box.x0 || s.x - reach > box.x1 || s.y + reach < box.y0 || s.y - reach > box.y1) continue;
    rows(s);
    for (let y = Math.max(top, box.y0), end = Math.min(bottom, box.y1); y <= end; y++) {
      const l = Math.max(0, L[y]), r = Math.min(W, R[y]);
      if (r <= l) continue;
      const a = Math.floor(l), z = Math.min(W - 1, Math.ceil(r) - 1), first = Math.max(a, box.x0), last = Math.min(z, box.x1);
      work += Math.max(0, last - first);
      for (let x = first; x <= last; x++) {
        const i = y * W + x, j = i * 4, m = s.a * (x === a || x === z ? cover(x, l, r) : 1), k = 1 - m;
        D[j] = D[j] * k + s.c[0] * m; D[j + 1] = D[j + 1] * k + s.c[1] * m; D[j + 2] = D[j + 2] * k + s.c[2] * m; D[j + 3] = D[j + 3] * k + m;
        if (over) T[i] *= k;
      }
    }
  }
  for (let y = box.y0; y <= box.y1; y++) for (let x = box.x0; x <= box.x1; x++) {
    const i = y * W + x, j = i * 4;
    for (let c = 0; c < 4; c++) rest[j + c] = goal[j + c] - C[j + c] - T[i] * B[j + c];
  }
}
function wrong() { let sum = 0; for (let j = 0; j < N * 4; j++) sum += rest[j] * rest[j]; return sum / (N * 4); }

const kinds = cfg.kinds ?? ['rect', 'ellipse', 'triangle'], least = cfg.opacity ?? .3, big = Math.max(W, H);
const clean = (s) => { s.w = Math.min(2.2 * big, Math.max(.8, s.w)); s.h = Math.min(2.2 * big, Math.max(.8, s.h)); s.t = ((s.t % 360) + 360) % 360; s.a = Math.min(1, Math.max(least, s.a)); return s; };
function nudge(s, step) {
  const q = {...s, c: s.c}, size = Math.max(2, Math.sqrt(s.w * s.h)), pick = rnd() * 6 | 0;
  if (pick === 0) { q.x += gauss() * size * .25 * step; q.y += gauss() * size * .25 * step; }
  else if (pick === 1) { q.w *= Math.exp(gauss() * .35 * step); q.h *= Math.exp(gauss() * .35 * step); }
  else if (pick === 2) q.t += gauss() * 35 * step;
  else if (pick === 3) q.a = q.a > .97 && rnd() < .5 ? .85 : q.a + gauss() * .25 * step > .95 ? 1 : q.a + gauss() * .25 * step;
  else if (pick === 4) {     // one side moves, the opposite one stays
    const along = rnd() < .5, more = gauss() * .4 * step * (along ? q.w : q.h), rad = q.t * Math.PI / 180, way = rnd() < .5 ? 1 : -1;
    if (along) { q.w += more; q.x += way * more / 2 * Math.cos(rad); q.y += way * more / 2 * Math.sin(rad); } else { q.h += more; q.x -= way * more / 2 * Math.sin(rad); q.y += way * more / 2 * Math.cos(rad); }
  } else { q.x += gauss() * size * .1 * step; q.y += gauss() * size * .1 * step; q.t += gauss() * 12 * step; q.w *= Math.exp(gauss() * .12 * step); q.h *= Math.exp(gauss() * .12 * step); }
  if (rnd() < .04) q.k = kinds[rnd() * kinds.length | 0];
  return clean(q);
}
function climb(s, value, tries, step = 1) {
  let fails = 0;
  for (let n = 0; n < tries && fails < 60; n++) {
    const q = nudge(s, step * (1 - .85 * n / tries)), v = gain(q);
    if (v > value) { q.c = [E[0], E[1], E[2]]; s = q; value = v; fails = 0; } else fails++;
  }
  return [s, value];
}
const heap = new Float64Array(N);
/** A new shape on top where the picture, as it was last looked at, is most wrong. `care`: how much of the full search to spend on it. */
function propose(share, care = 1) {
  let sum = 0;
  for (let i = 0; i < N; i++) { const j = i * 4; sum += rest[j] ** 2 + rest[j + 1] ** 2 + rest[j + 2] ** 2 + SOLID * rest[j + 3] ** 2; heap[i] = sum; }
  const spot = () => { const v = rnd() * sum; let a = 0, z = N - 1; while (a < z) { const m = (a + z) >> 1; if (heap[m] < v) a = m + 1; else z = m; } return a; };
  const best = [], keep = Math.ceil(6 * care);
  for (let n = 0; n < 24 + 236 * care; n++) {
    const i = spot(), size = big * share * Math.exp(-4 * rnd()) + 1, s = clean({k: kinds[n % kinds.length], x: i % W + .5, y: (i / W | 0) + .5, w: size * Math.exp(gauss() * .5), h: size * Math.exp(gauss() * .5), t: rnd() * 360, a: rnd() < .7 ? 1 : .4 + rnd() * .6});
    const v = paint(s);
    if (best.length < keep || v > best[keep - 1][1]) { best.push([s, v]); best.sort((p, q) => q[1] - p[1]); best.length = Math.min(best.length, keep); }
  }
  let won = null;
  for (const [s, v] of best) { const got = climb(s, v, 40 + 120 * care); if (!won || got[1] > won[1]) won = got; }
  return won;
}

/** The picture as last looked at, with one more shape on top of it. */
function lay(s, dirty) {
  rows(s);
  for (let y = top; y <= bottom; y++) {
    const l = Math.max(0, L[y]), r = Math.min(W, R[y]);
    if (r <= l) continue;
    const a = Math.floor(l), z = Math.min(W - 1, Math.ceil(r) - 1);
    if (dirty) dirty.fill(1, (y * W + a) >> 7, ((y * W + z) >> 7) + 1);
    for (let x = a; x <= z; x++) {
      const j = (y * W + x) * 4, m = s.a * (x === a || x === z ? cover(x, l, r) : 1), k = 1 - m;
      B[j] = B[j] * k + s.c[0] * m; B[j + 1] = B[j + 1] * k + s.c[1] * m; B[j + 2] = B[j + 2] * k + s.c[2] * m; B[j + 3] = B[j + 3] * k + m;
      for (let c = 0; c < 4; c++) rest[j + c] = goal[j + c] - B[j + c];
    }
  }
}

const started = performance.now(), limit = cfg.effort * 1e6, history = [];
const late = (part) => work > limit * part;
let shapes = [];
/** Every shape again, knowing what lies over and under it. */
function settle(tries, step, until = limit, start = 0) {
  const worth = new Array(shapes.length).fill(Infinity);
  for (let n = start; n < shapes.length && work < until; n++) {
    const s = shapes[n], reach = Math.hypot(s.w, s.h) / 2 * 1.25 + 3;
    look(shapes, n, s.x - reach, s.y - reach, s.x + reach, s.y + reach);
    [shapes[n], worth[n]] = climb(s, paint(s), tries, step);
  }
  return worth;
}
/** The least useful shapes move to where they are needed more. */
function move(worth, share) {
  const spare = [...worth.keys()].sort((a, b) => worth[a] - worth[b]).slice(0, Math.max(1, Math.round(shapes.length * share)));
  for (const [s, was] of spare.map((n) => [shapes[n], worth[n]])) {
    if (late(.95)) break;
    const without = shapes.filter((q) => q !== s), got = (look(without, -1, 0, 0, W - 1, H - 1), propose(.6));
    if (got && got[1] > was * 1.02) shapes = [...without, got[0]];
  }
}
// A distribution over the remaining error. Only rebuild the blocks of 128 pixels
// touched by the last shape. This keeps thousands of proposals off the full canvas.
function errorSampler() {
  const blocks = Math.ceil(N / 128), dirty = new Uint8Array(blocks).fill(1), prefix = new Float64Array(blocks);
  function update() {
    let total = 0;
    for (let b = 0; b < blocks; b++) {
      const end = Math.min(N, (b + 1) * 128);
      if (dirty[b]) {
        let sum = 0;
        for (let i = b * 128; i < end; i++) {
          const j = i * 4;
          sum += rest[j] ** 2 + rest[j + 1] ** 2 + rest[j + 2] ** 2 + SOLID * rest[j + 3] ** 2;
          heap[i] = sum;
        }
        dirty[b] = 0;
      }
      total += heap[end - 1];
      prefix[b] = total;
    }
    return total;
  }
  function index(data, v, a, z) {
    while (a < z) { const m = (a + z) >> 1; if (data[m] <= v) a = m + 1; else z = m; }
    return a;
  }
  function sample() {
    const v = rnd() * prefix[blocks - 1], b = index(prefix, v, 0, blocks - 1);
    return index(heap, v - (b ? prefix[b - 1] : 0), b * 128, Math.min(N, (b + 1) * 128) - 1);
  }
  return {update, sample, dirty};
}

// Try strokes along a local edge as well as unconstrained shapes. Use the
// strongest colour channel so an edge of equal luminance still has a direction.
function tangent(i) {
  let best = 0, angle = 0;
  if (i < W || i >= N - W || i % W === 0 || i % W === W - 1) return angle;
  for (let c = 0; c < 4; c++) {
    const j = 4 * i + c, dx = goal[j + 4] - goal[j - 4], dy = goal[j + 4 * W] - goal[j - 4 * W];
    if (dx * dx + dy * dy > best) { best = dx * dx + dy * dy; angle = Math.atan2(dx, -dy) * 180 / Math.PI; }
  }
  return angle;
}

function refine({initial, opaque, border}) {
  shapes = initial.map(([k, x, y, w, h, t, r, g, b, a]) => ({k, x, y, w, h, t, c: [r / 255, g / 255, b / 255], a: a / 255}));
  const width = W - 2 * border, height = H - 2 * border;
  // One exact background avoids spending controls on the four edges of an opaque card.
  if (opaque) {
    const base = {k: 'rect', x: W / 2, y: H / 2, w: width, h: height, t: 0, a: 1};
    if (shapes.length) shapes[0] = {...base, c: shapes[0].c};
    else {
      look([], -1, 0, 0, W - 1, H - 1);
      paint(base);
      shapes.push(base);
    }
  }
  look(shapes, -1, 0, 0, W - 1, H - 1);
  let errors = errorSampler();
  // Sampling stays global. Score each proposal with the requested region weights.
  const minError = LEAST / Math.max(1, ...cfg.detail.regions.map(r => r[4]));
  for (let misses = 0; shapes.length < cfg.count && misses < 5 && errors.update() > minError;) {
    const best = [], n = shapes.length, scale = Math.sqrt(width * height / (n + 1));
    const keep = n < 200 ? 4 : 2;
    for (let j = 0; j < 32 * keep; j++) {
      const i = errors.sample(), stroke = j % 4 === 0;
      const size = Math.max(1, scale * Math.exp(.9 - 3.6 * rnd()));
      const s = clean({k: kinds[j % kinds.length], x: i % W + .5, y: (i / W | 0) + .5,
        w: size * (stroke ? 1.8 : Math.exp(gauss() * .5)), h: stroke ? 1 + size * .2 : size * Math.exp(gauss() * .5),
        t: stroke ? tangent(i) : rnd() * 360, a: rnd() < .7 ? 1 : .3 + rnd() * .7});
      const v = paint(s);
      if (best.length < keep || v > best[keep - 1][1]) {
        best.push([s, v]); best.sort((p, q) => q[1] - p[1]); best.length = Math.min(best.length, keep);
      }
    }
    const [s, improvement] = best.map(([q, v]) => climb(q, v, n < 200 ? 100 : 50)).sort((a, b) => b[1] - a[1])[0];
    if (improvement < LEAST) { misses++; continue; }
    shapes.push(s);
    lay(s, errors.dirty);
    misses = 0;
    if (shapes.length < cfg.count && [12, 30, 65, 150, 350].includes(shapes.length)) {
      settle(65, .45, Infinity, opaque ? 1 : 0);
      look(shapes, -1, 0, 0, W - 1, H - 1);
      errors = errorSampler();
    }
  }
  // Give earlier strokes a chance to reach underneath the finer details.
  const steps = cfg.count <= 150 && big <= 360 ? [.55, .4, .3, .22, .14, .08] : cfg.count <= 1000 ? [.38, .17] : [.24];
  for (const step of steps) {
    settle(58, step, Infinity, opaque ? 1 : 0);
  }
}

function classic() {
  // Few shapes first, settled before more join them: a shape that sticks out of the picture cannot be covered up later.
  // Many shapes get less search each, so that all of them are there when half of the work is done.
  const grown = limit * .55;
  let care = 1;
  while (shapes.length < cfg.count) {
    const more = Math.min(cfg.count, Math.max(shapes.length + 4, Math.ceil(shapes.length * 1.35))), before = shapes.length;
    look(shapes, -1, 0, 0, W - 1, H - 1);
    for (let misses = 0; shapes.length < more && misses < 8;) {
      const was = work, got = propose(1.2 * Math.pow(.3, shapes.length / Math.max(8, cfg.count)), care);
      if (!got || got[1] < LEAST) { misses++; continue; }
      misses = 0;
      shapes.push(got[0]); lay(got[0]);
      care = Math.min(1, Math.max(.02, care * Math.min(2, Math.max(.5, .7 * (grown - work) / (cfg.count - shapes.length + 1) / (work - was)))));
    }
    settle(60, .5, work + .5 * (grown - work) * (shapes.length - before) / (cfg.count - before));
    if (shapes.length < more) break;
  }
  look(shapes, -1, 0, 0, W - 1, H - 1); history.push(wrong());
  for (let round = 0; !late(1) && shapes.length; round++) {
    const worth = settle(90, .5 * Math.pow(.85, round) + .06);
    if (!late(.92)) move(worth, .12 * Math.pow(.9, round));
    look(shapes, -1, 0, 0, W - 1, H - 1); history.push(wrong());
  }
  // What no longer helps goes.
  for (let n = shapes.length - 1; n >= 0; n--) {
    const s = shapes[n], reach = Math.hypot(s.w, s.h) / 2 + 2;
    look(shapes, n, s.x - reach, s.y - reach, s.x + reach, s.y + reach);
    if (gain(s) < LEAST) shapes.splice(n, 1);
  }
}

if (cfg.detail) refine(cfg.detail);
else classic();
look(shapes, -1, 0, 0, W - 1, H - 1);
const tidy = (v, d = 3) => +v.toFixed(d);
process.stdout.write(JSON.stringify({
  shapes: shapes.map((s) => [s.k, tidy(s.x), tidy(s.y), tidy(s.w), tidy(s.h), tidy(s.t, 2), ...s.c.map((v) => Math.round(v * 255)), Math.round(s.a * 255)]),
  error: wrong(), work: work / 1e6, seconds: (performance.now() - started) / 1000, history}));
