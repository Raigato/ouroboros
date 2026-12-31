// Stands in for Orca in an ordinary page, with made-up states of the queue. Not part of the plugin's work.
const wanted = new URLSearchParams(location.search)
document.documentElement.className = wanted.get('theme')
const T = Date.now() / 1000
const hash = (n) => ((n * 48271 * 7919) % 0xfffffff).toString(16).padStart(7, '4').padEnd(40, '0')
const entry = (branch, title, more = {}) => ({ branch: `team/${branch}`, title, worker: branch, commit: hash(title.length), ...more })
const ended = (n, minutes, state, branch, title, more = {}) =>
  entry(branch, title, { state, tip: state === 'landed' ? hash(n) : null, step: null, reason: null, log: `C:\\shop\\.git\\ouroboros\\logs\\${branch}.log`, ended: T - minutes * 60, seconds: 141, ...more })
const landed = [
  ended(71, 12, 'landed', 'saved-carts', 'A cart is still there after signing in on another device, with what was in both'),
  ended(52, 47, 'landed', 'price-labels', 'Prices show the tax of the country the parcel goes to'),
  ended(33, 190, 'landed', 'landing-queue', 'Ouroboros, the landing queue: hand in a branch and go on; it rebases, renews generated files, checks and moves main')
]
const failure = ended(90, 4, 'failed', 'vouchers', 'A voucher counts once for each order, not for each parcel', {
  step: 'tests', reason: '2 of 799 failed' })
const twin = entry('search-hints', 'Search offers words after three letters')
const queue = [
  entry('mail-texts', 'Mails about an order name the day it arrives', { since: T - 200, held: null, again: null }),
  entry('new-start-page', 'A calmer start page with the newest things first', { since: T - 700, held: 'In the main checkout stand in the way: pages/start.html (changed and not committed)', again: T + 170 })
]
const base = { written: T, alive: null, now: null, waiting: [], results: landed, usual_seconds: 141, main: '79b21d6', not_uploaded: 2 }
const step = (name, began, end) => ({ name, began: T - began, ended: end === null ? null : T - end })
const working = { branches: [entry('faster-lists', 'Long lists open at once and fill while you scroll'), twin], began: T - 104,
  steps: [step('rebase', 104, 102), step('build', 102, 25), step('tests', 25, null)], tests: { done: 412, all: 799 } }
const STATES = {
  working: { ...base, alive: T, now: working, waiting: queue },
  waiting: { ...base, alive: T, waiting: [queue[1], { ...queue[0], held: 'In the main checkout stand in the way: docs/mails.md (changed and not committed)', again: T + 40 }] },
  failed: { ...base, results: [failure, ...landed] },
  retry: { ...base, alive: T, now: { ...working, branches: [entry('vouchers', failure.title)], steps: [step('rebase', 40, 38), step('build', 38, null)], tests: null }, results: [failure, ...landed] },
  empty: { ...base, written: T - 7300, not_uploaded: 0 },
  stopped: { ...base, alive: T - 900, now: { ...working, began: T - 1000, steps: [step('rebase', 1000, 998), step('build', 998, null)], tests: null }, waiting: queue }
}
const build = (name, asked, began, kind = 'big') => ({ name, main: false, kind, asked: T - asked, began: began === null ? null : T - began, builds: began !== null })
const BUILDS = {
  builds: [build('faster-lists', 560, 131), build('mail-texts', 330, 74), build('winter-sale', 320, null), build('order-forms', 310, null),
    build('search-hints', 300, null, 'small'), build('night-colours', 290, null), build('user-names', 150, null), build('parcel-choice', 70, null, 'small')],
  both: [build('shop-1a2b3c4d', 79, 79, 'landing'), build('faster-lists', 560, 131), build('winter-sale', 320, null)]
}
const turn = (name, asked, began, worker = name) => ({ name, worker, main: false, asked: T - asked, began: began === null ? null : T - began, has: began !== null })
const FILMS = { name: 'film', title: 'Films and pictures', about: 'Programs that draw on the graphics card. Two at most, so that it stays free for you.', why: 'the graphics card is full: 9 of 16 GB are in use, 9 more are needed; small ones may pass it until 14:20', tickets: [
  turn('The picture maker', 520, 95, null), turn('winter-sale', 500, null), turn('The picture maker', 470, null, null), turn('night-colours', 410, null), turn('The picture maker', 390, null, null),
  turn('user-names', 300, null), turn('The picture maker', 120, null, null), turn('order-forms', 65, null)] }
BUILDS.turns = BUILDS.both
const FIRST = 'work on the queue itself'
const films = (why, ...tickets) => ({ name: 'film', title: 'Films and pictures', about: FILMS.about, why, tickets })
const TURNS = {
  turns: FILMS,
  waits: films('it measures alone, and winter-sale is running; who has ended by 14:20 may start before it',
    turn('winter-sale', 260, 140), { ...turn('faster-lists', 180, null), alone: true }, turn('user-names', 120, null), turn('order-forms', 65, null)),
  measures: films(null, { ...turn('faster-lists', 180, 48), alone: true }, turn('user-names', 120, null), turn('order-forms', 65, null)),
  first: films('the graphics card is full: 9 of 16 GB are in use, 9 more are needed; who has ended by 14:20 may start before it',
    turn('winter-sale', 260, 140), { ...turn('landing-queue', 20, null), first: true }, turn('user-names', 120, null), turn('order-forms', 65, null))
}
// The numbers at the top: two kinds of work without a landing, and all kinds with two digits.
const many = (number, make) => Array.from({ length: number }, (_, at) => make(at))
BUILDS.runs = [build('faster-lists', 60, 26)]
TURNS.runs = films('another one has just started', turn('order-forms', 290, 50), turn('The picture maker', 260, 18, null),
  ...['mail-texts', 'winter-sale', 'user-names', 'night-colours', 'search-hints', 'parcel-choice'].map((name, at) => turn(name, 239 - 40 * at, null)))
