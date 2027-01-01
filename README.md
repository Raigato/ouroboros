# Ouroboros

A landing queue for one computer. Several people or coding agents work side by side, each in a git worktree of their own. Whoever has finished hands the branch in and goes on. Ouroboros brings it onto main.

It takes one branch after the other, or [a few together](#several-together), and

1. puts a copy of it on top of the newest main,
2. writes generated files again,
3. builds, and runs the tests,
4. moves the local main forward to exactly what it has checked.

If something is wrong, only that branch is out, with the reason and a log. If something is no fault of the branch, such as a file you have open in the main checkout, the branch waits and is tried again. **It never uploads anything.** Uploading main stays with you.

A second queue is for builds: if many worktrees want to build at once, they take turns, and more build at the same time when the computer has room.

![The panel for Orca, light and dark: two branches land together and are at 78%, two workers build, two programs run, and somebody waits for each](docs/panel.png)

Without the panel, `python ouroboros.py status` says the same, and `status --watch` keeps it open and up to date:

```
OUROBOROS                                             main 79b21d6, all uploaded

NOW      faster-lists             Long lists open at once and fill while you ..
         search-hints             Search offers words after three letters
         rebase ok > build ok > TESTS 412/799 > land         1:45 of about 2 min

WAITING  1  mail-texts            Mails about an order name the day it arrives

BUILDS   Workers building their own unfinished work. These are not landings.
         now  winter-sale              building for 2:12
         now  parcel-choice            building for 1:15
         1    night-colours            waiting for 0:49

FILM     now  The picture maker        running for 3:36
         now  new-start-page           running for 1:36
         1    user-names               waits for 1:21
         2    order-forms              waits for 0:26

LATELY   landed  12 min ago   saved-carts           79b21d6 A cart is still t..
         landed  47 min ago   price-labels          4c9567e Prices show the t..
```

## Several together

Whoever waits when a landing starts goes along, up to four; [`at_once`](docs/settings.md) sets another number. Whoever hands in after that waits for the next round. This is how three land, A, B and C. M is the newest commit on main.

<p>
<picture><source media="(prefers-color-scheme: dark)" srcset="docs/landing/flow-dark.svg"><img src="docs/landing/flow-light.svg" width="400" alt="Flowchart: A, B and C wait in the order they were handed in. Copies of them are linked onto main, one on top of the other. One that collides is left out, and the others go on. The last link is built and tested once. If all is good, main moves to the end of the chain in one step. If not, two halves start again, one after the other, down to the one branch that is out."></picture>
<picture><source media="(prefers-color-scheme: dark)" srcset="docs/landing/links-dark.svg"><img src="docs/landing/links-light.svg" width="400" alt="The links. 1. Handed in: A and B hang on M, C on an older commit. 2. Linked into one chain: M, A, B, C, built and tested once at C, while main is still at M. 3. Landed: main is at C."></picture>
</p>

- **Only the end of the chain is built and tested,** as everything is in it. The links in between land without a test of their own.
- **A branch that collides with main is out.** One that collides only with another branch in the chain is tried in the next round. The queue tells them apart by the place: only the first of a chain stands on main alone, so whoever collides further back gets another turn.
- **One bad branch costs more runs:** with three, up to five instead of one.

<details>
<summary>The five runs if B is the bad one</summary>

The three are split into A, and B with C. A lands. B and C are not good together either, so each is tried alone: B is out, and C lands on A.

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/landing/split-dark.svg"><img src="docs/landing/split-light.svg" width="400" alt="The runs: 1. A, B and C, not good. 2. A, good, lands. 3. B and C on A, not good. 4. B on A, not good, out. 5. C on A, good, lands. Afterwards main is M, A, C, without B."></picture>

</details>

## Start

You need Python 3.12, git 2.40, and a project whose main checkout is an ordinary clone. It is used on Windows. The code for Linux and macOS is there, but nobody has tried it yet.

1. Copy the file `ouroboros.py` into your project, at the top or in the folder of your scripts. It is the whole program and needs nothing else. So a clone of your project has everything, and everybody uses the same version. To update it, copy the file again.
2. Write the settings file with `python ouroboros.py init`, and say in it how to build and test. This is enough for many projects:

   ```toml
   main = "main"
   build = "make"
   test = "make test"
   ```

3. Commit both on a branch, and hand it in as the first one:

   ```
   python ouroboros.py hand-in --wait
   ```

Everything the build and the tests write has to be in `.gitignore`, or the landing is refused.

A coding agent can do all of this for you: see [the skill](#the-skill).

## Every day

| Command | What it does |
|---|---|
| `hand-in [branch]` | hands in what is committed. `--title "What it brings"` is shown to the others, `--wait` waits for the end |
| `wait [branch]` | until it has ended: exit code 0 if it landed, 1 if not, and it says why |
| `status` | what lands, waits, has ended, and who builds |
| `status --watch` | the same, [live](#the-live-view), until Ctrl+C |
| `follow` | after a landing: puts your branch onto the new main, without the commits that have landed |
| `take-out [branch]` | out of the queue again |
| `start` | tries at once what is held, and goes on after the queue was stopped |
| `not-uploaded` | what is on main and not uploaded |
| `build [--small] [-- command]` | builds this worktree when it is its turn, or runs the command |
| `turn <name> -- command` | runs another heavy program, such as a game, when it is its turn |

Nothing has to run all the time. The first `hand-in` starts the queue in the background, and it ends when nothing waits. If it is killed, for example with the computer, main is whole, and the next `start`, `hand-in` or `wait` goes on where it was. Until then `status` says that it is stopped, since when, and during which step.

A shutdown is never the fault of a branch. If a program could not start or was ended from outside, as with exit code `0xC0000142` on Windows, or if the computer is going down when a check fails, the branch stays in the queue and is tried again. A program that is not there at all is a fault still, as it would never run.

## Start at the logon

After a restart nobody goes on with the queue by itself until somebody calls it. If you want that, let your computer call `start` when you log on. With nothing waiting it does nothing and ends. What waits is tried at once, also what was held.

On Windows a shortcut in your own Startup folder does it, without administrator rights and without a window. Run this in PowerShell, with the folder of your main checkout and the path of `ouroboros.py` in it:

```powershell
$project = 'C:\path\to\project'
$program = "$project\ouroboros.py"
$python = python -c "import pathlib, sys; print(pathlib.Path(sys.executable).with_name('pythonw.exe'))"
$file = Join-Path ([Environment]::GetFolderPath('Startup')) "Ouroboros $(Split-Path $project -Leaf).lnk"
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($file)
$link.TargetPath = $python
$link.Arguments = "`"$program`" start"
$link.WorkingDirectory = $project
$link.Save()
```

To try it, double-click the shortcut: `status` shows whether something lands. To remove it, delete the shortcut; `shell:startup` in the Run dialog opens the folder. Each project needs its own. It takes a copy of `ouroboros.py` that can run without a window: an older one ends at once under `pythonw.exe`.

On Linux and macOS a line in `crontab -e` should do the same, which nobody has tried yet: `@reboot cd /path/to/project && python3 ouroboros.py start`.

## Claude Code in auto mode

In [auto mode](https://code.claude.com/docs/en/auto-mode-config) a safety check looks at what an agent does. It may stop a hand-in, because a yes that another agent passed on may not count as yours. A narrow allow rule in your Claude settings is meant to prevent that; by its documentation, Claude Code goes by such rules before the check runs:

```json
{
  "permissions": {
    "allow": [
      "Bash(python scripts/ouroboros.py hand-in:*)",
      "PowerShell(python scripts/ouroboros.py hand-in:*)"
    ]
  }
}
```

This is your choice, not a needed step, and an agent must not add the rule by itself.

- **The command:** write it in the rule just as your agents call it, with the path of your copy of `ouroboros.py`. The agent runs it alone, without `cd`, `&&` or a pipe, and commits in a separate command before it.
- **What changes:** the rule covers only `hand-in`. The queue still checks everything before it lands, but nobody asks you before a hand-in any more. So tell your agents when they may hand in.
- **Where it stands:** in `~/.claude/settings.json` it counts for every project on your computer. Narrower is `.claude/settings.local.json` in the project, which is only for you. On Windows each worktree needs that file for itself. In `.claude/settings.json`, committed, it counts for everybody who works on the project and trusts its folder in Claude Code.
- **What it trusts:** the rule looks at the command, not at the file, so an agent that can edit `ouroboros.py` in its checkout can change what the allowed command does.

## The live view

`status --watch` renews itself every second, in place, and Ctrl+C ends it with the terminal as it was. It follows the size of the window: in a low one the branches that have ended go first, then the ends of the longest lists, which say how many more there are.

It only reads: it starts no queue and takes no turn, asks git only when main has moved or was uploaded, and takes less than 1 % of one thread of the processor. Several can be open. If its output is no terminal, or one that nothing can be drawn over (`TERM=dumb`), it prints the status once and ends, so a script never hangs in it.

It is tried in Windows Terminal's kind of console with cmd, PowerShell and Git Bash, and in the window of Git Bash itself. If `make` calls it on Windows with `SHELL := cmd.exe`, that asks after Ctrl+C whether to end; for this one target `SHELL := sh.exe` and `.SHELLFLAGS := -c` let make start Python directly.

## The settings

They stand in `ouroboros.toml` at the top of the project. Every setting, with an example for a larger project: [docs/settings.md](docs/settings.md). `python ouroboros.py settings` says whether the file is right, and `settings <file>` looks at another one before you put it in its place.

So that you can go on working at the computer, `[limit]` keeps builds, landings and turns to a share of the processor.

A branch is checked with its own settings, so a branch may change them. Handing in a branch runs its build and its tests on your computer: hand in only what you would build yourself.

## The panel

For Orca, an app for working with several coding agents: a panel in the right sidebar and an item in the status bar. It shows the queue of a project, who builds, and who has or waits for a [turn](docs/settings.md#turnsname) for another heavy program, with the task of each worker as the sidebar shows it. A click on a worker, or Enter, opens it. This repository is the plugin:

    orca plugin install Raigato/ouroboros

Orca lists what the panel may do and asks for your yes:

| Right | What for |
| --- | --- |
| Run its own code (`trusted-worker`) | To read the files of the queue. It changes none of them |
| The plugin's own settings (`settings:own`) | To remember which project you chose in which bot or workspace |
| Read projects and workspaces (`workspace:read`) | To find the projects that have Ouroboros, to know which bot or workspace is open, and to find the workspace of a worker |
| Agent status (`agent:read`) | To show what the task of a worker is called, and to know its terminal, if it has one |
| Open workspaces and focus terminals (`workspace:write`) | To open the worker you click on, and only then: its terminal, or its workspace if it works in a chat |

Orca has no smaller right for opening a workspace: `workspace:write` would also allow renaming, hiding projects and running commands of Orca. The panel does none of that. All it asks of Orca is in `panel/worker.mjs` and `panel/workers.mjs`.

With several projects you choose one at the top of the panel. Each bot and each workspace keeps its own choice, also after a restart. Before you choose, a workspace shows the project it belongs to, and a bot the one you chose last. The list has the projects of Orca on this computer that have Ouroboros: one appears within a minute after `ouroboros.toml` is in the folder that Orca knows it by, or after its first hand-in.

## The skill

`skills/ouroboros-setup` is an [agent skill](https://agentskills.io). With it a coding agent sets Ouroboros up in your project, checks it with a harmless landing, and helps when something is wrong. Copy the folder to where your agent looks for skills. For Claude Code that is `.claude/skills/` in your project or in your home folder, for many others `.agents/skills/`. Then say: "Set up Ouroboros in this project."

## Work on it

```
python tests/check_settings.py
python tests/check_builds.py
python tests/check_measuring.py
python tests/check_live.py
python tests/check_queue.py
python tests/check_private.py
orca plugin test .
```

The tests make small projects of their own in a temporary folder. `check_private.py` searches the files and the whole history for things that must not be public; your own words for it go into `.git/private-words`, which is never part of the repository. What the queue writes, for whoever wants to show it elsewhere: [docs/files.md](docs/files.md).

MIT licence.
