// Reads status.json of the chosen project and the tickets of the builds when they change, tells the open panel and keeps the status bar
// item right.
import { watch } from 'node:fs'
import { stat } from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { barOf, viewOf } from './view.mjs'
import { workersOf } from './workers.mjs'
import { queueFolder, readAbout, readBuilds, readLog, readReserved, readStatus, readTurns } from './reader.mjs'

/** Between two looks at the date of the file, for what the watches do not tell. */
const LOOK = 5000
/** Between two looks at who the workers are. */
const LOOK_AT_WORKERS = 15000
/** Between two looks at the list of projects, and at how the ones that are not chosen are doing. */
const LOOK_AROUND = 60000
/** Of the files beside the tickets: a ticket itself, why the first one waits, and the mark of the last start. A ticket that is held open may tell of its
 *  own beginning only later. */
const SHOWS = /(^|[\\/])(\d{19}-\d+|why|last)$/
/** How many bots and workspaces keep their choice. Beyond that the one that chose longest ago is forgotten. */
const KEPT = 200
/** How whoever belongs to another project is called. */
const OTHERS = 'Another project'

let stop = () => {}

/** Whether both are the same folder, however they are written. */
function isSame(one, other) {
  const [a, b] = [one, other].map((each) => path.resolve(each))
  return process.platform === 'win32' ? a.toLowerCase() === b.toLowerCase() : a === b
}

