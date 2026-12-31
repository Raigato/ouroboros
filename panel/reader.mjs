// Finds and reads the queue's files. It opens them for reading and never writes.
import { open, readFile, readdir, realpath, stat } from 'node:fs/promises'
import path from 'node:path'

const MOST_OF_A_LOG = 128 * 1024

/** The queue's folder for a checkout or one of its worktrees, or null if that is no checkout. */
export async function queueFolder(checkout) {
  const git = path.join(checkout, '.git')
  const found = await stat(git).catch(() => null)
  if (!found) return null
  if (found.isDirectory()) return path.join(git, 'ouroboros')
  // In a worktree .git is a file that names its folder, and that one names the common folder.
  const named = /^gitdir: (.+)$/m.exec(await readFile(git, 'utf8'))?.[1].trim()
  if (!named) return null
  const own = path.resolve(checkout, named)
  const common = await readFile(path.join(own, 'commondir'), 'utf8').catch(() => '.')
  return path.join(path.resolve(own, common.trim()), 'ouroboros')
}

/** status.json, or an error if it does not have the form in docs/files.md. */
export async function readStatus(folder) {
  const status = JSON.parse(await readFile(path.join(folder, 'status.json'), 'utf8'))
  const fits = Array.isArray(status.waiting) && Array.isArray(status.results) && typeof status.written === 'number' &&
    (status.now === null || (Array.isArray(status.now?.branches) && Array.isArray(status.now.steps)))
  if (!fits) throw new Error('status.json has another form')
  // Only the number of these is shown, and the list can be long.
  return { ...status, not_uploaded: status.not_uploaded?.length ?? null }
}

/** What the queue says about itself: how to call it in the project, why some work goes first, the folder where the builds have their tickets, and the kinds of turns for
 *  other programs. An older queue does not name the kinds: then their folders do. */
export async function readAbout(folder) {
  const about = await readFile(path.join(folder, 'about.json'), 'utf8').then(JSON.parse).catch(() => null)
  const said = (value) => (typeof value === 'string' && value ? value : null)
  const tickets = said(about?.tickets)
  let turns = about?.turns
  if (!Array.isArray(turns)) {
    const there = tickets ? await readdir(path.join(tickets, 'turns'), { withFileTypes: true }).catch(() => []) : []
    turns = there.filter((each) => each.isDirectory()).map((each) => ({ name: each.name }))
  }
  turns = turns.filter((each) => /^\w+$/.test(each?.name)).map(({ name, title, about: line }) => ({ name, title: said(title), about: said(line) }))
  return { call: said(about?.call), tickets, turns, first: said(about?.first) }
}

/** The kinds of turns that somebody has or waits for, each with its tickets, and why the first one waits: it writes that down itself, for its ticket. */
export async function readTurns({ tickets, turns }) {
  const found = await Promise.all((tickets ? turns : []).map(async (each) => {
    const folder = path.join(tickets, 'turns', each.name)
    const said = await readFile(path.join(folder, 'start', 'why'), 'utf8').then(JSON.parse).catch(() => null)
    const all = await readBuilds(folder)
    const waits = all.some((one) => !one.builds && one.ticket === said?.ticket)
    return { ...each, tickets: all, why: waits && typeof said.why === 'string' ? said.why : null }
  }))
  return found.filter((each) => each.tickets.length)
}

/** Who builds and who waits to, in the order of the line. docs/files.md says what is in a ticket. The second ticket of a measurement is left out:
 *  it never starts. */
export async function readBuilds(folder) {
  const names = (await readdir(folder).catch(() => [])).filter((name) => /^\d{19}-\d+$/.test(name)).sort()
  const found = []
  for (const name of names) {
    const [ticks, process] = name.split('-')
    const text = await readFile(path.join(folder, name), 'utf8').catch(() => '')
    const [root, isMain, since, kind, began] = text.split('|')
    // It has just ended, or was killed.
    if (!since || !isRunning(Number(process))) continue
    const main = isMain === 'True'
    const marks = since.split(';').slice(1)
    const others = found.filter((each) => !each.main)
    const from = marks.find((each) => each.startsWith('from='))?.slice(5)
    found.push({
      // A turn can have a name in place of the folder, and then say which worktree of that name asked.
      ticket: name, root, folder: /[\\/]/.test(root) ? root : from ?? null, main, kind: kind ?? null,
      asked: Number(ticks.slice(0, -7)) - 62135596800,
      began: began ? Number(began) : null,
      alone: marks.includes('alone'), kept: marks.includes('kept'), first: marks.includes('first'),
      // An older program that needs nothing may hold the line, as measurements did before they had a mark.
      holds: !marks.length && kind === '0',
      // One without a kind does not say whether it builds, but it follows from the order.
      builds: kind ? Boolean(began) : !found.some((each) => each.root === root) && (main || others.length < 2)
    })
  }
  return inLine(found).filter((each) => !each.kept).map(({ kept, holds, ...each }) => ({ ...each, name: each.root.split(/[\\/]/).at(-1) }))
}

/** Whoever goes first stands before all others that wait, behind those of its kind, as in_line of ouroboros.py puts them. */
function inLine(all) {
  const line = all.filter((each) => each.builds || !each.first)
  for (const one of all.filter((each) => !each.builds && each.first)) {
    const behind = line.findLastIndex((each) => !each.builds && each.ticket < one.ticket && (each.first || each.holds)) + 1
    const place = line.findIndex((each, at) => at >= behind && !each.builds)
    line.splice(place < 0 ? line.length : place, 0, one)
  }
  return line
}

/** How much of the memory that Windows can give is reserved, in percent. Builds that wait write it; null if it is old. */
export async function readReserved(folder) {
  const file = path.join(folder, 'start', 'reserved')
  const found = await stat(file).catch(() => null)
  if (!found || Date.now() - found.mtimeMs > 60000) return null
  return Number(await readFile(file, 'utf8').catch(() => 0))
}

function isRunning(id) {
  try {
    return process.kill(id, 0) // only asks
  } catch (error) {
    return error.code === 'EPERM'
  }
}

/** The end of a log. Only files in the queue's own folder of logs are opened. */
export async function readLog(folder, log) {
  const file = await realpath(log)
  const logs = await realpath(path.join(folder, 'logs'))
  if (path.dirname(file) !== logs) throw new Error('It is not in the folder of the logs.')
  const handle = await open(file, 'r')
  try {
    const { size } = await handle.stat()
    const start = Math.max(0, size - MOST_OF_A_LOG)
    const { buffer, bytesRead } = await handle.read(Buffer.alloc(size - start), 0, size - start, start)
    const text = buffer.toString('utf8', 0, bytesRead)
    return { path: file, cut: start > 0, text: start > 0 ? text.slice(text.indexOf('\n') + 1) : text }
  } finally {
    await handle.close()
  }
}
