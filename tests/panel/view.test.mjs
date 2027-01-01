import { assert, test } from 'orca/testing'
import { barOf, buildsOf, countsOf, turnsOf, viewOf } from '../../panel/view.mjs'

const T = 1_000_000
const result = (branch, state, ended) => ({ branch, title: branch, state, ended, commit: 'c'.repeat(40), tip: null, step: null, reason: null, log: null })
const status = (more) => ({ written: T, alive: null, now: null, waiting: [], results: [], usual_seconds: 100, main: 'abc1234', not_uploaded: 0, ...more })
const step = (name, began, ended = null) => ({ name, began, ended })
const now = (steps, tests = null) => ({ branches: [{ branch: 'a/x', title: 'X' }], began: steps[0].began, steps, tests })
const one = { branch: 'a/y', title: 'Y', held: null, again: null }

test('nothing to do is empty, however old the sign of life is', () => {
  assert.equal(viewOf(status({}), T).state, 'empty')
  assert.equal(viewOf(status({ alive: T - 9999 }), T).state, 'empty')
})

test('stopped by the rule of the queue: work, and no sign of life for more than 20 seconds', () => {
  const state = (alive) => viewOf(status({ alive, waiting: [one] }), T).state
  assert.equal(state(T - 20), 'waiting')
  assert.equal(state(T - 21), 'stopped')
  assert.equal(state(null), 'stopped')
  assert.equal(viewOf(status({ now: now([step('rebase', T)]) }), T).state, 'stopped')
})

test('a branch handed in to an idle queue: it is about to start, and stopped only if it does not within 20 seconds', () => {
  const seen = (more) => viewOf(status(more), T).state
  const since = (...all) => all.map((seconds) => ({ ...one, since: T - seconds }))
  assert.equal(seen({ waiting: since(0) }), 'waiting')
  assert.equal(seen({ waiting: since(20) }), 'waiting')
  assert.equal(seen({ waiting: since(21) }), 'stopped')
  assert.equal(seen({ waiting: since(500, 1) }), 'waiting', 'the newest one starts it')
  assert.equal(seen({ waiting: since(1), alive: T - 900 }), 'waiting', 'it was killed long ago, and starts again')
  assert.equal(seen({ waiting: since(500, 21), alive: T - 900 }), 'stopped')
  assert.equal(seen({ waiting: since(1), alive: T - 900, now: now([step('build', T - 950)]) }), 'stopped', 'a landing that was cut off')
  assert.equal(barOf({ problem: null, status: status({ waiting: since(1) }) }, T).text, '🐍 1 waiting to land')
})

test('the snake is red for a failure only while nothing lands or waits', () => {
  const failed = [result('a/x', 'failed', 5)]
  const snake = (more) => viewOf(status({ results: failed, ...more }), T).snake
  const landing = now([step('build', T - 5)])
  assert.equal(snake({}), 'failed')
  assert.equal(snake({ alive: T, now: landing }), 'working')
  assert.equal(snake({ alive: T, waiting: [one] }), 'waiting', 'between two landings it does not turn red for a second')
  assert.equal(snake({ alive: T - 100, now: landing }), 'stopped')
  assert.equal(snake({ results: [] }), 'empty')
  assert.equal(viewOf(status({ results: failed, alive: T, now: landing }), T).failed, 1, 'the line about it stays')
})

test('says why the ring falls back after a split, and only while something lands', () => {
  const landing = { ...now([step('rebase', T)]), split: 'Not good together, now one by one' }
  const split = (more) => viewOf(status({ now: landing, ...more }), T).landing.split
  assert.equal(split({ alive: T }), 'Not good together, now one by one')
  assert.equal(split({ alive: T - 100 }), null, 'stopped')
  assert.equal(split({ alive: T, now: now([step('rebase', T)]) }), null, 'an older queue does not say it')
})

test('red until the same branch has landed', () => {
  const failed = (...results) => viewOf(status({ results }), T).failed
  assert.equal(failed(result('a/x', 'failed', 5)), 1)
  assert.equal(failed(result('a/y', 'landed', 9), result('a/x', 'failed', 5)), 1)
  assert.equal(failed(result('a/x', 'landed', 9), result('a/x', 'failed', 5)), 0)
  assert.equal(failed(result('a/x', 'failed', 9), result('a/x', 'landed', 5)), 1)
  assert.equal(failed(result('a/x', 'failed', 9), result('a/x', 'failed', 5)), 1)
})

test('the steps, the tests and the clock', () => {
  const steps = [step('rebase', T - 50, T - 49), step('tests', T - 40)]
  const { landing } = viewOf(status({ alive: T, now: now(steps, { done: 50, all: 100 }) }), T)
  assert.deepEqual(landing.steps.map((each) => each.state), ['done', 'not needed', 'now', 'to come'])
  assert.equal(landing.took, '0:50')
  assert.equal(landing.usual, '1:40')
  assert.ok(Math.abs(landing.progress - 0.77) < 1e-9)
})