BUILDS.busy = [...many(11, (at) => build(`shelf-${at + 1}`, 400, 90 + at)), ...many(14, (at) => build(`box-${at + 1}`, 300 - at, null))]
TURNS.busy = films(null, ...many(12, (at) => turn(`lamp-${at + 1}`, 500, 95 + at)), ...many(26, (at) => turn(`door-${at + 1}`, 300 - at, null)))
BUILDS.first = [build('mail-texts', 330, 74), { ...build('landing-queue', 15, null), first: true }, build('search-hints', 300, null, 'small')]
STATES.builds = STATES.turns = STATES.waits = STATES.measures = STATES.empty
STATES.runs = STATES.empty
STATES.busy = { ...base, alive: T, now: { ...working, branches: many(10, (at) => entry(`road-${at + 1}`, `Road ${at + 1}`)) }, waiting: many(23, (at) => entry(`way-${at + 1}`, `Way ${at + 1}`, { since: T - 60, held: null, again: null })) }
STATES.first = { ...STATES.working, waiting: [entry('landing-queue', 'The queue says why the first one waits', { since: T - 30, held: null, again: null, first: FIRST }), ...queue] }
STATES.both = { ...STATES.working, now: { ...working, steps: [step('rebase', 81, 79), step('build', 79, null)], tests: null } }
STATES.several = STATES.working
// The picture of the readme: something lands, builds and runs, and somebody waits for each. Its text in the readme is made from the same numbers.
STATES.readme = { ...STATES.working, not_uploaded: 0, waiting: [queue[0]], results: [{ ...landed[0], tip: base.main.padEnd(40, '0') }, landed[1]] }
BUILDS.readme = [build('winter-sale', 131, 131), build('parcel-choice', 74, 74), build('night-colours', 48, null)]
TURNS.readme = films(null, turn('The picture maker', 260, 215, null), turn('new-start-page', 170, 95), turn('user-names', 80, null), turn('order-forms', 25, null))
const WORKERS = {
  'faster-lists': { title: 'Lists: open at once and fill while scrolling (Catalog)' }, 'mail-texts': { title: 'Mails about orders say the day of arrival, in all four languages (Texts)' },
  'winter-sale': { title: 'Winter sale: prices, banner and end date' }, 'landing-queue': { title: 'The queue: why the first one waits' }, 'search-hints': { title: 'Search: hints after three letters' }, 'order-forms': { title: null },
  'night-colours': { title: 'Night colours for the shop and the mails (Design)' }, 'parcel-choice': { title: 'Parcels: choose the day and the place' }, 'user-names': { title: 'Names: longer ones, and in every script' }, vouchers: { title: 'Vouchers: once for each order' }, 'saved-carts': { title: 'Carts stay after signing in' }, 'new-start-page': { title: 'Start page: calmer, newest first' }
}
const SEVERAL = [{ id: 'one', name: 'shop', bad: false }, { id: 'two', name: 'warehouse', bad: true }]
const name = wanted.get('state')
// Two bots, each with its own choice.
STATES.here = STATES.working
STATES.there = { ...base, alive: T, main: '4c1e8d0', not_uploaded: 0, waiting: [entry('shelf-numbers', 'Shelves are numbered by hall and row', { since: T - 40, held: null, again: null })],
  results: [ended(21, 9, 'landed', 'pick-lists', 'Pick lists follow the way through the halls'), ended(44, 66, 'landed', 'label-size', 'Labels fit the small boxes too')] }
const CHOICE = { several: 'one', here: 'one', there: 'two' }
const FINE = SEVERAL.map((each) => ({ ...each, bad: false }))
window.orca = {
  plugin: {
    on: () => ({ dispose() {} }),
    request: async (what) => what === 'worker.open' ? { opened: true } : what === 'log.get'
      ? { path: failure.log, cut: true, text: 'ok      orders/two-parcels\nFAILED  orders/voucher-once\n  expected 41.00, got 36.00\nFAILED  orders/voucher-total\n  expected 120.40, got 117.60\n797 passed, 2 failed' }
      : name === 'none' ? { problem: 'no project', status: null, builds: [], projects: [], project: null }
      : name === 'choose' || name === 'list' ? { problem: 'unchosen', status: null, builds: [], projects: name === 'list' ? [...FINE, { id: 'three', name: 'delivery', bad: false }] : SEVERAL, project: null }
      : name === 'fresh' ? { problem: 'no queue', status: null, builds: [], projects: FINE, project: 'two' }
      : { problem: null, call: 'python ouroboros.py', projects: name === 'several' ? SEVERAL : CHOICE[name] ? FINE : SEVERAL.slice(0, 1), project: CHOICE[name] ?? 'one', builds: BUILDS[name] ?? [], first: FIRST, turns: TURNS[name] ? [TURNS[name]] : [], workers: name === 'several' ? {} : WORKERS, lack: name === 'builds' ? 'memory is short' : null, status: STATES[name === 'log' ? 'failed' : name] }
  }
}
// A picture cannot show the list that the system opens, so it stands open in the page.
if (name === 'list') setTimeout(() => { document.querySelector('#pick').size = 4 }, 300)
if (name === 'log') setTimeout(() => document.querySelector('button[data-branch]').click(), 300)
