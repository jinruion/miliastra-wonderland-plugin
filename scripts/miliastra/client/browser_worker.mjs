// Local-only worker: the plugin's client runtime, packed into the page by browser.py.
// Project data goes to the Lua VM, never to JavaScript's module loader.
let Session, normalizeCase, layers, apply, drawPaint, game, play, timer, lastPaint, tick, demo, recording, wasm, surface
let paused = false, scripts, reported = 0, actionCount = 0

async function load(runtime) {
  wasm = Uint8Array.from(atob(runtime.wasm), c => c.charCodeAt(0))
  return loadPacked(runtime, async urls => {
    ({Session, normalizeCase} = await import(urls.get('session.mjs')));
    ({layers, apply} = await import(urls.get('layout.mjs')));
    ({drawPaint} = await import(urls.get('canvas.mjs')))
  })
}

async function fresh() {
  play = new Session({wasm, project: game.project, scripts: scripts || game.scripts})
  await play.start(game.case.language)
  // A click by name must land on a real point of that control, through what covers it.
  play.clickAt = name => {
    const rt = play.rt
    for (const row of layers(rt)) {
      if (row.control.v.name !== name || !row.visible) continue
      for (const [u, v] of [[.5, .5], [.2, .5], [.8, .5], [.5, .2], [.5, .8]]) {
        const {x, y} = apply(row.matrix, row.box.left + row.box.width * u, row.box.bottom + row.box.height * v)
        if (x < 0 || x > rt.width || y < 0 || y > rt.height || rt.hit(x, y).control !== row.control) continue
        if (demo) postMessage({type: 'point', x, y})
        return play.pointer('click', x, y, {record: false})
      }
    }
    throw new Error('Click target could not be reached')
  }
  tick = 0
  lastPaint = null
  paused = false
  reported = 0
  actionCount = 0
}

// The rule decisions the script reported since the last look, with the tick they came in.
function report() {
  const logs = play.rt.logs
  if (!game.components?.trace || reported === logs.length || actionCount === null) return
  let rows
  try {
    rows = readActions(logs.slice(reported), game.components.actions, actionCount)
  } catch {
    // Keep the game playable, but never turn an invalid report into a regression.
    actionCount = null
    postMessage({type: 'invalidActions'})
    return
  }
  actionCount += rows.length
  reported = logs.length
  if (rows.length) postMessage({type: 'actions', tick, rows})
}

function check(snap) {
  if (snap.mountError || snap.logs.some(l => l.level === 'lua-error' || l.level === 'error')) {
    throw new Error('The local script failed during playback')
  }
}

function draw() {
  const snap = play.snapshot({paint: true})
  check(snap)
  const paint = JSON.stringify(snap.paint)
  if (paint === lastPaint) return
  if (lastPaint == null && !snap.paint.length) throw new Error('Empty first frame')
  lastPaint = paint
  if (!surface || surface.width !== snap.canvasWidth || surface.height !== snap.canvasHeight) surface = new OffscreenCanvas(snap.canvasWidth, snap.canvasHeight)
  drawPaint(surface.getContext('2d'), snap.paint, snap.canvasWidth, snap.canvasHeight)
  const bitmap = surface.transferToImageBitmap()
  const labels = snap.paint.filter(p => p.text).map(p => String(p.text).slice(0, 160)).slice(0, 64)
  postMessage({type: 'frame', bitmap, labels}, [bitmap])
}

function playDue() {
  while (demo.events.length && demo.events[0].t <= tick * demo.dt + 1e-9) {
    const event = demo.events.shift(), {kind, payload: p} = event
    if (kind === 'click') play.clickAt(p.name)
    else if (kind === 'pointer') play.pointer(p.type, p.x, p.y, {record: false})
    else play.apply(event)
    if (kind === 'pointer' && ['down', 'click'].includes(p.type)) postMessage({type: 'point', x: p.x, y: p.y})
  }
}

async function start(mode) {
  clearInterval(timer)
  await fresh()
  recording = mode === 'record' ? [] : null
  demo = null
  if (mode === 'demo') {
    const spec = normalizeCase(game.case)
    const end = Math.max(spec.duration || 0, ...spec.events.map(e => e.t), ...spec.asserts.map(a => a.at || 0))
    demo = {events: spec.events, end, dt: spec.dt}
    playDue()
  }
  postMessage({type: 'started', mode, tuned: !!scripts})
  report()
  draw()
  timer = setInterval(() => {
    if (paused) return
    try {
      play.step(demo ? demo.dt : 1 / 30)
      tick++
      if (demo) playDue()
      report()
      draw()
      if (demo && tick * demo.dt + 1e-9 >= demo.end) {
        clearInterval(timer)
        postMessage({type: 'finished'})
      }
      if (tick > 3600 && recording) discard()
    } catch (error) { trouble(error) }
  }, demo ? demo.dt * 1000 : 1000 / 30)
}

function discard() {
  recording = null
  postMessage({type: 'discarded'})
}

// Values the page tried may break the script. The round goes back to the build's values; anything else ends the page.
function trouble(error) {
  if (!scripts) return fail(error)
  clearInterval(timer)
  scripts = null
  postMessage({type: 'untuned', detail: String(error?.message || error).slice(0, 300)})
  start('play').catch(fail)
}

function fail(error) {
  clearInterval(timer)
  postMessage({type: 'failed', detail: String(error?.stack || error).slice(0, 800)})
  self.close()
}

self.onmessage = async ({data}) => {
  try {
    if (data.type === 'init') {
      game = data.game
      await load(data.runtime)
      await fresh()
      const result = await play.runCase(game.case)
      check(play.snapshot())
      if (!result.passed || !result.results.length) throw new Error('Self-test failed')
      await start('play')
      setInterval(() => postMessage({type: 'alive'}), 2000)
    } else if (data.type === 'start') {
      await start(data.mode)
    } else if (data.type === 'input' && !demo && !paused) {
      const {action, x, y} = data
      play.pointer(action, x, y, {record: false})
      if (recording) {
        if (recording.length < 600) recording.push({tick, action, x, y})
        else discard()
      }
      report()
      draw()
    } else if (data.type === 'mark') {
      paused = true
      postMessage({type: 'marker', trace: recording && {tick, events: recording}})
    } else if (data.type === 'hold') {
      paused = true
      postMessage({type: 'held', events: recording && [...recording]})
    } else if (data.type === 'resume') {
      paused = false
    } else if (data.type === 'tune') {
      // Other values for this round only. The page writes them back; the level is not touched here.
      const {instances, leaves} = game.components
      scripts = data.edits && [{...game.scripts[0], source: tunedSource(game.scripts[0].source, leaves, leafValues(instances, data.edits))}]
      await start('play')
    }
  } catch (error) { trouble(error) }
}
