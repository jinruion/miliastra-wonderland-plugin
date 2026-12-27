// Orthographic visibility of opaque decorations. Depth is measured in metres.
import fs from 'node:fs'
const { parts, target } = JSON.parse(fs.readFileSync(0, 'utf8')),
  count = parts.length
const flat = parts.map((p) => new Float64Array(p.t.flat(2)))
const min = [Infinity, Infinity, Infinity],
  max = min.map((n) => -n)
for (const row of flat)
  for (let i = 0; i < row.length; i++) {
    let j = i % 3
    min[j] = Math.min(min[j], row[i])
    max[j] = Math.max(max[j], row[i])
  }
const c = min.map((v, i) => (v + max[i]) * 0.5)
const range = Math.hypot(...max.map((v, i) => v - min[i]))
const norm = (a) => a.map((x) => x / Math.hypot(...a))
const cross = ([x, y, z], [i, j, k]) => [y * k - z * j, z * i - x * k, x * j - y * i]
const train = [],
  test = []
for (let i = -1; i <= 1; i++)
  for (let j = -1; j <= 1; j++)
    for (let k = -1; k <= 1; k++) if (i || j || k) train.push(norm([i, j, k]))
for (let i = 0; i < 24; i++) {
  const t = (i + 0.5) * Math.PI * (3 - Math.sqrt(5)),
    v = (2 * (i + 0.5)) / 24 - 1,
    h = Math.sqrt(1 - v * v)
  test.push([Math.cos(t) * h, v, Math.sin(t) * h])
}
function render(v, N, keep, exclude) {
  const a = norm(cross(v, Math.abs(v[1]) > 0.99 ? [0, 0, 1] : [0, 1, 0])),
    b = cross(v, a)
  const id = new Int32Array(N * N).fill(-1),
    depth = new Float64Array(N * N).fill(-Infinity)
  const s = (N - 2) / range
  const x = new Float64Array(3),
    y = new Float64Array(3),
    d = new Float64Array(3)
  for (let i = 0; i < count; i++) {
    if (keep && !keep[i]) continue
    const p = flat[i]
    for (let off = 0; off < p.length; off += 9) {
      for (let l = 0; l < 3; l++) {
        const h = off + l * 3,
          X = p[h] - c[0],
          Y = p[h + 1] - c[1],
          Z = p[h + 2] - c[2]
        x[l] = N * 0.5 + s * (a[0] * X + a[1] * Y + a[2] * Z)
        y[l] = N * 0.5 + s * (b[0] * X + b[1] * Y + b[2] * Z)
        d[l] = v[0] * X + v[1] * Y + v[2] * Z
      }
      const dx = x[1] - x[0],
        dy = y[1] - y[0],
        ex = x[2] - x[0],
        ey = y[2] - y[0],
        det = dx * ey - dy * ex
      if (Math.abs(det) < 1e-10) continue
      const x1 = Math.ceil(Math.min(x[0], x[1], x[2]) - 0.5),
        x2 = Math.floor(Math.max(x[0], x[1], x[2]) - 0.5)
      const y1 = Math.ceil(Math.min(y[0], y[1], y[2]) - 0.5),
        y2 = Math.floor(Math.max(y[0], y[1], y[2]) - 0.5)
      for (let j = y1; j <= y2; j++)
        for (let k = x1; k <= x2; k++) {
          const xx = k + 0.5 - x[0],
            yy = j + 0.5 - y[0]
          const u = (xx * ey - yy * ex) / det,
            w = (yy * dx - xx * dy) / det
          if (u < -1e-9 || w < -1e-9 || u + w > 1.000000001) continue
          const z = d[0] + u * (d[1] - d[0]) + w * (d[2] - d[0]),
            idx = j * N + k
          if (exclude && exclude[idx] === i) continue
          if (z > depth[idx] + 1e-9) {
            id[idx] = i
            depth[idx] = z
          }
        }
    }
  }
  return { id, depth }
}
const movable = parts.map((_, i) => i).filter((i) => !parts[i].locked)
// Give silhouettes and colour boundaries explicit weight. Re-evaluate
// after each batch so that stacked pieces can protect one another.
function protect() {
  const keep = new Uint8Array(count).fill(1)
  const step = Math.ceil((count - target) / 4)
  for (let n = count; n > target; n -= step) {
    const weight = new Float64Array(count),
      peak = new Float64Array(count)
    for (const a of train) {
      const front = render(a, 512, keep),
        back = render(a, 512, keep, front.id),
        local = new Float64Array(count)
      for (let k = 0; k < front.id.length; k++) {
        const i = front.id[k],
          j = back.id[k]
        if (i < 0) continue
        const delta = front.depth[k] - back.depth[k]
        local[i] +=
          j < 0
            ? 18
            : 0.1 + (parts[i].rgb === parts[j].rgb ? 0 : 1.2) + Math.min(1, Math.max(0, delta) * 4)
      }
      for (let i = 0; i < count; i++) {
        weight[i] += local[i]
        peak[i] = Math.max(peak[i], local[i])
      }
    }
    const score = (i) => weight[i] + 4 * peak[i]
    const ids = movable.filter((i) => keep[i]).sort((a, b) => score(a) - score(b) || a - b)
    for (const i of ids.slice(0, Math.min(step, n - target))) keep[i] = 0
  }
  return keep
}

const keep = protect()
const rows = []
for (const angle of test) {
  const N = 768,
    full = render(angle, N)
  const trial = render(angle, N, keep)
  let total = 0,
    lost = 0,
    changed = 0,
    depthError = 0
  for (let k = 0; k < full.id.length; k++) {
    const i = full.id[k],
      j = trial.id[k]
    if (i < 0) continue
    total++
    if (j < 0) lost++
    if (j < 0 || parts[i].rgb !== parts[j].rgb) changed++
    if (j < 0 || Math.abs(full.depth[k] - trial.depth[k]) > 0.0625) depthError++
  }
  if (total) rows.push({ total, lost, changed, depthError })
}
const ids = parts.map((_, i) => i).filter((i) => keep[i])
console.log(JSON.stringify({ ids, rows }))
