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
| `later` | none | pattern of a line that says: not the fault of the branch, try again later |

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
| `gap` | 1 | seconds between two starts, for build tools that do not bear to start in the same moment |
| `big`, `small` | `{ free_gb = 16, load = 80, seconds = 20 }`, `{ free_gb = 8, load = 90, seconds = 5 }` | what room is: free memory, the load of the processor in percent, and seconds since the last start |
| `folder` | `ouroboros/builds` | where the tickets lie, below `%LOCALAPPDATA%` or `~/.cache`. Projects with the same folder share their turns |

If your build script asks for the turn itself, call it through `python ouroboros.py build --for <its process id> -- your-script`: if the script is killed while it waits, nothing is built for it. The variable `OUROBOROS_TURN` is the path of the worktree whose turn it is; within that, `build` runs at once.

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