export default function activate(orca) {
  let projects = [] // with Ouroboros: id, name, folder of the queue, and whether something is wrong there
  let around = 0
  let trouble = null
  let place = null // the bot or workspace that is open in Orca, by its id: each keeps its own choice
  let chosen = null
  let state = { problem: 'no project', status: null }
  let about = { call: null, tickets: null, turns: [] }
  let builds = []
  let turns = [] // for other programs than builds: of each kind who has one and who waits
  let lack = null // what builds are short of
  let workers = new Map() // by the name of their folder: workspace, terminal, and what their task is called
  let met = 0
  let asked = new Set()
  let noted = ''
  let clocks = null
  let date = null
  let watched = null // the folder of the queue that is watched
  let watcher = null
  let tickets = null // the folder of tickets that is watched
  let ticketWatcher = null
  let soon = null
  let bar = ''
  let ended = false

  function listen(folder, isMine, gone, recursive = false) {
    try {
      const mine = watch(folder, { persistent: false, recursive }, (_, name) => {
        if (name && !isMine(name)) return
        clearTimeout(soon)
        soon = setTimeout(look, 50)
      })
      mine.on('error', () => {
        mine.close()
        gone(mine)
      })
      return mine
    } catch {
      return null // The folder is not there yet: the next look tries again.
    }
  }

  function follow(folder) {
    if (folder !== watched || !watcher) {
      if (folder !== watched) date = null
      watcher?.close()
      watched = folder
      watcher = folder && listen(folder, (name) => name === 'status.json', (gone) => {
        if (watcher === gone) watcher = null
      })
    }
    if (about.tickets !== tickets) {
      ticketWatcher?.close()
      ticketWatcher = null
      tickets = about.tickets
    }
    // With all folders in it, also those of kinds of turns that come later.
    ticketWatcher ??= tickets && listen(tickets, (name) => SHOWS.test(name), (gone) => {
      if (ticketWatcher === gone) ticketWatcher = null
    }, true)
  }

  /** What the panel gets. It never hears of the projects without Ouroboros, nor of the ids of workspaces and terminals. */
  const shown = () => ({
    ...state, call: about.call, first: about.first ?? null, builds, turns: turns.map((kind) => ({ ...kind, tickets: kind.tickets.map(forPanel) })), lack, trouble, project: chosen?.id ?? null, projects: projects.map(({ id, name, bad }) => ({ id, name, bad })),
    workers: Object.fromEntries([...workers].map(([name, { title }]) => [name, { title }]))
  })

  /** A turn without its folder, and without its worker if the workspace that Orca knows by that name is another folder. */
  const forPanel = ({ folder, ...each }) => {
    const known = workers.get(each.worker)?.folder
    return { ...each, worker: known && !isSame(known, folder) ? null : each.worker }
  }

  /** The projects of this computer that have Ouroboros: its settings are there, or its queue already. */
  async function lookAround() {
    around = Date.now()
    let listed
    try {
      listed = (await orca.host.call('project.list')).projects
      trouble = null
    } catch (error) {
      trouble = error.message // What was found before stays.
      return
    }
    const found = []
    for (const { id, name, kind, hostId, path: checkout, hidden } of listed) {
      if (kind !== 'git' || hostId !== 'local' || hidden) continue
      const folder = await queueFolder(checkout).catch(() => null)
      const has = (...file) => stat(path.join(...file)).then((found) => found.isFile(), () => false)
      if (!folder || !((await has(folder, 'status.json')) || (await has(checkout, 'ouroboros.toml')))) continue
      const view = await readStatus(folder).then((status) => viewOf(status, Date.now() / 1000), () => null)
      found.push({ id, name, folder, bad: Boolean(view && (view.failed || view.state === 'stopped')) })
    }
    projects = found
  }

  /** Which bot or workspace is open. A bot is a workspace too: its folder. Without an answer it is the one from before. */
  async function lookWhere() {
    try {
      place = (await orca.host.call('workspace.readContext'))?.workspaceId ?? null
    } catch (error) {
      orca.log(`workspace.readContext: ${error.message}`)
    }
  }

  /** The choices, by the id of the bot or workspace: the id of the project. The oldest is the first. */
  async function choices() {
    const kept = await orca.settings.get('choices')
    return new Map(kept && typeof kept === 'object' ? Object.entries(kept) : [])
  }

  async function remember(kept, id) {
    kept.delete(place)
    kept.set(place, id)
    await orca.settings.set('choices', Object.fromEntries([...kept].slice(-KEPT)))
  }

  /** The project that the open workspace belongs to, if it has Ouroboros. */
  async function projectHere() {
    if (!place || projects.length < 2) return null
    const { workspaces } = await orca.host.call('workspace.list').catch(() => ({ workspaces: [] }))
    const id = workspaces.find((each) => each.id === place)?.projectId
    return projects.find((each) => each.id === id) ?? null
  }

  /** What was chosen here; else the project of the workspace, the one that was chosen last anywhere, or the only one there is. */
  async function choose() {
    const named = (id) => projects.find((each) => each.id === id)
    const kept = await choices()
    let next = named(kept.get(place)) ?? (await projectHere())
    if (!next) {
      next = named(await orca.settings.get('project'))
      // From now on it stays here, whatever is chosen elsewhere. A choice whose project is gone is kept, as it may come back.
      if (next && place && !kept.has(place)) await remember(kept, next.id)
    }
    next ??= projects.length === 1 ? projects[0] : null
    if (next?.id !== chosen?.id) met = 0
    chosen = next
    about = chosen ? await readAbout(chosen.folder) : { call: null, tickets: null, turns: [] }
  }

  async function readQueue() {
    if (!chosen) {
      state = { problem: projects.length ? 'unchosen' : trouble ? 'no list' : 'no project', status: null }
      return
    }
    const found = await stat(path.join(chosen.folder, 'status.json')).catch(() => null)
    if (!found) {
      if (date !== null) around = 0 // It was there: perhaps Ouroboros has been removed.
      date = null
      state = { problem: 'no queue', status: null }
      return
    }
    if (found.mtimeMs === date) return
    try {
      const status = await readStatus(chosen.folder)
      date = found.mtimeMs
      state = { problem: null, status }
    } catch (error) {
      // Tried again at the next look. What was read before stays, if it was from here.
      if (!state.status || date === null) state = { problem: 'unreadable', status: null }
      orca.log(`status.json: ${error.message}`)
    }
  }

  /** The builds of the chosen project. The tickets are those of the whole computer. */
  async function buildsHere() {
    if (!chosen || !about.tickets) return []
    const mine = []
    for (const { root, folder: _folder, ticket: _, ...each } of await readBuilds(about.tickets)) {
      if (await isHere(root)) mine.push(each)
    }
    return mine
  }
  const isHere = async (root) => (await queueFolder(root).catch(() => null))?.toLowerCase() === chosen.folder.toLowerCase()

  /** The turns for other programs. All of the computer stand in one order, so those of other projects are shown too, but not named. */
  async function turnsHere() {
    if (!chosen) return []
    return Promise.all((await readTurns(about)).map(async ({ tickets: all, why, ...kind }) => {
      const shown = await Promise.all(all.map(async ({ root, folder, name, main, asked, began, builds: has, alone, first }) => {
        const own = root !== folder // It is a name. Only if the ticket says which worktree that is, it is known whose turn it is.
        const here = folder !== null && (await isHere(folder))
        return { name: own || here ? name : OTHERS, folder, worker: here && !main ? name : null, main: here && main, asked, began, has, alone, first }
      }))
      // The reason names those who are running.
      return { ...kind, tickets: shown, why: shown.some((each) => each.name === OTHERS) ? null : why }
    }))
  }

  /** Asks Orca who belongs to the entries that are shown. Without an answer they look as if they had no worker. */
  async function meetWorkers() {
    const { now, waiting = [], results = [] } = state.status ?? {}
    const names = new Set([...(now?.branches ?? []), ...waiting, ...results].map((each) => each.worker).concat(builds.map((each) => !each.main && each.name), turns.flatMap((kind) => kind.tickets.map((each) => each.worker))).filter(Boolean))
    if (Date.now() - met < LOOK_AT_WORKERS && [...names].every((name) => asked.has(name))) return
    met = Date.now()
    asked = names
    workers = chosen ? await workersOf(orca, chosen.id, names).catch((error) => {
      orca.log(`workers: ${error.message}`)
      return new Map()
    }) : new Map()
    // For orca plugin logs: what Orca knows of them, without saying what they do.
    const all = [...workers.values()]
    const note = `workers: ${names.size} names, ${all.length} with a workspace, ${all.filter((each) => each.agents).length} with an agent, ${
      all.filter((each) => each.terminal).length} with a terminal, ${all.filter((each) => each.title).length} with a task`
    if (note !== noted) orca.log(note)
    noted = note
  }

  /** Memory or processor, by the same limits as the status command. */
  async function shortage() {
    const now = os.cpus().reduce((sum, { times }) => {
      const all = Object.values(times).reduce((a, b) => a + b, 0)
      return { idle: sum.idle + times.idle, all: sum.all + all }
    }, { idle: 0, all: 0 })
    // Two looks can follow each other at once, and a moment says nothing.
    const long = !clocks || now.all - clocks.all > 2000 * os.cpus().length
    const busy = clocks && long ? now.idle - clocks.idle < 0.05 * (now.all - clocks.all) : lack === 'the processor is busy'
    if (long) clocks = now
    if (!builds.some((each) => each.builds)) return null
    if (os.freemem() < 4 * 2 ** 30 || (await readReserved(about.tickets)) >= 80) return 'memory is short'
    return busy ? 'the processor is busy' : null
  }

  async function paint() {
    const next = barOf(shown(), Date.now() / 1000)
    if (JSON.stringify(next) === bar) return
    bar = JSON.stringify(next)
    await orca.host.call('statusBar.update', { id: 'queue', ...next })
  }

  // One look after the other, never two at once.
  let looking = Promise.resolve()
  let told = ''
  function look() {
    looking = looking.then(async () => {
      if (ended) return
      if (Date.now() - around >= LOOK_AROUND) await lookAround()
      await lookWhere()
      await choose()
      if (ended) return
      follow(chosen?.folder ?? null)
      await readQueue()
      builds = await buildsHere()
      turns = await turnsHere()
      lack = await shortage()
      await meetWorkers()
      if (ended) return
      const now = JSON.stringify(shown())
      if (now !== told) {
        told = now
        orca.panels.post('status.changed', shown())
      }
      await paint()
    }).catch((error) => orca.log(`look: ${error.message}`))
    return looking
  }

  orca.panels.handle('status.get', async () => {
    around = 0
    met = 0
    await look()
    return shown()
  })
  orca.panels.handle('project.choose', async ({ id }) => {
    // After the look that may be going on, as that can write a choice too.
    const written = looking.then(async () => {
      if (!projects.some((each) => each.id === id)) throw new Error('This project is not in the list any more.')
      await lookWhere()
      if (place) await remember(await choices(), id)
      await orca.settings.set('project', id)
    })
    looking = written.catch(() => {})
    await written
    await look()
    return shown()
  })
  orca.panels.handle('worker.open', async ({ name }) => {
    met = 0
    await look() // They may have gone, or have another terminal by now.
    const worker = workers.get(name)
    if (!worker) throw new Error('This worker is not there any more.')
    if (worker.terminal) {
      try {
        await orca.host.call('terminal.focus', { terminalId: worker.terminal })
        return { opened: true }
      } catch (error) {
        orca.log(`terminal.focus: ${error.message}`) // It was closed just now.
      }
    }
    await orca.host.call('workspace.open', { workspaceId: worker.workspace })
    return { opened: true }
  })
  orca.panels.handle('log.get', async ({ branch, ended: when }) => {
    const result = state.status?.results.find((each) => each.branch === branch && each.ended === when)
    if (!result?.log) throw new Error('This log is not in the list any more.')
    return readLog(chosen.folder, result.log)
  })
  const settings = orca.settings.onDidChange(look)
  const moves = orca.events.on('workspace.changed', () => { look() }) // Another bot or workspace is open.
  const timer = setInterval(look, LOOK)
  look()

  stop = async () => {
    ended = true
    settings.dispose()
    moves.dispose()
    clearInterval(timer)
    clearTimeout(soon)
    watcher?.close()
    ticketWatcher?.close()
    await looking
  }
}

export const deactivate = () => stop()
