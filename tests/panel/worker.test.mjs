// The worker on real files in a temporary folder, with Orca's stand-in for the host.
import { mkdir, mkdtemp, readdir, readFile, rename, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { afterEach, assert, beforeEach, mockHost, mountWorker, test } from 'orca/testing'
import * as main from '../../panel/worker.mjs'

let root, queue, worker, tickets
const status = (more) => ({ written: 1, alive: null, now: null, waiting: [], results: [], usual_seconds: null, main: 'aaaaaaa', not_uploaded: ['one', 'two'], ...more })

/** As the queue does it: a new file takes the place of the old one. */
async function write(value) {
  const next = path.join(queue, 'status.json.1.new')
  await writeFile(next, typeof value === 'string' ? value : JSON.stringify(value))
  await rename(next, path.join(queue, 'status.json'))
}
const project = (name, more) => ({ id: `id-${name}`, name, kind: 'git', hostId: 'local', path: path.join(root, name), ...more })
const start = async (projects = [project('game')], settings = {}) =>
  (worker = await mountWorker(main, { host: mockHost({ settings, results: { 'project.list': () => ({ projects, truncated: false }) } }) }))
/** Another project with a queue. */
async function another(name, value) {
  const folder = path.join(root, name, '.git', 'ouroboros')
  await mkdir(folder, { recursive: true })
  await writeFile(path.join(folder, 'status.json'), JSON.stringify(value))
}
async function until(holds, within = 3000) {
  const end = Date.now() + within
  while (!holds()) {
    assert.ok(Date.now() < end, 'it did not happen in time')
    await new Promise((done) => setTimeout(done, 20))
  }
}

beforeEach(async () => {
  root = await mkdtemp(path.join(tmpdir(), 'ouroboros-panel-'))
  queue = path.join(root, 'game', '.git', 'ouroboros')
  await mkdir(path.join(queue, 'logs'), { recursive: true })
  tickets = path.join(root, 'tickets')
})
afterEach(async () => {
  await worker?.deactivate()
  assert.deepEqual(worker?.refusals ?? [], [])
  worker = undefined
  await rm(root, { recursive: true, force: true })
})

test('reads the file, and tells the panel and the status bar of a change at once', async () => {
  await write(status({}))
  await start()
  const first = await worker.request('status.get')
  assert.equal(first.status.main, 'aaaaaaa')
  assert.equal(first.status.not_uploaded, 2)
  const before = Date.now()
  await write(status({ main: 'bbbbbbb', results: [{ branch: 'a/x', state: 'failed', ended: 5 }] }))
  await until(() => worker.posts.at(-1)?.payload.status?.main === 'bbbbbbb')
  assert.ok(Date.now() - before < 2000, 'the watch told of it, not the look every five seconds')
  await until(() => worker.host.callsOf('statusBar.update').at(-1)?.text === '🐍 1 failed')
})

test('says what is missing', async () => {
  await start([])
  assert.equal((await worker.request('status.get')).problem, 'no project')
  await worker.deactivate()
  await start([project('nowhere'), project('game')])
  assert.equal((await worker.request('status.get')).problem, 'no project')
  await write('{"half":')
  assert.equal((await worker.request('status.get')).problem, 'unreadable')
  await write(status({}))
  assert.equal((await worker.request('status.get')).problem, null)
})

test('offers only projects of this computer that are shown and have Ouroboros, and takes a single one by itself', async () => {
  await write(status({}))
  for (const name of ['far', 'hidden', 'plain']) await another(name, status({}))
  await start([project('game'), project('empty'), project('far', { hostId: 'ssh:x' }), project('hidden', { hidden: true }), project('plain', { kind: 'folder' })])
  const { projects, project: chosen, problem } = await worker.request('status.get')
  assert.deepEqual([projects, chosen, problem], [[{ id: 'id-game', name: 'game', bad: false }], 'id-game', null])
  assert.deepEqual(worker.host.callsOf('settings.set'), [])
})

test('with several it asks, remembers the project and not its folder, and marks one where something failed', async () => {
  await write(status({}))
  await another('second', status({ main: 'ccccccc', results: [{ branch: 'a/x', state: 'failed', ended: 5 }] }))
  await start([project('game'), project('second')])
  const first = await worker.request('status.get')
  assert.equal(first.problem, 'unchosen')
  assert.deepEqual(first.projects.map((each) => each.bad), [false, true])
  assert.equal((await worker.request('project.choose', { id: 'id-second' })).status.main, 'ccccccc')
  assert.equal(worker.host.callsOf('statusBar.update').at(-1).text, '🐍 1 failed')
  const kept = worker.host.data().settings
  assert.equal(kept.project, 'id-second')
  assert.ok(!JSON.stringify(kept).includes(path.basename(root)))
  await assert.rejects(() => worker.request('project.choose', { id: 'id-else' }), /not in the list/)
  await worker.deactivate()
  await rename(path.join(root, 'second'), path.join(root, 'moved'))
  await start([project('game'), project('second', { path: path.join(root, 'moved') })], { project: 'id-second' })
  assert.equal((await worker.request('status.get')).status.main, 'ccccccc')
})

test('finds the queue from a worktree', async () => {
  await write(status({}))
  const own = path.join(root, 'game', '.git', 'worktrees', 'side')
  await mkdir(own, { recursive: true })
  await writeFile(path.join(own, 'commondir'), '../..\n')
  await mkdir(path.join(root, 'side'))
  await writeFile(path.join(root, 'side', '.git'), `gitdir: ${own}\n`)
  await start([project('side')])
  assert.equal((await worker.request('status.get')).status.main, 'aaaaaaa')
})

test('opens a log of the list, and no file outside of the folder of logs', async () => {
  const good = path.join(queue, 'logs', 'x.log')
  await writeFile(good, 'first line\n' + 'more\n'.repeat(60000) + 'the end')
  await writeFile(path.join(root, 'private.txt'), 'private')
  await write(status({ results: [
    { branch: 'a/x', state: 'failed', ended: 5, log: good },
    { branch: 'a/y', state: 'failed', ended: 6, log: path.join(queue, 'logs', '..', '..', '..', '..', 'private.txt') }] }))
  await start()
  await worker.request('status.get')
  const log = await worker.request('log.get', { branch: 'a/x', ended: 5 })
  assert.ok(log.cut && log.text.startsWith('more\n') && log.text.endsWith('the end'))
  await assert.rejects(() => worker.request('log.get', { branch: 'a/y', ended: 6 }), /not in the folder/)
  await assert.rejects(() => worker.request('log.get', { branch: 'a/z', ended: 5 }), /not in the list/)
})

test('changes nothing in the folder of the queue', async () => {
  await write(status({}))
  await start()
  await worker.request('status.get')
  assert.deepEqual((await readdir(queue)).sort(), ['logs', 'status.json'])
  assert.deepEqual(JSON.parse(await readFile(path.join(queue, 'status.json'), 'utf8')), status({}))
})

test('reads who builds in this project, also from tickets without a kind, and tells of a change at once', async () => {
  await mkdir(path.join(tickets, 'start'), { recursive: true })
  await another('second', status({}))
  for (const name of ['one', 'two', 'three', 'four', 'gone']) {
    await mkdir(path.join(root, name))
    await writeFile(path.join(root, name, '.git'), `gitdir: ${path.join(root, 'game', '.git', 'worktrees', name)}\n`)
    await mkdir(path.join(root, 'game', '.git', 'worktrees', name), { recursive: true })
    await writeFile(path.join(root, 'game', '.git', 'worktrees', name, 'commondir'), '../..\n')
  }
  const ticket = (second, id = process.pid) => path.join(tickets, `0${1_798_629_000 + second + 62_135_596_800}0000000-${id}`)
  await writeFile(ticket(1), `${path.join(root, 'one')}|False|12:11|big|1798629500`)
  await writeFile(ticket(2), `${path.join(root, 'two')}|False|12:12`)
  await writeFile(path.join(tickets, 'start', 'reserved'), '85')
  await writeFile(ticket(3), `${path.join(root, 'three')}|False|12:13`)
  await writeFile(ticket(4), `${path.join(root, 'four')}|False|12:14|small`)
  await writeFile(ticket(5, 4_000_000_000), `${path.join(root, 'gone')}|False|12:15|big`)
  await writeFile(ticket(6), `${path.join(root, 'second')}|True|12:16|big|1798629500`)
  await write(status({}))
  await start()
  // Without a word of the queue about it, nobody looks for tickets anywhere.
  assert.deepEqual((await worker.request('status.get')).builds, [])
  await writeFile(path.join(queue, 'about.json'), JSON.stringify({ call: 'python tools/ouroboros.py', tickets }))
  const { builds, lack, call } = await worker.request('status.get')
  assert.equal(call, 'python tools/ouroboros.py')
  assert.equal(lack, 'memory is short')
  assert.equal(builds[1].began, null)
  assert.deepEqual(builds.map((each) => `${each.name} ${each.builds}`), ['one true', 'two true', 'three false', 'four false'])
  assert.deepEqual([builds[0].asked, builds[0].began, builds[3].kind], [1_798_629_001, 1_798_629_500, 'small'])
  const before = Date.now()
  await rm(ticket(1))
  await until(() => worker.posts.at(-1)?.payload.builds?.length === 3)
  assert.ok(Date.now() - before < 2000, 'the watch told of it')
  assert.equal((await readdir(tickets)).length, 6)
})

/** Orca with a worker in each of these folders. */
async function withWorkers(rows, agents, results = {}) {
  await write(status({
    waiting: [{ branch: 'me/lists', title: 'Lists open at once', worker: 'lists' }],
    results: ['mails', 'twin', 'gone', 'far', 'else', 'sleeps'].map((name) => ({ branch: `me/${name}`, state: 'landed', ended: 5, worker: name }))
  }))
  const list = rows.map(([id, folder, more]) => ({ id, kind: 'worktree', name: id, project: 'game', projectId: 'id-game', path: folder, branch: id, hostId: 'local', ...more }))
  worker = await mountWorker(main, { host: mockHost({ results: {
    'project.list': () => ({ projects: [project('game')], truncated: false }), 'workspace.list': () => ({ workspaces: list, truncated: false }),
    'agents.list': ({ workspaceId }) => ({ agents: agents[workspaceId] ?? [] }), 'terminal.focus': () => ({ focused: true }), 'workspace.open': () => ({ opened: true }), ...results
  } }) })
  return list
}
const agent = (terminalId, title, stateStartedAt = 1) => ({ terminalId, title: 'Claude', agent: 'claude', state: 'working', stateStartedAt, sessionId: null, task: title && { title } })
const ROWS = [['1', 'C:\\w\\lists'], ['2', '/w/mails/'], ['3', '/w/twin'], ['4', '/v/twin'], ['5', '/w/far', { hostId: 'ssh:x' }], ['6', '/w/else', { projectId: 'id-other' }], ['7', '/w/sleeps'], ['8', '/w/unseen']]

test('names the task of a worker that Orca knows, and nobody it is not sure of', async () => {
  await withWorkers(ROWS, { 1: [agent('t0', null, 9), agent('t1', 'Old task', 1), agent('t2', ' Lists: fill while scrolling ', 5)], 2: [agent('t3', null)] })
  const got = await worker.request('status.get')
  assert.deepEqual(got.workers, { lists: { title: 'Lists: fill while scrolling' }, mails: { title: null }, sleeps: { title: null } })
  assert.deepEqual(worker.host.callsOf('agents.list').map((each) => each.workspaceId).sort(), ['1', '2', '7'])
  assert.deepEqual([worker.host.callsOf('terminal.focus'), worker.host.callsOf('workspace.open')], [[], []])
})

test('opens the terminal of a worker, else its workspace, and nothing that is not shown', async () => {
  const list = await withWorkers(ROWS, { 1: [agent('t1', 'Lists')], 2: [agent('closed', 'Mails')] }, {
    'terminal.focus': ({ terminalId }) => {
      if (terminalId === 'closed') throw new Error('no such terminal')
      return { focused: true }
    } })
  await worker.request('status.get')
  await worker.request('worker.open', { name: 'lists' })
  assert.deepEqual([worker.host.callsOf('terminal.focus'), worker.host.callsOf('workspace.open')], [[{ terminalId: 't1' }], []])
  await worker.request('worker.open', { name: 'mails' })
  await worker.request('worker.open', { name: 'sleeps' })
  assert.deepEqual(worker.host.callsOf('workspace.open'), [{ workspaceId: '2' }, { workspaceId: '7' }])
  for (const name of ['unseen', 'twin', 'far', 'else', '1', 'constructor']) await assert.rejects(() => worker.request('worker.open', { name }), /not there any more/)
  list.shift()
  await assert.rejects(() => worker.request('worker.open', { name: 'lists' }), /not there any more/)
  assert.equal((await worker.request('status.get')).workers.lists, undefined)
})

test('a worker in a chat has no terminal: its task is named, and its workspace is opened', async () => {
  const chat = (title, at) => ({ ...agent(null, title, at), title: null })
  await withWorkers(ROWS, { 1: [chat('Lists: fill while scrolling', 2), agent('t9', null, 8)], 2: [chat(null, 3)], 7: [chat('Sleeps', 1), agent('t7', 'Older', 0)] })
  const got = await worker.request('status.get')
  assert.deepEqual(got.workers, { lists: { title: 'Lists: fill while scrolling' }, mails: { title: null }, sleeps: { title: 'Sleeps' } })
  for (const name of ['lists', 'mails', 'sleeps']) await worker.request('worker.open', { name })
  assert.deepEqual([worker.host.callsOf('terminal.focus'), worker.host.callsOf('workspace.open').map((each) => each.workspaceId)], [[], ['1', '2', '7']])
})

test('without an answer of Orca about the workers the queue is shown all the same', async () => {
  await withWorkers([], {}, { 'workspace.list': () => { throw new Error('not now') } })
  const got = await worker.request('status.get')
  assert.deepEqual([got.workers, got.problem, got.status.waiting.length], [{}, null, 1])
})

test('reads the turns for other programs, with the words of the settings, and names nobody of another project', async () => {
  const folder = path.join(tickets, 'turns', 'game')
  await mkdir(folder, { recursive: true })
  await another('second', status({}))
  const ticket = (second, who, began = '') => writeFile(path.join(folder, `0${1_798_629_000 + second + 62_135_596_800}0000000-${process.pid}`), `${who}|False|12:11|3${began && `|${began}`}`)
  await ticket(1, 'Pictures', '1798629500')
  await ticket(2, path.join(root, 'second'))
  await ticket(3, path.join(root, 'game'))
  await write(status({}))
  await start()
  await writeFile(path.join(queue, 'about.json'), JSON.stringify({ tickets }))
  const older = (await worker.request('status.get')).turns
  assert.deepEqual(older.map(({ name, title, about }) => [name, title, about]), [['game', null, null]], 'a queue that does not name the kinds yet')
  assert.deepEqual(older[0].tickets.map(({ name, worker: who, has }) => [name, who, has]), [['Pictures', null, true], ['Another project', null, false], ['game', 'game', false]])
  await writeFile(path.join(queue, 'about.json'), JSON.stringify({ tickets, turns: [{ name: 'film', title: null, about: null }, { name: 'game', title: 'Test games', about: 'They draw.' }, { name: '..' }] }))
  assert.deepEqual((await worker.request('status.get')).turns.map(({ name, title, about }) => [name, title, about]), [['game', 'Test games', 'They draw.']])
})

test('tells of a turn at once, also of the first one of its kind', async () => {
  const name = (second) => `0${1_798_629_000 + second + 62_135_596_800}0000000-${process.pid}`
  const folder = path.join(tickets, 'turns', 'game')
  const told = async (what, holds) => {
    const before = Date.now()
    await until(() => holds(worker.posts.at(-1)?.payload.turns?.[0]))
    assert.ok(Date.now() - before < 2000, `the watch told of ${what}, not the look every five seconds`)
  }
  await mkdir(tickets)
  await write(status({}))
  await writeFile(path.join(queue, 'about.json'), JSON.stringify({ tickets, turns: [{ name: 'game' }] }))
  await start()
  assert.deepEqual((await worker.request('status.get')).turns, [])
  await mkdir(path.join(folder, 'start'), { recursive: true })
  await writeFile(path.join(folder, name(1)), 'Pictures|False|12:11|3')
  await told('a kind that had no folder yet', (kind) => kind?.tickets.length === 1)
  await writeFile(path.join(folder, 'start', 'why'), JSON.stringify({ ticket: name(1), why: 'it is big' }))
  await told('the reason', (kind) => kind.why === 'it is big')
  await writeFile(path.join(folder, name(1)), 'Pictures|False|12:11|3|1798629500')
  await told('a beginning', (kind) => kind.tickets[0].has)
  await writeFile(path.join(folder, name(2)), 'Tool|False|12:12|3')
  await told('another one', (kind) => kind.tickets.length === 2)
  await rm(path.join(folder, name(1)))
  await told('an end', (kind) => kind.tickets.length === 1)
})

test('finds the tickets also if their folder is made only later', async () => {
  await write(status({}))
  await writeFile(path.join(queue, 'about.json'), JSON.stringify({ tickets, turns: [{ name: 'game' }] }))
  await start()
  assert.deepEqual((await worker.request('status.get')).turns, [])
  const folder = path.join(tickets, 'turns', 'game')
  await mkdir(folder, { recursive: true })
  const ticket = (second) => writeFile(path.join(folder, `0${1_798_629_000 + second + 62_135_596_800}0000000-${process.pid}`), 'Pictures|False|12:11|3')
  await ticket(1)
  await until(() => worker.posts.at(-1)?.payload.turns?.[0]?.tickets.length === 1, 8000) // the look every five seconds
  const before = Date.now()
  await ticket(2)
  await until(() => worker.posts.at(-1).payload.turns[0].tickets.length === 2)
  assert.ok(Date.now() - before < 2000, 'from then on it is watched')
})

test('a turn under the name of a worktree has the description of its worker, if the ticket says which worktree it is', async () => {
  const folder = path.join(tickets, 'turns', 'game')
  const place = (...parts) => path.join(root, ...parts)
  await mkdir(folder, { recursive: true })
  /** A worktree of a project, with the project's queue. */
  const worktree = async (project, ...parts) => {
    const own = place(project, '.git', 'worktrees', parts.join('-'))
    await mkdir(own, { recursive: true })
    await mkdir(place(...parts), { recursive: true })
    await writeFile(path.join(own, 'commondir'), '../..\n')
    await writeFile(place(...parts, '.git'), `gitdir: ${own}\n`)
  }
  await withWorkers([['1', place('w', 'lists')], ['2', place('w', 'mails')], ['3', place('w', 'sleeps')], ['4', place('w', 'else')]],
    { 1: [agent('t1', 'Lists: fill while scrolling')], 2: [agent(null, 'Mails name the day')], 3: [agent('t3', 'Sleeps')], 4: [agent('t4', 'Else')] })
  await another('second', status({}))
  for (const name of ['lists', 'mails', 'sleeps', 'else']) await worktree('game', 'w', name)
  await worktree('second', 'v', 'mails')
  await worktree('game', 'other', 'else')
  const ticket = (second, text) => writeFile(path.join(folder, `0${1_798_629_000 + second + 62_135_596_800}0000000-${process.pid}`), text)
  await ticket(1, `lists|False|08:49;minutes=5;from=${place('w', 'lists')}|3|1798629500`)
  await ticket(2, `Pictures|False|08:49;minutes=6|9|1798629500`)
  await ticket(3, `mails|False|08:52;minutes=10;from=${place('w', 'mails')}|2`)
  await ticket(4, `sleeps|False|08:52;minutes=10|2`) // of an older copy of the program: it could be anybody
  await ticket(5, `mails|False|08:53;minutes=4;from=${place('v', 'mails')}|2`) // of another project
  await ticket(6, `${place('w', 'lists')}|False|08:53;minutes=60|2`)
  await ticket(7, `${place('other', 'else')}|False|08:54;minutes=60|2`) // not the folder of the worker of that name
  await ticket(8, `Tool|False|08:55;minutes=4;from=${place('w', 'lists')}|2`)
  await writeFile(path.join(queue, 'about.json'), JSON.stringify({ tickets }))
  const got = await worker.request('status.get')
  assert.deepEqual(got.turns[0].tickets.map((each) => [each.name, each.has, got.workers[each.worker]?.title ?? null]), [
    ['lists', true, 'Lists: fill while scrolling'], ['Pictures', true, null], ['mails', false, 'Mails name the day'], ['sleeps', false, null], ['mails', false, null],
    ['lists', false, 'Lists: fill while scrolling'], ['else', false, null], ['Tool', false, null]])
  assert.ok(!JSON.stringify(got).includes(path.basename(root)), 'the panel hears of no folder')
  await worker.request('worker.open', { name: 'lists' })
  assert.deepEqual(worker.host.callsOf('terminal.focus'), [{ terminalId: 't1' }])
})

test('reads the marks of a ticket: a measurement without its second ticket, and the order with whoever goes first', async () => {
  const folder = path.join(tickets, 'turns', 'game')
  await mkdir(folder, { recursive: true })
  const ticket = (at, second, text) => writeFile(path.join(at, `0${1_798_629_000 + second + 62_135_596_800}0000000-${process.pid}`), text)
  await ticket(folder, 1, 'Pictures|False|12:11;minutes=20|3|1798629500')
  await ticket(folder, 2, 'old|False|12:11|3')
  await ticket(folder, 3, 'timing|False|12:11;minutes=5;alone|0')
  await ticket(folder, 4, 'kept free by timing|False|12:11;alone;kept|0')
  await ticket(folder, 5, 'tool|False|12:11;minutes=5;first|3')
  await ticket(folder, 6, 'tool 2|False|12:11;minutes=5;first|3')
  await ticket(tickets, 1, `${path.join(root, 'game')}|False|12:11|big`)
  await ticket(tickets, 2, `${path.join(root, 'game')}|False|12:11;first|big`)
  await write(status({}))
  await start()
  await writeFile(path.join(queue, 'about.json'), JSON.stringify({ tickets, first: 'the queue itself' }))
  const got = await worker.request('status.get')
  assert.deepEqual(got.turns[0].tickets.map((each) => [each.name, each.has, each.alone, each.first]),
    [['Pictures', true, false, false], ['tool', false, false, true], ['tool 2', false, false, true], ['old', false, false, false], ['timing', false, true, false]])
  assert.deepEqual(got.builds.map((each) => each.first), [true, false])
  assert.equal(got.first, 'the queue itself')
  // One of an older program that needs nothing may hold the line, so nobody is put before it.
  await ticket(folder, 2, 'old|False|12:11|0')
  assert.deepEqual((await worker.request('status.get')).turns[0].tickets.map((each) => each.name), ['Pictures', 'old', 'tool', 'tool 2', 'timing'])
  await writeFile(path.join(queue, 'about.json'), JSON.stringify({ tickets }))
  assert.equal((await worker.request('status.get')).first, null, 'an older queue does not say it')
})

test('says why the first one waits, by the ticket it is about, and not if that could name another project', async () => {
  const folder = path.join(tickets, 'turns', 'game')
  await mkdir(path.join(folder, 'start'), { recursive: true })
  await another('second', status({}))
  const name = (second) => `0${1_798_629_000 + second + 62_135_596_800}0000000-${process.pid}`
  const why = async () => (await worker.request('status.get')).turns[0].why
  await writeFile(path.join(folder, name(1)), 'Pictures|False|12:11|9')
  await writeFile(path.join(folder, 'start', 'why'), JSON.stringify({ ticket: name(1), why: 'it is big' }))
  await write(status({}))
  await start()
  await writeFile(path.join(queue, 'about.json'), JSON.stringify({ tickets }))
  assert.equal(await why(), 'it is big')
  await writeFile(path.join(folder, 'start', 'why'), JSON.stringify({ ticket: name(0), why: 'it is big' }))
  assert.equal(await why(), null, 'it is about one that has gone')
  await writeFile(path.join(folder, 'start', 'why'), JSON.stringify({ ticket: name(1), why: 'it is big' }))
  await writeFile(path.join(folder, name(2)), `${path.join(root, 'second')}|False|12:12|3`)
  assert.equal(await why(), null, 'somebody of another project is there')
})

/** Orca with a bot or workspace open, which `open` changes as a click in the sidebar does. The settings are what an earlier run left. */
async function inOrca(open, projects, settings = {}, workspaces = []) {
  const context = (id) => id && { workspaceId: id, branch: '', displayName: id, terminals: [] }
  let now = open
  worker = await mountWorker(main, { host: mockHost({ settings, results: {
    'project.list': () => ({ projects, truncated: false }), 'workspace.readContext': () => context(now),
    'workspace.list': () => ({ workspaces: workspaces.map(([id, projectId]) => ({ id, kind: projectId ? 'worktree' : 'folder', name: id, projectId, path: `/w/${id}`, branch: null, hostId: 'local' })), truncated: false })
  } }) })
  return {
    chosen: async () => (await worker.request('status.get')).project,
    choose: (name) => worker.request('project.choose', { id: `id-${name}` }),
    go: async (id) => {
      now = id
      await worker.emit('workspace.changed', { context: context(id) })
    }
  }
}
async function three() {
  await write(status({}))
  await another('second', status({ main: 'ccccccc' }))
  await another('third', status({ main: 'ddddddd' }))
  return [project('game'), project('second'), project('third')]
}

test('each bot and each workspace keeps its own project, also after a restart', async () => {
  const projects = await three()
  let orca = await inOrca('folder:one', projects)
  await orca.choose('second')
  await orca.go('folder:two')
  await orca.choose('game')
  await orca.go('identity:side')
  await orca.choose('third')
  const each = async () => {
    const found = []
    for (const id of ['folder:one', 'folder:two', 'identity:side']) {
      await orca.go(id)
      found.push(await orca.chosen())
    }
    return found
  }
  assert.deepEqual(await each(), ['id-second', 'id-game', 'id-third'])
  const kept = worker.host.data().settings
  assert.ok(!JSON.stringify(kept).includes(path.basename(root)), 'no folder is written down')
  await worker.deactivate()
  orca = await inOrca('folder:two', projects, kept)
  assert.equal(await orca.chosen(), 'id-game')
  assert.deepEqual(await each(), ['id-second', 'id-game', 'id-third'])
})

test('tells the open panel and the status bar at once when another bot is opened', async () => {
  const orca = await inOrca('folder:one', await three())
  await orca.choose('second')
  await orca.go('folder:two')
  await orca.choose('third')
  const before = Date.now()
  await orca.go('folder:one')
  await until(() => worker.posts.at(-1).payload.project === 'id-second')
  assert.equal(worker.posts.at(-1).payload.status.main, 'ccccccc')
  assert.ok(Date.now() - before < 2000, 'not only the look every five seconds')
})

test('without a choice: the project of the workspace, else the last chosen one, which then stays there', async () => {
  const orca = await inOrca('folder:one', await three(), {}, [['identity:side', 'id-third'], ['identity:bare', 'id-without'], ['folder:one', null]])
  assert.equal(await orca.chosen(), null)
  await orca.go('identity:side')
  assert.equal(await orca.chosen(), 'id-third')
  await orca.go('folder:one')
  await orca.choose('second')
  for (const id of ['folder:two', 'identity:bare', null]) {
    await orca.go(id)
    assert.equal(await orca.chosen(), 'id-second', `in ${id}`)
  }
  await orca.go('identity:side')
  assert.equal(await orca.chosen(), 'id-third', 'its own project comes before the last chosen one')
  await orca.choose('game')
  await orca.go('folder:two')
  assert.equal(await orca.chosen(), 'id-second', 'a choice elsewhere changes nothing here')
  await orca.go('identity:side')
  assert.equal(await orca.chosen(), 'id-game', 'a choice comes before its own project')
})

test('takes over the one choice of an older panel', async () => {
  const orca = await inOrca('folder:one', await three(), { project: 'id-second' })
  assert.equal(await orca.chosen(), 'id-second')
})

test('a remembered project that is gone or has no Ouroboros any more gives way to the default, and comes back', async () => {
  const projects = await three()
  let orca = await inOrca('folder:one', projects)
  await orca.choose('second')
  await orca.go('folder:two')
  await orca.choose('third')
  await orca.go('folder:one')
  await rename(path.join(root, 'second', '.git', 'ouroboros'), path.join(root, 'aside'))
  let got = await worker.request('status.get')
  assert.deepEqual([got.project, got.problem, got.status.main], ['id-third', null, 'ddddddd'])
  assert.deepEqual(got.projects.map((each) => each.name), ['game', 'third'])
  await rename(path.join(root, 'aside'), path.join(root, 'second', '.git', 'ouroboros'))
  assert.equal(await orca.chosen(), 'id-second')
  const kept = worker.host.data().settings
  await worker.deactivate()
  orca = await inOrca('folder:one', projects.slice(0, 1), kept) // Orca does not know the others any more.
  assert.equal(await orca.chosen(), 'id-game')
  await worker.deactivate()
  await inOrca('folder:one', [], kept)
  got = await worker.request('status.get')
  assert.deepEqual([got.project, got.problem], [null, 'no project'])
})

test('a project is offered once Ouroboros is set up there, without a restart and before the first hand-in', async () => {
  await write(status({}))
  await mkdir(path.join(root, 'fresh', '.git'), { recursive: true })
  const orca = await inOrca('folder:one', [project('game'), project('fresh')])
  const names = async () => (await worker.request('status.get')).projects.map((each) => each.name)
  assert.deepEqual(await names(), ['game'])
  await writeFile(path.join(root, 'fresh', 'ouroboros.toml'), 'main = "main"\n')
  assert.deepEqual(await names(), ['game', 'fresh'])
  await orca.choose('fresh')
  assert.deepEqual([await orca.chosen(), (await worker.request('status.get')).problem], ['id-fresh', 'no queue'])
  await another('fresh', status({ main: 'eeeeeee' }))
  assert.equal((await worker.request('status.get')).status.main, 'eeeeeee')
})

test('without an answer about the open workspace the choice from before stays', async () => {
  const orca = await inOrca('folder:one', await three())
  await orca.choose('second')
  worker.host.respond('workspace.readContext', () => { throw new Error('not now') })
  assert.equal(await orca.chosen(), 'id-second')
})

test('does not keep the choices of bots and workspaces without end', async () => {
  const many = Object.fromEntries(Array.from({ length: 200 }, (_, at) => [`folder:${at}`, 'id-game']))
  const orca = await inOrca('folder:new', await three(), { choices: many })
  await orca.choose('second')
  const kept = Object.keys(worker.host.data().settings.choices)
  assert.deepEqual([kept.length, kept[0], kept.at(-1)], [200, 'folder:1', 'folder:new'])
})
