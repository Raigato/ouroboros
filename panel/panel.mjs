// Draws what the worker read. It asks once when it is shown, then hears of every change.
// Only the clocks go on by themselves; Orca closes this page while it is hidden.
import { ring } from './ring.mjs'
import { buildsOf, count, short, startOf, viewOf } from './view.mjs'

const FEW = 6
const MISSING = {
  'no project': ['No project with a landing queue', `Ouroboros shows the projects of Orca on this computer that have a landing queue. A project gets one with its first hand-in, in its folder: <code>python ouroboros.py hand-in</code>`],
  unchosen: ['Which project?', 'Several projects have a landing queue. Choose one above.'],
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

/** Leaves a part alone that has not changed, so that a selection or the focus in it stays. */
function draw(id, html) {
  if (drawn[id] === html) return
  drawn[id] = html
  const focused = at(id).contains(document.activeElement) ? document.activeElement.id : null
  at(id).innerHTML = html
  if (focused) at(focused)?.focus()
}

const branchLine = (each) => `<p class="quiet" title="${safe(each.branch)}">${safe(short(each.branch))}</p>`

/** Which project is shown. With a single one there is nothing to choose. */
function picker({ projects = [], project }) {
  if (projects.length < 2) return projects.length ? `<p class="quiet">${safe(projects[0].name)}</p>` : ''
  const elsewhere = projects.filter((each) => each.bad && each.id !== project).map((each) => each.name)
  const note = elsewhere.length ? `Something is wrong in ${elsewhere.join(', ')}` : ''
  return `<label class="quiet" for="pick">Project</label><select id="pick">${project ? '' : '<option value="" selected disabled>Choose a project</option>'}${
    projects.map((each) => `<option value="${safe(each.id)}"${each.id === project ? ' selected' : ''}>${safe(each.name)}${each.bad ? ' (!)' : ''}</option>`).join('')}</select>${
    note ? `<span class="mark" role="img" aria-label="${safe(note)}" title="${safe(note)}">!</span>` : ''}`
}

function headline(view, building) {
  if (view.state === 'stopped') return 'Stopped'
  if (view.state === 'working') return view.landing.branches.length > 1 ? `Landing ${view.landing.branches.length} together` : 'Landing'
  if (view.state === 'waiting') return count(view.waiting.length, 'branch waits', 'branches wait')
  return `Nothing to swallow.${building ? ` ${building}.` : ''}`
}

function top(view, building) {
  const left = view.notUploaded
  const uploaded = left === null ? 'never uploaded' : left ? `${count(left, 'commit')} not uploaded` : 'all uploaded'
  const progress = view.landing ? view.landing.progress : view.state === 'empty' ? 1 : 0
  const waits = view.waiting.length + (view.landing?.branches.length ?? 0)
  const notice = view.state === 'stopped'
    ? `<div class="notice" role="alert"><strong>Ouroboros is stopped</strong>${count(waits, 'branch is', 'branches are')} not landed, and nothing works on ${waits === 1 ? 'it' : 'them'}. Start it again in the folder of the project:<code>${safe(startOf(state))}</code></div>`
    : ''
  return `${notice}<div class="lead"><div class="snake ${view.failed ? 'failed' : view.state}">${ring(progress, view.state === 'working')}${
    view.landing ? `<span class="percent number">${Math.round(progress * 100)}%</span>` : ''}</div>
<div><h1>${headline(view, building)}</h1>${view.failed ? `<p class="bad">${count(view.failed, 'branch', 'branches')} failed</p>` : ''}
<p class="quiet">Main is ${safe(view.main)}, ${uploaded}${view.counted && left !== null ? ` (counted ${view.counted})` : ''}</p></div></div>`
}

function now({ landing, state: how }) {
  if (!landing) return ''
  const sign = { done: ' ✓', now: '', 'to come': '', 'not needed': '' }
  const steps = landing.steps.map(({ name, state: is }) =>
    `<li class="${is === 'not needed' ? 'skipped' : is === 'to come' ? '' : is}"${is === 'now' ? ' aria-current="step"' : ''} title="${upper(name)}: ${is}">${upper(name)}${sign[is]}</li>`)
  return `<h2>${how === 'stopped' ? 'Was landing' : 'Now'}</h2><ul>${landing.branches
    .map((each) => `<li class="item ${how === 'stopped' ? 'held' : 'now'}"><p class="title">${safe(each.title)}</p>${branchLine(each)}</li>`).join('')}</ul>
<ol class="steps">${steps.join('')}</ol><div class="times number"><span>${
    landing.tests ? `${landing.tests.done} of ${landing.tests.all} tests` : ''}</span><span>${landing.took}${landing.usual ? `, usually ${landing.usual}` : ''}</span></div>`
}

function waiting(view) {
  if (!view.waiting.length) return ''
  return `<h2>Waiting</h2><ol class="rows">${view.waiting.map((each, number) => `<li class="item${each.held ? ' held' : ''}"><span class="quiet number">${number + 1}</span><div>
<p class="title cut" title="${safe(each.title)}">${safe(each.title)}</p>${branchLine(each)}${
    each.held ? `<p class="why">Held: ${safe(each.held)}${each.again ? `<br>Tried again ${each.again}` : ''}</p>` : ''}</div></li>`).join('')}</ol>`
}

function builds({ now, next, text, lack }) {
  if (!text) return ''
  const row = (kind, name, since, more = '') => `<li class="item ${kind}"><div class="line"><span>${name}</span><span class="quiet number">${since}</span></div>${more ? `<p class="quiet">${more}</p>` : ''}</li>`
  return `<h2>Builds</h2><p class="quiet">Workers building their own unfinished work. These are not landings.</p>${lack ? `<p class="why">Slow at the moment: ${safe(lack)}.</p>` : ''}${
    now.length ? `<h3>Building</h3><ul>${now.map((each) => row('now', safe(each.name), each.since, each.waited)).join('')}</ul>` : ''}${
    next.length ? `<h3>Waiting for a turn to build</h3><ol>${next.map((each, at) => row('', `<span class="quiet number">${at + 1}</span> ${safe(each.name)}`, `${each.small ? 'small, ' : ''}${each.since}`)).join('')}</ol>` : ''}`
}

function lately(view) {
  if (!view.lately.length) return ''
  // A failure that still needs somebody is never folded away.
  const shown = view.lately.filter((each, number) => all || number < FEW || each.open)
  const rows = shown.map((each) => {
    const key = `log-${view.lately.indexOf(each)}`
    const failed = each.state === 'failed'
    const commit = (each.state === 'landed' ? each.tip || each.commit : each.commit)?.slice(0, 7)
    return `<li class="item ${each.open ? 'failed' : each.state === 'landed' ? 'landed' : ''}"><div class="line"><span class="state ${each.open ? 'bad' : each.state === 'landed' ? 'landed' : 'quiet'}">${
      failed && !each.open ? 'Failed, landed since' : upper(each.state)}</span><span class="quiet number">${each.ago}, ${safe(commit)}</span></div>
<p class="cut" title="${safe(each.title)}">${safe(each.title)}</p>${branchLine(each)}${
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
    for (const id of ['now', 'waiting', 'builds', 'lately']) draw(id, '')
    return
  }
  const view = viewOf(state.status, time())
  const building = buildsOf(state.builds ?? [], time(), state.lack)
  draw('top', top(view, building.text))
  draw('now', now(view))
  draw('waiting', waiting(view))
  draw('builds', builds(building))
  draw('lately', lately(view))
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
  if (button.id === 'back') closeLog()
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
  state = next
  show()
}
orca.plugin.on('status.changed', take)
orca.plugin.request('status.get').then(take, (error) => {
  if (!state) draw('top', `<h1>No answer from the plugin</h1><p>${safe(error.message)}</p>`)
})
setInterval(show, 1000)
