---
name: ouroboros-setup
description: Sets up Ouroboros, a local landing queue for git, in a project, and helps when it is stuck. Use when somebody wants to set up, configure or update Ouroboros, wants a landing or merge queue on their own computer for several worktrees or coding agents, or when a hand-in with ouroboros.py is held, failed or stopped, or ouroboros.toml is wrong.
license: MIT
compatibility: Needs git 2.40 and Python 3.12. Used on Windows; not yet tried on Linux and macOS.
---

# Set up Ouroboros

Ouroboros brings finished branches onto the local main, one after the other: it rebases a copy, builds, runs the tests, and moves main forward only if all is good. It is one file, `assets/ouroboros.py` of this skill, that is copied into the project, and a settings file `ouroboros.toml`.

## Rules

- Find out by looking. Ask only what the project does not tell, all in one message. The panel for Orca (step 6) comes later and has its own question.
- Show the settings and the other changes before you write them, and wait for a yes. This also counts for repairs in somebody else's branch. Looking, `status`, `wait` and `start` need no yes: `start` only goes on with what was handed in.
- Change only files of this project. Packages that the project itself lists, as with `npm ci`, may be installed in it; no other programs. Do not change the git settings, and never push. Ouroboros itself never uploads either.
- Never install or approve the panel for Orca without a clear yes to exactly that.
- If something is there already (`ouroboros.toml`, a copy of the program), do not begin anew: see "When something is wrong", or "Update".

## 1. Look

- `git --version` (2.40 or newer) and `python --version`, or `python3` or `py -3` (3.12 or newer). If one is missing or older, say so and stop. Use the one that works in all commands below, and in everything you write into the project.
- `git rev-parse --path-format=absolute --git-common-dir`: it has to end in `/.git`. The folder above it is the main checkout.
- The main branch: `git symbolic-ref --short refs/remotes/origin/HEAD`, else `main` or `master`, else the only branch. Without a remote the command ends with an error; that is normal.
- How it builds and tests: the readme, notes for agents (`AGENTS.md`, `CLAUDE.md`), CI files (`.github/workflows`), then `package.json`, `Makefile`, `pyproject.toml`, `Cargo.toml` and the like. CI files are the best source, as they begin from a fresh checkout, just as the queue does. Take over the steps that build and check, such as lint, but not those that publish or upload.
- Generated files that are committed: files that say "generated" or "do not edit" at their top, lines with `linguist-generated` in `.gitattributes`, scripts named generate, codegen or update. Lock files do not count. `git grep -il "generated\|do not edit"` finds most.
- What build and tests write: is all of it in `.gitignore`? Otherwise a landing is refused with "checks change files".
- `git status --short`: whether there is unfinished work in this checkout. Files that are not in git do not matter: leave them alone, and do not commit them.

**The queue works in a fresh worktree.** It has only what is in git: no installed packages, no `.env`, no virtual environment, no build. So the commands have to bring what they need, for example `npm ci && npm test`. The worktree stays between landings, so ignored files such as `node_modules` are there the next time. If the tests need a secret or a file that is not in git, ask how they should run without it.

Try the commands once yourself in the project, also those that write generated files, in the order of the queue and in the shell it uses (see below). This needs no yes. Compare `git status --short` before and after: a new file has to go into `.gitignore`, and you delete it again; a generated file that has changed was out of date. If a command fails before you have changed anything, say so and stop: nothing could land. That it works here does not prove that it works in a fresh worktree, as an old build or installed packages may lie around.

## 2. The settings

Write as little as possible. For many projects this is all:

```toml
main = "main"
build = "npm ci && npm run build"
test = "npm test"
```

A text goes to the shell of the system (`cmd` on Windows, `sh` elsewhere); `&&` works in both. From Git Bash, try it with `cmd //c "..."`. A list under `test` is several commands, not one with its arguments. Leave out `build` if there is nothing to build; if packages are to be installed, that is the build.

