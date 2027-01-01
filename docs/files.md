# The files of the queue

For whoever wants to show the queue elsewhere, or to look into it. Only the queue writes them.

In the folder `ouroboros` of the common git folder, `.git/ouroboros` of the main checkout:

| File | What is in it |
|---|---|
| `status.json` | what there is to show, see below. Written anew at each change, and every two seconds while something lands |
| `about.json` | `call`: how the program is called in the project; `tickets`: the folder of the build tickets; `turns`: `name`, `title` and `about` of each kind of [turn](settings.md#turnsname), the last two as in the settings or null; `first`: why some work [goes first](settings.md#first), or null if the settings name none; `main`; `version` |
| `runner.log` | what the queue did, with times |
| `logs/` | what the commands of each landing said. The last 60 |
| `history.jsonl` | how every branch ended |
| `waiting/` | one file for each branch that waits |

The queue works in two worktrees of its own below `%LOCALAPPDATA%/ouroboros` or `~/.cache/ouroboros`. One has the files and the last build, the other has none and is only for rebases. To begin from nothing, take them away with `git worktree remove --force` while nothing lands.

## status.json

Times are seconds since 1970.

| Field | |
|---|---|
| `written` | when |
| `alive` | the last sign of life. If something is there to do and this is older than 20 seconds, the queue is stopped. While `now` is null, the newest `since` of those that wait counts as one too, as a hand-in starts the queue. Show it as stopped since that last sign, during the last of the `steps`, and end the clock of the landing there |
| `now` | null, or `branches`, `began`, `steps` (each with `name`, `began`, `ended`) `tests` (`done` and `all`, or null), `short` (why it waits for memory, or null) and `split` (why the steps begin again for some of those that were tried together, in a few words, or null). The steps are `rebase`, `build`, `tests`, `land` |
| `waiting` | `branch`, `title`, `worker` (the folder of its worktree), `commit`, `since`, `held` (why it waits, or null), `again` (when it is tried again), `first` (why it [goes first](settings.md#first), or null) |
| `results` | the last 20, the newest first: `branch`, `title`, `worker`, `commit`, `state` (`landed`, `failed`, `taken out`), `tip` (what it is on main), `step` and `reason` if it failed, `log`, `ended`, `seconds` |
| `usual_seconds` | how long a landing usually takes |
| `main` | the short name of the commit |
| `not_uploaded` | the commits on main that are not on `origin`, or null if it was never uploaded |

## Tickets

Every build that runs or waits has a file in the folder of the tickets. Its name is the time of asking, in tenths of a microsecond since the year 1 with 19 digits, then `-` and the process id. In it, with `|` between: the folder of the worktree, `True` if that is the main checkout, the time as `HH:MM`, `small`, `big` or `landing`, and, once it builds, the second when that began. A ticket whose process has ended does not count. `start/reserved` is how much memory is reserved, in percent, written while somebody waits.

The [turns for other programs](settings.md#turnsname) have the same tickets, each kind in its folder `turns/<name>` there. In place of `small` or `big` they say how many GB of the graphics card's memory the program needs, and in place of the worktree there can be a name. Of several tickets of the same worktree or name only the first one counts in the order. The time may be followed by marks, each behind a semicolon: `minutes=5` is how long it may take, `alone` a measurement, `kept` its second ticket, which never starts and only holds back older programs, `first`, also for builds, work that [goes first](settings.md#first), and `from=<folder>` the worktree whose name stands in place of the folder, if the turn was asked for in there: without it nobody can tell whose turn it is. In `start/` there: `first-<ticket>`, whose time is since when that big one is the first to wait, and `why`, in JSON: `ticket`, the first one that waits, and `why`, its reason in a few words, or null if only others are running.