test('the ring never goes back and never fills before the end', () => {
  let last = -1
  for (const [steps, tests] of [
    [[step('rebase', T - 1)], null], [[step('rebase', T - 500)], null], [[step('build', T)], null], [[step('build', T - 5000)], null],
    [[step('tests', T)], null], [[step('tests', T)], { done: 0, all: 9 }], [[step('tests', T)], { done: 9, all: 9 }], [[step('land', T - 60)], null]
  ]) {
    const { progress } = viewOf(status({ alive: T, now: now(steps, tests), usual_seconds: null }), T).landing
    assert.ok(progress >= last && progress < 1, `${progress} after ${last}`)
    last = progress
  }
})

test('a stopped landing has a stopped clock', () => {
  const view = viewOf(status({ alive: T - 100, now: now([step('build', T - 130)]) }), T)
  assert.equal(view.landing.took, '0:30')
})

test('a stopped queue says since when, and during which step', () => {
  const stopped = (more) => viewOf(status(more), T).stopped
  const cut = { alive: T - 1020, now: now([step('rebase', T - 1100, T - 1080), step('build', T - 1080)]) }
  assert.equal(stopped(cut), '17 min ago, during build')
  assert.equal(stopped({ waiting: [{ ...one, since: T - 300 }] }), '5 min ago', 'nobody has started it since the hand-in')
  assert.equal(stopped({ waiting: [one] }), '', 'nobody knows')
  assert.equal(stopped({ ...cut, alive: T }), null)
  assert.ok(barOf({ problem: null, status: status(cut) }, T).tooltip.includes('Stopped 17 min ago, during build. Start it again'))
})

test('the status bar says what it is, and is red only for a failure or a stop', () => {
  const bar = (more, builds = []) => barOf({ problem: null, status: status(more), builds }, T)
  const said = (more) => [bar(more).text, bar(more).tone]
  const failed = result('a/x', 'failed', 5)
  assert.deepEqual(said({}), ['🐍 Ouroboros', 'neutral'])
  assert.deepEqual(said({ waiting: [one] }), ['🐍 Queue stopped', 'danger'])
  assert.ok(barOf({ problem: null, call: 'python tools/ouroboros.py', status: status({ waiting: [one] }) }, T).tooltip.includes('python tools/ouroboros.py start'))
  assert.deepEqual(said({ alive: T, waiting: [one, one] }), ['🐍 2 waiting to land', 'neutral'])
  assert.deepEqual(said({ results: [failed] }), ['🐍 1 failed', 'danger'])
  const landing = { alive: T, now: now([step('tests', T)], { done: 1, all: 2 }) }
  assert.deepEqual(said(landing), ['🐍 Landing 77%', 'success'])
  assert.ok(bar(landing).tooltip.includes('Landing x, at the step tests'))
  assert.deepEqual(said({ ...landing, results: [failed] }), ['🐍 Landing 77%', 'success'])
  assert.ok(bar({ ...landing, results: [failed] }).tooltip.includes('1 branch failed'))
  assert.equal(barOf({ problem: 'no project', status: null }, T).tone, 'neutral')
})

test('the builds: who builds since when, who waits, and nothing if nobody does', () => {
  const build = (name, asked, began, more) => ({ name, main: false, kind: 'big', asked, began, builds: began !== null, ...more })
  const view = buildsOf([build('x', T - 500, T - 65), build('old', T - 180, null, { kind: null, builds: true }), build('y', T - 30, null, { kind: 'small' }),
    build('shop-1a2b3c4d', T - 9, T - 9, { kind: 'landing' }), build('shop', T - 5, T - 5, { main: true })], T)
  assert.deepEqual(view.now.map((each) => `${each.name} ${each.since}`), ['x for 1:05', 'old ', 'Main checkout for 0:05'])
  assert.deepEqual(view.now.map((each) => each.waited), ['waited 7 min before', '', ''])
  assert.equal(buildsOf([build('x', T, T)], T, 'memory is short').lack, 'memory is short')
  assert.equal(buildsOf([build('x', T, null)], T, 'memory is short').lack, null)
  assert.deepEqual(view.next, [{ name: 'y', worker: 'y', since: '0:30', small: true }])
  assert.equal(view.text, '3 building, 1 waiting to build')
  assert.equal(buildsOf([], T).text, '')
})

test('turns for other programs: in the order they get it, and one entry for whoever waits several times', () => {
  const turn = (name, asked, began, more) => ({ name, worker: name, main: false, asked, began, has: began !== null, ...more })
  const kind = { name: 'game', title: null, about: null, tickets: [turn('Pictures', T - 500, T - 65, { worker: null }), turn('Pictures', T - 400, null, { worker: null }),
    turn('x', T - 300, null), turn('Pictures', T - 200, null, { worker: null }), turn('x', T - 100, null), turn('shop', T - 30, null, { main: true, worker: null })] }
  const [view] = turnsOf([kind], T)
  assert.deepEqual([view.title, view.waiting], ['Game', 5])
  assert.deepEqual(view.now, [{ name: 'Pictures', worker: null, since: 'for 1:05', waited: 'waited 7 min before' }])
  assert.deepEqual(view.next, [{ name: 'x', worker: 'x', since: '5:00', times: 2 }, { name: 'Main checkout', worker: null, since: '0:30', times: 1 }, { name: 'Pictures', worker: null, since: '6:40', times: 2 }])
  assert.equal(turnsOf([{ ...kind, title: 'Test games' }], T)[0].title, 'Test games')
  assert.deepEqual([view.why, turnsOf([{ ...kind, why: 'it is big' }], T)[0].why], [null, 'it is big'])
  assert.ok(barOf({ problem: null, status: status({}), turns: [kind] }, T).tooltip.includes('Game: 1 now, 5 waiting'))
})