Add only what the project calls for. Look up the exact words in [references/settings.md](references/settings.md):

- `no_build = ["docs/", "README.md"]`, if build and tests take more than a minute: whoever changes only these paths lands without them. Only what neither the build nor a test reads, and no generated files.
- A generated file that is committed: `[[generated]]`, and a landing writes it again, so branches never collide in it.
- Several tests: `test = ["npm run lint", "npm test"]`. Checks go under `test`, even if CI runs them before the build. Or `[[test]]` tables, which can also set a time limit and say how to read the number of tests.
- A build that takes minutes: `[build]` with `inputs`, so that the same code is not built twice.
- If people work at the computer meanwhile: `[limit]` with `processor = 85` leaves them a part of it.
- Do not guess patterns for reading tests. Try them on what the command really says, or leave them out.

## 3. Show it, and ask

Put the settings into a temporary file first, outside of the project, and check them with the copy in this skill, from the project's folder: `python <this skill>/assets/ouroboros.py settings <file>`.

In one message: the settings, where the program goes (the folder of the project's scripts, else the top), the changes of step 4 with their full text, and your open questions. Say that everything goes on a branch `ouroboros-setup`, that this branch is then landed as the trial, that this moves the local main by this one commit if all checks pass, that nothing is uploaded, and that the queue keeps its two worktrees outside the project, below `%LOCALAPPDATA%\ouroboros` or `~/.cache/ouroboros`. Wait for the yes.

## 4. Write

1. `git switch -c ouroboros-setup`, from main. If this checkout has unfinished work in files that git knows, ask first where to work, as hand-in refuses such a checkout.
2. Copy `assets/ouroboros.py` of this skill unchanged. It works from any folder of the project. A warning of git about line ends is harmless.
3. Write `ouroboros.toml` at the top of the project, and check it: `python <path>/ouroboros.py settings` ends with "ouroboros.toml is right". Above that it lists all settings, also those you did not write. (All settings are explained in `references/settings.md` here, which the help of the program calls `docs/settings.md`. `init` writes an empty form for people; you do not need it.)
4. If something that build or tests write is not ignored, add it to `.gitignore`.
5. If the project has a place for commands, such as a `Makefile` or the scripts in `package.json`, add `hand-in` and `queue` there, which call `ouroboros.py hand-in` and `ouroboros.py status`, and try `queue`. For a title, `make hand-in TITLE="..."` needs `$(if $(TITLE),--title "$(TITLE)")` in the `Makefile`; with npm it is `npm run hand-in -- --title "..."`. Otherwise leave it out.
6. Put a note for other agents and people into the file that is there for it (the first there is of `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`; if there is none, a new `AGENTS.md`). Put in the right path, and the name of the main branch. Where step 4.5 gave a shorter command, use that one:

   ```markdown
   ## Landing on main

   Do not merge, rebase onto or move main yourself. Commit on a branch, in a worktree of your own (`git worktree add -b <branch> <folder> main`), and hand it in:

   - `python ouroboros.py hand-in --title "What it brings, in one plain sentence"`. Then go on; it lands by itself if it builds and all tests pass.
   - `python ouroboros.py wait` says how it ended. If it failed, mend it on the branch and hand it in again.
   - `python ouroboros.py follow` after a landing puts the branch onto the new main.
   - `python ouroboros.py status` shows the queue. Nothing here uploads.
   ```

7. Commit exactly these files, with the message `Ouroboros, a landing queue`.

## 5. The trial

`python <path>/ouroboros.py hand-in --wait --title "Ouroboros, a landing queue"`

The first landing takes as long as a first build, and a minute more. If your tool stops long commands, hand in without `--wait` and call `wait` again until it ends. The exit code is 0 if it landed.

- **Landed:** `git log --oneline -2 <main>` shows it. Go back with `git switch <main>`; `follow`, which the output names, is for branches that go on. Leave the branch `ouroboros-setup`, and tell the person that `git branch -d ouroboros-setup` removes it.
- **Failed:** nothing has changed on main. Read the reason and the log it names, mend the settings on the branch, commit, and hand in again. What works in your checkout and fails here is mostly something that is not in git.

Tell the person in a few lines what was set up, that the trial landed, and the two or three commands they need.

If they use Claude Code in auto mode, its safety check may stop agents from handing in. Say that an allow rule is meant to prevent that, and that nobody asks them before a hand-in then. Point them to https://github.com/Raigato/ouroboros#claude-code-in-auto-mode, and leave the choice with them. Never add the rule yourself.

## 6. The panel, if they use Orca

Only if the command `orca` is there. Say that there is a panel for Orca that shows the queue and opens a worker by a click, and ask whether they want it. It is not part of this skill but of the repository of Ouroboros, https://github.com/Raigato/ouroboros. After a clear yes: `orca plugin install Raigato/ouroboros`. Orca then lists what the plugin may do and prints a command that approves it. Show that list, and run the approving command only after a second yes. After a no, do nothing and do not ask again.

## When something is wrong

Begin with `python <path>/ouroboros.py status`. `wait <branch>` prints the whole reason of a branch that has ended, and names its log. What the queue did is in `.git/ouroboros/runner.log` of the main checkout. There can be several causes at once: after each step look at `status` again, until every branch has landed or you know why not.

| What you see | What to do |
|---|---|
| "OUROBOROS IS STOPPED" | It was killed, for example with the computer; the line below says when and during which step. `start` goes on; main is whole. To have that done at each logon, show the person https://github.com/Raigato/ouroboros#start-at-the-logon and leave the choice with them. If it stops again, the end of `runner.log` says why |
| A branch is held: "In the main checkout stand in the way" | Those files are changed, not in git, or open there. They belong to somebody. Show the person what is changed there (`git diff`), and ask whether it can go or has to land too, on a branch of its own. Never delete, stash or commit it unasked. If the answer is that it can go, look first that nothing else is in those files. Once they are clean, `start`, or wait five minutes |
| Held for another reason | It is tried again every five minutes. `start` tries at once. `status` and `wait` can show the old reason for a moment longer: what counts is how `wait` ends |
| Failed at rebase, "collides in" | On the branch, run the `git rebase` command it names, solve it, test, commit, hand in again. For generated files take either side |
| Failed at build or tests | Read the log. Mend it on the branch and hand in again. If it says that main was never checked, look whether main itself is broken |
| "checks change files" | Build or tests write files that git does not ignore. Add them to `.gitignore`, or if they are meant to be committed, make them `[[generated]]` |
| "the settings are wrong" | In the worktree of that branch, `settings` names the wrong word and what is allowed there. Mend it, commit, hand in again |
| "Not handed in: there are changes" | Commit them, or ask whose they are |
| It builds, but not in the queue | See "The queue works in a fresh worktree" above |
| Builds wait for each other | `status` shows who builds. A turn ends with its program. Never end a build that you did not start |

When all has landed, leave the worktrees of others as they are, and tell their owners that `follow` puts a branch onto the new main.

Never move main by hand to get around the queue, never edit files in `.git/ouroboros`, and never delete its lock files: the system lets go of them by itself.

## Remove

After a yes: when `status` shows nothing at work, remove the two worktrees of the queue with `git worktree remove --force <folder>` (`git worktree list` names them: below `ouroboros`, one ends with `-rebase`), then the folder `.git/ouroboros` of the main checkout with its logs. The program, the settings and the note go like any other change, on a branch.

## Update

Compare `--version` of the project's copy with that of `assets/ouroboros.py`. If this one is newer, copy it over on a branch and hand the branch in. New settings go on a second branch after that, as a branch is checked by the program that is on main. The queue goes on with the new program by itself.
