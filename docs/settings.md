# Settings

The file `ouroboros.toml` at the top of the project. All settings are optional; only what is special in your project has to be there. A word that is no setting is an error, so that typing errors are noticed.

A **command** is either a text, which goes to the shell of the system, or a list of a program and its arguments, which needs no shell: `["python", "tools/build.py"]`. In a list, `python` is the Python that runs the queue. Commands run at the top of the project and are right if they end with 0. A **pattern** is a regular expression, tried on each line; use 'single quotes', so that `\` stays as it is. A **path** may have `*` (anything but `/`) and `**` (anything), and a folder ends with `/`.

## The project

| Setting | Usual | What it says |
|---|---|---|
| `main` | `main`, else `master` | the branch everything lands on |
| `build` | none | the command, or a table: see below |
| `test` | none | a command, a list of commands, or `[[test]]` tables: see below |
| `no_build` | none | paths: whoever changes only these needs no build and no tests |
| `no_title` | docs, tests, readme, changelog | paths: commits that change only these do not name a branch in the list |
| `slow_while` | none | programs, such as `"game*.exe"`. While one runs, landings use what is left of the computer and do one thing at a time |
| `at_once` | 4 | how many waiting branches are checked together. If that is not good, they are tried in halves |
| `[environment]` | none | variables for the commands of a landing. `{pid}` becomes the process id of the queue |

A command alone becomes a table as soon as you want to say more about it. Plain settings have to stand above the first table of the file:

```toml
main = "main"
no_build = ["README.md"]

