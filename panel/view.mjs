// What there is to show, worked out from status.json and the time. The panel and the worker both use it.
// The fields of status.json are described in docs/files.md.

/** Without a sign of life for this many seconds the queue is stopped. The rule is in docs/files.md. */
export const ALIVE = 20
/** How to start the queue again. An older queue does not say how it is called. */
export const startOf = (state) => `${state.call ?? 'python ouroboros.py'} start`
export const STEPS = ['rebase', 'build', 'tests', 'land']
/** The share of a landing that each step usually takes. */
const SHARE = { rebase: 0.03, build: 0.54, tests: 0.4, land: 0.03 }

export const short = (branch) => branch.slice(branch.indexOf('/') + 1)
export const count = (number, one, many = one + 's') => `${number} ${number === 1 ? one : many}`

export function clock(seconds) {
  const whole = Math.max(0, Math.floor(seconds))
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`
}

export function ago(seconds) {
  const minutes = Math.max(0, Math.floor(seconds / 60))
  if (minutes < 1) return 'just now'
  if (minutes < 100) return `${minutes} min ago`
  return minutes < 2880 ? `${Math.floor(minutes / 60)} h ago` : `${Math.floor(minutes / 1440)} days ago`
}

/** How far the landing is, 0 to 1: the steps behind it, and the part of the present one. */
function progressOf(now, usual, time) {
  const step = now.steps.at(-1)
  const at = STEPS.indexOf(step?.name)
  if (at < 0) return 0
  const before = STEPS.slice(0, at).reduce((sum, name) => sum + SHARE[name], 0)
  let part = Math.min(0.95, (time - step.began) / ((usual || 180) * SHARE[step.name]))
  if (step.name === 'tests') part = now.tests?.all ? now.tests.done / now.tests.all : 0
  if (step.ended) part = 1
  return before + SHARE[step.name] * Math.max(0, Math.min(1, part))
}

/** What the panel says of whoever goes first. An older queue does not name the reason. */
const firstOf = (is, reason) => (is ? `goes first${reason ? `: ${reason}` : ''}` : undefined)

export function viewOf(status, time) {
  const { now, waiting, results } = status
  // A hand-in starts the queue, so it counts as a sign of life while nothing lands.
  const signs = [status.alive ?? 0, ...(now ? [] : waiting.map((each) => each.since ?? 0))]
  const sign = Math.max(...signs)
  const stopped = Boolean(now || waiting.length) && time - sign > ALIVE
  // The newest first, so a landing seen before a failure of the same branch came after it.
  const landed = new Set()
  const lately = results.map((result) => {
    if (result.state === 'landed') landed.add(result.branch)
    const open = result.state === 'failed' && !landed.has(result.branch)
    return { ...result, open, ago: ago(time - result.ended) }
  })
  const failed = new Set(lately.filter((each) => each.open).map((each) => each.branch)).size

  let landing = null
  if (now) {
    // A stopped landing does not go on: its clock ends with its last sign of life.
    const until = stopped ? (status.alive ?? now.steps.at(-1)?.began ?? now.began) : time
    const reached = now.steps.map((step) => step.name)
    const present = STEPS.indexOf(reached.at(-1))
    landing = {
      branches: now.branches,
      steps: STEPS.map((name, at) => ({
        name,
        state: at === present ? 'now' : at > present ? 'to come' : reached.includes(name) ? 'done' : 'not needed'
      })),
      step: STEPS[present] ?? 'rebase',
      split: !stopped && now.split ? now.split : null,
      tests: now.tests?.all && STEPS[present] === 'tests' ? now.tests : null,
      took: clock(until - now.began),
      usual: status.usual_seconds ? clock(status.usual_seconds) : null,
      progress: progressOf(now, status.usual_seconds, until)
    }
  }
  const state = stopped ? 'stopped' : landing ? 'working' : waiting.length ? 'waiting' : 'empty'
  return {
    state,
    // Since when, and at which step of a landing. Without any sign of life nobody knows when.
    stopped: stopped ? [sign && ago(time - sign), landing && `during ${landing.step}`].filter(Boolean).join(', ') : null,
    // As in the status bar, an older failure does not color what goes on now: its line stays.
    snake: failed && state === 'empty' ? 'failed' : state,
    failed,
    landing,
    waiting: waiting.map((each) => ({
      ...each,
      first: firstOf(each.first, each.first),
      again: each.held && each.again ? (stopped ? 'once it runs' : each.again > time ? `in ${Math.ceil((each.again - time) / 60)} min` : 'any moment now') : null
    })),
    lately,
    main: status.main,
    notUploaded: status.not_uploaded,
    // The count is as old as the file: an upload does not write it anew.
    counted: time - status.written > 600 ? ago(time - status.written) : null
  }
}

/** The builds of workers. The build of a landing is not among them, as it is a step of the landing. */
export function buildsOf(all, time, lack = null, reason = null) {
  const builds = all.filter((each) => each.kind !== 'landing')
  const name = (each) => (each.main ? 'Main checkout' : each.name)
  const now = builds.filter((each) => each.builds)
  const next = builds.filter((each) => !each.builds)
  return {
    now: now.map((each) => ({
      name: name(each), worker: each.main ? null : each.name, since: each.began ? `for ${clock(time - each.began)}` : '', waited: waitedBefore(each)
    })),
    lack: now.length ? lack : null,
    next: next.map((each) => ({ name: name(each), worker: each.main ? null : each.name, since: clock(time - each.asked), small: each.kind === 'small', ...(each.first && { first: firstOf(true, reason) }) })),
    text: [now.length && `${now.length} building`, next.length && `${next.length} waiting to build`].filter(Boolean).join(', ')
  }
}

/** The turns for other programs, of each kind who has one and who waits, in the order they get it. Whoever waits several times is one entry
 *  with its number, as only the first one counts in the order; and while the same one has a turn, the others go first. */
export function turnsOf(kinds, time, reason = null) {
  return kinds.map(({ name, title, about, tickets, why = null }) => {
    const who = (each) => ({ name: each.main ? 'Main checkout' : each.name, worker: each.worker })
    // The same name can belong to somebody else, if it is not known whose turn it is.
    const keyOf = (each) => JSON.stringify([who(each).name, each.worker ?? null])
    const marks = (each) => ({ ...(each.alone && { alone: true }), ...(each.first && !each.has && { first: firstOf(true, reason) }) })
    const has = tickets.filter((each) => each.has)
    const measures = has.find((each) => each.alone)
    const waiting = tickets.filter((each) => !each.has)
    const next = new Map()
    for (const each of waiting) {
      const key = keyOf(each)
      if (next.has(key)) next.get(key).times++
      else next.set(key, { ...who(each), since: clock(time - each.asked), times: 1, ...marks(each) })
    }
    const busy = new Set(has.map(keyOf))
    return {
      name,
      title: title ?? name[0].toUpperCase() + name.slice(1),
      about: about ?? 'Programs that take turns, so that the computer has room for each.',
      now: has.map((each) => ({ ...who(each), since: `for ${clock(time - (each.began ?? each.asked))}`, waited: waitedBefore(each), ...marks(each) })),
      next: [...next].sort(([a], [b]) => busy.has(a) - busy.has(b)).map(([, each]) => each),
      why: why ?? (measures && waiting.length ? `${who(measures).name} measures alone` : null),
      waiting: waiting.length
    }
  })
}

function waitedBefore({ asked, began }) {
  const minutes = began ? Math.floor((began - asked) / 60) : 0
  return minutes > 0 ? `waited ${minutes} min before` : ''
}

/** The numbers at the top: of landings, builds and turns how many go on now, and how many wait for that. A landing of a stopped queue does
 *  not go on. Whoever waits for several turns counts as often, as in the status bar. */
export function countsOf(view, builds, turns) {
  const sum = (numbers) => numbers.reduce((all, each) => all + each, 0)
  return [
    { label: view.state === 'stopped' && view.landing ? 'stopped' : 'landing', now: view.landing?.branches.length ?? 0, waiting: view.waiting.length, to: 'to land', held: view.state === 'stopped' },
    { label: 'building', now: builds.now.length, waiting: builds.next.length, to: 'to build', held: false },
    { label: 'running', now: sum(turns.map((each) => each.now.length)), waiting: sum(turns.map((each) => each.waiting)), to: 'to run', held: false }
  ]
}

/** How it stands in the few words of a status bar. They have to say what it is to somebody who does not know the queue. Red is only for a
 *  failure or a stop, and an older failure does not hide what lands now: the tooltip names it. */
export function barOf(state, time) {
  if (state.problem || !state.status) return { text: '🐍 Ouroboros', tone: 'neutral', tooltip: 'Ouroboros: open its panel to see what is missing' }
  const view = viewOf(state.status, time)
  const failed = view.failed ? `${count(view.failed, 'branch', 'branches')} failed and not landed since` : ''
  const waits = view.waiting.length ? `${count(view.waiting.length, 'branch waits', 'branches wait')} to land` : ''
  const building = buildsOf(state.builds ?? [], time).text
  const turns = turnsOf(state.turns ?? [], time).map((each) => `${each.title}: ${each.now.length} now, ${each.waiting} waiting`)
  const item = (text, tone, ...parts) =>
    ({ text: `🐍 ${text}`, tone, tooltip: ['Ouroboros, the landing queue', ...parts, failed, building && `Builds of workers: ${building}`, ...turns].filter(Boolean).join('. ').slice(0, 256) })
  if (view.state === 'stopped') return item('Queue stopped', 'danger', `Stopped${view.stopped ? ` ${view.stopped}` : ''}. Start it again: ${startOf(state)}`, waits)
  if (view.state === 'working') {
    const { branches, step, progress } = view.landing
    return item(`Landing ${Math.round(progress * 100)}%`, 'success', `Landing ${branches.map((each) => short(each.branch)).join(', ')}, at the step ${step}`, waits)
  }
  if (view.state === 'waiting') return item(`${view.waiting.length} waiting to land`, 'neutral', waits)
  if (view.failed) return item(`${view.failed} failed`, 'danger')
  return item('Ouroboros', 'neutral', 'Nothing to swallow')
}
