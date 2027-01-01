// Draws what the worker read. It asks once when it is shown, then hears of every change.
// Only the clocks go on by themselves; Orca closes this page while it is hidden.
import { ring } from './ring.mjs'
import { buildsOf, count, countsOf, short, startOf, turnsOf, viewOf } from './view.mjs'

const FEW = 6
const MISSING = {
  'no project': ['No project has Ouroboros yet', ''],
  'no queue': ['Nothing handed in yet', 'Ouroboros is set up in this project. Its landing queue shows here with the first hand-in.'],
  unchosen: ['Which project?', 'Choose one above. Each bot and each workspace keeps its own.'],
  'no list': ['Orca does not list the projects', 'So nothing can be shown. It is tried again every minute.'],
  unreadable: ['The status file cannot be read', 'It is there, but not in the form this panel knows.']
}

const at = (id) => document.getElementById(id)
const safe = (text) => String(text ?? '').replace(/[&<>"']/g, (sign) => `&#${sign.charCodeAt(0)};`)
const upper = (text) => text[0].toUpperCase() + text.slice(1)
const time = () => Date.now() / 1000

let state = null
let all = false
const drawn = {}

const tick = (text) => `<span class="tick">${text}</span>`

/** Leaves a part alone that has not changed, so that a selection, the focus or a tooltip in it stays. Of one where only clocks go on, it
 *  changes nothing but their text. */
function draw(id, html) {
  const texts = []
  const still = html.replace(/(<span class="tick">)([^<]*)/g, (_, before, text) => {
    texts.push(text)
    return before
  })
  if (drawn[id] === still) {
    at(id).querySelectorAll('.tick').forEach((each, number) => {
      if (each.textContent !== texts[number]) each.textContent = texts[number]
    })
    return
  }
  drawn[id] = still
  const focused = at(id).contains(document.activeElement) ? document.activeElement.id : null
  at(id).innerHTML = html
  if (focused) at(focused)?.focus()
}

/** Who of Orca works in this folder, or undefined. */
const workerOf = (name) => (name && Object.hasOwn(state.workers ?? {}, name) ? state.workers[name] : undefined)

/** A text that opens the worker. Its button reaches over the whole entry, so a click anywhere on it counts. */
function opener(where, name, text, more = '') {
  const { title } = workerOf(name)
  const hint = [title, more, `Open this worker (${name})`].filter(Boolean).join('\n')
  return `<button class="open" id="open-${where}-${safe(name)}" data-open="${safe(name)}" title="${safe(hint)}"><span class="one">${safe(text)}</span></button>`
}

/** Whose landing it is: the task of the worker if told, and the short name of the branch. */
function branchLine(each, where, told = true) {
  const name = `<p class="quiet small" title="${safe(each.branch)}">${safe(short(each.branch))}</p>`
  const worker = workerOf(each.worker)
  if (!worker) return `<p class="quiet" title="${safe(each.branch)}">${safe(short(each.branch))}</p>`
  if (told && worker.title) return opener(where, each.worker, worker.title, each.title) + name
  return `<div class="quiet">${opener(where, each.worker, short(each.branch), each.title)}</div>`
}
const opens = (name) => (workerOf(name) ? ' opens' : '')

/** Which project is shown, of those that have Ouroboros. With a single one there is nothing to choose. */
function picker({ projects = [], project }) {
  if (projects.length < 2) return projects.length ? `<p class="quiet">${safe(projects[0].name)}</p>` : ''
  const elsewhere = projects.filter((each) => each.bad && each.id !== project).map((each) => each.name)
  const note = elsewhere.length ? `Something is wrong in ${elsewhere.join(', ')}` : ''
  return `<label class="quiet" for="pick">Project</label><select id="pick" title="Each bot and each workspace keeps its own">${project ? '' : '<option value="" selected disabled>Choose a project</option>'}${
    projects.map((each) => `<option value="${safe(each.id)}"${each.id === project ? ' selected' : ''}>${safe(each.name)}${each.bad ? ' (!)' : ''}</option>`).join('')}</select>${
    note ? `<span class="mark" role="img" aria-label="${safe(note)}" title="${safe(note)}">!</span>` : ''}`
}

/** The state of the landing line. The numbers stand below it. */
function headline(view) {
  if (view.state === 'stopped') return 'Stopped'
  if (view.state === 'working') return view.landing.branches.length > 1 ? `Landing ${view.landing.branches.length} together` : 'Landing'
  return view.state === 'waiting' ? 'Waiting to land' : 'Nothing to swallow'
}

/** What goes on now, and below each number how many wait for the same. */
function numbers(counts) {
  return `<ul class="counts" aria-label="Now and waiting">${counts.map(({ label, now, waiting, to, held }) =>
    `<li class="${now ? (held ? 'held' : 'now') : ''}"><p class="${now ? '' : 'none'}"><strong class="number">${now}</strong> ${label}<span class="unseen">,</span></p><p class="small number ${
      waiting ? '' : 'none'}">${waiting} waiting<span class="unseen"> ${to}</span></p></li>`).join('')}</ul>`
}

function top(view, counts) {
  const left = view.notUploaded
  const uploaded = left === null ? 'never uploaded' : left ? `${count(left, 'commit')} not uploaded` : 'all uploaded'
  const progress = view.landing ? view.landing.progress : view.state === 'empty' ? 1 : 0
  const waits = view.waiting.length + (view.landing?.branches.length ?? 0)
  const notice = view.state === 'stopped'
    ? `<div class="notice" role="alert"><strong>Ouroboros is stopped</strong>${view.stopped ? `It stopped ${safe(view.stopped)}. ` : ''}${count(waits, 'branch is', 'branches are')} not landed, and nothing works on ${waits === 1 ? 'it' : 'them'}. Start it again in the folder of the project:<code>${safe(startOf(state))}</code></div>`
    : ''
  return `${notice}<div class="lead"><div class="snake ${view.snake}">${ring(progress, view.state === 'working')}${
    view.landing ? `<span class="percent number">${Math.round(progress * 100)}%</span>` : ''}</div>
<div><h1>${headline(view)}</h1>${view.landing?.split ? `<p>${safe(view.landing.split)}</p>` : ''}${view.failed ? `<p class="bad">${count(view.failed, 'branch', 'branches')} failed</p>` : ''}
<p class="quiet">Main is ${safe(view.main)}, ${uploaded}${view.counted && left !== null ? ` (counted ${view.counted})` : ''}</p></div></div>${numbers(counts)}`
}

function now({ landing, state: how }) {
  if (!landing) return ''
  const sign = { done: ' ✓', now: '', 'to come': '', 'not needed': '' }
  const steps = landing.steps.map(({ name, state: is }) =>
    `<li class="${is === 'not needed' ? 'skipped' : is === 'to come' ? '' : is}"${is === 'now' ? ' aria-current="step"' : ''} title="${upper(name)}: ${is}">${upper(name)}${sign[is]}</li>`)
  return `<h2>${how === 'stopped' ? 'Was landing' : 'Now'}</h2><ul>${landing.branches
    .map((each) => `<li class="item ${how === 'stopped' ? 'held' : 'now'}${opens(each.worker)}"><p class="title">${safe(each.title)}</p>${branchLine(each, 'now')}</li>`).join('')}</ul>
<ol class="steps">${steps.join('')}</ol><div class="times number"><span>${
    landing.tests ? `${landing.tests.done} of ${landing.tests.all} tests` : ''}</span><span>${tick(landing.took)}${landing.usual ? `, usually ${landing.usual}` : ''}</span></div>`
}

function waiting(view) {
  if (!view.waiting.length) return ''
  return `<h2>Waiting</h2><ol class="rows">${view.waiting.map((each, number) => `<li class="item${each.held ? ' held' : ''}${opens(each.worker)}"><span class="quiet number">${number + 1}</span><div>
<p class="title cut" title="${safe(each.title)}">${safe(each.title)}</p>${branchLine(each, 'waiting')}${
    each.first ? `<p class="quiet small">${safe(upper(each.first))}</p>` : ''}${
    each.held ? `<p class="why">Held: ${safe(each.held)}${each.again ? `<br>Tried again ${each.again}` : ''}</p>` : ''}</div></li>`).join('')}</ol>`
}

/** Somebody who has a turn, or with a place who waits for one. */
function row(where, place, { name, worker, since, waited, small, times, alone, first }) {
  const title = workerOf(worker)?.title
  const what = workerOf(worker) ? opener(place ? `${where}-next` : where, worker, title ?? name) : `<span class="one" title="${safe(name)}">${safe(name)}</span>`
  const more = [title && safe(name), alone && (place ? 'a measurement, runs alone' : 'measures alone'), first && safe(first), times > 1 && `waits ${times} times`, small && 'small', waited].filter(Boolean).join(', ')
  return `<li class="item ${place ? '' : 'now'}${opens(worker)}"><div class="line tight">${place ? `<span class="quiet number">${place}</span>` : ''}${what}<span class="quiet number since">${tick(since)}</span></div>${
    more ? `<p class="quiet small">${more}</p>` : ''}</li>`
}

function turns(kinds) {
  return kinds.map(({ name, title, about, now, next, why }) => `<div class="kind"><h2>${safe(title)}</h2><p class="quiet">${safe(about)}</p>${
    now.length ? `<h3>Running now</h3><ul>${now.map((each) => row(`turn-${name}`, 0, each)).join('')}</ul>` : ''}${
    next.length ? `<h3>Waiting for a turn</h3>${why ? `<p class="why">The first one waits: ${safe(why)}.</p>` : ''}<ol>${next.map((each, at) => row(`turn-${name}`, at + 1, each)).join('')}</ol>` : ''}</div>`).join('')
}

function builds({ now, next, text, lack }) {
  if (!text) return ''
  return `<h2>Builds</h2><p class="quiet">Workers building their own unfinished work. These are not landings.</p>${lack ? `<p class="why">Slow at the moment: ${safe(lack)}.</p>` : ''}${
    now.length ? `<h3>Building</h3><ul>${now.map((each) => row('build', 0, each)).join('')}</ul>` : ''}${
    next.length ? `<h3>Waiting for a turn to build</h3><ol>${next.map((each, at) => row('build', at + 1, each)).join('')}</ol>` : ''}`
}

function lately(view) {
  if (!view.lately.length) return ''
  // A failure that still needs somebody is never folded away.
  const shown = view.lately.filter((each, number) => all || number < FEW || each.open)
  const rows = shown.map((each) => {
    const key = `log-${view.lately.indexOf(each)}`
    const failed = each.state === 'failed'
    const commit = (each.state === 'landed' ? each.tip || each.commit : each.commit)?.slice(0, 7)
    return `<li class="item ${each.open ? 'failed' : each.state === 'landed' ? 'landed' : ''}${opens(each.worker)}"><div class="line"><span class="state ${each.open ? 'bad' : each.state === 'landed' ? 'landed' : 'quiet'}">${
      failed && !each.open ? 'Failed, landed since' : upper(each.state)}</span><span class="quiet number">${tick(each.ago)}, ${safe(commit)}</span></div>
<p class="cut" title="${safe(each.title)}">${safe(each.title)}</p>${
      // Who it was matters while somebody has something to do. The titles of the others say enough.
      branchLine(each, key, each.open)}${
      failed ? `<p class="reason${each.open ? ' bad' : ''}">${safe(upper(each.step || 'failed'))}: ${safe(each.reason)}</p>${
        each.log ? `<button id="${key}" data-branch="${safe(each.branch)}" data-ended="${each.ended}">Open log</button>` : ''}` : ''}</li>`
  })
  const more = view.lately.length - shown.length
  return `<h2>Lately</h2><ul class="rows">${rows.join('')}</ul>${more ? `<button id="more">Show ${more} older</button>` : ''}`
}

function show() {
  if (!state) return
  draw('project', picker(state))
  const missing = state.problem && MISSING[state.problem]
  if (missing) {
    draw('top', `<div class="lead"><div class="snake empty">${ring(0, false)}</div><div><h1>${missing[0]}</h1><div>${missing[1]}</div></div></div>`)
    for (const id of ['now', 'waiting', 'builds', 'turns', 'lately']) draw(id, '')
    return
  }
  const view = viewOf(state.status, time())
  const building = buildsOf(state.builds ?? [], time(), state.lack, state.first)
  const others = turnsOf(state.turns ?? [], time(), state.first)
  draw('top', top(view, countsOf(view, building, others)))
  draw('now', now(view))
  draw('waiting', waiting(view))
  draw('builds', builds(building))
  draw('turns', turns(others))
  draw('lately', lately(view))
}

async function openWorker(name) {
  let said = ''
  try {
    await orca.plugin.request('worker.open', { name })
  } catch (error) {
    said = `${name} cannot be opened: ${error.message}`
  }
  at('said').textContent = said
}

let back = null
async function openLog(button) {
  const { branch, ended } = button.dataset
  back = { id: button.id, scroll: window.scrollY }
  const page = at('log')
  const write = (path, text) => {
    page.innerHTML = `<button id="back">Back to the queue</button><h1>Log of ${safe(short(branch))}</h1><p class="quiet">${safe(path)}</p><pre>${safe(text)}</pre>`
  }
  write('', 'Reading…')
  at('queue').hidden = true
  page.hidden = false
  at('back').focus()
  const mine = back
  let answer
  try {
    answer = await orca.plugin.request('log.get', { branch, ended: Number(ended) })
  } catch (error) {
    answer = { path: '', text: `The log cannot be read: ${error.message}` }
  }
  if (back !== mine) return
  write(answer.path, (answer.cut ? 'The beginning is left out.\n\n' : '') + answer.text)
  at('back').focus({ preventScroll: true })
  // What went wrong stands at the end.
  window.scrollTo(0, document.documentElement.scrollHeight)
}

function closeLog() {
  at('log').hidden = true
  at('queue').hidden = false
  window.scrollTo(0, back.scroll)
  at(back.id)?.focus({ preventScroll: true })
  back = null
}

document.addEventListener('click', (event) => {
  const button = event.target.closest('button')
  if (!button) return
  if (button.dataset.open) openWorker(button.dataset.open)
  else if (button.id === 'back') closeLog()
  else if (button.id === 'more') {
    all = true
    show()
  } else openLog(button)
})
document.addEventListener('change', (event) => {
  if (event.target.id !== 'pick') return
  all = false
  orca.plugin.request('project.choose', { id: event.target.value }).then(take, (error) => {
    draw('top', `<h1>It could not be chosen</h1><p>${safe(error.message)}</p>`)
  })
})
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && back) closeLog()
})

const take = (next) => {
  // Another bot or workspace may be open now, with another project: the log is not from there.
  if (state && next.project !== state.project) {
    all = false
    if (back) closeLog()
  }
  state = next
  show()
}
orca.plugin.on('status.changed', take)
orca.plugin.request('status.get').then(take, (error) => {
  if (!state) draw('top', `<h1>No answer from the plugin</h1><p>${safe(error.message)}</p>`)
})
setInterval(show, 1000)
