// Which workspace of Orca belongs to a worker of the queue, and what its task is called. It only asks.

/** By the name of the folder: the workspace, its whole folder, the terminal of its agent or null, and the title of its task or null. An agent in a chat of Orca
 *  has a task but no terminal. Two workspaces of the same name cannot be told apart, so neither is there. */
export async function workersOf(orca, project, names) {
  if (!names.size) return new Map()
  const { workspaces } = await orca.host.call('workspace.list')
  const mine = workspaces.filter((each) => each.kind === 'worktree' && each.projectId === project && each.hostId === 'local')
  const nameOf = (each) => each.path.split(/[\\/]/).filter(Boolean).at(-1)
  const found = new Map()
  await Promise.all([...names].map(async (name) => {
    const same = mine.filter((each) => nameOf(each) === name)
    if (same.length !== 1) return
    const { agents } = await orca.host.call('agents.list', { workspaceId: same[0].id }).catch(() => ({ agents: [] }))
    // The one with a task, and of several the one that has done something last.
    const [agent] = [...agents].sort((a, b) => Boolean(b.task?.title) - Boolean(a.task?.title) || b.stateStartedAt - a.stateStartedAt)
    found.set(name, { workspace: same[0].id, folder: same[0].path, terminal: agent?.terminalId ?? null, title: agent?.task?.title?.trim() || null, agents: agents.length })
  }))
  return found
}
