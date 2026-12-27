// What the play page does with a component game: read the rule decisions its script reports, and run it again with
// other parameter values before they are written back. browser.py puts this file in the page's worker, without the
// exports. Nothing here touches the page or the runtime, so the plugin's tests run it with Node.

const ACTION = 'MW.ACTION.1\t'

function observed(value) {
  if (value === '-') return null
  if (value === 'b0' || value === 'b1') return value === 'b1'
  if (value.startsWith('s')) return decodeURIComponent(value.slice(1))
  if (value.startsWith('n')) {
    const number = Number(value.slice(1))
    if (Number.isFinite(number)) return number
  }
  throw new Error('Invalid action report')
}

// The decisions in LOGS reported by the component script, in order. A plain print never counts as one.
export function readActions(logs, actions, previous = 0) {
  const rows = []
  for (const log of logs) {
    if (log.level !== 'info' || !log.text.startsWith(ACTION)) continue
    const fields = log.text.split('\t')
    const [, path, action, occurrence, accepted, reason, before, after, number] = fields
    if (fields.length !== 9 || number !== String(previous + rows.length + 1) ||
        !/^[1-9]\d*$/.test(occurrence) || !['b0', 'b1'].includes(accepted) ||
        !actions.some(port => port.path === path && port.action === action)) {
      throw new Error('脚本报告的动作与声明不符。请检查 observe 的动作名和参数。')
    }
    rows.push({path, action, occurrence: Number(occurrence), accepted: observed(accepted), reason: observed(reason),
      before: observed(before), after: observed(after), at: log.time})
  }
  return rows
}

function literal(value) {
  if (typeof value === 'boolean') return value ? 'true' : 'false'
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new Error('Nonfinite parameter')
    return String(value)
  }
  if (typeof value === 'string') return JSON.stringify(value).replace(/\\u([0-9a-f]{4})/g, (_, hex) => '\\u{' + hex + '}')
  throw new Error('Unsupported parameter')
}

// The values each behavior is created with when EDITS are made to the instances of MAP: the same rules the plugin
// uses to write the edits into the game description. An edit is {set, reset, members: {name: {set, reset}}}.
export function leafValues(instances, edits = {}) {
  const pick = (param, key, edit, follow) =>
    edit?.set && key in edit.set ? edit.set[key]
      : edit?.reset?.includes(key) ? follow ?? param.default
        : param.source === 'override' ? param.value : follow ?? param.value
  const result = {}
  for (const [name, row] of Object.entries(instances)) {
    const edit = edits[name]
    const own = {}
    for (const [key, param] of Object.entries(row.parameters)) own[key] = pick(param, key, edit)
    if (!row.members) {
      result[name] = own
      continue
    }
    for (const [member, child] of Object.entries(row.members)) {
      const local = edit?.members?.[member], values = {}
      for (const [key, param] of Object.entries(child.parameters)) {
        values[key] = pick(param, key, local, param.via ? own[param.via] : undefined)
      }
      result[name + '/' + member] = values
    }
  }
  return result
}

// SOURCE with each behavior created with VALUES. LEAVES lists every create call of the build in order, as browser.py
// found it, so the search here finds the same calls.
export function tunedSource(source, leaves, values) {
  let at = source.indexOf('\nlocal function create(')
  if (at < 0) throw new Error('No component factory')
  const parts = []
  let last = 0
  for (const leaf of leaves) {
    const found = source.indexOf(leaf.call, at)
    if (found < 0) throw new Error('Component call not found')
    const table = '{' + Object.keys(values[leaf.path]).sort()
      .map(key => '[' + literal(key) + ']=' + literal(values[leaf.path][key])).join(',') + '}'
    parts.push(source.slice(last, found), leaf.head, table, leaf.tail)
    last = at = found + leaf.call.length
  }
  parts.push(source.slice(last))
  return parts.join('')
}