test('the numbers at the top: what lands, builds and runs, and what waits for each', () => {
  const build = (builds, kind = 'big') => ({ name: 'x', main: false, kind, asked: T, began: builds ? T : null, builds })
  const kind = (has, waits) => ({ name: 'film', tickets: Array.from({ length: has + waits }, (_, at) => ({ name: `x${at}`, worker: null, asked: T, began: at < has ? T : null, has: at < has })) })
  const counts = (more, builds = [], kinds = []) => countsOf(viewOf(status(more), T), buildsOf(builds, T), turnsOf(kinds, T))
  const said = (...all) => counts(...all).map((each) => `${each.now} ${each.label}, ${each.waiting} waiting ${each.to}`)
  assert.deepEqual(said({}), ['0 landing, 0 waiting to land', '0 building, 0 waiting to build', '0 running, 0 waiting to run'])
  assert.deepEqual(said({}, [build(true)], [kind(2, 6)]), ['0 landing, 0 waiting to land', '1 building, 0 waiting to build', '2 running, 6 waiting to run'])
  // The build of a landing is a step of it, and the kinds of turns count together.
  const landing = { now: now([step('build', T)]), waiting: [one, one] }
  assert.deepEqual(said({ ...landing, alive: T }, [build(true, 'landing'), build(false)], [kind(10, 11), kind(1, 1)]),
    ['1 landing, 2 waiting to land', '0 building, 1 waiting to build', '11 running, 12 waiting to run'])
  // A failure changes no number, and a stopped landing is not called one that goes on.
  assert.deepEqual(said({ results: [result('a/x', 'failed', 5)] }), said({}))
  assert.deepEqual(said({ ...landing, alive: T - 100 })[0], '1 stopped, 2 waiting to land')
  assert.deepEqual(counts({ ...landing, alive: T - 100 }).map((each) => each.held), [true, false, false])
  assert.deepEqual(said({ waiting: [one], alive: T - 100 })[0], '0 landing, 1 waiting to land')
})

test('two that wait under one name are one entry only if they are known to be the same worker', () => {
  const turn = (worker, began = null) => ({ name: 'x', worker, main: false, asked: T - 60, began, has: began !== null })
  const [view] = turnsOf([{ name: 'game', tickets: [turn(null, T - 5), turn('x'), turn(null), turn('x')] }], T)
  assert.deepEqual(view.next.map((each) => [each.worker, each.times]), [['x', 2], [null, 1]])
})

test('a measurement: that it waits or runs, and why nobody begins beside it', () => {
  const turn = (name, began, more) => ({ name, worker: name, main: false, asked: T - 60, began, has: began !== null, ...more })
  const of = (...tickets) => turnsOf([{ name: 'game', tickets }], T)[0]
  const waits = of(turn('x', T - 5), turn('timing', null, { alone: true }))
  assert.deepEqual([waits.next[0].alone, waits.now[0].alone, waits.why], [true, undefined, null])
  const runs = of(turn('timing', T - 5, { alone: true }), turn('x', null))
  assert.deepEqual([runs.now[0].alone, runs.why], [true, 'timing measures alone'])
  assert.equal(of(turn('timing', T - 5, { alone: true })).why, null, 'nobody waits')
})

test('what goes first says so, with the reason if the queue gives one', () => {
  const [kind] = turnsOf([{ name: 'game', tickets: [{ name: 'x', asked: T, began: null, has: false, first: true }, { name: 'y', asked: T, began: null, has: false }] }], T, 'the queue itself')
  assert.deepEqual(kind.next.map((each) => each.first), ['goes first: the queue itself', undefined])
  const builds = [{ name: 'x', main: false, kind: 'big', asked: T, began: null, builds: false, first: true }, { name: 'y', main: false, kind: 'small', asked: T, began: null, builds: false }]
  assert.deepEqual(buildsOf(builds, T).next.map((each) => each.first), ['goes first', undefined])
  assert.deepEqual(viewOf(status({ waiting: [{ ...one, first: 'the queue itself' }, one] }), T).waiting.map((each) => each.first), ['goes first: the queue itself', undefined])
})

test('builds are no work of the queue', () => {
  const builds = [{ name: 'x', main: false, kind: 'big', asked: T, began: T, builds: true }]
  const bar = barOf({ problem: null, status: status({}), builds }, T)
  assert.deepEqual([bar.text, bar.tone], ['🐍 Ouroboros', 'neutral'])
  assert.ok(bar.tooltip.includes('Nothing to swallow. Builds of workers: 1 building'))
})