[[test]]            # before: test = "make test"
run = "make test"
minutes = 30
```

## `[build]`

| Setting | Usual | What it says |
|---|---|---|
| `run` | | the command |
| `inputs` | all | files and folders the build is made from. If they are as they were at the last build, it is not built again |
| `minutes` | 60 | after that it is stopped, and tried again later |
| `show` | the last 10 lines | pattern of the lines to show if it fails |
| `later` | none | pattern of a line that says: not the fault of the branch, try again later. A program that could not start or was ended from outside, as at a shutdown, needs no pattern: that is tried again in any case, for a build, a test and generated files |

The landings build in a worktree of their own that stays, so a build only has to do what is new.

## `[[generated]]`

Files that a program writes and that are committed all the same. Branches never collide in them, and a landing writes them again and puts them into the last commit of the branch. If several branches are checked together, that is the last commit of the last one.

| Setting | Usual | What it says |
|---|---|---|
| `files` | | paths |
| `run` | | the command that writes them |
| `after_build` | `false` | whether it needs the build |
| `inputs` | | only if one of these paths has changed. Usually it is run each time |
| `minutes` | 15 | |

## `[[test]]`

| Setting | Usual | What it says |
|---|---|---|
| `run` | | the command |
| `name` | `tests`, or the command itself if it is given as a text | shown in the logs. Each has another one |
| `fault` | "*name* failed" | how it is said in a few words that this went wrong |
| `always` | `false` | also for a branch that changes only `no_build` paths, and if the build has failed |
| `early` | `false` | needs no build and runs beside it |
| `beside` | `false` | may run at the same time as the other tests. Usually they run one after the other |
| `minutes` | 15 | |
| `show` | the last 10 lines | pattern of the lines to show if it fails |

How to read the number of tests, so that everybody sees how far they are and which one failed. All are patterns for what the command says:

| Setting | What it says |
|---|---|
| `log` | a file to read besides, if the command writes one while it runs |
| `done` | one hit for each test that is done |
| `all` | how many there are, as `(\d+)` |
| `failed` | the name of a test that failed, in round brackets |
| `listed`, `ran` | the name of each test that there is, and of each that ran. Then it is noticed if one did not run |

Tests in groups, side by side: `[test.groups]` below the test gives each group a name and a list. In `run` and `log`, `{tests}` becomes the list, put together with `join` (usually a space), and `{name}` the name of the group. `side_by_side` is how many at most, `memory` how many GB one needs, and `alone` the list to use instead if only one can run. What `listed` has and no group ran is run after them.

## `[builds]`

The turns of `python ouroboros.py build`. The first ones always build. More do if the computer has room, small ones first. The main checkout and landings wait for nobody, and the same worktree is never built twice at once.

| Setting | Usual | What it says |
|---|---|---|
| `always` | 2 | how many build whatever the load |
| `at_most` | 4 | and how many with room |
| `needs_gb` | 0 | how much memory a build may take in its middle. While one runs, so much has to be free on top of `free_gb` of `[limit]` before something else begins, as a build that has just started does not show yet what it will need |
| `gap` | 1 | seconds between two starts, for build tools that do not bear to start in the same moment |
| `big`, `small` | `{ free_gb = 16, load = 80, seconds = 20 }`, `{ free_gb = 8, load = 90, seconds = 5 }` | what room is: free memory, the load of the processor in percent, and seconds since the last start |
| `folder` | `ouroboros/builds` | where the tickets lie, below `%LOCALAPPDATA%` or `~/.cache`. Projects with the same folder share their turns |

If your build script asks for the turn itself, call it through `python ouroboros.py build --for <its process id> -- your-script`: if the script is killed while it waits, nothing is built for it. The variable `OUROBOROS_TURN` is the path of the worktree whose turn it is; within that, `build` runs at once.

## `[limit]`

So that the computer stays usable while others work on it. This table and the turns below count as they are on main, for every worktree at once. Programs that wait for a turn already follow a change of its rules.

| Setting | Usual | What it says |
|---|---|---|
| `processor` | 100 | how many percent of the processor all landings, builds and turns may use together. They get only so many of its threads, always the same ones, and so does all they start. A build of the main checkout is free of it. Not on macOS |
| `card_memory` | 90 | the next turn begins only while the memory of the graphics card is not fuller than that, with what the program needs. For NVIDIA cards; others are not looked at |
| `free_gb` | 0 | nothing new begins while less memory is free than that: no build, no turn, and no build or tests of a landing. What runs already goes on. `status` says why something waits. A landing also runs fewer groups of tests side by side if they would not leave so much. A build of the main checkout is free of it. Not on macOS. 0: nobody looks |
| `patience` | 10 | minutes. After so long without that room a landing goes on all the same, and a build too as soon as no other one runs. For turns their own `patience` counts |

A script that starts heavy programs without the queue can put itself under the limit with `python ouroboros.py limit --for <its process id>`, before it starts them. It may stand in any folder if it calls the copy of the program in the project by its path. In Git Bash on Windows the process id is `$(cat /proc/$$/winpid)`, as `$$` is one of its own.

## `[first]`

Work that stands before all other work that waits: landings, builds and turns. It stops nothing that runs, and others start beside it. If it finds no room for its turn, a program that surely ends in time may use the free place. `status` says why something goes first. For example, so that work on the queue itself does not wait: `files = ["ouroboros.py", "ouroboros.toml"]`.

| Setting | Usual | What it says |
|---|---|---|
| `files` | none | a branch or a worktree goes first if it changes one of these against main, and besides them only what stands under `no_title`, `no_build` or the generated files. What is not committed yet counts too. Only the settings of main count, so nobody lets their own work go first |
| `why` | "it changes what the settings let go first" | the reason that `status` shows |

## `[turns.<name>]`

Turns for other heavy programs, such as a game that draws or a tool that needs the whole graphics card. Give each kind a name, for example `[turns.game]`, and run it with `python ouroboros.py turn game -- the-program its-arguments`. It waits, runs the program at a low priority, and ends with its exit code. The order is strict, so that nobody has to wait for ever; only a big program may be passed, and not for long: `pass_big`. Each worktree has one turn at a time. `status` shows who is running, who waits, and why.

| Setting | Usual | What it says |
|---|---|---|
| `at_most` | 1 | how many at once. While a program of `slow_while` runs, never more than one |
| `big_gb` | | from how many GB of the card's memory on a program counts as big. The last of the places is then only for small ones: with `at_most = 3`, a big one starts beside one other at most. Also, as long as the card shows less than the running ones have said they need, what they have said counts, as some take their memory only a minute after their start. Without it all are alike |
| `at_most_big` | 1 | how many big ones at once. Only together with `big_gb` |
| `pass_big` | 5 | minutes. While a big one is the first to wait, and cannot start because of the last place, another big one or the memory of the card, small ones may start before it, in their own order. After so long nobody does, so the places empty until it has room. 0: never. A small one is never passed, but for a measurement and for work that [goes first](#first). Only together with `big_gb` |
| `minutes` | 30 | after that the turn is over, and a program that was started by `turn` is ended |
| `patience` | 10 | minutes. If the next one finds no room for so long, it goes on all the same, as soon as no other one runs |
| `card_gb` | 0 | how much memory of the graphics card one needs |
| `card_load`, `load` | 75, 90 | room is there only if the card and the processor are not busier than that, in percent |
| `free_gb` | 4 | and so much memory is free |
| `disturbs` | none | patterns for programs that spoil a measurement although they have no turn. Each is searched in the name of a running program, then its command line, then ` (on the graphics card)` if it computes there, which only NVIDIA cards say |
| `give_up` | 5 | minutes. A measurement that is the next one and finds no room or no quiet for so long ends with 1, as everybody waits for it |
| `title`, `about` | | the heading in the panel, and a line below it that says what these programs are. Without a title it is the name |
| `seconds` | 20 | between two starts while one runs, as a program that begins does not show yet what it needs |

- `--card-gb 11` and `--minutes 5` count for this one time. `--as "a name"` is for programs that belong to no worktree; they can be started from any folder if they call the copy of the program in the project by its path. With the name of the worktree it is started in, the panel shows the task of that worker.
- A script that has to start the program itself takes `turn game --hold`. It says `TURN` when it is time, and the turn ends when its input is closed. If a process id is written to its input, the turn lasts until that process has ended.
- `--alone` is for a measurement: it begins when nothing else has a turn of this name, and nobody begins beside it. While it waits, a program behind it may start if its `--minutes` end before those of the one that runs longest, so the latest moment for the measurement never moves. If that one ends early, the measurement can still begin later than it would have. So name honest minutes; without them `minutes` counts.
- Within a turn, the variable `OUROBOROS_TURNS` has its name, and asking for it again gives it at once.

## New settings and an old program

A branch is checked by the program that is on main. If a new version of Ouroboros brings a setting that you want to use, land the new program first, and the setting after it.

## An example

```toml
main = "main"
no_build = ["docs/**/*.md", "README.md"]
slow_while = ["photo-editor.exe"]

[build]
run = "cmake --build out --config Release"
inputs = ["src", "CMakeLists.txt"]
show = '\berror\b'
later = 'cannot open file .* in use'

[[generated]]
files = ["docs/commands.md"]
run = ["python", "tools/write_commands.py"]
after_build = true
inputs = ["src"]

[[test]]
name = "links in the docs"
run = ["python", "tools/check_links.py"]
fault = "a link is dead"
always = true
beside = true

[[test]]
name = "units"
run = ["python", "tools/run_tests.py", "--only", "{tests}", "--log", "out/{name}.log"]
log = "out/{name}.log"
join = ","
done = '^(?:ok|FAILED) '
all = '^(\d+) tests$'
failed = '^FAILED (\S+)'
show = '^FAILED|^  '
memory = 2
alone = ["all"]

[test.groups]
quick = ["text", "dates"]
slow = ["database"]
```
